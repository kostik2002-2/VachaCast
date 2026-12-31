mod air;
mod broadcast;
pub use broadcast::BroadcastState;
mod deletion;
mod duplicates;
mod gallery;
mod monitor;
pub use air::AirSnapshot;
mod delivery;
mod listeners;
mod media;
mod settings;
mod transitions;
pub use delivery::{DeliveryMode, DeliverySettings, HLS_DELAY_SECONDS};
pub use settings::RadioSettings;
pub use transitions::TransitionSettings;
mod introductions;
mod playlists;
mod scheduling;
use anyhow::{Result, ensure};
pub use media::MediaStats;
pub use playlists::{LibraryTrack, Playlist};
use rand::prelude::IndexedRandom;
use rusqlite::{Connection, OptionalExtension, params};
pub use scheduling::{ExtraSelection, PlaylistSettings};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    path::{Path, PathBuf},
    sync::Mutex,
    time::Duration,
};

#[derive(Debug, Clone, Serialize)]
pub struct Track {
    pub id: String,
    pub artist: String,
    pub title: String,
    pub album: String,
    pub art: String,
    pub duration: f64,
    #[serde(skip)]
    pub path: String,
}
pub struct Db {
    pub connection: Mutex<Connection>,
    pub root: PathBuf,
    pub database_path: PathBuf,
}
pub fn metadata_hash(artist: &str, title: &str, album: &str) -> String {
    format!(
        "{:x}",
        Sha256::digest(format!(
            "{}\0{}\0{}",
            artist.to_lowercase(),
            title.to_lowercase(),
            album.to_lowercase()
        ))
    )
}
pub fn track_metadata_hash(track: &Track) -> String {
    // Placeholders do not identify a song; keep their metadata fingerprints
    // independent. Duplicate browsing compares artist/title directly.
    if track.artist == "Без названия" || track.title == "Без названия" {
        return format!(
            "{:x}",
            Sha256::digest(format!("unidentified\0{}", track.id))
        );
    }
    metadata_hash(&track.artist, &track.title, &track.album)
}
fn track_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Track> {
    Ok(Track {
        id: r.get(0)?,
        artist: r.get(1)?,
        title: r.get(2)?,
        album: r.get(3)?,
        art: r.get(4)?,
        duration: r.get(5)?,
        path: r.get(6)?,
    })
}
fn read_tracks_from(c: &Connection, filter: i64) -> Result<Vec<Track>> {
    let mut s=c.prepare("SELECT id,artist,title,album,art,duration,path FROM tracks WHERE (?1=0 OR (?1=1 AND enabled=1) OR (?1=2 AND enabled>=0) OR (?1=3 AND enabled=1 AND EXISTS(SELECT 1 FROM playlist_tracks WHERE playlist_id='main' AND track_id=tracks.id))) ORDER BY id")?;
    let rows = s.query_map([filter], track_row)?;
    Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
}
impl Db {
    pub fn open(root: &Path) -> Result<Self> {
        std::fs::create_dir_all(root)?;
        let database_path = crate::compat::database_path(root)?;
        let mut c = Connection::open(&database_path)?;
        c.busy_timeout(Duration::from_secs(5))?;
        let version: i64 = c.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        ensure!(version <= 10, "Database schema is newer than this engine");

        c.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY,artist TEXT NOT NULL,title TEXT NOT NULL,album TEXT NOT NULL,art TEXT NOT NULL,duration REAL NOT NULL,path TEXT NOT NULL UNIQUE,audio_hash TEXT NOT NULL UNIQUE,metadata_hash TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS queue(seq INTEGER PRIMARY KEY AUTOINCREMENT,track_id TEXT NOT NULL REFERENCES tracks(id));
        CREATE TABLE IF NOT EXISTS plays(id INTEGER PRIMARY KEY AUTOINCREMENT,track_id TEXT NOT NULL REFERENCES tracks(id),started REAL NOT NULL,ended REAL,status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS track_sources(track_id TEXT PRIMARY KEY REFERENCES tracks(id),filename TEXT NOT NULL);
")?;
        if version < 3 {
            let tx = c.transaction()?;
            tx.execute_batch("CREATE TABLE playlists(id TEXT PRIMARY KEY,name TEXT NOT NULL,name_key TEXT NOT NULL UNIQUE,revision INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE playlist_tracks(playlist_id TEXT NOT NULL REFERENCES playlists(id),track_id TEXT NOT NULL REFERENCES tracks(id),PRIMARY KEY(playlist_id,track_id));
            INSERT INTO playlists(id,name,name_key) VALUES('main','Основная ротация','основная ротация');
            INSERT INTO playlist_tracks(playlist_id,track_id) SELECT 'main',id FROM tracks WHERE enabled>=0;
            PRAGMA user_version=3;")?;
            tx.commit()?;
        }
        ensure!(
            c.query_row("SELECT count(*) FROM playlists WHERE id='main'", [], |r| {
                r.get::<_, i64>(0)
            })? == 1,
            "Main playlist missing"
        );
        // A label-only, idempotent data update; IDs, memberships and schema stay intact.
        let (name, key): (String, String) = c.query_row(
            "SELECT name,name_key FROM playlists WHERE id='main'",
            [],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
        if name != "Основная ротация" || key != "основная ротация" {
            let tx = c.transaction()?;
            ensure!(
                !tx.query_row("SELECT EXISTS(SELECT 1 FROM playlists WHERE id<>'main' AND name_key='основная ротация')", [], |r| r.get::<_, bool>(0))?,
                "Default playlist name is already used by another playlist"
            );
            tx.execute("UPDATE playlists SET name='Основная ротация',name_key='основная ротация',revision=revision+1 WHERE id='main'", [])?;
            tx.commit()?;
        }
        if version < 4 {
            scheduling::migrate(&mut c)?;
        }
        if version < 5 {
            broadcast::migrate(&mut c)?;
        }
        if version < 6 {
            settings::migrate(&mut c)?;
        }
        if version < 7 {
            transitions::migrate(&mut c)?;
        }
        if version < 8 {
            delivery::migrate(&mut c)?;
        }
        if version < 9 {
            listeners::migrate(&mut c)?;
        }
        if version < 10 {
            duplicates::migrate(&mut c)?;
        }
        // Additive extension: older schema-10 engines can still open the database.
        c.execute_batch("BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS metadata_link(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT NOT NULL,credential TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS metadata_queue(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,attempts INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS track_label_hints(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE, label TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS clear_track_hint AFTER UPDATE OF artist,title,album ON tracks WHEN OLD.artist<>NEW.artist OR OLD.title<>NEW.title OR OLD.album<>NEW.album BEGIN DELETE FROM track_label_hints WHERE track_id=NEW.id; END;
            CREATE TABLE IF NOT EXISTS track_report_fields(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,fields TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS metadata_refresh(track_id TEXT PRIMARY KEY REFERENCES metadata_queue(track_id) ON DELETE CASCADE);
            CREATE INDEX IF NOT EXISTS metadata_due ON metadata_queue(due);
            CREATE TRIGGER IF NOT EXISTS metadata_cancel AFTER UPDATE OF enabled ON tracks WHEN NEW.enabled<0 BEGIN DELETE FROM metadata_queue WHERE track_id=NEW.id; END;
            CREATE TABLE IF NOT EXISTS metadata_extension(id INTEGER PRIMARY KEY CHECK(id=1),package BLOB NOT NULL,enabled INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS extensions(id INTEGER PRIMARY KEY CHECK(id=1),rao INTEGER NOT NULL,access TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'new',remaining INTEGER NOT NULL DEFAULT 0,rev INTEGER NOT NULL DEFAULT 0,code TEXT NOT NULL DEFAULT '');
            INSERT OR IGNORE INTO extensions(id,rao,access) VALUES(1,EXISTS(SELECT 1 FROM metadata_extension),lower(hex(randomblob(32))));
            CREATE TABLE IF NOT EXISTS report_preferences(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL);
            INSERT OR IGNORE INTO report_preferences VALUES(1,1);
            CREATE TABLE IF NOT EXISTS delivery_receipts(job TEXT PRIMARY KEY, due INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS recognition_jobs(track_id TEXT PRIMARY KEY REFERENCES metadata_queue(track_id) ON DELETE CASCADE, job TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS recognition_job AFTER INSERT ON metadata_refresh BEGIN INSERT OR REPLACE INTO recognition_jobs VALUES(NEW.track_id,lower(hex(randomblob(32)))); END;
            CREATE TABLE IF NOT EXISTS smart_transitions(id INTEGER PRIMARY KEY CHECK(id=1));
            CREATE TABLE IF NOT EXISTS audio_bypass(id INTEGER PRIMARY KEY CHECK(id=1));
            CREATE TABLE IF NOT EXISTS jingle_folders(playlist_id TEXT PRIMARY KEY REFERENCES playlists(id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS audio_profiles(
                track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                source_hash TEXT NOT NULL, profile TEXT, retry_at INTEGER NOT NULL DEFAULT 0);
            COMMIT;")?;
        introductions::migrate(&mut c)?;
        Ok(Self {
            connection: Mutex::new(c),
            root: root.to_path_buf(),
            database_path,
        })
    }
    pub fn tracks(&self) -> Result<Vec<Track>> {
        self.read_tracks(1)
    }
    pub fn catalog(&self) -> Result<Vec<Track>> {
        self.read_tracks(2)
    }
    pub fn rotation_tracks(&self) -> Result<Vec<Track>> {
        self.read_tracks(3)
    }
    pub fn catalog_track(&self, id: &str) -> Result<Option<Track>> {
        let c = self.connection.lock().unwrap();
        Ok(c.query_row(
            "SELECT id,artist,title,album,art,duration,path FROM tracks WHERE id=?1 AND enabled>=0",
            [id],
            track_row,
        )
        .optional()?)
    }
    pub fn snapshot_tracks(&self, ids: &[&str]) -> Result<Vec<Track>> {
        ensure!(ids.len() <= 20, "Snapshot track bound exceeded");
        if ids.is_empty() {
            return Ok(Vec::new());
        }
        let c = self.connection.lock().unwrap();
        let placeholders = vec!["?"; ids.len()].join(",");
        let mut s = c.prepare(&format!("SELECT id,artist,title,album,art,duration,path FROM tracks WHERE id IN ({placeholders}) ORDER BY id"))?;
        Ok(s.query_map(rusqlite::params_from_iter(ids), track_row)?
            .collect::<rusqlite::Result<_>>()?)
    }
    #[cfg(test)]
    pub fn all_tracks(&self) -> Result<Vec<Track>> {
        self.read_tracks(0)
    }
    fn read_tracks(&self, filter: i64) -> Result<Vec<Track>> {
        let c = self.connection.lock().unwrap();
        read_tracks_from(&c, filter)
    }
    pub fn source_filename(&self, id: &str) -> Result<Option<String>> {
        Ok(self
            .connection
            .lock()
            .unwrap()
            .query_row(
                "SELECT filename FROM track_sources WHERE track_id=?1",
                [id],
                |r| r.get(0),
            )
            .optional()?)
    }
    pub fn add(&self, t: &Track, audio_hash: &str, meta_hash: &str) -> Result<()> {
        self.add_with_source(t, audio_hash, meta_hash, None)
    }
    pub fn add_with_source(
        &self,
        t: &Track,
        audio_hash: &str,
        meta_hash: &str,
        source_filename: Option<&str>,
    ) -> Result<()> {
        self.add_import(t, audio_hash, meta_hash, source_filename, false)
    }
    pub fn add_import(
        &self,
        t: &Track,
        audio_hash: &str,
        meta_hash: &str,
        source_filename: Option<&str>,
        queued: bool,
    ) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;

        let changed = tx.execute("INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9) ON CONFLICT(id) DO UPDATE SET artist=excluded.artist,title=excluded.title,album=excluded.album,art=excluded.art,duration=excluded.duration,path=excluded.path,audio_hash=excluded.audio_hash,metadata_hash=excluded.metadata_hash,enabled=1 WHERE tracks.enabled<0",params![t.id,t.artist,t.title,t.album,t.art,t.duration,t.path,audio_hash,meta_hash])?;
        ensure!(changed == 1, "Track ID already exists");
        if let Some(filename) = source_filename {
            tx.execute("INSERT INTO track_sources(track_id,filename) VALUES(?1,?2) ON CONFLICT(track_id) DO UPDATE SET filename=excluded.filename", params![t.id, filename])?;
        }
        if queued {
            tx.execute(
                "INSERT OR REPLACE INTO metadata_queue(track_id,due) VALUES(?1,unixepoch()+600)",
                [&t.id],
            )?;
        }
        tx.commit()?;
        Ok(())
    }
    pub fn edit_track(&self, t: &Track) -> Result<()> {
        self.edit_track_with_report(t, None)
    }
    pub fn edit_track_with_report(&self, t: &Track, report: Option<&str>) -> Result<()> {
        self.edit_track_with_hint(t, report, None, None)
    }
    pub fn edit_track_with_hint(
        &self,
        t: &Track,
        report: Option<&str>,
        hint: Option<&str>,
        receipt: Option<&str>,
    ) -> Result<()> {
        let tx = self.connection.lock().unwrap();
        let c = tx.unchecked_transaction()?;
        let meta = track_metadata_hash(t);
        ensure!(c.execute("UPDATE tracks SET artist=?2,title=?3,album=?4,art=?5,metadata_hash=?6 WHERE id=?1 AND enabled>=0",params![t.id,t.artist,t.title,t.album,t.art,meta])?==1,"Track missing");
        if let Some(label) = hint {
            c.execute(
                "INSERT OR REPLACE INTO track_label_hints VALUES(?1,?2)",
                params![t.id, label],
            )?;
        }
        if let Some(fields) = report {
            c.execute("INSERT INTO track_report_fields VALUES(?1,?2) ON CONFLICT(track_id) DO UPDATE SET fields=excluded.fields",params![t.id,fields])?;
        }
        if let Some(job) = receipt {
            c.execute(
                "INSERT OR IGNORE INTO delivery_receipts(job) VALUES(?1)",
                [job],
            )?;
            c.execute("DELETE FROM metadata_queue WHERE track_id=?1", [&t.id])?;
        }
        c.commit()?;
        Ok(())
    }
    pub fn trash_track(&self, id: &str) -> Result<()> {
        ensure!(
            id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit()),
            "Invalid track id"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let exists: i64 = tx.query_row(
            "SELECT count(*) FROM tracks WHERE id=?1 AND enabled>=0",
            [id],
            |r| r.get(0),
        )?;
        ensure!(exists == 1, "Track missing");
        let folder = self
            .root
            .join("trash")
            .join(format!("{:016x}", rand::random::<u64>()));
        std::fs::create_dir_all(&folder)?;
        std::fs::write(folder.join("id"), id)?;
        std::fs::File::open(folder.join("id"))?.sync_all()?;
        std::fs::File::open(&folder)?.sync_all()?;
        std::fs::File::open(self.root.join("trash"))?.sync_all()?;
        std::fs::File::open(&self.root)?.sync_all()?;
        let source = self.root.join("library").join(format!("{id}.mp3"));
        ensure!(!source.is_symlink(), "Track must not be a symlink");
        let moved = source.exists();
        if moved {
            std::fs::rename(&source, folder.join("audio.mp3"))?;
            if let Err(e) = (|| -> Result<()> {
                std::fs::File::open(&folder)?.sync_all()?;
                std::fs::File::open(self.root.join("library"))?.sync_all()?;
                Ok(())
            })() {
                std::fs::rename(folder.join("audio.mp3"), &source)?;
                return Err(e);
            }
        }
        let result = (|| -> Result<()> {
            tx.execute("UPDATE playlists SET revision=revision+1 WHERE id IN (SELECT playlist_id FROM playlist_tracks WHERE track_id=?1)", [id])?;
            tx.execute("DELETE FROM playlist_tracks WHERE track_id=?1", [id])?;
            tx.execute("DELETE FROM queue WHERE track_id=?1", [id])?;
            tx.execute("UPDATE tracks SET enabled=-1 WHERE id=?1", [id])?;
            tx.commit()?;
            Ok(())
        })();
        if result.is_err() && moved {
            std::fs::rename(folder.join("audio.mp3"), &source)?;
        }
        result
    }
    pub fn recover_trash(&self) -> Result<()> {
        let trash = self.root.join("trash");
        if !trash.exists() {
            return Ok(());
        }
        for entry in std::fs::read_dir(trash)? {
            let folder = entry?.path();
            if folder.is_symlink() || !folder.is_dir() || !folder.join("audio.mp3").is_file() {
                continue;
            }
            let id = std::fs::read_to_string(folder.join("id"))?;
            ensure!(
                id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit()),
                "Invalid trash record"
            );
            let active: Option<i64> = self
                .connection
                .lock()
                .unwrap()
                .query_row("SELECT CASE WHEN enabled=-2 AND EXISTS(SELECT 1 FROM folder_intros WHERE track_id=?1) THEN 1 ELSE enabled END FROM tracks WHERE id=?1", [&id], |r| {
                    r.get(0)
                })
                .optional()?;
            let source = self.root.join("library").join(format!("{id}.mp3"));
            if active.is_some_and(|enabled| enabled >= 0) && !source.exists() {
                std::fs::rename(folder.join("audio.mp3"), source)?;
            }
        }
        Ok(())
    }
    pub fn queue(&self) -> Result<Vec<(i64, String)>> {
        let c = self.connection.lock().unwrap();
        let mut s = c.prepare("SELECT seq,track_id FROM queue ORDER BY seq")?;
        Ok(s.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<_>>()?)
    }
    pub fn fill(&self, last_artist: Option<&str>) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        tx.execute("DELETE FROM queue WHERE track_id NOT IN (SELECT t.id FROM tracks t JOIN playlist_tracks p ON p.track_id=t.id WHERE t.enabled=1 AND p.playlist_id='main')", [])?;
        let tracks = read_tracks_from(&tx, 3)?;
        if tracks.is_empty() {
            tx.commit()?;
            return Ok(());
        }
        let mut queue: Vec<(i64, String)> = {
            let mut statement = tx.prepare("SELECT seq,track_id FROM queue ORDER BY seq")?;
            statement
                .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
                .collect::<rusqlite::Result<_>>()?
        };
        let mut previous = queue
            .last()
            .and_then(|(_, id)| tracks.iter().find(|t| &t.id == id))
            .map(|t| t.artist.to_lowercase())
            .or_else(|| last_artist.map(str::to_lowercase));
        for _ in queue.len()..12 {
            let candidates: Vec<_> = tracks
                .iter()
                .filter(|t| Some(t.artist.to_lowercase()) != previous)
                .collect();
            let track = if let Some(t) = candidates.choose(&mut rand::rng()) {
                *t
            } else {
                tracing::warn!(
                    event = "rotation_relaxed",
                    rule = "adjacent_artist",
                    reason = "insufficient_artists"
                );
                tracks.choose(&mut rand::rng()).unwrap()
            };
            tx.execute("INSERT INTO queue(track_id) VALUES(?1)", [&track.id])?;
            queue.push((0, track.id.clone()));
            previous = Some(track.artist.to_lowercase());
        }
        tx.commit()?;
        Ok(())
    }
    pub fn start(&self, seq: i64, id: &str, at: f64) -> Result<i64> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        ensure!(tx.query_row("SELECT EXISTS(SELECT 1 FROM tracks t JOIN playlist_tracks p ON p.track_id=t.id WHERE t.id=?1 AND t.enabled=1 AND p.playlist_id='main')", [id], |r| r.get::<_,bool>(0))?, "Track is not assigned to main playlist");
        ensure!(
            tx.execute(
                "DELETE FROM queue WHERE seq=?1 AND track_id=?2",
                params![seq, id]
            )? == 1,
            "Queue changed"
        );
        tx.execute(
            "INSERT INTO plays(track_id,started,status) VALUES(?1,?2,'playing')",
            params![id, at],
        )?;
        let play = tx.last_insert_rowid();
        tx.execute("INSERT INTO play_origins VALUES(?1,'main','main')", [play])?;
        tx.commit()?;
        Ok(play)
    }
    pub fn end(&self, id: i64, status: &str, at: f64) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let changed = tx.execute(
            "UPDATE plays SET ended=?1,status=?2 WHERE id=?3 AND status='playing'",
            params![at, status, id],
        )?;
        if changed == 1
            && status == "completed"
            && tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM play_origins WHERE play_id=?1 AND kind='main')",
                [id],
                |r| r.get::<_, bool>(0),
            )?
        {
            tx.execute(
                "UPDATE scheduler_state SET main_completed=main_completed+1 WHERE id=1",
                [],
            )?;
        }
        tx.commit()?;
        Ok(())
    }
    pub fn disable(&self, id: &str) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        tx.execute(
            "UPDATE tracks SET enabled=0 WHERE id=?1 AND enabled>=0",
            [id],
        )?;
        tx.execute("DELETE FROM queue WHERE track_id=?1", [id])?;
        tx.execute("DELETE FROM intro_reservation WHERE track_id=?1", [id])?;
        tx.commit()?;
        Ok(())
    }
    pub fn recover(&self, at: f64) -> Result<()> {
        self.connection.lock().unwrap().execute(
            "UPDATE plays SET ended=?1,status='interrupted' WHERE status='playing'",
            [at],
        )?;
        Ok(())
    }
    pub fn history(&self) -> Result<Vec<(String, f64, f64, String)>> {
        let c = self.connection.lock().unwrap();
        let mut s=c.prepare("SELECT p.track_id,p.started,p.ended,p.status FROM plays p LEFT JOIN play_origins o ON o.play_id=p.id WHERE p.ended IS NOT NULL AND coalesce(o.kind,'')<>'intro' ORDER BY p.id DESC LIMIT 10")?;
        Ok(
            s.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?
                .collect::<rusqlite::Result<_>>()?,
        )
    }
    pub fn backup(&self, path: &Path) -> Result<()> {
        ensure!(!path.exists(), "Backup destination already exists");
        self.connection.lock().unwrap().backup(
            "main",
            path,
            None::<fn(rusqlite::backup::Progress)>,
        )?;
        let c = Connection::open(path)?;
        c.execute_batch("PRAGMA secure_delete=ON; BEGIN IMMEDIATE;
             DELETE FROM metadata_link;
             DELETE FROM delivery_receipts;
             UPDATE extensions SET access=lower(hex(randomblob(32))),state='new',remaining=0,rev=0,code='';
             UPDATE metadata_extension SET enabled=0;
             COMMIT; VACUUM;")?;
        let check: String = c.query_row("PRAGMA integrity_check", [], |r| r.get(0))?;
        ensure!(check == "ok", "Backup integrity check failed");
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bounded_snapshot_lookup_keeps_deleted_history_and_catalog_visibility() {
        let root = std::env::temp_dir().join(format!("vachacast-lookup-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        for n in 0..40 {
            let track = Track {
                id: format!("{n:064x}"),
                artist: "Band".into(),
                title: format!("Song {n}"),
                album: "Album".into(),
                art: "/covers/fallback.svg".into(),
                duration: 30.,
                path: format!("library/{n:064x}.mp3"),
            };
            db.add(&track, &track.id, &track_metadata_hash(&track))
                .unwrap();
        }
        {
            let c = db.connection.lock().unwrap();
            for n in 0..30 {
                c.execute(
                    "INSERT INTO plays(track_id,started,ended,status) VALUES(?1,0,30,'completed')",
                    [format!("{n:064x}")],
                )
                .unwrap();
            }
            for n in 30..40 {
                c.execute(
                    "INSERT INTO queue(track_id) VALUES(?1)",
                    [format!("{n:064x}")],
                )
                .unwrap();
            }
            c.execute(
                "UPDATE tracks SET enabled=-1 WHERE id=?1",
                [format!("{:064x}", 29)],
            )
            .unwrap();
        }
        let history = db.history().unwrap();
        let queue = db.queue().unwrap();
        let ids: Vec<&str> = history
            .iter()
            .map(|r| r.0.as_str())
            .chain(queue.iter().take(10).map(|r| r.1.as_str()))
            .collect();
        let bounded = db.snapshot_tracks(&ids).unwrap();
        let all = db.all_tracks().unwrap();
        assert_eq!(bounded.len(), 20);
        for id in ids {
            let expected = all.iter().find(|t| t.id == id).unwrap();
            let actual = bounded.iter().find(|t| t.id == id).unwrap();
            assert_eq!(
                serde_json::to_value(actual).unwrap(),
                serde_json::to_value(expected).unwrap()
            );
        }
        assert!(db.catalog_track(&format!("{:064x}", 29)).unwrap().is_none());
        assert!(db.catalog_track(&format!("{:064x}", 39)).unwrap().is_some());
        assert!(db.catalog_track("' OR 1=1 --").unwrap().is_none());
        assert!(db.snapshot_tracks(&[]).unwrap().is_empty());
        assert!(db.snapshot_tracks(&["x"; 21]).is_err());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn migration_keeps_legacy_tracks_and_does_not_invent_source_names() {
        let root = std::env::temp_dir().join(format!(
            "vachacast-source-migration-{}",
            rand::random::<u64>()
        ));
        let db = Db::open(&root).unwrap();
        let track = Track {
            id: "e".repeat(64),
            artist: "Artist".into(),
            title: "Legacy".into(),
            album: "".into(),
            art: "/covers/fallback.svg".into(),
            duration: 5.,
            path: "library/legacy.mp3".into(),
        };
        db.add(&track, &track.id, &track_metadata_hash(&track))
            .unwrap();
        db.connection
            .lock()
            .unwrap()
            .execute_batch("DROP TABLE system_folders; DELETE FROM jingle_folders; DROP TABLE folder_intros; DROP TABLE intro_reservation; DROP TABLE playlist_tracks; DROP TABLE playlists; DROP TABLE track_sources; PRAGMA user_version=1;")
            .unwrap();
        drop(db);
        let migrated = Db::open(&root).unwrap();
        assert_eq!(migrated.catalog().unwrap()[0].title, "Legacy");
        assert_eq!(migrated.source_filename(&track.id).unwrap(), None);
        let version: i64 = migrated
            .connection
            .lock()
            .unwrap()
            .query_row("PRAGMA user_version", [], |r| r.get(0))
            .unwrap();
        assert_eq!(version, 10);
        drop(migrated);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn source_filename_is_durable_and_failed_duplicates_do_not_overwrite_it() {
        let root = std::env::temp_dir().join(format!("vachacast-source-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut track = Track {
            id: "f".repeat(64),
            artist: "Artist".into(),
            title: "Title".into(),
            album: "Album".into(),
            art: "/covers/fallback.svg".into(),
            duration: 5.,
            path: "library/test.mp3".into(),
        };
        db.add_with_source(
            &track,
            &track.id,
            &track_metadata_hash(&track),
            Some("Группа — song.flac"),
        )
        .unwrap();
        assert!(
            db.add_with_source(
                &track,
                &track.id,
                &track_metadata_hash(&track),
                Some("other.mp3")
            )
            .is_err()
        );
        track.title = "Edited".into();
        db.edit_track(&track).unwrap();
        drop(db);
        let reopened = Db::open(&root).unwrap();
        assert_eq!(
            reopened.source_filename(&track.id).unwrap().as_deref(),
            Some("Группа — song.flac")
        );
        assert_eq!(reopened.source_filename(&"0".repeat(64)).unwrap(), None);
        drop(reopened);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn unidentified_tracks_keep_separate_ids_and_id_collisions_fail() {
        let root =
            std::env::temp_dir().join(format!("vachacast-untagged-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut track = Track {
            id: "a".repeat(64),
            artist: "Без названия".into(),
            title: "Без названия".into(),
            album: "Без названия".into(),
            art: "/covers/fallback.svg".into(),
            duration: 3.,
            path: "library/a.mp3".into(),
        };
        db.add(&track, &track.id, &track_metadata_hash(&track))
            .unwrap();
        assert!(
            db.add(&track, &track.id, &track_metadata_hash(&track))
                .is_err()
        );
        track.id = "b".repeat(64);
        track.path = "library/b.mp3".into();
        db.add(&track, &track.id, &track_metadata_hash(&track))
            .unwrap();
        db.edit_track(&track).unwrap();
        assert_eq!(db.catalog().unwrap().len(), 2);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn deletion_keeps_history_reimport_restores_and_interrupted_move_recovers() {
        let root = std::env::temp_dir().join(format!("vachacast-trash-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        std::fs::create_dir(root.join("library")).unwrap();
        let mut track = Track {
            id: "a".repeat(64),
            artist: "Artist".into(),
            title: "Title".into(),
            album: "Album".into(),
            art: "/covers/fallback.svg".into(),
            duration: 30.,
            path: format!("library/{}.mp3", "a".repeat(64)),
        };
        db.add(
            &track,
            &track.id,
            &metadata_hash(&track.artist, &track.title, &track.album),
        )
        .unwrap();
        std::fs::write(root.join(&track.path), b"original audio").unwrap();
        let revision = db.playlists().unwrap().0[0].revision;
        db.change_playlist("main", revision, &[track.id.clone()], true)
            .unwrap();
        db.fill(None).unwrap();
        let q = db.queue().unwrap();
        let play = db.start(q[0].0, &track.id, 10.).unwrap();
        db.end(play, "completed", 40.).unwrap();
        db.trash_track(&track.id).unwrap();
        assert!(db.catalog().unwrap().is_empty());
        assert!(db.tracks().unwrap().is_empty());
        assert!(db.queue().unwrap().is_empty());
        assert_eq!(db.history().unwrap().len(), 1);
        assert_eq!(db.all_tracks().unwrap().len(), 1);
        assert!(!root.join(&track.path).exists());
        db.disable(&track.id).unwrap();
        assert!(db.catalog().unwrap().is_empty());
        db.recover_trash().unwrap();
        assert!(!root.join(&track.path).exists());
        std::fs::write(root.join(&track.path), b"original audio").unwrap();
        db.add(
            &track,
            &track.id,
            &metadata_hash(&track.artist, &track.title, &track.album),
        )
        .unwrap();
        assert_eq!(db.tracks().unwrap().len(), 1);
        assert_eq!(db.history().unwrap().len(), 1);
        track.artist = "New artist".into();
        track.title = "New title".into();
        db.edit_track(&track).unwrap();
        assert_eq!(db.catalog().unwrap()[0].title, "New title");
        let audio = root.join(&track.path);
        std::fs::remove_file(&audio).unwrap();
        db.recover_trash().unwrap();
        assert_eq!(std::fs::read(&audio).unwrap(), b"original audio");
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn queue_persisted_and_history_actual_only() {
        let root = std::env::temp_dir().join(format!("vachacast-db-{}", rand::random::<u64>()));
        let d = Db::open(&root).unwrap();
        for n in 0..2 {
            let t = Track {
                id: n.to_string(),
                artist: n.to_string(),
                title: "song".into(),
                album: "".into(),
                art: "".into(),
                duration: 30.,
                path: n.to_string(),
            };
            d.add(&t, &n.to_string(), &n.to_string()).unwrap();
        }
        let tracks = d.tracks().unwrap();
        d.change_playlist(
            "main",
            0,
            &tracks.iter().map(|t| t.id.clone()).collect::<Vec<_>>(),
            true,
        )
        .unwrap();
        d.fill(None).unwrap();
        let q = d.queue().unwrap();
        d.fill(None).unwrap();
        assert_eq!(q, d.queue().unwrap());
        assert!(d.history().unwrap().is_empty());
        for p in q.windows(2) {
            assert_ne!(p[0].1, p[1].1);
        }
        let play = d.start(q[0].0, &q[0].1, 100.).unwrap();
        assert!(d.history().unwrap().is_empty());
        d.end(play, "completed", 130.).unwrap();
        assert_eq!(d.history().unwrap().len(), 1);
        let key: String = d
            .connection
            .lock()
            .unwrap()
            .query_row("SELECT access FROM extensions", [], |row| row.get(0))
            .unwrap();
        let path = root.join("copy.sqlite3");
        d.backup(&path).unwrap();
        assert!(
            !std::fs::read(&path)
                .unwrap()
                .windows(key.len())
                .any(|part| part == key.as_bytes())
        );
        assert_eq!(
            d.connection
                .lock()
                .unwrap()
                .query_row("SELECT access FROM extensions", [], |row| row
                    .get::<_, String>(0))
                .unwrap(),
            key
        );
        d.disable(&q[0].1).unwrap();
        assert_eq!(d.tracks().unwrap().len(), 1);
        assert_eq!(d.catalog().unwrap().len(), 2);
        assert_eq!(d.history().unwrap().len(), 1);
        drop(d);
        std::fs::remove_dir_all(root).unwrap();
    }
}
