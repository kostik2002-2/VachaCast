//! Persist the first successful HTTP activation of each installed engine version.
use anyhow::Result;
use serde::{Deserialize, Serialize};
use std::{io::Write, path::Path};

#[derive(Deserialize, Serialize)]
struct Receipt {
    version: String,
    installed_at: f64,
}

pub fn date(root: &Path, version: &str) -> Option<f64> {
    let path = root.join("engine-install.json");
    let info = std::fs::symlink_metadata(&path).ok()?;
    if !info.is_file() || info.len() > 1024 {
        return None;
    }
    let receipt: Receipt = serde_json::from_slice(&std::fs::read(path).ok()?).ok()?;
    (receipt.version == version && receipt.installed_at.is_finite() && receipt.installed_at > 0.)
        .then_some(receipt.installed_at)
}

pub fn record(root: &Path, version: &str, at: f64) -> Result<f64> {
    if let Some(at) = date(root, version) {
        return Ok(at);
    }
    let temporary = root.join(format!(".engine-install-{:016x}", rand::random::<u64>()));
    let result = (|| -> Result<()> {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&temporary)?;
        file.write_all(&serde_json::to_vec(&Receipt {
            version: version.into(),
            installed_at: at,
        })?)?;
        file.sync_all()?;
        std::fs::rename(&temporary, root.join("engine-install.json"))?;
        Ok(())
    })();
    let _ = std::fs::remove_file(temporary);
    result?;
    Ok(at)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn restart_preserves_install_date_and_version_change_replaces_it() {
        let root =
            std::env::temp_dir().join(format!("vachacast-install-{:016x}", rand::random::<u64>()));
        std::fs::create_dir(&root).unwrap();
        assert_eq!(date(&root, "0.6.2"), None);
        assert_eq!(record(&root, "0.6.2", 100.).unwrap(), 100.);
        assert_eq!(record(&root, "0.6.2", 200.).unwrap(), 100.);
        assert_eq!(record(&root, "0.6.3", 300.).unwrap(), 300.);
        assert_eq!(date(&root, "0.6.2"), None);
        assert_eq!(date(&root, "0.6.3"), Some(300.));
        std::fs::write(root.join("engine-install.json"), b"corrupt").unwrap();
        assert_eq!(date(&root, "0.6.3"), None);
        assert_eq!(record(&root, "0.6.3", 400.).unwrap(), 400.);
        assert_eq!(std::fs::read_dir(&root).unwrap().count(), 1);
        std::fs::remove_dir_all(root).unwrap();
    }
}
