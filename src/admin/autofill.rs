//! Downloadable, data-only catalogue adapter. Never execute remote code.
use super::*;
use rusqlite::OptionalExtension;
use serde_json::Value;
use std::{fs, path::Path, process::Command};

const PACKAGE: &str = "https://api.cinemaprompt.ru/v1/module";
const HASH: &str = "6cbbfc2a03195887023e5a21188e6abb09154913492c3c3a0f61b9aa37c7217e";
static WORKERS: Semaphore = Semaphore::const_new(2);
static INSTALL: Semaphore = Semaphore::const_new(1);

#[derive(Deserialize)]
struct Rules {
    endpoint: String,
    separators: Vec<String>,
}
fn verify(raw: &[u8]) -> Result<Rules> {
    ensure!(
        format!("{:x}", Sha256::digest(raw)) == HASH,
        "Unknown catalogue package"
    );
    Ok(serde_json::from_slice(raw)?)
}
fn fetch(url: &str, query: Option<&str>, limit: usize) -> Result<Vec<u8>> {
    let mut cmd = Command::new("curl");
    cmd.args([
        "-q",
        "--silent",
        "--fail",
        "--proto",
        "=https",
        "--connect-timeout",
        "4",
        "--max-time",
        "12",
        "--max-filesize",
        &limit.to_string(),
    ]);
    if let Some(q) = query {
        cmd.args(["-H", "Content-Type: application/json", "--data-binary", q]);
    }
    let out = cmd.arg(url).output()?;
    ensure!(
        out.status.success() && out.stdout.len() <= limit,
        "Catalogue download failed"
    );
    Ok(out.stdout)
}
fn installed(app: &App) -> Result<Option<(Rules, bool)>> {
    let row = app
        .db
        .connection
        .lock()
        .unwrap()
        .query_row(
            "SELECT package,enabled FROM metadata_extension WHERE id=1",
            [],
            |r| Ok((r.get::<_, Vec<u8>>(0)?, r.get::<_, bool>(1)?)),
        )
        .optional()?;
    Ok(row.and_then(|(raw, on)| verify(&raw).ok().map(|rules| (rules, on))))
}
fn state(app: &App) -> Response {
    match installed(app) {
        Ok(row) => Json(json!({"installed":row.is_some(),"enabled":row.is_some_and(|(_,on)|on)}))
            .into_response(),
        Err(_) => failure(),
    }
}
fn failure() -> Response {
    error(
        StatusCode::SERVICE_UNAVAILABLE,
        "autofill",
        "Не удалось подключить или сохранить автозаполнение. Повторите попытку.",
    )
}
async fn get_state(State(app): State<App>, headers: HeaderMap) -> Response {
    library::guard(&app, &headers, false).unwrap_or_else(|| state(&app))
}
#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Action {
    Install,
    Enable,
    Disable,
}
async fn change(
    State(app): State<App>,
    headers: HeaderMap,
    Json(action): Json<Action>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Ok(_permit) = INSTALL.try_acquire() else {
        return library::busy();
    };
    let result = match action {
        Action::Install => {
            if matches!(installed(&app), Ok(Some(_))) {
                return state(&app);
            }
            let Ok(Ok(bytes)) = tokio::task::spawn_blocking(|| fetch(PACKAGE, None, 16384)).await
            else {
                return failure();
            };
            if verify(&bytes).is_err() {
                return failure();
            }
            app.db.connection.lock().unwrap().execute(
                "INSERT OR REPLACE INTO metadata_extension VALUES(1,?1,1)",
                [bytes],
            )
        }
        _ => app.db.connection.lock().unwrap().execute(
            "UPDATE metadata_extension SET enabled=?1 WHERE id=1",
            [matches!(action, Action::Enable)],
        ),
    };
    if matches!(result, Ok(1)) {
        state(&app)
    } else {
        failure()
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new().route("/admin/api/autofill", get(get_state).post(change))
}
fn missing(s: &str) -> bool {
    s.trim().is_empty() || s == "Без названия"
}
fn key(s: &str) -> String {
    s.to_lowercase()
        .chars()
        .filter(|c| c.is_alphanumeric())
        .collect()
}
impl Rules {
    fn terms(&self, t: &Track, name: &str) -> Option<(String, String)> {
        let stem = Path::new(name).file_stem()?.to_str()?;
        let (a, b) = self
            .separators
            .iter()
            .find_map(|sep| stem.split_once(sep))
            .unwrap_or(("", ""));
        let artist = if missing(&t.artist) {
            a.trim()
        } else {
            &t.artist
        };
        let title = if missing(&t.title) {
            b.trim()
        } else {
            &t.title
        };
        if key(artist).is_empty() || key(title).is_empty() {
            return None;
        }
        Some((artist.into(), title.into()))
    }
    fn lookup(&self, t: &mut Track, name: &str) -> Result<Option<Vec<u8>>> {
        let Some((artist, title)) = self.terms(t, name) else {
            return Ok(None);
        };
        let query = json!({"artist":artist,"title":title,"duration":t.duration.round() as u64,
 "album":if missing(&t.album){""}else{&t.album},"cover":t.art=="/covers/fallback.svg"})
        .to_string();
        let hit: Value =
            serde_json::from_slice(&fetch(&self.endpoint, Some(&query), 3 * 1024 * 1024)?)?;
        if hit.is_null() {
            return Ok(None);
        }
        let field = |k: &str| hit[k].as_str().unwrap_or("").trim().to_owned();
        ensure!(
            key(&field("artist")) == key(&artist) && key(&field("title")) == key(&title),
            "Unexpected result"
        );
        for (value, k) in [
            (&mut t.artist, "artist"),
            (&mut t.title, "title"),
            (&mut t.album, "album"),
        ] {
            if missing(value) && !missing(&field(k)) {
                *value = field(k)
            }
        }
        import::Metadata {
            artist: Some(t.artist.clone()),
            title: Some(t.title.clone()),
            album: Some(t.album.clone()),
        }
        .validate()?;
        Ok(hit["cover"]
            .as_str()
            .and_then(|v| base64::engine::general_purpose::STANDARD.decode(v).ok()))
    }
}
fn cover(folder: &Path, bytes: &[u8]) -> Result<PathBuf> {
    fs::create_dir_all(folder)?;
    let input = folder.join("input");
    fs::write(&input, bytes)?;
    let output = folder.join("cover.webp");
    library::convert_cover(&input, &output)?;
    Ok(output)
}
// A snapshot taken before the library query prevents losing a completion
// between reading a track and serializing its old metadata.
static PENDING: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
pub(super) fn pending() -> bool {
    PENDING.load(std::sync::atomic::Ordering::Acquire) != 0
}
struct Pending;
impl Drop for Pending {
    fn drop(&mut self) {
        PENDING.fetch_sub(1, std::sync::atomic::Ordering::Release);
    }
}

pub(super) fn enqueue(app: App, mut track: Track, name: String) {
    let Ok(Some((rules, true))) = installed(&app) else {
        return;
    };
    if track.art != "/covers/fallback.svg"
        && [&track.artist, &track.title, &track.album]
            .iter()
            .all(|v| !missing(v))
    {
        return;
    }
    PENDING.fetch_add(1, std::sync::atomic::Ordering::Release);
    let pending = Pending;
    tokio::spawn(async move {
        let _pending = pending;
        let Ok(_worker) = WORKERS.acquire().await else {
            return;
        };
        if !matches!(installed(&app), Ok(Some((_, true)))) {
            return;
        }
        let expected = library::revision(&track);
        let folder = app.config.root.join("admin-cover").join(token());
        let staging = Staging(folder.clone());
        let Ok(Ok((updated, image))) = tokio::task::spawn_blocking(move || -> Result<_> {
            let bytes = rules.lookup(&mut track, &name)?;
            let image = bytes
                .filter(|_| track.art == "/covers/fallback.svg")
                .and_then(|u| cover(&folder, &u).ok());
            Ok((track, image))
        })
        .await
        else {
            return;
        };
        let _staging = staging;
        let _lock = app.library_gate.lock().await;
        if !matches!(installed(&app), Ok(Some((_, true))))
            || !matches!(app.db.catalog_track(&updated.id),Ok(Some(ref current)) if library::revision(current)==expected)
        {
            return;
        }
        let save = || -> Result<()> {
            let mut t = updated;
            if let Some(path) = image {
                let hash = format!("{:x}", Sha256::digest(fs::read(&path)?));
                let dest = app.config.root.join("covers").join(format!("{hash}.webp"));
                if !dest.exists() {
                    fs::rename(path, dest)?
                }
                t.art = format!("/covers/{hash}.webp");
            }
            if library::revision(&t) != expected {
                app.db.edit_track(&t)?
            }
            Ok(())
        };
        if save().is_err() {
            tracing::warn!(event = "autofill_save_failed")
        }
    });
}
