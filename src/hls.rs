use anyhow::{Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::VecDeque,
    fs,
    path::{Path, PathBuf},
};

pub struct Hls {
    root: PathBuf,
    prefix: String,
    sequence: u64,
    samples: u64,
    start_samples: u64,
    pending: Vec<u8>,
    frames: usize,
    segments: VecDeque<(u64, String, f64)>,
    window: usize,
    current: Option<(i64, f64, f64, Value, u64)>,
    events: Vec<Value>,
}
fn synchsafe(n: usize) -> [u8; 4] {
    [
        ((n >> 21) & 127) as u8,
        ((n >> 14) & 127) as u8,
        ((n >> 7) & 127) as u8,
        (n & 127) as u8,
    ]
}
pub fn id3_timestamp(samples: u64) -> Vec<u8> {
    id3_tag(samples, None)
}
fn private_frame(owner: &[u8], data: &[u8]) -> Vec<u8> {
    let mut payload = owner.to_vec();
    payload.push(0);
    payload.extend_from_slice(data);
    let mut frame = b"PRIV".to_vec();
    frame.extend_from_slice(&(payload.len() as u32).to_be_bytes());
    frame.extend_from_slice(&[0, 0]);
    frame.extend(payload);
    frame
}
fn id3_tag(samples: u64, timeline: Option<&Value>) -> Vec<u8> {
    let mut frame = private_frame(
        b"com.apple.streaming.transportStreamTimestamp",
        &((samples * 90000 / 44100) & ((1 << 33) - 1)).to_be_bytes(),
    );
    if let Some(timeline) = timeline {
        let encoded = serde_json::to_vec(timeline).expect("JSON values serialize");
        if encoded.len() <= 262144 {
            // Stable wire identifier: existing site players must keep decoding buffered segments.
            frame.extend(private_frame(b"org.vachacast.timeline.v1", &encoded));
            if let Some(owner) = PLAYER_OWNER.get() {
                frame.extend(private_frame(owner.as_bytes(), &encoded));
            }
        } else {
            tracing::warn!(
                event = "hls_metadata_omitted",
                reason = "metadata_size_limit"
            );
        }
    }
    let mut tag = b"ID3\x03\0\0".to_vec();
    tag.extend_from_slice(&synchsafe(frame.len()));
    tag.extend(frame);
    tag
}
fn atomic(path: &Path, data: &[u8]) -> Result<()> {
    let temp = path.with_extension("tmp");
    fs::write(&temp, data)?;
    fs::rename(temp, path)?;
    Ok(())
}
impl Hls {
    pub fn new(root: PathBuf, window: usize) -> Result<Self> {
        ensure!(
            (2..=300).contains(&window),
            "HLS segment count outside 2..300"
        );
        fs::create_dir_all(&root)?;
        // Session prefix avoids URL reuse/cache collisions after a process restart.
        let prefix = format!("{:016x}", rand::random::<u64>());
        for e in fs::read_dir(&root)? {
            let e = e?;
            let n = e.file_name();
            let n = n.to_string_lossy();
            if e.file_type()?.is_file()
                && (n.ends_with(".mp3") || n == "live.m3u8" || n.ends_with(".tmp"))
            {
                fs::remove_file(e.path())?;
            }
        }
        Ok(Self {
            root,
            prefix,
            sequence: 0,
            samples: 0,
            start_samples: 0,
            pending: vec![],
            frames: 0,
            segments: VecDeque::new(),
            window,
            current: None,
            events: vec![],
        })
    }
    pub fn begin_track(&mut self, play: i64, played_at: f64, duration: f64, song: Value) {
        self.current = Some((play, played_at, duration, song, self.samples));
        self.cue();
    }
    fn cue(&mut self) {
        if let Some((play, played_at, duration, song, start)) = &self.current {
            self.events.push(
                json!({"play_id":play,"played_at":played_at,"duration":duration,"song":song,
                "offset_seconds":(self.samples-self.start_samples) as f64/44100.,
                "elapsed_seconds":(self.samples-start) as f64/44100.}),
            );
        }
    }
    pub fn push(&mut self, frame: &[u8]) -> Result<bool> {
        if self.events.is_empty() {
            self.cue();
        }
        self.pending.extend_from_slice(frame);
        self.samples += 1152;
        self.frames += 1;
        if self.frames < 230 {
            return Ok(false);
        } // 6.008163 s at 44.1 kHz
        let duration = (self.samples - self.start_samples) as f64 / 44100.;
        let file = format!("{}-{:010}.mp3", self.prefix, self.sequence);
        let mut payload = if self.events.is_empty() {
            id3_timestamp(self.start_samples)
        } else {
            id3_tag(
                self.start_samples,
                Some(&json!({"schema_version":1,"events":self.events})),
            )
        };
        payload.append(&mut self.pending);
        atomic(&self.root.join(&file), &payload)?;
        self.segments.push_back((self.sequence, file, duration));
        self.sequence += 1;
        let expired = if self.segments.len() > self.window {
            self.segments.pop_front()
        } else {
            None
        };
        let mut list = format!(
            "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:7\n#EXT-X-MEDIA-SEQUENCE:{}\n",
            self.segments[0].0
        );
        for (_, file, d) in &self.segments {
            list.push_str(&format!("#EXTINF:{d:.6},\n{file}\n"));
        }
        atomic(&self.root.join("live.m3u8"), list.as_bytes())?;
        // Retain one extra segment for clients racing a playlist update.
        if let Some((seq, _, _)) = expired
            && seq > 0
        {
            let p = self
                .root
                .join(format!("{}-{:010}.mp3", self.prefix, seq - 1));
            if p.is_file() {
                fs::remove_file(p)?;
            }
        }
        self.start_samples = self.samples;
        self.frames = 0;
        self.events.clear();
        Ok(true)
    }
}

static PLAYER_OWNER: std::sync::OnceLock<String> = std::sync::OnceLock::new();
pub fn configure_player(site: &std::path::Path) {
    // Preserve the ID3 namespace expected by an independently installed player.
    let path = site.join("js/playback-view.js");
    if !path
        .metadata()
        .is_ok_and(|m| m.is_file() && m.len() < 524288)
    {
        return;
    }
    let Ok(source) = std::fs::read_to_string(path) else {
        return;
    };
    if let Some(owner) = source.lines().find_map(|line| {
        line.trim()
            .strip_prefix("const owner = '")?
            .strip_suffix("';")
    }) && owner != "org.vachacast.timeline.v1"
        && owner.starts_with("org.")
        && owner.ends_with(".timeline.v1")
        && owner.len() <= 96
        && owner
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b".-_".contains(&b))
    {
        let _ = PLAYER_OWNER.set(owner.to_owned());
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn invalid_window_leaves_previous_archive_untouched() {
        let root =
            std::env::temp_dir().join(format!("vachacast-invalid-hls-{}", rand::random::<u64>()));
        fs::create_dir(&root).unwrap();
        fs::write(root.join("live.m3u8"), "previous").unwrap();
        fs::write(root.join("previous.mp3"), "audio").unwrap();
        for window in [0, 1, 301] {
            assert!(Hls::new(root.clone(), window).is_err());
            assert_eq!(
                fs::read_to_string(root.join("live.m3u8")).unwrap(),
                "previous"
            );
            assert_eq!(
                fs::read_to_string(root.join("previous.mp3")).unwrap(),
                "audio"
            );
        }
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn timestamp_and_atomic_window() {
        let root = std::env::temp_dir().join(format!("vachacast-hls-{}", rand::random::<u64>()));
        let mut h = Hls::new(root.clone(), 2).unwrap();
        for _ in 0..920 {
            h.push(&[1, 2, 3]).unwrap();
        }
        let s = fs::read_to_string(root.join("live.m3u8")).unwrap();
        assert!(s.contains("MEDIA-SEQUENCE:2"));
        assert_eq!(s.matches("#EXTINF").count(), 2);
        let tag = id3_timestamp(44100);
        assert_eq!(&tag[tag.len() - 8..], 90000u64.to_be_bytes());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn cues_follow_sample_clock_across_a_segment_boundary() {
        let root = std::env::temp_dir().join(format!("vachacast-cues-{}", rand::random::<u64>()));
        let mut h = Hls::new(root.clone(), 2).unwrap();
        h.begin_track(7, 100., 30., json!({"id":"a","title":"First"}));
        for _ in 0..220 {
            h.push(&[1, 2, 3]).unwrap();
        }
        h.begin_track(8, 105., 30., json!({"id":"b","title":"Second"}));
        for _ in 0..240 {
            h.push(&[1, 2, 3]).unwrap();
        }
        let decode = |name: &str| {
            let data = fs::read(root.join(name)).unwrap();
            let owner = b"org.vachacast.timeline.v1\0";
            let at = data.windows(owner.len()).position(|w| w == owner).unwrap() + owner.len();
            let frame_len = u32::from_be_bytes(
                data[at - owner.len() - 6..at - owner.len() - 2]
                    .try_into()
                    .unwrap(),
            ) as usize;
            serde_json::from_slice::<Value>(&data[at..at + frame_len - owner.len()]).unwrap()
        };
        let first = decode(&h.segments[0].1);
        let second = decode(&h.segments[1].1);
        assert_eq!(first["events"].as_array().unwrap().len(), 2);
        assert_eq!(first["events"][1]["play_id"], 8);
        assert!(
            (first["events"][1]["offset_seconds"].as_f64().unwrap() - 220. * 1152. / 44100.).abs()
                < 1e-9
        );
        assert_eq!(second["events"][0]["offset_seconds"], 0.);
        assert!(
            (second["events"][0]["elapsed_seconds"].as_f64().unwrap() - 10. * 1152. / 44100.).abs()
                < 1e-9
        );
        fs::remove_dir_all(root).unwrap();
    }
}
