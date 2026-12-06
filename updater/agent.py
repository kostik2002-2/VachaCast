"""Host-side signed binary updater. No Docker socket or root privileges in the engine.
The shared directory contains only bounded requests/status; it is never trusted for code,
URLs, paths, Docker flags, database names, signatures, or rollback decisions.
"""
import argparse,hashlib,json,os,re,shutil,sqlite3,stat,subprocess,tempfile,time,urllib.request,urllib.parse,urllib.error
from pathlib import Path
REPO="kostik2002-2/VachaCast"
MAX_ENGINE=64*1024*1024
class UpdateError(Exception):pass
def require(ok,message):
 if not ok:raise UpdateError(message)
def version(value):
 require(isinstance(value,str) and re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)",value) and len(value)<=32,"Invalid version")
 return tuple(map(int,value.split(".")))
def run(args,**kw):
 result=subprocess.run(args,capture_output=True,timeout=kw.pop("timeout",180),**kw)
 require(result.returncode==0,"Command failed: "+str(args[0]))
 return result.stdout
def protected(path,directory=False):
 s=path.lstat()
 require(not path.is_symlink() and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)),"Unsafe updater path")
 if os.name=="posix":require(s.st_uid==0 and not s.st_mode&0o022,"Updater files must be root-owned and not group/world writable")
def atomic(path,data,mode=0o600):
 fd,name=tempfile.mkstemp(prefix=".update-",dir=path.parent)
 try:
  with os.fdopen(fd,"wb") as out:out.write(data);out.flush();os.fsync(out.fileno());os.fchmod(out.fileno(),mode)
  os.replace(name,path)
 finally:
  if os.path.exists(name):os.unlink(name)
class HTTPSOnly(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  require(urllib.parse.urlsplit(newurl).scheme=="https","HTTPS redirect required")
  return super().redirect_request(req,fp,code,msg,headers,newurl)
def download(url,limit):
 require(url.startswith("https://"),"HTTPS required")
 request=urllib.request.Request(url,headers={"User-Agent":"VachaCast-Updater/1","Accept":"application/vnd.github+json"})
 with urllib.request.build_opener(HTTPSOnly()).open(request,timeout=30) as response:
  require(response.status==200,"Download unavailable")
  length=response.headers.get("Content-Length")
  require(not length or int(length)<=limit,"Download exceeds limit")
  data=response.read(limit+1);require(len(data)<=limit,"Download exceeds limit");return data
def manifest(raw,signature,key,work):
 require(len(raw)<=16384 and len(signature)==64,"Invalid release signature data")
 document=work/"manifest.json";sig=work/"manifest.sig"
 document.write_bytes(raw);sig.write_bytes(signature)
 run(["openssl","pkeyutl","-verify","-pubin","-inkey",str(key),"-rawin","-in",str(document),"-sigfile",str(sig)],timeout=10)
 value=json.loads(raw)
 require(set(value)=={"protocol","version","runtime_abi","schema","engine_sha256","engine_bytes"},"Unexpected manifest fields")
 version(value["version"])
 require(value["protocol"]==1 and value["runtime_abi"]==1 and value["schema"]==10,"Unsupported update format")
 require(isinstance(value["engine_bytes"],int) and 20<=value["engine_bytes"]<=MAX_ENGINE,"Invalid engine size")
 require(isinstance(value["engine_sha256"],str) and re.fullmatch("[0-9a-f]{64}",value["engine_sha256"]),"Invalid engine digest")
 return value
class Agent:
 def __init__(self,root,runner=run):
  self.root=Path(root).absolute();self.private=self.root/"updater";self.run=runner
  protected(self.root,directory=True);protected(self.private,directory=True)
  for name in ["config.json","release-public.pem"]:protected(self.private/name)
  protected(self.root/"compose.json")
  self.config=json.loads((self.private/"config.json").read_text())
  require(set(self.config)=={"project","api_url","current_version"},"Invalid updater configuration")
  require(re.fullmatch("[a-z][a-z0-9-]{0,40}",self.config["project"]),"Invalid project")
  require(re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}",self.config["api_url"]),"Loopback API required")
  version(self.config["current_version"])
  require(not (self.root/"data").is_symlink(),"Unsafe data directory")
  self.channel=os.open(self.root/"data/updates",os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
  self.state_path=self.private/"state.json"
  self.state=json.loads(self.state_path.read_text()) if self.state_path.exists() else {"stage":"idle","last_checked":0}
 def close(self):os.close(self.channel)
 def save(self,stage=None,message=None):
  if stage:self.state["stage"]=stage
  if message is not None:self.state["message"]=message
  atomic(self.state_path,json.dumps(self.state).encode())
  public={"enabled":True,"current_version":self.config["current_version"],"available_version":self.state.get("available_version"),"stage":self.state.get("stage","idle"),"last_checked":self.state.get("last_checked",0),"message":self.state.get("message","")}
  name=".status-"+os.urandom(8).hex()
  fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644,dir_fd=self.channel)
  try:
   # The systemd service uses UMask=0077; the unprivileged engine must read this status.
   with os.fdopen(fd,"wb") as f:
    os.fchmod(f.fileno(),0o644)
    f.write(json.dumps(public).encode());f.flush();os.fsync(f.fileno())
   os.replace(name,"status.json",src_dir_fd=self.channel,dst_dir_fd=self.channel)
  finally:
   try:os.unlink(name,dir_fd=self.channel)
   except FileNotFoundError:pass
 def compose(self,*args,**kw):
  return self.run(["docker","compose","-p",self.config["project"],"-f",str(self.root/"compose.json"),*args],**kw)
 def engine(self):
  ids=self.compose("ps","-a","-q","engine").decode().split()
  require(len(ids)==1,"Expected exactly one engine")
  item=json.loads(self.run(["docker","inspect",ids[0]]))[0]
  labels=item["Config"].get("Labels",{})
  require(labels.get("com.docker.compose.project")==self.config["project"] and labels.get("com.docker.compose.service")=="engine","Wrong Compose project")
  require(re.fullmatch("sha256:[0-9a-f]{64}",item["Image"]),"Immutable parent image required")
  require(not item["HostConfig"].get("Privileged") and item["Config"].get("User") in ["10001:10001","10001"],"Unprivileged engine required")
  return item
 def health(self,target=None,audio=False):
  with urllib.request.urlopen(self.config["api_url"]+"/healthz",timeout=8) as r:value=json.load(r)
  require(value.get("healthy") is True,"Engine health check failed")
  if target:require(value.get("version")==target,"Unexpected engine version")
  if audio and not value.get("paused"):
   with urllib.request.urlopen(self.config["api_url"]+"/listen/vachacast/radio.mp3",timeout=10) as r:require(len(r.read(16384))==16384,"Audio verification failed")
  return value
 def refresh(self):
  self.save("checking","Проверяем подписанные релизы")
  self.state["last_checked"]=time.time()
  try:release=json.loads(download("https://api.github.com/repos/"+REPO+"/releases/latest",1024*1024))
  except urllib.error.HTTPError as error:
   if error.code!=404:raise
   self.state.pop("available_version",None);self.state.pop("manifest",None)
   self.save("idle","Опубликованных обновлений пока нет или они недоступны");return
  require(not release.get("draft") and not release.get("prerelease"),"Stable published release required")
  tag=release.get("tag_name","");target=tag.removeprefix("v")
  if version(target)<=version(self.config["current_version"]):
   self.state.pop("available_version",None);self.state.pop("manifest",None);self.save("idle","Установлена актуальная версия");return
  base="https://github.com/"+REPO+"/releases/download/v"+target+"/"
  with tempfile.TemporaryDirectory(dir=self.private) as d:
   value=manifest(download(base+"VachaCast-update.json",16384),download(base+"VachaCast-update.json.sig",64),self.private/"release-public.pem",Path(d))
  require(value["version"]==target,"Release tag mismatch")
  self.state["manifest"]=value;self.state["available_version"]=target
  self.save("idle","Доступно обновление "+target)
 def read_request(self):
  try:fd=os.open("request.json",os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.channel)
  except FileNotFoundError:return None
  with os.fdopen(fd,"rb") as f:
   info=os.fstat(f.fileno());require(stat.S_ISREG(info.st_mode) and info.st_size<=1024,"Invalid update request")
   raw=f.read(1025)
  try:value=json.loads(raw)
  except (ValueError,UnicodeError):
   if time.time()-info.st_mtime<10:return None
   os.unlink("request.json",dir_fd=self.channel);raise UpdateError("Incomplete update request")
  os.unlink("request.json",dir_fd=self.channel)
  require(isinstance(value,dict) and set(value)=={"action","version"},"Invalid request fields")
  require(value["action"] in ["check","apply"],"Invalid request action")
  if value["action"]=="apply":version(value["version"])
  else:require(value["version"] is None,"Unexpected check version")
  return value
 def database(self):
  paths=[self.root/"data"/name for name in ["vachacast.sqlite3","pomexa.sqlite3"] if (self.root/"data"/name).exists()]
  require(len(paths)==1 and not paths[0].is_symlink() and paths[0].is_file(),"Unsafe database")
  return paths[0]
 def install(self,target):
  # Re-fetch and verify before every installation; request data cannot supply a URL/hash/image.
  self.refresh()
  require(self.state.get("available_version")==target,"Requested release is no longer available")
  release=self.state["manifest"]
  self.save("downloading","Загружаем и проверяем движок")
  base="https://github.com/"+REPO+"/releases/download/v"+target+"/"
  binary=download(base+"VachaCast-"+target+"-linux-x86_64.engine",MAX_ENGINE)
  self.install_verified(release,binary)
 def install_staged(self,folder):
  folder=Path(folder).absolute();protected(folder,directory=True)
  for name in ["VachaCast-update.json","VachaCast-update.json.sig"]:protected(folder/name)
  raw=(folder/"VachaCast-update.json").read_bytes();signature=(folder/"VachaCast-update.json.sig").read_bytes()
  with tempfile.TemporaryDirectory(dir=self.private) as d:value=manifest(raw,signature,self.private/"release-public.pem",Path(d))
  require(version(value["version"])>version(self.config["current_version"]),"Newer staged release required")
  artifact=folder/("VachaCast-"+value["version"]+"-linux-x86_64.engine");protected(artifact)
  require(artifact.stat().st_size<=MAX_ENGINE,"Staged binary too large")
  self.install_verified(value,artifact.read_bytes())
 def install_verified(self,release,binary):
  target=release["version"];old=self.engine();self.health()
  require(len(binary)==release["engine_bytes"] and hashlib.sha256(binary).hexdigest()==release["engine_sha256"],"Engine digest mismatch")
  require(binary[:5]==b"\x7fELF\x02" and binary[18:20]==b"\x3e\x00","Linux x86-64 binary required")
  require(shutil.disk_usage(self.private).free>len(binary)*3+256*1024*1024,"Not enough free disk space")
  tag="vachacast-engine:"+target+"-"+release["engine_sha256"][:12]
  self.save("building","Готовим новую версию; эфир продолжает работать")
  with tempfile.TemporaryDirectory(dir=self.private) as folder:
   build=Path(folder);(build/"engine").write_bytes(binary)
   parent="vachacast-update-base:"+old["Image"].removeprefix("sha256:")[:24]
   self.run(["docker","image","tag",old["Image"],parent])
   (build/"Dockerfile").write_text("FROM "+parent+"\nCOPY --chmod=755 engine /usr/local/bin/vachacast-engine\n")
   self.run(["docker","build","--network=none","--pull=false","-t",tag,str(build)],timeout=180)
  self.apply_image(target,tag,old)
 def apply_image(self,target,tag,old):
  # Journal and all rollback decisions are root-private. Never trust shared status.json.
  config_path=self.root/"compose.json";compose_bytes=config_path.read_bytes()
  compose=json.loads(compose_bytes);require("engine" in compose["services"],"Engine service missing")
  database=self.database();info=database.stat()
  require(shutil.disk_usage(self.private).free>info.st_size*2+32*1024*1024,"Not enough space for database backup")
  backup=self.private/"backups"/(time.strftime("%Y%m%dT%H%M%SZ")+"-"+os.urandom(4).hex())
  backup.mkdir(parents=True,mode=0o700)
  (backup/"compose.json").write_bytes(compose_bytes)
  (backup/"journal.json").write_text(json.dumps({"phase":"prepared","image":old["Image"],"version":self.config["current_version"],"target":target,"database":database.name}))
  for name in ["runtime.env","icecast.xml"]:
   p=self.root/"private"/name
   if p.is_file() and not p.is_symlink():shutil.copy2(p,backup/name)
  self.state["transaction"]=str(backup.name);self.save("backup","Сохраняем базу и настройки")
  # Freeze only this engine, then take a coherent SQLite backup; uploads cannot race rollback.
  stopped=False;backed_up=False
  try:
   self.compose("stop","-t","20","engine");stopped=True
   with sqlite3.connect("file:"+str(database)+"?mode=ro",uri=True) as source,sqlite3.connect(backup/"database.sqlite3") as dest:
    source.backup(dest);require(dest.execute("PRAGMA integrity_check").fetchone()[0]=="ok","Backup integrity check failed")
   backed_up=True
   journal=json.loads((backup/"journal.json").read_text());journal["phase"]="backed_up";atomic(backup/"journal.json",json.dumps(journal).encode())
   compose["services"]["engine"]["image"]=tag
   self.save("installing","Устанавливаем обновление; эфир перезапускается")
   atomic(config_path,(json.dumps(compose,indent=2)+"\n").encode(),stat.S_IMODE(config_path.stat().st_mode))
   self.compose("up","-d","--no-deps","--no-build","--pull","never","engine")
   self.save("verifying","Проверяем запуск и аудиопоток")
   last=None
   for _ in range(30):
    try:self.health(target,audio=True);last=None;break
    except Exception as e:last=e;time.sleep(2)
   require(last is None,"New version failed verification")
   self.config["current_version"]=target;atomic(self.private/"config.json",json.dumps(self.config).encode())
   self.state.pop("available_version",None);self.state.pop("manifest",None);self.state.pop("transaction",None)
   journal["phase"]="complete";atomic(backup/"journal.json",json.dumps(journal).encode())
   self.save("complete","Обновление установлено. HLS заново накапливает запас.")
  except Exception:
   self.save("verifying","Новая версия не запустилась; возвращаем предыдущую")
   if stopped:
    self.compose("stop","-t","20","engine")
    if backed_up:
     require(not database.is_symlink(),"Unsafe database during rollback")
     for suffix in ["-wal","-shm"]:
      side=Path(str(database)+suffix)
      if side.exists():require(not side.is_symlink(),"Unsafe database sidecar");side.unlink()
     atomic(database,(backup/"database.sqlite3").read_bytes(),stat.S_IMODE(info.st_mode));os.chown(database,info.st_uid,info.st_gid)
    restored=json.loads(compose_bytes);restored["services"]["engine"]["image"]=old["Image"]
    atomic(config_path,(json.dumps(restored,indent=2)+"\n").encode(),0o600)
    self.compose("up","-d","--no-deps","--no-build","--pull","never","engine")
    healthy=False
    for _ in range(30):
     try:self.health(audio=True);healthy=True;break
     except Exception:time.sleep(2)
    require(healthy,"Rollback requires operator recovery; backup retained")
   self.state.pop("transaction",None)
   self.save("rolled_back","Обновление не установлено. Возвращена предыдущая версия.")
   raise UpdateError("Update rolled back")
 def recover(self):
  name=self.state["transaction"]
  require(isinstance(name,str) and re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{8}",name),"Invalid recovery journal")
  backup=self.private/"backups"/name;protected(backup,directory=True)
  journal=json.loads((backup/"journal.json").read_text())
  require(re.fullmatch("sha256:[0-9a-f]{64}",journal["image"]),"Invalid rollback image")
  if journal["phase"]=="complete":
   self.health(journal["target"],audio=True)
   self.state.pop("transaction",None);self.save("complete","Обновление установлено");return
  require(not self.state.get("recovery_attempted"),"Automatic recovery already attempted; operator recovery required")
  self.state["recovery_attempted"]=True
  # The journal is written before stopping; a killed worker can safely repeat rollback.
  self.save("verifying","Восстанавливаем эфир после прерванного обновления")
  self.compose("stop","-t","20","engine")
  require(journal["database"] in ["vachacast.sqlite3","pomexa.sqlite3"],"Invalid recovery database")
  database=self.root/"data"/journal["database"]
  require(not database.is_symlink(),"Unsafe recovery database")
  saved=backup/"database.sqlite3"
  if saved.exists() and journal["phase"]!="prepared":
   protected(saved)
   with sqlite3.connect("file:"+str(saved)+"?mode=ro",uri=True) as db:
    require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","Recovery backup invalid")
   owner=database.stat() if database.exists() else (self.root/"data").stat()
   for suffix in ["-wal","-shm"]:
    side=Path(str(database)+suffix)
    if side.exists():require(not side.is_symlink(),"Unsafe recovery sidecar");side.unlink()
   atomic(database,saved.read_bytes(),0o600);os.chown(database,owner.st_uid,owner.st_gid)
  compose=json.loads((backup/"compose.json").read_text());compose["services"]["engine"]["image"]=journal["image"]
  atomic(self.root/"compose.json",(json.dumps(compose,indent=2)+"\n").encode())
  self.compose("up","-d","--no-deps","--no-build","--pull","never","engine")
  healthy=False
  for _ in range(30):
   try:self.health(audio=True);healthy=True;break
   except Exception:time.sleep(2)
  require(healthy,"Recovery requires operator attention; backup retained")
  self.config["current_version"]=journal["version"];atomic(self.private/"config.json",json.dumps(self.config).encode())
  journal["phase"]="rolled_back";atomic(backup/"journal.json",json.dumps(journal).encode())
  self.state.pop("transaction",None);self.state.pop("recovery_attempted",None);self.save("rolled_back","Прерванное обновление отменено. Возвращена предыдущая версия.")
 def tick(self):
  # A prior interrupted transaction needs deterministic recovery, never a second install.
  if self.state.get("transaction"):
   self.recover();return
  request=self.read_request()
  if request and request["action"]=="apply":self.install(request["version"])
  elif request or time.time()-self.state.get("last_checked",0)>3600:self.refresh()
  else:self.save()
def main():
 import fcntl
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,default=Path("/opt/vachacast"));parser.add_argument("--install-staged",type=Path);args=parser.parse_args()
 require(os.geteuid()==0,"Host updater must run as root")
 protected(args.root/"updater",directory=True)
 with (args.root/"updater/worker.lock").open("a") as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  agent=Agent(args.root)
  try:
   if args.install_staged:agent.install_staged(args.install_staged)
   else:agent.tick()
  except Exception as error:
   # Do not log subprocess output, credentials, compose contents, or remote response bodies.
   if agent.state.get("stage")!="rolled_back":agent.save("failed","Обновление недоступно. Проверьте соединение и настройки обновлений.")
   print(json.dumps({"ok":False,"error":type(error).__name__}))
  finally:agent.close()
if __name__=="__main__":main()
