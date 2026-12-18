//! Owner-only playlist settings and membership.
use super::library::{busy, guard, valid_id};
use super::*;

fn playlist_id(id: &str) -> bool {
    id == "main" || id == "jingles" || (id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()))
}
fn problem(e: anyhow::Error) -> Response {
    let text = e.to_string();
    if text.contains("Duplicate playlist name") {
        error(
            StatusCode::CONFLICT,
            "duplicate_playlist",
            "Плейлист с таким названием уже есть",
        )
    } else if text.contains("Invalid playlist schedule offset") {
        error(
            StatusCode::BAD_REQUEST,
            "playlist_schedule_offset",
            "Для HLS выберите время более чем через 10 минут: запуск на сервере происходит заранее. Для MP3 выберите время в будущем.",
        )
    } else if text.contains("Invalid playlist") {
        error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Проверьте название, интервал (1–10000) и дату запуска в будущем",
        )
    } else if text.contains("Playlist changed") {
        error(
            StatusCode::CONFLICT,
            "playlist_changed",
            "Плейлист уже изменился. Обновите список перед повтором",
        )
    } else if text.contains("Playlist track missing") {
        error(
            StatusCode::CONFLICT,
            "track_missing",
            "Один из выбранных треков уже удалён. Обновите список",
        )
    } else if text.contains("Playlist missing") {
        error(
            StatusCode::NOT_FOUND,
            "playlist_missing",
            "Плейлист не найден",
        )
    } else {
        tracing::error!(event="playlist_operation_failed",error=%e);
        error(
            StatusCode::SERVICE_UNAVAILABLE,
            "storage",
            "Не удалось сохранить плейлист. Проверьте список перед повтором",
        )
    }
}
async fn index(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = guard(&app, &headers, false) {
        return r;
    }
    match app.db.playlists() {
        Ok((items, total, unassigned)) => {
            Json(json!({"items":items,"total":total,"unassigned":unassigned})).into_response()
        }
        Err(e) => problem(e),
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Create {
    name: String,
    #[serde(default)]
    jingle: bool,
}
async fn create(State(app): State<App>, headers: HeaderMap, Json(input): Json<Create>) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    match app.db.create_folder(&input.name, input.jingle) {
        Ok(playlist) => (StatusCode::CREATED, Json(json!({"playlist":playlist}))).into_response(),
        Err(e) => problem(e),
    }
}
#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Move,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    revision: i64,
    ids: Vec<String>,
    action: Action,
}
async fn tracks(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<Change>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    if !playlist_id(&id)
        || input.ids.is_empty()
        || input.ids.len() > 100
        || input.ids.iter().any(|id| !valid_id(id))
    {
        return error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Выберите от 1 до 100 треков из библиотеки",
        );
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let _action = input.action;
    match app.db.move_tracks(&id, input.revision, &input.ids) {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => problem(e),
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PlaylistDelete {
    revision: i64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SelectedTrack {
    id: String,
    revision: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct BulkDelete {
    tracks: Vec<SelectedTrack>,
}
async fn delete_playlist(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<PlaylistDelete>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    if app.db.folder_protected(&id).unwrap_or(true) {
        return error(
            StatusCode::FORBIDDEN,
            "main_playlist_protected",
            "Основную ротацию нельзя удалить или очистить",
        );
    }
    if !playlist_id(&id) {
        return error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Плейлист не найден",
        );
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let playing = app.playing_ids();
    match app
        .db
        .delete_selection_protected(&[], Some((&id, input.revision)), &playing)
    {
        Ok(result) => Json(json!(result)).into_response(),
        Err(e) => problem(e),
    }
}
async fn delete_selected(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<BulkDelete>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    if input.tracks.is_empty()
        || input.tracks.len() > 100
        || input.tracks.iter().any(|t| !valid_id(&t.id))
    {
        return error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Выберите от 1 до 100 треков",
        );
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    let Ok(catalog) = app.db.catalog() else {
        return error(
            StatusCode::SERVICE_UNAVAILABLE,
            "storage",
            "Не удалось прочитать библиотеку",
        );
    };
    if input.tracks.iter().any(|t| {
        !catalog
            .iter()
            .any(|row| row.id == t.id && super::library::revision(row) == t.revision)
    }) {
        return error(
            StatusCode::CONFLICT,
            "track_changed",
            "Выбранные треки изменились. Обновите список перед удалением",
        );
    }
    let playing = app.playing_ids();
    let ids: Vec<_> = input.tracks.into_iter().map(|t| t.id).collect();
    match app.db.delete_selection_protected(&ids, None, &playing) {
        Ok(result) => Json(json!(result)).into_response(),
        Err(e) => problem(e),
    }
}
async fn settings_get(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
) -> Response {
    if let Some(r) = guard(&app, &headers, false) {
        return r;
    }
    if !playlist_id(&id) || id == "main" {
        return error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Основная ротация всегда участвует в эфире",
        );
    }
    match app.db.playlist_settings(&id) {
        Ok(s) => match app.db.delivery_settings() {
            Ok(playback)=>Json(json!({"schedule_server_at":s.schedule_at.map(|t|t-playback.delay_seconds()),"settings":s,"playback_delay_seconds":playback.delay_seconds()})).into_response(),
            Err(_)=>error(StatusCode::SERVICE_UNAVAILABLE,"database","Не удалось прочитать режим плеера")
        },
        Err(e) => problem(e),
    }
}
async fn settings_save(
    State(app): State<App>,
    headers: HeaderMap,
    RoutePath(id): RoutePath<String>,
    Json(input): Json<crate::db::PlaylistSettings>,
) -> Response {
    if let Some(r) = guard(&app, &headers, true) {
        return r;
    }
    if !playlist_id(&id) || id == "main" {
        return error(
            StatusCode::BAD_REQUEST,
            "playlist_input",
            "Основная ротация всегда участвует в эфире",
        );
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return busy();
    };
    let _gate = app.library_gate.lock().await;
    match app
        .db
        .save_playlist_settings(&id, &input, crate::now() as i64)
    {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(e) => problem(e),
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route("/admin/api/playlists", get(index).post(create))
        .route(
            "/admin/api/playlists/{id}/settings",
            get(settings_get).post(settings_save),
        )
        .route("/admin/api/playlists/{id}/tracks", post(tracks))
        .route("/admin/api/playlists/{id}/delete", post(delete_playlist))
        .route("/admin/api/tracks/delete", post(delete_selected))
        .layer(DefaultBodyLimit::max(32768))
}
