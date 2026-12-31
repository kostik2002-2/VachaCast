//! Only signed, release-pinned packages can run. No executable paths from requests.
use super::*;
use serde_json::Value;
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::os::unix::{
    fs::{DirBuilderExt, OpenOptionsExt},
    io::AsRawFd,
};
use std::path::Path;
use std::process::{Command, Stdio};

#[derive(Clone, Copy)]
pub(super) enum Package {
    Reports,
    Tags,
}
impl Package {
    fn digest(self) -> &'static str {
        match self {
            Self::Reports => "5815626971b224d530404a623da4cc05814c0c7841eb044fa90b120fa095fc45",
            Self::Tags => "21085c84a1566d0cf0c380e49b0d99ffc612d3d59eec77c942a72d1d6c1517ba",
        }
    }
    fn path(self, root: &Path) -> PathBuf {
        root.join("extensions").join(self.digest())
    }
    fn verified(self, root: &Path) -> Result<File> {
        let path = self.path(root);
        let info = path.symlink_metadata()?;
        ensure!(
            info.is_file() && info.len() <= 8 * 1024 * 1024,
            "Invalid extension"
        );
        let mut file = File::open(path)?;
        let mut hash = Sha256::new();
        std::io::copy(&mut file, &mut hash)?;
        ensure!(
            format!("{:x}", hash.finalize()) == self.digest(),
            "Invalid extension checksum"
        );
        Ok(file)
    }
    pub(super) fn prune(self, root: &Path) -> Result<()> {
        if !self.ready(root) {
            return Ok(());
        }
        let previous = match self {
            Self::Reports => "f80019825a04bb2cab6323f78ee9a98c8cdb288ac3698d43e2195fb81b9dbaac",
            Self::Tags => "72364a1a85889358241c7039ef92c81a0d312b1c9c4f803c6b949693dca25c26",
        };
        let path = root.join("extensions").join(previous);
        if path.try_exists()?
            && path.symlink_metadata()?.is_file()
            && path.metadata()?.modified()?.elapsed().unwrap_or_default()
                > Duration::from_secs(604800)
        {
            self.verified(root)?;
            fs::remove_file(path)?;
        }
        Ok(())
    }
    pub(super) fn ready(self, root: &Path) -> bool {
        self.path(root).is_file()
    }
    pub(super) fn install(self, root: &Path) -> Result<()> {
        if self.verified(root).is_ok() {
            return Ok(());
        }
        let dir = root.join("extensions");
        fs::DirBuilder::new()
            .mode(0o700)
            .recursive(true)
            .create(&dir)?;
        ensure!(
            dir.symlink_metadata()?.is_dir(),
            "Invalid installation directory"
        );
        let work = dir.join(token());
        fs::DirBuilder::new().mode(0o700).create(&work)?;
        let _guard = Staging(work.clone());
        let url = format!(
            "https://api.cinemaprompt.ru/v1/module?file={}",
            self.digest()
        );
        let raw = super::autofill::fetch(&url, None, 8 * 1024 * 1024)?;
        ensure!(raw.len() > 64, "Incomplete package");
        let (body, sig) = raw.split_at(raw.len() - 64);
        ensure!(
            format!("{:x}", Sha256::digest(body)) == self.digest(),
            "Wrong package"
        );
        let binary = work.join("extension");
        let mut f = OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o500)
            .open(&binary)?;
        f.write_all(body)?;
        f.sync_all()?;
        drop(f);
        fs::write(work.join("signature"), sig)?;
        fs::write(
            work.join("public.pem"),
            include_bytes!("../../updater/release-public.pem"),
        )?;
        let check = Command::new("openssl")
            .current_dir(&work)
            .args([
                "pkeyutl",
                "-verify",
                "-pubin",
                "-inkey",
                "public.pem",
                "-rawin",
                "-in",
                "extension",
                "-sigfile",
                "signature",
            ])
            .output()?;
        ensure!(check.status.success(), "Invalid package signature");
        fs::rename(binary, self.path(root))?;
        Ok(())
    }
    pub(super) fn invoke(self, root: &Path, request: &Value, input: Option<File>) -> Result<Value> {
        let file = self.verified(root)?;
        let mut cmd = Command::new("/usr/bin/timeout");
        let seconds = match self {
            Self::Tags => "210",
            Self::Reports => "120",
        };
        cmd.args(["--kill-after=3", seconds]).arg(format!(
            "/proc/{}/fd/{}",
            std::process::id(),
            file.as_raw_fd()
        ));
        cmd.env_clear()
            .env("PATH", "/usr/local/bin:/usr/bin:/bin")
            .env("LANG", "C.UTF-8");
        let mut guard = None;
        match self {
            Self::Tags => {
                let work = root.join("extensions").join(token());
                fs::DirBuilder::new().mode(0o700).create(&work)?;
                guard = Some(Staging(work.clone()));
                let path = work.join("request");
                fs::write(&path, serde_json::to_vec(request)?)?;
                cmd.arg(path)
                    .stdin(input.map(Stdio::from).unwrap_or_else(Stdio::null));
            }
            Self::Reports => {
                cmd.stdin(Stdio::piped());
            }
        }
        let mut child = cmd.stdout(Stdio::piped()).stderr(Stdio::null()).spawn()?;
        if let Some(mut stdin) = child.stdin.take() {
            let _ = serde_json::to_writer(&mut stdin, request);
        }
        let output = child.wait_with_output()?;
        drop(guard);
        ensure!(
            output.status.success() && output.stdout.len() <= 4 * 1024 * 1024,
            "Extension unavailable"
        );
        Ok(serde_json::from_slice(&output.stdout)?)
    }
}
