//! Read-only forecast from a single metadata snapshot. No queue/bag/event writes.
use super::scheduling::{Bag, draw_from};
use super::*;
use std::collections::{HashMap, HashSet, VecDeque};

#[derive(Clone, Serialize)]
pub struct AirPlaylist {
    pub id: String,
    pub name: String,
}
#[derive(Clone, Serialize)]
pub struct AirEntry {
    pub play_id: Option<i64>,
    pub track: Track,
    pub playlist: AirPlaylist,
    pub reason: String,
    pub started_at: f64,
    pub ended_at: Option<f64>,
    pub expected_end: Option<f64>,
    pub status: String,
    pub estimated: bool,
    pub will_interrupt: bool,
}
#[derive(Serialize)]
pub struct AirSnapshot {
    pub server_time: f64,
    pub delivery: DeliverySettings,
    pub is_online: bool,
    pub current: Option<AirEntry>,
    pub history: Vec<AirEntry>,
    pub upcoming: Vec<AirEntry>,
}
#[derive(Clone)]
struct Rule {
    id: String,
    every: Option<i64>,
    baseline: i64,
    at: Option<i64>,
    interrupt: bool,
    status: String,
}
#[derive(Clone)]
struct Forecast {
    labels: HashMap<String, String>,
    groups: std::sync::Arc<HashMap<String, Vec<Track>>>,
    bags: HashMap<String, Bag>,
    rules: Vec<Rule>,
    queue: VecDeque<Track>,
    counter: i64,
    transition: u8,
    profiles: std::sync::Arc<HashMap<String, crate::audio::Profile>>,
    smart: bool,
    intros: HashMap<String, Track>,
    jingles: HashSet<String>,
    pending: Option<(Track, String, String)>,
}
impl Forecast {
    fn label(&self, id: &str) -> AirPlaylist {
        AirPlaylist {
            id: id.into(),
            name: self
                .labels
                .get(id)
                .cloned()
                .unwrap_or_else(|| "Удалённый плейлист".into()),
        }
    }
    fn available(&self, id: &str) -> bool {
        self.groups.get(id).is_some_and(|t| !t.is_empty())
    }
    fn interrupt_at(&self, start: f64, end: f64, protected: bool) -> Option<f64> {
        if protected {
            return None;
        }
        self.rules
            .iter()
            .filter(|r| r.interrupt && r.status == "pending" && self.available(&r.id))
            .filter_map(|r| r.at)
            .filter(|t| (*t as f64) < end)
            .min()
            .map(|t| (t as f64).max(start))
    }
    fn extra(&mut self, at: f64) -> Option<(Track, String, String)> {
        if let Some(pending) = self.pending.take() {
            return Some(pending);
        }
        for i in 0..self.rules.len() {
            let r = &self.rules[i];
            if r.status == "pending"
                && r.at.is_some_and(|t| t as f64 <= at)
                && !self.available(&r.id)
            {
                self.rules[i].status = "skipped".into();
            }
        }
        let mut ready = Vec::new();
        let mut future: Option<f64> = None;
        for r in &self.rules {
            if !self.available(&r.id) {
                continue;
            }
            let intro = self.intros.contains_key(&r.id);
            let jingle = self.jingles.contains(&r.id);
            let duration = if jingle {
                draw_from(
                    &r.id,
                    self.groups.get(&r.id).unwrap(),
                    self.bags.get(&r.id).cloned().unwrap_or_default(),
                )
                .map_or(0., |(t, _)| t.duration)
            } else {
                0.
            };
            if r.status == "pending"
                && let Some(time) = r.at
            {
                if time as f64 <= at {
                    ready.push(super::scheduling::Candidate {
                        id: r.id.clone(),
                        scheduled: true,
                        interrupt: r.interrupt,
                        priority: time,
                        intro,
                        jingle,
                        duration,
                    });
                } else if intro {
                    future = Some(future.map_or(time as f64, |old| old.min(time as f64)));
                }
            }
            if r.every.is_some_and(|n| self.counter - r.baseline >= n) {
                ready.push(super::scheduling::Candidate {
                    id: r.id.clone(),
                    scheduled: false,
                    interrupt: false,
                    priority: r.baseline + r.every.unwrap(),
                    intro,
                    jingle,
                    duration,
                });
            }
        }
        let (choice, skipped) = super::scheduling::prioritize(ready, future, at);
        for skip in skipped {
            let rule = self.rules.iter_mut().find(|r| r.id == skip.id).unwrap();
            if skip.scheduled {
                rule.status = "skipped".into();
            } else {
                rule.baseline = self.counter;
            }
        }
        let choice = choice?;
        let index = self.rules.iter().position(|r| r.id == choice.id)?;
        let id = self.rules[index].id.clone();
        let (track, bag) = draw_from(
            &id,
            self.groups.get(&id)?,
            self.bags.remove(&id).unwrap_or_default(),
        )?;
        self.bags.insert(id.clone(), bag);
        let reason = if choice.scheduled {
            self.rules[index].status = "played".into();
            "scheduled"
        } else {
            self.rules[index].baseline = self.counter;
            "interval"
        };
        if let Some(intro) = self.intros.get(&id) {
            self.pending = Some((track, id.clone(), "paired".into()));
            Some((intro.clone(), id, "intro".into()))
        } else {
            Some((track, id, reason.into()))
        }
    }
    fn natural_end(&self, at: f64, track: &Track, reason: &str) -> f64 {
        let full = at + track.duration;
        if self.transition == 0
            || matches!(reason, "scheduled" | "intro" | "paired")
            || self.rules.iter().any(|r| {
                r.status == "pending"
                    && r.at.is_some_and(|t| t as f64 <= full)
                    && self.available(&r.id)
            })
        {
            return full;
        }
        let mut next = self.clone();
        if reason == "main" {
            next.counter += 1;
        }
        let candidate = next.extra(full - f64::from(self.transition)).or_else(|| {
            next.queue
                .front()
                .cloned()
                .map(|t| (t, "main".into(), "main".into()))
        });
        if let Some((incoming, id, kind)) = candidate
            && kind != "scheduled"
            && !self.intros.contains_key(&id)
        {
            let overlap = if self.smart {
                crate::audio::smart_overlap(
                    self.profiles.get(&track.id).copied(),
                    track.duration,
                    incoming.duration,
                )
            } else {
                f64::from(self.transition)
            };
            return full - overlap.min(track.duration / 2.).min(incoming.duration / 2.);
        }
        full
    }
    fn upcoming(&mut self, mut at: f64) -> Vec<AirEntry> {
        let mut entries = Vec::new();
        while entries.len() < 10 {
            let next = self.extra(at).or_else(|| {
                self.queue
                    .pop_front()
                    .map(|t| (t, "main".into(), "main".into()))
            });
            let Some((track, id, reason)) = next else {
                // With no main material, only actual future one-shot events can follow.
                let future = self
                    .rules
                    .iter()
                    .filter(|r| r.status == "pending" && self.available(&r.id))
                    .filter_map(|r| r.at)
                    .filter(|t| *t as f64 > at)
                    .min();
                if let Some(t) = future {
                    at = t as f64;
                    continue;
                } else {
                    break;
                }
            };
            let natural_end = self.natural_end(at, &track, &reason);
            let interruption = self.interrupt_at(
                at,
                natural_end,
                reason == "scheduled" || reason == "paired" || self.intros.contains_key(&id),
            );
            let end = interruption.unwrap_or(natural_end);
            if reason == "main" && interruption.is_none() {
                self.counter += 1;
            }
            entries.push(AirEntry {
                play_id: None,
                track,
                playlist: self.label(&id),
                reason,
                started_at: at,
                ended_at: None,
                expected_end: Some(end),
                status: "planned".into(),
                estimated: true,
                will_interrupt: interruption.is_some(),
            });
            at = end;
        }
        entries
    }
}
impl Db {
    #[cfg(test)]
    pub fn air_snapshot(
        &self,
        at: f64,
        online: bool,
        current: Option<(Track, f64)>,
    ) -> Result<AirSnapshot> {
        self.air_snapshot_offset(at, online, current, 0.)
    }
    pub fn air_snapshot_offset(
        &self,
        at: f64,
        online: bool,
        current: Option<(Track, f64)>,
        pause_delta: f64,
    ) -> Result<AirSnapshot> {
        let c = self.connection.lock().unwrap();
        let delivery = delivery::read(&c)?;
        let delay = delivery.delay_seconds();
        let processing: bool =
            c.query_row("SELECT NOT EXISTS(SELECT 1 FROM audio_bypass)", [], |r| {
                r.get(0)
            })?;
        let smart: bool =
            c.query_row("SELECT NOT EXISTS(SELECT 1 FROM audio_bypass) AND EXISTS(SELECT 1 FROM smart_transitions)", [], |r| {
                r.get(0)
            })?;
        // Only scheduled folders need a draw pool. The main rotation is
        // already materialized in queue. Keep recent deleted history and
        // the live track (which may already have left the queue).
        let mut profiles = HashMap::new();
        let mut tracks = HashMap::new();
        {
            let mut q = c.prepare(
                "WITH recent AS (
                    SELECT track_id FROM plays WHERE ended IS NOT NULL ORDER BY id DESC LIMIT 10
                 ), wanted(id) AS (
                    SELECT track_id FROM queue
                    UNION SELECT track_id FROM recent
                    UNION SELECT ?1
                    UNION SELECT track_id FROM folder_intros
                    UNION SELECT m.track_id FROM playlist_settings s
                      CROSS JOIN playlist_tracks m ON m.playlist_id=s.playlist_id
                      WHERE s.enabled=1
                 )
                 SELECT t.id,t.artist,t.title,t.album,t.art,t.duration,t.path,a.profile
                 FROM wanted w CROSS JOIN tracks t ON t.id=w.id
                 LEFT JOIN audio_profiles a ON ?2 AND a.track_id=t.id AND a.source_hash=t.audio_hash",
            )?;
            let live_id = current.as_ref().map(|(track, _)| track.id.as_str());
            let mut rows = q.query(params![live_id, processing])?;
            while let Some(row) = rows.next()? {
                let mut track = track_row(row)?;
                if let Some(raw) = row.get::<_, Option<String>>(7)?
                    && let Ok(p) = serde_json::from_str::<crate::audio::Profile>(&raw)
                {
                    track.duration = p.duration;
                    profiles.insert(track.id.clone(), p);
                }
                tracks.insert(track.id.clone(), track);
            }
        }
        let labels = {
            let mut s = c.prepare("SELECT id,name FROM playlists")?;
            s.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
                .collect::<rusqlite::Result<HashMap<_, _>>>()?
        };
        let mut groups: HashMap<String, Vec<Track>> = HashMap::new();
        {
            let mut s=c.prepare("SELECT m.playlist_id,t.id FROM playlist_settings s CROSS JOIN playlist_tracks m ON m.playlist_id=s.playlist_id CROSS JOIN tracks t ON t.id=m.track_id WHERE s.enabled=1 AND t.enabled=1 ORDER BY t.id")?;
            for r in s.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))? {
                let (p, id) = r?;
                if let Some(t) = tracks.get(&id) {
                    groups.entry(p).or_default().push(t.clone());
                }
            }
        }
        let mut bags = HashMap::new();
        {
            let mut s = c.prepare("SELECT playlist_id,state FROM shuffle_bags WHERE playlist_id IN (SELECT playlist_id FROM playlist_settings WHERE enabled=1)")?;
            for r in s.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))? {
                let (id, json) = r?;
                bags.insert(id, serde_json::from_str(&json)?);
            }
        }
        let rules = {
            let mut s=c.prepare("SELECT playlist_id,every_n,baseline,schedule_at,interrupt,schedule_status FROM playlist_settings WHERE enabled=1")?;
            s.query_map([], |r| {
                Ok(Rule {
                    id: r.get(0)?,
                    every: r.get(1)?,
                    baseline: r.get(2)?,
                    at: r.get::<_, Option<i64>>(3)?.map(|t| t - delay),
                    interrupt: r.get(4)?,
                    status: r.get(5)?,
                })
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?
        };
        let counter = c.query_row(
            "SELECT main_completed FROM scheduler_state WHERE id=1",
            [],
            |r| r.get(0),
        )?;
        let queue = {
            let mut s=c.prepare("SELECT q.track_id FROM queue q JOIN tracks t ON t.id=q.track_id WHERE t.enabled=1 AND EXISTS(SELECT 1 FROM playlist_tracks m WHERE m.track_id=t.id AND m.playlist_id='main') ORDER BY q.seq")?;
            let ids = s
                .query_map([], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            ids.into_iter()
                .filter_map(|id| tracks.get(&id).cloned())
                .collect()
        };
        let intros = {
            let mut q = c.prepare("SELECT i.playlist_id,i.track_id FROM folder_intros i JOIN tracks t ON t.id=i.track_id WHERE t.enabled=-2")?;
            q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
                .filter_map(|row| match row {
                    Ok((id, track)) => tracks.get(&track).cloned().map(|t| Ok((id, t))),
                    Err(e) => Some(Err(e)),
                })
                .collect::<rusqlite::Result<HashMap<_, _>>>()?
        };
        let jingles = {
            let mut q = c.prepare("SELECT playlist_id FROM system_folders WHERE kind='jingles'")?;
            q.query_map([], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<HashSet<_>>>()?
        };
        let pending =
            introductions::pending(&c)?.map(|(track, id, _)| (track, id, "paired".into()));
        let mut model = Forecast {
            intros,
            jingles,
            pending,
            labels,
            groups: std::sync::Arc::new(groups),
            bags,
            rules,
            queue,
            counter,
            profiles: std::sync::Arc::new(profiles),
            smart,
            transition: if !processing {
                0
            } else if smart {
                3
            } else {
                c.query_row(
                    "SELECT transition_seconds FROM audio_settings WHERE singleton=1",
                    [],
                    |r| r.get(0),
                )?
            },
        };
        let mut history = Vec::new();
        {
            let mut s=c.prepare("SELECT p.id,p.track_id,p.started,p.ended,p.status,coalesce(o.playlist_id,'main'),coalesce(o.kind,'main') FROM plays p LEFT JOIN play_origins o ON o.play_id=p.id WHERE p.ended IS NOT NULL ORDER BY p.id DESC LIMIT 10")?;
            for r in s.query_map([], |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, f64>(2)?,
                    r.get::<_, f64>(3)?,
                    r.get::<_, String>(4)?,
                    r.get::<_, String>(5)?,
                    r.get::<_, String>(6)?,
                ))
            })? {
                let (id, t, start, end, status, p, reason) = r?;
                if let Some(track) = tracks.get(&t) {
                    history.push(AirEntry {
                        play_id: Some(id),
                        track: track.clone(),
                        playlist: model.label(&p),
                        reason,
                        started_at: start,
                        ended_at: Some(end),
                        expected_end: None,
                        status,
                        estimated: false,
                        will_interrupt: false,
                    });
                }
            }
        }
        let mut cursor = at;
        let mut playing = None;
        if let Some((track, started)) = current {
            let record:Option<(i64,String,String)>=c.query_row("SELECT p.id,coalesce(o.playlist_id,'main'),coalesce(o.kind,'main') FROM plays p LEFT JOIN play_origins o ON o.play_id=p.id WHERE p.track_id=?1 AND p.started=?2 AND p.status='playing' ORDER BY p.id DESC LIMIT 1",params![track.id,started],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
            if let Some((play, p, reason)) = record {
                let natural = model
                    .natural_end(started + pause_delta, &track, &reason)
                    .max(at);
                let interruption = model.interrupt_at(
                    at,
                    natural,
                    matches!(reason.as_str(), "scheduled" | "intro" | "paired"),
                );
                cursor = interruption.unwrap_or(natural);
                if reason == "main" && interruption.is_none() {
                    model.counter += 1;
                }
                playing = Some(AirEntry {
                    play_id: Some(play),
                    track,
                    playlist: model.label(&p),
                    reason,
                    started_at: started,
                    ended_at: None,
                    expected_end: Some(cursor),
                    status: "playing".into(),
                    estimated: false,
                    will_interrupt: interruption.is_some(),
                });
            }
        }
        // All database reads are complete before simulating; release the broadcaster's DB lock.
        drop(c);
        let upcoming = model.upcoming(cursor);
        Ok(AirSnapshot {
            delivery,
            server_time: at,
            is_online: online,
            current: playing,
            history,
            upcoming,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn lab() -> (PathBuf, Db, String, String, Vec<Track>) {
        let root = std::env::temp_dir().join(format!("vachacast-air-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let jingles = db.create_playlist("Jingles").unwrap();
        let podcast = db.create_playlist("Podcast").unwrap();
        let tracks: Vec<_> = (0..6)
            .map(|i| Track {
                id: format!("{:064x}", i + 1),
                artist: if i < 2 {
                    format!("Artist {i}")
                } else {
                    "Same".into()
                },
                title: "Same title".into(),
                album: "Same".into(),
                art: "/covers/fallback.svg".into(),
                duration: if i < 2 { 5. } else { 2. },
                path: format!("library/{i}.mp3"),
            })
            .collect();
        for t in &tracks {
            db.add(t, &t.id, &track_metadata_hash(t)).unwrap();
        }
        db.move_tracks(
            "main",
            0,
            &tracks[..2].iter().map(|t| t.id.clone()).collect::<Vec<_>>(),
        )
        .unwrap();
        db.move_tracks(
            &jingles.id,
            0,
            &tracks[2..5]
                .iter()
                .map(|t| t.id.clone())
                .collect::<Vec<_>>(),
        )
        .unwrap();
        db.move_tracks(&podcast.id, 0, &[tracks[5].id.clone()])
            .unwrap();
        let mut s = db.playlist_settings(&jingles.id).unwrap();
        s.enabled = true;
        s.every = Some(2);
        db.save_playlist_settings(&jingles.id, &s, 90).unwrap();
        (root, db, jingles.id, podcast.id, tracks)
    }
    fn start(db: &Db) -> (Track, i64) {
        db.fill(None).unwrap();
        let (seq, id) = db.queue().unwrap()[0].clone();
        let t = db
            .rotation_tracks()
            .unwrap()
            .into_iter()
            .find(|t| t.id == id)
            .unwrap();
        let play = db.start(seq, &id, 100.).unwrap();
        db.fill(Some(&t.artist)).unwrap();
        (t, play)
    }
    fn state(db: &Db) -> serde_json::Value {
        let c = db.connection.lock().unwrap();
        let tables = [
            ("queue", "seq"),
            ("plays", "id"),
            ("play_origins", "play_id"),
            ("shuffle_bags", "playlist_id"),
            ("playlist_settings", "playlist_id"),
            ("scheduler_state", "id"),
            ("playlists", "id"),
        ];
        let mut result = serde_json::Map::new();
        for (table, order) in tables {
            let mut s = c
                .prepare(&format!("SELECT * FROM {table} ORDER BY {order}"))
                .unwrap();
            let cols = s.column_count();
            let rows = s
                .query_map([], |r| {
                    let values = (0..cols)
                        .map(|i| format!("{:?}", r.get_ref(i).unwrap()))
                        .collect::<Vec<_>>();
                    Ok(values)
                })
                .unwrap()
                .collect::<rusqlite::Result<Vec<_>>>()
                .unwrap();
            result.insert(table.into(), serde_json::to_value(rows).unwrap());
        }
        result.into()
    }
    #[test]
    fn transition_forecast_shortens_only_ordinary_boundaries_and_keeps_pause_offset() {
        let (root, db, _, podcast, tracks) = lab();
        db.fill(None).unwrap();
        let (seq, id) = db.queue().unwrap()[0].clone();
        let track = tracks.iter().find(|t| t.id == id).unwrap().clone();
        let play = db.start(seq, &id, 100.).unwrap();
        db.save_transition_settings(crate::db::TransitionSettings {
            processing: true,
            smart: false,
            seconds: 2,
            revision: 0,
        })
        .unwrap();
        let model = db
            .air_snapshot_offset(101., true, Some((track.clone(), 100.)), 0.)
            .unwrap();
        assert!((model.current.unwrap().expected_end.unwrap() - 103.).abs() < 1e-8);
        assert!((model.upcoming[0].started_at - 103.).abs() < 1e-8);
        let mut rule = db.playlist_settings(&podcast).unwrap();
        rule.enabled = true;
        rule.schedule_at = Some(110);
        rule.interrupt = false;
        db.save_playlist_settings(&podcast, &rule, 102).unwrap();
        let model = db
            .air_snapshot_offset(108., false, Some((track, 100.)), 7.)
            .unwrap();
        assert_eq!(model.current.unwrap().expected_end, Some(112.));
        assert_eq!(model.upcoming[0].started_at, 112.);
        assert_eq!(model.upcoming[0].reason, "scheduled");
        db.end(play, "completed", 112.).unwrap();
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn smart_forecast_has_overlap_without_measurements() {
        let (root, db, _, _, _) = lab();
        let (track, _) = start(&db);
        let mut settings = db.transition_settings().unwrap();
        settings.smart = true;
        db.save_transition_settings(settings).unwrap();
        let snapshot = db
            .air_snapshot(101., true, Some((track.clone(), 100.)))
            .unwrap();
        assert_eq!(
            snapshot.current.unwrap().expected_end,
            Some(100. + track.duration - 0.65)
        );
        assert_eq!(
            snapshot.upcoming[0].started_at,
            100. + track.duration - 0.65
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn bypass_forecast_uses_original_duration_without_overlap() {
        let (root, db, _, _, tracks) = lab();
        let (track, _) = start(&db);
        let mut setting = db.transition_settings().unwrap();
        setting.smart = true;
        setting.seconds = 3;
        setting.processing = false;
        db.save_transition_settings(setting).unwrap();
        let profile = r#"{"duration":1,"start":1,"end":2,"pad_in":0,"pad_out":0,"head":3,"tail":3,"loudness":-14,"range":3,"bass":1,"high":1}"#;
        for t in &tracks {
            db.connection.lock().unwrap().execute(
                "INSERT INTO audio_profiles(track_id,source_hash,profile) SELECT id,audio_hash,?2 FROM tracks WHERE id=?1",
                params![t.id, profile]).unwrap();
        }
        let snapshot = db
            .air_snapshot(101., true, Some((track.clone(), 100.)))
            .unwrap();
        assert_eq!(
            snapshot.current.unwrap().expected_end,
            Some(100. + track.duration)
        );
        assert_eq!(snapshot.upcoming[0].started_at, 100. + track.duration);
        assert!(snapshot.upcoming.iter().all(|e| e.track.duration >= 2.));
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn read_only_ten_item_forecast_matches_actual_main_and_jingle_selections() {
        let (root, db, jingles, _, _) = lab();
        let (track, play) = start(&db);
        let before = state(&db);
        let a = db
            .air_snapshot(101., true, Some((track.clone(), 100.)))
            .unwrap();
        let b = db.air_snapshot(101., true, Some((track, 100.))).unwrap();
        assert_eq!(
            serde_json::to_value(&a).unwrap(),
            serde_json::to_value(&b).unwrap()
        );
        assert_eq!(state(&db), before);
        assert_eq!(a.upcoming.len(), 10);
        assert!(a.history.is_empty());
        assert_eq!(a.upcoming[1].playlist.id, jingles);
        assert_eq!(a.upcoming[1].reason, "interval");
        db.end(play, "completed", 105.).unwrap();
        let mut at = 105.;
        for expected in &a.upcoming {
            let (t, play, reason) = if let Some(s) = db.next_extra(at).unwrap() {
                let p = db.start_extra(&s, at).unwrap();
                (
                    s.track,
                    p,
                    if s.scheduled { "scheduled" } else { "interval" },
                )
            } else {
                db.fill(None).unwrap();
                let (seq, id) = db.queue().unwrap()[0].clone();
                let t = db
                    .rotation_tracks()
                    .unwrap()
                    .into_iter()
                    .find(|t| t.id == id)
                    .unwrap();
                let p = db.start(seq, &id, at).unwrap();
                (t, p, "main")
            };
            assert_eq!(t.id, expected.track.id);
            assert_eq!(reason, expected.reason);
            assert_eq!(at, expected.started_at);
            at += t.duration;
            db.end(play, "completed", at).unwrap();
        }
        let after = db.air_snapshot(at, false, None).unwrap();
        assert_eq!(after.history.len(), 10);
        assert!(after.history.iter().any(|p| p.reason == "interval"));
        assert!(
            after
                .history
                .windows(2)
                .all(|w| w[0].play_id > w[1].play_id)
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn scheduled_interruption_precedes_interval_without_counting_interrupted_main() {
        let (root, db, jingles, podcast, _) = lab();
        let (track, play) = start(&db);
        let mut s = db.playlist_settings(&podcast).unwrap();
        s.enabled = true;
        s.schedule_at = Some(103);
        s.interrupt = true;
        db.save_playlist_settings(&podcast, &s, 90).unwrap();
        let before = state(&db);
        let data = db.air_snapshot(101., true, Some((track, 100.))).unwrap();
        assert_eq!(state(&db), before);
        let current = data.current.unwrap();
        assert!(current.will_interrupt);
        assert_eq!(current.expected_end, Some(103.));
        assert_eq!(data.upcoming[0].playlist.id, podcast);
        assert_eq!(data.upcoming[0].reason, "scheduled");
        assert_eq!(data.upcoming[0].started_at, 103.);
        assert_eq!(data.upcoming[1].reason, "main");
        assert_eq!(data.upcoming[2].reason, "main");
        assert_eq!(data.upcoming[3].playlist.id, jingles);
        db.end(play, "interrupted", 103.).unwrap();
        let actual = db.next_extra(103.).unwrap().unwrap();
        assert_eq!(actual.track.id, data.upcoming[0].track.id);
        db.start_extra(&actual, 103.).unwrap();
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn after_end_schedule_and_interval_remain_separate_and_scheduled_tracks_serialize() {
        let (root, db, jingles, podcast, _) = lab();
        let (track, _) = start(&db);
        let mut j = db.playlist_settings(&jingles).unwrap();
        j.every = Some(1);
        j.schedule_at = Some(104);
        j.interrupt = true;
        db.save_playlist_settings(&jingles, &j, 90).unwrap();
        let mut p = db.playlist_settings(&podcast).unwrap();
        p.enabled = true;
        p.schedule_at = Some(103);
        p.interrupt = false;
        db.save_playlist_settings(&podcast, &p, 90).unwrap();
        let data = db.air_snapshot(101., true, Some((track, 100.))).unwrap();
        assert_eq!(data.current.unwrap().expected_end, Some(104.));
        assert_eq!(data.upcoming[0].playlist.id, jingles);
        assert_eq!(data.upcoming[0].reason, "scheduled");
        assert_eq!(data.upcoming[1].playlist.id, podcast);
        assert_eq!(data.upcoming[1].started_at, 106.);
        assert!(!data.upcoming[1].will_interrupt);
        assert_eq!(data.upcoming[2].reason, "main");
        assert_eq!(data.upcoming[3].reason, "interval");
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn future_one_shot_without_main_returns_only_real_events_and_empty_due_is_not_consumed() {
        let (root, db, _, podcast, tracks) = lab();
        db.connection
            .lock()
            .unwrap()
            .execute("DELETE FROM playlist_tracks WHERE playlist_id='main'", [])
            .unwrap();
        let mut p = db.playlist_settings(&podcast).unwrap();
        p.enabled = true;
        p.schedule_at = Some(200);
        db.save_playlist_settings(&podcast, &p, 90).unwrap();
        let before = state(&db);
        let data = db.air_snapshot(100., false, None).unwrap();
        assert_eq!(state(&db), before);
        assert_eq!(data.upcoming.len(), 1);
        assert_eq!(data.upcoming[0].track.id, tracks[5].id);
        assert_eq!(data.upcoming[0].started_at, 200.);
        db.connection
            .lock()
            .unwrap()
            .execute(
                "DELETE FROM playlist_tracks WHERE playlist_id=?1",
                [&podcast],
            )
            .unwrap();
        let before = state(&db);
        assert!(
            db.air_snapshot(300., false, None)
                .unwrap()
                .upcoming
                .is_empty()
        );
        assert_eq!(state(&db), before);
        assert_eq!(
            db.playlist_settings(&podcast).unwrap().schedule_status,
            "pending"
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn old_bag_json_without_draw_counter_still_predicts_actual_selection() {
        let (root, db, jingles, _, tracks) = lab();
        let (track, _) = start(&db);
        let ids = tracks[2..5]
            .iter()
            .map(|t| t.id.clone())
            .collect::<Vec<_>>();
        let legacy = serde_json::json!({"known":ids,"remaining":ids,"last":null}).to_string();
        db.connection
            .lock()
            .unwrap()
            .execute(
                "INSERT INTO shuffle_bags VALUES(?1,?2)",
                params![jingles, legacy],
            )
            .unwrap();
        let before = state(&db);
        let data = db.air_snapshot(101., true, Some((track, 100.))).unwrap();
        assert_eq!(state(&db), before);
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE scheduler_state SET main_completed=2", [])
            .unwrap();
        let selection = db.next_extra(110.).unwrap().unwrap();
        assert_eq!(selection.track.id, data.upcoming[1].track.id);
        db.start_extra(&selection, 110.).unwrap();
        let saved: String = db
            .connection
            .lock()
            .unwrap()
            .query_row(
                "SELECT state FROM shuffle_bags WHERE playlist_id=?1",
                [&jingles],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&saved).unwrap()["draws"],
            1
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn stale_live_hint_does_not_count_an_already_ended_track_twice() {
        let (root, db, jingles, _, _) = lab();
        let (track, play) = start(&db);
        db.end(play, "completed", 105.).unwrap();
        let data = db.air_snapshot(105., true, Some((track, 100.))).unwrap();
        assert!(data.current.is_none());
        assert_eq!(data.upcoming[0].reason, "main");
        assert_eq!(data.upcoming[1].playlist.id, jingles);
        assert_eq!(data.history[0].play_id, Some(play));
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
