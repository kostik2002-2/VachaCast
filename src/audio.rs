//! Scan one immutable library object at a time. Only small summaries enter SQLite.
use super::*;
use rusqlite::{OptionalExtension, params};
use serde::{Deserialize, Serialize};
use std::process::Stdio;
use tokio::io::{AsyncBufReadExt, BufReader};

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct Profile {
    pub duration: f64,
    start: f64,
    end: f64,
    pad_in: f64,
    pad_out: f64,
    head: f64,
    tail: f64,
    loudness: f64,
    range: f64,
    bass: f64,
    high: f64,
}
impl Profile {
    fn gain(self) -> f64 {
        let makeup = (-7.4 - self.loudness).clamp(-8., 12.);
        makeup + (makeup * 0.18).clamp(0., 1.4)
    }
}
/// Start ordinary songs slightly early, and cover a measured quiet outgoing tail.
/// Incoming attacks do not veto overlap: the smart mixer preserves their level.
pub fn smart_overlap(profile: Option<Profile>, outgoing: f64, incoming: f64) -> f64 {
    profile
        .map_or(0.65, |p| p.tail.max(0.65))
        .min(outgoing / 2.)
        .min(incoming / 2.)
        .clamp(0., 3.)
}
pub fn filters(profile: Option<Profile>, jingle: bool) -> String {
    let mut gain = 3.;
    let mut filters = String::new();
    if let Some(p) = profile {
        gain = p.gain();
        let pad = (p.pad_in * 44100.).round() as usize;
        let end_pad = (p.pad_out * 44100.).round() as usize;
        let ratio = 1.15 + (p.range * 0.055).clamp(0., 0.65);
        filters = format!(
            "atrim=start={:.6}:end={:.6},asetpts=PTS-STARTPTS,adelay={pad}S:all=1,apad=pad_len={end_pad},equalizer=f=110:t=q:w=0.9:g={:.2},equalizer=f=7400:t=q:w=1.05:g={:.2},acrossover=split=170 3600:order=4th[lo][mid][hi];\
             [lo]acompressor=threshold=0.19:ratio=1.5:attack=18:release=125[l];\
             [mid]acompressor=threshold=0.2:ratio={ratio:.3}:attack=15:release=120:knee=2.5[m];\
             [hi]acompressor=threshold=0.085:ratio=1.4:attack=6:release=75[h];\
             [l][m][h]amix=inputs=3:normalize=0,",
            p.start, p.end, p.bass, p.high
        );
    }
    if jingle {
        gain += 1.5;
    }
    format!("{filters}volume={gain:.2}dB")
}

// One continuous stereo bus, including overlaps. Leave headroom for MP3 reconstruction.
pub const MASTER: &str = "volume=1.4dB,aresample=176400,alimiter=limit=0.8:attack=1.25:release=9:level=false:latency=true,aresample=44100";

pub fn profile(c: &rusqlite::Connection, id: &str) -> Result<Option<Profile>> {
    let json:Option<String>=c.query_row("SELECT profile FROM audio_profiles a JOIN tracks t ON t.id=a.track_id AND t.audio_hash=a.source_hash WHERE t.id=?1 AND profile IS NOT NULL",[id],|r|r.get(0)).optional()?;
    Ok(json.and_then(|s| serde_json::from_str(&s).ok()))
}
pub fn jingle(db: &Db, selected: &Selected) -> Result<bool> {
    let Some(extra) = &selected.extra else {
        return Ok(false);
    };
    if extra.introduction {
        return Ok(true);
    }
    Ok(db.connection.lock().unwrap().query_row(
        "SELECT EXISTS(SELECT 1 FROM jingle_folders WHERE playlist_id=?1)",
        [&extra.playlist],
        |r| r.get(0),
    )?)
}
fn number(s: &str, marker: &str) -> Option<f64> {
    s.split_once(marker)?
        .1
        .split_whitespace()
        .next()?
        .parse::<f64>()
        .ok()
        .filter(|x| x.is_finite())
}
#[derive(Default)]
struct Meter {
    lead: f64,
    silence: Option<f64>,
    trailing: Option<(f64, f64)>,
    loudness: Option<f64>,
    range: f64,
    bass: Option<f64>,
    high: Option<f64>,
    total: Option<f64>,
    levels: Vec<f64>,
}
impl Meter {
    fn line(&mut self, line: &str) {
        let s = line.trim();
        if s.contains("silencedetect") {
            if let Some(t) = number(s, "silence_start:") {
                self.silence = Some(t);
            }
            if let Some(t) = number(s, "silence_end:")
                && let Some(start) = self.silence.take()
            {
                if start <= 0.001 {
                    self.lead = t;
                }
                self.trailing = Some((start, t));
            }
        } else if s.contains("ebur128") && s.contains(" M:") {
            self.levels.push(number(s, " M:").unwrap_or(-100.));
        } else if s.starts_with("I:") {
            self.loudness = number(s, "I:");
        } else if s.starts_with("LRA:") {
            self.range = number(s, "LRA:").unwrap_or(0.);
        } else if let Some(v) = number(s, "mean_volume:") {
            if s.contains("@bass ") {
                self.bass = Some(v);
            }
            if s.contains("@high ") {
                self.high = Some(v);
            }
            if s.contains("@total ") {
                self.total = Some(v);
            }
        }
    }
    fn finish(self, duration: f64) -> Result<Profile> {
        let loudness = self.loudness.context("Missing audio measurement")?;
        ensure!(loudness > -60. && duration > 0., "No measurable programme");
        let (mut start, mut end) = (0., duration);
        // Keep 80/120 ms of room around quiet edges, never trim internal pauses.
        if self.lead > 0.16 {
            start = (self.lead - 0.08).max(0.);
        }
        if let Some((from, to)) = self.trailing
            && to >= duration - 0.065
            && to - from > 0.2
        {
            end = (from + 0.12).min(duration);
        }
        if end - start < 0.5 {
            start = 0.;
            end = duration;
        }
        let pad_in = if self.lead < 0.04 && duration >= 1. {
            0.04
        } else {
            0.
        };
        let pad_out = if end == duration && duration >= 1. {
            0.06
        } else {
            0.
        };
        let first = (start * 10.).round() as usize + 3;
        let last = ((end * 10.).floor() as usize).min(self.levels.len());
        let levels = self.levels.get(first..last).unwrap_or_default();
        let quiet = |v: &&f64| **v < loudness - 8.;
        let head = levels.iter().take(30).take_while(quiet).count() as f64 / 10.;
        let tail = levels.iter().rev().take(30).take_while(quiet).count() as f64 / 10.;
        let correction = |band: Option<f64>, target: f64| match (band, self.total) {
            (Some(b), Some(t)) if b > -70. => ((target - (b - t)) * 0.45).clamp(-2., 2.5),
            _ => 0.,
        };
        Ok(Profile {
            duration: end - start + pad_in + pad_out,
            start,
            end,
            pad_in,
            pad_out,
            head,
            tail,
            loudness,
            range: self.range,
            bass: correction(self.bass, -3.5),
            high: correction(self.high, -14.),
        })
    }
}
async fn scan(path: &std::path::Path, duration: f64) -> Result<Profile> {
    ensure!(!path.is_symlink(), "Unsafe audio path");
    let filter = "asplit=4[a][b][c][d];[b]lowpass=f=160,volumedetect@bass,anullsink;[c]highpass=f=6000,volumedetect@high,anullsink;[d]volumedetect@total,anullsink;[a]silencedetect=n=-60dB:d=0.04,ebur128=framelog=info";
    let mut command = if std::path::Path::new("/usr/bin/nice").is_file() {
        let mut nice = tokio::process::Command::new("/usr/bin/nice");
        nice.args(["-n", "15", "ffmpeg"]);
        nice
    } else {
        tokio::process::Command::new("ffmpeg")
    };
    let mut child = command
        .args([
            "-nostdin",
            "-nostats",
            "-hide_banner",
            "-filter_threads",
            "1",
            "-threads",
            "1",
            "-readrate",
            "30",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
        ])
        .arg(path)
        .args([
            "-map", "0:a:0", "-vn", "-sn", "-dn", "-af", filter, "-f", "null", "-",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .kill_on_drop(true)
        .spawn()?;
    let mut lines = BufReader::new(child.stderr.take().context("Missing scan output")?).lines();
    let mut meter = Meter::default();
    while let Some(line) = lines.next_line().await? {
        meter.line(&line);
    }
    ensure!(child.wait().await?.success(), "Scan failed");
    meter.finish(duration)
}
async fn scan_one(app: &App) -> Result<bool> {
    let next=app.db.connection.lock().unwrap().query_row(
        "SELECT t.id,t.audio_hash,t.duration,t.path FROM tracks t LEFT JOIN audio_profiles a ON a.track_id=t.id
        WHERE t.enabled>=0 AND (a.track_id IS NULL OR a.source_hash<>t.audio_hash OR (a.profile IS NULL AND a.retry_at<=?1))
        ORDER BY t.rowid DESC LIMIT 1",[now() as i64],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,f64>(2)?,r.get::<_,String>(3)?))).optional()?;
    let Some((id, hash, duration, path)) = next else {
        return Ok(false);
    };
    let result = if path == format!("library/{id}.mp3")
        && id.len() == 64
        && id.bytes().all(|b| b.is_ascii_hexdigit())
    {
        tokio::time::timeout(
            Duration::from_secs_f64(60. + duration.clamp(0., 86400.) / 10.),
            scan(&app.config.root.join(path), duration),
        )
        .await
        .ok()
        .and_then(Result::ok)
    } else {
        None
    };
    if result.is_none() {
        tracing::warn!(event="audio_scan_retry",track_id=%id);
    }
    let json = result.map(|p| serde_json::to_string(&p)).transpose()?;
    app.db.connection.lock().unwrap().execute(
        "INSERT INTO audio_profiles(track_id,source_hash,profile,retry_at) SELECT id,audio_hash,?3,?4 FROM tracks WHERE id=?1 AND audio_hash=?2
        ON CONFLICT(track_id) DO UPDATE SET source_hash=excluded.source_hash,profile=excluded.profile,retry_at=excluded.retry_at",
        params![id,hash,json,now() as i64+3600])?;
    Ok(true)
}
pub async fn worker(app: App, mut stop: watch::Receiver<bool>) {
    while !*stop.borrow() {
        let began = Instant::now();
        let delay = tokio::select! {
            _=stop.changed()=>break,
            result=scan_one(&app)=>match result {
                Ok(true)=>began.elapsed().clamp(Duration::from_millis(300),Duration::from_secs(30)),
                Ok(false)=>Duration::from_secs(8),
                Err(e)=>{tracing::warn!(event="audio_scan_failed",error=%e);Duration::from_secs(30)}
            }
        };
        tokio::select! {_=stop.changed()=>break,_=tokio::time::sleep(delay)=>{}}
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn trims_only_edge_silence_and_limits_overlap() {
        let mut m = Meter::default();
        for line in [
            "I: -14 LUFS",
            "[silencedetect] silence_start: 0",
            "[silencedetect] silence_end: 1",
            "[silencedetect] silence_start: 8",
            "[silencedetect] silence_end: 10",
        ] {
            m.line(line);
        }
        m.levels = vec![-30.; 100];
        let p = m.finish(10.).unwrap();
        assert!((p.duration - 7.2).abs() < 0.001);
        assert_eq!(smart_overlap(Some(p), p.duration, p.duration), 3.);
        assert!(Meter::default().finish(1.).is_err());
    }

    #[test]
    fn smart_overlap_has_a_bounded_fallback_without_measurements() {
        assert_eq!(smart_overlap(None, 200., 180.), 0.65);
        assert_eq!(smart_overlap(None, 0.4, 200.), 0.2);
        assert_eq!(smart_overlap(None, 200., 0.2), 0.1);
    }
    #[test]
    fn protects_attacks_and_preserves_internal_breaks() {
        let mut m = Meter::default();
        for s in [
            "I: -12 LUFS",
            "[silencedetect] silence_start: 0",
            "[silencedetect] silence_end: 1",
            "[silencedetect] silence_start: 3",
            "[silencedetect] silence_end: 4",
        ] {
            m.line(s);
        }
        m.levels = vec![-12.; 100];
        let mut p = m.finish(10.).unwrap();
        assert_eq!(p.start, 0.92);
        assert_eq!(p.end, 10.);
        p.tail = 2.;
        assert_eq!(smart_overlap(Some(p), p.duration, p.duration), 2.);
        p.head = 1.;
        assert_eq!(smart_overlap(Some(p), p.duration, p.duration), 2.);
        assert_ne!(filters(Some(p), true), filters(Some(p), false));
    }
}
