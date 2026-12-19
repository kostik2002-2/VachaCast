//! Durable playlist insertions. No audio processing: identities are imported audio IDs.
use super::*;
use anyhow::Context;
use rand::{SeedableRng, seq::SliceRandom};
use serde::Deserialize;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct PlaylistSettings {
    pub name: String,
    pub revision: i64,
    pub enabled: bool,
    pub every: Option<i64>,
    pub schedule_at: Option<i64>,
    pub interrupt: bool,
    #[serde(default)]
    pub jingle: Option<bool>,
    #[serde(default)]
    pub schedule_status: String,
}

#[derive(Clone)]
pub struct ExtraSelection {
    pub track: Track,
    pub playlist: String,
    pub scheduled: bool,
    pub introduction: bool,
    pub continuation: bool,
    pub song: Option<Track>,
    bag: Bag,
}
#[derive(Clone, Default, Serialize, Deserialize)]
pub(super) struct Bag {
    known: Vec<String>,
    remaining: Vec<String>,
    last: Option<String>,
    #[serde(default)]
    draws: u64,
}
fn with_intro(c: &Connection, mut s: ExtraSelection) -> ExtraSelection {
    if let Ok(Some(t)) = introductions::intro(c, &s.playlist) {
        s.song = Some(s.track.clone());
        s.track = t;
        s.introduction = true;
    }
    s
}
fn draw(c: &Connection, playlist: &str) -> Result<Option<(Track, Bag)>> {
    let mut statement = c.prepare("SELECT track_id FROM playlist_tracks WHERE playlist_id=?1")?;
    let ids = statement
        .query_map([playlist], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<std::collections::HashSet<_>>>()?;
    let tracks: Vec<_> = read_tracks_from(c, 1)?
        .into_iter()
        .filter(|t| ids.contains(&t.id))
        .collect();
    if tracks.is_empty() {
        return Ok(None);
    }
    let json: Option<String> = c
        .query_row(
            "SELECT state FROM shuffle_bags WHERE playlist_id=?1",
            [playlist],
            |r| r.get(0),
        )
        .optional()?;
    let bag: Bag = match json {
        Some(s) => serde_json::from_str(&s)?,
        None => Bag::default(),
    };
    Ok(draw_from(playlist, &tracks, bag))
}
// The same saved bag produces the same next draw in a read-only forecast and
// at actual start. The playlist's random ID and advancing bag seed each draw.
pub(super) fn draw_from(playlist: &str, tracks: &[Track], mut bag: Bag) -> Option<(Track, Bag)> {
    if tracks.is_empty() {
        return None;
    }
    bag.remaining
        .retain(|id| tracks.iter().any(|t| &t.id == id));
    for t in tracks {
        if !bag.known.contains(&t.id) {
            bag.remaining.push(t.id.clone());
        }
    }
    bag.known = tracks.iter().map(|t| t.id.clone()).collect();
    if bag.remaining.is_empty() {
        bag.remaining = bag.known.clone();
    }
    let mut hash = Sha256::new();
    hash.update(playlist.as_bytes());
    hash.update(serde_json::to_vec(&bag).expect("Bag serializes"));
    let seed: [u8; 32] = hash.finalize().into();
    bag.remaining
        .shuffle(&mut rand::rngs::StdRng::from_seed(seed));
    // Never repeat across cycle boundaries while another eligible ID exists.
    let at = bag
        .remaining
        .iter()
        .position(|id| Some(id) != bag.last.as_ref())
        .unwrap_or(0);
    let id = bag.remaining.remove(at);
    bag.last = Some(id.clone());
    bag.draws = bag.draws.wrapping_add(1);
    Some((tracks.iter().find(|t| t.id == id).unwrap().clone(), bag))
}

pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS playlist_settings(
        playlist_id TEXT PRIMARY KEY REFERENCES playlists(id) ON DELETE CASCADE,
        enabled INTEGER NOT NULL DEFAULT 0, every_n INTEGER,
        baseline INTEGER NOT NULL DEFAULT 0, schedule_at INTEGER,
        interrupt INTEGER NOT NULL DEFAULT 0, schedule_status TEXT NOT NULL DEFAULT 'off');
        CREATE TABLE IF NOT EXISTS scheduler_state(id INTEGER PRIMARY KEY CHECK(id=1), main_completed INTEGER NOT NULL);
        INSERT OR IGNORE INTO scheduler_state VALUES(1,0);
        CREATE TABLE IF NOT EXISTS shuffle_bags(playlist_id TEXT PRIMARY KEY REFERENCES playlists(id) ON DELETE CASCADE,state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS play_origins(play_id INTEGER PRIMARY KEY REFERENCES plays(id),playlist_id TEXT NOT NULL,kind TEXT NOT NULL);
        PRAGMA user_version=4;")?;
    tx.commit()?;
    Ok(())
}
#[derive(Clone)]
pub(super) struct Candidate {
    pub id: String,
    pub scheduled: bool,
    pub interrupt: bool,
    pub priority: i64,
    pub intro: bool,
    pub jingle: bool,
    pub duration: f64,
}
// A pending folder introduction replaces a leading ordinary-jingle slot.
// Preview and forecast use this same pure rule; only actual selection consumes skips.
pub(super) fn prioritize(
    mut ready: Vec<Candidate>,
    future_intro: Option<f64>,
    at: f64,
) -> (Option<Candidate>, Vec<Candidate>) {
    ready.sort_by(|a, b| {
        (!a.scheduled, a.scheduled && !a.interrupt, a.priority, &a.id).cmp(&(
            !b.scheduled,
            b.scheduled && !b.interrupt,
            b.priority,
            &b.id,
        ))
    });
    let leading = ready.iter().take_while(|r| r.jingle).count();
    let replace = leading > 0
        && (ready.get(leading).is_some_and(|r| r.intro)
            || (leading == ready.len()
                && future_intro.is_some_and(|t| t > at && t <= at + ready[0].duration)));
    let skipped = if replace {
        ready.drain(..leading).collect()
    } else {
        Vec::new()
    };
    (ready.into_iter().next(), skipped)
}
fn choose(
    c: &Connection,
    at: f64,
    completed_main: bool,
) -> Result<(Option<Candidate>, Vec<Candidate>)> {
    let delay = delivery::read(c)?.delay_seconds() as f64;
    let counter: i64 = c.query_row(
        "SELECT main_completed FROM scheduler_state WHERE id=1",
        [],
        |r| r.get(0),
    )?;
    let mut q = c.prepare("SELECT s.playlist_id,s.every_n,s.baseline,s.schedule_at,s.interrupt,s.schedule_status,
        EXISTS(SELECT 1 FROM system_folders f WHERE f.kind='jingles' AND f.playlist_id=s.playlist_id)
        FROM playlist_settings s WHERE s.enabled=1 AND EXISTS(SELECT 1 FROM playlist_tracks m JOIN tracks t ON t.id=m.track_id WHERE m.playlist_id=s.playlist_id AND t.enabled=1)")?;
    let rows = q.query_map([], |r| {
        Ok((
            r.get::<_, String>(0)?,
            r.get::<_, Option<i64>>(1)?,
            r.get::<_, i64>(2)?,
            r.get::<_, Option<i64>>(3)?,
            r.get::<_, bool>(4)?,
            r.get::<_, String>(5)?,
            r.get::<_, bool>(6)?,
        ))
    })?;
    let mut ready = Vec::new();
    let mut future: Option<f64> = None;
    for row in rows {
        let (id, every, baseline, scheduled_at, interrupt, status, jingle) = row?;
        let intro = introductions::intro(c, &id)?.is_some();
        let eligible = (status == "pending"
            && scheduled_at.is_some_and(|t| t as f64 - delay <= at))
            || every.is_some_and(|n| counter + i64::from(completed_main) - baseline >= n);
        let duration = if jingle && eligible {
            draw(c, &id)?.map_or(0., |(t, _)| t.duration)
        } else {
            0.
        };
        if status == "pending"
            && let Some(nominal) = scheduled_at
        {
            let time = nominal as f64 - delay;
            if time <= at {
                ready.push(Candidate {
                    id: id.clone(),
                    scheduled: true,
                    interrupt,
                    priority: nominal,
                    intro,
                    jingle,
                    duration,
                });
            } else if intro {
                future = Some(future.map_or(time, |old| old.min(time)));
            }
        }
        if every.is_some_and(|n| counter + i64::from(completed_main) - baseline >= n) {
            ready.push(Candidate {
                id,
                scheduled: false,
                interrupt: false,
                priority: baseline + every.unwrap(),
                intro,
                jingle,
                duration,
            });
        }
    }
    Ok(prioritize(ready, future, at))
}
fn consume_skips(c: &Connection, skipped: &[Candidate]) -> Result<()> {
    for s in skipped {
        if s.scheduled {
            c.execute("UPDATE playlist_settings SET schedule_status='skipped' WHERE playlist_id=?1 AND schedule_status='pending'", [&s.id])?;
        } else {
            c.execute("UPDATE playlist_settings SET baseline=(SELECT main_completed FROM scheduler_state WHERE id=1) WHERE playlist_id=?1", [&s.id])?;
        }
    }
    Ok(())
}
impl Db {
    pub fn playlist_settings(&self, id: &str) -> Result<PlaylistSettings> {
        let c = self.connection.lock().unwrap();
        ensure!(id != "main", "Invalid playlist settings");
        c.query_row("SELECT p.name,p.revision,coalesce(s.enabled,0),s.every_n,s.schedule_at,coalesce(s.interrupt,0),coalesce(s.schedule_status,'off'),EXISTS(SELECT 1 FROM jingle_folders WHERE playlist_id=p.id) FROM playlists p LEFT JOIN playlist_settings s ON s.playlist_id=p.id WHERE p.id=?1", [id], |r| Ok(PlaylistSettings {name:r.get(0)?,revision:r.get(1)?,enabled:r.get(2)?,every:r.get(3)?,schedule_at:r.get(4)?,interrupt:r.get(5)?,schedule_status:r.get(6)?,jingle:Some(r.get(7)?)})).optional()?.context("Playlist missing")
    }
    pub fn save_playlist_settings(
        &self,
        id: &str,
        input: &PlaylistSettings,
        at: i64,
    ) -> Result<()> {
        let name = input.name.trim();
        ensure!(
            id != "main"
                && !name.is_empty()
                && name.len() <= 512
                && name.chars().count() <= 120
                && !name.chars().any(char::is_control),
            "Invalid playlist settings"
        );
        ensure!(
            input.every.is_none_or(|n| (1..=10000).contains(&n)),
            "Invalid playlist interval"
        );
        // Unix seconds, UI explicitly presents Europe/Moscow. Bound year to 2100.
        ensure!(
            input
                .schedule_at
                .is_none_or(|n| (0..=4102444800).contains(&n)),
            "Invalid playlist schedule"
        );
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        let revision: Option<i64> = tx
            .query_row("SELECT revision FROM playlists WHERE id=?1", [id], |r| {
                r.get(0)
            })
            .optional()?;
        ensure!(
            revision.context("Playlist missing")? == input.revision,
            "Playlist changed"
        );
        let key = name.to_lowercase();
        ensure!(
            !tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM playlists WHERE name_key=?1 AND id<>?2)",
                params![key, id],
                |r| r.get::<_, bool>(0)
            )?,
            "Duplicate playlist name"
        );
        type PriorSettings = (bool, Option<i64>, Option<i64>, bool, String, i64);
        let old:Option<PriorSettings>=tx.query_row("SELECT enabled,every_n,schedule_at,interrupt,schedule_status,baseline FROM playlist_settings WHERE playlist_id=?1",[id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?))).optional()?;
        let counter: i64 = tx.query_row(
            "SELECT main_completed FROM scheduler_state WHERE id=1",
            [],
            |r| r.get(0),
        )?;
        let unchanged = old
            .as_ref()
            .is_some_and(|o| o.2 == input.schedule_at && o.3 == input.interrupt);
        let delay = delivery::read(&tx)?.delay_seconds();
        let reenabled = old
            .as_ref()
            .is_some_and(|o| !o.0 && input.enabled && o.4 == "pending");
        if !unchanged || (reenabled && delay > 0) {
            ensure!(
                input.schedule_at.is_none_or(|t| t - delay > at),
                "Invalid playlist schedule offset"
            );
            ensure!(
                input.schedule_at.is_none_or(|t| t > at),
                "Invalid playlist schedule: choose a future time"
            );
        }
        let status = if input.schedule_at.is_none() {
            "off"
        } else if unchanged {
            old.as_ref().unwrap().4.as_str()
        } else {
            "pending"
        };
        let baseline = old
            .as_ref()
            .filter(|o| o.0 == input.enabled && o.1 == input.every)
            .map(|o| o.5)
            .unwrap_or(counter);
        if introductions::protected(&tx, id)? {
            ensure!(
                name == "Джинглы" && input.jingle != Some(false),
                "Invalid playlist: protected folder"
            );
        }
        if let Some(jingle) = input.jingle {
            super::playlists::set_jingle(&tx, id, jingle)?;
        }
        tx.execute("INSERT INTO playlist_settings(playlist_id,enabled,every_n,baseline,schedule_at,interrupt,schedule_status) VALUES(?1,?2,?3,?4,?5,?6,?7) ON CONFLICT(playlist_id) DO UPDATE SET enabled=excluded.enabled,every_n=excluded.every_n,baseline=excluded.baseline,schedule_at=excluded.schedule_at,interrupt=excluded.interrupt,schedule_status=excluded.schedule_status", params![id,input.enabled,input.every,baseline,input.schedule_at,input.interrupt,status])?;
        tx.execute(
            "UPDATE playlists SET name=?1,name_key=?2,revision=revision+1 WHERE id=?3",
            params![name, key, id],
        )?;
        tx.commit()?;
        Ok(())
    }
    pub fn interrupt_due(&self, at: f64) -> Result<bool> {
        let c = self.connection.lock().unwrap();
        // This runs for every outgoing audio block. Keep the usual path a cheap
        // indexed existence check; resolve jingle collisions only for due cuts.
        let nominal = at + delivery::read(&c)?.delay_seconds() as f64;
        if !c.query_row("SELECT EXISTS(SELECT 1 FROM playlist_settings s WHERE s.enabled=1 AND s.interrupt=1 AND s.schedule_status='pending' AND s.schedule_at<=?1 AND EXISTS(SELECT 1 FROM playlist_tracks m JOIN tracks t ON t.id=m.track_id WHERE m.playlist_id=s.playlist_id AND t.enabled=1))", [nominal], |r| r.get::<_, bool>(0))? {
            return Ok(false);
        }
        Ok(choose(&c, at, false)?
            .0
            .is_some_and(|s| s.scheduled && s.interrupt))
    }
    // Called with the library gate held, through start_extra: settings/membership cannot change.
    // Read-only lookahead. The candidate is revalidated under library_gate at start.
    pub fn preview_extra(&self, at: f64, completed_main: bool) -> Result<Option<ExtraSelection>> {
        let c = self.connection.lock().unwrap();
        if let Some((track, playlist, scheduled)) = introductions::pending(&c)? {
            return Ok(Some(ExtraSelection {
                track,
                playlist,
                scheduled,
                bag: Bag::default(),
                introduction: false,
                continuation: true,
                song: None,
            }));
        }
        let (choice, _) = choose(&c, at, completed_main)?;
        let (id, scheduled) = choice.map_or((None, false), |s| (Some(s.id), s.scheduled));
        Ok(if let Some(id) = id {
            draw(&c, &id)?
                .map(|(track, bag)| ExtraSelection {
                    track,
                    bag,
                    playlist: id,
                    scheduled,
                    introduction: false,
                    continuation: false,
                    song: None,
                })
                .map(|s| with_intro(&c, s))
        } else {
            None
        })
    }
    pub fn next_extra(&self, at: f64) -> Result<Option<ExtraSelection>> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        if let Some((track, playlist, scheduled)) = introductions::pending(&tx)? {
            return Ok(Some(ExtraSelection {
                track,
                playlist,
                scheduled,
                bag: Bag::default(),
                introduction: false,
                continuation: true,
                song: None,
            }));
        }
        let scheduled_at = at + delivery::read(&tx)?.delay_seconds() as f64;
        // Due events on empty playlists are consumed once, rather than playing unexpected future uploads.
        tx.execute("UPDATE playlist_settings SET schedule_status='skipped' WHERE enabled=1 AND schedule_status='pending' AND schedule_at<=?1 AND NOT EXISTS(SELECT 1 FROM playlist_tracks m JOIN tracks t ON t.id=m.track_id WHERE m.playlist_id=playlist_settings.playlist_id AND t.enabled=1)",[scheduled_at])?;
        let (choice, skipped) = choose(&tx, at, false)?;
        consume_skips(&tx, &skipped)?;
        let (id, is_scheduled) = choice.map_or((None, false), |s| (Some(s.id), s.scheduled));
        let result = if let Some(id) = id {
            draw(&tx, &id)?
                .map(|(track, bag)| ExtraSelection {
                    track,
                    bag,
                    playlist: id,
                    scheduled: is_scheduled,
                    introduction: false,
                    continuation: false,
                    song: None,
                })
                .map(|s| with_intro(&tx, s))
        } else {
            None
        };
        tx.commit()?;
        Ok(result)
    }
    pub fn start_extra(&self, s: &ExtraSelection, at: f64) -> Result<i64> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        if s.continuation {
            ensure!(
                tx.execute(
                    "DELETE FROM intro_reservation WHERE id=1 AND playlist_id=?1 AND track_id=?2",
                    params![s.playlist, s.track.id]
                )? == 1,
                "Playlist changed"
            );
            tx.execute(
                "INSERT INTO plays(track_id,started,status) VALUES(?1,?2,'playing')",
                params![s.track.id, at],
            )?;
            let play = tx.last_insert_rowid();
            tx.execute(
                "INSERT INTO play_origins VALUES(?1,?2,'paired')",
                params![play, s.playlist],
            )?;
            tx.commit()?;
            return Ok(play);
        }
        let song = s.song.as_ref().unwrap_or(&s.track);
        ensure!(tx.query_row("SELECT EXISTS(SELECT 1 FROM playlist_settings s JOIN playlist_tracks m ON m.playlist_id=s.playlist_id JOIN tracks t ON t.id=m.track_id WHERE s.playlist_id=?1 AND s.enabled=1 AND m.track_id=?2 AND t.enabled=1)",params![s.playlist,song.id],|r|r.get::<_,bool>(0))?,"Playlist changed");
        if s.scheduled {
            let scheduled_at = at + delivery::read(&tx)?.delay_seconds() as f64;
            ensure!(tx.execute("UPDATE playlist_settings SET schedule_status='played' WHERE playlist_id=?1 AND schedule_status='pending' AND schedule_at<=?2",params![s.playlist,scheduled_at])?==1,"Playlist changed");
        } else {
            tx.execute("UPDATE playlist_settings SET baseline=(SELECT main_completed FROM scheduler_state WHERE id=1) WHERE playlist_id=?1",[&s.playlist])?;
        }
        tx.execute("INSERT INTO shuffle_bags VALUES(?1,?2) ON CONFLICT(playlist_id) DO UPDATE SET state=excluded.state",params![s.playlist,serde_json::to_string(&s.bag)?])?;
        if s.introduction {
            ensure!(
                introductions::intro(&tx, &s.playlist)?.is_some_and(|t| t.id == s.track.id),
                "Playlist changed"
            );
            tx.execute(
                "INSERT INTO intro_reservation VALUES(1,?1,?2,?3)",
                params![s.playlist, song.id, s.scheduled],
            )?;
        }
        tx.execute(
            "INSERT INTO plays(track_id,started,status) VALUES(?1,?2,'playing')",
            params![s.track.id, at],
        )?;
        let play = tx.last_insert_rowid();
        tx.execute(
            "INSERT INTO play_origins VALUES(?1,?2,?3)",
            params![
                play,
                s.playlist,
                if s.introduction {
                    "intro"
                } else if s.scheduled {
                    "scheduled"
                } else {
                    "interval"
                }
            ],
        )?;
        tx.commit()?;
        Ok(play)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn lab() -> (PathBuf, Db, String, Vec<Track>) {
        let root =
            std::env::temp_dir().join(format!("vachacast-schedule-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let p = db.create_playlist("Same jingles").unwrap();
        let tracks: Vec<_> = (0..3)
            .map(|i| Track {
                id: format!("{:064x}", i + 1),
                artist: "Same".into(),
                title: "Same".into(),
                album: "Same".into(),
                art: "/covers/fallback.svg".into(),
                duration: 1.,
                path: format!("library/{i}.mp3"),
            })
            .collect();
        for t in &tracks {
            db.add(t, &t.id, &track_metadata_hash(t)).unwrap();
        }
        db.move_tracks(
            &p.id,
            0,
            &tracks.iter().map(|t| t.id.clone()).collect::<Vec<_>>(),
        )
        .unwrap();
        (root, db, p.id, tracks)
    }
    #[test]
    fn folder_gain_survives_legacy_updates_and_leaves_schedule_intact() {
        let (root, db, id, _) = lab();
        settings(&db, &id, Some(3), None, false);
        let mut v = db.playlist_settings(&id).unwrap();
        assert_eq!(v.jingle, Some(false));
        v.jingle = Some(true);
        db.save_playlist_settings(&id, &v, 100).unwrap();
        let mut old = db.playlist_settings(&id).unwrap();
        old.jingle = None;
        db.save_playlist_settings(&id, &old, 101).unwrap();
        let mut saved = db.playlist_settings(&id).unwrap();
        assert_eq!(saved.jingle, Some(true));
        assert_eq!(saved.every, Some(3));
        saved.jingle = Some(false);
        db.save_playlist_settings(&id, &saved, 102).unwrap();
        assert_eq!(db.playlist_settings(&id).unwrap().jingle, Some(false));
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    fn settings(db: &Db, id: &str, every: Option<i64>, scheduled: Option<i64>, interrupt: bool) {
        let mut s = db.playlist_settings(id).unwrap();
        s.enabled = true;
        s.every = every;
        s.schedule_at = scheduled;
        s.interrupt = interrupt;
        db.save_playlist_settings(id, &s, 100).unwrap();
    }
    #[test]
    fn settings_validate_protect_main_and_use_revision_without_rearming_completed_schedule() {
        let (root, db, id, _) = lab();
        let mut s = db.playlist_settings(&id).unwrap();
        assert!(!s.enabled);
        assert_eq!(s.every, None);
        assert!(db.playlist_settings("main").is_err());
        assert!(db.save_playlist_settings("main", &s, 100).is_err());
        s.every = Some(0);
        assert!(db.save_playlist_settings(&id, &s, 100).is_err());
        s.every = Some(4);
        s.schedule_at = Some(99);
        assert!(db.save_playlist_settings(&id, &s, 100).is_err());
        s.schedule_at = Some(110);
        s.enabled = true;
        db.save_playlist_settings(&id, &s, 100).unwrap();
        assert!(db.save_playlist_settings(&id, &s, 100).is_err());
        let selection = db.next_extra(111.).unwrap().unwrap();
        let play = db.start_extra(&selection, 111.).unwrap();
        db.end(play, "completed", 112.).unwrap();
        s = db.playlist_settings(&id).unwrap();
        s.name = "Renamed".into();
        db.save_playlist_settings(&id, &s, 200).unwrap();
        assert_eq!(db.playlist_settings(&id).unwrap().schedule_status, "played");
        assert!(db.next_extra(201.).unwrap().is_none());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn interval_counts_only_completed_main_tracks_and_survives_restart() {
        let (root, db, id, tracks) = lab();
        settings(&db, &id, Some(2), None, false);
        assert!(db.next_extra(101.).unwrap().is_none());
        // Use the public main start/end path, including duplicate end and interruption.
        db.move_tracks(
            "main",
            db.playlists()
                .unwrap()
                .0
                .into_iter()
                .find(|p| p.id == "main")
                .unwrap()
                .revision,
            &[tracks[0].id.clone()],
        )
        .unwrap();
        for status in ["interrupted", "completed"] {
            db.fill(None).unwrap();
            let (seq, t) = db.queue().unwrap()[0].clone();
            let p = db.start(seq, &t, 101.).unwrap();
            db.end(p, status, 102.).unwrap();
            db.end(p, "completed", 103.).unwrap();
        }
        assert!(db.next_extra(103.).unwrap().is_none());
        drop(db);
        let db = Db::open(&root).unwrap();
        db.recover(104.).unwrap();
        db.fill(None).unwrap();
        let (seq, t) = db.queue().unwrap()[0].clone();
        let p = db.start(seq, &t, 104.).unwrap();
        db.end(p, "completed", 105.).unwrap();
        let s = db.next_extra(106.).unwrap().unwrap();
        assert!(!s.scheduled);
        let p = db.start_extra(&s, 106.).unwrap();
        db.end(p, "completed", 107.).unwrap();
        assert!(db.next_extra(108.).unwrap().is_none());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn same_tags_different_ids_shuffle_without_repeats_and_persist_across_restarts() {
        let (root, mut db, id, tracks) = lab();
        settings(&db, &id, Some(1), None, false);
        assert!(
            db.add(&tracks[0], &tracks[0].id, &track_metadata_hash(&tracks[0]))
                .is_err()
        );
        let mut edited = tracks[1].clone();
        edited.title = tracks[0].title.clone();
        db.edit_track(&edited).unwrap();
        let mut drawn = Vec::new();
        for cycle in 0..4 {
            let mut round = std::collections::HashSet::new();
            for _ in 0..3 {
                db.connection
                    .lock()
                    .unwrap()
                    .execute(
                        "UPDATE scheduler_state SET main_completed=main_completed+1",
                        [],
                    )
                    .unwrap();
                let s = db.next_extra(110.).unwrap().unwrap();
                assert!(round.insert(s.track.id.clone()));
                assert_ne!(drawn.last(), Some(&s.track.id));
                drawn.push(s.track.id.clone());
                let p = db.start_extra(&s, 110.).unwrap();
                db.end(p, "completed", 111.).unwrap();
                drop(db);
                db = Db::open(&root).unwrap();
            }
            assert_eq!(round.len(), 3, "cycle {cycle}");
        }
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn one_shot_consumed_at_start_even_after_crash_and_empty_due_is_skipped() {
        let (root, db, id, _) = lab();
        settings(&db, &id, None, Some(110), true);
        assert!(!db.interrupt_due(109.).unwrap());
        assert!(db.interrupt_due(110.).unwrap());
        let s = db.next_extra(112.).unwrap().unwrap();
        assert!(s.scheduled);
        db.start_extra(&s, 112.).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        db.recover(115.).unwrap();
        assert!(!db.interrupt_due(115.).unwrap());
        assert!(db.next_extra(115.).unwrap().is_none());
        let empty = db.create_playlist("Empty").unwrap();
        settings(&db, &empty.id, None, Some(120), true);
        assert!(db.next_extra(121.).unwrap().is_none());
        assert_eq!(
            db.playlist_settings(&empty.id).unwrap().schedule_status,
            "skipped"
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn due_schedule_precedes_interval_and_single_track_can_repeat() {
        let (root, db, id, tracks) = lab();
        settings(&db, &id, Some(1), Some(110), false);
        let single = db.create_playlist("Single").unwrap();
        db.move_tracks(&single.id, 0, &[tracks[0].id.clone()])
            .unwrap();
        settings(&db, &single.id, Some(1), Some(110), true);
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE scheduler_state SET main_completed=1", [])
            .unwrap();
        let s = db.next_extra(110.).unwrap().unwrap();
        assert_eq!(s.playlist, single.id);
        assert!(s.scheduled);
        let p = db.start_extra(&s, 110.).unwrap();
        db.end(p, "completed", 111.).unwrap();
        let s = db.next_extra(111.).unwrap().unwrap();
        assert_eq!(s.playlist, id);
        assert!(s.scheduled);
        let p = db.start_extra(&s, 111.).unwrap();
        db.end(p, "completed", 112.).unwrap();
        // Scheduled playback deliberately does not consume the separately configured interval.
        let mut destinations = [id, single.id.clone()];
        destinations.sort();
        for (i, destination) in destinations.iter().enumerate() {
            let s = db.next_extra(112. + i as f64).unwrap().unwrap();
            assert!(!s.scheduled);
            assert_eq!(&s.playlist, destination);
            if s.playlist == single.id {
                assert_eq!(s.track.id, tracks[0].id);
            }
            db.start_extra(&s, 112. + i as f64).unwrap();
        }
        assert!(db.next_extra(114.).unwrap().is_none());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn disabled_schedule_stays_paused_and_membership_changes_prune_shuffle() {
        let (root, db, id, tracks) = lab();
        let mut s = db.playlist_settings(&id).unwrap();
        s.schedule_at = Some(110);
        db.save_playlist_settings(&id, &s, 100).unwrap();
        assert!(db.next_extra(120.).unwrap().is_none());
        s = db.playlist_settings(&id).unwrap();
        s.enabled = true;
        db.save_playlist_settings(&id, &s, 120).unwrap();
        let choice = db.next_extra(120.).unwrap().unwrap();
        let chosen = choice.track.id.clone();
        db.start_extra(&choice, 120.).unwrap();
        db.move_tracks(
            "main",
            db.playlists()
                .unwrap()
                .0
                .into_iter()
                .find(|p| p.id == "main")
                .unwrap()
                .revision,
            &[chosen],
        )
        .unwrap();
        let mut s = db.playlist_settings(&id).unwrap();
        s.every = Some(1);
        db.save_playlist_settings(&id, &s, 120).unwrap();
        db.connection
            .lock()
            .unwrap()
            .execute("UPDATE scheduler_state SET main_completed=1", [])
            .unwrap();
        let choice = db.next_extra(121.).unwrap().unwrap();
        assert!(tracks.iter().any(|t| t.id == choice.track.id));
        assert_ne!(choice.track.id, db.rotation_tracks().unwrap()[0].id);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
