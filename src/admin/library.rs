//! Authenticated track preview, metadata/cover editing and reversible deletion.
use super::*;
use crate::db::Track;
use std::{fs, path::Path, process::Command};
use tower::ServiceExt;
use tower_http::services::ServeFile;

const MAX_COVER: u64 = 8 * 1024 * 1024;

pub(super) fn valid_id(id: &str) -> bool {
    id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit())
}
pub(super) fn guard(app: &App, headers: &HeaderMap, mutation: bool) -> Option<Response> {
    if !app.admin.enabled {
        return Some(disabled());
    }
    if app.admin.csrf(headers).is_none() {
        return Some(unauthorized());
    }
    if mutation && !app.admin.mutation_allowed(headers) {
        return Some(error(
            StatusCode::FORBIDDEN,
            "csrf",
            "Обновите страницу и повторите действие",
        ));
    }
    None
}
fn missing() -> Response {
    error(
        StatusCode::NOT_FOUND,
        "track_missing",
        "Трек не найден в библиотеке",
    )
}
pub(super) fn busy() -> Response {
    error(
        StatusCode::CONFLICT,
        "library_busy",
        "Дождитесь завершения загрузки или изменения трека",
    )
}
fn find(app: &App, id: &str) -> Option<Track> {
    if !valid_id(id) {
        return None;
    }
    app.db.catalog_track(id).ok().flatten()
}
pub(super) fn revision(track: &Track) -> String {
    format!(
        "{:x}",
        Sha256::digest(serde_json::to_vec(track).expect("Track serialization"))
    )
}
fn changed() -> Response {
    error(
        StatusCode::CONFLICT,
        "track_changed",
        "Данные трека уже изменились. Обновите страницу перед сохранением",
    )
}
fn result(track: &Track) -> Response {
    Json(json!({"track":track,"revision":revision(track)})).into_response()
}
pub(super) async fn editor(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
) -> Response {
    if !app.admin.enabled || !valid_id(&id) {
        return disabled();
    }
    pages::render(
        &app,
        &headers,
        &format!("/admin/tracks/{id}"),
        include_str!("../../admin/editor.html"),
    )
}
async fn detail(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
) -> Response {
    if let Some(r) = guard(&app, &headers, false) {
        return r;
    }
    let _gate = app.library_gate.lock().await;
    match find(&app, &id) {
        Some(track) => match app.db.source_filename(&track.id) {
            Ok(filename) => {
                let report = autofill::fields_enabled(&app)
                    .then(|| autofill::report(&app, &track.id))
                    .filter(|fields| fields.programme.is_none() || autofill::rao(&app));
                let report_rev = report.as_ref().map(autofill::report_revision);
                Json(json!({"track":track,"revision":revision(&track),"source_filename":filename,"recognition":autofill::status(&app,Some(&track.id)),"report":report.as_ref().map(autofill::ReportFields::editor),"report_revision":report_rev}))
                    .into_response()
            }
            Err(_) => error(
                StatusCode::SERVICE_UNAVAILABLE,
                "storage",
                "Не удалось прочитать сведения о файле",
            ),
        },
        None => missing(),
    }
}
async fn reload_metadata(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<Version>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    let _gate = app.library_gate.lock().await;
    if !autofill::enabled(&app) {
        return missing();
    }
    let Some(track) = find(&app, &id) else {
        return missing();
    };
    if revision(&track) != input.revision {
        return changed();
    }
    match autofill::refresh(&app, &id) {
        Ok(true) => (StatusCode::ACCEPTED, Json(json!({"accepted":true}))).into_response(),
        Ok(false) => error(
            StatusCode::CONFLICT,
            "pending",
            "Поиск для этого трека уже идёт",
        ),
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "storage",
            "Не удалось поставить трек в очередь",
        ),
    }
}
async fn preview(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    request: Request,
) -> Response {
    if let Some(r) = guard(&app, request.headers(), false) {
        return r;
    }
    let _gate = app.library_gate.lock().await;
    if find(&app, &id).is_none() {
        return missing();
    }
    let path = app.config.root.join("library").join(format!("{id}.mp3"));
    if path.is_symlink() || !path.is_file() {
        return error(
            StatusCode::NOT_FOUND,
            "audio_missing",
            "Аудиофайл недоступен",
        );
    }
    let mut response = ServeFile::new(path)
        .oneshot(request)
        .await
        .unwrap()
        .into_response();
    response
        .headers_mut()
        .insert(header::CONTENT_TYPE, HeaderValue::from_static("audio/mpeg"));
    response
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edit {
    revision: String,
    artist: String,
    title: String,
    album: String,
    report: Option<autofill::ReportFields>,
    report_revision: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Version {
    revision: String,
}
async fn save(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(mut input): Json<Edit>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let Some(mut track) = find(&app, &id) else {
        return missing();
    };
    if revision(&track) != input.revision {
        return changed();
    }
    let metadata = import::Metadata {
        artist: Some(input.artist.clone()),
        title: Some(input.title.clone()),
        album: Some(input.album.clone()),
    };
    if metadata.validate().is_err()
        || input.artist.trim().is_empty()
        || input.title.trim().is_empty()
    {
        return error(
            StatusCode::BAD_REQUEST,
            "metadata",
            "Укажите группу и название; каждое поле — до 1024 UTF-8 байт без переносов строк",
        );
    }
    track.artist = input.artist.trim().to_string();
    track.title = input.title.trim().to_string();
    track.album = input.album.trim().to_string();
    let current = autofill::report(&app, &id);
    let is_programme = match input.report.as_ref() {
        Some(fields) => fields.programme.is_some(),
        None => current.programme.is_some(),
    };
    if is_programme {
        let normalize = |name: &str| {
            name.split_whitespace()
                .collect::<Vec<_>>()
                .join(" ")
                .to_lowercase()
        };
        let name = normalize(&track.title);
        let duplicate = (|| -> Result<bool> {
            let db = app.db.connection.lock().unwrap();
            let mut query = db.prepare("SELECT t.title FROM tracks t JOIN track_report_fields f ON f.track_id=t.id WHERE t.id<>?1 AND t.enabled>=0 AND json_extract(CASE WHEN json_valid(f.fields) THEN f.fields ELSE '{}' END,'$.programme.kind') IN ('ad','show')")?;
            let names = query.query_map([&id], |r| r.get::<_, String>(0))?;
            for other in names {
                if normalize(&other?) == name {
                    return Ok(true);
                }
            }
            Ok(false)
        })();
        match duplicate {
            Ok(false) => {}
            Ok(true) => {
                return error(
                    StatusCode::CONFLICT,
                    "programme_title",
                    "Это название уже занято рекламным роликом или авторской программой. Укажите другое.",
                );
            }
            Err(_) => {
                return error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "database",
                    "Не удалось проверить название записи. Повторите попытку.",
                );
            }
        }
    }
    let serialized = if let Some(mut fields) = input.report.take() {
        if !autofill::fields_enabled(&app)
            || ((fields.programme.is_some() || current.programme.is_some()) && !autofill::rao(&app))
        {
            return changed();
        }
        if input.report_revision.as_deref() != Some(&autofill::report_revision(&current)) {
            return changed();
        }
        if fields
            .programme
            .as_ref()
            .is_some_and(|p| !p.valid(track.duration))
        {
            return error(
                StatusCode::BAD_REQUEST,
                "cue",
                "Проверьте названия и длительность музыки в записи.",
            );
        }
        if let Some(programme) = fields.programme.as_mut() {
            if let Some(old) = &current.programme {
                programme.version = old.version.clone();
            } else {
                programme.version.clear();
            }
            for cue in &mut programme.cues {
                cue.fields[4] = "ПЕСНЯ".into();
            }
        }
        if fields.validate().is_err() {
            return error(
                StatusCode::BAD_REQUEST,
                "report",
                "Дополнительные поля должны содержать до 1024 байт без переносов строк",
            );
        }
        Some(serde_json::to_string(&fields).expect("Report serialization"))
    } else {
        None
    };
    match app.db.edit_track_with_report(&track, serialized.as_deref()) {
        Ok(()) => {
            if serialized.is_some() {
                let report = autofill::report(&app, &id);
                let report_revision = autofill::report_revision(&report);
                return Json(json!({"track":track,"revision":revision(&track),"report":report.editor(),"report_revision":report_revision,"recognition":autofill::status(&app,Some(&id))})).into_response();
            }
            result(&track)
        }
        Err(e) if e.to_string().contains("Duplicate") => error(
            StatusCode::CONFLICT,
            "duplicate",
            "Другой трек с такими данными уже есть в библиотеке",
        ),
        Err(e) => {
            tracing::error!(event="track_edit_failed",error=%e);
            error(
                StatusCode::SERVICE_UNAVAILABLE,
                "storage",
                "Не удалось сохранить трек. Проверьте библиотеку перед повтором",
            )
        }
    }
}
async fn delete(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<Version>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let Some(track) = find(&app, &id) else {
        return missing();
    };
    if revision(&track) != input.revision {
        return changed();
    }
    if app.playing_ids().contains(&id) {
        return error(
            StatusCode::CONFLICT,
            "on_air",
            "Трек сейчас в эфире. Удалите его после окончания воспроизведения",
        );
    }
    match app.db.trash_track(&id) {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => {
            tracing::error!(event="track_delete_failed",error=%e);
            error(
                StatusCode::SERVICE_UNAVAILABLE,
                "storage",
                "Не удалось удалить трек. Проверьте библиотеку перед повтором",
            )
        }
    }
}
fn image_command(program: &str, args: &[&str]) -> Result<Vec<u8>> {
    let output = Command::new("timeout")
        .args(["--signal=TERM", "--kill-after=2", "30", program])
        .args([
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "png_pipe,jpeg_pipe,webp_pipe",
        ])
        .args(args)
        .output()?;
    ensure!(output.status.success(), "Cover decoder rejected input");
    Ok(output.stdout)
}
pub(super) fn convert_cover(input: &Path, output: &Path) -> Result<()> {
    let value: serde_json::Value = serde_json::from_slice(&image_command(
        "ffprobe",
        &[
            "-v",
            "error",
            "-show_streams",
            "-of",
            "json",
            input.to_str().unwrap(),
        ],
    )?)?;
    let streams = value["streams"]
        .as_array()
        .ok_or_else(|| anyhow::anyhow!("Cover has no image"))?;
    ensure!(streams.len() == 1, "Exactly one image required");
    let stream = &streams[0];
    let width = stream["width"].as_u64().unwrap_or(0);
    let height = stream["height"].as_u64().unwrap_or(0);
    ensure!(
        (1..=8192).contains(&width) && (1..=8192).contains(&height) && width * height <= 16_777_216,
        "Cover dimensions exceed limit"
    );
    ensure!(
        matches!(
            stream["codec_name"].as_str(),
            Some("png" | "mjpeg" | "webp")
        ),
        "Use JPEG, PNG or WebP"
    );
    image_command(
        "ffmpeg",
        &[
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            input.to_str().unwrap(),
            "-frames:v",
            "1",
            "-vf",
            "crop='min(iw,ih)':'min(iw,ih)',scale=600:600,setsar=1",
            "-c:v",
            "libwebp",
            "-quality",
            "85",
            "-threads",
            "1",
            output.to_str().unwrap(),
        ],
    )?;
    ensure!(
        fs::metadata(output)?.len() < 2 * 1024 * 1024,
        "Cover output exceeds limit"
    );
    Ok(())
}
async fn cover(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    request: Request,
) -> Response {
    if let Some(r) = guard(&app, request.headers(), true) {
        return r;
    }
    let Some(expected) = crate::compat::header(request.headers(), "revision")
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned)
    else {
        return changed();
    };
    let Some(track) = find(&app, &id) else {
        return missing();
    };
    if expected != revision(&track) {
        return changed();
    }
    let Ok(slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let folder = app.config.root.join("admin-cover").join(token());
    if tokio::fs::create_dir_all(&folder).await.is_err() {
        return error(
            StatusCode::INSUFFICIENT_STORAGE,
            "storage",
            "Не удалось подготовить загрузку обложки",
        );
    }
    let staging = Staging(folder.clone());
    let input = folder.join("input");
    let received = tokio::time::timeout(Duration::from_secs(30), async {
        let mut file = tokio::fs::File::create(&input).await?;
        let mut body = request.into_body();
        let mut count = 0;
        while let Some(frame) = body.frame().await {
            let frame = frame.map_err(std::io::Error::other)?;
            if let Some(bytes) = frame.data_ref() {
                count += bytes.len() as u64;
                if count > MAX_COVER {
                    return Err(std::io::Error::other("Cover exceeds 8 MiB"));
                }
                file.write_all(bytes).await?;
            }
        }
        if count == 0 {
            return Err(std::io::Error::other("Empty cover"));
        }
        file.sync_all().await
    })
    .await;
    if !matches!(received, Ok(Ok(()))) {
        return error(
            StatusCode::BAD_REQUEST,
            "cover_upload",
            "Загрузите непустую обложку JPEG, PNG или WebP до 8 МиБ",
        );
    }
    let output = folder.join("cover.webp");
    let output_for_task = output.clone();
    let (converted, slot, staging) = tokio::task::spawn_blocking(move || {
        let converted = convert_cover(&input, &output_for_task);
        (converted, slot, staging)
    })
    .await
    .expect("Cover task join");
    let _slot = slot;
    let _staging = staging;
    if let Err(e) = converted {
        tracing::warn!(event="cover_rejected",error=%e);
        return error(
            StatusCode::BAD_REQUEST,
            "cover_invalid",
            "Обложка не прошла проверку. Нужен JPEG, PNG или WebP до 8 МиБ, 8192 px по стороне и 16 мегапикселей",
        );
    }
    let _gate = app.library_gate.lock().await;
    let Some(mut track) = find(&app, &id) else {
        return missing();
    };
    if expected != revision(&track) {
        return changed();
    }
    let saved = (|| -> Result<()> {
        let bytes = fs::read(&output)?;
        let hash = format!("{:x}", Sha256::digest(&bytes));
        let target = app.config.root.join("covers").join(format!("{hash}.webp"));
        fs::File::open(&output)?.sync_all()?;
        if !target.exists() {
            fs::rename(&output, &target)?;
            fs::File::open(app.config.root.join("covers"))?.sync_all()?;
        }
        track.art = format!("/covers/{hash}.webp");
        app.db.edit_track(&track)?;
        Ok(())
    })();
    match saved {
        Ok(()) => result(&track),
        Err(e) => {
            tracing::error!(event="cover_save_failed",error=%e);
            error(
                StatusCode::SERVICE_UNAVAILABLE,
                "storage",
                "Не удалось сохранить обложку. Проверьте трек перед повтором",
            )
        }
    }
}
async fn remove_cover(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<Version>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let Some(mut track) = find(&app, &id) else {
        return missing();
    };
    if revision(&track) != input.revision {
        return changed();
    }
    track.art = "/covers/fallback.svg".to_string();
    match app.db.edit_track(&track) {
        Ok(()) => result(&track),
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "storage",
            "Не удалось убрать обложку",
        ),
    }
}
// The source URL changes on replacement. Limit the in-memory cache to
// 256 images of at most 32 KiB and serialize cold conversions.
type Thumbnails = VecDeque<(String, bytes::Bytes)>;
static THUMBNAILS: tokio::sync::Mutex<Thumbnails> = tokio::sync::Mutex::const_new(VecDeque::new());

fn thumbnail_response(data: bytes::Bytes) -> Response {
    (
        [
            (header::CONTENT_TYPE, "image/webp"),
            (
                header::CACHE_CONTROL,
                "private, max-age=31536000, immutable",
            ),
        ],
        data,
    )
        .into_response()
}

async fn thumbnail(
    State(app): State<App>,
    RoutePath(name): RoutePath<String>,
    headers: HeaderMap,
) -> Response {
    if let Some(r) = guard(&app, &headers, false) {
        return r;
    }
    if !name.strip_suffix(".webp").is_some_and(valid_id) {
        return missing();
    }
    let input = app.config.root.join("covers").join(&name);
    if !tokio::fs::try_exists(&input).await.unwrap_or(false) {
        return missing();
    }
    let mut cache = THUMBNAILS.lock().await;
    if let Some((_, data)) = cache.iter().find(|(key, _)| key == &name) {
        return thumbnail_response(data.clone());
    }
    let converted = tokio::task::spawn_blocking(move || {
        image_command(
            "ffmpeg",
            &[
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-i",
                input
                    .to_str()
                    .ok_or_else(|| anyhow::anyhow!("cover path"))?,
                "-frames:v",
                "1",
                "-filter_threads",
                "1",
                "-vf",
                "scale=128:128",
                "-c:v",
                "libwebp",
                "-quality",
                "76",
                "-threads",
                "1",
                "-f",
                "image2pipe",
                "pipe:1",
            ],
        )
    })
    .await;
    if let Ok(Ok(data)) = converted
        && !data.is_empty()
        && data.len() <= 32768
    {
        let data = bytes::Bytes::from(data);
        if cache.len() >= 256 {
            cache.pop_front();
        }
        cache.push_back((name, data.clone()));
        return thumbnail_response(data);
    }
    axum::response::Redirect::temporary(&format!("/covers/{name}")).into_response()
}

pub(super) fn routes() -> Router<App> {
    Router::new()
        .route("/admin/thumbs/v1/{name}", get(thumbnail))
        .route("/admin/tracks/{id}", get(editor))
        .route(
            "/admin/api/tracks/{id}",
            get(detail)
                .post(save)
                .layer(DefaultBodyLimit::max(512 * 1024)),
        )
        .route("/admin/api/tracks/{id}/metadata", post(reload_metadata))
        .route("/admin/api/tracks/{id}/audio", get(preview))
        .route("/admin/api/tracks/{id}/delete", post(delete))
        .route("/admin/api/tracks/{id}/cover", post(cover))
        .route("/admin/api/tracks/{id}/cover/remove", post(remove_cover))
}
