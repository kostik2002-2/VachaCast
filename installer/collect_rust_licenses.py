"""Collect dependency licenses/attribution from cargo vendor, without user data."""
import argparse,json,shutil
from pathlib import Path
import tomllib

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--vendor",type=Path,required=True)
    p.add_argument("--lock",type=Path,default=Path("Cargo.lock"))
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    index={}
    for folder in args.vendor.iterdir():
        cargo=folder/"Cargo.toml"
        if cargo.is_file():
            item=tomllib.loads(cargo.read_text(encoding="utf-8"))["package"]
            index[(item["name"],item["version"])]=folder
    inventory=[]
    args.output.mkdir(parents=True,exist_ok=True)
    for package in tomllib.loads(args.lock.read_text(encoding="utf-8"))["package"]:
        if not package.get("source","").startswith("registry+"):continue
        folder=index[(package["name"],package["version"])]
        dest=args.output/(package["name"]+"-"+package["version"])
        files=[]
        for source in folder.rglob("*"):
            if not source.is_file():continue
            relative=source.relative_to(folder)
            if source.name.upper().startswith(("LICENSE","LICENCE","COPYING","NOTICE","COPYRIGHT","AUTHORS","README")) or any(
                    part.upper().startswith("LICENSE") for part in relative.parts):
                target=dest/relative
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source,target)
                files.append(relative.as_posix())
        # Some crates omit workspace-root license files from their published tarball.
        # Supplements are pinned to the crate's upstream source commit.
        extra=Path(__file__).resolve().parents[1]/"third-party/licenses"/dest.name
        if extra.is_dir():
            for source in extra.rglob("*"):
                if source.is_file():
                    relative=source.relative_to(extra)
                    target=dest/relative
                    target.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(source,target)
                    if relative.as_posix() not in files:files.append(relative.as_posix())
        if not any(any(part.upper().startswith(("LICENSE","LICENCE","COPYING","NOTICE","COPYRIGHT","AUTHORS"))
                       for part in Path(name).parts) for name in files):
            raise RuntimeError("No complete license/attribution material: "+package["name"])
        inventory.append({"name":package["name"],"version":package["version"],"files":files})
    (args.output/"inventory.json").write_text(json.dumps(inventory,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"packages":len(inventory)}))

if __name__=="__main__":main()
