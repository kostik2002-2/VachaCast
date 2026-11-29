//! Persistent owner intent, monotonic pause ledger and a wake-up signal for audio.
use crate::db::{BroadcastState, Db};
use anyhow::Result;
use std::{
    sync::{Arc, Mutex},
    time::Instant,
};
use tokio::sync::watch;
struct Ledger {
    state: BroadcastState,
    started: Option<Instant>,
    total: f64,
}
pub struct Playback {
    db: Arc<Db>,
    ledger: Mutex<Ledger>,
    signal: watch::Sender<bool>,
}
impl Playback {
    pub fn new(db: Arc<Db>) -> Result<Self> {
        let state = db.broadcast_state()?;
        let (signal, _) = watch::channel(state.paused);
        Ok(Self {
            db,
            ledger: Mutex::new(Ledger {
                state,
                started: state.paused.then(Instant::now),
                total: 0.,
            }),
            signal,
        })
    }
    pub fn snapshot(&self) -> (BroadcastState, f64) {
        let l = self.ledger.lock().unwrap();
        (
            l.state,
            l.total + l.started.map(|i| i.elapsed().as_secs_f64()).unwrap_or(0.),
        )
    }
    pub fn subscribe(&self) -> watch::Receiver<bool> {
        self.signal.subscribe()
    }
    pub fn set_paused(&self, paused: bool, revision: i64) -> Result<BroadcastState> {
        let mut l = self.ledger.lock().unwrap();
        let state = self.db.set_broadcast_paused(paused, revision)?;
        if state.paused != l.state.paused {
            if state.paused {
                l.started = Some(Instant::now());
            } else if let Some(start) = l.started.take() {
                l.total += start.elapsed().as_secs_f64();
            }
            l.state = state;
            self.signal.send_replace(paused);
        }
        Ok(state)
    }
}
