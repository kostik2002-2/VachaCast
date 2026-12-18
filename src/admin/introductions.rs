//! Separate owner-only upload/preview/removal for folder introductions.
use super::*;
use axum::body::to_bytes;
use tower::ServiceExt;
use tower_http::services::ServeFile;

fn revision(headers: &HeaderMap) -> Option<i64> {
    headers
        .get("x-vachacast-revision")?
        .to_str()
        .ok()?
        .parse()
        .ok()
}
async fn detail(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    headers: HeaderMap,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    match (app.db.introduction(&id), app.db.folder_protected(&id)) {
        (Ok(track), Ok(protected)) => {
            Json(json!({"track":track,"allowed":!protected})).into_response()
        }
        _ => error(
            StatusCode::NOT_FOUND,
            "playlist_missing",
            "Папка не найдена",
        ),
    }
}
async fn preview(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    request: Request,
) -> Response {
    if let Some(r) = library::guard(&app, request.headers(), false) {
        return r;
    }
    let _gate = app.library_gate.lock().await;
    let Ok(Some(track)) = app.db.introduction(&id) else {
        return StatusCode::NOT_FOUND.into_response();
    };
    let path = app.config.root.join(&track.path);
    if path.is_symlink() || !path.is_file() {
        return StatusCode::NOT_FOUND.into_response();
    }
    ServeFile::new(path)
        .oneshot(request)
        .await
        .unwrap()
        .into_response()
}
async fn remove(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    headers: HeaderMap,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Some(revision) = revision(&headers) else {
        return error(
            StatusCode::BAD_REQUEST,
            "revision",
            "Обновите настройки папки",
        );
    };
    let _gate = app.library_gate.lock().await;
    match app.db.save_introduction(&id, revision, None, None) {
        Ok(()) => StatusCode::NO_CONTENT.into_response(),
        Err(_) => error(
            StatusCode::CONFLICT,
            "introduction_changed",
            "Папка изменилась или её джингл сейчас в эфире. Откройте настройки заново.",
        ),
    }
}
async fn upload(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    request: Request,
) -> Response {
    if let Some(r) = library::guard(&app, request.headers(), true) {
        return r;
    }
    let Some(revision) = revision(request.headers()) else {
        return error(
            StatusCode::BAD_REQUEST,
            "revision",
            "Обновите настройки папки",
        );
    };
    if request
        .headers()
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        != Some("application/octet-stream")
    {
        return error(
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            "audio",
            "Выберите MP3 320 CBR или FLAC",
        );
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return library::busy();
    };
    if app.db.introduction_target(&id, revision).is_err() {
        return error(
            StatusCode::CONFLICT,
            "playlist_changed",
            "Папка изменилась или не поддерживает папочный джингл",
        );
    }
    let bytes = match tokio::time::timeout(
        Duration::from_secs(120),
        to_bytes(request.into_body(), 32 * 1024 * 1024),
    )
    .await
    {
        Ok(Ok(bytes)) if !bytes.is_empty() => bytes,
        _ => {
            return error(
                StatusCode::BAD_REQUEST,
                "audio",
                "Загрузка не завершена. Максимум 32 МиБ и 120 секунд аудио.",
            );
        }
    };
    let result = tokio::task::spawn_blocking(move || -> Result<Track> {
        let _slot = _slot;
        let work = app.config.root.join("intro-upload").join(token());
        std::fs::create_dir_all(&work)?;
        let _staging = Staging(work.clone());
        let input = work.join("input");
        std::fs::write(&input, &bytes)?;
        let staging_db = crate::db::Db::open(&work.join("data"))?;
        let mut track = import::import_with_metadata(
            &staging_db,
            &input,
            &import::Metadata::default(),
            false,
            None,
        )?;
        ensure!(
            track.duration <= 120.,
            "Джингл должен быть не длиннее 120 секунд"
        );
        track.title = format!("Джингл: {}", app.db.playlist_settings(&id)?.name);
        track.art = "/covers/fallback.svg".into();
        let data = std::fs::read(staging_db.root.join(&track.path))?;
        let hash = format!("{:x}", Sha256::digest(&data));
        let _gate = app.library_gate.blocking_lock();
        let target = app.config.root.join(&track.path);
        std::fs::create_dir_all(target.parent().unwrap())?;
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&target)?;
        std::io::Write::write_all(&mut file, &data)?;
        file.sync_all()?;
        drop(file);
        std::fs::File::open(target.parent().unwrap())?.sync_all()?;
        if let Err(e) = app
            .db
            .save_introduction(&id, revision, Some(&track), Some(&hash))
        {
            let _ = std::fs::remove_file(target);
            return Err(e);
        }
        Ok(track)
    })
    .await;
    match result {
        Ok(Ok(track)) => Json(json!({"track":track})).into_response(),
        Ok(Err(e)) => {
            tracing::warn!(event="introduction_upload_rejected",error=%e);
            error(
                StatusCode::BAD_REQUEST,
                "audio",
                "Не удалось загрузить джингл. Нужен корректный MP3 320 CBR (44,1 кГц, стерео) или FLAC, не длиннее 120 секунд.",
            )
        }
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "audio",
            "Обработка прервана. Откройте настройки заново.",
        ),
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route(
            "/admin/api/playlists/{id}/intro",
            get(detail).post(upload).delete(remove),
        )
        .route("/admin/api/playlists/{id}/intro/audio", get(preview))
        .layer(DefaultBodyLimit::max(32 * 1024 * 1024))
}
