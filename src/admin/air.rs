//! Owner-only broadcast monitor. Reading the forecast does not consume it.
use super::*;
async fn page(State(app): State<App>, headers: HeaderMap, uri: Uri) -> Response {
    pages::render(
        &app,
        &headers,
        uri.path(),
        include_str!("../../admin/air.html"),
    )
}
async fn snapshot(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    // Match the engine/admin membership barrier while copying a coherent snapshot.
    let _gate = app.library_gate.lock().await;
    let at = crate::now();
    let (broadcast, total) = app.playback.snapshot();
    let (online, current, delta) = {
        let live = app.live.read().unwrap();
        (
            !broadcast.paused && live.online && at - live.last_frame < 3.,
            live.current.clone().map(|t| (t, live.started)),
            (total - live.pause_base).max(0.),
        )
    };
    let result: Result<crate::db::AirSnapshot> =
        app.db.air_snapshot_offset(at, online, current, delta);
    match result {
        Ok(data) => {
            let elapsed = data
                .current
                .as_ref()
                .map(|c| (at - c.started_at - delta).clamp(0., c.track.duration));
            let remaining = data
                .current
                .as_ref()
                .map(|c| (c.expected_end.unwrap_or(at) - at).max(0.));
            let mut value = serde_json::to_value(data).expect("Air snapshot serializes");
            value["broadcast"] = json!(broadcast);
            value["current_elapsed"] = json!(elapsed);
            value["current_remaining"] = json!(remaining);
            Json(value).into_response()
        }
        Err(e) => {
            tracing::error!(event="air_snapshot_failed",error=%e);
            error(
                StatusCode::SERVICE_UNAVAILABLE,
                "air_unavailable",
                "Не удалось обновить эфир. Повторите попытку",
            )
        }
    }
}
async fn monitor(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    crate::stream(State(app)).await
}

fn valid_monitor_hls_name(name: &str) -> bool {
    if name == "live.m3u8" {
        return true;
    }
    let Some(stem) = name.strip_suffix(".mp3") else {
        return false;
    };
    let Some((session, sequence)) = stem.split_once('-') else {
        return false;
    };
    session.len() == 16
        && session.bytes().all(|b| b.is_ascii_hexdigit())
        && sequence.len() == 10
        && sequence.bytes().all(|b| b.is_ascii_digit())
}
async fn monitor_policy(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    match crate::delivery::snapshot(&app) {
        Ok(value) => {
            let seconds = value["published_hls_seconds"].as_f64().unwrap_or(0.);
            ([(header::CACHE_CONTROL,"no-store")],Json(json!({"mp3":"/admin/monitor.mp3","hls":"/admin/monitor-hls/live.m3u8","delay_seconds":600,"published_hls_seconds":seconds,"hls_ready":seconds>=600.+230.*1152./44100.}))).into_response()
        }
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "monitor_unavailable",
            "Не удалось проверить HLS-монитор",
        ),
    }
}
async fn monitor_hls(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(name): RoutePath<String>,
    request: Request,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    if !valid_monitor_hls_name(&name) {
        return disabled();
    }
    use tower::ServiceExt;
    let service = tower_http::services::ServeFile::new(app.config.root.join("hls").join(&name));
    let mut response = match service.oneshot(request).await {
        Ok(response) => response.into_response(),
        Err(e) => match e {},
    };
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    response
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route("/admin/monitor.mp3", get(monitor))
        .route("/admin/api/monitor", get(monitor_policy))
        .route("/admin/monitor-hls/{name}", get(monitor_hls))
        .route("/admin/air", get(page))
        .route("/admin/air/", get(page))
        .route("/admin/api/air", get(snapshot))
}

#[cfg(test)]
mod monitor_tests {
    use super::valid_monitor_hls_name;
    #[test]
    fn monitor_names_allow_only_manifest_and_immutable_segments() {
        assert!(valid_monitor_hls_name("live.m3u8"));
        assert!(valid_monitor_hls_name("0123456789abcdef-0000000001.mp3"));
        for name in [
            "../live.m3u8",
            "/etc/passwd",
            "a.mp3",
            "0123456789abcdef-1.mp3",
            "0123456789abcdef-0000000001.mp3/extra",
            "..%2flive.m3u8",
        ] {
            assert!(!valid_monitor_hls_name(name), "{name}");
        }
    }
}
