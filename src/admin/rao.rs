//! Station-local quarterly drafts. Generation never depends on module state.
use super::*;
use rusqlite::{Connection, OpenFlags};
use std::{
    fs,
    io::Write,
    os::unix::fs::{DirBuilderExt, OpenOptionsExt},
    path::Path,
};
mod xlsx;

#[derive(Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Details {
    user: String,
    station: String,
    number: String,
    date: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    advertising: Option<Box<Details>>,
}
impl Details {
    fn valid(&self, c: &Connection) -> Result<bool> {
        Ok([&self.user, &self.station, &self.number]
            .iter()
            .all(|v| v.chars().count() <= 240 && !v.chars().any(char::is_control))
            && (self.date.is_empty()
                || (self.date.len() == 10
                    && c.query_row("SELECT date(?1,'+0 days') IS ?1", [&self.date], |r| {
                        r.get::<_, bool>(0)
                    })?)))
    }
}

#[derive(Serialize, Debug)]
struct Quarter {
    id: String,
    from: String,
    until: String,
    start: i64,
    end: i64,
    expires: i64,
    delete_date: String,
    days: i64,
}

fn periods(c: &Connection, now: i64) -> Result<Vec<Quarter>> {
    let mut stmt=c.prepare("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<16),
    today(d) AS (SELECT date(?1,'unixepoch','+3 hours')),
    q(a) AS (SELECT date(d,'start of year',printf('%d months',3*((cast(strftime('%m',d) AS INTEGER)-1)/3-i))) FROM n,today),
    ranges(a,b,e) AS (SELECT a,date(a,'+3 months'),date(a,'start of year','+4 years') FROM q)
    SELECT strftime('%Y',a)||'-Q'||((cast(strftime('%m',a) AS INTEGER)-1)/3+1),a,date(b,'-1 day'),
    unixepoch(a,'-3 hours'),unixepoch(b,'-3 hours'),unixepoch(e,'-3 hours'),e,cast(julianday(e)-julianday(d) as integer)
    FROM ranges,today WHERE e>d ORDER BY a DESC")?;
    let rows = stmt.query_map([now], |r| {
        Ok(Quarter {
            id: r.get(0)?,
            from: r.get(1)?,
            until: r.get(2)?,
            start: r.get(3)?,
            end: r.get(4)?,
            expires: r.get(5)?,
            delete_date: r.get(6)?,
            days: r.get(7)?,
        })
    })?;
    Ok(rows.collect::<rusqlite::Result<_>>()?)
}
fn filename(q: &Quarter) -> String {
    format!("RAO-{}.xlsx", q.id)
}
fn directory(root: &Path) -> Result<PathBuf> {
    let dir = root.join("rao");
    if !dir.try_exists()? {
        fs::DirBuilder::new()
            .mode(0o700)
            .recursive(true)
            .create(&dir)?;
    }
    ensure!(
        dir.symlink_metadata()?.is_dir(),
        "Invalid archive directory"
    );
    Ok(dir)
}
fn atomic(path: &Path, write: impl FnOnce(&mut fs::File) -> Result<()>) -> Result<()> {
    let tmp = path.with_extension(format!("{}.tmp", token()));
    let mut f = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(&tmp)?;
    let result = (|| {
        write(&mut f)?;
        f.sync_all()?;
        fs::rename(&tmp, path)?;
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(tmp);
    }
    result
}
fn details(dir: &Path) -> Result<Details> {
    let p = dir.join("header.json");
    if !p.try_exists()? {
        return Ok(Details::default());
    }
    Ok(serde_json::from_slice(&fs::read(p)?)?)
}
fn rows(c: &Connection, q: &Quarter) -> Result<Vec<xlsx::Row>> {
    // One playout, regardless of parallel MP3 and HLS delivery. Attribute by start time.
    let mut stmt=c.prepare("SELECT t.artist,t.title,coalesce(f.fields,'{}'),
     max(1,round(t.duration)) AS seconds, count(*)
     FROM plays p JOIN tracks t ON t.id=p.track_id
     LEFT JOIN play_origins o ON o.play_id=p.id
     LEFT JOIN track_report_fields f ON f.track_id=p.track_id
     WHERE p.started>=?1 AND p.started<?2 AND p.ended>p.started AND t.duration>0
     AND coalesce(o.kind,'')<>'intro' AND NOT EXISTS(SELECT 1 FROM system_folders s WHERE s.kind='jingles' AND s.playlist_id=o.playlist_id)
     GROUP BY p.track_id,seconds")?;
    let mut data = Vec::new();
    let mut cursor = stmt.query([q.start, q.end])?;
    while let Some(r) = cursor.next()? {
        let artist: String = r.get(0)?;
        let title: String = r.get(1)?;
        let fields: serde_json::Value =
            serde_json::from_str(&r.get::<_, String>(2)?).unwrap_or_default();
        if let Some(value) = fields.get("programme").filter(|v| !v.is_null()) {
            let programme: autofill::Programme = serde_json::from_value(value.clone())?;
            let ad = programme.kind == "ad";
            for cue in programme.cues {
                let mut values = cue.fields;
                if ad {
                    let name = if values[0].is_empty() {
                        values[1].clone()
                    } else {
                        values[0].clone()
                    };
                    let authors = if values[2] == values[3] {
                        values[2].clone()
                    } else {
                        values[2..4]
                            .iter()
                            .filter(|v| !v.is_empty())
                            .cloned()
                            .collect::<Vec<_>>()
                            .join(", ")
                    };
                    values = [
                        title.clone(),
                        programme.version.clone(),
                        name,
                        authors,
                        String::new(),
                        String::new(),
                        String::new(),
                    ];
                }
                data.push(xlsx::Row {
                    ad,
                    fields: values,
                    seconds: cue.seconds,
                    count: r.get(4)?,
                });
            }
            continue;
        }
        let field = |k: &str| fields[k].as_str().unwrap_or("").trim().to_owned();
        let mut recording = field("recording");
        if recording.is_empty() && title != "Без названия" {
            recording = title;
        }
        data.push(xlsx::Row {
            ad: false,
            fields: [
                field("work"),
                recording,
                field("composer"),
                field("lyricist"),
                field("genre"),
                artist,
                field("producer"),
            ],
            seconds: r.get::<_, f64>(3)? as i64,
            count: r.get(4)?,
        });
    }
    data.sort_by(|a, b| (a.ad, &a.fields, a.seconds).cmp(&(b.ad, &b.fields, b.seconds)));
    data.dedup_by(|a, b| {
        if a.ad == b.ad && a.fields == b.fields && a.seconds == b.seconds {
            b.count += a.count;
            true
        } else {
            false
        }
    });
    data.sort_by_cached_key(|r| {
        (
            r.fields[0].is_empty(),
            r.fields[0].to_lowercase().replace('ё', "е"),
            r.fields[1].to_lowercase(),
            r.fields[5].to_lowercase(),
        )
    });
    Ok(data)
}
fn maintain(root: &Path, c: &Connection, now: i64) -> Result<()> {
    let dir = directory(root)?;
    let quarters = periods(c, now)?;
    for item in fs::read_dir(&dir)? {
        let item = item?;
        let name = item.file_name();
        let Some(id) = name
            .to_str()
            .and_then(|s| s.strip_prefix("RAO-"))
            .and_then(|s| s.strip_suffix(".xlsx"))
        else {
            continue;
        };
        let id = id.strip_prefix("ads-").unwrap_or(id);
        if let Some((y, n)) = id.split_once("-Q")
            && y.len() == 4
            && y.bytes().all(|b| b.is_ascii_digit())
            && matches!(n, "1" | "2" | "3" | "4")
            && y < &quarters.last().unwrap().id[..4]
        {
            fs::remove_file(item.path())?;
        }
    }
    let marker = dir.join("since");
    if !marker.try_exists()? {
        let first = c
            .query_row("SELECT min(started) FROM plays", [], |r| {
                r.get::<_, Option<f64>>(0)
            })?
            .map_or(now, |v| now.min(v as i64));
        atomic(&marker, |f| {
            write!(f, "{first}")?;
            Ok(())
        })?;
    }
    let since = fs::read_to_string(marker)?.parse::<i64>()?;
    let header = details(&dir)?;
    for q in quarters {
        let path = dir.join(filename(&q));
        if q.end <= since || path.try_exists()? {
            continue;
        }
        let active:bool=c.query_row("SELECT EXISTS(SELECT 1 FROM plays WHERE started>=?1 AND started<?2 AND status='playing')",[q.start,q.end],|r|r.get(0))?;
        ensure!(!active, "Waiting for a playout to finish");
        let (ads, tracks): (Vec<_>, Vec<_>) = rows(c, &q)?.into_iter().partition(|r| r.ad);
        let advertising = dir.join(format!("RAO-ads-{}.xlsx", q.id));
        if !ads.is_empty() {
            atomic(&advertising, |f| {
                xlsx::make(
                    f,
                    &q,
                    header.advertising.as_deref().unwrap_or(&header),
                    &ads,
                )
            })?;
        }
        atomic(&path, |f| xlsx::make(f, &q, &header, &tracks))?;
    }
    Ok(())
}
pub(crate) async fn worker(app: App) {
    loop {
        let root = app.config.root.clone();
        let path = app.db.database_path.clone();
        let result = tokio::task::spawn_blocking(move || -> Result<()> {
            let c = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
            c.busy_timeout(Duration::from_secs(3))?;
            maintain(&root, &c, crate::now() as i64)
        })
        .await;
        let wait = if matches!(result, Ok(Ok(()))) {
            let t = crate::now() as u64;
            (86400 - (t + 10800) % 86400).min(3600)
        } else {
            tracing::warn!(event = "quarterly_report_retry");
            60
        };
        tokio::time::sleep(Duration::from_secs(wait)).await;
    }
}
enum Action {
    List,
    Save(Details),
    File(String),
}
fn serve(root: &Path, action: Action) -> Result<Response> {
    let c = Connection::open_in_memory()?;
    let dir = directory(root)?;
    let periods = periods(&c, crate::now() as i64)?;
    match action {
        Action::File(id) => {
            let period = id.strip_prefix("ads-").unwrap_or(&id);
            let Some(q) = periods.iter().find(|q| q.id == period) else {
                return Ok(StatusCode::NOT_FOUND.into_response());
            };
            let name = if period == id {
                filename(q)
            } else {
                format!("RAO-ads-{}.xlsx", q.id)
            };
            let path = dir.join(&name);
            if !path.try_exists()? || !path.symlink_metadata()?.is_file() {
                return Ok(StatusCode::NOT_FOUND.into_response());
            }
            let file = tokio::fs::File::from_std(fs::File::open(path)?);
            let body = axum::body::Body::from_stream(tokio_util::io::ReaderStream::new(file));
            Ok((
                [
                    (
                        header::CONTENT_TYPE,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                            .to_owned(),
                    ),
                    (
                        header::CONTENT_DISPOSITION,
                        format!("attachment; filename=\"{name}\""),
                    ),
                ],
                body,
            )
                .into_response())
        }
        Action::Save(info) => {
            if !info.valid(&c)?
                || match &info.advertising {
                    Some(ad) => ad.advertising.is_some() || !ad.valid(&c)?,
                    None => false,
                }
            {
                return Ok(StatusCode::BAD_REQUEST.into_response());
            }
            atomic(&dir.join("header.json"), |f| {
                serde_json::to_writer(f, &info)?;
                Ok(())
            })?;
            Ok(StatusCode::NO_CONTENT.into_response())
        }
        Action::List => {
            let files: Vec<_> = periods
                .into_iter()
                .filter(|q| dir.join(filename(q)).is_file())
                .map(|q| {
                    let mut v = json!(q);
                    v["ads"] = json!(dir.join(format!("RAO-ads-{}.xlsx", q.id)).is_file());
                    v
                })
                .collect();
            Ok(Json(json!({"header":details(&dir)?,"files":files})).into_response())
        }
    }
}
async fn handle(app: App, h: HeaderMap, action: Action) -> Response {
    if let Some(r) = library::guard(&app, &h, matches!(action, Action::Save(_))) {
        return r;
    }
    if !autofill::enabled(&app) {
        return StatusCode::NOT_FOUND.into_response();
    }
    let root = app.config.root.clone();
    match tokio::task::spawn_blocking(move || serve(&root, action)).await {
        Ok(Ok(mut r)) if autofill::enabled(&app) => {
            r.headers_mut().insert(
                header::CACHE_CONTROL,
                HeaderValue::from_static("private, no-store"),
            );
            r
        }
        Ok(Ok(_)) => StatusCode::NOT_FOUND.into_response(),
        _ => StatusCode::INTERNAL_SERVER_ERROR.into_response(),
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route(
            "/admin/api/rao",
            get(|State(a), h: HeaderMap| handle(a, h, Action::List))
                .post(|State(a), h: HeaderMap, Json(v)| handle(a, h, Action::Save(v))),
        )
        .route(
            "/admin/api/rao/{id}",
            get(|State(a), h: HeaderMap, RoutePath(id)| handle(a, h, Action::File(id))),
        )
}
#[cfg(test)]
mod tests {
    use super::*;
    fn at(c: &Connection, s: &str) -> i64 {
        c.query_row("SELECT unixepoch(?1,'-3 hours')", [s], |r| r.get(0))
            .unwrap()
    }
    #[test]
    fn quarter_boundaries_and_retention() {
        let c = Connection::open_in_memory().unwrap();
        let p = periods(&c, at(&c, "2027-01-01")).unwrap();
        assert_eq!(p[0].id, "2026-Q4");
        assert_eq!(p[0].from, "2026-10-01");
        assert_eq!(p[0].until, "2026-12-31");
        assert_eq!(p[0].delete_date, "2030-01-01");
        assert_eq!(
            periods(&c, at(&c, "2026-12-31 23:59:59")).unwrap()[0].id,
            "2026-Q3"
        );
        let p = periods(&c, at(&c, "2029-12-02")).unwrap();
        assert_eq!(p.last().unwrap().days, 30);
        assert_eq!(p.last().unwrap().id, "2026-Q1");
        assert_eq!(
            periods(&c, at(&c, "2030-01-01"))
                .unwrap()
                .last()
                .unwrap()
                .id,
            "2027-Q1"
        );
    }
    #[test]
    fn archive_without_module() {
        let root = std::env::temp_dir().join(format!("rao-{}", token()));
        let c = Connection::open_in_memory().unwrap();
        c.execute_batch("CREATE TABLE plays(id INTEGER PRIMARY KEY,track_id TEXT,started REAL,ended REAL,status TEXT);
 CREATE TABLE play_origins(play_id INTEGER,playlist_id TEXT,kind TEXT);
 CREATE TABLE system_folders(kind TEXT,playlist_id TEXT);
 CREATE TABLE tracks(id TEXT,artist TEXT,title TEXT,duration REAL,enabled INTEGER);
 CREATE TABLE track_report_fields(track_id TEXT,fields TEXT);
 INSERT INTO system_folders VALUES('jingles','special');
 INSERT INTO tracks VALUES('t','Band & Co','Song',180,-1);
 INSERT INTO play_origins VALUES(2,'special','interval'),(3,'p','intro'),(4,'p','paired');").unwrap();
        let t = at(&c, "2026-10-02");
        for i in 1..=5 {
            c.execute(
                "INSERT INTO plays VALUES(?1,'t',?2,?2+35,?3)",
                rusqlite::params![
                    i,
                    t + i * 200,
                    if i == 5 { "interrupted" } else { "completed" }
                ],
            )
            .unwrap();
        }
        let now = at(&c, "2027-01-01");
        let p = periods(&c, now).unwrap();
        let data = rows(&c, &p[0]).unwrap();
        assert_eq!(data.len(), 1);
        assert_eq!((data[0].seconds, data[0].count), (180, 3));
        maintain(&root, &c, now).unwrap();
        let path = root.join("rao/RAO-2026-Q4.xlsx");
        let raw = fs::read(&path).unwrap();
        assert!(raw.starts_with(b"PK"));
        c.execute("DELETE FROM plays", []).unwrap();
        maintain(&root, &c, at(&c, "2027-07-01")).unwrap();
        assert_eq!(raw, fs::read(&path).unwrap());
        assert!(root.join("rao/RAO-2027-Q1.xlsx").exists());
        maintain(&root, &c, at(&c, "2030-01-01")).unwrap();
        assert!(!path.exists());
        assert!(root.join("rao/RAO-2027-Q1.xlsx").exists());
        fs::remove_dir_all(root).unwrap();
    }
}
