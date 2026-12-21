//! Additive radio-app HLS view. The site's original segments and timeline are never changed.
use crate::*;
use axum::{extract::Path as RoutePath, http::HeaderMap};
use std::{collections::VecDeque, process::Stdio, sync::OnceLock};

fn frame(id: &[u8; 4], payload: &[u8]) -> Vec<u8> {
    let mut out = id.to_vec();
    out.extend_from_slice(&(payload.len() as u32).to_be_bytes());
    out.extend_from_slice(&[0, 0]);
    out.extend_from_slice(payload);
    out
}
fn text(id: &[u8; 4], value: &str) -> Vec<u8> {
    let mut payload = vec![1, 0xff, 0xfe]; // ID3v2.3 Unicode with BOM.
    for c in value
        .chars()
        .filter(|c| !c.is_control())
        .take(1024)
        .collect::<String>()
        .encode_utf16()
    {
        payload.extend_from_slice(&c.to_le_bytes());
    }
    frame(id, &payload)
}
fn timeline(data: &[u8]) -> Option<(usize, Value)> {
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
        if &data[at..at + 4] == b"PRIV"
            && let Some(raw) =
                data[at + 10..at + 10 + size].strip_prefix(b"org.vachacast.timeline.v1\0")
        {
            let value: Value = serde_json::from_slice(raw).ok()?;
            if value["schema_version"] != 1 {
                return None;
            }
            return Some((end, value["events"].as_array()?.first()?["song"].clone()));
        }
        at += 10 + size;
    }
    None
}
fn decorate(data: &[u8], song: &Value, picture: Option<&[u8]>) -> Option<Vec<u8>> {
    let (end, _) = timeline(data)?;
    let mut extra = Vec::new();
    for (id, key) in [(b"TIT2", "title"), (b"TPE1", "artist"), (b"TALB", "album")] {
        extra.extend(text(id, song[key].as_str().unwrap_or("")));
    }
    if let Some(jpeg) = picture.filter(|p| p.len() <= 96000 && p.starts_with(&[0xff, 0xd8])) {
        let mut payload = b"\0image/jpeg\0\x03\0".to_vec();
        payload.extend_from_slice(jpeg);
        extra.extend(frame(b"APIC", &payload));
    }
    let size = end - 10 + extra.len();
    let mut out = data[..end].to_vec();
    for i in 0..4 {
        out[6 + i] = ((size >> (7 * (3 - i))) & 127) as u8;
    }
    out.extend(extra);
    out.extend_from_slice(&data[end..]); // Encoded MP3 audio bytes are unchanged.
    Some(out)
}
type CoverCache = VecDeque<(PathBuf, SystemTime, Option<Vec<u8>>)>;
async fn artwork(root: &std::path::Path, art: &str) -> Option<Vec<u8>> {
    let file = art.strip_prefix("/covers/")?;
    let id = file.strip_suffix(".webp")?;
    if id.len() != 64 || !id.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let path = root.join("covers").join(file);
    let meta = tokio::fs::symlink_metadata(&path).await.ok()?;
    if !meta.is_file() || meta.len() > 512000 {
        return None;
    }
    let modified = meta.modified().ok()?;
    static CACHE: OnceLock<tokio::sync::Mutex<CoverCache>> = OnceLock::new();
    let mut cache = CACHE.get_or_init(Default::default).lock().await;
    if let Some((_, _, value)) = cache.iter().find(|(p, m, _)| p == &path && *m == modified) {
        return value.clone();
    }
    let mut command = tokio::process::Command::new("ffmpeg");
    command
        .args([
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-i",
        ])
        .arg(&path)
        .args([
            "-frames:v",
            "1",
            "-vf",
            "scale=256:256:force_original_aspect_ratio=decrease",
            "-q:v",
            "5",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .stdout(Stdio::piped())
        .kill_on_drop(true);
    let value = match tokio::time::timeout(Duration::from_secs(3), command.output()).await {
        Ok(Ok(out))
            if out.status.success()
                && out.stdout.len() <= 96000
                && out.stdout.starts_with(&[0xff, 0xd8]) =>
        {
            Some(out.stdout)
        }
        _ => None,
    };
    cache.retain(|(p, _, _)| p != &path);
    cache.push_back((path, modified, value.clone()));
    while cache.len() > 16 {
        cache.pop_front();
    }
    value
}
pub async fn hls(State(app): State<App>, RoutePath(name): RoutePath<String>) -> Response {
    let playlist = name == "live.m3u8";
    if !playlist
        && !(name.len() == 31
            && name.ends_with(".mp3")
            && !name.contains("..")
            && name
                .bytes()
                .all(|b| b.is_ascii_hexdigit() || b"-.mp".contains(&b)))
    {
        return StatusCode::NOT_FOUND.into_response();
    }
    let path = app.config.root.join("hls").join(&name);
    let limit = if playlist { 65536 } else { 600000 };
    let Ok(meta) = tokio::fs::symlink_metadata(&path).await else {
        return StatusCode::NOT_FOUND.into_response();
    };
    if !meta.is_file() || meta.len() > limit {
        return StatusCode::NOT_FOUND.into_response();
    }
    let Ok(data) = tokio::fs::read(path).await else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let data = if playlist {
        data
    } else if let Some((_, song)) = timeline(&data) {
        let art = artwork(&app.config.root, song["art"].as_str().unwrap_or("")).await;
        decorate(&data, &song, art.as_deref()).unwrap_or(data)
    } else {
        data
    };
    let mut response = Response::new(Body::from(data));
    response.headers_mut().insert(
        "content-type",
        HeaderValue::from_static(if playlist {
            "application/vnd.apple.mpegurl"
        } else {
            "audio/mpeg"
        }),
    );
    response
}
pub async fn public_stream(State(app): State<App>, headers: HeaderMap) -> Response {
    let wants = headers.get("icy-metadata").is_some_and(|v| v == "1");
    proxy(app, wants).await
}
const ICY_INTERVAL: usize = 16000;
fn icy_block(title: &str) -> Vec<u8> {
    let title: String = title
        .chars()
        .filter(|c| !c.is_control())
        .take(700)
        .map(|c| if c == '\'' { '’' } else { c })
        .collect();
    let text = format!("StreamTitle='{title}';");
    let blocks = text.len().div_ceil(16);
    let mut out = vec![0; 1 + blocks * 16];
    out[0] = blocks as u8;
    out[1..1 + text.len()].copy_from_slice(text.as_bytes());
    out
}
struct IcyWriter<W> {
    out: W,
    remaining: usize,
}
impl<W: tokio::io::AsyncWrite + Unpin> IcyWriter<W> {
    async fn send(&mut self, mut data: &[u8], title: &str) -> std::io::Result<()> {
        while !data.is_empty() {
            let n = self.remaining.min(data.len());
            self.out.write_all(&data[..n]).await?;
            data = &data[n..];
            self.remaining -= n;
            if self.remaining == 0 {
                self.out.write_all(&icy_block(title)).await?;
                self.remaining = ICY_INTERVAL;
            }
        }
        Ok(())
    }
}
pub async fn proxy(app: App, metadata: bool) -> Response {
    // Always request raw audio upstream. ICY is opt-in and encoded here in UTF-8;
    // this avoids the existing mount's legacy Latin-1 conversion without changing it.
    match app
        .client
        .get(format!("http://{}/radio.mp3", app.config.icecast))
        .send()
        .await
    {
        Ok(mut upstream) if upstream.status().is_success() => {
            let mut headers = HeaderMap::new();
            for name in [
                "icy-name",
                "icy-description",
                "icy-genre",
                "icy-br",
                "icy-url",
                "icy-pub",
            ] {
                if let Some(value) = upstream.headers().get(name) {
                    headers.insert(name, value.clone());
                }
            }
            let body = if metadata {
                let (writer, reader) = tokio::io::duplex(32768);
                headers.insert("icy-metaint", HeaderValue::from_static("16000"));
                headers.insert("icy-charset", HeaderValue::from_static("UTF-8"));
                tokio::spawn(async move {
                    let mut writer = IcyWriter {
                        out: writer,
                        remaining: ICY_INTERVAL,
                    };
                    while let Ok(Some(chunk)) = upstream.chunk().await {
                        let title = {
                            let live = app.live.read().unwrap();
                            live.current
                                .as_ref()
                                .map(|t| format!("{} - {}", t.artist, t.title))
                                .unwrap_or_default()
                        };
                        if writer.send(&chunk, &title).await.is_err() {
                            break;
                        }
                    }
                });
                Body::from_stream(tokio_util::io::ReaderStream::new(reader))
            } else {
                Body::from_stream(upstream.bytes_stream())
            };
            let mut response = Response::new(body);
            response
                .headers_mut()
                .insert("content-type", HeaderValue::from_static("audio/mpeg"));
            response.headers_mut().extend(headers);
            response
        }
        _ => (StatusCode::SERVICE_UNAVAILABLE, "Audio source unavailable").into_response(),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn icy_preserves_every_audio_byte_across_arbitrary_chunks() {
        let audio: Vec<u8> = (0..35003).map(|n| (n % 251) as u8).collect();
        let (writer, mut reader) = tokio::io::duplex(100000);
        let mut writer = IcyWriter {
            out: writer,
            remaining: ICY_INTERVAL,
        };
        for chunk in audio.chunks(137) {
            writer.send(chunk, "Группа 🎸 - Песня").await.unwrap();
        }
        drop(writer);
        let mut encoded = Vec::new();
        reader.read_to_end(&mut encoded).await.unwrap();
        let mut restored = Vec::new();
        let mut at = 0;
        let mut blocks = 0;
        while at < encoded.len() {
            let n = ICY_INTERVAL.min(encoded.len() - at);
            restored.extend_from_slice(&encoded[at..at + n]);
            at += n;
            if n == ICY_INTERVAL {
                let len = usize::from(encoded[at]) * 16;
                at += 1;
                assert!(
                    String::from_utf8_lossy(&encoded[at..at + len]).contains("Группа 🎸 - Песня")
                );
                at += len;
                blocks += 1;
            }
        }
        assert_eq!(restored, audio);
        assert_eq!(blocks, 2);
    }
    #[test]
    fn standard_fields_preserve_private_cues_and_audio() {
        let song = json!({"artist":"Группа 🎸","title":"Песня","album":"Альбом"});
        let mut p = b"org.vachacast.timeline.v1\0".to_vec();
        p.extend(
            serde_json::to_vec(&json!({"schema_version":1,"events":[{"song":song}]})).unwrap(),
        );
        let mut data = b"ID3\x03\0\0".to_vec();
        let f = frame(b"PRIV", &p);
        let n = f.len();
        for i in 0..4 {
            data.push(((n >> (7 * (3 - i))) & 127) as u8);
        }
        data.extend(f);
        data.extend([255, 251, 1, 2, 3]);
        let out = decorate(&data, &song, Some(&[255, 216, 255, 217])).unwrap();
        let (old_end, _) = timeline(&data).unwrap();
        let (new_end, decoded) = timeline(&out).unwrap();
        assert_eq!(decoded, song);
        assert_eq!(&data[10..old_end], &out[10..old_end]);
        assert_eq!(&data[old_end..], &out[new_end..]);
        for id in [b"TIT2", b"TPE1", b"TALB", b"APIC"] {
            assert!(out.windows(4).any(|w| w == id));
        }
        assert!(out.windows(4).any(|w| w == [0x3c, 0xd8, 0xb8, 0xdf])); // UTF-16 surrogate pair for guitar.
    }
}
