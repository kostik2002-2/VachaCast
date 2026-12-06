"""Real HTTP acceptance against an isolated Linux engine, including durable install date.
Uses a new temporary data directory and random loopback port. Does not install updates.
"""
import argparse, http.cookiejar, json, os, secrets, socket, subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--binary",type=Path,required=True);a=ap.parse_args()
 binary=a.binary.resolve();report={"passed":False,"checks":[]}
 root=Path(__file__).resolve().parents[1]
 with tempfile.TemporaryDirectory(prefix="vachacast-update-ui-") as folder:
  lab=Path(folder);data=lab/"data";password=secrets.token_hex(24)
  with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
  base="http://127.0.0.1:"+str(port)
  env={**os.environ,"VACHACAST_DATA":str(data),"VACHACAST_SITE":str(lab/"site"),"VACHACAST_BIND":"127.0.0.1:"+str(port),"VACHACAST_ICECAST":"127.0.0.1:1","VACHACAST_SOURCE_PASSWORD":secrets.token_hex(24),"VACHACAST_ADMIN_PASSWORD":password,"VACHACAST_ADMIN_SECURE_COOKIE":"false"}
  csrf="";jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));engine=None
  def request(path,body=None,expected=200,anonymous=False,token=None):
   headers={"Content-Type":"application/json","x-vachacast-csrf":csrf if token is None else token}
   req=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),headers)
   try:r=(urllib.request.urlopen(req,timeout=10) if anonymous else client.open(req,timeout=10))
   except urllib.error.HTTPError as error:r=error
   raw=r.read();assert r.status==expected,(path,r.status,raw[:200])
   return json.loads(raw) if r.headers.get_content_type()=="application/json" else raw
  def start():
   log=(lab/"engine.log").open("ab");process=subprocess.Popen([str(binary),"serve"],env=env,stdout=log,stderr=log);log.close()
   until=time.monotonic()+15
   while True:
    assert process.poll() is None,"isolated engine stopped"
    try:request("/api/status");return process
    except OSError:
     assert time.monotonic()<until;time.sleep(.05)
  try:
   engine=start();request("/admin/api/updates",expected=401,anonymous=True)
   csrf=request("/admin/api/login",{"password":password})["csrf"]
   initial=request("/admin/api/updates")
   assert initial["current_version"]=="0.6.2" and initial["installed_at"]>0
   assert not initial["enabled"] and initial["verified_version"] is None
   at=initial["installed_at"];assert abs(at-time.time())<10
   channel=data/"updates";channel.mkdir(exist_ok=True)
   status={"enabled":True,"current_version":"0.6.2","available_version":"0.6.3","stage":"complete","last_checked":at+1,"message":"test"}
   (channel/"status.json").write_text(json.dumps(status))
   value=request("/admin/api/updates")
   assert value["enabled"] and value["available_version"]=="0.6.3" and value["verified_version"]=="0.6.2"
   assert value["installed_at"]==at and not value["hls"]["advancing"]
   request("/admin/api/updates/check",{},403,token="")
   request("/admin/api/updates/apply",{"version":"0.6.3"},403,token="")
   request("/admin/api/updates/check",{},202)
   assert json.loads((channel/"request.json").read_text())=={"action":"check","version":None}
   request("/admin/api/updates/check",{},409);(channel/"request.json").unlink()
   request("/admin/api/updates/apply",{"version":"0.6.4"},409)
   request("/admin/api/updates/apply",{"version":"0.6.3"},202)
   assert json.loads((channel/"request.json").read_text())=={"action":"apply","version":"0.6.3"}
   (channel/"request.json").unlink()
   report["checks"].append("Real authentication, CSRF, explicit check/apply envelopes, duplicate and changed-target rejection; old host status remains compatible")
   hls=data/"hls";hls.mkdir(exist_ok=True)
   (hls/"live.m3u8").write_text("#EXTM3U\n#EXTINF:300,\na.mp3\n#EXTINF:300,\nb.mp3\n")
   value=request("/admin/api/updates");assert value["hls"]=={"ready":False,"remaining_seconds":7.0,"advancing":False},value["hls"]
   (hls/"live.m3u8").write_text("#EXTM3U\n#EXTINF:608,\na.mp3\n")
   value=request("/admin/api/updates");assert value["hls"]["ready"] and value["hls"]["remaining_seconds"]==0
   report["checks"].append("Readiness follows actual published HLS duration; 600 s leaves 7 s including the existing segment reserve, 608 s is ready; offline timer is frozen")
   for path in ["/admin","/admin/air","/admin/settings"]:
    html=request(path).decode();assert "/admin/assets/updates.js?v=" in html
   settings=request("/admin/settings").decode();assert 'id="update-check"' in settings and "/radio/hls/live.m3u8" in settings
   engine.terminate();engine.wait(timeout=10);engine=None;time.sleep(.2)
   engine=start();jar.clear();csrf=request("/admin/api/login",{"password":password})["csrf"]
   value=request("/admin/api/updates");assert value["installed_at"]==at
   status["last_checked"]=time.time()+100;(channel/"status.json").write_text(json.dumps(status))
   assert request("/admin/api/updates")["installed_at"]==at
   report["checks"].append("Real templates include versioned updated assets; install date survives process restart and subsequent host checks")
   report.update(passed=True,version="0.6.2")
  finally:
   if engine is not None:engine.terminate();engine.wait(timeout=10)
 out=root/"private/update-ui-20261206";out.mkdir(parents=True,exist_ok=True)
 (out/"http-report.json").write_text(json.dumps(report,indent=2))
 print(json.dumps(report))
if __name__=="__main__":main()
