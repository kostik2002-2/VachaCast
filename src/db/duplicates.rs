//! Separate upload identities from audio content; duplicate browsing is metadata-only.
use super::*;
use std::collections::HashMap;

pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    // SQLite requires rebuilding the parent table to remove audio_hash UNIQUE.
    // Disable FK enforcement outside the transaction, then check all references
    // before commit. Every existing row, ID, path and child reference is retained.
    c.execute_batch("PRAGMA foreign_keys=OFF;")?;
    let result = (|| -> Result<()> {
        let tx = c.transaction()?;
        tx.execute_batch("CREATE TABLE tracks_v10(id TEXT PRIMARY KEY,artist TEXT NOT NULL,title TEXT NOT NULL,album TEXT NOT NULL,art TEXT NOT NULL,duration REAL NOT NULL,path TEXT NOT NULL UNIQUE,audio_hash TEXT NOT NULL,metadata_hash TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1);
        INSERT INTO tracks_v10 SELECT * FROM tracks;
        DROP TABLE tracks;
        ALTER TABLE tracks_v10 RENAME TO tracks;
        CREATE INDEX tracks_audio_hash ON tracks(audio_hash);")?;
        {
            let mut check = tx.prepare("PRAGMA foreign_key_check")?;
            ensure!(
                check.query([])?.next()?.is_none(),
                "Foreign key check failed"
            );
        }
        tx.execute_batch("PRAGMA user_version=10;")?;
        tx.commit()?;
        Ok(())
    })();
    c.execute_batch("PRAGMA foreign_keys=ON;")?;
    result
}

fn normalized(value: &str) -> String {
    value
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase()
}
pub(super) fn song_key(track: &Track) -> (String, String) {
    (normalized(&track.artist), normalized(&track.title))
}
pub(super) fn counts(tracks: &[Track]) -> HashMap<(String, String), usize> {
    let mut counts = HashMap::new();
    for track in tracks {
        *counts.entry(song_key(track)).or_default() += 1;
    }
    counts
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn repeated_audio_has_independent_records_and_metadata_groups_refresh() {
        let root =
            std::env::temp_dir().join(format!("vachacast-duplicates-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut first = Track {
            id: "a".repeat(64),
            artist: "ГРУППА  One".into(),
            title: " Song ".into(),
            album: "Album A".into(),
            art: "/covers/fallback.svg".into(),
            duration: 3.,
            path: "library/a.mp3".into(),
        };
        db.add_with_source(&first, "same-audio", "same-meta", Some("first.mp3"))
            .unwrap();
        let mut second = first.clone();
        second.id = "b".repeat(64);
        second.path = "library/b.mp3".into();
        second.artist = " группа one ".into();
        second.title = "song".into();
        second.album = "Album B".into();
        db.add_with_source(&second, "same-audio", "same-meta", Some("second.mp3"))
            .unwrap();
        let mut unique = second.clone();
        unique.id = "c".repeat(64);
        unique.path = "library/c.mp3".into();
        unique.title = "Other song".into();
        db.add(&unique, "same-audio", "other-meta").unwrap();
        assert_eq!(db.playlist_library("duplicates").unwrap().len(), 2);
        assert_eq!(db.playlist_library("unassigned").unwrap().len(), 3);
        assert_eq!(
            db.source_filename(&first.id).unwrap().as_deref(),
            Some("first.mp3")
        );
        assert_eq!(
            db.source_filename(&second.id).unwrap().as_deref(),
            Some("second.mp3")
        );
        first.title = "Renamed".into();
        db.edit_track(&first).unwrap();
        assert!(db.playlist_library("duplicates").unwrap().is_empty());
        first.title = "Song".into();
        db.edit_track(&first).unwrap();
        db.trash_track(&second.id).unwrap();
        assert!(db.playlist_library("duplicates").unwrap().is_empty());
        assert_eq!(db.catalog().unwrap().len(), 2);
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.catalog().unwrap().len(), 2);
        assert_eq!(
            db.connection
                .lock()
                .unwrap()
                .query_row("PRAGMA foreign_keys", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            1
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn schema9_rebuild_preserves_all_rows_and_foreign_references() {
        let root = std::env::temp_dir().join(format!(
            "vachacast-duplicate-migration-{}",
            rand::random::<u64>()
        ));
        let db = Db::open(&root).unwrap();
        let track = Track {
            id: "d".repeat(64),
            artist: "Artist".into(),
            title: "Song".into(),
            album: "Album".into(),
            art: "/covers/fallback.svg".into(),
            duration: 3.,
            path: "library/d.mp3".into(),
        };
        db.add_with_source(&track, &track.id, "meta", Some("legacy.mp3"))
            .unwrap();
        db.change_playlist("main", 0, std::slice::from_ref(&track.id), true)
            .unwrap();
        db.fill(None).unwrap();
        let before: Vec<(String, Vec<Vec<rusqlite::types::Value>>)> = {
            let c = db.connection.lock().unwrap();
            // Recreate the exact previous UNIQUE constraint without touching child rows.
            c.execute_batch("PRAGMA foreign_keys=OFF; BEGIN;
            CREATE TABLE legacy_tracks(id TEXT PRIMARY KEY,artist TEXT NOT NULL,title TEXT NOT NULL,album TEXT NOT NULL,art TEXT NOT NULL,duration REAL NOT NULL,path TEXT NOT NULL UNIQUE,audio_hash TEXT NOT NULL UNIQUE,metadata_hash TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1);
            INSERT INTO legacy_tracks SELECT * FROM tracks; DROP TABLE tracks; ALTER TABLE legacy_tracks RENAME TO tracks; PRAGMA user_version=9; COMMIT; PRAGMA foreign_keys=ON;").unwrap();
            let mut stmt=c.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").unwrap();
            let tables = stmt
                .query_map([], |r| r.get::<_, String>(0))
                .unwrap()
                .collect::<rusqlite::Result<Vec<_>>>()
                .unwrap();
            tables
                .into_iter()
                .map(|table| {
                    let mut s = c
                        .prepare(&format!("SELECT * FROM {table} ORDER BY rowid"))
                        .unwrap();
                    let n = s.column_count();
                    let rows = s
                        .query_map([], |r| {
                            (0..n)
                                .map(|i| r.get(i))
                                .collect::<rusqlite::Result<Vec<_>>>()
                        })
                        .unwrap()
                        .collect::<rusqlite::Result<Vec<_>>>()
                        .unwrap();
                    (table, rows)
                })
                .collect()
        };
        drop(db);
        let db = Db::open(&root).unwrap();
        {
            let c = db.connection.lock().unwrap();
            for (table, expected) in before {
                let mut s = c
                    .prepare(&format!("SELECT * FROM {table} ORDER BY rowid"))
                    .unwrap();
                let n = s.column_count();
                let rows = s
                    .query_map([], |r| {
                        (0..n)
                            .map(|i| r.get(i))
                            .collect::<rusqlite::Result<Vec<rusqlite::types::Value>>>()
                    })
                    .unwrap()
                    .collect::<rusqlite::Result<Vec<_>>>()
                    .unwrap();
                assert_eq!(rows, expected, "{table}");
            }
            assert_eq!(
                c.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
                    .unwrap(),
                10
            );
            assert!(
                c.prepare("PRAGMA foreign_key_check")
                    .unwrap()
                    .query([])
                    .unwrap()
                    .next()
                    .unwrap()
                    .is_none()
            );
        }
        let mut copy = track.clone();
        copy.id = "e".repeat(64);
        copy.path = "library/e.mp3".into();
        db.add(&copy, &track.id, "meta").unwrap();
        assert_eq!(db.catalog().unwrap().len(), 2);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
