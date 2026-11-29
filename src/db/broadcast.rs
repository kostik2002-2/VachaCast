use super::*;
#[derive(Clone, Copy, Debug, Serialize)]
pub struct BroadcastState {
    pub paused: bool,
    pub revision: i64,
}
pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS broadcast_control(id INTEGER PRIMARY KEY CHECK(id=1),paused INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL DEFAULT 0); INSERT OR IGNORE INTO broadcast_control VALUES(1,0,0); PRAGMA user_version=5;")?;
    tx.commit()?;
    Ok(())
}
impl Db {
    pub fn broadcast_state(&self) -> Result<BroadcastState> {
        Ok(self.connection.lock().unwrap().query_row(
            "SELECT paused,revision FROM broadcast_control WHERE id=1",
            [],
            |r| {
                Ok(BroadcastState {
                    paused: r.get(0)?,
                    revision: r.get(1)?,
                })
            },
        )?)
    }
    pub fn set_broadcast_paused(&self, paused: bool, revision: i64) -> Result<BroadcastState> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let old = tx.query_row(
            "SELECT paused,revision FROM broadcast_control WHERE id=1",
            [],
            |r| {
                Ok(BroadcastState {
                    paused: r.get(0)?,
                    revision: r.get(1)?,
                })
            },
        )?;
        if old.paused == paused {
            return Ok(old);
        }
        ensure!(old.revision == revision, "Broadcast changed");
        tx.execute(
            "UPDATE broadcast_control SET paused=?1,revision=revision+1 WHERE id=1",
            [paused],
        )?;
        let state = BroadcastState {
            paused,
            revision: old.revision + 1,
        };
        tx.commit()?;
        Ok(state)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn durable_pause_revision_conflict_idempotence_and_backup() {
        let root = std::env::temp_dir().join(format!("broadcast-state-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        assert!(!db.broadcast_state().unwrap().paused);
        let paused = db.set_broadcast_paused(true, 0).unwrap();
        assert_eq!(paused.revision, 1);
        assert!(paused.paused);
        assert_eq!(db.set_broadcast_paused(true, 0).unwrap().revision, 1);
        assert!(db.set_broadcast_paused(false, 0).is_err());
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert!(db.broadcast_state().unwrap().paused);
        assert_eq!(db.broadcast_state().unwrap().revision, 1);
        let state = db.set_broadcast_paused(false, 1).unwrap();
        assert!(!state.paused);
        assert_eq!(state.revision, 2);
        let backup = Connection::open(root.join("backup.sqlite3")).unwrap();
        assert!(
            backup
                .query_row("SELECT paused FROM broadcast_control", [], |r| r
                    .get::<_, bool>(0))
                .unwrap()
        );
        drop(backup);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn upgrade_from_four_preserves_scheduler_and_legacy_bag() {
        let root =
            std::env::temp_dir().join(format!("broadcast-migration-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        db.connection.lock().unwrap().execute_batch("DROP TABLE broadcast_control;UPDATE scheduler_state SET main_completed=42;INSERT INTO shuffle_bags VALUES('main','{\"known\":[],\"remaining\":[],\"last\":null}');PRAGMA user_version=4;").unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert!(!db.broadcast_state().unwrap().paused);
        let c = db.connection.lock().unwrap();
        assert_eq!(
            c.query_row("SELECT main_completed FROM scheduler_state", [], |r| r
                .get::<_, i64>(0))
                .unwrap(),
            42
        );
        assert_eq!(
            c.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            10
        );
        drop(c);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
