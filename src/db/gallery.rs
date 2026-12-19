//! Public gallery context anchored to an actual play, independent of the HLS window.
use super::*;
use serde_json::{Value, json};
use std::collections::HashSet;

fn row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    let song = Track {
        id: r.get(2)?,
        artist: r.get(3)?,
        title: r.get(4)?,
        album: r.get(5)?,
        art: r.get(6)?,
        duration: r.get(7)?,
        path: r.get(8)?,
    };
    Ok(
        json!({"play_id":r.get::<_,i64>(0)?,"played_at":r.get::<_,f64>(1)?,"duration":song.duration,"song":song,"playlist":r.get::<_,String>(9)?,"is_jingle":r.get::<_,bool>(10)?}),
    )
}
const COLUMNS: &str = "SELECT p.id,p.started,t.id,t.artist,t.title,t.album,t.art,t.duration,t.path,COALESCE(pl.name,'Music'),(coalesce(o.kind,'')='intro' OR EXISTS(SELECT 1 FROM system_folders f WHERE f.kind='jingles' AND f.playlist_id=o.playlist_id)) FROM plays p JOIN tracks t ON t.id=p.track_id LEFT JOIN play_origins o ON o.play_id=p.id LEFT JOIN playlists pl ON pl.id=o.playlist_id";
fn neighbors(c: &Connection, play: i64, current: &str, past: bool) -> Result<Vec<Value>> {
    let order = if past {
        "p.id<?1 ORDER BY p.id DESC"
    } else {
        "p.id>?1 ORDER BY p.id"
    };
    let mut s = c.prepare(&format!(
        "{COLUMNS} WHERE coalesce(o.kind,\'\')<>\'intro\' AND {order} LIMIT 200"
    ))?;
    let mut seen = HashSet::from([current.to_string()]);
    let mut found = Vec::new();
    for item in s.query_map([play], row)? {
        let item = item?;
        let playlist = item["playlist"]
            .as_str()
            .unwrap_or("")
            .trim()
            .to_lowercase();
        if matches!(playlist.as_str(), "jingles" | "jingle" | "джинглы") {
            continue;
        }
        if seen.insert(item["song"]["id"].as_str().unwrap_or("").to_string()) {
            found.push(item);
        }
        if found.len() == 10 {
            break;
        }
    }
    Ok(found)
}
impl Db {
    pub fn playback_gallery(&self, play: Option<i64>, at: f64) -> Result<Option<Value>> {
        let c = self.connection.lock().unwrap();
        let selected = if let Some(id) = play {
            Some(id)
        } else {
            c.query_row(
                "SELECT id FROM plays WHERE started<=?1 ORDER BY id DESC LIMIT 1",
                [at],
                |r| r.get::<_, i64>(0),
            )
            .optional()?
            .or(c
                .query_row("SELECT id FROM plays ORDER BY id DESC LIMIT 1", [], |r| {
                    r.get::<_, i64>(0)
                })
                .optional()?)
        };
        let Some(id) = selected else { return Ok(None) };
        let current = c
            .query_row(&format!("{COLUMNS} WHERE p.id=?1"), [id], row)
            .optional()?;
        let Some(mut current) = current else {
            return Ok(None);
        };
        let key = current["song"]["id"].as_str().unwrap_or("");
        let past = neighbors(&c, id, key, true)?;
        let future = neighbors(&c, id, key, false)?;
        let duration = current["duration"].as_f64().unwrap_or(0.);
        let elapsed = (at - current["played_at"].as_f64().unwrap_or(at)).clamp(0., duration);
        current["elapsed"] = json!(elapsed);
        Ok(Some(
            json!({"now_playing":current,"song_history":past,"upcoming":future,"is_online":true}),
        ))
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn gallery_looks_beyond_ten_latest_plays_and_never_writes_history() {
        let root =
            std::env::temp_dir().join(format!("vachacast-gallery-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        {
            let c = db.connection.lock().unwrap();
            for n in 0..30 {
                let id = format!("{n:064x}");
                c.execute("INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash) VALUES(?1,'Artist',?2,'Album','/covers/fallback.svg',240,?3,?1,?1)",params![id,format!("Song {n}"),format!("library/{id}.mp3")]).unwrap();
                c.execute(
                    "INSERT INTO plays(track_id,started,ended,status) VALUES(?1,?2,?3,'completed')",
                    params![id, n as f64 * 240., (n + 1) as f64 * 240.],
                )
                .unwrap();
            }
        }
        let anchored = db.playback_gallery(Some(5), 29. * 240.).unwrap().unwrap();
        assert_eq!(anchored["now_playing"]["play_id"], 5);
        assert_eq!(anchored["song_history"][0]["play_id"], 4);
        assert_eq!(anchored["song_history"][1]["play_id"], 3);
        assert_eq!(anchored["upcoming"][0]["play_id"], 6);
        assert_eq!(anchored["upcoming"][1]["play_id"], 7);
        assert_eq!(
            db.playback_gallery(None, 4. * 240. + 30.).unwrap().unwrap()["now_playing"]["play_id"],
            5
        );
        assert!(db.playback_gallery(Some(9999), 0.).unwrap().is_none());
        assert_eq!(
            db.connection
                .lock()
                .unwrap()
                .query_row("SELECT count(*) FROM plays", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            30
        );
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
