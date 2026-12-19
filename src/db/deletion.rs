//! One database transaction and recoverable file moves for bulk/playlist deletion.
use super::*;
use anyhow::Context;
use std::collections::HashSet;
use std::fs;

#[derive(Serialize)]
pub struct DeleteResult {
    pub deleted: usize,
    pub kept: Vec<Track>,
    pub playlist_deleted: bool,
}

impl Db {
    #[cfg(test)]
    pub fn delete_selection(
        &self,
        ids: &[String],
        playlist: Option<(&str, i64)>,
        playing: Option<&str>,
    ) -> Result<DeleteResult> {
        self.delete_selection_protected(
            ids,
            playlist,
            &playing.into_iter().map(str::to_string).collect::<Vec<_>>(),
        )
    }
    pub fn delete_selection_protected(
        &self,
        ids: &[String],
        playlist: Option<(&str, i64)>,
        playing: &[String],
    ) -> Result<DeleteResult> {
        ensure!(
            !playlist.is_some_and(|(id, _)| id == "main"),
            "Main playlist protected"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        if let Some((id, _)) = playlist {
            ensure!(
                !introductions::protected(&tx, id)?,
                "Invalid playlist: protected folder"
            );
            ensure!(
                !tx.query_row(
                    "SELECT EXISTS(SELECT 1 FROM intro_reservation WHERE playlist_id=?1)",
                    [id],
                    |r| r.get::<_, bool>(0)
                )?,
                "Playlist changed: reserved song"
            );
        }
        let catalog = read_tracks_from(&tx, 2)?;
        let selected: HashSet<String> = if let Some((id, revision)) = playlist {
            let current: Option<i64> = tx
                .query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| {
                    r.get(0)
                })
                .optional()?;
            ensure!(
                current.context("Playlist missing")? == revision,
                "Playlist changed"
            );
            let mut s = tx.prepare("SELECT track_id FROM playlist_tracks WHERE playlist_id=?1")?;
            s.query_map([id], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<_>>()?
        } else {
            ensure!(
                !ids.is_empty() && ids.len() <= 100,
                "Invalid playlist tracks"
            );
            ids.iter().cloned().collect()
        };
        ensure!(
            selected
                .iter()
                .all(|id| catalog.iter().any(|t| &t.id == id)),
            "Playlist track missing"
        );
        let kept: Vec<Track> = catalog
            .iter()
            .filter(|t| selected.contains(&t.id) && playing.contains(&t.id))
            .cloned()
            .collect();
        let intro = match playlist {
            Some((id, _)) => introductions::intro(&tx, id)?,
            None => None,
        };
        if let Some(t) = &intro {
            ensure!(
                !playing.contains(&t.id),
                "Playlist changed: introduction is on air"
            );
            ensure!(
                tx.query_row(
                    "SELECT count(*) FROM folder_intros WHERE track_id=?1",
                    [&t.id],
                    |r| r.get::<_, i64>(0)
                )? == 1,
                "Shared introduction"
            );
        }
        let mut moved: Vec<(PathBuf, PathBuf)> = Vec::new();
        let mut affected = HashSet::new();
        let mut deleted = 0;
        let operation = (|| -> Result<()> {
            for track in catalog
                .iter()
                .filter(|t| selected.contains(&t.id))
                .chain(intro.iter())
            {
                if playing.contains(&track.id) && playlist.is_none() {
                    continue;
                }
                let mut s =
                    tx.prepare("SELECT playlist_id FROM playlist_tracks WHERE track_id=?1")?;
                affected.extend(
                    s.query_map([&track.id], |r| r.get::<_, String>(0))?
                        .collect::<rusqlite::Result<Vec<_>>>()?,
                );
                drop(s);
                tx.execute("DELETE FROM playlist_tracks WHERE track_id=?1", [&track.id])?;
                tx.execute("DELETE FROM queue WHERE track_id=?1", [&track.id])?;
                if playing.contains(&track.id) {
                    tx.execute(
                        "INSERT INTO playlist_tracks(playlist_id,track_id) VALUES('main',?1)",
                        [&track.id],
                    )?;
                    affected.insert("main".to_string());
                    continue;
                }
                ensure!(
                    track.id.len() == 64 && track.id.bytes().all(|b| b.is_ascii_hexdigit()),
                    "Invalid track id"
                );
                let source = self.root.join("library").join(format!("{}.mp3", track.id));
                ensure!(!source.is_symlink(), "Track must not be a symlink");
                let folder = self
                    .root
                    .join("trash")
                    .join(format!("{:032x}", rand::random::<u128>()));
                fs::create_dir_all(&folder)?;
                fs::write(folder.join("id"), &track.id)?;
                fs::File::open(folder.join("id"))?.sync_all()?;
                fs::File::open(&folder)?.sync_all()?;
                fs::File::open(self.root.join("trash"))?.sync_all()?;
                fs::File::open(&self.root)?.sync_all()?;
                if source.exists() {
                    let dest = folder.join("audio.mp3");
                    fs::rename(&source, &dest)?;
                    moved.push((source, dest));
                    fs::File::open(&folder)?.sync_all()?;
                    fs::File::open(self.root.join("library"))?.sync_all()?;
                }
                // Keep the hidden marker for historical plays.
                if intro.as_ref().is_some_and(|t| t.id == track.id) {
                    continue;
                }
                tx.execute("UPDATE tracks SET enabled=-1 WHERE id=?1", [&track.id])?;
                deleted += 1;
            }
            for id in affected {
                tx.execute("UPDATE playlists SET revision=revision+1 WHERE id=?1", [id])?;
            }
            if let Some((id, _)) = playlist {
                tx.execute("DELETE FROM playlist_tracks WHERE playlist_id=?1", [id])?;
                if id != "main" {
                    tx.execute("DELETE FROM playlists WHERE id=?1", [id])?;
                }
                // main is permanent; the currently playing track must stay there.
                for track in &kept {
                    tx.execute("INSERT OR IGNORE INTO playlist_tracks(playlist_id,track_id) VALUES('main',?1)",[&track.id])?;
                }
            }
            tx.commit()?;
            Ok(())
        })();
        if let Err(error) = operation {
            for (source, dest) in moved.into_iter().rev() {
                fs::rename(dest, source)
                    .context("Trash rollback failed; startup recovery required")?;
            }
            fs::File::open(&self.root)?.sync_all()?;
            return Err(error);
        }
        Ok(DeleteResult {
            deleted,
            kept,
            playlist_deleted: playlist.is_some_and(|(id, _)| id != "main"),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture(db: &Db, n: u8) -> Track {
        let t = Track {
            id: format!("{n:064x}"),
            artist: format!("Artist {n}"),
            title: format!("Title {n}"),
            album: "Album".into(),
            art: "/covers/fallback.svg".into(),
            duration: 60.,
            path: format!("library/{n:064x}.mp3"),
        };
        fs::create_dir_all(db.root.join("library")).unwrap();
        fs::write(db.root.join(&t.path), [n; 32]).unwrap();
        db.add(&t, &t.id, &track_metadata_hash(&t)).unwrap();
        t
    }
    #[test]
    fn removing_playlist_keeps_both_tracks_in_an_overlap() {
        let root = std::env::temp_dir().join(format!("overlap-delete-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let a = fixture(&db, 11);
        let b = fixture(&db, 12);
        let c = fixture(&db, 13);
        let p = db.create_playlist("Overlap").unwrap();
        let p = db
            .move_tracks(&p.id, 0, &[a.id.clone(), b.id.clone(), c.id.clone()])
            .map(|_| {
                db.playlists()
                    .unwrap()
                    .0
                    .into_iter()
                    .find(|v| v.id == p.id)
                    .unwrap()
            })
            .unwrap();
        let kept = db
            .delete_selection_protected(
                &[],
                Some((&p.id, p.revision)),
                &[a.id.clone(), b.id.clone()],
            )
            .unwrap();
        assert_eq!(kept.deleted, 1);
        assert_eq!(kept.kept.len(), 2);
        assert_eq!(db.playlist_library("main").unwrap().len(), 2);
        assert!(db.root.join(&a.path).exists() && db.root.join(&b.path).exists());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn moves_are_exclusive_and_playlist_delete_preserves_the_playing_track_in_main() {
        let root = std::env::temp_dir().join(format!("vachacast-delete-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let a = fixture(&db, 1);
        let b = fixture(&db, 2);
        db.move_tracks("main", 0, &[a.id.clone(), b.id.clone()])
            .unwrap();
        db.fill(None).unwrap();
        let other = db.create_playlist("Other").unwrap();
        assert!(
            db.move_tracks(&other.id, 0, &[a.id.clone(), "missing".into()])
                .is_err()
        );
        assert_eq!(db.playlist_library("main").unwrap().len(), 2);
        db.move_tracks(&other.id, 0, &[a.id.clone(), b.id.clone()])
            .unwrap();
        assert!(db.playlist_library("main").unwrap().is_empty());
        assert!(db.queue().unwrap().is_empty());
        assert!(
            db.delete_selection(&[], Some((&other.id, 0)), Some(&a.id))
                .is_err()
        );
        assert!(root.join(&b.path).exists());
        let result = db
            .delete_selection(&[], Some((&other.id, 1)), Some(&a.id))
            .unwrap();
        assert_eq!(result.deleted, 1);
        assert_eq!(result.kept[0].id, a.id);
        assert!(result.playlist_deleted);
        assert_eq!(db.playlist_library("main").unwrap()[0].track.id, a.id);
        assert!(db.playlist_library(&other.id).is_err());
        assert!(root.join(&a.path).exists());
        assert!(!root.join(&b.path).exists());
        let revision = db.playlists().unwrap().0[0].revision;
        assert!(
            db.delete_selection(&[], Some(("main", revision)), Some(&a.id))
                .is_err()
        );
        assert!(
            db.delete_selection(&[], Some(("main", revision)), None)
                .is_err()
        );
        assert_eq!(db.playlist_library("main").unwrap().len(), 1);
        assert!(root.join(&a.path).exists());
        let result = db
            .delete_selection(std::slice::from_ref(&a.id), None, Some(&a.id))
            .unwrap();
        assert_eq!(result.deleted, 0);
        let result = db
            .delete_selection(std::slice::from_ref(&a.id), None, None)
            .unwrap();
        assert_eq!(result.deleted, 1);
        assert!(db.catalog().unwrap().is_empty());
        assert_eq!(db.playlists().unwrap().0.len(), 2);
        drop(db);
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    #[cfg(unix)]
    fn failed_batch_restores_previously_moved_files_and_all_database_changes() {
        let root = std::env::temp_dir().join(format!(
            "vachacast-delete-rollback-{}",
            rand::random::<u64>()
        ));
        let db = Db::open(&root).unwrap();
        let a = fixture(&db, 1);
        let b = fixture(&db, 2);
        db.move_tracks("main", 0, &[a.id.clone(), b.id.clone()])
            .unwrap();
        db.fill(None).unwrap();
        let queue = db.queue().unwrap();
        fs::remove_file(root.join(&b.path)).unwrap();
        std::os::unix::fs::symlink(root.join(&a.path), root.join(&b.path)).unwrap();
        assert!(
            db.delete_selection(&[a.id.clone(), b.id.clone()], None, None)
                .is_err()
        );
        assert_eq!(fs::read(root.join(&a.path)).unwrap(), [1; 32]);
        assert_eq!(db.catalog().unwrap().len(), 2);
        assert_eq!(db.playlist_library("main").unwrap().len(), 2);
        assert_eq!(db.queue().unwrap(), queue);
        db.recover_trash().unwrap();
        assert!(root.join(&a.path).exists());
        drop(db);
        fs::remove_dir_all(root).unwrap();
    }
}
