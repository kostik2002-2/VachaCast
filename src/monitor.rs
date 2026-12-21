//! Read the same immutable ID3 timeline used by browser playback; never guesses from wall time.
use anyhow::{Result, ensure};
use serde_json::Value;
use std::{io::Read, path::Path};
pub fn cue(data: &[u8], offset: f64) -> Option<(i64, f64)> {
    if data.len() < 10
        || &data[..3] != b"ID3"
        || data[3] != 3
        || data[6..10].iter().any(|b| *b > 127)
    {
        return None;
    }
    let end = 10
        + data[6..10]
            .iter()
            .fold(0usize, |n, b| n * 128 + usize::from(*b));
    if end > data.len() || end > 300000 {
        return None;
    }
    let mut at = 10;
    while at + 10 <= end {
        let size = u32::from_be_bytes(data[at + 4..at + 8].try_into().ok()?) as usize;
        if size == 0 || at + 10 + size > end {
            return None;
        }
        if &data[at..at + 4] == b"PRIV" {
            let frame = &data[at + 10..at + 10 + size];
            let owner = b"org.vachacast.timeline.v1\0";
            if let Some(raw) = frame.strip_prefix(owner) {
                let value: Value = serde_json::from_slice(raw).ok()?;
                if value["schema_version"] != 1 {
                    return None;
                }
                let mut selected = None;
                for e in value["events"].as_array()? {
                    let start = e["offset_seconds"].as_f64()?;
                    if start <= offset + 0.001 {
                        let elapsed = e["elapsed_seconds"].as_f64()? + offset - start;
                        let duration = e["duration"].as_f64()?;
                        let id = e["play_id"].as_i64()?;
                        if id > 0 && elapsed.is_finite() && duration > 0. {
                            selected = Some((id, elapsed.clamp(0., duration)));
                        }
                    }
                }
                return selected;
            }
        }
        at += 10 + size;
    }
    None
}
pub fn preview(root: &Path, delay: f64) -> Result<Option<(i64, f64)>> {
    let manifest = root.join("live.m3u8");
    if !manifest.is_file() {
        return Ok(None);
    }
    ensure!(manifest.metadata()?.len() < 65536, "HLS manifest too large");
    let list = std::fs::read_to_string(manifest)?;
    let mut rows = Vec::new();
    let mut duration = None;
    for line in list.lines() {
        if let Some(value) = line.strip_prefix("#EXTINF:") {
            duration = value.split(',').next().and_then(|v| v.parse::<f64>().ok());
        } else if !line.is_empty() && !line.starts_with('#') {
            let Some(d) = duration.take() else { continue };
            ensure!(d.is_finite() && d > 0. && d < 10., "Invalid HLS duration");
            ensure!(
                line.len() == 31
                    && line.ends_with(".mp3")
                    && line
                        .bytes()
                        .all(|b| b.is_ascii_hexdigit() || b"-.mp".contains(&b))
                    && !line.contains(".."),
                "Invalid HLS name"
            );
            rows.push((line, d));
        }
    }
    let total: f64 = rows.iter().map(|(_, d)| d).sum();
    if total < delay + 6.01 {
        return Ok(None);
    }
    let mut offset = total - delay;
    for (name, d) in rows {
        if offset < d {
            let mut data = Vec::new();
            std::fs::File::open(root.join(name))?
                .take(300000)
                .read_to_end(&mut data)?;
            return Ok(cue(&data, offset));
        }
        offset -= d;
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn tag(events: Value) -> Vec<u8> {
        let mut payload = b"org.vachacast.timeline.v1\0".to_vec();
        payload.extend(
            serde_json::to_vec(&serde_json::json!({"schema_version":1,"events":events})).unwrap(),
        );
        let n = payload.len() + 10;
        let mut bytes = vec![
            b'I',
            b'D',
            b'3',
            3,
            0,
            0,
            ((n >> 21) & 127) as u8,
            ((n >> 14) & 127) as u8,
            ((n >> 7) & 127) as u8,
            (n & 127) as u8,
        ];
        bytes.extend(b"PRIV");
        bytes.extend((payload.len() as u32).to_be_bytes());
        bytes.extend([0, 0]);
        bytes.extend(payload);
        bytes
    }
    #[test]
    fn cues_use_audio_offsets_not_elapsed_wall_clock() {
        let bytes = tag(serde_json::json!([
            {"play_id":10,"offset_seconds":0.,"elapsed_seconds":42.,"duration":200.},
            {"play_id":11,"offset_seconds":3.,"elapsed_seconds":0.,"duration":100.}]));
        assert_eq!(cue(&bytes, 2.), Some((10, 44.)));
        assert_eq!(cue(&bytes, 3.), Some((11, 0.)));
        assert_eq!(cue(&bytes, 4.5), Some((11, 1.5)));
        assert_eq!(cue(&bytes[..20], 1.), None);
        assert_eq!(cue(b"not ID3", 1.), None);
    }
    #[test]
    fn preview_waits_for_a_complete_archive_and_selects_the_delayed_segment() {
        let root =
            std::env::temp_dir().join(format!("vachacast-monitor-{}", rand::random::<u64>()));
        std::fs::create_dir(&root).unwrap();
        assert_eq!(preview(&root, 600.).unwrap(), None);
        let mut list = String::from("#EXTM3U\n");
        for n in 0..103 {
            let name = format!("0123456789abcdef-{n:010}.mp3");
            list.push_str(&format!("#EXTINF:6.008163,\n{name}\n"));
            std::fs::write(root.join(name),tag(serde_json::json!([{"play_id":n+1,"offset_seconds":0.,"elapsed_seconds":100.,"duration":200.}]))).unwrap();
        }
        std::fs::write(root.join("live.m3u8"), list).unwrap();
        let (play, elapsed) = preview(&root, 600.).unwrap().unwrap();
        assert_eq!(play, 4);
        assert!((elapsed - 100.8163).abs() < 0.001);
        std::fs::remove_dir_all(root).unwrap();
    }
}
