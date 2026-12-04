//! Server-validated owner page bootstrap; public assets have content-versioned URLs.
use super::*;
use std::sync::OnceLock;

pub(super) fn asset_version() -> &'static str {
    static VERSION: OnceLock<String> = OnceLock::new();
    VERSION.get_or_init(|| {
        let mut digest = Sha256::new();
        for bytes in [
            include_bytes!("../../LICENSE").as_slice(),
            include_bytes!("../../admin/admin.css").as_slice(),
            include_bytes!("../../admin/admin.js").as_slice(),
            include_bytes!("../../admin/air.css").as_slice(),
            include_bytes!("../../admin/air.js").as_slice(),
            include_bytes!("../../admin/air-player.js").as_slice(),
            include_bytes!("../../admin/air-timeline.js").as_slice(),
            include_bytes!("../../admin/vendor/hls-1.6.19.min.js").as_slice(),
            include_bytes!("../../admin/editor.js").as_slice(),
            include_bytes!("../../admin/settings.js").as_slice(),
            include_bytes!("../../admin/shell.js").as_slice(),
            include_bytes!("../../admin/updates.js").as_slice(),
            include_bytes!("../../admin/broadcast.js").as_slice(),
            include_bytes!("../../admin/vendor/bootstrap-5.3.8.min.css").as_slice(),
            include_bytes!("../../admin/brand/vachacast-logo.png").as_slice(),
            include_bytes!("../../admin/brand/vachacast-icon.png").as_slice(),
            include_bytes!("../../admin/brand/vachacast-stacked.png").as_slice(),
        ] {
            digest.update(bytes);
        }
        digest.update(env!("CARGO_PKG_VERSION"));
        format!("{:x}", digest.finalize())[..16].into()
    })
}

pub(super) fn render(app: &App, headers: &HeaderMap, path: &str, template: &str) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    let csrf = app.admin.csrf(headers);
    let index = path == "/admin" || path == "/admin/";
    if csrf.is_none() && !index {
        // All callers supply a known route or a validated 64-hex track ID.
        return axum::response::Redirect::to(&format!("/admin?next={path}")).into_response();
    }
    let mut bootstrap = json!({"authenticated":csrf.is_some()});
    if let Some(csrf) = csrf {
        let identity = match app.db.radio_settings() {
            Ok(value) => value,
            Err(_) => {
                return error(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "database",
                    "Не удалось открыть страницу. Повторите попытку",
                );
            }
        };
        bootstrap["session"] = json!({"csrf":csrf,"max_upload_bytes":MAX_UPLOAD});
        bootstrap["identity"] = json!(identity);
        bootstrap["about"] = json!({"name":"VachaCast","version":env!("CARGO_PKG_VERSION"),"author":"Konstantin Piunov","license":"MIT","schema":10});
    } else {
        // The login screen needs only the public station name, never owner settings.
        bootstrap["station_name"] = json!(
            app.db
                .radio_settings()
                .map(|value| value.name)
                .unwrap_or_default()
        );
    }
    // Base64 keeps station text out of HTML syntax and contains no executable code.
    let template = template.replace(
        "</body>",
        "<script src=\"/admin/assets/updates.js\" defer></script></body>",
    );
    let encoded = base64::engine::general_purpose::STANDARD.encode(bootstrap.to_string());
    let mut html = template.replace(
        "</head>",
        &format!("<meta name=\"vachacast-bootstrap\" content=\"{encoded}\"></head>"),
    );
    for name in [
        "bootstrap.css",
        "admin.css",
        "admin.js",
        "air.css",
        "air.js",
        "air-player.js",
        "air-timeline.js",
        "hls.js",
        "editor.js",
        "settings.js",
        "shell.js",
        "updates.js",
        "broadcast.js",
        "vachacast-logo.png",
        "vachacast-icon.png",
        "vachacast-stacked.png",
        "license.txt",
    ] {
        html = html.replace(
            &format!("\"/admin/assets/{name}\""),
            &format!("\"/admin/assets/{name}?v={}\"", asset_version()),
        );
    }
    // Authenticated navigation has no full-page loading screen or hidden header actions.
    for id in ["boot", "air-boot", "page-boot"] {
        html = html.replace(&format!("id=\"{id}\""), &format!("id=\"{id}\" hidden"));
    }
    if bootstrap["authenticated"] == true {
        for (id, class) in [
            ("workspace", None),
            ("air-workspace", None),
            ("page-workspace", None),
            ("header-session-actions", Some("header-session-actions")),
        ] {
            let old = match class {
                Some(c) => format!("id=\"{id}\" class=\"{c}\" hidden"),
                None => format!("id=\"{id}\" hidden"),
            };
            html = html.replace(&old, &old.replace(" hidden", ""));
        }
    } else {
        html = html.replace("<body>", "<body class=\"admin-login\">");
        html = html.replace(
            "id=\"login-view\" class=\"card login-card shadow-sm mx-auto\" hidden",
            "id=\"login-view\" class=\"card login-card shadow-sm mx-auto\"",
        );
    }
    (
        [
            (header::CONTENT_TYPE, "text/html; charset=utf-8"),
            (header::CACHE_CONTROL, "no-store"),
        ],
        html,
    )
        .into_response()
}
