//! File-based bridge to the narrowly scoped host updater. The engine has no Docker access.
use super::*;
use serde_json::Value;
use std::io::Write;
fn version(value: &str) -> Option<[u32; 3]> {
    let parts: Vec<_> = value.split('.').collect();
    if parts.len() != 3
        || value.len() > 32
        || parts.iter().any(|p| {
            p.is_empty()
                || !p.bytes().all(|b| b.is_ascii_digit())
                || (p.len() > 1 && p.starts_with('0'))
        })
    {
        return None;
    }
    Some([
        parts[0].parse().ok()?,
        parts[1].parse().ok()?,
        parts[2].parse().ok()?,
    ])
}
fn state(app: &App) -> Value {
    let path = app.config.root.join("updates/status.json");
    let value = std::fs::metadata(&path)
        .ok()
        .filter(|m| m.is_file() && m.len() < 65536)
        .and_then(|_| std::fs::read(path).ok())
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .unwrap_or(Value::Null);
    let current = env!("CARGO_PKG_VERSION");
    let available = value["available_version"]
        .as_str()
        .filter(|s| version(s).zip(version(current)).is_some_and(|(a, b)| a > b));
    let stage = value["stage"]
        .as_str()
        .filter(|s| {
            matches!(
                *s,
                "idle"
                    | "checking"
                    | "downloading"
                    | "building"
                    | "backup"
                    | "installing"
                    | "verifying"
                    | "complete"
                    | "rolled_back"
                    | "failed"
            )
        })
        .unwrap_or("idle");
    let playback = crate::delivery::snapshot(app).ok();
    let paused = app.db.broadcast_state().map(|s| s.paused).unwrap_or(true);
    let online = app.live.read().unwrap().online;
    let required = crate::db::HLS_DELAY_SECONDS as f64 + 230. * 1152. / 44100.;
    let published = playback
        .as_ref()
        .and_then(|v| v["published_hls_seconds"].as_f64());
    json!({"enabled":value["enabled"]==true,"current_version":current,"available_version":available,
        "stage":stage,"last_checked":value["last_checked"].as_f64(),"message":value["message"].as_str().unwrap_or("").chars().take(500).collect::<String>(),
        "installed_at":crate::installation::date(&app.config.root,current),
        "verified_version":value["current_version"].as_str().filter(|s| version(s).is_some()),
        "hls":published.map(|seconds| json!({"ready":seconds>=required,"remaining_seconds":(required-seconds).max(0.).ceil(),"advancing":online&&!paused}))})
}
async fn status(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    Json(state(&app)).into_response()
}
fn enqueue(app: &App, action: &str, target: Option<String>) -> Response {
    let current = state(app);
    if current["enabled"] != true {
        return error(
            StatusCode::SERVICE_UNAVAILABLE,
            "updater_disabled",
            "Обновления ещё не подключены к этой установке",
        );
    }
    if !matches!(
        current["stage"].as_str(),
        Some("idle" | "complete" | "rolled_back" | "failed")
    ) {
        return error(
            StatusCode::CONFLICT,
            "updater_busy",
            "Обновление уже выполняется",
        );
    }
    if action == "apply"
        && (target.as_deref().and_then(version).is_none()
            || current["available_version"].as_str() != target.as_deref())
    {
        return error(
            StatusCode::CONFLICT,
            "update_changed",
            "Обновите список доступных версий",
        );
    }
    let path = app.config.root.join("updates/request.json");
    let result = (|| -> Result<()> {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)?;
        file.write_all(
            json!({"action":action,"version":target})
                .to_string()
                .as_bytes(),
        )?;
        file.sync_all()?;
        Ok(())
    })();
    match result {
        Ok(()) => (StatusCode::ACCEPTED, Json(json!({"accepted":true}))).into_response(),
        Err(_) => error(
            StatusCode::CONFLICT,
            "updater_busy",
            "Запрос уже ожидает обработки. Повторите проверку позже",
        ),
    }
}
async fn check(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    enqueue(&app, "check", None)
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Apply {
    version: String,
}
async fn apply(State(app): State<App>, headers: HeaderMap, Json(body): Json<Apply>) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    enqueue(&app, "apply", Some(body.version))
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route("/admin/api/updates", get(status))
        .route("/admin/api/updates/check", post(check))
        .route("/admin/api/updates/apply", post(apply))
        .layer(DefaultBodyLimit::max(2048))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn strict_release_versions() {
        assert_eq!(version("0.6.0"), Some([0, 6, 0]));
        for bad in ["../0.6.0", "1.2", "latest", "1.2.3;id", "1.2.3/", "-1.0.0"] {
            assert!(version(bad).is_none());
        }
    }
}
