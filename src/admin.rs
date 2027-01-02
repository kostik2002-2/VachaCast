//! Owner-only library administration. No changes to the audio transport.
mod air;
pub(crate) mod autofill;
mod broadcast;
mod extensions;
mod introductions;
mod library;
mod library_order;
mod pages;
mod password;
mod playlists;
pub(crate) mod reports;
mod settings;
mod updates;
use crate::{App, db::Track, import};
use anyhow::{Result, ensure};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Path as RoutePath, Query, Request, State},
    http::{HeaderMap, HeaderValue, StatusCode, Uri, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use base64::Engine;
use http_body_util::BodyExt;
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, VecDeque},
    path::PathBuf,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tokio::{io::AsyncWriteExt, sync::Semaphore};

const MAX_UPLOAD: u64 = 128 * 1024 * 1024;
const COOKIE: &str = "vachacast_admin";
const SESSION_LIFETIME: Duration = Duration::from_secs(8 * 3600);

struct Session {
    created: Instant,
    csrf: String,
}
#[derive(Clone, Serialize)]
struct Job {
    id: String,
    status: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    track: Option<Track>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}
pub struct Admin {
    enabled: bool,
    secure_cookie: bool,
    credential: Mutex<password::Credential>,
    auth_slots: Arc<Semaphore>,
    backup_slot: Arc<Semaphore>,
    sessions: Mutex<HashMap<String, Session>>,
    throttle: Mutex<password::LoginThrottle>,
    jobs: Mutex<VecDeque<Job>>,
    upload_slot: Arc<Semaphore>,
}
fn token() -> String {
    rand::random::<[u8; 32]>()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}
fn equal_hash(a: &[u8; 32], b: &[u8; 32]) -> bool {
    let different = a.iter().zip(b).fold(0u8, |n, (a, b)| n | (a ^ b));
    std::hint::black_box(different) == 0
}
impl Admin {
    pub fn from_env(db: &crate::db::Db) -> Result<Self> {
        let mut admin = Self::new(
            crate::compat::env("ADMIN_PASSWORD").ok(),
            crate::compat::env("ADMIN_SECURE_COOKIE").as_deref() == Ok("true"),
        )?;
        if admin.enabled
            && let Some(saved) = db.admin_password()?
        {
            admin.credential = Mutex::new(password::Credential {
                salt: saved.salt,
                hash: saved.hash,
                revision: saved.revision,
            });
        }
        Ok(admin)
    }
    fn new(password: Option<String>, secure_cookie: bool) -> Result<Self> {
        let password = password.filter(|p| !p.is_empty());
        if let Some(password) = &password {
            ensure!(
                (24..=256).contains(&password.len()) && !password.chars().any(char::is_control),
                "Admin password must contain 24..256 UTF-8 bytes without control characters"
            );
        }
        Ok(Self {
            enabled: password.is_some(),
            secure_cookie,
            credential: Mutex::new(password::Credential::new(password.as_deref().unwrap_or(""))),
            auth_slots: Arc::new(Semaphore::new(2)),
            backup_slot: Arc::new(Semaphore::new(1)),
            sessions: Mutex::new(HashMap::new()),
            throttle: Mutex::new(password::LoginThrottle::default()),
            jobs: Mutex::new(VecDeque::new()),
            upload_slot: Arc::new(Semaphore::new(1)),
        })
    }
    pub(crate) fn is_owner(&self, headers: &HeaderMap) -> bool {
        self.csrf(headers).is_some()
    }
    fn csrf(&self, headers: &HeaderMap) -> Option<String> {
        if !self.enabled {
            return None;
        }
        let cookie = cookie_token(headers)?;
        let mut sessions = self.sessions.lock().unwrap();
        sessions.retain(|_, s| s.created.elapsed() < SESSION_LIFETIME);
        sessions.get(cookie).map(|s| s.csrf.clone())
    }
    fn mutation_allowed(&self, headers: &HeaderMap) -> bool {
        same_origin(headers)
            && self.csrf(headers).is_some_and(|csrf| {
                crate::compat::header(headers, "csrf").and_then(|v| v.to_str().ok()) == Some(&csrf)
            })
    }
    fn set_job(&self, job: Job) {
        let mut jobs = self.jobs.lock().unwrap();
        if let Some(prior) = jobs.iter_mut().find(|j| j.id == job.id) {
            *prior = job;
        } else {
            jobs.push_back(job);
            while jobs.len() > 32 {
                jobs.pop_front();
            }
        }
    }
    fn cookie(&self, value: &str, lifetime: u64) -> HeaderValue {
        HeaderValue::from_str(&format!(
            "{COOKIE}={value}; Path=/admin; HttpOnly; SameSite=Strict; Max-Age={lifetime}{}",
            if self.secure_cookie { "; Secure" } else { "" }
        ))
        .expect("Generated cookie contains only ASCII")
    }
}
fn cookie_token(headers: &HeaderMap) -> Option<&str> {
    headers
        .get(header::COOKIE)?
        .to_str()
        .ok()?
        .split(';')
        .find_map(|part| part.trim().strip_prefix("vachacast_admin="))
        .filter(|token| token.len() == 64 && token.bytes().all(|b| b.is_ascii_hexdigit()))
}
fn same_origin(headers: &HeaderMap) -> bool {
    if headers
        .get("sec-fetch-site")
        .is_some_and(|v| v == "cross-site")
    {
        return false;
    }
    let Some(origin) = headers.get(header::ORIGIN) else {
        return true;
    };
    let Some(origin) = origin.to_str().ok().and_then(|s| s.parse::<Uri>().ok()) else {
        return false;
    };
    matches!(origin.scheme_str(), Some("http" | "https"))
        && origin.path() == "/"
        && origin.authority().map(|a| a.as_str())
            == headers.get(header::HOST).and_then(|v| v.to_str().ok())
}
fn error(status: StatusCode, code: &str, message: &str) -> Response {
    (status, Json(json!({"error":code,"message":message}))).into_response()
}
fn disabled() -> Response {
    error(StatusCode::NOT_FOUND, "not_found", "Страница недоступна")
}
fn unauthorized() -> Response {
    error(
        StatusCode::UNAUTHORIZED,
        "login_required",
        "Войдите в админку",
    )
}
async fn security(request: Request, next: Next) -> Response {
    let mut response = next.run(request).await;
    response.headers_mut().insert(header::CONTENT_SECURITY_POLICY, HeaderValue::from_static(
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"));
    response
        .headers_mut()
        .insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    response.headers_mut().insert(
        header::REFERRER_POLICY,
        // Native backup form POSTs need an Origin, even with no external referrer.
        HeaderValue::from_static("same-origin"),
    );
    response
}
async fn page(State(app): State<App>, headers: HeaderMap, uri: Uri) -> Response {
    pages::render(
        &app,
        &headers,
        uri.path(),
        include_str!("../admin/index.html"),
    )
}
#[derive(Default, Deserialize)]
struct AssetQuery {
    v: Option<String>,
}
async fn asset(
    State(app): State<App>,
    RoutePath(name): RoutePath<String>,
    Query(query): Query<AssetQuery>,
    headers: HeaderMap,
) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    let (kind, bytes): (&str, &[u8]) = match name.as_str() {
        "bootstrap.css" => (
            "text/css; charset=utf-8",
            include_bytes!("../admin/vendor/bootstrap-5.3.8.min.css"),
        ),
        "admin.css" => (
            "text/css; charset=utf-8",
            include_bytes!("../admin/admin.css"),
        ),
        "admin.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/admin.js"),
        ),
        "broadcast.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/broadcast.js"),
        ),
        "air.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/air.js"),
        ),
        "air-timeline.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/air-timeline.js"),
        ),
        "air-player.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/air-player.js"),
        ),
        "hls.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/vendor/hls-1.6.19.min.js"),
        ),
        "hls.LICENSE" => (
            "text/plain; charset=utf-8",
            include_bytes!("../admin/vendor/hls.LICENSE"),
        ),
        "air.css" => (
            "text/css; charset=utf-8",
            include_bytes!("../admin/air.css"),
        ),
        "editor.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/editor.js"),
        ),
        "settings.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/settings.js"),
        ),
        "updates.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/updates.js"),
        ),
        "shell.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../admin/shell.js"),
        ),
        "vachacast-logo.png" => (
            "image/png",
            include_bytes!("../admin/brand/vachacast-logo.png"),
        ),
        "vachacast-icon.png" => (
            "image/png",
            include_bytes!("../admin/brand/vachacast-icon.png"),
        ),
        "vachacast-stacked.png" => (
            "image/png",
            include_bytes!("../admin/brand/vachacast-stacked.png"),
        ),
        "license.txt" => ("text/plain; charset=utf-8", include_bytes!("../LICENSE")),
        _ => return disabled(),
    };
    let cache = if query.v.as_deref() == Some(pages::asset_version()) {
        "public, max-age=31536000, immutable"
    } else {
        "no-cache"
    };
    let etag = format!("\"{:x}\"", Sha256::digest(bytes));
    let mut response = if headers
        .get(header::IF_NONE_MATCH)
        .and_then(|v| v.to_str().ok())
        == Some(etag.as_str())
    {
        StatusCode::NOT_MODIFIED.into_response()
    } else {
        ([(header::CONTENT_TYPE, kind)], bytes).into_response()
    };
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static(cache));
    response.headers_mut().insert(
        header::ETAG,
        HeaderValue::from_str(&etag).expect("Hex ETag"),
    );
    response
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Login {
    password: String,
}
async fn session(State(app): State<App>, headers: HeaderMap) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    match app.admin.csrf(&headers) {
        Some(csrf) => Json(json!({"csrf":csrf,"max_upload_bytes":MAX_UPLOAD})).into_response(),
        None => unauthorized(),
    }
}
async fn logout(State(app): State<App>, headers: HeaderMap) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    if !app.admin.mutation_allowed(&headers) {
        return error(
            StatusCode::FORBIDDEN,
            "csrf",
            "Обновите страницу и повторите вход",
        );
    }
    if let Some(cookie) = cookie_token(&headers) {
        app.admin.sessions.lock().unwrap().remove(cookie);
    }
    let mut response = StatusCode::NO_CONTENT.into_response();
    response
        .headers_mut()
        .insert(header::SET_COOKIE, app.admin.cookie("", 0));
    response
}
const LIBRARY_PAGE_SIZE: usize = 20;

#[derive(Default, Deserialize)]
struct LibraryQuery {
    #[serde(default = "all_playlists")]
    playlist: String,
    #[serde(default)]
    search: String,
    #[serde(default)]
    page: usize,
}
fn all_playlists() -> String {
    "all".into()
}
async fn library(
    State(app): State<App>,
    headers: HeaderMap,
    Query(query): Query<LibraryQuery>,
) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    if app.admin.csrf(&headers).is_none() {
        return unauthorized();
    }
    if query.search.len() > 1024 || query.page > 1_000_000 || query.playlist.len() > 64 {
        return error(StatusCode::BAD_REQUEST, "query", "Слишком длинный запрос");
    }
    let queue = autofill::status(&app, None);
    let autofill_pending = autofill::pending() || queue["pending"] != 0;
    let tracks: Vec<crate::db::LibraryTrack> = match app.db.playlist_library(&query.playlist) {
        Ok(tracks) => tracks,
        Err(e) if e.to_string().contains("Playlist missing") => {
            return error(
                StatusCode::NOT_FOUND,
                "playlist_missing",
                "Плейлист не найден",
            );
        }
        Err(_) => {
            return error(
                StatusCode::SERVICE_UNAVAILABLE,
                "database",
                "Не удалось прочитать библиотеку",
            );
        }
    };
    let needle = query.search.trim().to_lowercase();
    let mut found: Vec<_> = tracks
        .into_iter()
        .filter(|t| {
            [&t.track.artist, &t.track.title, &t.track.album]
                .iter()
                .any(|s| s.to_lowercase().contains(&needle))
        })
        .collect();
    library_order::sort(&mut found);
    let total = found.len();
    let completed = autofill::completed(
        &app,
        found
            .iter()
            .skip(query.page * LIBRARY_PAGE_SIZE)
            .take(LIBRARY_PAGE_SIZE)
            .map(|t| &t.track),
    );
    let items: Vec<_> = found
        .into_iter()
        .skip(query.page * LIBRARY_PAGE_SIZE)
        .take(LIBRARY_PAGE_SIZE)
        .map(|track| {
            let complete = completed.contains(&track.track.id);
            let mut item = json!(track);
            item["metadata_complete"] = json!(complete);
            item
        })
        .collect();
    let (playlists, catalog_total, unassigned): (Vec<crate::db::Playlist>, usize, usize) =
        match app.db.playlists() {
            Ok(value) => value,
            Err(_) => {
                return error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "database",
                    "Не удалось прочитать плейлисты",
                );
            }
        };
    let media_stats: crate::db::MediaStats = match app.db.media_stats() {
        Ok(stats) => stats,
        Err(_) => {
            return error(
                StatusCode::SERVICE_UNAVAILABLE,
                "database",
                "Не удалось прочитать статистику медиатеки",
            );
        }
    };
    Json(json!({"recognition":queue,"autofill_pending":autofill_pending,"items":items,"total":total,"page":query.page,"page_size":LIBRARY_PAGE_SIZE,"playlists":playlists,"catalog_total":catalog_total,"unassigned":unassigned,"media_stats":media_stats})).into_response()
}
async fn job(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    if app.admin.csrf(&headers).is_none() {
        return unauthorized();
    }
    let jobs = app.admin.jobs.lock().unwrap();
    match jobs.iter().find(|j| j.id == id) {
        Some(job) => Json(job).into_response(),
        None => error(
            StatusCode::NOT_FOUND,
            "job_missing",
            "Задание недоступно; проверьте библиотеку",
        ),
    }
}
struct Staging(PathBuf);
impl Drop for Staging {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
fn upload_error(error: &anyhow::Error) -> String {
    let text = format!("{error:#}");
    if text.contains("Metadata must") {
        "Сократите данные трека и уберите переносы строк"
    } else if text.contains("Cover dimensions") {
        "Встроенная обложка слишком большая. Уменьшите её перед загрузкой"
    } else if text.contains("Low MP3 sample rate") || text.contains("320 kbps") || text.contains("VBR") || text.contains("44.1") {
        "Качество трека слишком низкое. Поищите другой вариант. Нужен стерео MP3 320 кбит/с CBR, 44,1 или 48 кГц, либо FLAC."
    } else {
        "Файл не прошёл проверку. Загрузите исправный FLAC или MP3 с подходящими параметрами"
    }
    .to_string()
}
async fn upload(State(app): State<App>, request: Request) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    if app.admin.csrf(request.headers()).is_none() {
        return unauthorized();
    }
    if !app.admin.mutation_allowed(request.headers()) {
        return error(
            StatusCode::FORBIDDEN,
            "csrf",
            "Обновите страницу перед загрузкой",
        );
    }
    if request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        != Some("application/octet-stream")
    {
        return error(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "content_type",
            "Выберите аудиофайл для загрузки",
        );
    }
    if request
        .headers()
        .get(header::CONTENT_LENGTH)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.parse::<u64>().ok())
        .is_some_and(|n| n > MAX_UPLOAD)
    {
        return error(
            StatusCode::PAYLOAD_TOO_LARGE,
            "too_large",
            "Максимальный размер файла — 128 МиБ",
        );
    }
    let metadata = match crate::compat::header(request.headers(), "metadata") {
        None => import::Metadata::default(),
        Some(value) => {
            let parsed = value
                .to_str()
                .ok()
                .filter(|s| s.len() <= 8192)
                .and_then(|s| base64::engine::general_purpose::STANDARD.decode(s).ok())
                .and_then(|bytes| serde_json::from_slice::<import::Metadata>(&bytes).ok());
            match parsed {
                Some(metadata) if metadata.validate().is_ok() => metadata,
                _ => {
                    return error(
                        StatusCode::BAD_REQUEST,
                        "metadata",
                        "Проверьте поля группы, названия и альбома",
                    );
                }
            }
        }
    };
    let source_filename = match crate::compat::header(request.headers(), "filename") {
        None => None,
        Some(value) => {
            let parsed = value
                .to_str()
                .ok()
                .filter(|s| s.len() <= 4096)
                .and_then(|s| base64::engine::general_purpose::STANDARD.decode(s).ok())
                .and_then(|bytes| String::from_utf8(bytes).ok())
                .and_then(|name| import::normalize_filename(&name).ok());
            let Some(name) = parsed else {
                return error(
                    StatusCode::BAD_REQUEST,
                    "filename",
                    "Не удалось прочитать имя файла",
                );
            };
            Some(name)
        }
    };
    let permit = match app.admin.upload_slot.clone().try_acquire_owned() {
        Ok(permit) => permit,
        Err(_) => {
            return error(
                StatusCode::CONFLICT,
                "import_busy",
                "Дождитесь завершения текущей загрузки",
            );
        }
    };
    let id = token();
    let path = app.config.root.join("admin-upload").join(&id);
    if tokio::fs::create_dir_all(&path).await.is_err() {
        return error(
            StatusCode::INSUFFICIENT_STORAGE,
            "storage",
            "Не удалось подготовить место для файла",
        );
    }
    let staging = Staging(path.clone());
    let input = path.join("upload");
    let received = tokio::time::timeout(Duration::from_secs(300), async {
        let mut file = tokio::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&input)
            .await
            .map_err(|_| StatusCode::INSUFFICIENT_STORAGE)?;
        let mut body = request.into_body();
        let mut bytes = 0u64;
        while let Some(frame) = body.frame().await {
            let frame = frame.map_err(|_| StatusCode::BAD_REQUEST)?;
            if let Some(data) = frame.data_ref() {
                bytes += data.len() as u64;
                if bytes > MAX_UPLOAD {
                    return Err(StatusCode::PAYLOAD_TOO_LARGE);
                }
                file.write_all(data)
                    .await
                    .map_err(|_| StatusCode::INSUFFICIENT_STORAGE)?;
            }
        }
        if bytes == 0 {
            return Err(StatusCode::BAD_REQUEST);
        }
        file.sync_all()
            .await
            .map_err(|_| StatusCode::INSUFFICIENT_STORAGE)?;
        Ok(())
    })
    .await;
    if received != Ok(Ok(())) {
        let status = match received {
            Ok(Err(status)) => status,
            _ => StatusCode::REQUEST_TIMEOUT,
        };
        return error(
            status,
            "upload_failed",
            "Загрузка не завершена. Проверьте размер файла и соединение",
        );
    }
    app.admin.set_job(Job {
        id: id.clone(),
        status: "processing",
        track: None,
        error: None,
    });
    let job_id = id.clone();
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        let _staging = staging;
        let mut lookup = None;
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            import::import_with_probe(
                &app.db,
                &input,
                &metadata,
                false,
                source_filename.as_deref(),
                |track| {
                    lookup = autofill::start(
                        &app,
                        track,
                        source_filename.as_deref().unwrap_or("upload.mp3"),
                        &input,
                    );
                    lookup.is_some()
                },
            )
        }));
        let mut job = match result {
            Ok(Ok(track)) => Job {
                id: job_id,
                status: "completed",
                track: Some(track),
                error: None,
            },
            Ok(Err(e)) => {
                tracing::warn!(event="admin_import_rejected",error=%e);
                Job {
                    id: job_id,
                    status: "failed",
                    track: None,
                    error: Some(upload_error(&e)),
                }
            }
            Err(_) => Job {
                id: job_id,
                status: "failed",
                track: None,
                error: Some(
                    "Обработка прервана; проверьте библиотеку перед повторной загрузкой".into(),
                ),
            },
        };
        if let (Some(search), Some(track)) = (lookup, job.track.as_mut()) {
            search.finish(&app, track);
        }
        app.admin.set_job(job);
    });
    (
        StatusCode::ACCEPTED,
        Json(json!({"id":id,"status":"processing"})),
    )
        .into_response()
}
pub fn routes() -> Router<App> {
    Router::new()
        .merge(autofill::routes())
        .merge(reports::routes())
        .merge(library::routes())
        .merge(air::routes())
        .merge(broadcast::routes())
        .merge(playlists::routes())
        .merge(settings::routes())
        .merge(updates::routes())
        .merge(introductions::routes())
        .route("/admin", get(page))
        .route("/admin/", get(page))
        .route("/admin/assets/{name}", get(asset))
        .route("/admin/api/login", post(password::login))
        .route("/admin/api/session", get(session))
        .route("/admin/api/logout", post(logout))
        .route("/admin/api/library", get(library))
        .route("/admin/api/uploads", post(upload))
        .route("/admin/api/uploads/{id}", get(job))
        .layer(DefaultBodyLimit::max(8192))
        .layer(middleware::from_fn(security))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn session_expiry_cookie_and_origin() {
        let admin = Admin::new(Some("a sufficiently long test password".into()), false).unwrap();
        let token = token();
        let mut headers = HeaderMap::new();
        headers.insert(
            header::COOKIE,
            HeaderValue::from_str(&format!("{COOKIE}={token}")).unwrap(),
        );
        assert!(admin.csrf(&headers).is_none());
        admin.sessions.lock().unwrap().insert(
            token.clone(),
            Session {
                created: Instant::now(),
                csrf: "owner-csrf".into(),
            },
        );
        assert!(!admin.mutation_allowed(&headers));
        headers.insert("x-vachacast-csrf", HeaderValue::from_static("owner-csrf"));
        assert!(admin.mutation_allowed(&headers));
        headers.insert(header::HOST, HeaderValue::from_static("127.0.0.1:19880"));
        headers.insert(
            header::ORIGIN,
            HeaderValue::from_static("https://evil.invalid"),
        );
        assert!(!admin.mutation_allowed(&headers));
        headers.insert(
            header::ORIGIN,
            HeaderValue::from_static("http://127.0.0.1:19880"),
        );
        assert!(admin.mutation_allowed(&headers));
        admin
            .sessions
            .lock()
            .unwrap()
            .get_mut(&token)
            .unwrap()
            .created -= SESSION_LIFETIME;
        assert!(admin.csrf(&headers).is_none());
        assert!(
            admin
                .cookie(&token, 1)
                .to_str()
                .unwrap()
                .contains("HttpOnly; SameSite=Strict")
        );
        assert!(Admin::new(Some("short".into()), false).is_err());
    }
}
