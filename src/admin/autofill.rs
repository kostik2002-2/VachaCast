//! Downloadable, data-only catalogue adapter. Never execute remote code.
use super::*;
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
    fetch_inner(url, query, limit, None)
}
fn fetch_inner(
    url: &str,
    query: Option<&str>,
    limit: usize,
    header: Option<&Path>,
) -> Result<Vec<u8>> {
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
    if let Some(file) = header {
        let mut arg = std::ffi::OsString::from("@");
        arg.push(file);
        cmd.arg("--header").arg(arg);
    }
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
fn state(app: &App) -> Response {
    match installed(app) {
        Ok(row) => Json(json!({"link":auth(app).0,"installed":row.is_some(),"enabled":row.is_some_and(|(_,on)|on)}))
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
    Router::new()
        .route("/admin/api/autofill/link", post(link))
        .route("/admin/api/autofill", get(get_state).post(change))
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
#[derive(Default, Deserialize, Serialize)]
#[serde(default)]
pub(crate) struct ReportFields {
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
            "lyricist":self.lyricist,"genre":self.genre,"producer":self.producer,"label":self.label})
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
pub(super) fn enabled(app: &App) -> bool {
    matches!(installed(app), Ok(Some((_, true))))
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
        if key(artist).is_empty() || key(title).is_empty() {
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
        if fp.is_empty() && artist.is_empty() {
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
        let header = app.config.root.join(".catalog-header");
        let private = header.try_exists()?;
        if private {
            query["async"] = json!(true);
            if overwrite {
                query["refresh"] = json!(token());
            }
        }
        if query.to_string().len() > 8192 {
            query["artist"] = json!("");
            query["title"] = json!("");
            query["album"] = json!("");
        }
        let body = query.to_string();
        let mut polls = 0;
        let hit = loop {
            let response: Value = serde_json::from_slice(&fetch_inner(
                &self.endpoint,
                Some(&body),
                3 * 1024 * 1024,
                private.then_some(header.as_path()),
            )?)?;
            if !private || response["pending"] != true {
                break response;
            }
            polls += 1;
            ensure!(polls < 12, "Catalogue timeout");
            std::thread::sleep(Duration::from_secs(2));
        };
        if hit["authorization"] == true {
            app.db.connection.lock().unwrap().execute(
                "INSERT OR REPLACE INTO metadata_link VALUES(1,'required','')",
                [],
            )?;
            anyhow::bail!("Connection required")
        }
        if hit.is_null() {
            return Ok((None, ReportFields::default()));
        }
        let field = |k: &str| hit[k].as_str().unwrap_or("").trim().to_owned();
        ensure!(
            (hit["recognized"] == true && !fp.is_empty())
                || (key(&field("artist")) == key(&artist) && key(&field("title")) == key(&title)),
            "Unexpected result"
        );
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
                        let _guard = app.library_gate.lock().await;
                        found.apply(&app, &mut track);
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
        fields.merge(self.report, self.overwrite);
        let Ok(raw) = serde_json::to_string(&fields) else {
            return defer(app, &track.id);
        };
        if app
            .db
            .edit_track_with_hint(
                &updated,
                Some(&raw),
                (!fields.label.is_empty()).then_some(fields.label.as_str()),
            )
            .is_err()
        {
            return defer(app, &track.id);
        }
        *track = updated;
        done(app, &track.id);
    }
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
    let db = app.db.connection.lock().unwrap();
    let (count,waiting):(i64,i64)=db.query_row("SELECT count(*),coalesce(sum(attempts>0),0) FROM metadata_queue WHERE (?1 IS NULL OR track_id=?1) AND EXISTS(SELECT 1 FROM metadata_extension WHERE enabled=1)",[id],|r|Ok((r.get(0)?,r.get(1)?))).unwrap_or_default();
    drop(db);
    json!({"pending":count,"waiting":waiting,"link":auth(app).0})
}
pub(crate) async fn retry(app: App) {
    let _ = app.db.connection.lock().unwrap().execute(
        "UPDATE metadata_queue SET due=unixepoch() WHERE attempts=0",
        [],
    );
    loop {
        tokio::time::sleep(Duration::from_secs(2)).await;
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
            let _lock = app.library_gate.lock().await;
            match result {
                Ok(found) => found.apply(&app, &mut track),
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
