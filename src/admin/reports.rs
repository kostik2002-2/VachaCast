//! Authenticated transport and background scheduling for local report packages.
use super::extensions::Package;
use super::*;
use serde_json::Value;
use std::fs;
static MAINTENANCE: std::sync::Mutex<()> = std::sync::Mutex::new(());
fn call(app: &App, op: &str, value: Value) -> Result<Value> {
    let req = json!({"root":app.config.root,"database":app.db.database_path,"now":crate::now() as i64,"op":op,"id":value.get("id"),"value":value});
    Package::Reports.invoke(&app.config.root, &req, None)
}
pub(super) fn prepare(app: &App) -> Result<()> {
    let _lock = MAINTENANCE
        .lock()
        .map_err(|_| anyhow::anyhow!("Maintenance failed"))?;
    Package::Reports.install(&app.config.root)?;
    call(app, "maintain", Value::Null)?;
    Ok(())
}
pub(crate) async fn worker(app: App) {
    loop {
        let copy = app.clone();
        let result = tokio::task::spawn_blocking(move || {
            if autofill::reports_installed(&copy) {
                prepare(&copy)?;
            }
            if autofill::enabled(&copy) {
                Package::Tags.install(&copy.config.root)?;
            }
            for package in [Package::Reports, Package::Tags] {
                if let Err(e) = package.prune(&copy.config.root) {
                    tracing::warn!(%e,"Extension cleanup deferred");
                }
            }
            Ok::<_, anyhow::Error>(())
        })
        .await;
        let wait = if matches!(result, Ok(Ok(()))) {
            let t = crate::now() as u64;
            (86400 - (t + 10800) % 86400).min(3600)
        } else {
            tracing::warn!(event = "extension_maintenance_retry");
            60
        };
        tokio::time::sleep(Duration::from_secs(wait)).await;
    }
}
fn respond(app: &App, op: &str, value: Value) -> Result<Response> {
    let out = call(app, op, value)?;
    Ok(match op {
        "file" => {
            let Some(name) = out["file"].as_str() else {
                return Ok(StatusCode::NOT_FOUND.into_response());
            };
            ensure!(
                name.ends_with(".xlsx")
                    && name
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"-.".contains(&c)),
                "Unexpected filename"
            );
            let path = app.config.root.join("rao").join(name);
            if !path.try_exists()? || !path.symlink_metadata()?.is_file() {
                return Ok(StatusCode::NOT_FOUND.into_response());
            }
            let file = tokio::fs::File::from_std(fs::File::open(path)?);
            let body = axum::body::Body::from_stream(tokio_util::io::ReaderStream::new(file));
            (
                [
                    (
                        header::CONTENT_TYPE,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                            .to_owned(),
                    ),
                    (
                        header::CONTENT_DISPOSITION,
                        format!("attachment; filename=\"{name}\""),
                    ),
                ],
                body,
            )
                .into_response()
        }
        "ui" => (
            [(header::CONTENT_TYPE, "text/javascript; charset=utf-8")],
            format!(
                "{}\nwindow.VachaCastReportsMarkup={};",
                out["js"].as_str().unwrap_or_default(),
                out["html"]
            ),
        )
            .into_response(),
        "save" => if out["ok"] == true {
            StatusCode::NO_CONTENT
        } else {
            StatusCode::BAD_REQUEST
        }
        .into_response(),
        _ => Json(out).into_response(),
    })
}
async fn handle(app: App, h: HeaderMap, op: &'static str, value: Value) -> Response {
    if let Some(r) = library::guard(&app, &h, op == "save") {
        return r;
    }
    if !autofill::rao(&app) {
        return StatusCode::NOT_FOUND.into_response();
    }
    let copy = app.clone();
    match tokio::task::spawn_blocking(move || {
        if !Package::Reports.ready(&copy.config.root) {
            prepare(&copy)?
        }
        respond(&copy, op, value)
    })
    .await
    {
        Ok(Ok(mut r)) if autofill::rao(&app) => {
            r.headers_mut().insert(
                header::CACHE_CONTROL,
                HeaderValue::from_static("private, no-store"),
            );
            r
        }
        Ok(Ok(_)) => StatusCode::NOT_FOUND.into_response(),
        _ => StatusCode::INTERNAL_SERVER_ERROR.into_response(),
    }
}
pub(super) fn routes() -> Router<App> {
    Router::new()
        .route(
            "/admin/api/rao",
            get(|State(a), h: HeaderMap| handle(a, h, "list", Value::Null))
                .post(|State(a), h: HeaderMap, Json(v): Json<Value>| handle(a, h, "save", v)),
        )
        .route(
            "/admin/api/rao/panel.js",
            get(|State(a), h: HeaderMap| handle(a, h, "ui", Value::Null)),
        )
        .route(
            "/admin/api/rao/{id}",
            get(|State(a), h: HeaderMap, RoutePath(id): RoutePath<String>| {
                handle(a, h, "file", json!({"id":id}))
            }),
        )
}
