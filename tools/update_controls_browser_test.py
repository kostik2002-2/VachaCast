"""Isolated browser acceptance for update UI using real templates/assets and controlled host status.
No station, release service or production URL is accessed.
"""
import base64, json, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"private/update-ui-20261206"
INSTALLED=1796544000
state={"enabled":True,"current_version":"0.6.2","verified_version":"0.6.2","available_version":"0.6.3","stage":"idle","last_checked":INSTALLED+1,"installed_at":INSTALLED,"message":"","hls":{"ready":True,"remaining_seconds":0,"advancing":True}}
requests=[]
seed={"authenticated":True,"session":{"csrf":"test-csrf"},"identity":{"name":"Test station","description":"","revision":0}}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,value,kind="application/json",status=200):
  raw=json.dumps(value).encode() if kind=="application/json" else value
  self.send_response(status);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  path=self.path.split("?")[0]
  if path=="/admin/api/updates":
   snapshot=json.loads(json.dumps(state))
   if snapshot["hls"].get("as_of") and snapshot["hls"]["advancing"]:
    snapshot["hls"]["remaining_seconds"]=max(0,snapshot["hls"]["remaining_seconds"]-(time.time()-snapshot["hls"]["as_of"]))
   return self.reply(snapshot)
  if path=="/admin/api/session":return self.reply(seed["session"])
  if path=="/admin/api/storage":return self.reply({"library_bytes":0,"covers_bytes":0,"trash_bytes":0,"database_bytes":0,"media":{"tracks":0}})
  if path=="/admin/api/transitions":return self.reply({"settings":{"revision":0,"seconds":0}})
  if path=="/admin/api/playback":return self.reply({"settings":{"revision":0,"mode":"hls"}})
  if path=="/admin/api/listener-statistics":return self.reply({**dict.fromkeys(["current","today","week","month","year"],0),"as_of":INSTALLED,"started_at":INSTALLED})
  if path in ["/admin","/admin/air","/admin/settings"]:
   name={"/admin":"index.html","/admin/air":"air.html","/admin/settings":"settings.html"}[path]
   html=(ROOT/"admin"/name).read_text(encoding="utf-8")
   # Keep settings behavior, while air/library polling is outside this fixture.
   html=re.sub(r'<script src="/admin/assets/(?!shell.js|settings.js)[^"]+" defer></script>',"",html)
   meta='<meta name="vachacast-bootstrap" content="'+base64.b64encode(json.dumps(seed).encode()).decode()+'">'
   html=html.replace("</head>",meta+"</head>").replace("</body>",'<script src="/admin/assets/updates.js" defer></script></body>')
   for name in ["workspace","air-workspace","page-workspace"]:
    html=html.replace('id="'+name+'" hidden','id="'+name+'"')
   html=re.sub(r'(id="(?:air-live-status|air-status)"[^>]+) disabled',r'\1',html)
   html=html.replace("Проверяем эфир","Эфир идёт")
   return self.reply(html.encode(),"text/html; charset=utf-8")
  if path.startswith("/admin/assets/"):
   name=path.rsplit("/",1)[1]
   mapping={"bootstrap.css":ROOT/"admin/vendor/bootstrap-5.3.8.min.css","vachacast-logo.png":ROOT/"admin/brand/vachacast-logo.png","vachacast-icon.png":ROOT/"admin/brand/vachacast-icon.png"}
   p=mapping.get(name,ROOT/"admin"/name)
   if p.is_file() and p.parent in [ROOT/"admin",ROOT/"admin/vendor",ROOT/"admin/brand"]:
    return self.reply(p.read_bytes(),"text/css" if p.suffix==".css" else "application/javascript" if p.suffix==".js" else "image/png")
  return self.reply(b"","text/plain",404)
 def do_POST(self):
  body=self.rfile.read(int(self.headers.get("Content-Length","0")))
  assert self.headers.get("x-vachacast-csrf")=="test-csrf"
  requests.append((self.path,json.loads(body) if body else None))
  self.reply({"accepted":True},status=202)

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 report={"passed":False,"checks":[]};errors=[]
 server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 base="http://127.0.0.1:"+str(server.server_port)
 try:
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel="chrome",headless=True)
   context=browser.new_context()
   context.route("**/*",lambda route:route.continue_() if route.request.url.startswith(base+"/") else route.abort())
   page=context.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
   for path in ["/admin/air","/admin"]:
    for width in [1440,390]:
     page.set_viewport_size({"width":width,"height":1000});page.goto(base+path)
     button=page.locator("#engine-update");expect(button).to_be_visible()
     live=page.locator("[data-broadcast-toggle]")
     a,b=button.bounding_box(),live.bounding_box()
     assert a["x"]+a["width"]<=b["x"] and abs(a["y"]-b["y"])<1
     assert abs(a["height"]-b["height"])<1
     assert page.locator("#header-session-actions #engine-update").count()==0
     assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
     page.screenshot(path=str(OUT/("available-"+path.rsplit("/",1)[1]+"-"+str(width)+".png")))
   report["checks"].append("Available button precedes broadcast control with equal height at 1440 and 390 px, on air and library; no overflow")
   state.update(stage="complete",current_version="0.6.3",verified_version="0.6.2",available_version=None,installed_at=time.time(),hls={"ready":False,"remaining_seconds":300,"advancing":True,"as_of":time.time()})
   page.goto(base+"/admin/air")
   expect(page.locator(".engine-update-note")).to_contain_text("осталось")
   assert not page.locator("#update-success").evaluate("(e)=>e.open")
   report["checks"].append("Old worker completion cannot announce success for an unverified new binary")
   state["verified_version"]="0.6.3"
   page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
   expect(page.locator("#update-success")).to_be_visible()
   expect(page.locator("#update-success")).to_have_text("Обновление установлено.")
   page.wait_for_timeout(2400);assert page.locator("#update-success").evaluate("(e)=>e.open")
   expect(page.locator("#update-success")).not_to_be_visible(timeout=1200)
   note=page.locator(".engine-update-note");text=note.inner_text()
   page.wait_for_timeout(1100);assert note.inner_text()!=text
   page.screenshot(path=str(OUT/"hls-countdown.png"))
   date=page.locator("#air-updated").inner_text();assert re.search(r"Обновлено: \d\d\.\d\d\.\d{4}, \d\d:\d\d:\d\d МСК",date)
   page.reload();expect(note).to_be_visible();assert not page.locator("#update-success").evaluate("(e)=>e.open")
   report["checks"].append("Verified success modal lasts 3 seconds, does not repeat after reload; HLS countdown runs and installation date includes date/time in Moscow")
   state["hls"]={"ready":False,"remaining_seconds":200,"advancing":False}
   page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
   expect(note).to_contain_text("3:20");page.wait_for_timeout(1300);expect(note).to_contain_text("3:20")
   state["last_checked"]+=100;page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
   assert page.locator("#air-updated").inner_text()==date
   state["hls"]["ready"]=True;page.evaluate("document.dispatchEvent(new Event('visibilitychange'))");expect(note).not_to_be_visible()
   report["checks"].append("Countdown freezes with paused/offline audio, disappears only after server readiness; check timestamp never changes installed date")
   state.update(stage="idle",available_version="0.6.4")
   page.set_viewport_size({"width":1440,"height":1000});page.goto(base+"/admin/settings")
   check=page.locator("#update-check");expect(check).to_be_enabled()
   assert check.bounding_box()["x"]>page.locator("#radio-form").bounding_box()["x"]+page.locator("#radio-form").bounding_box()["width"]
   expect(page.locator("#stream-hls-link")).to_have_attribute("href",base+"/radio/hls/live.m3u8")
   expect(page.locator("#stream-mp3-link")).to_have_attribute("href",base+"/listen/vachacast/radio.mp3")
   check.click();expect(check).to_be_disabled();assert requests[-1]==("/admin/api/updates/check",None)
   assert not any(x[0].endswith("/apply") for x in requests)
   state.update(last_checked=state["last_checked"]+1)
   page.evaluate("document.dispatchEvent(new Event('visibilitychange'))");expect(check).to_be_enabled()
   page.screenshot(path=str(OUT/"settings-1440.png"))
   page.on("dialog",lambda d:d.accept())
   page.locator("#update-install").click();expect(page.locator("#update-install")).to_be_disabled()
   assert requests[-1]==("/admin/api/updates/apply",{"version":"0.6.4"})
   state.update(stage="failed",last_checked=state["last_checked"]+1,message="Тестовая ошибка: подпись не прошла проверку")
   page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
   expect(page.locator("#update-check-status")).to_contain_text("Тестовая ошибка")
   assert not page.locator("#update-success").evaluate("(e)=>e.open")
   report["checks"].append("Settings card is on the right, current MP3/external HLS links, authenticated explicit check and install requests, failure remains a failure")
   page.set_viewport_size({"width":390,"height":1000});page.reload();expect(check).to_be_enabled()
   assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
   page.screenshot(path=str(OUT/"settings-390.png"))
   state.update(enabled=False,stage="idle",available_version=None)
   page.evaluate("document.dispatchEvent(new Event('visibilitychange'))");expect(check).to_be_disabled()
   expect(page.locator("#update-check-status")).to_contain_text("не подключены")
   assert not errors,errors
   report.update(passed=True,javascript_errors=errors)
   browser.close()
 finally:
  server.shutdown();(OUT/"browser-report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
 print(json.dumps(report,ensure_ascii=True))
if __name__=="__main__":main()
