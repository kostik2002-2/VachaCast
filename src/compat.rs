//! Legacy inputs are accepted here; new installations use VachaCast names.
use anyhow::{Result, ensure};
use axum::http::{HeaderMap, HeaderValue};
use std::{
    env::VarError,
    path::{Path, PathBuf},
};

fn env_with(
    suffix: &str,
    lookup: impl Fn(&str) -> std::result::Result<String, VarError>,
) -> std::result::Result<String, VarError> {
    match lookup(&format!("VACHACAST_{suffix}")) {
        Err(VarError::NotPresent) => lookup(&format!("POMEXA_{suffix}")),
        value => value,
    }
}
pub fn env(suffix: &str) -> std::result::Result<String, VarError> {
    env_with(suffix, |key| std::env::var(key))
}
pub fn header<'a>(headers: &'a HeaderMap, suffix: &str) -> Option<&'a HeaderValue> {
    headers
        .get(format!("x-vachacast-{suffix}"))
        .or_else(|| headers.get(format!("x-pomexa-{suffix}")))
}
pub fn database_path(root: &Path) -> Result<PathBuf> {
    let current = root.join("vachacast.sqlite3");
    let legacy = root.join("pomexa.sqlite3");
    let exists = |path: &Path| -> Result<bool> {
        match std::fs::symlink_metadata(path) {
            Ok(_) => Ok(true),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
            Err(e) => Err(e.into()),
        }
    };
    let current_exists = exists(&current)?;
    let legacy_exists = exists(&legacy)?;
    ensure!(
        !(current_exists && legacy_exists),
        "Both database filenames exist; resolve the conflict using verified backups before starting"
    );
    let selected = if legacy_exists { legacy } else { current };
    if !exists(&selected)? {
        // A detached WAL/journal must never be paired with a newly created empty DB.
        for base in ["vachacast.sqlite3", "pomexa.sqlite3"] {
            for suffix in ["-wal", "-shm", "-journal"] {
                ensure!(
                    !exists(&root.join(format!("{base}{suffix}")))?,
                    "Database sidecar exists without its main file; restore the complete database first"
                );
            }
        }
    }
    Ok(selected)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn new_environment_wins_and_legacy_is_fallback() {
        let old_only = |key: &str| {
            if key == "POMEXA_DATA" {
                Ok("old".into())
            } else {
                Err(VarError::NotPresent)
            }
        };
        assert_eq!(env_with("DATA", old_only).unwrap(), "old");
        assert_eq!(env_with("DATA", |_| Ok("new".into())).unwrap(), "new");
        assert_eq!(
            env_with("DATA", |key| Ok(if key.starts_with("VACHACAST_") {
                ""
            } else {
                "old"
            }
            .into()))
            .unwrap(),
            ""
        );
        assert!(matches!(
            env_with("DATA", |_| Err(VarError::NotUnicode(
                std::ffi::OsString::new()
            ))),
            Err(VarError::NotUnicode(_))
        ));
    }
    #[test]
    fn new_headers_take_precedence_including_invalid_values() {
        for suffix in ["csrf", "metadata", "filename", "revision"] {
            let mut h = HeaderMap::new();
            h.insert(
                axum::http::HeaderName::from_bytes(format!("x-pomexa-{suffix}").as_bytes())
                    .unwrap(),
                HeaderValue::from_static("legacy"),
            );
            assert_eq!(header(&h, suffix).unwrap(), "legacy");
            h.insert(
                axum::http::HeaderName::from_bytes(format!("x-vachacast-{suffix}").as_bytes())
                    .unwrap(),
                HeaderValue::from_static(""),
            );
            assert_eq!(header(&h, suffix).unwrap(), "");
        }
    }
    #[test]
    fn existing_legacy_database_keeps_identity_backup_and_filename() {
        let root =
            std::env::temp_dir().join(format!("vachacast-legacy-db-{}", rand::random::<u64>()));
        std::fs::create_dir_all(&root).unwrap();
        let legacy = root.join("pomexa.sqlite3");
        drop(rusqlite::Connection::open(&legacy).unwrap());
        let db = crate::db::Db::open(&root).unwrap();
        assert_eq!(db.database_path, legacy);
        let mut identity = db.radio_settings().unwrap();
        identity.name = "Existing station".into();
        db.save_radio_settings(identity).unwrap();
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = crate::db::Db::open(&root).unwrap();
        assert_eq!(db.radio_settings().unwrap().name, "Existing station");
        assert!(!root.join("vachacast.sqlite3").exists());
        drop(db);
        let backup = rusqlite::Connection::open(root.join("backup.sqlite3")).unwrap();
        assert_eq!(
            backup
                .query_row("PRAGMA integrity_check", [], |r| r.get::<_, String>(0))
                .unwrap(),
            "ok"
        );
        drop(backup);
        std::fs::write(root.join("vachacast.sqlite3"), []).unwrap();
        assert!(database_path(&root).is_err());
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn fresh_database_uses_new_name_and_orphan_sidecars_block_creation() {
        let root =
            std::env::temp_dir().join(format!("vachacast-fresh-db-{}", rand::random::<u64>()));
        std::fs::create_dir_all(&root).unwrap();
        assert_eq!(
            database_path(&root).unwrap(),
            root.join("vachacast.sqlite3")
        );
        for base in ["vachacast.sqlite3", "pomexa.sqlite3"] {
            let wal = root.join(format!("{base}-wal"));
            std::fs::write(&wal, []).unwrap();
            assert!(database_path(&root).is_err());
            std::fs::remove_file(wal).unwrap();
        }
        let db = crate::db::Db::open(&root).unwrap();
        assert!(root.join("vachacast.sqlite3").exists());
        assert!(!root.join("pomexa.sqlite3").exists());
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
}
