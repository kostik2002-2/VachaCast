//! Runtime names shared by the engine and admin API.
use anyhow::{Result, ensure};
use axum::http::{HeaderMap, HeaderValue};
use std::{
    env::VarError,
    path::{Path, PathBuf},
};

pub fn env(suffix: &str) -> std::result::Result<String, VarError> {
    std::env::var(format!("VACHACAST_{suffix}"))
}
pub fn header<'a>(headers: &'a HeaderMap, suffix: &str) -> Option<&'a HeaderValue> {
    headers.get(format!("x-vachacast-{suffix}"))
}
pub fn database_path(root: &Path) -> Result<PathBuf> {
    let current = root.join("vachacast.sqlite3");
    if !current.try_exists()? {
        for suffix in ["-wal", "-shm", "-journal"] {
            ensure!(
                !root
                    .join(format!("vachacast.sqlite3{suffix}"))
                    .try_exists()?,
                "Restore the complete database before starting"
            );
        }
        if root.try_exists()? {
            for entry in std::fs::read_dir(root)? {
                let name = entry?.file_name();
                let name = name.to_string_lossy();
                ensure!(
                    !name.ends_with(".sqlite3") || name == "install-baseline.sqlite3",
                    "Unexpected SQLite database. Check the data directory before starting"
                );
            }
        }
    }
    Ok(current)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn database_backup_preserves_identity() {
        let root = std::env::temp_dir().join(format!("vachacast-backup-{}", rand::random::<u64>()));
        std::fs::create_dir_all(&root).unwrap();
        let db = crate::db::Db::open(&root).unwrap();
        let mut identity = db.radio_settings().unwrap();
        identity.name = "Existing station".into();
        db.save_radio_settings(identity).unwrap();
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = crate::db::Db::open(&root).unwrap();
        assert_eq!(db.radio_settings().unwrap().name, "Existing station");
        drop(db);
        std::fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn fresh_database_uses_new_name_and_orphan_sidecars_block_creation() {
        let root = std::env::temp_dir().join(format!("vachacast-fresh-{}", rand::random::<u64>()));
        std::fs::create_dir_all(&root).unwrap();
        let wal = root.join("vachacast.sqlite3-wal");
        std::fs::write(&wal, []).unwrap();
        assert!(database_path(&root).is_err());
        std::fs::remove_file(wal).unwrap();
        assert_eq!(
            database_path(&root).unwrap(),
            root.join("vachacast.sqlite3")
        );
        std::fs::remove_dir_all(root).unwrap();
    }
}
