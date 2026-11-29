//! Delivery policy. Nominal schedule dates are immutable under mode changes.
use super::*;
use serde::Deserialize;
pub const HLS_DELAY_SECONDS: i64 = 600;

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum DeliveryMode {
    Mp3,
    Hls,
}
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct DeliverySettings {
    pub mode: DeliveryMode,
    pub revision: i64,
}
impl DeliverySettings {
    pub fn delay_seconds(self) -> i64 {
        if self.mode == DeliveryMode::Hls {
            HLS_DELAY_SECONDS
        } else {
            0
        }
    }
}
pub(super) fn read(c: &Connection) -> Result<DeliverySettings> {
    let (mode, revision): (String, i64) = c.query_row(
        "SELECT mode,revision FROM delivery_settings WHERE singleton=1",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    Ok(DeliverySettings {
        mode: match mode.as_str() {
            "mp3" => DeliveryMode::Mp3,
            "hls" => DeliveryMode::Hls,
            _ => anyhow::bail!("Invalid stored delivery mode"),
        },
        revision,
    })
}
pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS delivery_settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),mode TEXT NOT NULL CHECK(mode IN ('mp3','hls')),revision INTEGER NOT NULL DEFAULT 0); INSERT OR IGNORE INTO delivery_settings VALUES(1,'mp3',0); PRAGMA user_version=8;")?;
    tx.commit()?;
    Ok(())
}
impl Db {
    pub fn delivery_settings(&self) -> Result<DeliverySettings> {
        read(&self.connection.lock().unwrap())
    }
    pub fn save_delivery_settings(
        &self,
        mut value: DeliverySettings,
        at: i64,
    ) -> Result<DeliverySettings> {
        ensure!(value.revision >= 0, "Invalid delivery revision");
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let old = read(&tx)?;
        ensure!(old.revision == value.revision, "Delivery conflict");
        // A change must not turn a future pending event into an immediate one.
        // Played/skipped events stay terminal and are never re-armed by a mode switch.
        if value.delay_seconds() > old.delay_seconds() {
            let conflict:bool=tx.query_row("SELECT EXISTS(SELECT 1 FROM playlist_settings WHERE enabled=1 AND schedule_status='pending' AND schedule_at>?1 AND schedule_at<=?2)",params![at+old.delay_seconds(),at+value.delay_seconds()],|r|r.get(0))?;
            ensure!(!conflict, "Delivery schedule too close");
        }
        tx.execute(
            "UPDATE delivery_settings SET mode=?1,revision=revision+1 WHERE singleton=1",
            params![if value.mode == DeliveryMode::Hls {
                "hls"
            } else {
                "mp3"
            }],
        )?;
        tx.commit()?;
        value.revision += 1;
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn lab() -> (PathBuf, Db, String) {
        let root = std::env::temp_dir().join(format!("delivery-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let p = db.create_playlist("Podcast").unwrap();
        let t = Track {
            id: format!("{:064x}", 1),
            artist: "Artist".into(),
            title: "Podcast".into(),
            album: "Album".into(),
            duration: 5.,
            art: "/covers/fallback.svg".into(),
            path: "library/one.mp3".into(),
        };
        db.add(&t, &t.id, &track_metadata_hash(&t)).unwrap();
        db.move_tracks(&p.id, 0, std::slice::from_ref(&t.id))
            .unwrap();
        (root, db, p.id)
    }
    fn mode(db: &Db, mode: DeliveryMode, at: i64) -> DeliverySettings {
        let revision = db.delivery_settings().unwrap().revision;
        db.save_delivery_settings(DeliverySettings { mode, revision }, at)
            .unwrap()
    }
    fn schedule(db: &Db, id: &str, at: Option<i64>, interrupt: bool, enabled: bool) {
        let mut s = db.playlist_settings(id).unwrap();
        s.enabled = enabled;
        s.schedule_at = at;
        s.interrupt = interrupt;
        db.save_playlist_settings(id, &s, 1000).unwrap();
    }
    #[test]
    fn durable_delivery_cas_and_enum_validation() {
        let (root, db, _) = lab();
        let initial = db.delivery_settings().unwrap();
        assert_eq!(
            initial,
            DeliverySettings {
                mode: DeliveryMode::Mp3,
                revision: 0
            }
        );
        assert_eq!(mode(&db, DeliveryMode::Hls, 1000).delay_seconds(), 600);
        assert!(db.save_delivery_settings(initial, 1000).is_err());
        assert!(
            serde_json::from_str::<DeliverySettings>(r#"{"mode":"other","revision":0}"#).is_err()
        );
        assert!(
            serde_json::from_str::<DeliverySettings>(
                r#"{"mode":"mp3","revision":0,"delay_seconds":7}"#
            )
            .is_err()
        );
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.delivery_settings().unwrap().mode, DeliveryMode::Hls);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn repeated_switches_do_not_rewrite_nominal_date_or_replay_a_started_event() {
        let (root, db, id) = lab();
        schedule(&db, &id, Some(2800), true, true);
        let before = db.playlist_settings(&id).unwrap();
        for _ in 0..4 {
            mode(&db, DeliveryMode::Hls, 1000);
            assert!(!db.interrupt_due(2199.9).unwrap());
            assert!(db.interrupt_due(2200.).unwrap());
            assert!(db.schedule_due_by(2200.).unwrap());
            assert!(db.preview_extra(2199.9, false).unwrap().is_none());
            assert!(db.preview_extra(2200., false).unwrap().unwrap().scheduled);
            mode(&db, DeliveryMode::Mp3, 1000);
            assert!(!db.interrupt_due(2200.).unwrap());
            assert!(db.preview_extra(2799.9, false).unwrap().is_none());
            assert_eq!(db.playlist_settings(&id).unwrap(), before);
        }
        mode(&db, DeliveryMode::Hls, 1000);
        let preview = db.preview_extra(2200., false).unwrap().unwrap();
        let selected = db.next_extra(2200.).unwrap().unwrap();
        assert_eq!(preview.track.id, selected.track.id);
        let play = db.start_extra(&selected, 2200.).unwrap();
        db.end(play, "completed", 2205.).unwrap();
        assert_eq!(db.playlist_settings(&id).unwrap().schedule_at, Some(2800));
        assert_eq!(db.playlist_settings(&id).unwrap().schedule_status, "played");
        mode(&db, DeliveryMode::Mp3, 2206);
        mode(&db, DeliveryMode::Hls, 2207);
        assert!(db.next_extra(4000.).unwrap().is_none());
        let c = db.connection.lock().unwrap();
        assert_eq!(
            c.query_row("SELECT started FROM plays WHERE id=?1", [play], |r| r
                .get::<_, f64>(0))
                .unwrap(),
            2200.
        );
        drop(c);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn newly_due_cutover_is_rejected_atomically_but_disabled_events_require_validation_on_enable() {
        let (root, db, id) = lab();
        schedule(&db, &id, Some(1500), true, true);
        let current = db.delivery_settings().unwrap();
        assert!(
            db.save_delivery_settings(
                DeliverySettings {
                    mode: DeliveryMode::Hls,
                    ..current
                },
                1000
            )
            .unwrap_err()
            .to_string()
            .contains("too close")
        );
        assert_eq!(db.delivery_settings().unwrap(), current);
        assert_eq!(
            db.playlist_settings(&id).unwrap().schedule_status,
            "pending"
        );
        let mut s = db.playlist_settings(&id).unwrap();
        s.enabled = false;
        db.save_playlist_settings(&id, &s, 1000).unwrap();
        mode(&db, DeliveryMode::Hls, 1000);
        let mut s = db.playlist_settings(&id).unwrap();
        s.enabled = true;
        assert!(db.save_playlist_settings(&id, &s, 1000).is_err());
        s.schedule_at = Some(1800);
        db.save_playlist_settings(&id, &s, 1000).unwrap();
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn after_end_forecast_empty_schedule_and_interval_rules_use_the_same_policy() {
        let (root, db, id) = lab();
        schedule(&db, &id, Some(1610), false, true);
        mode(&db, DeliveryMode::Hls, 1000);
        assert!(!db.interrupt_due(1010.).unwrap());
        assert!(db.next_extra(1009.).unwrap().is_none());
        let view = db.air_snapshot(1000., true, None).unwrap();
        assert_eq!(view.delivery.mode, DeliveryMode::Hls);
        assert_eq!(view.upcoming[0].started_at, 1010.);
        assert_eq!(view.upcoming[0].reason, "scheduled");
        assert_eq!(view.upcoming[0].expected_end, Some(1015.));
        let selected = db.next_extra(1014.).unwrap().unwrap();
        assert!(selected.scheduled);
        let play = db.start_extra(&selected, 1014.).unwrap();
        db.end(play, "completed", 1019.).unwrap();
        let empty = db.create_playlist("Empty").unwrap();
        schedule(&db, &empty.id, Some(1700), false, true);
        assert!(db.next_extra(1100.).unwrap().is_none());
        assert_eq!(
            db.playlist_settings(&empty.id).unwrap().schedule_status,
            "skipped"
        );
        let mut s = db.playlist_settings(&id).unwrap();
        s.schedule_at = None;
        s.every = Some(2);
        db.save_playlist_settings(&id, &s, 1000).unwrap();
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE scheduler_state SET main_completed=1", [])
            .unwrap();
        assert!(db.preview_extra(10000., false).unwrap().is_none());
        assert!(!db.preview_extra(10000., true).unwrap().unwrap().scheduled);
        mode(&db, DeliveryMode::Mp3, 1000);
        assert!(!db.preview_extra(10000., true).unwrap().unwrap().scheduled);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn schema_seven_upgrade_adds_only_default_policy() {
        let (root, db, id) = lab();
        schedule(&db, &id, Some(2800), true, true);
        let snapshot = |c: &Connection| {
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
        let before = {
            let c = db.connection.lock().unwrap();
            c.execute_batch("DROP TABLE delivery_settings;PRAGMA user_version=7;")
                .unwrap();
            snapshot(&c)
        };
        drop(db);
        let db = Db::open(&root).unwrap();
        let after = snapshot(&db.connection.lock().unwrap());
        for (name, rows) in before {
            assert_eq!(
                after.iter().find(|(n, _)| n == &name).unwrap().1,
                rows,
                "{name}"
            );
        }
        assert_eq!(
            db.delivery_settings().unwrap(),
            DeliverySettings {
                mode: DeliveryMode::Mp3,
                revision: 0
            }
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
