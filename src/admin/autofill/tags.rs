use super::*;
pub(super) fn write_tags(
    input: &Path,
    output: &Path,
    track: &Track,
    fields: &ReportFields,
    cover: Option<&Path>,
) -> Result<()> {
    let mut command = std::process::Command::new("timeout");
    command
        .args([
            "30",
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
        ])
        .arg(input);
    if let Some(cover) = cover {
        command
            .args(["-protocol_whitelist", "file,pipe", "-i"])
            .arg(cover);
    }
    command.args(["-map", "0:a:0", "-c:a", "copy", "-map_metadata", "0"]);
    if cover.is_some() {
        command.args([
            "-map",
            "1:v:0",
            "-c:v",
            "mjpeg",
            "-disposition:v:0",
            "attached_pic",
            "-metadata:s:v:0",
            "comment=Cover (front)",
        ]);
    } else {
        command.args(["-map", "0:v?", "-c:v", "copy"]);
    }
    for (key, value) in [
        ("artist", &track.artist),
        ("title", &track.title),
        ("album", &track.album),
        ("RAO_WORK", &fields.work),
        ("RAO_RECORDING", &fields.recording),
        ("composer", &fields.composer),
        ("lyricist", &fields.lyricist),
        ("genre", &fields.genre),
        ("RAO_PHONOGRAM_PRODUCER", &fields.producer),
    ] {
        if !missing(value) {
            command.args(["-metadata", &format!("{key}={value}")]);
        }
    }
    let status = command
        .args(["-id3v2_version", "3", "-write_xing", "0", "-f", "mp3"])
        .arg(output)
        .output()?;
    ensure!(status.status.success(), "MP3 tag writer failed");
    let before = fs::read(input)?;
    let after = fs::read(output)?;
    let left = crate::mp3::scan(&before)?;
    let right = crate::mp3::scan(&after)?;
    ensure!(
        left.frames.len() == right.frames.len()
            && left
                .frames
                .iter()
                .zip(right.frames.iter())
                .all(|(a, b)| before[a.clone()] == after[b.clone()]),
        "MP3 audio frames changed during tag write"
    );
    Ok(())
}
