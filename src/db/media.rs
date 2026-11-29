use super::*;
use std::collections::HashSet;

#[derive(Debug, Serialize, PartialEq, Eq)]
pub struct MediaStats {
    pub tracks: usize,
    pub artists: usize,
    pub albums: usize,
}

fn known_label(value: &str) -> Option<String> {
    let key = value.trim().to_lowercase();
    (!key.is_empty() && key != "без названия").then_some(key)
}

impl Db {
    /// Whole-catalog counts from one locked read, independent of UI filters.
    pub fn media_stats(&self) -> Result<MediaStats> {
        let c = self.connection.lock().unwrap();
        let mut statement = c.prepare("SELECT artist,album FROM tracks WHERE enabled>=0")?;
        let mut artists = HashSet::new();
        let mut albums = HashSet::new();
        let mut tracks = 0;
        for row in
            statement.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
        {
            let (artist, album) = row?;
            let artist = known_label(&artist);
            tracks += 1;
            if let Some(name) = &artist {
                artists.insert(name.clone());
            }
            if let Some(album) = known_label(&album) {
                // Same-titled releases by different performers are separate albums.
                albums.insert((artist.unwrap_or_default(), album));
            }
        }
        Ok(MediaStats {
            tracks,
            artists: artists.len(),
            albums: albums.len(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn root() -> PathBuf {
        std::env::temp_dir().join(format!("vachacast-media-{}", rand::random::<u64>()))
    }

    fn add(db: &Db, n: u8, artist: &str, album: &str) -> Track {
        let track = Track {
            id: format!("{n:064x}"),
            artist: artist.into(),
            title: format!("Song {n}"),
            album: album.into(),
            art: "/covers/fallback.svg".into(),
            duration: 30.,
            path: format!("library/{n}.mp3"),
        };
        db.add_with_source(
            &track,
            &track.id,
            &track_metadata_hash(&track),
            Some(&format!("source-{n}.mp3")),
        )
        .unwrap();
        track
    }

    #[test]
    fn stats_are_global_normalized_and_exclude_unknown_labels_and_deleted_tracks() {
        let root = root();
        let db = Db::open(&root).unwrap();
        assert_eq!(
            db.media_stats().unwrap(),
            MediaStats {
                tracks: 0,
                artists: 0,
                albums: 0
            }
        );
        add(&db, 1, "Band", "Same");
        add(&db, 2, " band ", " SAME ");
        add(&db, 3, "ГРУППА", "Same");
        add(&db, 4, "группа", "Other");
        add(&db, 5, "Без названия", "Без названия");
        add(&db, 6, "", "");
        let deleted = add(&db, 7, "Deleted only", "Deleted album");
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE tracks SET enabled=-1 WHERE id=?1", [&deleted.id])
            .unwrap();
        assert_eq!(
            db.media_stats().unwrap(),
            MediaStats {
                tracks: 6,
                artists: 2,
                albums: 3
            }
        );
        let playlist = db.create_playlist("Additional").unwrap();
        db.move_tracks(&playlist.id, playlist.revision, &[format!("{:064x}", 1)])
            .unwrap();
        assert_eq!(db.playlist_library(&playlist.id).unwrap().len(), 1);
        assert_eq!(
            db.media_stats().unwrap(),
            MediaStats {
                tracks: 6,
                artists: 2,
                albums: 3
            }
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn legacy_main_rename_preserves_tracks_sources_memberships_queue_and_is_idempotent() {
        let root = root();
        let db = Db::open(&root).unwrap();
        let track = add(&db, 1, "Band", "Album");
        let other = db.create_playlist("Keep me").unwrap();
        {
            let c = db.connection.lock().unwrap();
            c.execute("UPDATE playlists SET name='Основной плейлист',name_key='основной плейлист',revision=41 WHERE id='main'", []).unwrap();
            c.execute(
                "INSERT INTO playlist_tracks(playlist_id,track_id) VALUES('main',?1)",
                [&track.id],
            )
            .unwrap();
            c.execute("INSERT INTO queue(track_id) VALUES(?1)", [&track.id])
                .unwrap();
        }
        let before = serde_json::to_value(db.catalog().unwrap()).unwrap();
        let queue = db.queue().unwrap();
        drop(db);
        for _ in 0..2 {
            let db = Db::open(&root).unwrap();
            let (lists, _, _) = db.playlists().unwrap();
            assert_eq!(lists[0].id, "main");
            assert_eq!(lists[0].name, "Основная ротация");
            assert_eq!(lists[0].revision, 42);
            assert!(
                lists
                    .iter()
                    .any(|p| p.id == other.id && p.name == "Keep me")
            );
            assert_eq!(serde_json::to_value(db.catalog().unwrap()).unwrap(), before);
            assert_eq!(db.queue().unwrap(), queue);
            assert_eq!(
                db.source_filename(&track.id).unwrap().as_deref(),
                Some("source-1.mp3")
            );
            assert_eq!(db.playlist_library("main").unwrap()[0].track.id, track.id);
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn conflicting_main_label_does_not_rename_or_delete_another_playlist() {
        let root = root();
        let db = Db::open(&root).unwrap();
        {
            let c = db.connection.lock().unwrap();
            c.execute("UPDATE playlists SET name='Основной плейлист',name_key='основной плейлист' WHERE id='main'", []).unwrap();
            c.execute("INSERT INTO playlists(id,name,name_key) VALUES('other','Основная ротация','основная ротация')", []).unwrap();
        }
        drop(db);
        let error = match Db::open(&root) {
            Ok(_) => panic!("name conflict must be explicit"),
            Err(e) => e,
        };
        assert!(error.to_string().contains("already used"));
        let c = Connection::open(root.join("vachacast.sqlite3")).unwrap();
        assert_eq!(
            c.query_row("SELECT name FROM playlists WHERE id='main'", [], |r| r
                .get::<_, String>(
                0
            ))
            .unwrap(),
            "Основной плейлист"
        );
        assert_eq!(
            c.query_row("SELECT count(*) FROM playlists", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            2
        );
        drop(c);
        std::fs::remove_dir_all(root).unwrap();
    }
}
