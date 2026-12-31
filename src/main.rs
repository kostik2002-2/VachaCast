mod admin;
mod audio;
mod compat;
mod db;
mod delivery;
mod hls;
mod import;
mod installation;
mod mixed;
mod monitor;
mod mp3;
mod playback;
mod radio;
mod site;
mod statistics;

use anyhow::{Context, Result, ensure};
use axum::{
    Json, Router,
    body::Body,
    extract::State,
    http::{HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    routing::get,
};
use base64::Engine;
use db::{Db, Track};
use serde_json::{Value, json};
use std::{
    net::IpAddr,
    path::PathBuf,
    sync::{Arc, RwLock},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    sync::watch,
    time::Instant,
};
use tower_http::{services::ServeDir, set_header::SetResponseHeaderLayer};

async fn cache_cover(request: axum::extract::Request, next: axum::middleware::Next) -> Response {
    let versioned = request
        .uri()
        .path()
        .strip_prefix("/covers/")
        .and_then(|name| name.strip_suffix(".webp"))
        .is_some_and(|id| id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit()));
    let mut response = next.run(request).await;
    if versioned && response.status() == StatusCode::OK {
        response.headers_mut().insert(
            axum::http::header::CACHE_CONTROL,
            HeaderValue::from_static("public, max-age=31536000, immutable"),
        );
    }
    response
}

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}
#[derive(Clone)]
struct Config {
    root: PathBuf,
    site: PathBuf,
    bind: String,
    icecast: String,
    source_password: String,
    hls_segments: usize,
    trusted_proxies: Vec<IpAddr>,
}
impl Config {
    fn load() -> Result<Self> {
        let root = PathBuf::from(crate::compat::env("DATA").unwrap_or("data".into()));
        let bind = crate::compat::env("BIND").unwrap_or("127.0.0.1:18880".into());
        ensure!(
            bind.starts_with("127.0.0.1:") || bind.starts_with("0.0.0.0:"),
            "Bind must use IPv4; public container bind needs loopback Docker publication"
        );
        let icecast = crate::compat::env("ICECAST").unwrap_or("127.0.0.1:18881".into());
        ensure!(
            icecast
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".:-_".contains(&b)),
            "Invalid Icecast address"
        );
        let source_password = crate::compat::env("SOURCE_PASSWORD").unwrap_or_default();
        let hls_segments = crate::compat::env("HLS_SEGMENTS")
            .unwrap_or("120".into())
            .parse()?;
        ensure!(
            (2..=300).contains(&hls_segments),
            "HLS segment count outside 2..300"
        );
        Ok(Self {
            root,
            site: PathBuf::from(crate::compat::env("SITE").unwrap_or("site".into())),
            bind,
            icecast,
            source_password,
            hls_segments,
            trusted_proxies: crate::compat::env("TRUSTED_PROXIES")
                .unwrap_or_default()
                .split(',')
                .filter(|s| !s.trim().is_empty())
                .map(|s| s.trim().parse())
                .collect::<std::result::Result<_, _>>()?,
        })
    }
}
#[derive(Default)]
struct Live {
    current: Option<Track>,
    started: f64,
    pause_base: f64,
    online: bool,
    last_frame: f64,
    last_segment: f64,
    error: Option<String>,
    connections: Option<u64>,
    fading: Option<(String, u64)>,
    active_transition: u8,
    active_smart: bool,
    active_processing: bool,
    rendered: bool,
}
#[derive(Clone)]
struct App {
    db: Arc<Db>,
    statistics: Arc<statistics::Statistics>,
    playback: Arc<playback::Playback>,
    live: Arc<RwLock<Live>>,
    config: Config,
    client: reqwest::Client,
    admin: Arc<admin::Admin>,
    library_gate: Arc<tokio::sync::Mutex<()>>,
}

impl App {
    fn playing_ids(&self) -> Vec<String> {
        let live = self.live.read().unwrap();
        let mut ids = live
            .current
            .as_ref()
            .map(|t| vec![t.id.clone()])
            .unwrap_or_default();
        if let Some((id, _)) = &live.fading
            && !ids.contains(id)
        {
            ids.push(id.clone());
        }
        if let Ok(Some(id)) = self.db.pending_song()
            && !ids.contains(&id)
        {
            ids.push(id);
        }
        ids
    }
}
struct Selected {
    track: Track,
    seq: Option<i64>,
    extra: Option<db::ExtraSelection>,
}
impl Selected {
    fn scheduled(&self) -> bool {
        self.extra
            .as_ref()
            .is_some_and(|s| s.scheduled || s.introduction || s.continuation || s.song.is_some())
    }
    fn main(&self) -> bool {
        self.extra.is_none()
    }
    fn same(&self, other: &Self) -> bool {
        self.track.id == other.track.id
            && self.seq == other.seq
            && self.extra.as_ref().map(|s| (&s.playlist, s.scheduled))
                == other.extra.as_ref().map(|s| (&s.playlist, s.scheduled))
    }
}
fn select_next(
    app: &App,
    last_artist: Option<&str>,
    preview: Option<(f64, bool)>,
) -> Result<Selected> {
    let extra = if let Some((at, completed)) = preview {
        app.db.preview_extra(at, completed)?
    } else {
        app.db.next_extra(now())?
    };
    if let Some(mut extra) = extra {
        if extra.introduction {
            let path = app.config.root.join(&extra.track.path);
            let valid = !path.is_symlink()
                && std::fs::read(path)
                    .ok()
                    .is_some_and(|b| mp3::scan(&b).is_ok());
            if !valid {
                tracing::warn!(event="folder_intro_skipped",track_id=%extra.track.id);
                extra.track = extra.song.take().context("Missing reserved song")?;
                extra.introduction = false;
            }
        }
        return Ok(Selected {
            track: extra.track.clone(),
            seq: None,
            extra: Some(extra),
        });
    }
    if preview.is_none() {
        app.db.fill(last_artist)?;
    }
    let queue = app.db.queue()?;
    let (seq, id) = queue
        .first()
        .context("No playable tracks in the main rotation")?;
    let track = app
        .db
        .rotation_tracks()?
        .into_iter()
        .find(|t| &t.id == id)
        .context("Queued track not found")?;
    Ok(Selected {
        track,
        seq: Some(*seq),
        extra: None,
    })
}
fn begin_selected(app: &App, s: &Selected, at: f64) -> Result<i64> {
    let play = if let Some(extra) = &s.extra {
        app.db.start_extra(extra, at)?
    } else {
        app.db
            .start(s.seq.context("Missing queue item")?, &s.track.id, at)?
    };
    let mut live = app.live.write().unwrap();
    live.current = Some(s.track.clone());
    live.started = at;
    live.pause_base = app.playback.snapshot().1;
    live.online = true;
    live.error = None;
    Ok(play)
}
struct Output {
    socket: TcpStream,
    hls: hls::Hls,
    clock: Instant,
    pause: watch::Receiver<bool>,
    accounted: f64,
    samples: u64,
}
impl Output {
    async fn send(
        &mut self,
        app: &App,
        stop: &mut watch::Receiver<bool>,
        frames: &[Vec<u8>],
        protected: bool,
    ) -> Result<Option<TrackOutcome>> {
        if !audio_deadline(
            app,
            stop,
            &mut self.pause,
            &mut self.socket,
            &mut self.clock,
            &mut self.accounted,
            self.samples,
        )
        .await?
        {
            return Ok(Some(TrackOutcome::Stopped));
        }
        if !protected && app.db.interrupt_due(now())? {
            return Ok(Some(TrackOutcome::Preempted));
        }
        ensure!(
            self.clock.elapsed().as_secs_f64() - self.samples as f64 / 44100. <= 3.,
            "Audio clock lag exceeds 3 seconds"
        );
        let block: Vec<_> = frames.iter().flatten().copied().collect();
        tokio::time::timeout(Duration::from_secs(2), self.socket.write_all(&block)).await??;
        for frame in frames {
            if self.hls.push(frame)? {
                app.live.write().unwrap().last_segment = now();
            }
            self.samples += 1152;
        }
        let mut live = app.live.write().unwrap();
        live.last_frame = now();
        if live
            .fading
            .as_ref()
            .is_some_and(|(_, end)| self.samples >= *end)
        {
            live.fading = None;
        }
        Ok(None)
    }
    async fn boundary(&mut self, app: &App, stop: &mut watch::Receiver<bool>) -> Result<bool> {
        audio_deadline(
            app,
            stop,
            &mut self.pause,
            &mut self.socket,
            &mut self.clock,
            &mut self.accounted,
            self.samples,
        )
        .await
    }
}

fn song(t: &Track) -> Value {
    let art = t.art.clone();
    json!({"id":t.id,"artist":t.artist,"title":t.title,"album":t.album,"art":art,"text":format!("{} — {}",t.artist,t.title)})
}
fn snapshot(app: &App) -> Result<Value> {
    let (broadcast, paused_total) = app.playback.snapshot();
    let live = app.live.read().unwrap();
    let pause_delta = (paused_total - live.pause_base).max(0.);
    let identity = app.db.radio_settings()?;
    let history = app.db.history()?;
    let queue = app.db.queue()?;
    let ids: Vec<&str> = history
        .iter()
        .map(|row| row.0.as_str())
        .chain(queue.iter().take(10).map(|row| row.1.as_str()))
        .collect();
    let tracks = app.db.snapshot_tracks(&ids)?;
    let at = now();
    let online = !broadcast.paused && live.online && at - live.last_frame < 3.;
    let intro = live
        .current
        .as_ref()
        .map(|t| app.db.is_introduction(&t.id))
        .transpose()?
        .unwrap_or(false);
    let current=live.current.as_ref().map(|t|json!({"is_jingle":intro,"song":song(t),"played_at":live.started,"duration":t.duration,"elapsed":(at-live.started-pause_delta).clamp(0.,t.duration),"remaining":(live.started+t.duration+pause_delta-at).max(0.),"playlist":"Music"}));
    let past:Vec<_>=history.iter().filter_map(|(id,started,ended,status)|tracks.iter().find(|t|&t.id==id).map(|t|json!({"song":song(t),"played_at":started,"ended_at":ended,"status":status,"duration":ended-started,"playlist":"Music"}))).collect();
    let mut predicted = live
        .current
        .as_ref()
        .map(|t| live.started + t.duration + pause_delta)
        .unwrap_or(at);
    let upcoming:Vec<_>=queue.iter().filter_map(|(seq,id)|tracks.iter().find(|t|&t.id==id).map(|t|{let entry=json!({"id":seq,"song":song(t),"played_at":predicted,"duration":t.duration,"playlist":"Music","estimated":true});predicted+=t.duration;entry})).take(10).collect();
    Ok(
        json!({"schema_version":1,"station":{"name":identity.name,"description":identity.description,"timezone":"Europe/Moscow"},"server_time":at,"is_online":online,"broadcast":broadcast,"now_playing":current,"playing_next":upcoming.first(),"song_history":past,"upcoming":upcoming,"listeners":app.statistics.active(at),"stream":{"mp3":"/listen/vachacast/radio.mp3","hls":"/hls/live.m3u8","mode":if live.rendered {"pcm_crossfade_mp3"}else{"mp3_frame_copy"},"smart_transitions":live.active_smart,"transition_seconds":live.active_transition,"transition_requested":app.db.transition_settings()?.seconds,"hls_window_seconds":app.config.hls_segments as f64*230.*1152./44100.,"hls_fresh":at-live.last_segment<15.},"error":live.error}),
    )
}
fn api_json(result: Result<Value>) -> Response {
    match result {
        Ok(v) => Json(v).into_response(),
        Err(e) => {
            tracing::error!(event="api_failed",error=%e);
            (
                StatusCode::SERVICE_UNAVAILABLE,
                Json(json!({"error":"state_unavailable"})),
            )
                .into_response()
        }
    }
}
async fn nowplaying(State(app): State<App>) -> Response {
    api_json(snapshot(&app))
}
async fn history(State(app): State<App>) -> Response {
    api_json(snapshot(&app).map(|v| json!({"schema_version":1,"items":v["song_history"]})))
}
async fn upcoming(State(app): State<App>) -> Response {
    api_json(snapshot(&app).map(|v| json!({"schema_version":1,"items":v["upcoming"]})))
}
async fn future(State(app): State<App>) -> Response {
    api_json(snapshot(&app).map(|v| v["upcoming"].clone()))
}
async fn listeners(State(app): State<App>) -> Response {
    Json(app.statistics.active(now())).into_response()
}
async fn status(State(app): State<App>) -> Response {
    api_json(snapshot(&app).map(|v|json!({"schema_version":1,"is_online":v["is_online"],"broadcast":v["broadcast"],"stream":v["stream"],"error":v["error"]})))
}
async fn health(State(app): State<App>) -> Response {
    let (broadcast, _) = app.playback.snapshot();
    let live = app.live.read().unwrap();
    let ok = broadcast.paused
        || (live.online && now() - live.last_frame < 3. && now() - live.last_segment < 15.);
    (if ok{StatusCode::OK}else{StatusCode::SERVICE_UNAVAILABLE},Json(json!({"version":env!("CARGO_PKG_VERSION"),"healthy":ok,"paused":broadcast.paused,"source_connected":live.online,"last_frame":live.last_frame,"last_segment":live.last_segment}))).into_response()
}
async fn stream(State(app): State<App>) -> Response {
    match app
        .client
        .get(format!("http://{}/radio.mp3", app.config.icecast))
        .send()
        .await
    {
        Ok(upstream) if upstream.status().is_success() => {
            let mut response = Response::new(Body::from_stream(upstream.bytes_stream()));
            response
                .headers_mut()
                .insert("content-type", HeaderValue::from_static("audio/mpeg"));
            response
        }
        _ => (StatusCode::SERVICE_UNAVAILABLE, "Audio source unavailable").into_response(),
    }
}
async fn source(config: &Config) -> Result<TcpStream> {
    ensure!(
        config.source_password.len() >= 32 && !config.source_password.contains("REDACTED"),
        "Source credential must be a newly generated value of at least 32 bytes"
    );
    let mut socket =
        tokio::time::timeout(Duration::from_secs(5), TcpStream::connect(&config.icecast)).await??;
    socket.set_nodelay(true)?;
    let auth = base64::engine::general_purpose::STANDARD
        .encode(format!("source:{}", config.source_password));
    let header = format!(
        "PUT /radio.mp3 HTTP/1.0\r\nHost: {}\r\nAuthorization: Basic {auth}\r\nContent-Type: audio/mpeg\r\nIce-Name: VachaCast\r\nIce-Public: 0\r\n\r\n",
        config.icecast
    );
    socket.write_all(header.as_bytes()).await?;
    let mut response = Vec::new();
    tokio::time::timeout(Duration::from_secs(5), async {
        loop {
            let b = socket.read_u8().await?;
            response.push(b);
            ensure!(response.len() < 8192, "Oversize source response");
            if response.ends_with(b"\r\n\r\n") {
                break;
            }
        }
        Ok::<_, anyhow::Error>(())
    })
    .await??;
    ensure!(
        String::from_utf8_lossy(&response)
            .lines()
            .next()
            .unwrap_or("")
            .contains(" 200 "),
        "Icecast source rejected connection"
    );
    Ok(socket)
}
enum TrackOutcome {
    Completed,
    Stopped,
    Preempted,
}
// Freeze the sample clock while paused. ID3-only heartbeats keep the existing
// Icecast source alive without inserting audio/silence frames or re-encoding.
async fn audio_deadline(
    app: &App,
    stop: &mut watch::Receiver<bool>,
    pause: &mut watch::Receiver<bool>,
    socket: &mut TcpStream,
    clock: &mut Instant,
    accounted: &mut f64,
    samples: u64,
) -> Result<bool> {
    loop {
        if *stop.borrow() {
            return Ok(false);
        }
        let (state, total) = app.playback.snapshot();
        *clock += Duration::from_secs_f64((total - *accounted).max(0.));
        *accounted = total;
        if state.paused {
            tokio::select! {
                _=stop.changed()=>return Ok(false),
                _=pause.changed()=>{},
                _=tokio::time::sleep(Duration::from_secs(2))=>{
                    tokio::time::timeout(Duration::from_secs(2),socket.write_all(&hls::id3_timestamp(samples))).await??;
                }
            }
        } else {
            tokio::select! {
                _=stop.changed()=>return Ok(false),
                _=pause.changed()=>{},
                _=tokio::time::sleep_until(*clock+Duration::from_secs_f64(samples as f64/44100.))=>return Ok(true),
            }
        }
    }
}
async fn play_session(app: &App, stop: &mut watch::Receiver<bool>) -> Result<()> {
    let socket = source(&app.config).await?;
    let hls = hls::Hls::new(app.config.root.join("hls"), app.config.hls_segments)?;
    {
        let mut live = app.live.write().unwrap();
        live.last_segment = 0.;
        live.online = false;
        live.current = None;
        live.fading = None;
    }
    let mut output = Output {
        socket,
        hls,
        clock: Instant::now(),
        pause: app.playback.subscribe(),
        accounted: app.playback.snapshot().1,
        samples: 0,
    };
    let mut last_artist = None;
    let rendered = mixed::available().await;
    if !rendered {
        tracing::error!(event = "audio_filters_unavailable", fallback = "frame_copy");
    }
    loop {
        if !output.boundary(app, stop).await? {
            return Ok(());
        }
        if rendered && app.db.transition_settings()?.processing {
            match mixed::run(app, stop, &mut output, &mut last_artist).await? {
                TrackOutcome::Stopped => return Ok(()),
                _ => continue,
            }
        }
        let gate = app.library_gate.lock().await;
        let selected = select_next(app, last_artist.as_deref(), None)?;
        let track = &selected.track;
        let bytes = match tokio::fs::read(app.config.root.join(&track.path)).await {
            Ok(b) => b,
            Err(e) => {
                tracing::error!(event="track_skipped",track_id=%track.id,error=%e);
                app.db.disable(&track.id)?;
                continue;
            }
        };
        let parsed = match mp3::scan(&bytes) {
            Ok(p) if p.sample_rate == 44100 && p.channels == 2 => p,
            _ => {
                app.db.disable(&track.id)?;
                continue;
            }
        };
        if app.playback.snapshot().0.paused {
            drop(gate);
            continue;
        }
        let started = now();
        let play = begin_selected(app, &selected, started)?;
        {
            let mut live = app.live.write().unwrap();
            live.active_transition = 0;
            live.active_smart = false;
            live.active_processing = false;
            live.rendered = false;
            live.fading = None;
        }
        output
            .hls
            .begin_track(play, started, track.duration, song(track));
        if selected.main() {
            last_artist = Some(track.artist.clone());
        }
        app.db.fill(last_artist.as_deref())?;
        drop(gate);
        let outcome = async {
            for frames in parsed.frames.chunks(10) {
                let frames: Vec<_> = frames.iter().map(|r| bytes[r.clone()].to_vec()).collect();
                if let Some(result) = output
                    .send(app, stop, &frames, selected.scheduled())
                    .await?
                {
                    return Ok(result);
                }
            }
            if !output.boundary(app, stop).await? {
                return Ok(TrackOutcome::Stopped);
            }
            Ok::<_, anyhow::Error>(TrackOutcome::Completed)
        }
        .await;
        app.db.end(
            play,
            match &outcome {
                Ok(TrackOutcome::Completed) => "completed",
                Ok(_) => "interrupted",
                Err(_) => "failed",
            },
            now(),
        )?;
        match outcome {
            Ok(TrackOutcome::Stopped) => return Ok(()),
            Ok(_) => {}
            Err(e) => return Err(e),
        }
    }
}

async fn engine(app: App, mut stop: watch::Receiver<bool>) {
    let mut pause = app.playback.subscribe();
    while !*stop.borrow() {
        if app.playback.snapshot().0.paused {
            tokio::select! {_=stop.changed()=>break,_=pause.changed()=>{}}
            continue;
        }
        if let Err(e) = play_session(&app, &mut stop).await {
            tracing::error!(event="engine_retry",error=%e);
            {
                let mut live = app.live.write().unwrap();
                live.online = false;
                live.current = None;
                live.error = Some(e.to_string());
            }
            tokio::select! {_=stop.changed()=>break,_=tokio::time::sleep(Duration::from_secs(2))=>{}}
        }
    }
    app.live.write().unwrap().online = false;
}
async fn poll_connections(app: App, mut stop: watch::Receiver<bool>) {
    loop {
        let value = async {
            let v: Value = app
                .client
                .get(format!("http://{}/status-json.xsl", app.config.icecast))
                .timeout(Duration::from_secs(3))
                .send()
                .await?
                .json()
                .await?;
            let source = &v["icestats"]["source"];
            let source = if let Some(s) = source.as_array() {
                s.iter()
                    .find(|s| {
                        s["listenurl"]
                            .as_str()
                            .unwrap_or("")
                            .ends_with("/radio.mp3")
                    })
                    .unwrap_or(&Value::Null)
            } else {
                source
            };
            Ok::<_, reqwest::Error>(source["listeners"].as_u64())
        }
        .await
        .ok()
        .flatten();
        app.live.write().unwrap().connections = value;
        tokio::select! {_=stop.changed()=>break,_=tokio::time::sleep(Duration::from_secs(5))=>{}}
    }
}

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .json()
        .with_env_filter(tracing_subscriber::EnvFilter::from_default_env())
        .init();
    let config = Config::load()?;
    hls::configure_player(&config.site);
    let db = Arc::new(Db::open(&config.root)?);
    match std::env::args().nth(1).as_deref().unwrap_or("serve") {
        "import" => {
            let p = PathBuf::from(
                std::env::args()
                    .nth(2)
                    .context("Usage: vachacast-engine import FILE")?,
            );
            let t = import::import(&db, &p)?;
            println!("{}", serde_json::to_string(&t)?);
            return Ok(());
        }
        "backup" => {
            let p = PathBuf::from(std::env::args().nth(2).context("Backup path required")?);
            db.backup(&p)?;
            println!("Backup integrity_check=ok");
            return Ok(());
        }
        "check" => {
            let tracks = db.tracks()?;
            for t in &tracks {
                let bytes = std::fs::read(config.root.join(&t.path))?;
                mp3::scan(&bytes)?;
            }
            println!("Verified {} tracks", tracks.len());
            return Ok(());
        }
        "serve" => {}
        _ => anyhow::bail!("Unknown command"),
    }
    db.recover_trash()?;
    db.recover(now())?;
    std::fs::create_dir_all(config.root.join("covers"))?;
    std::fs::write(
        config.root.join("covers/fallback.svg"),
        r##"<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600" role="img" aria-label="Без обложки"><rect width="600" height="600" rx="32" fill="#eef1f5"/><g fill="#68707e" font-family="sans-serif" font-size="88" text-anchor="middle"><text x="300" y="275">Без</text><text x="300" y="380">обложки</text></g></svg>"##,
    )?;
    let playback = Arc::new(playback::Playback::new(db.clone())?);
    let app = App {
        admin: Arc::new(admin::Admin::from_env(&db)?),
        statistics: Arc::new(statistics::Statistics::new(&db)?),
        db,
        playback,
        library_gate: Arc::new(tokio::sync::Mutex::new(())),
        live: Arc::new(RwLock::new(Live::default())),
        client: reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(5))
            .build()?,
        config: config.clone(),
    };
    tokio::spawn(admin::autofill::retry(app.clone()));
    tokio::spawn(admin::reports::worker(app.clone()));
    let router = Router::new()
        .merge(admin::routes())
        .route("/api/nowplaying", get(nowplaying))
        .route("/api/nowplaying/vachacast", get(nowplaying))
        .route("/api/nowplaying/{station}", get(nowplaying))
        .route("/api/history", get(history))
        .route("/api/upcoming", get(upcoming))
        .route("/future.json", get(future))
        .route("/api/listeners", get(listeners))
        .route("/api/status", get(status))
        .route("/api/playback", get(delivery::public))
        .route("/api/playback/gallery", get(delivery::gallery))
        .route("/healthz", get(health))
        .route("/listen/vachacast/radio.mp3", get(radio::public_stream))
        .route("/listen/{station}/radio.mp3", get(radio::public_stream))
        .route("/radio/hls/{name}", get(radio::hls))
        .nest_service("/hls", ServeDir::new(config.root.join("hls")))
        .merge(
            Router::new()
                .nest_service("/covers", ServeDir::new(config.root.join("covers")))
                .layer(axum::middleware::from_fn(cache_cover)),
        )
        .nest_service(
            "/api/station/vachacast/art",
            ServeDir::new(config.root.join("covers")),
        )
        .nest_service(
            "/api/station/{station}/art",
            ServeDir::new(config.root.join("covers")),
        )
        .nest_service(
            "/api/station/1/art",
            ServeDir::new(config.root.join("covers")),
        )
        .fallback(site::serve)
        .layer(SetResponseHeaderLayer::if_not_present(
            axum::http::header::CACHE_CONTROL,
            HeaderValue::from_static("no-store"),
        ))
        .layer(SetResponseHeaderLayer::overriding(
            axum::http::header::X_CONTENT_TYPE_OPTIONS,
            HeaderValue::from_static("nosniff"),
        ))
        .layer(axum::middleware::from_fn_with_state(
            app.clone(),
            statistics::observe,
        ))
        .with_state(app.clone());
    let listener = tokio::net::TcpListener::bind(&config.bind).await?;
    if let Err(error) = installation::record(&config.root, env!("CARGO_PKG_VERSION"), now()) {
        tracing::warn!(event="installation_date_unavailable",%error);
    }
    let (tx, rx) = watch::channel(false);
    let analysis = tokio::spawn(audio::worker(app.clone(), rx.clone()));
    let audio = tokio::spawn(engine(app.clone(), rx.clone()));
    let listener_stats = tokio::spawn(statistics::persist(app.clone(), rx.clone()));
    let stats = tokio::spawn(poll_connections(app, rx));
    tracing::info!(event="http_started",bind=%config.bind);
    axum::serve(
        listener,
        router.into_make_service_with_connect_info::<std::net::SocketAddr>(),
    )
    .with_graceful_shutdown(async move {
        #[cfg(unix)]
        {
            let mut term =
                tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()).unwrap();
            tokio::select! {_=tokio::signal::ctrl_c()=>{},_=term.recv()=>{}}
        }
        #[cfg(not(unix))]
        tokio::signal::ctrl_c().await.unwrap();
        let _ = tx.send(true);
    })
    .await?;
    audio.await?;
    analysis.await?;
    stats.await?;
    listener_stats.await?;
    Ok(())
}
