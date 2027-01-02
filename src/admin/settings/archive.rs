//! A bounded-memory USTAR download. Pin media only while the library gate is held.
use super::*;
use std::{fs, path::Path};
use tokio::io::{AsyncReadExt, DuplexStream};
use tokio_util::io::ReaderStream;

const RESTORE: &[u8] = include_bytes!("../../../tools/restore.py");
const GUIDE: &str = "ВОССТАНОВЛЕНИЕ.txt";

#[derive(Deserialize)]
pub(super) struct Ticket {
    csrf: String,
}

pub(super) async fn restore_tool(State(app): State<App>, headers: HeaderMap) -> Response {
    if let Some(r) = library::guard(&app, &headers, false) {
        return r;
    }
    (
        [
            (header::CONTENT_TYPE, "application/octet-stream"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=restore.py",
            ),
            (header::CACHE_CONTROL, "no-store"),
        ],
        RESTORE,
    )
        .into_response()
}

struct Entry {
    name: String,
    size: u64,
}
struct Snapshot {
    dir: BackupDirectory,
    entries: Vec<Entry>,
    created: String,
    _permit: tokio::sync::OwnedSemaphorePermit,
}

impl Snapshot {
    // Capture only the immutable runtime of the standard Debian amd64 image.
    // Never mount the Docker socket or archive the host environment.
    fn runtime(&mut self) -> Result<()> {
        let root = self.dir.0.join("runtime");
        fs::create_dir(&root)?;
        let engine = root.join("vachacast-engine");
        fs::copy("/proc/self/exe", &engine)?;
        self.add(&engine)?;
        let image = root.join("system.tar");
        let archive = fs::File::create(&image)?;
        let status = std::process::Command::new("/usr/bin/tar")
            .current_dir("/")
            .env_clear()
            .args(["--create", "--file=-", "--numeric-owner", "--format=gnu"])
            .args([
                "bin",
                "lib",
                "lib64",
                "usr/lib64",
                "usr/lib/x86_64-linux-gnu",
                "usr/bin/ffmpeg",
                "usr/bin/ffprobe",
                "usr/bin/tini",
                "usr/bin/icecast2",
                "usr/bin/curl",
                "usr/bin/timeout",
                "usr/bin/sh",
                "usr/bin/dash",
                "usr/bin/tar",
                "usr/bin/env",
                "usr/share/icecast2",
                // Debian serves these assets through symlinks. Never include icecast.xml.
                "etc/icecast2/web",
                "etc/icecast2/admin",
                "usr/share/doc/vachacast-engine",
                "etc/ssl/certs/ca-certificates.crt",
                "etc/nsswitch.conf",
                "etc/ld.so.cache",
                // The Debian FFmpeg dependency chain resolves these through /etc.
                "etc/alternatives/libblas.so.3-x86_64-linux-gnu",
                "etc/alternatives/liblapack.so.3-x86_64-linux-gnu",
                "etc/passwd",
                "etc/group",
            ])
            .stdout(archive)
            .stdin(std::process::Stdio::null())
            .status()?;
        ensure!(status.success(), "Incomplete runtime snapshot");
        self.add(&image)?;
        for (name, bytes) in [
            (
                "agent.py",
                include_bytes!("../../../updater/agent.py").as_slice(),
            ),
            (
                "install.py",
                include_bytes!("../../../updater/install.py").as_slice(),
            ),
            (
                "release-public.pem",
                include_bytes!("../../../updater/release-public.pem").as_slice(),
            ),
        ] {
            let path = root.join(name);
            fs::write(&path, bytes)?;
            self.add(&path)?;
        }
        Ok(())
    }

    fn add(&mut self, path: &Path) -> Result<()> {
        let name = path
            .strip_prefix(&self.dir.0)?
            .to_str()
            .ok_or_else(|| anyhow::anyhow!("Invalid filename"))?
            .to_owned();
        let size = path.metadata()?.len();
        header_for(&name, size)?;
        self.entries.push(Entry { name, size });
        Ok(())
    }
    fn collect(&mut self, base: &Path, rel: &Path, site: bool) -> Result<()> {
        let src = base.join(rel);
        let info = src.symlink_metadata()?;
        ensure!(!info.is_symlink(), "Unexpected link");
        let dest = if site {
            self.dir.0.join("site").join(rel)
        } else {
            self.dir.0.join(rel)
        };
        if info.is_dir() {
            fs::create_dir_all(dest)?;
            for item in fs::read_dir(src)? {
                let next = rel.join(item?.file_name());
                let name = next
                    .to_str()
                    .ok_or_else(|| anyhow::anyhow!("Invalid filename"))?;
                if site && !crate::site::allowed(&name.replace('%', "%25")) {
                    continue;
                }
                if !site
                    && next
                        .file_name()
                        .unwrap()
                        .as_encoded_bytes()
                        .starts_with(b".")
                {
                    continue;
                }
                self.collect(base, &next, site)?;
            }
        } else {
            ensure!(info.is_file(), "Unexpected device");
            if site {
                fs::copy(src, &dest)?;
            } else {
                fs::hard_link(src, &dest)?;
            }
            self.add(&dest)?;
        }
        Ok(())
    }
    fn prepare(app: App, permit: tokio::sync::OwnedSemaphorePermit) -> Result<Self> {
        use std::os::unix::fs::DirBuilderExt;
        let root = &app.db.root;
        let dir = root.join(".station-export");
        // A killed process may leave a snapshot. The single export permit excludes live readers.
        if dir.try_exists()? {
            fs::remove_dir_all(&dir)?;
        }
        fs::DirBuilder::new().mode(0o700).create(&dir)?;
        let (created, local): (String,String) = rusqlite::Connection::open_in_memory()?.query_row(
            "SELECT strftime('%Y-%m-%dT%H:%M:%SZ','now'), strftime('%d.%m.%Y в %H:%M:%S','now','+3 hours')",
            [], |r| Ok((r.get(0)?,r.get(1)?)))?;
        let mut snap = Self {
            created,
            dir: BackupDirectory(dir.clone()),
            entries: vec![],
            _permit: permit,
        };
        // Put both helpers before the media so sequential readers can stop early.
        let guide = format!(
            include_str!("../../../tools/restore-guide.txt"),
            version = env!("CARGO_PKG_VERSION"),
            created = local
        );
        for (name, bytes) in [(GUIDE, guide.as_bytes()), ("restore.py", RESTORE)] {
            let path = dir.join(name);
            fs::write(&path, bytes)?;
            snap.add(&path)?;
        }
        snap.runtime()?;
        let db = dir.join("vachacast.sqlite3");
        {
            let _gate = app.library_gate.blocking_lock();
            app.db.backup(&db)?;
            snap.add(&db)?;
            for folder in ["library", "covers", "trash", "rao", "extensions"] {
                if root.join(folder).try_exists()? {
                    snap.collect(root, Path::new(folder), false)?;
                }
            }
        }
        if app.config.site.try_exists()? {
            let site = &app.config.site;
            ensure!(site.is_dir() && !site.is_symlink(), "Invalid site");
            fs::create_dir(dir.join("site"))?;
            for item in fs::read_dir(site)? {
                let name = item?.file_name();
                if crate::site::allowed(&name.to_string_lossy().replace('%', "%25")) {
                    snap.collect(site, Path::new(&name), true)?;
                }
            }
        }
        Ok(snap)
    }

    fn manifest(&self, hashes: &[String]) -> Result<Vec<u8>> {
        Ok(serde_json::to_vec(
            &json!({"version":env!("CARGO_PKG_VERSION"),"format":2,"created_at":self.created,"sha256":hashes}),
        )?)
    }
    fn length(&self) -> Result<u64> {
        let m = self.manifest(&vec!["0".repeat(64); self.entries.len()])?;
        Ok(self
            .entries
            .iter()
            .map(|e| 512 + e.size.next_multiple_of(512))
            .sum::<u64>()
            + 512
            + (m.len() as u64).next_multiple_of(512)
            + 1024)
    }
    async fn stream(self, mut out: DuplexStream) -> Result<()> {
        let mut buf = vec![0; 128 * 1024];
        let mut hashes = Vec::new();
        for entry in &self.entries {
            let mut file = tokio::fs::File::open(self.dir.0.join(&entry.name)).await?;
            out.write_all(&header_for(&entry.name, entry.size)?).await?;
            let mut left = entry.size;
            let mut hash = Sha256::new();
            hash.update(entry.name.as_bytes());
            hash.update([0]);
            while left > 0 {
                let n = left.min(buf.len() as u64) as usize;
                file.read_exact(&mut buf[..n]).await?;
                hash.update(&buf[..n]);
                out.write_all(&buf[..n]).await?;
                left -= n as u64;
            }
            hashes.push(format!("{:x}", hash.finalize()));
            out.write_all(&[0; 512][..entry.size.wrapping_neg() as usize % 512])
                .await?;
        }
        let m = self.manifest(&hashes)?;
        out.write_all(&header_for("VachaCast.json", m.len() as u64)?)
            .await?;
        out.write_all(&m).await?;
        out.write_all(&[0; 1536][..1024 + m.len().wrapping_neg() % 512])
            .await?;
        Ok(())
    }
}

// USTAR regular files only. Reject unrepresentable names and sizes before sending HTTP 200.
fn header_for(name: &str, size: u64) -> Result<[u8; 512]> {
    ensure!(
        size < 1 << 33 && !name.contains('\\') && !name.chars().any(char::is_control),
        "Unsupported archive entry"
    );
    let (prefix, leaf) = if name.len() <= 100 {
        ("", name)
    } else {
        name.rsplit_once('/')
            .ok_or_else(|| anyhow::anyhow!("Long filename"))?
    };
    ensure!(prefix.len() <= 155 && leaf.len() <= 100, "Long filename");
    let mut h = [0; 512];
    h[..leaf.len()].copy_from_slice(leaf.as_bytes());
    h[345..345 + prefix.len()].copy_from_slice(prefix.as_bytes());
    h[100..107].copy_from_slice(b"0000600");
    h[108..115].fill(b'0');
    h[116..123].fill(b'0');
    h[124..135].copy_from_slice(format!("{size:011o}").as_bytes());
    h[136..147].fill(b'0');
    h[148..156].fill(b' ');
    h[156] = b'0';
    h[257..265].copy_from_slice(b"ustar\x0000");
    let checksum: u32 = h.iter().map(|&v| u32::from(v)).sum();
    h[148..155].copy_from_slice(format!("{checksum:06o}\0").as_bytes());
    Ok(h)
}

pub(super) async fn download(
    State(app): State<App>,
    mut headers: HeaderMap,
    axum::Form(ticket): axum::Form<Ticket>,
) -> Response {
    let Ok(value) = HeaderValue::from_str(&ticket.csrf) else {
        return unauthorized();
    };
    headers.insert("x-vachacast-csrf", value);
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    let Ok(permit) = app.admin.backup_slot.clone().try_acquire_owned() else {
        return (
            StatusCode::CONFLICT,
            "Копия уже создаётся. Вернитесь в настройки.",
        )
            .into_response();
    };
    let owner = app.clone();
    let result = tokio::task::spawn_blocking(move || Snapshot::prepare(owner, permit)).await;
    if app.admin.csrf(&headers).is_none() {
        return unauthorized();
    }
    let snap = match result {
        Ok(Ok(s)) => s,
        other => {
            if let Ok(Err(e)) = other {
                tracing::warn!(event="archive_failed",error=%e);
            }
            return (
                StatusCode::SERVICE_UNAVAILABLE,
                "Не удалось подготовить архив. Проверьте место на диске и файлы станции.",
            )
                .into_response();
        }
    };
    let Ok(length) = snap.length() else {
        return StatusCode::INTERNAL_SERVER_ERROR.into_response();
    };
    let (reader, writer) = tokio::io::duplex(256 * 1024);
    tokio::spawn(async move {
        if let Err(e) = snap.stream(writer).await {
            tracing::warn!(event="archive_interrupted",error=%e);
        }
    });
    (
        [
            (header::CONTENT_TYPE, "application/x-tar"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=VachaCast.tar",
            ),
            (header::CONTENT_LENGTH, &length.to_string()),
            (header::CACHE_CONTROL, "no-store"),
        ],
        axum::body::Body::from_stream(ReaderStream::with_capacity(reader, 128 * 1024)),
    )
        .into_response()
}
