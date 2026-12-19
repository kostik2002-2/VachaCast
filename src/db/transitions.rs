//! Output-only transition preference; original library audio is never rewritten.
use super::*;
use serde::Deserialize;
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct TransitionSettings {
    #[serde(default = "processing_default")]
    pub processing: bool,
    #[serde(default)]
    pub smart: bool,
    pub seconds: u8,
    pub revision: i64,
}
fn processing_default() -> bool {
    true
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
            "SELECT transition_seconds,revision,EXISTS(SELECT 1 FROM smart_transitions),NOT EXISTS(SELECT 1 FROM audio_bypass) FROM audio_settings WHERE singleton=1",
            [],
            |r| {
                Ok(TransitionSettings {
                    processing: r.get(3)?,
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
        if value.processing {
            tx.execute("DELETE FROM audio_bypass", [])?;
        } else {
            tx.execute("INSERT OR IGNORE INTO audio_bypass VALUES(1)", [])?;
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
                processing: true,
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
                processing: true,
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
    fn bypass_defaults_on_preserves_preferences_and_survives_restart() {
        let root = std::env::temp_dir().join(format!("bypass-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut settings = db.transition_settings().unwrap();
        assert!(settings.processing);
        settings.smart = true;
        settings.seconds = 2;
        settings.processing = false;
        let saved = db.save_transition_settings(settings).unwrap();
        assert!(db.save_transition_settings(settings).is_err());
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.transition_settings().unwrap(), saved);
        let mut enabled = saved;
        enabled.processing = true;
        let enabled = db.save_transition_settings(enabled).unwrap();
        assert!(enabled.smart && enabled.seconds == 2 && enabled.processing);
        let legacy: TransitionSettings =
            serde_json::from_str(r#"{"smart":false,"seconds":0,"revision":0}"#).unwrap();
        assert!(legacy.processing);
        drop(db);
        let copy = Connection::open(root.join("backup.sqlite3")).unwrap();
        assert_eq!(
            copy.query_row("SELECT count(*) FROM audio_bypass", [], |r| r
                .get::<_, i64>(0))
                .unwrap(),
            1
        );
        drop(copy);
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
