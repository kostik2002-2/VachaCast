"""Build a local Windows installer candidate; does not publish a GitHub release."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True, help="Verified Linux x86-64 musl release binary")
    parser.add_argument("--licenses", type=Path, required=True, help="Collected Rust dependency license directory")
    parser.add_argument("--skip-exe", action="store_true")
    args = parser.parse_args()
    binary = args.binary.resolve()
    head = binary.read_bytes()[:20]
    if head[:5] != b"\x7fELF\x02" or head[18:20] != b"\x3e\x00":
        parser.error("Expected a Linux x86-64 ELF binary")
    if not args.licenses.is_dir() or not any(args.licenses.rglob("*")):
        parser.error("Rust dependency licenses are required")
    out = ROOT / "artifacts/VachaCast-Setup"
    out.mkdir(parents=True, exist_ok=True)
    brand = out / "brand"
    brand.mkdir(exist_ok=True)
    for name, size in [("vachacast-logo.png", (432, 144)), ("vachacast-icon.png", (256, 256))]:
        with Image.open(ROOT / "admin/brand" / name) as source:
            image = source.convert("RGBA")
            image.thumbnail(size, Image.Resampling.LANCZOS)
            image.save(brand / name)
    with Image.open(ROOT / "admin/brand/vachacast-icon.png") as source:
        source.save(brand / "vachacast.ico", format="ICO",
                    sizes=[(16,16), (24,24), (32,32), (48,48), (64,64), (128,128), (256,256)])
    payload = out / "payload"
    if payload.exists():
        shutil.rmtree(payload)  # build output only; never an installation
    payload.mkdir()
    files = ["Dockerfile.runtime", "LICENSE", "NOTICE", "admin/vendor/bootstrap.LICENSE",
             "admin/vendor/bootstrap-icons.LICENSE", "admin/vendor/hls.LICENSE",
             "installer/starter-site/index.html", "installer/starter-site/player.js", "installer/starter-site/style.css",\
              "installer/starter-site/cover.svg", "updater/agent.py", "updater/install.py", "updater/release-public.pem"]
    for name in files:
        dest = payload / (name.removeprefix("installer/") if name.startswith("installer/starter-site/") else name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    shutil.copy2(brand / "vachacast-icon.png", payload / "starter-site/vachacast-icon.png")
    (payload / "starter-site/vendor").mkdir()
    shutil.copy2(ROOT / "admin/vendor/hls-1.6.19.min.js", payload / "starter-site/vendor/hls.min.js")
    shutil.copy2(ROOT / "admin/vendor/hls.LICENSE", payload / "starter-site/vendor/hls.LICENSE")
    with (payload / "Dockerfile.runtime").open("a", encoding="utf-8") as dockerfile:
        dockerfile.write("\nCOPY licenses/ /usr/share/doc/vachacast-engine/dependencies/\n")
    (payload / "artifacts").mkdir()
    shutil.copy2(binary, payload / "artifacts/vachacast-engine")
    shutil.copytree(args.licenses, payload / "licenses")
    archive = out / "runtime.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for p in sorted(payload.rglob("*")):
            if not p.is_file():
                continue
            info = tar.gettarinfo(str(p), p.relative_to(payload).as_posix())
            info.mode = 0o755 if info.name == "artifacts/vachacast-engine" else 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            with p.open("rb") as f:
                tar.addfile(info, f)
    release = {"installer_version": "0.4.4", "engine_version": "0.8.24", "target": "x86_64-linux-musl",
               "runtime_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
               "engine_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
               "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
               "published": False,
               "installer_source_sha256": {name: hashlib.sha256((ROOT / "installer" / name).read_bytes()).hexdigest()
                                            for name in ["wizard.py", "simple_wizard.py", "branding.py", "setup_helpers.py", "remote_agent.py", "site_support.py", "build.py"]}}
    (out / "release.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    license_dir = out / "installer-licenses"
    license_dir.mkdir(exist_ok=True)
    versions = {}
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        python_license = Path(sys.base_prefix) / "LICENSE"
    if not python_license.is_file():
        raise RuntimeError("Python redistribution license is required")
    (license_dir / "python").mkdir(exist_ok=True)
    shutil.copy2(python_license, license_dir / "python" / python_license.name)
    import tkinter
    tcl_root = Path(tkinter.Tcl().eval("info library")).parent
    for family in ["tcl", "tk"]:
        for source in tcl_root.glob(family + "*/license.terms"):
            dest = license_dir / source.parent.name
            dest.mkdir(exist_ok=True)
            shutil.copy2(source, dest / source.name)
    for name in ["paramiko", "cryptography", "bcrypt", "PyNaCl", "cffi", "pycparser", "pyinstaller", "ttkbootstrap", "Pillow"]:
        dist = metadata.distribution(name)
        versions[name] = dist.version
        for item in dist.files or []:
            if "license" in str(item).lower() or "copying" in str(item).lower():
                src = Path(dist.locate_file(item))
                if src.is_file():
                    relative = Path(str(item))
                    if relative.is_absolute() or ".." in relative.parts:
                        raise RuntimeError("Unsafe dependency license path")
                    dest = license_dir / name / relative
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    shutil.copy2(src, dest)
    (license_dir / "versions.json").write_text(json.dumps(versions, indent=2) + "\n")
    if not args.skip_exe:
        command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
                   "--name", "VachaCast-Setup", "--distpath", str(out), "--workpath", str(out / "build"),
                   "--specpath", str(out), "--paths", str(ROOT / "installer"),\
                   "--icon", str(brand / "vachacast.ico"), "--collect-data", "ttkbootstrap"]
        for src, target in [(out / "runtime.tar.gz", "."), (out / "release.json", "."),
                            (ROOT / "installer/setup_helpers.py", "."), (ROOT / "installer/remote_agent.py", "."), (ROOT / "installer/site_support.py", "."), (license_dir, "installer-licenses"), (brand, "brand")]:
            command += ["--add-data", str(src) + (";" if sys.platform == "win32" else ":") + target]
        command.append(str(ROOT / "installer/wizard.py"))
        subprocess.run(command, check=True, cwd=ROOT)
        exe = out / "VachaCast-Setup.exe"
        if exe.exists():
            (out / "SHA256SUMS.txt").write_text(hashlib.sha256(exe.read_bytes()).hexdigest() +
                                               "  VachaCast-Setup.exe\n")
    print(json.dumps(release))
if __name__ == "__main__":
    main()
