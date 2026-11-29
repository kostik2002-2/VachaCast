//! Strict MPEG-1 Layer III CBR scanner. No audio decoding or rewriting.
use anyhow::{Result, bail, ensure};
use std::ops::Range;

#[derive(Debug)]
pub struct Mp3 {
    pub frames: Vec<Range<usize>>,
    pub sample_rate: u32,
    pub channels: u8,
}
impl Mp3 {
    pub fn duration(&self) -> f64 {
        self.frames.len() as f64 * 1152.0 / self.sample_rate as f64
    }
}
pub fn scan(data: &[u8]) -> Result<Mp3> {
    let mut at = 0;
    if data.starts_with(b"ID3") {
        ensure!(data.len() >= 10, "Truncated ID3 header");
        ensure!(data[6..10].iter().all(|x| x & 128 == 0), "Invalid ID3 size");
        at = 10
            + data[6..10]
                .iter()
                .fold(0usize, |a, x| (a << 7) | *x as usize);
        if data[3] == 4 && data[5] & 16 != 0 {
            at += 10;
        }
        ensure!(at < data.len(), "ID3 exceeds file");
    }
    let mut end = data.len();
    if end >= 128 && &data[end - 128..end - 125] == b"TAG" {
        end -= 128;
    }
    let mut frames = Vec::new();
    let mut shape = None;
    while at < end {
        ensure!(at + 4 <= end, "Truncated MPEG header at {at}");
        let h = u32::from_be_bytes(data[at..at + 4].try_into()?);
        ensure!(
            h >> 21 == 0x7ff && (h >> 19) & 3 == 3 && (h >> 17) & 3 == 1,
            "Expected MPEG-1 Layer III frame at {at}"
        );
        ensure!(
            (h >> 12) & 15 == 14,
            "Only 320 kbps CBR accepted: frame at {at} has another bitrate (VBR rejected)"
        );
        let rate = match (h >> 10) & 3 {
            0 => 44100,
            1 => 48000,
            2 => 32000,
            _ => bail!("Reserved sample rate"),
        };
        let channels = if (h >> 6) & 3 == 3 { 1 } else { 2 };
        let size = (144 * 320000 / rate + ((h >> 9) & 1)) as usize;
        ensure!(at + size <= end, "Truncated MP3 frame at {at}");
        if let Some(prior) = shape {
            ensure!(
                prior == (rate, channels),
                "MP3 changes sample rate/channels"
            );
        }
        shape = Some((rate, channels));
        // A seek header is not musical audio. Preserve source bytes on disk,
        // omit Info frames from the continuous wire stream. Xing is VBR policy.
        let side = if channels == 1 { 17 } else { 32 };
        let crc = if (h >> 16) & 1 == 0 { 2 } else { 0 };
        let marker = at + 4 + crc + side;
        let tag = data.get(marker..marker + 4).unwrap_or_default();
        ensure!(tag != b"Xing", "Xing/VBR MP3 rejected; supply 320 kbps CBR");
        if !frames.is_empty() || tag != b"Info" {
            frames.push(at..at + size);
        }
        at += size;
    }
    ensure!(!frames.is_empty(), "No MP3 audio frames");
    let (sample_rate, channels) = shape.unwrap();
    Ok(Mp3 {
        frames,
        sample_rate,
        channels,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn frame() -> Vec<u8> {
        let mut x = vec![0; 1044];
        x[..4].copy_from_slice(&[0xff, 0xfb, 0xe0, 0]);
        x
    }
    #[test]
    fn rejects_vbr_and_truncation() {
        let f = frame();
        assert!(scan(&f).is_ok());
        let mut bad = f.clone();
        bad[2] = 0x90;
        assert!(scan(&bad).is_err());
        assert!(scan(&f[..f.len() - 1]).is_err());
        let mut mixed = f.clone();
        mixed.extend(bad);
        assert!(scan(&mixed).is_err());
    }
    #[test]
    fn no_id3_size_overflow() {
        assert!(scan(b"ID3\x04\0\0\x7f\x7f\x7f\x7f").is_err());
    }
    #[test]
    fn info_frame_removed_without_modifying_payload() {
        let mut info = frame();
        info[36..40].copy_from_slice(b"Info");
        let audio = frame();
        info.extend_from_slice(&audio);
        let mp = scan(&info).unwrap();
        assert_eq!(mp.frames.len(), 1);
        assert_eq!(&info[mp.frames[0].clone()], audio);
    }
}
