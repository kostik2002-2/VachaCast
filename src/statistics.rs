//! Counts successful audio delivery, not page views or HLS playlist polls.
use crate::{App, db::Db};
use anyhow::Result;
use axum::{
    body::Body,
    extract::{ConnectInfo, Request, State},
    http::{HeaderMap, Method, StatusCode},
    middleware::Next,
    response::Response,
};
use http_body_util::BodyExt;
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, HashSet},
    net::{IpAddr, SocketAddr},
    sync::Mutex,
};

const ACTIVE_SECONDS: f64 = 90.;
const MAX_IDENTITIES: usize = 10000;
pub fn day(at: f64) -> i64 {
    ((at + 10800.) / 86400.).floor() as i64
}
#[derive(Default)]
struct Seen {
    entries: HashMap<[u8; 32], (f64, i64)>,
    pending: HashSet<(i64, [u8; 32])>,
    limited: bool,
}
pub struct Statistics {
    salt: [u8; 32],
    seen: Mutex<Seen>,
    flush_lock: Mutex<()>,
}
impl Statistics {
    pub fn new(db: &Db) -> Result<Self> {
        Ok(Self {
            salt: db.listener_salt()?,
            seen: Mutex::new(Seen::default()),
            flush_lock: Mutex::new(()),
        })
    }
    fn fingerprint(&self, ip: IpAddr, headers: &HeaderMap) -> [u8; 32] {
        let ua = headers
            .get("user-agent")
            .map(|v| v.as_bytes())
            .unwrap_or_default();
        let mut hash = Sha256::new();
        hash.update(self.salt);
        hash.update(ip.to_string());
        hash.update([0]);
        hash.update(&ua[..ua.len().min(512)]);
        hash.finalize().into()
    }
    fn touch(&self, id: [u8; 32], at: f64) {
        let mut seen = self.seen.lock().unwrap();
        let today = day(at);
        if !seen.entries.contains_key(&id) && seen.entries.len() >= MAX_IDENTITIES {
            seen.entries
                .retain(|_, (last, _)| at - *last < ACTIVE_SECONDS);
            if seen.entries.len() >= MAX_IDENTITIES {
                seen.limited = true;
                return;
            }
        }
        let fresh = seen
            .entries
            .insert(id, (at, today))
            .is_none_or(|(_, d)| d != today);
        if fresh {
            if seen.pending.len() < MAX_IDENTITIES {
                seen.pending.insert((today, id));
            } else {
                seen.limited = true;
            }
        }
    }
    pub fn flush(&self, db: &Db, at: f64) -> Result<()> {
        let _serial = self.flush_lock.lock().unwrap();
        // Keep pending records until the transaction commits; an error is retried.
        let rows: Vec<_> = self.seen.lock().unwrap().pending.iter().copied().collect();
        db.record_listeners(&rows, at)?;
        let mut seen = self.seen.lock().unwrap();
        for row in rows {
            seen.pending.remove(&row);
        }
        seen.entries
            .retain(|_, (last, _)| at - *last < ACTIVE_SECONDS);
        Ok(())
    }
    pub fn active(&self, at: f64) -> serde_json::Value {
        let seen = self.seen.lock().unwrap();
        let current = seen
            .entries
            .values()
            .filter(|(last, _)| at - *last < ACTIVE_SECONDS)
            .count();
        serde_json::json!({"current":current,"total_all_transports":current,
            "measurement":"active_audio_clients","active_window_seconds":ACTIVE_SECONDS,
            "capacity_limited":seen.limited})
    }
    pub fn report(&self, db: &Db, at: f64) -> Result<serde_json::Value> {
        self.flush(db, at)?;
        let mut value = db.listener_totals(at)?;
        let seen = self.seen.lock().unwrap();
        value["current"] = seen
            .entries
            .values()
            .filter(|(last, _)| at - *last < ACTIVE_SECONDS)
            .count()
            .into();
        value["active_window_seconds"] = 90.into();
        value["capacity_limited"] = seen.limited.into();
        Ok(value)
    }
}
// Forwarded headers are ignored unless the direct peer is explicitly trusted.
fn client_ip(peer: IpAddr, headers: &HeaderMap, trusted: &[IpAddr]) -> IpAddr {
    let mut ip = peer;
    if trusted.contains(&ip)
        && let Some(value) = headers.get("x-forwarded-for").and_then(|v| v.to_str().ok())
    {
        let Ok(chain) = value
            .split(',')
            .map(|s| s.trim().parse::<IpAddr>())
            .collect::<std::result::Result<Vec<_>, _>>()
        else {
            return peer;
        };
        for hop in chain.into_iter().rev() {
            if !trusted.contains(&ip) {
                break;
            }
            ip = hop;
        }
    }
    match ip {
        IpAddr::V6(v) => v.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(ip),
        _ => ip,
    }
}
fn audio_request(method: &Method, path: &str) -> bool {
    method == Method::GET
        && (path == "/listen/vachacast/radio.mp3"
            || path
                .strip_prefix("/listen/")
                .and_then(|s| s.strip_suffix("/radio.mp3"))
                .is_some_and(|id| !id.is_empty() && !id.contains('/'))
            || path
                .strip_prefix("/hls/")
                .or_else(|| path.strip_prefix("/radio/hls/"))
                .is_some_and(|p| !p.contains('/') && p.ends_with(".mp3")))
}
pub async fn observe(State(app): State<App>, request: Request, next: Next) -> Response {
    let id = if audio_request(request.method(), request.uri().path())
        && !app.admin.is_owner(request.headers())
    {
        request
            .extensions()
            .get::<ConnectInfo<SocketAddr>>()
            .map(|p| {
                app.statistics.fingerprint(
                    client_ip(p.0.ip(), request.headers(), &app.config.trusted_proxies),
                    request.headers(),
                )
            })
    } else {
        None
    };
    let response = next.run(request).await;
    if let Some(id) = id
        && matches!(
            response.status(),
            StatusCode::OK | StatusCode::PARTIAL_CONTENT
        )
    {
        let stats = app.statistics.clone();
        return response.map(|body| {
            Body::new(body.map_frame(move |frame| {
                if frame.data_ref().is_some_and(|d| !d.is_empty()) {
                    stats.touch(id, crate::now());
                }
                frame
            }))
        });
    }
    response
}
pub async fn persist(app: App, mut stop: tokio::sync::watch::Receiver<bool>) {
    loop {
        tokio::select! {_=stop.changed()=>break,_=tokio::time::sleep(std::time::Duration::from_secs(15))=>{}}
        let stats = app.statistics.clone();
        let db = app.db.clone();
        if !matches!(
            tokio::task::spawn_blocking(move || stats.flush(&db, crate::now())).await,
            Ok(Ok(()))
        ) {
            tracing::warn!(event = "listener_statistics_flush_failed");
        }
    }
    let stats = app.statistics.clone();
    let db = app.db.clone();
    let _ = tokio::task::spawn_blocking(move || stats.flush(&db, crate::now())).await;
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn audio_only_and_forwarded_trust() {
        assert!(!audio_request(&Method::HEAD, "/listen/demo/radio.mp3"));
        assert!(!audio_request(&Method::GET, "/hls/live.m3u8"));
        assert!(audio_request(&Method::GET, "/hls/a-123.mp3"));
        let peer = "127.0.0.1".parse().unwrap();
        let mut h = HeaderMap::new();
        h.insert("x-forwarded-for", "192.0.2.1, 192.0.2.2".parse().unwrap());
        assert_eq!(client_ip(peer, &h, &[]), peer);
        assert_eq!(
            client_ip(peer, &h, &[peer]),
            "192.0.2.2".parse::<IpAddr>().unwrap()
        );
        assert_eq!(
            client_ip(peer, &h, &[peer, "192.0.2.2".parse().unwrap()]),
            "192.0.2.1".parse::<IpAddr>().unwrap()
        );
        h.insert("x-forwarded-for", "bad".parse().unwrap());
        assert_eq!(client_ip(peer, &h, &[peer]), peer);
    }
    #[test]
    fn transports_reconnect_and_midnight_share_identity() {
        let root =
            std::env::temp_dir().join(format!("vachacast-collector-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let stats = Statistics::new(&db).unwrap();
        let at = 1767214800.;
        let mut h = HeaderMap::new();
        h.insert("user-agent", "Test Player".parse().unwrap());
        let id = stats.fingerprint("192.0.2.1".parse().unwrap(), &h);
        assert_ne!(id, stats.fingerprint("192.0.2.2".parse().unwrap(), &h));
        stats.touch(id, at - 1.);
        stats.touch(id, at);
        stats.touch(id, at + 1.);
        assert_eq!(stats.report(&db, at + 2.).unwrap()["today"], 1);
        assert_eq!(stats.active(at + 2.)["total_all_transports"], 1);
        assert_eq!(stats.active(at + 2.)["measurement"], "active_audio_clients");
        assert_eq!(stats.active(at + 92.)["current"], 0);
        assert_eq!(stats.report(&db, at + 92.).unwrap()["current"], 0);
        stats.touch(id, at + 93.);
        assert_eq!(stats.report(&db, at + 94.).unwrap()["today"], 1);
        let raw = db
            .connection
            .lock()
            .unwrap()
            .query_row(
                "SELECT hex(fingerprint) FROM listener_days LIMIT 1",
                [],
                |r| r.get::<_, String>(0),
            )
            .unwrap();
        assert_eq!(raw.len(), 64);
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
