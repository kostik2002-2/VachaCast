"""Prepare GitHub release assets locally; no network or publication."""
import hashlib,json,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def main():
    folder=ROOT/"artifacts/VachaCast-Setup"
    exe=folder/"VachaCast-Setup.exe"
    assert exe.is_file()
    version=json.loads((folder/"release.json").read_text())["installer_version"]
    archive=ROOT/("artifacts/VachaCast-Setup-"+version+"-windows-x64.zip")
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as zip:
        zip.write(exe,"VachaCast-Setup.exe")
        zip.write(folder/"SHA256SUMS.txt","SHA256SUMS.txt")
        zip.write(folder/"release.json","release.json")
        zip.write(ROOT/"docs/INSTALLER.md","README.md")
        zip.write(ROOT/"docs/INSTALLER-DESIGN-0.4.0.md","INSTALLER-DESIGN-0.4.0.md")
        zip.write(ROOT/"docs/INSTALLER-NAVIGATION-0.4.1.md","INSTALLER-NAVIGATION-0.4.1.md")
        zip.write(ROOT/"LICENSE","LICENSE")
        zip.write(ROOT/"NOTICE","NOTICE")
        zip.write(ROOT/"docs/BACKUP.md","BACKUP.md")
        for base, prefix in [(folder/"installer-licenses","installer-licenses"), (folder/"payload/licenses","rust-licenses")]:
            for file in sorted(base.rglob("*")):
                if file.is_file():zip.write(file,prefix+"/"+file.relative_to(base).as_posix())
    with zipfile.ZipFile(archive) as zip:
        assert zip.testzip() is None
        assert hashlib.sha256(zip.read("VachaCast-Setup.exe")).hexdigest()==hashlib.sha256(exe.read_bytes()).hexdigest()
    values={p.name:{"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in [exe,archive]}
    (folder/"release-SHA256SUMS.txt").write_text("".join(meta["sha256"]+"  "+name+"\n" for name,meta in values.items()))
    (folder/"release-assets.json").write_text(json.dumps({"published":False,"files":values},indent=2)+"\n")
    print(json.dumps(values))

if __name__=="__main__":main()
