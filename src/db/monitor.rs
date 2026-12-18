//! Admin HLS view: factual plays around the selected audio cue, followed by forecast.
use super::air::{AirEntry, AirPlaylist};
use super::*;
fn entry(r: &rusqlite::Row<'_>) -> rusqlite::Result<AirEntry> {
    let ended: Option<f64> = r.get(3)?;
    let started: f64 = r.get(2)?;
    let track = Track {
        id: r.get(1)?,
        artist: r.get(7)?,
        title: r.get(8)?,
        album: r.get(9)?,
        art: r.get(10)?,
        duration: r.get(11)?,
        path: r.get(12)?,
    };
    Ok(AirEntry {
        play_id: Some(r.get(0)?),
        track: track.clone(),
        playlist: AirPlaylist {
            id: r.get(5)?,
            name: r.get(6)?,
        },
        reason: r.get(13)?,
        started_at: started,
        ended_at: ended,
        expected_end: Some(ended.unwrap_or(started + track.duration)),
        status: r.get(4)?,
        estimated: false,
        will_interrupt: false,
    })
}
const SELECT: &str = "SELECT p.id,t.id,p.started,p.ended,p.status,coalesce(o.playlist_id,'main'),coalesce(pl.name,'Music'),t.artist,t.title,t.album,t.art,t.duration,t.path,coalesce(o.kind,'main') FROM plays p JOIN tracks t ON t.id=p.track_id LEFT JOIN play_origins o ON o.play_id=p.id LEFT JOIN playlists pl ON pl.id=o.playlist_id";
impl Db {
    pub fn monitor_view(
        &self,
        mut live: AirSnapshot,
        cue: Option<(i64, f64)>,
    ) -> Result<AirSnapshot> {
        let Some((id, _)) = cue else {
            live.current = None;
            live.history.clear();
            live.upcoming.clear();
            live.is_online = false;
            return Ok(live);
        };
        let c = self.connection.lock().unwrap();
        let current = c
            .query_row(&format!("{SELECT} WHERE p.id=?1"), [id], entry)
            .optional()?;
        let Some(mut current) = current else {
            anyhow::bail!("Monitor cue no longer available")
        };
        current.status = "playing".into();
        let history = c
            .prepare(&format!(
                "{SELECT} WHERE p.id<?1 AND coalesce(o.kind,'')<>'intro' ORDER BY p.id DESC LIMIT 10"
            ))?
            .query_map([id], entry)?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        let mut future = c
            .prepare(&format!(
                "{SELECT} WHERE p.id>?1 AND coalesce(o.kind,'')<>'intro' ORDER BY p.id LIMIT 10"
            ))?
            .query_map([id], entry)?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        for next in live.upcoming {
            if future.len() >= 10 {
                break;
            }
            future.push(next);
        }
        live.current = Some(current);
        live.history = history;
        live.upcoming = future;
        Ok(live)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn delayed_history_is_factual_and_read_only() {
        let root =
            std::env::temp_dir().join(format!("vachacast-monitor-db-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        for n in 1..=4 {
            let track = Track {
                id: format!("{n:064x}"),
                artist: "Test".into(),
                title: format!("Song {n}"),
                album: "Lab".into(),
                art: "/covers/fallback.svg".into(),
                duration: 100.,
                path: format!("library/{n}.mp3"),
            };
            db.add(&track, &track.id, &track_metadata_hash(&track))
                .unwrap();
            db.connection
                .lock()
                .unwrap()
                .execute(
                    "INSERT INTO plays(track_id,started,ended,status) VALUES(?1,?2,?3,'completed')",
                    params![track.id, n as f64 * 100., (n + 1) as f64 * 100.],
                )
                .unwrap();
        }
        let live = db.air_snapshot_offset(550., true, None, 0.).unwrap();
        let delayed = db.monitor_view(live, Some((2, 25.))).unwrap();
        assert_eq!(delayed.current.unwrap().play_id, Some(2));
        assert_eq!(delayed.history[0].play_id, Some(1));
        assert_eq!(
            delayed
                .upcoming
                .iter()
                .map(|r| r.play_id)
                .collect::<Vec<_>>(),
            vec![Some(3), Some(4)]
        );
        let empty = db.monitor_view(delayed_without_current(&db), None).unwrap();
        assert!(empty.current.is_none() && empty.history.is_empty() && empty.upcoming.is_empty());
        assert_eq!(
            db.connection
                .lock()
                .unwrap()
                .query_row("SELECT count(*) FROM plays", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            4
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    fn delayed_without_current(db: &Db) -> AirSnapshot {
        db.air_snapshot_offset(550., true, None, 0.).unwrap()
    }
}
