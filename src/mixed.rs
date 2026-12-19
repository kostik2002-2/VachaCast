//! Bounded PCM orchestration. FFmpeg does decoding, fades/mixing and one continuous
//! output encoding; neither PCM nor rendered MP3 ever enters the media catalog.
use super::*;
use std::{
    collections::VecDeque,
    process::Stdio,
    sync::atomic::{AtomicBool, AtomicI64, Ordering},
};
use tokio::{
    process::{Child, ChildStdin, ChildStdout, Command},
    sync::mpsc,
};
const RATE: usize = 44100;
const SAMPLE: usize = 8; // stereo f32le, bytes per sample frame
const TAIL: usize = 3 * RATE * SAMPLE;
const BLOCK: usize = 1152 * SAMPLE;

fn ffmpeg() -> Command {
    let mut c = Command::new("ffmpeg");
    c.args(["-nostdin", "-hide_banner", "-v", "error", "-xerror"])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    c
}
pub async fn available() -> bool {
    async fn has(args: &[&str], needle: &str) -> bool {
        match ffmpeg().args(args).output().await {
            Ok(o) => o.status.success() && String::from_utf8_lossy(&o.stdout).contains(needle),
            Err(_) => false,
        }
    }
    let Ok(list) = ffmpeg().args(["-filters"]).output().await else {
        return false;
    };
    let names = String::from_utf8_lossy(&list.stdout);
    [
        "afade",
        "amix",
        "atrim",
        "adelay",
        "apad",
        "equalizer",
        "acrossover",
        "asetpts",
        "acompressor",
        "alimiter",
        "aresample",
    ]
    .iter()
    .all(|name| names.split_whitespace().any(|token| token == *name))
        && has(&["-encoders"], "libmp3lame").await
}
struct Decoder {
    profile: Option<audio::Profile>,
    jingle: bool,
    child: Child,
    stdout: ChildStdout,
    pending: VecDeque<u8>,
    eof: bool,
}
impl Decoder {
    async fn open(app: &App, selected: &Selected) -> Result<Option<Self>> {
        let track = &selected.track;
        let profile = audio::profile(&app.db.connection.lock().unwrap(), &track.id)?;
        let jingle = audio::jingle(&app.db, selected)?;
        let path = app.config.root.join(&track.path);
        ensure!(
            track.path == format!("library/{}.mp3", track.id) && !path.is_symlink(),
            "Invalid library audio path"
        );
        if !path.is_file() {
            if !path.try_exists()? && app.config.root.join("library").is_dir() {
                app.db.disable(&track.id)?;
                tracing::warn!(event="track_skipped",track_id=%track.id);
                return Ok(None);
            }
            anyhow::bail!("Library audio unavailable");
        }
        let mut child = ffmpeg()
            .args(["-protocol_whitelist", "file,pipe", "-threads", "1", "-i"])
            .arg(path)
            .args([
                "-filter_threads",
                "1",
                "-af",
                &audio::filters(profile, jingle),
            ])
            .args([
                "-map", "0:a:0", "-vn", "-sn", "-dn", "-ar", "44100", "-ac", "2", "-threads", "1",
                "-f", "f32le", "pipe:1",
            ])
            .stdout(Stdio::piped())
            .spawn()
            .context("Cannot start audio decoder")?;
        let stdout = child.stdout.take().context("Decoder stdout missing")?;
        Ok(Some(Self {
            profile,
            jingle,
            child,
            stdout,
            pending: VecDeque::new(),
            eof: false,
        }))
    }
    async fn take(&mut self, n: usize) -> Result<Vec<u8>> {
        let mut data = Vec::with_capacity(n);
        let count = n.min(self.pending.len());
        data.extend(self.pending.drain(..count));
        while data.len() < n && !self.eof {
            let at = data.len();
            data.resize(n, 0);
            let count =
                tokio::time::timeout(Duration::from_secs(10), self.stdout.read(&mut data[at..]))
                    .await??;
            data.truncate(at + count);
            if count == 0 {
                self.eof = true;
                ensure!(
                    tokio::time::timeout(Duration::from_secs(3), self.child.wait())
                        .await??
                        .success(),
                    "Audio decode failed"
                );
            }
        }
        ensure!(
            data.len().is_multiple_of(SAMPLE),
            "Partial PCM sample frame"
        );
        Ok(data)
    }
    fn prepend(&mut self, bytes: &[u8]) {
        let mut data: VecDeque<_> = bytes.iter().copied().collect();
        data.append(&mut self.pending);
        self.pending = data;
    }
}
struct MixDirectory(PathBuf);
impl Drop for MixDirectory {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
async fn crossfade(tail: &[u8], head: &[u8], smart: bool) -> Result<Vec<u8>> {
    ensure!(
        !tail.is_empty()
            && tail.len() == head.len()
            && tail.len() <= TAIL
            && tail.len().is_multiple_of(SAMPLE),
        "Invalid crossfade bounds"
    );
    let dir = MixDirectory(
        std::env::temp_dir().join(format!("vachacast-mix-{:032x}", rand::random::<u128>())),
    );
    std::fs::create_dir(&dir.0)?;
    let a = dir.0.join("tail.pcm");
    let b = dir.0.join("head.pcm");
    tokio::fs::write(&a, tail).await?;
    tokio::fs::write(&b, head).await?;
    let mut command = ffmpeg();
    command
        .args(["-filter_complex_threads", "1"])
        .stderr(Stdio::piped());
    for path in [&a, &b] {
        command
            .args([
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                "f32le",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-i",
            ])
            .arg(path);
    }
    // Keep the manual complementary fades. In smart mode a 10 ms click ramp
    // lets the incoming attack/words reach full level without a multi-second fade.
    let samples = tail.len() / SAMPLE;
    let incoming_fade = if smart {
        samples.min(RATE / 100)
    } else {
        samples
    };
    let filter = format!(
        "[0:a]afade=t=out:ss=0:ns={samples}:curve=tri[a];[1:a]afade=t=in:ss=0:ns={incoming_fade}:curve=tri[b];[a][b]amix=inputs=2:normalize=0:duration=longest:dropout_transition=0"
    );
    let output = tokio::time::timeout(
        Duration::from_secs(10),
        command
            .args([
                "-filter_complex",
                &filter,
                "-c:a",
                "pcm_f32le",
                "-threads",
                "1",
                "-f",
                "f32le",
                "pipe:1",
            ])
            .output(),
    )
    .await??;
    ensure!(
        output.status.success() && output.stdout.len() == tail.len(),
        "Audio crossfade failed: status={}, bytes={}/{}, detail={}",
        output.status,
        output.stdout.len(),
        tail.len(),
        String::from_utf8_lossy(&output.stderr)
    );
    Ok(output.stdout)
}
struct Cue {
    sample: u64,
    play: i64,
    at: f64,
    track: Track,
}
struct State {
    play: AtomicI64,
    protected: AtomicBool,
}
struct Producer {
    app: App,
    stop: watch::Receiver<bool>,
    pause: watch::Receiver<bool>,
    input: ChildStdin,
    cue: mpsc::UnboundedSender<Cue>,
    state: Arc<State>,
    epoch: Instant,
    pause_base: f64,
    start_sample: u64,
    pcm: u64,
    last_artist: Option<String>,
}
impl Producer {
    async fn write(&mut self, data: &[u8]) -> Result<()> {
        ensure!(data.len().is_multiple_of(SAMPLE), "Invalid PCM output");
        for chunk in data.chunks(BLOCK) {
            if *self.stop.borrow() {
                anyhow::bail!("Audio stopped");
            }
            self.input.write_all(chunk).await?;
            self.pcm += (chunk.len() / SAMPLE) as u64;
        }
        Ok(())
    }
    fn deadline(&self) -> Instant {
        self.epoch
            + Duration::from_secs_f64(
                (self.start_sample + self.pcm) as f64 / RATE as f64
                    + (self.app.playback.snapshot().1 - self.pause_base).max(0.),
            )
    }
    async fn wait_boundary(&mut self) -> Result<bool> {
        loop {
            if *self.stop.borrow() {
                return Ok(false);
            }
            if self.app.playback.snapshot().0.paused {
                tokio::select! {_=self.stop.changed()=>return Ok(false),_=self.pause.changed()=>{}}
            } else {
                let deadline = self.deadline();
                tokio::select! {_=self.stop.changed()=>return Ok(false),_=self.pause.changed()=>{},_=tokio::time::sleep_until(deadline)=>return Ok(true)}
            }
        }
    }
    fn start(&mut self, selected: &Selected, fade_end: Option<(String, u64)>) -> Result<i64> {
        let at = now();
        let play = begin_selected(&self.app, selected, at)?;
        self.state.play.store(play, Ordering::Release);
        self.state
            .protected
            .store(selected.scheduled(), Ordering::Release);
        {
            let mut live = self.app.live.write().unwrap();
            live.fading = fade_end;
            live.rendered = true;
            let settings = self.app.db.transition_settings()?;
            live.active_transition = settings.seconds;
            live.active_smart = settings.smart;
            live.active_processing = true;
        }
        self.cue
            .send(Cue {
                sample: self.start_sample + self.pcm,
                play,
                at,
                track: selected.track.clone(),
            })
            .map_err(|_| anyhow::anyhow!("Audio output closed"))?;
        if selected.main() {
            self.last_artist = Some(selected.track.artist.clone());
        }
        self.app.db.fill(self.last_artist.as_deref())?;
        Ok(play)
    }
    async fn run(mut self) -> Result<Option<String>> {
        let app = self.app.clone();
        let (selected, mut decoder) = loop {
            if !self.wait_boundary().await? {
                return Ok(self.last_artist);
            }
            let gate = app.library_gate.lock().await;
            if app.playback.snapshot().0.paused {
                drop(gate);
                continue;
            }
            if !app.db.transition_settings()?.processing {
                self.input.shutdown().await?;
                return Ok(self.last_artist);
            }
            let mut selected = select_next(&app, self.last_artist.as_deref(), None)?;
            let Some(decoder) = Decoder::open(&app, &selected).await? else {
                continue;
            };
            if let Some(p) = decoder.profile {
                selected.track.duration = p.duration;
            }
            self.start(&selected, None)?;
            drop(gate);
            break (selected, decoder);
        };
        let mut current = selected;

        loop {
            let mut tail: VecDeque<u8> = VecDeque::with_capacity(TAIL + BLOCK);
            loop {
                let bytes = decoder.take(BLOCK).await?;
                if bytes.is_empty() {
                    break;
                }
                tail.extend(bytes);
                if tail.len() > TAIL {
                    let count = tail.len() - TAIL;
                    let body: Vec<_> = tail.drain(..count).collect();
                    self.write(&body).await?;
                }
            }
            let mut tail: Vec<_> = tail.into_iter().collect();
            // Preparation is read-only. Never hold the library gate during decode,
            // encoder backpressure, a pause, or waiting for an audible boundary.
            let (next, next_decoder, mixed) = loop {
                if !self.wait_unpaused().await? {
                    return Ok(self.last_artist);
                }
                let settings = app.db.transition_settings()?;
                if !settings.processing {
                    self.write(&tail).await?;
                    if !self.wait_boundary().await? {
                        return Ok(self.last_artist);
                    }
                    app.db.end(
                        self.state.play.swap(0, Ordering::AcqRel),
                        "completed",
                        now(),
                    )?;
                    self.input.shutdown().await?;
                    return Ok(self.last_artist);
                }
                let desired = if settings.smart { 3 } else { settings.seconds };
                let possible = (usize::from(desired) * RATE)
                    .min(tail.len() / SAMPLE)
                    .min((current.track.duration * RATE as f64 / 2.) as usize);
                let ahead = self
                    .deadline()
                    .saturating_duration_since(Instant::now())
                    .as_secs_f64();
                let full_end = now() + ahead + tail.len() as f64 / (SAMPLE * RATE) as f64;
                let gate = app.library_gate.lock().await;
                let preview = match select_next(
                    &app,
                    self.last_artist.as_deref(),
                    Some((full_end - possible as f64 / RATE as f64, current.main())),
                ) {
                    Ok(value) => value,
                    Err(e) if e.to_string().contains("No playable") => {
                        drop(gate);
                        self.write(&tail).await?;
                        if !self.wait_boundary().await? {
                            return Ok(self.last_artist);
                        }
                        app.db.end(
                            self.state.play.swap(0, Ordering::AcqRel),
                            "completed",
                            now(),
                        )?;
                        self.input.shutdown().await?;
                        return Ok(self.last_artist);
                    }
                    Err(e) => return Err(e),
                };
                let requested = if current.scheduled()
                    || preview.scheduled()
                    || app.db.schedule_due_by(full_end)?
                {
                    0
                } else {
                    possible
                };
                drop(gate);
                let Some(mut incoming) = Decoder::open(&app, &preview).await? else {
                    continue;
                };
                let requested = if settings.smart {
                    let seconds = audio::smart_overlap(
                        decoder.profile,
                        current.track.duration,
                        incoming
                            .profile
                            .map_or(preview.track.duration, |p| p.duration),
                    );
                    requested.min((seconds * RATE as f64) as usize)
                } else {
                    requested
                };
                let probe = incoming.take((requested * 2 * SAMPLE).max(BLOCK)).await?;
                let overlap = requested.min(probe.len() / SAMPLE / 2);
                let prefix = tail.len() - overlap * SAMPLE;
                self.write(&tail[..prefix]).await?;
                tail = tail[prefix..].to_vec();
                if !self.wait_boundary().await? {
                    return Ok(self.last_artist);
                }
                let gate = app.library_gate.lock().await;
                if app.playback.snapshot().0.paused
                    || app.db.transition_settings()? != settings
                    || audio::jingle(&app.db, &preview)? != incoming.jingle
                {
                    drop(gate);
                    continue;
                }
                let check = select_next(
                    &app,
                    self.last_artist.as_deref(),
                    Some((now(), current.main())),
                )?;
                if !preview.same(&check) {
                    drop(gate);
                    continue;
                }
                // Primary-track history switches when the incoming track starts its fade.
                // The outgoing tail stays protected until the sink has sent that overlap.
                let old = self.state.play.load(Ordering::Acquire);
                app.db.end(old, "completed", now())?;
                let mut selected = select_next(&app, self.last_artist.as_deref(), None)?;
                if let Some(p) = incoming.profile {
                    selected.track.duration = p.duration;
                }
                ensure!(preview.same(&selected), "Prepared transition changed");
                let fading = (!tail.is_empty()).then(|| {
                    (
                        current.track.id.clone(),
                        self.start_sample + self.pcm + overlap as u64 + 2304,
                    )
                });
                self.start(&selected, fading)?;
                drop(gate);
                incoming.prepend(&probe[overlap * SAMPLE..]);
                let mixed = if overlap > 0 {
                    crossfade(&tail, &probe[..overlap * SAMPLE], settings.smart).await?
                } else {
                    Vec::new()
                };
                break (selected, incoming, mixed);
            };
            self.write(&mixed).await?;
            current = next;
            decoder = next_decoder;
        }
    }
    async fn wait_unpaused(&mut self) -> Result<bool> {
        loop {
            if *self.stop.borrow() {
                return Ok(false);
            }
            if !self.app.playback.snapshot().0.paused {
                return Ok(true);
            }
            tokio::select! {_=self.stop.changed()=>return Ok(false),_=self.pause.changed()=>{}}
        }
    }
}
async fn read_frames(mut stdout: ChildStdout, tx: mpsc::Sender<Vec<u8>>) -> Result<()> {
    loop {
        let mut header = [0; 4];
        let n = stdout.read(&mut header[..1]).await?;
        if n == 0 {
            return Ok(());
        }
        stdout.read_exact(&mut header[1..]).await?;
        let h = u32::from_be_bytes(header);
        ensure!(
            h >> 21 == 2047
                && (h >> 19) & 3 == 3
                && (h >> 17) & 3 == 1
                && (h >> 12) & 15 == 14
                && (h >> 10) & 3 == 0
                && (h >> 6) & 3 != 3,
            "Invalid encoded MP3 frame"
        );
        let size = 144 * 320000 / 44100 + ((h >> 9) & 1) as usize;
        let mut frame = vec![0; size];
        frame[..4].copy_from_slice(&header);
        stdout.read_exact(&mut frame[4..]).await?;
        if tx.send(frame).await.is_err() {
            return Ok(());
        }
    }
}
pub(super) async fn run(
    app: &App,
    stop: &mut watch::Receiver<bool>,
    output: &mut Output,
    last_artist: &mut Option<String>,
) -> Result<TrackOutcome> {
    let mut child = ffmpeg()
        .args([
            "-f",
            "f32le",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-probesize",
            "32",
            "-analyzeduration",
            "0",
            "-i",
            "pipe:0",
            "-map",
            "0:a:0",
            "-filter_threads",
            "1",
            "-af",
            audio::MASTER,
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
            "-map_metadata",
            "-1",
            "-write_xing",
            "0",
            "-id3v2_version",
            "0",
            "-flush_packets",
            "1",
            "-f",
            "mp3",
            "pipe:1",
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .context("Cannot start output encoder")?;
    let input = child.stdin.take().context("Encoder stdin missing")?;
    let stdout = child.stdout.take().context("Encoder stdout missing")?;
    let (frames_tx, mut frames) = mpsc::channel(8);
    let (cue_tx, mut cues) = mpsc::unbounded_channel();
    let state = Arc::new(State {
        play: AtomicI64::new(0),
        protected: AtomicBool::new(false),
    });
    let producer = Producer {
        app: app.clone(),
        stop: stop.clone(),
        pause: app.playback.subscribe(),
        input,
        cue: cue_tx,
        state: state.clone(),
        epoch: output.clock,
        pause_base: output.accounted,
        start_sample: output.samples,
        pcm: 0,
        last_artist: last_artist.clone(),
    };
    let mut produce = tokio::spawn(producer.run());
    let mut reader = tokio::spawn(read_frames(stdout, frames_tx));
    let mut pending = VecDeque::new();
    let mut result=async {
  loop {
   tokio::select! {
    biased;
    _=stop.changed()=>return Ok(TrackOutcome::Stopped),
    cue=cues.recv(),if !cues.is_closed()=>{if let Some(cue)=cue {pending.push_back(cue);}},
    frame=frames.recv()=>{
     let Some(frame)=frame else {break;};
     while let Ok(cue)=cues.try_recv(){pending.push_back(cue);}
     while pending.front().is_some_and(|cue:&Cue|cue.sample<=output.samples) {let cue=pending.pop_front().unwrap();output.hls.begin_track(cue.play,cue.at,cue.track.duration,song(&cue.track));}
     if let Some(outcome)=output.send(app,stop,&[frame],state.protected.load(Ordering::Acquire)).await? {return Ok(outcome);}
    },
    _=tokio::time::sleep(Duration::from_secs(2))=>{
     if app.playback.snapshot().0.paused {tokio::time::timeout(Duration::from_secs(2),output.socket.write_all(&hls::id3_timestamp(output.samples))).await??;}
    }
   }
  }
  Ok::<_,anyhow::Error>(TrackOutcome::Completed)
 }.await;
    let normal = matches!(result, Ok(TrackOutcome::Completed));
    if normal {
        let produced = tokio::time::timeout(Duration::from_secs(5), &mut produce).await;
        let read = tokio::time::timeout(Duration::from_secs(5), &mut reader).await;
        let status = tokio::time::timeout(Duration::from_secs(5), child.wait()).await;
        match (produced, read, status) {
            (Ok(Ok(Ok(artist))), Ok(Ok(Ok(()))), Ok(Ok(status))) if status.success() => {
                *last_artist = artist;
            }
            details => {
                tracing::error!(event="mixed_worker_failed",detail=?details);
                produce.abort();
                reader.abort();
                let _ = child.kill().await;
                result = Err(anyhow::anyhow!("Mixed audio processing failed"));
            }
        }
    } else {
        produce.abort();
        reader.abort();
        let _ = produce.await;
        let _ = reader.await;
        let _ = child.kill().await;
    }
    let play = state.play.swap(0, Ordering::AcqRel);
    if play != 0 {
        app.db.end(
            play,
            if result.is_ok() {
                "interrupted"
            } else {
                "failed"
            },
            now(),
        )?;
    }
    app.live.write().unwrap().fading = None;
    result
}
