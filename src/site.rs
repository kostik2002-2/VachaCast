//! Prevent accidental publication of configuration, database and rollback files
//! placed inside the owner-supplied static site. This is not a filesystem sandbox.
use crate::*;
use axum::{extract::Request, http::header};
use tower::ServiceExt;

pub(crate) fn allowed(path: &str) -> bool {
    // ServeDir percent-decodes the URL, so inspect that same decoded path.
    let bytes = path.as_bytes();
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if i + 2 >= bytes.len() {
                return false;
            }
            let hex = |b: u8| (b as char).to_digit(16);
            let (Some(a), Some(b)) = (hex(bytes[i + 1]), hex(bytes[i + 2])) else {
                return false;
            };
            decoded.push((a * 16 + b) as u8);
            i += 3;
        } else {
            decoded.push(bytes[i]);
            i += 1;
        }
    }
    let Ok(path) = std::str::from_utf8(&decoded) else {
        return false;
    };
    for part in path.split(['/', '\\']) {
        let name = part.to_ascii_lowercase();
        if (name.starts_with('.') && name != ".well-known")
            || matches!(
                name.as_str(),
                "private"
                    | "data"
                    | "incoming"
                    | "admin-upload"
                    | "admin-cover"
                    | "cargo.toml"
                    | "cargo.lock"
                    | "compose.yaml"
                    | "compose.yml"
                    | "docker-compose.yml"
                    | "docker-compose.yaml"
                    | "dockerfile"
                    | "agents.md"
            )
            || [
                ".env",
                ".pem",
                ".key",
                ".db",
                ".db-wal",
                ".db-shm",
                ".sqlite",
                ".sqlite-wal",
                ".sqlite-shm",
                ".sqlite3",
                ".sqlite3-wal",
                ".sqlite3-shm",
                ".sql",
                ".bak",
                ".backup",
                ".zip",
                ".tar",
                ".tar.gz",
                ".tgz",
                ".7z",
            ]
            .iter()
            .any(|suffix| name.ends_with(suffix))
        {
            return false;
        }
    }
    true
}

const CREDIT: &str = r#"<link rel="stylesheet" href="/vachacast-credit.css"><footer id="vachacast-credit"><a href="https://github.com/kostik2002-2/VachaCast" target="_blank" rel="noopener noreferrer">Работает на VachaCast</a></footer>"#;
const CREDIT_CSS: &str = "#vachacast-credit{position:fixed;left:0;right:0;bottom:max(0px,env(safe-area-inset-bottom));z-index:100;margin:0;padding:0 12px;text-align:center;font:10px/10px system-ui,sans-serif;pointer-events:none}#vachacast-credit a{color:#8c929a;opacity:.55;text-decoration:none;pointer-events:auto}#vachacast-credit a:hover,#vachacast-credit a:focus-visible{opacity:1;text-decoration:underline}@media(max-height:500px){#vachacast-credit{bottom:0;font-size:9px;line-height:8px}}";
fn with_credit(mut html: String) -> String {
    if !html.contains("id=\"vachacast-credit\"") {
        let at = html
            .to_ascii_lowercase()
            .rfind("</body>")
            .unwrap_or(html.len());
        html.insert_str(at, CREDIT);
    }
    html
}

pub async fn serve(State(app): State<App>, request: Request) -> Response {
    if !allowed(request.uri().path()) {
        return StatusCode::NOT_FOUND.into_response();
    }
    let path = request.uri().path();
    if path == "/vachacast-credit.css" {
        return (
            [
                (header::CONTENT_TYPE, "text/css; charset=utf-8"),
                (header::CACHE_CONTROL, "no-store"),
            ],
            CREDIT_CSS,
        )
            .into_response();
    }
    if matches!(path, "/" | "/index.html")
        && matches!(
            *request.method(),
            axum::http::Method::GET | axum::http::Method::HEAD
        )
    {
        use tokio::io::AsyncReadExt;
        if let Ok(file) = tokio::fs::File::open(app.config.site.join("index.html")).await {
            let mut bytes = Vec::new();
            if file
                .take(2 * 1024 * 1024 + 1)
                .read_to_end(&mut bytes)
                .await
                .is_ok()
                && bytes.len() <= 2 * 1024 * 1024
                && let Ok(html) = String::from_utf8(bytes)
            {
                let html = with_credit(html);
                let length = html.len();
                let mut response = if request.method() == axum::http::Method::HEAD {
                    String::new().into_response()
                } else {
                    html.into_response()
                };
                response.headers_mut().insert(
                    header::CONTENT_TYPE,
                    HeaderValue::from_static("text/html; charset=utf-8"),
                );
                response
                    .headers_mut()
                    .insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
                response.headers_mut().insert(
                    header::CONTENT_LENGTH,
                    HeaderValue::from_str(&length.to_string()).unwrap(),
                );
                return response;
            }
        }
    }
    match ServeDir::new(&app.config.site).oneshot(request).await {
        Ok(response) => response.into_response(),
        Err(error) => match error {},
    }
}

#[cfg(test)]
mod tests {
    use super::{allowed, with_credit};
    #[test]
    fn credit_is_inserted_once_before_the_closing_body() {
        let html = with_credit("<HTML><BODY>Station</BODY></HTML>".into());
        assert!(html.contains("Работает на VachaCast"));
        assert!(html.find("vachacast-credit").unwrap() < html.find("</BODY>").unwrap());
        assert_eq!(with_credit(html.clone()), html);
    }
    #[test]
    fn private_paths_are_blocked_after_url_decoding() {
        for path in [
            "/.env",
            "/%2eenv",
            "/nested/%2Eenv",
            "/.git/config",
            "/station.sqlite3",
            "/station.sqlite3-wal",
            "/backup.sql",
            "/backup.tar.gz",
            "/PRIVATE/secret.txt",
            "/nested%2f.env",
            "/nested%5c.env",
            "/bad%zz",
            "/bad%",
        ] {
            assert!(!allowed(path), "{path}");
        }
        for path in [
            "/",
            "/index.html",
            "/js/stream-playback.js",
            "/logo.webp",
            "/manifest.webmanifest",
            "/.well-known/security.txt",
        ] {
            assert!(allowed(path), "{path}");
        }
    }
}
