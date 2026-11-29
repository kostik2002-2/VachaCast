//! Prevent accidental publication of configuration, database and rollback files
//! placed inside the owner-supplied static site. This is not a filesystem sandbox.
use crate::*;
use axum::extract::Request;
use tower::ServiceExt;

fn allowed(path: &str) -> bool {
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
pub async fn serve(State(app): State<App>, request: Request) -> Response {
    if !allowed(request.uri().path()) {
        return StatusCode::NOT_FOUND.into_response();
    }
    match ServeDir::new(&app.config.site).oneshot(request).await {
        Ok(response) => response.into_response(),
        Err(error) => match error {},
    }
}

#[cfg(test)]
mod tests {
    use super::allowed;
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
