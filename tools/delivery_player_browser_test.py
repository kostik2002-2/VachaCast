"""Actual browser/audio delivery tests against a disposable synthetic HLS archive."""
import argparse,json,mimetypes,os,tarfile,tempfile,threading,traceback
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
HTML='''<!doctype html><meta charset="utf-8"><title>Delivery fixture</title><audio id="live-audio" muted></audio><button id="live-play">Play</button><button id="stop">Stop</button><p id="live-status"></p><script src="/js/hls.min.js"></script><script src="/js/playback-view.js"></script><script src="/js/segment-cache.js"></script><script src="/js/stream-playback.js"></script><script>document.querySelector('#live-play').onclick=()=>VachaCastPlayback.play().catch(e=>document.querySelector('#live-status').textContent=e.message);document.querySelector('#stop').onclick=()=>VachaCastPlayback.stop();</script>'''
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--executable',type=Path,required=True);ap.add_argument('--fixture',type=Path,default=ROOT/'private/hls-player-fixture.tar.gz');a=ap.parse_args()
 report={'passed':False};print('stage: preparing fixture',flush=True);policy={'mode':'mp3','revision':0,'ready':True};counts={'mp3':0};errors=[];navigations=[];navigation_requests=[]
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='delivery-player-') as d:
  lab=Path(d)
  with tarfile.open(a.fixture,'r:gz') as tar:
   for member in tar.getmembers():
    assert member.isfile() and '/' not in member.name and '\\' not in member.name and member.size<400000
    (lab/member.name).write_bytes(tar.extractfile(member).read())
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_GET(self):
    path=self.path.split('?',1)[0];data=None;mime='application/octet-stream'
    if path=='/':data=HTML.encode();mime='text/html; charset=utf-8'
    elif path=='/api/playback':data=json.dumps({'settings':{'mode':policy['mode'],'revision':policy['revision']},'delay_seconds':600 if policy['mode']=='hls' else 0,'mp3':'/listen/vachacast/radio.mp3','hls':'/hls/live.m3u8','published_hls_seconds':720.9795,'ready':policy['ready']}).encode();mime='application/json'
    elif path.startswith('/js/') and path.rsplit('/',1)[1] in ['hls.min.js','playback-view.js','segment-cache.js','stream-playback.js']:
     name=path.rsplit('/',1)[1];source=ROOT/('site/js/hls.min.js' if name=='hls.min.js' else 'tools/'+name);data=source.read_bytes();mime='application/javascript'
    elif path.startswith('/hls/') and '/' not in path[5:]:
     p=lab/path[5:]
     if p.exists():data=p.read_bytes();mime='application/vnd.apple.mpegurl' if p.suffix=='.m3u8' else 'audio/mpeg'
    elif path=='/listen/vachacast/radio.mp3':counts['mp3']+=1;data=next(lab.glob('*.mp3')).read_bytes();mime='audio/mpeg'
    if data is None:self.send_error(404);return
    self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers()
    try:self.wfile.write(data)
    except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
  server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{server.server_port}'
  try:
   print('stage: starting browser',flush=True)
   with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=str(a.executable.resolve()),headless=True)
    try:
     ctx=browser.new_context();page=ctx.new_page();cdp=ctx.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Page.enable');cdp.on('Page.frameRequestedNavigation',lambda e:navigation_requests.append({'requested':e}));cdp.on('Network.requestWillBeSent',lambda e:navigation_requests.append({'url':e.get('request',{}).get('url'),'initiator':e.get('initiator')}) if e.get('type')=='Document' else None);page.on('pageerror',lambda e:errors.append(str(e)));page.on('framenavigated',lambda f:navigations.append(f.url) if f==page.main_frame else None);page.goto(base);page.wait_for_timeout(2000);page.wait_for_function('window.VachaCastPlayback?.policy()?.mode==="mp3"');assert page.get_by_role('combobox').count()==0 and page.locator('#vachacast-lab-controls').count()==0
     page.locator('#live-play').click();page.wait_for_function('!document.querySelector("audio").paused && document.querySelector("audio").currentTime>.3');assert counts['mp3']==1
     print('stage: MP3 played',flush=True);policy.update(mode='hls',revision=1,ready=False);page.evaluate('VachaCastPlayback.refresh()');page.wait_for_function('VachaCastPlayback.state.mode==="hls" && VachaCastPlayback.state.waiting');assert page.locator('audio').get_attribute('src') is None;expect(page.locator('#live-status')).to_contain_text('Накапливаем');assert counts['mp3']==1
     print('stage: cold HLS waited',flush=True);policy.update(ready=True);page.evaluate('VachaCastPlayback.refresh()');page.wait_for_function('!document.querySelector("audio").paused && document.querySelector("audio").currentTime>110',timeout=30000)
     print('stage: HLS played',flush=True)
     try:page.wait_for_function('VachaCastPlayback.state.reserveAhead>570',timeout=20000)
     finally:report['debug']=page.evaluate('({state:VachaCastPlayback.state,policy:VachaCastPlayback.policy(),time:document.querySelector("audio").currentTime,edge:window.VachaCastHls?.latestLevelDetails?.edge,buffered:Array.from({length:document.querySelector("audio").buffered.length},(_,i)=>[document.querySelector("audio").buffered.start(i),document.querySelector("audio").buffered.end(i)])})')
     measured=page.evaluate('({time:document.querySelector("audio").currentTime,edge:VachaCastHls.latestLevelDetails.edge,lag:VachaCastHls.latestLevelDetails.edge-document.querySelector("audio").currentTime,reserve:VachaCastPlayback.state.reserveAhead,bytes:VachaCastPlayback.state.cacheBytes})');assert 585<measured['lag']<610 and measured['bytes']<=40*1024*1024,measured;assert counts['mp3']==1
     page.locator('#stop').click();page.wait_for_function('document.querySelector("audio").paused');policy.update(mode='mp3',revision=2);page.evaluate('VachaCastPlayback.refresh()');assert page.evaluate('document.querySelector("audio").paused') and counts['mp3']==1
     page.locator('#live-play').click();page.wait_for_function('!document.querySelector("audio").paused && document.querySelector("audio").currentTime>.3');assert counts['mp3']==2
     page.locator('#stop').click();policy.update(mode='hls',revision=3);page.evaluate('VachaCastPlayback.refresh()');page.evaluate('window.Hls.isSupported=()=>false;HTMLMediaElement.prototype.canPlayType=()=>""');page.locator('#live-play').click();expect(page.locator('#live-status')).to_contain_text('не поддерживает');assert counts['mp3']==2
     assert not errors,errors;report.update(passed=True,browser_version=browser.version,no_selector=True,mp3_playback=True,cold_hls_waits=True,no_silent_mp3_fallback=True,hls_playback=True,target_delay_seconds=600,measured=measured,compressed_reserve=True,stopped_player_does_not_autoplay=True,policy_changes=True,unsupported_browser_error=True,errors=errors)
    except Exception:
     try:report['error_state']=page.evaluate('({url:location.href,state:window.VachaCastPlayback?.state,policy:window.VachaCastPlayback?.policy(),time:document.querySelector("audio").currentTime,src:document.querySelector("audio").getAttribute("src"),paused:document.querySelector("audio").paused,error:document.querySelector("audio").error?.message,edge:window.VachaCastHls?.latestLevelDetails?.edge})')
     except Exception:pass
     raise
    finally:browser.close()
  except Exception:report['error']=traceback.format_exc();report['navigations']=navigations;report['navigation_requests']=navigation_requests
  finally:server.shutdown();server.server_close()
 (ROOT/'private/delivery-player-browser.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report),flush=True)
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
