"""Build the Linux engine with the existing local WSL cache; never deploys."""
import argparse,hashlib,json,os,shutil,subprocess,tempfile,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checks",action="store_true",help="Run fmt, unit tests and Clippy before the release build")
    p.add_argument("--output",type=Path,help="Binary destination, relative to the project root")
    p.add_argument("--project-root",type=Path,help=argparse.SUPPRESS)
    a=p.parse_args()
    root=(a.project_root or Path(__file__).resolve().parents[1]).resolve()
    if os.name=="nt":
        linux_root=subprocess.check_output(["wsl","-d","Ubuntu","--exec","wslpath","-u",str(root)],text=True,encoding="utf-8").strip()
        args=["wsl","-d","Ubuntu","--exec","python3",linux_root+"/tools/build_wsl.py","--project-root",linux_root]
        if a.checks:args.append("--checks")
        if a.output:
            if a.output.is_absolute():p.error("--output must be relative when launched from Windows")
            args+=["--output",a.output.as_posix()]
        raise SystemExit(subprocess.run(args,cwd=root).returncode)
    home=Path.home()/".local/share"
    compiler=Path(os.environ.get("VACHACAST_TOOLCHAIN",home/"vachacast-build"))
    cache=home/"vachacast-audit-20261128"
    for required in [compiler/"toolchain/bin/cargo",compiler/"bin/zig-musl-cc",compiler/"bin/zig-ar",cache/"vendor",cache/"cargo-home"]:
        if not required.exists():p.error("Prepared local cache is missing: "+str(required)+". Use docs/BUILD.md for a normal Rust build.")
    output=(root/(a.output or Path("artifacts/vachacast-engine"))).resolve()
    if not output.is_relative_to(root):p.error("Output must stay inside the project")
    build_root=home/"vachacast-development";build_root.mkdir(parents=True,exist_ok=True)
    names=[n for n in subprocess.check_output(["git","-c","safe.directory="+str(root),"ls-files","--cached","--others","--exclude-standard","-z"],cwd=root).decode().split("\0") if n]
    result={"passed":False,"deployed":False,"steps":[]}
    try:
        with tempfile.TemporaryDirectory(prefix="source-",dir=build_root) as folder:
            source=Path(folder)
            for name in sorted(set(names)):
                if name.startswith(("private/","site/","data/","artifacts/","release/","rust-licenses/")):continue
                original=root/name
                if not original.is_file() or original.is_symlink():continue
                target=source/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target)
            (source/".cargo").mkdir(exist_ok=True)
            (source/".cargo/config.toml").write_text(
                '[source.crates-io]\nreplace-with="vendored-sources"\n[source.vendored-sources]\ndirectory='+json.dumps(str(cache/"vendor"))+
                '\n[target.x86_64-unknown-linux-musl]\nlinker='+json.dumps(str(compiler/"bin/zig-musl-cc"))+'\n')
            env={**os.environ,"PATH":str(compiler/"toolchain/bin")+":"+str(compiler/"bin")+":"+os.environ["PATH"],
                 "CARGO_HOME":str(cache/"cargo-home"),"CARGO_TARGET_DIR":str(build_root/"target"),
                 "CC_x86_64_unknown_linux_musl":str(compiler/"bin/zig-musl-cc"),"AR_x86_64_unknown_linux_musl":str(compiler/"bin/zig-ar"),
                 "CC_x86_64_unknown_linux_gnu":str(compiler/"bin/zig-host-cc"),
                 "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER":str(compiler/"bin/zig-host-cc"),
                 "CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_RUSTFLAGS":"-C link-self-contained=no"}
            commands=[]
            if a.checks:commands+=[["cargo","fmt","--check"],["cargo","test","--offline","--locked"],["cargo","clippy","--all-targets","--offline","--locked","--","-D","warnings"]]
            commands+=[["cargo","build","--release","--offline","--locked","--target","x86_64-unknown-linux-musl"]]
            for command in commands:
                print(json.dumps({"stage":" ".join(command)}),flush=True);started=time.monotonic()
                subprocess.run(command,cwd=source,env=env,check=True)
                result["steps"].append({"command":command,"seconds":round(time.monotonic()-started,3),"passed":True})
            binary=build_root/"target/x86_64-unknown-linux-musl/release/vachacast-engine"
            output.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(binary,output)
            result.update(passed=True,binary=str(output.relative_to(root)),sha256=hashlib.sha256(output.read_bytes()).hexdigest())
    finally:
        destination=root/"private/build";destination.mkdir(parents=True,exist_ok=True)
        (destination/"last-build.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result),flush=True)

if __name__=="__main__":main()
