//! Downloadable, data-only catalogue adapter. Never execute remote code.
use super::*;
use anyhow::Context;
use rusqlite::OptionalExtension;
use serde_json::Value;
use std::{fs, io::Write, path::Path, process::Command};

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
        cmd.args([
            "-H",
            "Content-Type: application/json",
            "--data-binary",
            "@-",
        ]);
        ensure!(q.len() <= 8192, "Query too large");
    }
    let mut child = cmd
        .arg(url)
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .spawn()?;
    if let Some(mut stdin) = child.stdin.take()
        && let Some(q) = query
    {
        let _ = stdin.write_all(q.as_bytes());
    }
    let out = child.wait_with_output()?;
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
pub(super) fn rao(app: &App) -> bool {
    app.db
        .connection
        .lock()
        .unwrap()
        .query_row("SELECT rao FROM extensions WHERE id=1", [], |r| r.get(0))
        .unwrap_or(false)
}
fn balance(app: &App) -> (String, i64, String) {
    app.db
        .connection
        .lock()
        .unwrap()
        .query_row(
            "SELECT state,remaining,code FROM extensions WHERE id=1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .unwrap_or_default()
}
pub(super) fn fields_enabled(app: &App) -> bool {
    rao(app) || matches!(installed(app), Ok(Some((_, true))))
}
fn access(app: &App) -> Result<String> {
    Ok(app.db.connection.lock().unwrap().query_row(
        "SELECT access FROM extensions WHERE id=1",
        [],
        |r| r.get(0),
    )?)
}
fn save_quota(app: &App, v: &Value) -> Result<()> {
    let state = v["state"].as_str().context("missing state")?;
    let left = v["remaining"].as_i64().context("missing balance")?;
    let rev = v["rev"].as_i64().context("missing revision")?;
    let code = v["code"].as_str().unwrap_or_default();
    ensure!(
        matches!(state, "approved" | "empty" | "pending" | "denied" | "new")
            && (0..=1000).contains(&left)
            && (state == "approved") == (left > 0)
            && code.len() <= 64
            && code
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c)),
        "Invalid balance"
    );
    app.db.connection.lock().unwrap().execute(
        "UPDATE extensions SET state=?1,remaining=?2,rev=?3,code=?4 WHERE id=1 AND rev<=?3",
        rusqlite::params![state, left, rev, code],
    )?;
    Ok(())
}
fn sync_grant(app: &App, start: bool) -> Result<()> {
    let q = json!({"action":if start{"grant_start"}else{"grant_status"},"access":access(app)?})
        .to_string();
    let v: Value = serde_json::from_slice(&fetch(LINK, Some(&q), 8192)?)?;
    if v["state"] == "approved" && !matches!(installed(app)?, Some((_, true))) {
        let bytes = fetch(PACKAGE, None, 16384)?;
        verify(&bytes)?;
        app.db.connection.lock().unwrap().execute(
            "INSERT OR REPLACE INTO metadata_extension VALUES(1,?1,1)",
            [bytes],
        )?;
    }
    save_quota(app, &v)
}
fn state(app: &App) -> Response {
    let (grant, remaining, code) = balance(app);
    match installed(app) {
        Ok(row) => Json(json!({"grant":grant,"remaining":remaining,"code":code,"rao":rao(app),"link":auth(app).0,"installed":row.is_some(),"search_mode":search_mode(),"enabled":row.is_some_and(|(_,on)|on)}))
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
async fn queue_status(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(response) = library::guard(&app, &headers, false) {
        return response;
    }
    let queue = status(&app, None);
    let active = pending() || queue["pending"] != 0;
    Json(json!({"recognition":queue, "autofill_pending":active})).into_response()
}
async fn get_state(State(app): State<App>, headers: HeaderMap) -> Response {
    library::guard(&app, &headers, false).unwrap_or_else(|| state(&app))
}
#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Action {
    Install,
    Rao,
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
        Action::Rao => app
            .db
            .connection
            .lock()
            .unwrap()
            .execute("UPDATE extensions SET rao=1 WHERE id=1", []),
        Action::Install => {
            let copy = app.clone();
            return if matches!(
                tokio::task::spawn_blocking(move || sync_grant(&copy, true)).await,
                Ok(Ok(()))
            ) {
                state(&app)
            } else {
                failure()
            };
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
    Router::new()
        .route("/admin/api/autofill/status", get(queue_status))
        .route("/admin/api/autofill/link", post(link))
        .route("/admin/api/autofill", get(get_state).post(change))
}
fn missing(s: &str) -> bool {
    s.trim().is_empty() || s == "Без названия"
}
fn artist_key(s: &str) -> String {
    let normalized = key(s);
    if normalized.is_empty() && !missing(s) && !s.chars().any(char::is_control) {
        return s.trim().to_owned();
    }
    normalized
}

fn key(s: &str) -> String {
    s.to_lowercase()
        .chars()
        .filter(|c| c.is_alphanumeric())
        .collect()
}
#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
pub(super) struct Cue {
    pub fields: [String; 7],
    pub start: Option<i64>,
    pub seconds: i64,
}
#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
pub(super) struct Programme {
    pub kind: String,
    pub version: String,
    pub cues: Vec<Cue>,
}
impl Programme {
    pub fn valid(&self, duration: f64) -> bool {
        let clean = |s: &String| s.len() <= 1024 && !s.chars().any(char::is_control);
        let limit = duration.ceil() as i64;
        matches!(self.kind.as_str(), "show" | "ad")
            && clean(&self.version)
            && self.cues.len() <= 200
            && self.cues.iter().all(|c| {
                c.fields.iter().all(clean)
                    && (!c.fields[0].trim().is_empty() || !c.fields[1].trim().is_empty())
                    && c.seconds > 0
                    && c.seconds <= limit
                    && (0..=limit - c.seconds).contains(&c.start.unwrap_or(0))
            })
    }
}
#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
pub(crate) struct ReportFields {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(super) programme: Option<Programme>,
    work: String,
    recording: String,
    composer: String,
    lyricist: String,
    genre: String,
    producer: String,
    #[serde(skip)]
    label: String,
}
impl ReportFields {
    pub(super) fn editor(&self) -> Value {
        json!({"work":self.work,"recording":self.recording,"composer":self.composer,
            "lyricist":self.lyricist,"genre":self.genre,"producer":self.producer,"label":self.label,"programme":self.programme})
    }
    fn fields(&mut self) -> [&mut String; 7] {
        [
            &mut self.work,
            &mut self.recording,
            &mut self.composer,
            &mut self.lyricist,
            &mut self.genre,
            &mut self.producer,
            &mut self.label,
        ]
    }
    pub(super) fn validate(&mut self) -> Result<()> {
        for field in self.fields() {
            ensure!(
                field.len() <= 1024 && !field.chars().any(char::is_control),
                "Invalid report field"
            );
            *field = field.trim().to_owned();
        }
        Ok(())
    }
    fn merge(&mut self, mut incoming: Self, overwrite: bool) {
        for (old, new) in self.fields().into_iter().zip(incoming.fields()) {
            if !new.is_empty() && (overwrite || old.is_empty()) {
                *old = std::mem::take(new);
            }
        }
    }
}
pub(super) fn complete(app: &App, track: &Track) -> bool {
    if track.art == "/covers/fallback.svg"
        || [&track.artist, &track.title, &track.album]
            .iter()
            .any(|v| missing(v))
    {
        return false;
    }
    let f = report(app, &track.id);
    if f.programme.is_some() {
        return false;
    }
    [
        &f.work,
        &f.recording,
        &f.composer,
        &f.lyricist,
        &f.genre,
        &f.producer,
    ]
    .iter()
    .all(|v| !missing(v))
}

static SEARCH_MODE: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);
fn search_mode() -> Option<&'static str> {
    match SEARCH_MODE.load(std::sync::atomic::Ordering::Relaxed) {
        1 => Some("basic"),
        2 => Some("extended"),
        _ => None,
    }
}
pub(super) fn enabled(app: &App) -> bool {
    matches!(installed(app), Ok(Some((_, true)))) && balance(app).1 > 0
}
pub(super) fn report(app: &App, id: &str) -> ReportFields {
    app.db
        .connection
        .lock()
        .unwrap()
        .query_row(
            "SELECT fields,coalesce(label,'') FROM track_report_fields LEFT JOIN track_label_hints USING(track_id) WHERE track_id=?1",
            [id],
 |row| Ok((row.get::<_,String>(0)?,row.get::<_,String>(1)?)),
        ).ok().and_then(|(raw,label)| {
            let mut fields:ReportFields=serde_json::from_str(&raw).ok()?;
            fields.label=label;
            Some(fields)
        })
        .unwrap_or_default()
}
pub(super) fn report_revision(report: &ReportFields) -> String {
    format!(
        "{:x}",
        Sha256::digest(serde_json::to_vec(report).expect("Report serialization"))
    )
}
pub(super) fn refresh(app: &App, id: &str) -> Result<bool> {
    let mut db = app.db.connection.lock().unwrap();
    let tx = db.transaction()?;
    if tx.execute(
        "INSERT OR IGNORE INTO metadata_queue(track_id,due) VALUES(?1,unixepoch())",
        [id],
    )? == 0
    {
        return Ok(false);
    }
    tx.execute("INSERT INTO metadata_refresh(track_id) VALUES(?1)", [id])?;
    tx.commit()?;
    Ok(true)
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
        if artist_key(artist).is_empty() || key(title).is_empty() {
            return None;
        }
        Some((artist.into(), title.into()))
    }
    fn lookup(
        &self,
        t: &mut Track,
        name: &str,
        app: &App,
        input: Option<fs::File>,
        overwrite: bool,
    ) -> Result<(Option<Vec<u8>>, ReportFields)> {
        let (artist, title) = self.terms(t, name).unwrap_or_default();
        let fp = input.and_then(|f| fingerprint(f).ok()).unwrap_or_default();
        let hint = name
            .rsplit(['/', '\\'])
            .next()
            .and_then(|s| Path::new(s).file_stem())
            .and_then(|s| s.to_str())
            .unwrap_or_default()
            .chars()
            .filter(|c| !c.is_control())
            .take(360)
            .collect::<String>();
        if fp.is_empty() && artist.is_empty() && hint.is_empty() {
            return Ok((None, ReportFields::default()));
        }
        let (state, credential) = auth(app);
        ensure!(
            state != "required" && state != "pending",
            "Connection required"
        );
        let mut query = json!({"artist":artist,"title":title,"duration":(t.duration.round() as u64).max(1),
        "report":true,"album":if overwrite || missing(&t.album){""}else{&t.album},"cover":overwrite || t.art=="/covers/fallback.svg","fingerprint":fp,"token":credential,
        "artist_tag":!overwrite && !missing(&t.artist),"title_tag":!overwrite && !missing(&t.title)});
        query["async"] = json!(true);
        query["hint"] = json!(hint);
        if query.to_string().len() > 7900 {
            query["hint"] = json!("");
        }
        let job = app
            .db
            .connection
            .lock()
            .unwrap()
            .query_row(
                "SELECT job FROM recognition_jobs WHERE track_id=?1",
                [&t.id],
                |r| r.get::<_, String>(0),
            )
            .optional()?
            .unwrap_or_else(|| t.id.clone());
        query["access"] = json!(access(app)?);
        query["job"] = json!(job);
        if overwrite {
            query["refresh"] = json!(job);
        }
        if query.to_string().len() > 8192 {
            query["artist"] = json!("");
            query["title"] = json!("");
            query["album"] = json!("");
        }
        let body = query.to_string();
        let mut polls = 0;
        let hit = loop {
            let response: Value =
                serde_json::from_slice(&fetch(&self.endpoint, Some(&body), 3 * 1024 * 1024)?)?;
            if response["pending"] != true {
                break response;
            }
            polls += 1;
            ensure!(polls < 12, "Catalogue timeout");
            std::thread::sleep(Duration::from_secs(2));
        };
        if hit["quota"].is_object() {
            save_quota(app, &hit["quota"])?;
        }
        if hit["authorization"] == true {
            app.db.connection.lock().unwrap().execute(
                "INSERT OR REPLACE INTO metadata_link VALUES(1,'required','')",
                [],
            )?;
            anyhow::bail!("Connection required")
        }
        match hit["search_mode"].as_str() {
            Some("basic") => SEARCH_MODE.store(1, std::sync::atomic::Ordering::Relaxed),
            Some("extended") => SEARCH_MODE.store(2, std::sync::atomic::Ordering::Relaxed),
            _ => {}
        }
        if hit.is_null() || hit["no_match"] == true {
            return Ok((None, ReportFields::default()));
        }
        let field = |k: &str| hit[k].as_str().unwrap_or("").trim().to_owned();
        let matched_artist = artist_key(&field("artist"));
        let matched_title = key(&field("title"));
        let identified = (hit["recognized"] == true && !fp.is_empty())
            || (hit["catalog_verified"] == true && (!artist.is_empty() || !hint.is_empty()))
            || (matched_artist == artist_key(&artist) && matched_title == key(&title));
        if !identified || matched_artist.is_empty() || matched_title.is_empty() {
            tracing::warn!("Rejected catalogue result, skipping automatic retries");
            return Ok((None, ReportFields::default()));
        }
        for (value, k) in [
            (&mut t.artist, "artist"),
            (&mut t.title, "title"),
            (&mut t.album, "album"),
        ] {
            if (overwrite || missing(value)) && !missing(&field(k)) {
                *value = field(k)
            }
        }
        import::Metadata {
            artist: Some(t.artist.clone()),
            title: Some(t.title.clone()),
            album: Some(t.album.clone()),
        }
        .validate()?;
        let mut report: ReportFields =
            serde_json::from_value(hit.get("report").cloned().unwrap_or_else(|| json!({})))?;
        report.programme = None;
        report.label = field("label_hint");
        report.validate()?;
        Ok((
            hit["cover"]
                .as_str()
                .and_then(|v| base64::engine::general_purpose::STANDARD.decode(v).ok()),
            report,
        ))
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

struct Match {
    metadata: Track,
    report: ReportFields,
    overwrite: bool,
    image: Option<PathBuf>,
    _staging: Staging,
}

pub(super) struct Search {
    result: tokio::sync::oneshot::Receiver<Match>,
    _pending: Pending,
}

pub(super) fn start(app: &App, track: &Track, name: &str, path: &Path) -> Option<Search> {
    if !enabled(app) {
        return None;
    }
    start_search(app, track, name, path, false)
}
fn start_search(
    app: &App,
    track: &Track,
    name: &str,
    path: &Path,
    overwrite: bool,
) -> Option<Search> {
    let (rules, true) = installed(app).ok()?? else {
        return None;
    };
    let input = fs::File::open(path).ok();
    let (sender, result) = tokio::sync::oneshot::channel();
    let mut track = track.clone();
    let name = name.to_owned();
    let app = app.clone();
    PENDING.fetch_add(1, std::sync::atomic::Ordering::Release);
    tokio::spawn(async move {
        let Ok(_worker) = WORKERS.acquire().await else {
            return;
        };
        if sender.is_closed() || !matches!(installed(&app), Ok(Some((_, true)))) {
            return;
        }
        let folder = app.config.root.join("admin-cover").join(token());
        let work = tokio::task::spawn_blocking(move || -> Result<Match> {
            let staging = Staging(folder.clone());
            let (bytes, report) = rules.lookup(&mut track, &name, &app, input, overwrite)?;
            let image = bytes
                .filter(|_| overwrite || track.art == "/covers/fallback.svg")
                .map(|u| cover(&folder, &u))
                .transpose()?;
            Ok(Match {
                metadata: track,
                report,
                overwrite,
                image,
                _staging: staging,
            })
        })
        .await;
        if let Ok(Ok(found)) = work {
            let _ = sender.send(found);
        }
    });
    Some(Search {
        result,
        _pending: Pending,
    })
}

impl Search {
    // Called on the blocking import worker only after the audio has committed.
    pub(super) fn finish(mut self, app: &App, track: &mut Track) {
        use tokio::sync::oneshot::error::TryRecvError;
        match self.result.try_recv() {
            Ok(found) => {
                let _guard = app.library_gate.blocking_lock();
                found.apply(app, track);
            }
            Err(TryRecvError::Empty) => {
                let app = app.clone();
                let mut track = track.clone();
                tokio::spawn(async move {
                    let _pending = self._pending;
                    if let Ok(found) = self.result.await {
                        let _ = tokio::task::spawn_blocking(move || {
                            let _guard = app.library_gate.blocking_lock();
                            found.apply(&app, &mut track);
                        })
                        .await;
                    } else {
                        defer(&app, &track.id)
                    }
                });
            }
            Err(TryRecvError::Closed) => defer(app, &track.id),
        }
    }
}

impl Match {
    fn apply(self, app: &App, track: &mut Track) {
        let expected = library::revision(track);
        if !matches!(installed(app), Ok(Some((_, true))))
            || !matches!(app.db.catalog_track(&track.id),Ok(Some(ref current)) if library::revision(current)==expected)
        {
            return defer(app, &track.id);
        }
        let mut updated = self.metadata;
        updated.duration = track.duration;
        if let Some(path) = self.image {
            let save = || -> Result<String> {
                let hash = format!("{:x}", Sha256::digest(fs::read(&path)?));
                let dest = app.config.root.join("covers").join(format!("{hash}.webp"));
                if !dest.exists() {
                    fs::rename(path, dest)?
                }
                Ok(format!("/covers/{hash}.webp"))
            };
            match save() {
                Ok(art) => updated.art = art,
                Err(_) => return defer(app, &track.id),
            }
        }
        let mut fields = report(app, &track.id);
        if fields.programme.is_some() {
            return done(app, &track.id);
        }
        fields.merge(self.report, self.overwrite);
        let Ok(raw) = serde_json::to_string(&fields) else {
            return defer(app, &track.id);
        };
        let audio = app.config.root.join(&track.path);
        let staged = self._staging.0.join("tagged.mp3");
        let backup = self._staging.0.join("previous.mp3");
        let picture = updated
            .art
            .strip_prefix("/covers/")
            .filter(|name| {
                name.ends_with(".webp")
                    && name[..name.len() - 5]
                        .bytes()
                        .all(|b| b.is_ascii_hexdigit())
            })
            .map(|name| app.config.root.join("covers").join(name));
        let tag_result = || -> Result<()> {
            fs::create_dir_all(&self._staging.0)?;
            write_tags(&audio, &staged, &updated, &fields, picture.as_deref())?;
            fs::hard_link(&audio, &backup)?;
            fs::rename(&staged, &audio)?;
            Ok(())
        };
        if let Err(error) = tag_result() {
            tracing::warn!(%error, "Could not write MP3 metadata");
            return defer(app, &track.id);
        }
        if app
            .db
            .edit_track_with_hint(
                &updated,
                Some(&raw),
                (!fields.label.is_empty()).then_some(fields.label.as_str()),
            )
            .is_err()
        {
            if let Err(error) = fs::rename(&backup, &audio) {
                tracing::error!(%error, "Could not restore MP3 after metadata transaction");
            }
            return defer(app, &track.id);
        }
        *track = updated;
        done(app, &track.id);
    }
}
fn write_tags(
    input: &Path,
    output: &Path,
    track: &Track,
    fields: &ReportFields,
    cover: Option<&Path>,
) -> Result<()> {
    let mut command = std::process::Command::new("timeout");
    command
        .args([
            "30",
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
        ])
        .arg(input);
    if let Some(cover) = cover {
        command
            .args(["-protocol_whitelist", "file,pipe", "-i"])
            .arg(cover);
    }
    command.args(["-map", "0:a:0", "-c:a", "copy", "-map_metadata", "0"]);
    if cover.is_some() {
        command.args([
            "-map",
            "1:v:0",
            "-c:v",
            "mjpeg",
            "-disposition:v:0",
            "attached_pic",
            "-metadata:s:v:0",
            "comment=Cover (front)",
        ]);
    } else {
        command.args(["-map", "0:v?", "-c:v", "copy"]);
    }
    for (key, value) in [
        ("artist", &track.artist),
        ("title", &track.title),
        ("album", &track.album),
        ("RAO_WORK", &fields.work),
        ("RAO_RECORDING", &fields.recording),
        ("composer", &fields.composer),
        ("lyricist", &fields.lyricist),
        ("genre", &fields.genre),
        ("RAO_PHONOGRAM_PRODUCER", &fields.producer),
    ] {
        if !missing(value) {
            command.args(["-metadata", &format!("{key}={value}")]);
        }
    }
    let status = command
        .args(["-id3v2_version", "3", "-write_xing", "0", "-f", "mp3"])
        .arg(output)
        .output()?;
    ensure!(status.status.success(), "MP3 tag writer failed");
    let before = fs::read(input)?;
    let after = fs::read(output)?;
    let left = crate::mp3::scan(&before)?;
    let right = crate::mp3::scan(&after)?;
    ensure!(
        left.frames.len() == right.frames.len()
            && left
                .frames
                .iter()
                .zip(right.frames.iter())
                .all(|(a, b)| before[a.clone()] == after[b.clone()]),
        "MP3 audio frames changed during tag write"
    );
    Ok(())
}
fn defer(app: &App, id: &str) {
    let _=app.db.connection.lock().unwrap().execute("UPDATE metadata_queue SET due=unixepoch()+min(900,15*(1<<min(6,attempts))),attempts=attempts+1 WHERE track_id=?1",[id]);
}
fn done(app: &App, id: &str) {
    let _ = app
        .db
        .connection
        .lock()
        .unwrap()
        .execute("DELETE FROM metadata_queue WHERE track_id=?1", [id]);
}
pub(super) fn status(app: &App, id: Option<&str>) -> Value {
    let (grant, left, _) = balance(app);
    let automatic = matches!(installed(app), Ok(Some((_, true))));
    let db = app.db.connection.lock().unwrap();
    let mut tracks = std::collections::BTreeMap::new();
    let mut waiting = 0;
    if left > 0
        && let Ok(mut statement) = db.prepare(
            "SELECT track_id, attempts>0 AND due>unixepoch() FROM metadata_queue
         WHERE (?1 IS NULL OR track_id=?1)
         AND EXISTS(SELECT 1 FROM metadata_extension WHERE enabled=1)",
        )
        && let Ok(rows) =
            statement.query_map([id], |r| Ok((r.get::<_, String>(0)?, r.get::<_, bool>(1)?)))
    {
        for (key, delayed) in rows.flatten() {
            if delayed {
                waiting += 1;
            }
            tracks.insert(key, if delayed { "waiting" } else { "searching" });
        }
    }
    drop(db);
    json!({"rao":rao(app),"automatic":automatic,"grant":grant,"remaining":left,"pending":tracks.len(),"waiting":waiting,"link":auth(app).0,"tracks":tracks})
}
pub(crate) async fn retry(app: App) {
    let _ = app.db.connection.lock().unwrap().execute(
        "UPDATE metadata_queue SET due=unixepoch() WHERE attempts=0",
        [],
    );
    let mut next = std::time::Instant::now();
    loop {
        tokio::time::sleep(Duration::from_secs(2)).await;
        let (grant, left, _) = balance(&app);
        if grant == "pending"
            && std::time::Instant::now() >= next
            && let Ok(_permit) = INSTALL.try_acquire()
        {
            let copy = app.clone();
            let _ = tokio::task::spawn_blocking(move || sync_grant(&copy, false)).await;
            next = std::time::Instant::now() + Duration::from_secs(10);
        }
        if left <= 0 {
            continue;
        }
        let item:Option<(String,bool)>=app.db.connection.lock().unwrap().query_row("SELECT track_id,EXISTS(SELECT 1 FROM metadata_refresh WHERE metadata_refresh.track_id=metadata_queue.track_id) FROM metadata_queue WHERE due<=unixepoch() AND EXISTS(SELECT 1 FROM metadata_extension WHERE enabled=1) ORDER BY due LIMIT 1",[],|r|Ok((r.get(0)?,r.get(1)?))).ok();
        let Some((id, overwrite)) = item else {
            continue;
        };
        if auth(&app).0 == "required" || auth(&app).0 == "pending" {
            continue;
        }
        let mut track = match app.db.catalog_track(&id) {
            Ok(Some(t)) => t,
            Ok(None) => {
                done(&app, &id);
                continue;
            }
            Err(_) => {
                defer(&app, &id);
                continue;
            }
        };
        let name = app
            .db
            .source_filename(&id)
            .ok()
            .flatten()
            .unwrap_or_else(|| "upload.mp3".into());
        let path = app.config.root.join(&track.path);
        if let Some(search) = start_search(&app, &track, &name, &path, overwrite) {
            let _guard = search._pending;
            let result = search.result.await;
            match result {
                Ok(found) => {
                    let app = app.clone();
                    let _ = tokio::task::spawn_blocking(move || {
                        let _lock = app.library_gate.blocking_lock();
                        found.apply(&app, &mut track);
                    })
                    .await;
                }
                Err(_) => defer(&app, &id),
            }
        } else if matches!(installed(&app), Ok(Some((_, true)))) {
            done(&app, &id)
        }
    }
}
const LINK: &str = "https://api.cinemaprompt.ru/v1/link";

fn auth(app: &App) -> (String, String) {
    app.db
        .connection
        .lock()
        .unwrap()
        .query_row(
            "SELECT state,credential FROM metadata_link WHERE id=1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .unwrap_or_default()
}
async fn link(State(app): State<App>, headers: HeaderMap, Json(action): Json<String>) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Ok(_permit) = INSTALL.try_acquire() else {
        return library::busy();
    };
    let (state, credential) = auth(&app);
    if !matches!(installed(&app), Ok(Some((_, true))))
        || !matches!(
            (action.as_str(), state.as_str()),
            ("start", "required") | ("status", "pending")
        )
    {
        return failure();
    }
    let q = json!({"action":action,"token":credential}).to_string();
    let Ok(Ok(reply)) = tokio::task::spawn_blocking(move || -> Result<Value> {
        Ok(serde_json::from_slice(&fetch(LINK, Some(&q), 8192)?)?)
    })
    .await
    else {
        return failure();
    };
    let (status, secret, url) = if action == "start" {
        let Some(token) = reply["token"].as_str() else {
            return failure();
        };
        let Some(url) = reply["url"].as_str().filter(|u| u.starts_with("https://")) else {
            return failure();
        };
        ("pending", token, url)
    } else {
        match reply["state"].as_str() {
            Some("approved") => ("approved", credential.as_str(), ""),
            Some("pending") => ("pending", credential.as_str(), ""),
            _ => ("required", "", ""),
        }
    };
    let db = app.db.connection.lock().unwrap();
    if db
        .execute(
            "INSERT OR REPLACE INTO metadata_link VALUES(1,?1,?2)",
            [status, secret],
        )
        .is_err()
    {
        return failure();
    }
    if status == "approved" {
        let _ = db.execute(
            "UPDATE metadata_queue SET due=unixepoch() WHERE attempts>0",
            [],
        );
    }
    Json(json!({"link":status,"url":url})).into_response()
}
fn fingerprint(input: fs::File) -> Result<String> {
    let out = Command::new("timeout")
        .args([
            "--kill-after=2",
            "25",
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "pipe",
            "-format_whitelist",
            "mp3,flac",
            "-threads",
            "1",
            "-i",
            "pipe:0",
            "-map",
            "0:a:0",
            "-t",
            "120",
            "-ar",
            "11025",
            "-ac",
            "1",
            "-f",
            "chromaprint",
            "-fp_format",
            "base64",
            "pipe:1",
        ])
        .stdin(input)
        .output()?;
    ensure!(out.status.success(), "Fingerprint generation failed");
    Ok(String::from_utf8(out.stdout)?.trim().to_owned())
}

#[test]
fn label_is_only_a_hint() {
    let mut old: ReportFields =
        serde_json::from_value(json!({"isrc":"legacy","producer":"Verified"})).unwrap();
    old.merge(
        ReportFields {
            label: "Example".into(),
            ..Default::default()
        },
        true,
    );
    assert_eq!(old.editor()["producer"], "Verified");
    assert_eq!(old.editor()["label"], "Example");
    let stored = serde_json::to_value(old).unwrap();
    assert!(stored.get("label").is_none() && stored.get("isrc").is_none());
}

#[test]
fn symbolic_artists_are_distinct() {
    assert_eq!(artist_key(" ##### "), "#####");
    assert_ne!(artist_key("#####"), artist_key("####"));
    assert_ne!(artist_key("#####"), artist_key(""));
    assert_eq!(artist_key("   "), "");
    assert_eq!(artist_key("AC/DC"), "acdc");
}
