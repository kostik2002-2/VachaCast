//! Output-only transition preference; original library audio is never rewritten.
use super::*;
use serde::Deserialize;
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct TransitionSettings {
    #[serde(default)]
    pub smart: bool,
    pub seconds: u8,
    pub revision: i64,
}
pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS audio_settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),transition_seconds INTEGER NOT NULL CHECK(transition_seconds BETWEEN 0 AND 3),revision INTEGER NOT NULL DEFAULT 0); INSERT OR IGNORE INTO audio_settings VALUES(1,0,0); PRAGMA user_version=7;")?;
    tx.commit()?;
    Ok(())
}
impl Db {
    pub fn transition_settings(&self) -> Result<TransitionSettings> {
        Ok(self.connection.lock().unwrap().query_row(
            "SELECT transition_seconds,revision,EXISTS(SELECT 1 FROM smart_transitions) FROM audio_settings WHERE singleton=1",
            [],
            |r| {
                Ok(TransitionSettings {
                    seconds: r.get(0)?,
                    revision: r.get(1)?, smart:r.get(2)?,
                })
            },
        )?)
    }
    pub fn save_transition_settings(
        &self,
        mut value: TransitionSettings,
    ) -> Result<TransitionSettings> {
        ensure!(
            value.seconds <= 3 && value.revision >= 0,
            "Invalid transition"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        ensure!(tx.execute("UPDATE audio_settings SET transition_seconds=?1,revision=revision+1 WHERE singleton=1 AND revision=?2",params![value.seconds,value.revision])?==1,"Transition conflict");
        if value.smart {
            tx.execute("INSERT OR IGNORE INTO smart_transitions VALUES(1)", [])?;
        } else {
            tx.execute("DELETE FROM smart_transitions", [])?;
        }
        tx.commit()?;
        value.revision += 1;
        Ok(value)
    }
    pub fn schedule_due_by(&self, at: f64) -> Result<bool> {
        let c = self.connection.lock().unwrap();
        let at = at + delivery::read(&c)?.delay_seconds() as f64;
        Ok(c.query_row("SELECT EXISTS(SELECT 1 FROM playlist_settings s WHERE s.enabled=1 AND s.schedule_status='pending' AND s.schedule_at<=?1 AND EXISTS(SELECT 1 FROM playlist_tracks p JOIN tracks t ON t.id=p.track_id WHERE p.playlist_id=s.playlist_id AND t.enabled=1))",[at],|r|r.get(0))?)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn transition_preference_is_validated_cas_backed_and_durable() {
        let root = std::env::temp_dir().join(format!("transition-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        assert_eq!(
            db.transition_settings().unwrap(),
            TransitionSettings {
                smart: false,
                seconds: 0,
                revision: 0
            }
        );
        for seconds in [1, 2, 3, 0] {
            let mut s = db.transition_settings().unwrap();
            let stale = s;
            s.seconds = seconds;
            s.smart = seconds == 0;
            let saved = db.save_transition_settings(s).unwrap();
            assert_eq!(saved.seconds, seconds);
            assert!(db.save_transition_settings(stale).is_err());
        }
        assert!(
            db.save_transition_settings(TransitionSettings {
                smart: false,
                seconds: 4,
                revision: 4
            })
            .is_err()
        );
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.transition_settings().unwrap().revision, 4);
        assert!(db.transition_settings().unwrap().smart);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn schema_six_upgrade_keeps_every_existing_table() {
        let root =
            std::env::temp_dir().join(format!("transition-migration-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        {
            let c = db.connection.lock().unwrap();
            c.execute_batch("DROP TABLE audio_settings;PRAGMA user_version=6;")
                .unwrap();
        }
        let before = {
            let c = db.connection.lock().unwrap();
            let names=c.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").unwrap().query_map([],|r|r.get::<_,String>(0)).unwrap().collect::<rusqlite::Result<Vec<_>>>().unwrap();
            names
                .into_iter()
                .map(|n| {
                    let rows = c
                        .prepare(&format!("SELECT * FROM {n} ORDER BY rowid"))
                        .unwrap()
                        .query_map([], |r| {
                            Ok((0..r.as_ref().column_count())
                                .map(|i| format!("{:?}", r.get_ref(i).unwrap()))
                                .collect::<Vec<_>>())
                        })
                        .unwrap()
                        .collect::<rusqlite::Result<Vec<_>>>()
                        .unwrap();
                    (n, rows)
                })
                .collect::<Vec<_>>()
        };
        drop(db);
        let db = Db::open(&root).unwrap();
        for (name, rows) in before {
            let c = db.connection.lock().unwrap();
            let now = c
                .prepare(&format!("SELECT * FROM {name} ORDER BY rowid"))
                .unwrap()
                .query_map([], |r| {
                    Ok((0..r.as_ref().column_count())
                        .map(|i| format!("{:?}", r.get_ref(i).unwrap()))
                        .collect::<Vec<_>>())
                })
                .unwrap()
                .collect::<rusqlite::Result<Vec<_>>>()
                .unwrap();
            assert_eq!(rows, now, "{}", name);
        }
        assert_eq!(db.transition_settings().unwrap().seconds, 0);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
