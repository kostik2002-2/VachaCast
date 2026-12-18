use super::*;
use anyhow::Context;
use std::collections::HashMap;

#[derive(Clone, Serialize)]
pub struct Playlist {
    pub id: String,
    pub name: String,
    pub revision: i64,
    pub track_count: usize,
    pub is_default: bool,
    pub is_protected: bool,
}
#[derive(Clone, Serialize)]
pub struct PlaylistLabel {
    pub id: String,
    pub name: String,
}
#[derive(Serialize)]
pub struct LibraryTrack {
    #[serde(flatten)]
    pub track: Track,
    pub playlists: Vec<PlaylistLabel>,
}
fn playlist_rows(c: &Connection) -> Result<Vec<Playlist>> {
    let mut s = c.prepare("SELECT p.id,p.name,p.revision,count(t.id),EXISTS(SELECT 1 FROM system_folders f WHERE f.playlist_id=p.id) FROM playlists p LEFT JOIN playlist_tracks m ON m.playlist_id=p.id LEFT JOIN tracks t ON t.id=m.track_id AND t.enabled>=0 GROUP BY p.id ORDER BY p.id<>'main',p.name_key,p.id")?;
    Ok(s.query_map([], |r| {
        let id: String = r.get(0)?;
        Ok(Playlist {
            is_default: id == "main",
            is_protected: id == "main" || r.get::<_, bool>(4)?,
            id,
            name: r.get(1)?,
            revision: r.get(2)?,
            track_count: r.get(3)?,
        })
    })?
    .collect::<rusqlite::Result<_>>()?)
}
pub(super) fn set_jingle(c: &Connection, id: &str, enabled: bool) -> Result<()> {
    if enabled {
        c.execute("INSERT OR IGNORE INTO jingle_folders VALUES(?1)", [id])?;
    } else {
        c.execute("DELETE FROM jingle_folders WHERE playlist_id=?1", [id])?;
    }
    Ok(())
}
impl Db {
    pub fn move_tracks(&self, id: &str, revision: i64, ids: &[String]) -> Result<()> {
        ensure!(
            !ids.is_empty() && ids.len() <= 100,
            "Invalid playlist tracks"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let current: Option<i64> = tx
            .query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| {
                r.get(0)
            })
            .optional()?;
        ensure!(
            current.context("Playlist missing")? == revision,
            "Playlist changed"
        );
        for track in ids {
            ensure!(
                tx.query_row(
                    "SELECT EXISTS(SELECT 1 FROM tracks WHERE id=?1 AND enabled>=0)",
                    [track],
                    |r| r.get::<_, bool>(0)
                )?,
                "Playlist track missing"
            );
        }
        let mut affected = std::collections::HashSet::new();
        for track in ids {
            let mut s = tx.prepare("SELECT playlist_id FROM playlist_tracks WHERE track_id=?1")?;
            let previous = s
                .query_map([track], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            if previous.len() == 1 && previous[0] == id {
                continue;
            }
            affected.extend(previous);
            affected.insert(id.to_string());
            tx.execute("DELETE FROM playlist_tracks WHERE track_id=?1", [track])?;
            tx.execute(
                "INSERT INTO playlist_tracks(playlist_id,track_id) VALUES(?1,?2)",
                params![id, track],
            )?;
            if id != "main" {
                tx.execute("DELETE FROM queue WHERE track_id=?1", [track])?;
            }
        }
        for id in affected {
            tx.execute("UPDATE playlists SET revision=revision+1 WHERE id=?1", [id])?;
        }
        tx.commit()?;
        Ok(())
    }
    pub fn playlists(&self) -> Result<(Vec<Playlist>, usize, usize)> {
        let c = self.connection.lock().unwrap();
        let rows = playlist_rows(&c)?;
        let total = c.query_row("SELECT count(*) FROM tracks WHERE enabled>=0", [], |r| {
            r.get(0)
        })?;
        let unassigned = c.query_row("SELECT count(*) FROM tracks t WHERE enabled>=0 AND NOT EXISTS(SELECT 1 FROM playlist_tracks WHERE track_id=t.id)", [], |r| r.get(0))?;
        Ok((rows, total, unassigned))
    }
    pub fn playlist_library(&self, filter: &str) -> Result<Vec<LibraryTrack>> {
        let c = self.connection.lock().unwrap();
        if filter != "all" && filter != "unassigned" && filter != "duplicates" {
            ensure!(
                c.query_row(
                    "SELECT EXISTS(SELECT 1 FROM playlists WHERE id=?1)",
                    [filter],
                    |r| r.get::<_, bool>(0)
                )?,
                "Playlist missing"
            );
        }
        let tracks = read_tracks_from(&c, 2)?;
        let duplicate_counts = if filter == "duplicates" {
            duplicates::counts(&tracks)
        } else {
            HashMap::new()
        };
        let mut memberships: HashMap<String, Vec<PlaylistLabel>> = HashMap::new();
        let mut s = c.prepare("SELECT m.track_id,p.id,p.name FROM playlist_tracks m JOIN playlists p ON p.id=m.playlist_id ORDER BY p.id<>'main',p.name_key,p.id")?;
        for row in s.query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                PlaylistLabel {
                    id: r.get(1)?,
                    name: r.get(2)?,
                },
            ))
        })? {
            let (id, label) = row?;
            memberships.entry(id).or_default().push(label);
        }
        Ok(tracks
            .into_iter()
            .filter_map(|track| {
                let labels = memberships.remove(&track.id).unwrap_or_default();
                if filter == "all"
                    || (filter == "unassigned" && labels.is_empty())
                    || (filter == "duplicates"
                        && duplicate_counts
                            .get(&duplicates::song_key(&track))
                            .copied()
                            .unwrap_or(0)
                            > 1)
                    || labels.iter().any(|p| p.id == filter)
                {
                    Some(LibraryTrack {
                        track,
                        playlists: labels,
                    })
                } else {
                    None
                }
            })
            .collect())
    }
    #[cfg(test)]
    pub fn create_playlist(&self, name: &str) -> Result<Playlist> {
        self.create_folder(name, false)
    }
    pub fn create_folder(&self, name: &str, jingle: bool) -> Result<Playlist> {
        let name = name.trim();
        ensure!(
            !name.is_empty()
                && name.len() <= 512
                && name.chars().count() <= 120
                && !name.chars().any(char::is_control),
            "Invalid playlist name"
        );
        let key = name.to_lowercase();
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        ensure!(
            !tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM playlists WHERE name_key=?1)",
                [&key],
                |r| r.get::<_, bool>(0)
            )?,
            "Duplicate playlist name"
        );
        let id = format!("{:032x}", rand::random::<u128>());
        tx.execute(
            "INSERT INTO playlists(id,name,name_key) VALUES(?1,?2,?3)",
            params![id, name, key],
        )?;
        set_jingle(&tx, &id, jingle)?;
        tx.commit()?;
        Ok(Playlist {
            id,
            name: name.into(),
            revision: 0,
            track_count: 0,
            is_default: false,
            is_protected: false,
        })
    }
    #[cfg(test)]
    pub fn change_playlist(
        &self,
        id: &str,
        revision: i64,
        ids: &[String],
        add: bool,
    ) -> Result<()> {
        ensure!(
            !ids.is_empty() && ids.len() <= 100,
            "Invalid playlist tracks"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let current: Option<i64> = tx
            .query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| {
                r.get(0)
            })
            .optional()?;
        let current = current.context("Playlist missing")?;
        ensure!(current == revision, "Playlist changed");
        for track in ids {
            ensure!(
                tx.query_row(
                    "SELECT EXISTS(SELECT 1 FROM tracks WHERE id=?1 AND enabled>=0)",
                    [track],
                    |r| r.get::<_, bool>(0)
                )?,
                "Playlist track missing"
            );
        }
        let mut changed = 0;
        for track in ids {
            if add {
                changed += tx.execute(
                    "INSERT OR IGNORE INTO playlist_tracks(playlist_id,track_id) VALUES(?1,?2)",
                    params![id, track],
                )?;
            } else {
                changed += tx.execute(
                    "DELETE FROM playlist_tracks WHERE playlist_id=?1 AND track_id=?2",
                    params![id, track],
                )?;
                if id == "main" {
                    tx.execute("DELETE FROM queue WHERE track_id=?1", [track])?;
                }
            }
        }
        if changed > 0 {
            tx.execute("UPDATE playlists SET revision=revision+1 WHERE id=?1", [id])?;
        }
        tx.commit()?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn track(n: u8) -> Track {
        Track {
            id: format!("{n:064x}"),
            artist: format!("Artist {n}"),
            title: format!("Title {n}"),
            album: "".into(),
            art: "/covers/fallback.svg".into(),
            duration: 30.,
            path: format!("library/{n}.mp3"),
        }
    }
    #[test]
    fn new_imports_stay_unassigned_and_membership_is_atomic_and_persistent() {
        let root =
            std::env::temp_dir().join(format!("vachacast-playlists-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let (playlists, total, unassigned) = db.playlists().unwrap();
        assert_eq!(playlists.len(), 2);
        assert_eq!(playlists[0].name, "Основная ротация");
        assert_eq!((total, unassigned), (0, 0));
        let a = track(1);
        let b = track(2);
        for t in [&a, &b] {
            db.add(t, &t.id, &track_metadata_hash(t)).unwrap();
        }
        assert_eq!(db.playlist_library("unassigned").unwrap().len(), 2);
        assert!(db.rotation_tracks().unwrap().is_empty());
        db.connection
            .lock()
            .unwrap()
            .execute("INSERT INTO queue(track_id) VALUES(?1)", [&a.id])
            .unwrap();
        db.fill(None).unwrap();
        assert!(db.queue().unwrap().is_empty());
        db.change_playlist("main", 0, std::slice::from_ref(&a.id), true)
            .unwrap();
        db.fill(None).unwrap();
        assert!(db.queue().unwrap().iter().all(|(_, id)| id == &a.id));
        assert!(
            db.change_playlist("main", 0, std::slice::from_ref(&b.id), true)
                .is_err()
        );
        assert!(
            db.change_playlist("main", 1, &[b.id.clone(), "missing".into()], true)
                .is_err()
        );
        assert_eq!(db.playlist_library("main").unwrap().len(), 1);
        let other = db.create_playlist("  Рок <live>  ").unwrap();
        assert!(db.create_playlist("рок <LIVE>").is_err());
        db.change_playlist(&other.id, 0, &[a.id.clone(), b.id.clone()], true)
            .unwrap();
        assert_eq!(db.playlist_library("unassigned").unwrap().len(), 0);
        assert_eq!(db.rotation_tracks().unwrap().len(), 1);
        let q = db.queue().unwrap();
        let play = db.start(q[0].0, &a.id, 10.).unwrap();
        db.change_playlist("main", 1, std::slice::from_ref(&a.id), false)
            .unwrap();
        assert!(db.queue().unwrap().is_empty());
        db.connection
            .lock()
            .unwrap()
            .execute("INSERT INTO queue(track_id) VALUES(?1)", [&a.id])
            .unwrap();
        let q = db.queue().unwrap();
        assert!(db.start(q[0].0, &a.id, 11.).is_err());
        db.end(play, "completed", 40.).unwrap();
        assert_eq!(db.history().unwrap().len(), 1);
        drop(db);
        let db = Db::open(&root).unwrap();
        assert!(db.playlist_library("main").unwrap().is_empty());
        assert_eq!(db.playlist_library(&other.id).unwrap().len(), 2);
        assert_eq!(db.playlist_library("unassigned").unwrap().len(), 0);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn migration_assigns_existing_tracks_only_once_and_preserves_the_queue() {
        let root = std::env::temp_dir().join(format!(
            "vachacast-playlist-migrate-{}",
            rand::random::<u64>()
        ));
        let db = Db::open(&root).unwrap();
        let a = track(1);
        db.add(&a, &a.id, &track_metadata_hash(&a)).unwrap();
        {
            let c = db.connection.lock().unwrap();
            c.execute_batch(
                "DROP TABLE system_folders; DELETE FROM jingle_folders; DROP TABLE folder_intros; DROP TABLE intro_reservation; DROP TABLE playlist_tracks; DROP TABLE playlists; PRAGMA user_version=2;",
            )
            .unwrap();
            c.execute("INSERT INTO queue(track_id) VALUES(?1)", [&a.id])
                .unwrap();
        }
        let q = db.queue().unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.queue().unwrap(), q);
        assert_eq!(db.rotation_tracks().unwrap().len(), 1);
        let b = track(2);
        db.add(&b, &b.id, &track_metadata_hash(&b)).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.rotation_tracks().unwrap().len(), 1);
        assert_eq!(db.playlist_library("unassigned").unwrap()[0].track.id, b.id);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
