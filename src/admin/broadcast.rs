use super::*;
async fn read(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    Json(json!({"broadcast":app.playback.snapshot().0})).into_response()
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    paused: bool,
    revision: i64,
}
async fn change(State(app): State<App>, headers: HeaderMap, Json(input): Json<Change>) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    if input.revision < 0 {
        return error(
            StatusCode::BAD_REQUEST,
            "broadcast_input",
            "Обновите состояние эфира",
        );
    }
    match app.playback.set_paused(input.paused,input.revision) {
        Ok(broadcast)=>Json(json!({"broadcast":broadcast})).into_response(),
        Err(e) if e.to_string().contains("Broadcast changed")=>(StatusCode::CONFLICT,Json(json!({"error":"broadcast_changed","message":"Состояние эфира уже изменилось. Проверьте кнопку и нажмите ещё раз","broadcast":app.playback.snapshot().0}))).into_response(),
        Err(e)=>{tracing::error!(event="broadcast_control_failed",error=%e);error(StatusCode::SERVICE_UNAVAILABLE,"broadcast_storage","Не удалось сохранить состояние эфира")}
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new().route("/admin/api/broadcast", get(read).post(change))
}
