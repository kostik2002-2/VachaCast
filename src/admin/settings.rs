//! General radio settings, program information and an authenticated DB export.
use super::*;
use crate::db::RadioSettings;
mod archive;

async fn page(State(app): State<App>, headers: HeaderMap, uri: Uri) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    let html = if uri.path().trim_end_matches('/').ends_with("/about") {
        include_str!("../../admin/about.html")
    } else {
        include_str!("../../admin/settings.html")
    };
    pages::render(&app, &headers, uri.path(), html)
}
async fn read(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    match app.db.radio_settings() {
        Ok(settings)=>Json(json!({"settings":settings,"timezone":"Europe/Moscow","transition":if app.live.read().unwrap().rendered {"pcm_crossfade_mp3"}else{"mp3_frame_copy"},"audio":{"codec":"MP3","bitrate_kbps":320,"sample_rate":44100,"channels":2},"rotation":"random","repeat_protection":"adjacent_artist_with_fallback"})).into_response(),
        Err(_)=>error(StatusCode::SERVICE_UNAVAILABLE,"database","Не удалось прочитать настройки"),
    }
}
async fn save(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<RadioSettings>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let mut value = input;
    if value.validate().is_err() {
        return error(
            StatusCode::BAD_REQUEST,
            "settings",
            "Проверьте название и описание: до 120 и 500 символов, без переносов строк",
        );
    }
    match app.db.save_radio_settings(value) {
        Ok(settings) => Json(json!({"settings":settings})).into_response(),
        Err(e) if e.to_string().contains("conflict") => error(
            StatusCode::CONFLICT,
            "settings_conflict",
            "Настройки изменены в другой вкладке. Обновите страницу перед сохранением",
        ),
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database",
            "Не удалось сохранить настройки",
        ),
    }
}
async fn transitions_read(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    match app.db.transition_settings() {
        Ok(settings) => {
            let live = app.live.read().unwrap();
            Json(json!({"settings":settings,"active_processing":live.active_processing,"active_smart":live.active_smart,"active_seconds":live.active_transition,"mode":if live.rendered{"pcm_crossfade_mp3"}else{"mp3_frame_copy"},"pending":settings.processing!=live.active_processing || (settings.processing && (settings.seconds!=live.active_transition || settings.smart!=live.active_smart))})).into_response()
        }
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "database",
            "Не удалось прочитать переходы",
        ),
    }
}
async fn transitions_save(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<crate::db::TransitionSettings>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    if input.seconds > 3 || input.revision < 0 {
        return error(
            StatusCode::BAD_REQUEST,
            "transition",
            "Выберите 0, 1, 2 или 3 секунды",
        );
    }
    if input.processing && !crate::mixed::available().await {
        return error(
            StatusCode::SERVICE_UNAVAILABLE,
            "audio_unavailable",
            "Не удалось включить фирменный звук: FFmpeg недоступен",
        );
    }
    let _gate = app.library_gate.lock().await;
    match app.db.save_transition_settings(input) {
  Ok(settings)=>Json(json!({"settings":settings,"message":"Настройка сохранена. Применится со следующей песни."})).into_response(),
  Err(e) if e.to_string().contains("conflict")=>error(StatusCode::CONFLICT,"transition_conflict","Переходы изменены в другой вкладке. Обновите страницу"),
  Err(_)=>error(StatusCode::SERVICE_UNAVAILABLE,"database","Не удалось сохранить переходы")
 }
}
async fn delivery_read(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    crate::delivery::public(State(app)).await
}
async fn delivery_save(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<crate::db::DeliverySettings>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    if input.revision < 0 {
        return error(
            StatusCode::BAD_REQUEST,
            "playback_input",
            "Обновите настройки плеера",
        );
    }
    if input.mode == crate::db::DeliveryMode::Hls
        && (app.config.hls_segments as f64 * 230. * 1152. / 44100.) < 620.
    {
        return error(
            StatusCode::BAD_REQUEST,
            "hls_window",
            "Для HLS с задержкой 10 минут нужно серверное окно не менее 620 секунд",
        );
    }
    let _gate = app.library_gate.lock().await;
    match app.db.save_delivery_settings(input,crate::now() as i64) {
        Ok(settings)=>Json(json!({"settings":settings,"delay_seconds":settings.delay_seconds(),"message":"Режим сохранён. Плееры сайта применят его автоматически."})).into_response(),
        Err(e) if e.to_string().contains("schedule too close")=>error(StatusCode::CONFLICT,"playback_schedule_close","HLS нельзя включить: в ближайшие 10 минут есть запланированный выпуск. Перенесите его дату или дождитесь запуска."),
        Err(e) if e.to_string().contains("conflict")=>error(StatusCode::CONFLICT,"playback_conflict","Режим уже изменён в другой вкладке. Обновите страницу."),
        Err(_)=>error(StatusCode::SERVICE_UNAVAILABLE,"database","Не удалось сохранить режим плеера")
    }
}
async fn listener_statistics(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    let stats = app.statistics.clone();
    let db = app.db.clone();
    let result = tokio::task::spawn_blocking(move || stats.report(&db, crate::now())).await;
    if !app.admin.is_owner(&headers) {
        return unauthorized();
    }
    match result {
        Ok(Ok(value)) => Json(value).into_response(),
        _ => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "listener_statistics",
            "Не удалось получить статистику слушателей. Повторим автоматически.",
        ),
    }
}
async fn about(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    Json(json!({"name":"VachaCast","version":env!("CARGO_PKG_VERSION"),"license":"MIT","author":"Konstantin Piunov","stage":"experimental","schema":10})).into_response()
}
fn directory_bytes(path: &std::path::Path) -> Result<u64> {
    let mut total = 0u64;
    if !path.exists() {
        return Ok(0);
    }
    ensure!(
        path.symlink_metadata()?.is_dir(),
        "Expected a real directory"
    );
    let mut pending = vec![path.to_path_buf()];
    while let Some(dir) = pending.pop() {
        for e in std::fs::read_dir(dir)? {
            let e = e?;
            let kind = e.file_type()?;
            if kind.is_dir() {
                pending.push(e.path())
            } else if kind.is_file() {
                total = total.saturating_add(e.metadata()?.len())
            }
        }
    }
    Ok(total)
}
async fn storage(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    let db = app.db.clone();
    let result=tokio::task::spawn_blocking(move || -> Result<serde_json::Value> {
        let library=directory_bytes(&db.root.join("library"))?;
        let covers=directory_bytes(&db.root.join("covers"))?;
        let trash=directory_bytes(&db.root.join("trash"))?;
        let database=std::fs::metadata(&db.database_path)?.len();
        let wal=std::fs::metadata(db.database_path.with_extension("sqlite3-wal")).map(|m|m.len()).unwrap_or(0);
        let stats=db.media_stats()?;
        Ok(json!({"library_bytes":library,"covers_bytes":covers,"trash_bytes":trash,"database_bytes":database+wal,"media":stats}))
    }).await;
    if app.admin.csrf(&headers).is_none() {
        return unauthorized();
    }
    match result {
        Ok(Ok(value)) => Json(value).into_response(),
        _ => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "storage",
            "Не удалось прочитать сведения о хранилище",
        ),
    }
}
struct BackupDirectory(PathBuf);
impl Drop for BackupDirectory {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
async fn backup(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Ok(permit) = app.admin.backup_slot.clone().try_acquire_owned() else {
        return error(
            StatusCode::CONFLICT,
            "backup_busy",
            "Резервная копия уже создаётся",
        );
    };
    let db = app.db.clone();
    let result = tokio::task::spawn_blocking(move || -> Result<Vec<u8>> {
        let _permit = permit;
        let directory = db.root.join(format!(".admin-backup-{}", token()));
        let mut builder = std::fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(&directory)?;
        let _cleanup = BackupDirectory(directory.clone());
        let path = directory.join("radio.sqlite3");
        db.backup(&path)?;
        ensure!(
            std::fs::metadata(&path)?.len() <= 128 * 1024 * 1024,
            "Database export too large"
        );
        Ok(std::fs::read(path)?)
    })
    .await;
    if app.admin.csrf(&headers).is_none() {
        return unauthorized();
    }
    match result {
        Ok(Ok(bytes)) => (
            [
                (header::CONTENT_TYPE, "application/vnd.sqlite3"),
                (
                    header::CONTENT_DISPOSITION,
                    "attachment; filename=\"VachaCast-radio-backup.sqlite3\"",
                ),
                (header::CACHE_CONTROL, "no-store"),
            ],
            bytes,
        )
            .into_response(),
        _ => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "backup",
            "Не удалось создать копию базы. Для базы больше 128 МиБ используйте серверную команду backup",
        ),
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route("/admin/settings", get(page))
        .route("/admin/settings/", get(page))
        .route("/admin/about", get(page))
        .route("/admin/about/", get(page))
        .route("/admin/api/settings", get(read).post(save))
        .route(
            "/admin/api/playback",
            get(delivery_read).post(delivery_save),
        )
        .route("/admin/api/about", get(about))
        .route(
            "/admin/api/transitions",
            get(transitions_read).post(transitions_save),
        )
        .route("/admin/api/listener-statistics", get(listener_statistics))
        .route("/admin/api/storage", get(storage))
        .route("/admin/api/backup", post(backup))
        .route("/admin/api/backup/station", post(archive::download))
        .route("/admin/api/backup/restore.py", get(archive::restore_tool))
        .route("/admin/api/password", post(password::change))
}
