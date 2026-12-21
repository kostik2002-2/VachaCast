use crate::{
    db::{Db, Track, track_metadata_hash},
    mp3,
};
use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{fs, path::Path, process::Command};
fn run(program: &str, args: &[&str]) -> Result<Vec<u8>> {
    let out = Command::new("timeout")
        .args(["--signal=TERM", "--kill-after=5", "180", program])
        .args([
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "flac,mp3",
        ])
        .args(args)
        .output()
        .context("Start import process")?;
    ensure!(
        out.status.success(),
        "{} failed: {}",
        program,
        String::from_utf8_lossy(&out.stderr)
            .chars()
            .take(1200)
            .collect::<String>()
    );
    Ok(out.stdout)
}
fn probe(p: &Path) -> Result<Value> {
    Ok(serde_json::from_slice(&run(
        "ffprobe",
        &[
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            p.to_str().context("UTF-8 path required")?,
        ],
    )?)?)
}
#[derive(Clone, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Metadata {
    pub artist: Option<String>,
    pub title: Option<String>,
    pub album: Option<String>,
}
impl Metadata {
    pub fn validate(&self) -> Result<()> {
        for value in [&self.artist, &self.title, &self.album]
            .into_iter()
            .flatten()
        {
            ensure!(
                value.len() <= 1024 && !value.chars().any(char::is_control),
                "Metadata must be at most 1024 UTF-8 bytes without control characters"
            );
        }
        Ok(())
    }
}
pub fn normalize_filename(value: &str) -> Result<String> {
    let name = value.rsplit(['/', '\\']).next().unwrap_or("");
    ensure!(
        !name.trim().is_empty()
            && name != "."
            && name != ".."
            && name.len() <= 1024
            && !name.chars().any(char::is_control),
        "Invalid original filename"
    );
    Ok(name.to_string())
}
/// Folder introductions alone may resample an otherwise valid MP3.
pub fn prepare_introduction(input: &Path, work: &Path) -> Result<std::path::PathBuf> {
    let info = probe(input)?;
    let audio: Vec<_> = info["streams"]
        .as_array()
        .context("No streams")?
        .iter()
        .filter(|s| s["codec_type"] == "audio")
        .collect();
    ensure!(
        audio.len() == 1,
        "Introduction format: exactly one audio stream required"
    );
    let stream = audio[0];
    let codec = stream["codec_name"].as_str().unwrap_or("");
    ensure!(
        matches!(codec, "mp3" | "flac"),
        "Introduction format: MP3 or FLAC required"
    );
    let duration = info["format"]["duration"]
        .as_str()
        .unwrap_or("0")
        .parse::<f64>()?;
    ensure!(
        duration.is_finite() && duration > 0. && duration <= 120.,
        "Introduction duration exceeds 120 seconds"
    );
    if codec == "flac" {
        return Ok(input.to_path_buf());
    }
    let bytes = fs::read(input)?;
    let parsed = mp3::scan(&bytes).context("Introduction bitrate: MP3 320 CBR required")?;
    if parsed.sample_rate == 44100 && parsed.channels == 2 {
        return Ok(input.to_path_buf());
    }
    let output = work.join("normalized.mp3");
    run(
        "ffmpeg",
        &[
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            input.to_str().context("UTF-8 path")?,
            "-map",
            "0:a:0",
            "-map_metadata",
            "0",
            "-vn",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "320k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-threads",
            "1",
            output.to_str().unwrap(),
        ],
    )?;
    Ok(output)
}
pub fn import(db: &Db, input: &Path) -> Result<Track> {
    import_with_metadata(
        db,
        input,
        &Metadata::default(),
        true,
        input.file_name().and_then(|name| name.to_str()),
    )
}
pub fn import_with_metadata(
    db: &Db,
    input: &Path,
    metadata: &Metadata,
    retain_failed: bool,
    source_filename: Option<&str>,
) -> Result<Track> {
    import_with_probe(db, input, metadata, retain_failed, source_filename, |_| {
        false
    })
}
pub fn import_with_probe(
    db: &Db,
    input: &Path,
    metadata: &Metadata,
    retain_failed: bool,
    source_filename: Option<&str>,
    on_probe: impl FnOnce(&Track) -> bool,
) -> Result<Track> {
    metadata.validate()?;
    let source_filename = source_filename.map(normalize_filename).transpose()?;
    ensure!(
        input.is_file() && !input.is_symlink(),
        "Import must be a regular file"
    );
    ensure!(
        input.metadata()?.len() <= 256 * 1024 * 1024,
        "File exceeds 256 MiB import limit"
    );
    fs::create_dir_all(db.root.join("incoming"))?;
    let job = db
        .root
        .join("incoming")
        .join(format!("{:016x}", rand::random::<u64>()));
    fs::create_dir(&job)?;
    let original = job.join("original");
    fs::copy(input, &original)?;
    let result = do_import(
        db,
        &original,
        &job,
        metadata,
        source_filename.as_deref(),
        on_probe,
    );
    match &result {
        Ok(_) => {
            fs::remove_dir_all(&job)?;
        }
        Err(e) => {
            if retain_failed {
                fs::write(job.join("error.txt"), format!("{e:#}"))?;
            } else {
                fs::remove_dir_all(&job)?;
            }
            tracing::error!(event="import_failed",job=%job.display(),error=%e);
        }
    }
    result
}
fn do_import(
    db: &Db,
    original: &Path,
    job: &Path,
    metadata: &Metadata,
    source_filename: Option<&str>,
    on_probe: impl FnOnce(&Track) -> bool,
) -> Result<Track> {
    let info = probe(original)?;
    let streams = info["streams"].as_array().context("No streams")?;
    let audio: Vec<_> = streams
        .iter()
        .filter(|s| s["codec_type"] == "audio")
        .collect();
    ensure!(audio.len() == 1, "Exactly one audio stream required");
    let stream = audio[0];
    let codec = stream["codec_name"].as_str().unwrap_or("");
    ensure!(
        matches!(codec, "flac" | "mp3"),
        "Expected actual FLAC or MP3 content"
    );
    let duration = info["format"]["duration"]
        .as_str()
        .unwrap_or("0")
        .parse::<f64>()?;
    ensure!(
        duration.is_finite() && (0.1..=3600.).contains(&duration),
        "Duration outside 0.1..3600 seconds"
    );
    // Each upload owns its files, including byte-identical copies.
    let id = format!("{:x}", Sha256::digest(rand::random::<[u8; 32]>()));
    let tag = |key: &str| {
        [&stream["tags"], &info["format"]["tags"]]
            .into_iter()
            .find_map(|tags| {
                tags.as_object()
                    .and_then(|m| m.iter().find(|(k, _)| k.eq_ignore_ascii_case(key)))
                    .and_then(|(_, v)| v.as_str())
                    .filter(|s| !s.trim().is_empty())
            })
            .unwrap_or("")
            .trim()
            .to_string()
    };
    let field = |override_value: &Option<String>, key: &str| {
        let value = override_value
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(str::to_owned)
            .unwrap_or_else(|| tag(key));
        if value.is_empty() {
            "Без названия".to_string()
        } else {
            value
        }
    };
    let artist = field(&metadata.artist, "artist");
    let title = field(&metadata.title, "title");
    let album = field(&metadata.album, "album");
    Metadata {
        artist: Some(artist.clone()),
        title: Some(title.clone()),
        album: Some(album.clone()),
    }
    .validate()?;
    let picture_index = streams
        .iter()
        .position(|s| s["codec_type"] == "video" && s["disposition"]["attached_pic"] == 1);
    let art = if picture_index.is_some() {
        format!("/covers/{id}.webp")
    } else {
        "/covers/fallback.svg".to_owned()
    };
    let path = format!("library/{id}.mp3");
    let mut t = Track {
        id,
        artist,
        title,
        album,
        art,
        duration,
        path,
    };
    let convert = if codec == "mp3" {
        ensure!(
            stream["sample_rate"]
                .as_str()
                .and_then(|v| v.parse::<u32>().ok())
                .unwrap_or_default()
                >= 44100,
            "Low MP3 sample rate"
        );
        let shape = mp3::scan(&fs::read(original)?)?;
        ensure!(
            shape.channels == 2 && shape.sample_rate >= 44100,
            "MP3 requires 44.1 kHz or higher and stereo"
        );
        shape.sample_rate != 44100
    } else {
        true
    };
    let queued = on_probe(&t);
    let id = &t.id;
    let src = original.to_str().context("UTF-8 path")?;
    run(
        "ffmpeg",
        &[
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-err_detect",
            "explode",
            "-i",
            src,
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
    )?;
    let ready = job.join("ready.mp3");
    if convert {
        run(
            "ffmpeg",
            &[
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-i",
                src,
                "-map",
                "0:a:0",
                "-map_metadata",
                "0",
                "-vn",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "320k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-threads",
                "1",
                ready.to_str().unwrap(),
            ],
        )?;
    } else {
        fs::copy(original, &ready)?;
    }
    let data = fs::read(&ready)?;
    let parsed = mp3::scan(&data)?;
    ensure!(
        parsed.sample_rate == 44100 && parsed.channels == 2,
        "Expected 44.1 kHz stereo MP3 320 CBR after import"
    );
    ensure!(
        (parsed.duration() - duration).abs() <= 0.15,
        "Duration mismatch greater than 150 ms"
    );
    run(
        "ffmpeg",
        &[
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-err_detect",
            "explode",
            "-i",
            ready.to_str().unwrap(),
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
    )?;
    let mut hasher = Sha256::new();
    for frame in &parsed.frames {
        hasher.update(&data[frame.clone()]);
    }
    let audio_hash = format!("{:x}", hasher.finalize());
    fs::create_dir_all(db.root.join("library"))?;
    fs::create_dir_all(db.root.join("covers"))?;
    let target = db.root.join("library").join(format!("{id}.mp3"));
    ensure!(!target.exists(), "Track ID already exists");
    if let Some(index) = picture_index {
        let picture = &streams[index];
        let width = picture["width"].as_u64().unwrap_or(0);
        let height = picture["height"].as_u64().unwrap_or(0);
        ensure!(
            (1..=8192).contains(&width)
                && (1..=8192).contains(&height)
                && width * height <= 16_777_216,
            "Cover dimensions exceed safe import limit"
        );
        let temporary = job.join("cover.webp");
        let mapping = format!("0:{index}");
        run(
            "ffmpeg",
            &[
                "-nostdin",
                "-v",
                "error",
                "-i",
                src,
                "-map",
                &mapping,
                "-frames:v",
                "1",
                "-vf",
                "crop='min(iw,ih)':'min(iw,ih)',scale=600:600,setsar=1",
                "-c:v",
                "libwebp",
                "-quality",
                "85",
                "-threads",
                "1",
                temporary.to_str().unwrap(),
            ],
        )?;
        ensure!(
            temporary.metadata()?.len() < 2 * 1024 * 1024,
            "Cover exceeds limit"
        );
        fs::rename(temporary, db.root.join("covers").join(format!("{id}.webp")))?;
    }
    t.duration = parsed.duration();
    // File is durable before committing its DB reference; a crash can leave an
    // unreferenced file, never a committed reference to an incomplete MP3.
    fs::File::open(&ready)?.sync_all()?;
    fs::rename(&ready, &target)?;
    fs::File::open(db.root.join("library"))?.sync_all()?;
    fs::File::open(&db.root)?.sync_all()?;
    let saved = if queued {
        db.add_import(
            &t,
            &audio_hash,
            &track_metadata_hash(&t),
            source_filename,
            true,
        )
    } else {
        match source_filename {
            Some(filename) => {
                db.add_with_source(&t, &audio_hash, &track_metadata_hash(&t), Some(filename))
            }
            None => db.add(&t, &audio_hash, &track_metadata_hash(&t)),
        }
    };
    if let Err(e) = saved {
        fs::remove_file(&target)?;
        return Err(e);
    }
    Ok(t)
}
