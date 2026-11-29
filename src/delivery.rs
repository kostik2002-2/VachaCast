//! Public read-only player policy; all writes remain owner guarded.

#[derive(Default, serde::Deserialize)]
pub struct GalleryQuery {
    play_id: Option<i64>,
}
pub async fn gallery(
    State(app): State<App>,
    axum::extract::Query(query): axum::extract::Query<GalleryQuery>,
) -> Response {
    if query.play_id.is_some_and(|id| id < 1) {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({"error":"invalid_play_id"})),
        )
            .into_response();
    }
    let result = (|| -> Result<Option<Value>> {
        let delay = app.db.delivery_settings()?.delay_seconds();
        app.db.playback_gallery(query.play_id, now() - delay as f64)
    })();
    let response = match result {
        Ok(Some(value)) => Json(value).into_response(),
        Ok(None) => (
            StatusCode::NOT_FOUND,
            Json(json!({"error":"gallery_unavailable"})),
        )
            .into_response(),
        Err(_) => (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({"error":"gallery_unavailable"})),
        )
            .into_response(),
    };
    let mut response = response;
    response.headers_mut().insert(
        axum::http::header::CACHE_CONTROL,
        HeaderValue::from_static("no-store"),
    );
    response
}

use super::*;
pub fn snapshot(app: &App) -> Result<serde_json::Value> {
    let settings = app.db.delivery_settings()?;
    // Actual published audio, not the configured maximum window, determines readiness.
    let seconds = std::fs::read_to_string(app.config.root.join("hls/live.m3u8"))
        .ok()
        .map(|s| {
            s.lines()
                .filter_map(|l| l.strip_prefix("#EXTINF:"))
                .filter_map(|l| l.split(',').next()?.parse::<f64>().ok())
                .filter(|v| v.is_finite() && *v > 0.)
                .sum::<f64>()
        })
        .unwrap_or(0.);
    let ready = settings.delay_seconds() == 0
        || seconds >= db::HLS_DELAY_SECONDS as f64 + 230. * 1152. / 44100.;
    Ok(
        json!({"settings":settings,"delay_seconds":settings.delay_seconds(),"mp3":"/listen/vachacast/radio.mp3","hls":"/hls/live.m3u8","published_hls_seconds":seconds,"ready":ready}),
    )
}
pub async fn public(State(app): State<App>) -> Response {
    match snapshot(&app) {
        Ok(value) => Json(value).into_response(),
        Err(_) => (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({"message":"Не удалось прочитать режим плеера"})),
        )
            .into_response(),
    }
}
