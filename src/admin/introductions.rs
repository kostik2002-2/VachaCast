//! Separate owner-only upload/preview/removal for folder introductions.
use super::*;
use axum::body::to_bytes;
use tower::ServiceExt;
use tower_http::services::ServeFile;

fn audio_error(e: &anyhow::Error) -> String {
    let text = e.to_string();
    if text.contains("duration") || text.contains("Duration") || text.contains("120 секунд") {
        "Джингл должен быть не длиннее 120 секунд.".into()
    } else if text.contains("bitrate") || text.contains("CBR") || text.contains("VBR") {
        "Для MP3 нужен битрейт 320 кбит/с CBR. Частота 48 кГц преобразуется автоматически.".into()
    } else if text.contains("format") || text.contains("streams") || text.contains("FLAC or MP3") {
        "Файл должен содержать один аудиопоток MP3 или FLAC.".into()
    } else if text.contains("ffprobe") || text.contains("ffmpeg") || text.contains("MP3") {
        "Не удалось декодировать аудио: файл повреждён или имеет неподдерживаемый формат.".into()
    } else {
        "Не удалось сохранить джингл. Папка могла измениться; откройте её настройки заново.".into()
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Metadata {
    revision: i64,
    track_id: String,
    title: String,
}
async fn edit(
    State(app): State<App>,
    RoutePath(id): RoutePath<String>,
    headers: HeaderMap,
    Json(input): Json<Metadata>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Ok(_slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return library::busy();
    };
    let _gate = app.library_gate.lock().await;
    match app.db.edit_introduction(
        &id,
        input.revision,
        &input.track_id,
        Some(&input.title),
        None,
    ) {
        Ok(track) => Json(json!({"track":track})).into_response(),
        Err(e) if e.to_string().contains("Invalid introduction title") => error(
            StatusCode::BAD_REQUEST,
            "title",
            "Введите название джингла от 1 до 120 символов.",
        ),
        Err(_) => error(
            StatusCode::CONFLICT,
            "introduction_changed",
            "Джингл или папка изменились. Откройте настройки заново.",
        ),
    }
}
async fn cover(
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
    let Ok(Some(track)) = app.db.introduction(&id) else {
        return error(
            StatusCode::NOT_FOUND,
            "introduction_missing",
            "Сначала загрузите джингл",
        );
    };
    let Ok(slot) = app.admin.upload_slot.clone().try_acquire_owned() else {
        return library::busy();
    };
    let bytes = match tokio::time::timeout(
        Duration::from_secs(120),
        to_bytes(request.into_body(), 8 * 1024 * 1024),
    )
    .await
    {
        Ok(Ok(bytes)) if !bytes.is_empty() => bytes,
        _ => {
            return error(
                StatusCode::BAD_REQUEST,
                "cover",
                "Выберите JPEG, PNG или WebP размером до 8 МиБ.",
            );
        }
    };
    let result = tokio::task::spawn_blocking(move || -> Result<Track> {
        let _slot = slot;
        let work = app.config.root.join("intro-upload").join(token());
        std::fs::create_dir_all(&work)?;
        let _staging = Staging(work.clone());
        let input = work.join("image");
        let output = work.join("cover.webp");
        std::fs::write(&input, &bytes)?;
        library::convert_cover(&input, &output)?;
        std::fs::File::open(&output)?.sync_all()?;
        let name = format!("{:x}.webp", Sha256::digest(rand::random::<[u8; 32]>()));
        let target = app.config.root.join("covers").join(&name);
        let _gate = app.library_gate.blocking_lock();
        std::fs::create_dir_all(target.parent().unwrap())?;
        std::fs::rename(output, &target)?;
        std::fs::File::open(target.parent().unwrap())?.sync_all()?;
        match app.db.edit_introduction(
            &id,
            revision,
            &track.id,
            None,
            Some(&format!("/covers/{name}")),
        ) {
            Ok(updated) => Ok(updated),
            Err(e) => {
                let _ = std::fs::remove_file(target);
                Err(e)
            }
        }
    })
    .await;
    match result {
        Ok(Ok(track)) => Json(json!({"track":track})).into_response(),
        Ok(Err(e)) => {
            tracing::warn!(event="introduction_cover_rejected",error=%e);
            error(
                StatusCode::BAD_REQUEST,
                "cover",
                "Обложка не сохранена. Нужен JPEG, PNG или WebP до 8 МиБ и не более 8192 пикселей по стороне. Если папка изменилась, откройте настройки заново.",
            )
        }
        Err(_) => error(
            StatusCode::SERVICE_UNAVAILABLE,
            "cover",
            "Обработка обложки прервана. Повторите попытку.",
        ),
    }
}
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
        let prepared = import::prepare_introduction(&input, &work)?;
        let staging_db = crate::db::Db::open(&work.join("data"))?;
        let mut track = import::import_with_metadata(
            &staging_db,
            &prepared,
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
            error(StatusCode::BAD_REQUEST, "audio", &audio_error(&e))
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
        .route("/admin/api/playlists/{id}/intro/metadata", post(edit))
        .route("/admin/api/playlists/{id}/intro/cover", post(cover))
        .layer(DefaultBodyLimit::max(32 * 1024 * 1024))
}
