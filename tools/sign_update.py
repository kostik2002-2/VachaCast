"""Create signed updater assets; never publishes and never stores a private key in source."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument("--binary",type=Path,required=True);p.add_argument("--version",required=True);p.add_argument("--private-key",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--openssl",default="openssl");a=p.parse_args()
 if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)",a.version):p.error("Invalid stable version")
 data=a.binary.read_bytes()
 if data[:5]!=b"\x7fELF\x02" or data[18:20]!=b"\x3e\x00":p.error("Linux x86-64 binary required")
 a.output.mkdir(parents=True,exist_ok=True)
 document=a.output/"VachaCast-update.json";signature=a.output/"VachaCast-update.json.sig"
 if document.exists() or signature.exists():p.error("Do not overwrite existing release assets")
 document.write_text(json.dumps({"protocol":1,"version":a.version,"runtime_abi":1,"schema":10,"engine_sha256":hashlib.sha256(data).hexdigest(),"engine_bytes":len(data)},sort_keys=True,separators=(",",":"))+"\n",encoding="utf-8")
 subprocess.run([a.openssl,"pkeyutl","-sign","-inkey",str(a.private_key),"-rawin","-in",str(document),"-out",str(signature)],check=True,capture_output=True)
 if signature.stat().st_size!=64:raise RuntimeError("Ed25519 signature required")
 shutil.copy2(a.binary,a.output/("VachaCast-"+a.version+"-linux-x86_64.engine"))
 print(json.dumps({"signed":True,"version":a.version,"engine_sha256":hashlib.sha256(data).hexdigest(),"published":False}))
if __name__=="__main__":main()
