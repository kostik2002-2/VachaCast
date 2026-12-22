"""Build a redistributable server archive; no network, credentials or private station files."""
import argparse,hashlib,json,shutil,tarfile,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--binary",type=Path,required=True)
    p.add_argument("--licenses",type=Path,required=True)
    p.add_argument("--output",type=Path,default=ROOT/"artifacts/VachaCast-0.8.24-linux-x86_64.tar.gz")
    args=p.parse_args()
    data=args.binary.read_bytes()
    if data[:5]!=b"\x7fELF\x02" or data[18:20]!=b"\x3e\x00":p.error("Expected Linux x86-64 ELF")
    inventory=json.loads((args.licenses/"inventory.json").read_text(encoding="utf-8"))
    if not inventory:p.error("Dependency license inventory is empty")
    with tempfile.TemporaryDirectory(prefix="vachacast-release-") as folder:
        out=Path(folder)
        files=["LICENSE","NOTICE","Dockerfile.runtime","docs/MANUAL-INSTALL.md",
               "docs/NAMING.md","docs/BACKUP.md","docs/RELEASE-0.8.24.md","docs/VALIDATION-0.8.24.md",
               "installer/remote_agent.py","installer/site_support.py","installer/setup_helpers.py",
               "tools/configure_server.py","updater/agent.py","updater/install.py","updater/release-public.pem","docs/UPDATES.md"]
        for name in files:
            target=out/(Path(name).name if name.startswith("docs/") else name)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,target)
        (out/"Dockerfile.runtime").write_text((ROOT/"Dockerfile.runtime").read_text(encoding="utf-8")+
            "\nCOPY licenses/ /usr/share/doc/vachacast-engine/dependencies/\n",encoding="utf-8")
        shutil.copytree(args.licenses,out/"licenses")
        shutil.copytree(ROOT/"installer/starter-site",out/"starter-site",
                        ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
        # Original engine mark, separate from any station identity.
        shutil.copy2(ROOT/"admin/brand/vachacast-icon.png",out/"starter-site/vachacast-icon.png")
        (out/"starter-site/vendor").mkdir()
        shutil.copy2(ROOT/"admin/vendor/hls-1.6.19.min.js",out/"starter-site/vendor/hls.min.js")
        shutil.copy2(ROOT/"admin/vendor/hls.LICENSE",out/"starter-site/vendor/hls.LICENSE")
        (out/"admin/vendor").mkdir(parents=True)
        for name in ("bootstrap.LICENSE","bootstrap-icons.LICENSE","hls.LICENSE"):
            shutil.copy2(ROOT/"admin/vendor"/name,out/"admin/vendor"/name)
        (out/"artifacts").mkdir()
        shutil.copy2(args.binary,out/"artifacts/vachacast-engine")
        manifest={"engine_version":"0.8.24","target":"x86_64-linux-musl",
                  "engine_sha256":hashlib.sha256(data).hexdigest(),"license_packages":len(inventory),
                  "files":{p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in sorted(out.rglob("*")) if p.is_file()}}
        (out/"release.json").write_text(json.dumps(manifest,indent=2)+"\n")
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with tarfile.open(args.output,"w:gz") as tar:
            for path in sorted(out.rglob("*")):
                if not path.is_file():continue
                info=tar.gettarinfo(str(path),path.relative_to(out).as_posix())
                info.uid=info.gid=0;info.uname=info.gname="root"
                info.mode=0o755 if info.name=="artifacts/vachacast-engine" else 0o644
                with path.open("rb") as source:tar.addfile(info,source)
    print(json.dumps({"archive":args.output.name,"bytes":args.output.stat().st_size,
                      "sha256":hashlib.sha256(args.output.read_bytes()).hexdigest(),
                      "engine_sha256":manifest["engine_sha256"],"license_packages":len(inventory)}))
if __name__=="__main__":main()
