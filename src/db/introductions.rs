//! Hidden folder introductions and a durable, indivisible intro/song reservation.
#[cfg(test)]
mod tests {
    use super::*;
    fn track(n: u64, duration: f64) -> Track {
        Track {
            id: format!("{n:064x}"),
            artist: format!("Artist {n}"),
            title: format!("Track {n}"),
            album: "".into(),
            art: "/covers/fallback.svg".into(),
            duration,
            path: format!("library/{n:064x}.mp3"),
        }
    }
    #[test]
    fn hidden_intro_reserves_one_song_and_survives_restart() {
        let root =
            std::env::temp_dir().join(format!("vachacast-intro-test-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let folder = db.create_playlist("New").unwrap();
        let song = track(1, 30.);
        db.add(&song, &song.id, &track_metadata_hash(&song))
            .unwrap();
        db.move_tracks(&folder.id, 0, std::slice::from_ref(&song.id))
            .unwrap();
        let mut settings = db.playlist_settings(&folder.id).unwrap();
        settings.enabled = true;
        settings.every = Some(1);
        db.save_playlist_settings(&folder.id, &settings, 90)
            .unwrap();
        let intro = track(2, 1.5);
        db.save_introduction(&folder.id, 2, Some(&intro), Some(&intro.id))
            .unwrap();
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE scheduler_state SET main_completed=1", [])
            .unwrap();
        assert_eq!(db.catalog().unwrap().len(), 1);
        assert_eq!(db.playlists().unwrap().1, 1);
        assert!(db.playlist_library("jingles").unwrap().is_empty());
        let forecast = db.air_snapshot(100., true, None).unwrap();
        assert_eq!(forecast.upcoming[0].track.id, song.id);
        assert_eq!(forecast.upcoming[0].started_at, 101.5);
        let selected = db.next_extra(100.).unwrap().unwrap();
        assert!(selected.introduction);
        assert_eq!(selected.track.id, intro.id);
        let play = db.start_extra(&selected, 100.).unwrap();
        assert!(db.save_introduction(&folder.id, 3, None, None).is_err());
        assert!(
            db.delete_selection(&[], Some((&folder.id, 3)), None)
                .is_err()
        );
        db.end(play, "completed", 101.5).unwrap();
        let forecast = db.air_snapshot(101.5, true, None).unwrap();
        assert!(forecast.history.is_empty());
        assert_eq!(forecast.upcoming[0].track.id, song.id);
        assert_eq!(forecast.upcoming[0].started_at, 101.5);
        drop(db);
        let db = Db::open(&root).unwrap();
        let next = db.next_extra(101.5).unwrap().unwrap();
        assert!(next.continuation);
        assert!(!next.introduction);
        assert_eq!(next.track.id, song.id);
        db.start_extra(&next, 101.5).unwrap();
        assert!(db.pending_song().unwrap().is_none());
        assert!(db.next_extra(102.).unwrap().is_none());
        assert!(
            db.delete_selection(&[], Some(("jingles", 0)), None)
                .is_err()
        );
        assert!(
            db.save_introduction("main", 0, Some(&intro), Some(&intro.id))
                .is_err()
        );
        let mut s = db.playlist_settings("jingles").unwrap();
        s.name = "Rename".into();
        assert!(db.save_playlist_settings("jingles", &s, 100).is_err());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn existing_jingles_folder_is_adopted_without_moving_membership_or_schedule() {
        let root =
            std::env::temp_dir().join(format!("vachacast-intro-adopt-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut c = db.connection.lock().unwrap();
        c.execute("DELETE FROM system_folders", []).unwrap();
        c.execute("DELETE FROM jingle_folders", []).unwrap();
        c.execute("DELETE FROM playlists WHERE id='jingles'", [])
            .unwrap();
        let id = "11111111111111111111111111111111";
        c.execute(
            "INSERT INTO playlists(id,name,name_key,revision) VALUES(?1,'Джинглы','джинглы',7)",
            [id],
        )
        .unwrap();
        c.execute(
            "INSERT INTO playlist_settings(playlist_id,enabled,every_n) VALUES(?1,1,4)",
            [id],
        )
        .unwrap();
        migrate(&mut c).unwrap();
        migrate(&mut c).unwrap();
        assert!(protected(&c, id).unwrap());
        assert_eq!(
            c.query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| r
                .get::<_, i64>(0))
                .unwrap(),
            7
        );
        assert_eq!(
            c.query_row(
                "SELECT every_n FROM playlist_settings WHERE playlist_id=?1",
                [id],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            4
        );
        assert_eq!(
            c.query_row(
                "SELECT count(*) FROM playlists WHERE name_key='джинглы'",
                [],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            1
        );
        drop(c);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
use super::*;

pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS system_folders(kind TEXT PRIMARY KEY,playlist_id TEXT NOT NULL UNIQUE REFERENCES playlists(id));
        CREATE TABLE IF NOT EXISTS folder_intros(playlist_id TEXT PRIMARY KEY REFERENCES playlists(id) ON DELETE CASCADE,track_id TEXT NOT NULL REFERENCES tracks(id));
        CREATE TABLE IF NOT EXISTS intro_reservation(id INTEGER PRIMARY KEY CHECK(id=1),playlist_id TEXT NOT NULL REFERENCES playlists(id),track_id TEXT NOT NULL REFERENCES tracks(id),scheduled INTEGER NOT NULL);")?;
    if !tx.query_row(
        "SELECT EXISTS(SELECT 1 FROM system_folders WHERE kind='jingles')",
        [],
        |r| r.get::<_, bool>(0),
    )? {
        let existing: Option<String> = tx
            .query_row(
                "SELECT id FROM playlists WHERE name_key='джинглы'",
                [],
                |r| r.get(0),
            )
            .optional()?;
        let id = existing.unwrap_or_else(|| "jingles".into());
        tx.execute(
            "INSERT OR IGNORE INTO playlists(id,name,name_key) VALUES(?1,'Джинглы','джинглы')",
            [&id],
        )?;
        tx.execute("INSERT INTO system_folders VALUES('jingles',?1)", [&id])?;
        tx.execute("INSERT OR IGNORE INTO jingle_folders VALUES(?1)", [&id])?;
    }
    tx.commit()?;
    Ok(())
}
pub(super) fn protected(c: &Connection, id: &str) -> Result<bool> {
    Ok(id == "main"
        || c.query_row(
            "SELECT EXISTS(SELECT 1 FROM system_folders WHERE playlist_id=?1)",
            [id],
            |r| r.get(0),
        )?)
}
pub(super) fn check_target(c: &Connection, id: &str, revision: i64) -> Result<()> {
    ensure!(!protected(c, id)?, "Invalid playlist introduction target");
    let current: Option<i64> = c
        .query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| {
            r.get(0)
        })
        .optional()?;
    ensure!(current == Some(revision), "Playlist changed");
    ensure!(
        !c.query_row(
            "SELECT EXISTS(SELECT 1 FROM intro_reservation WHERE playlist_id=?1)",
            [id],
            |r| r.get::<_, bool>(0)
        )?,
        "Playlist changed: introduction is on air"
    );
    Ok(())
}
pub(super) fn pending(c: &Connection) -> Result<Option<(Track, String, bool)>> {
    Ok(c.query_row("SELECT t.id,t.artist,t.title,t.album,t.art,t.duration,t.path,r.playlist_id,r.scheduled FROM intro_reservation r JOIN tracks t ON t.id=r.track_id WHERE r.id=1 AND t.enabled=1",[],|r|Ok((track_row(r)?,r.get(7)?,r.get(8)?))).optional()?)
}
pub(super) fn intro(c: &Connection, id: &str) -> Result<Option<Track>> {
    Ok(c.query_row("SELECT t.id,t.artist,t.title,t.album,t.art,t.duration,t.path FROM folder_intros i JOIN tracks t ON t.id=i.track_id WHERE i.playlist_id=?1 AND t.enabled=-2",[id],track_row).optional()?)
}
impl Db {
    pub fn edit_introduction(
        &self,
        id: &str,
        revision: i64,
        expected: &str,
        title: Option<&str>,
        art: Option<&str>,
    ) -> Result<Track> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        check_target(&tx, id, revision)?;
        let mut track = intro(&tx, id)?.ok_or_else(|| anyhow::anyhow!("Introduction missing"))?;
        ensure!(track.id == expected, "Playlist changed");
        if let Some(title) = title {
            let title = title.trim();
            ensure!(
                !title.is_empty()
                    && title.len() <= 512
                    && title.chars().count() <= 120
                    && !title.chars().any(char::is_control),
                "Invalid introduction title"
            );
            track.title = title.into();
        }
        if let Some(art) = art {
            track.art = art.into();
        }
        tx.execute(
            "UPDATE tracks SET title=?2,art=?3,metadata_hash=?4 WHERE id=?1 AND enabled=-2",
            params![
                track.id,
                track.title,
                track.art,
                track_metadata_hash(&track)
            ],
        )?;
        tx.execute("UPDATE playlists SET revision=revision+1 WHERE id=?1", [id])?;
        tx.commit()?;
        Ok(track)
    }
    pub fn folder_protected(&self, id: &str) -> Result<bool> {
        protected(&self.connection.lock().unwrap(), id)
    }
    pub fn introduction(&self, id: &str) -> Result<Option<Track>> {
        intro(&self.connection.lock().unwrap(), id)
    }
    pub fn pending_song(&self) -> Result<Option<String>> {
        Ok(pending(&self.connection.lock().unwrap())?.map(|p| p.0.id))
    }
    pub fn introduction_target(&self, id: &str, revision: i64) -> Result<()> {
        check_target(&self.connection.lock().unwrap(), id, revision)
    }
    pub fn save_introduction(
        &self,
        id: &str,
        revision: i64,
        track: Option<&Track>,
        hash: Option<&str>,
    ) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        check_target(&tx, id, revision)?;
        let previous = intro(&tx, id)?;
        if let Some(t) = track {
            ensure!(
                t.duration > 0. && t.duration <= 120.,
                "Invalid playlist introduction duration"
            );
            tx.execute("INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash,enabled) VALUES(?1,?2,?3,?4,?5,?6,?7,?8,?9,-2)",params![t.id,t.artist,t.title,t.album,t.art,t.duration,t.path,hash,track_metadata_hash(t)])?;
            tx.execute("INSERT INTO folder_intros VALUES(?1,?2) ON CONFLICT(playlist_id) DO UPDATE SET track_id=excluded.track_id",params![id,t.id])?;
        } else {
            tx.execute("DELETE FROM folder_intros WHERE playlist_id=?1", [id])?;
        }
        tx.execute("UPDATE playlists SET revision=revision+1 WHERE id=?1", [id])?;
        tx.commit()?;
        if let Some(previous) = previous
            && track.is_none_or(|t| t.id != previous.id)
        {
            let path = self.root.join(format!("library/{}.mp3", previous.id));
            if !path.is_symlink() {
                let _ = std::fs::remove_file(path);
            }
        }
        Ok(())
    }
}
