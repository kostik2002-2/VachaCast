"""Install the host updater bridge once. Never restarts the broadcast engine."""
import argparse,json,os,re,shutil,subprocess,sys
from pathlib import Path
from agent import Agent,UpdateError,protected,require,run,version
def install(root,key,current,project,api,enable=False):
 root=Path(root).absolute();protected(root,directory=True);protected(root/"compose.json")
 version(current);require(re.fullmatch("[a-z][a-z0-9-]{0,40}",project),"Invalid project")
 require(re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}",api),"Loopback API required")
 require(re.fullmatch(r"/[a-zA-Z0-9_./-]+",str(root)),"Unsupported installation path")
 der=run(["openssl","pkey","-pubin","-in",str(key),"-outform","DER"],timeout=10)
 require(len(der)==44 and der.startswith(bytes.fromhex("302a300506032b6570032100")),"Ed25519 public key required")
 private=root/"updater";private.mkdir(mode=0o700,exist_ok=True);protected(private,directory=True)
 public=private/"release-public.pem"
 if public.exists():require(public.read_bytes()==Path(key).read_bytes(),"Explicit key rotation required")
 else:shutil.copyfile(key,public);public.chmod(0o644)
 config=private/"config.json"
 if not config.exists():
  config.write_text(json.dumps({"project":project,"api_url":api,"current_version":current})+"\n");config.chmod(0o600)
 else:protected(config)
 source=Path(__file__).with_name("agent.py");destination=private/"agent.py"
 if source.resolve()!=destination.resolve():shutil.copyfile(source,destination)
 destination.chmod(0o600)
 data=root/"data";require(data.is_dir() and not data.is_symlink(),"Data directory missing")
 channel=data/"updates";require(not channel.is_symlink(),"Unsafe updater bridge")
 channel.mkdir(mode=0o755,exist_ok=True);os.chown(channel,10001,10001);channel.chmod(0o755)
 agent=Agent(root)
 try:agent.save("idle","Обновления подключены")
 finally:agent.close()
 if enable:
  unit="vachacast-update-"+project
  service=Path("/etc/systemd/system")/(unit+".service");timer=service.with_suffix(".timer")
  service.write_text("[Unit]\nDescription=VachaCast signed engine updater\nAfter=docker.service network-online.target\n[Service]\nType=oneshot\nUser=root\nUMask=0077\nEnvironment=DOCKER_CONFIG="+str(private/"docker")+"\nExecStart=/usr/bin/python3 "+str(private/"agent.py")+" --root "+str(root)+"\nTimeoutStartSec=600\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=strict\nProtectHome=true\nReadWritePaths="+str(root)+"\n")
  timer.write_text("[Unit]\nDescription=Poll the VachaCast update bridge\n[Timer]\nOnBootSec=20s\nOnUnitInactiveSec=5s\nAccuracySec=1s\n[Install]\nWantedBy=timers.target\n")
  run(["systemctl","daemon-reload"]);run(["systemctl","enable","--now",unit+".timer"])
 return {"installed":True,"timer_enabled":enable,"engine_restarted":False}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,default=Path("/opt/vachacast"));p.add_argument("--public-key",type=Path,required=True);p.add_argument("--current-version",required=True);p.add_argument("--project",default="vachacast");p.add_argument("--api-url",default="http://127.0.0.1:18880");p.add_argument("--enable-timer",action="store_true");a=p.parse_args()
 require(os.geteuid()==0,"Run the installer as root")
 print(json.dumps(install(a.root,a.public_key,a.current_version,a.project,a.api_url,a.enable_timer)))
if __name__=="__main__":main()
