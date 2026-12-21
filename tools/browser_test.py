"""Real Chromium playback tests. Screenshots and reports stay private."""
import argparse,json,sys,time,subprocess,os,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
def api(url):
 with urllib.request.urlopen(url,timeout=5) as r:return json.load(r)
def state(page):
 return page.evaluate('''()=>{const a=document.querySelector('audio');return {time:a.currentTime,paused:a.paused,readyState:a.readyState,error:a.error?.message||null,src:a.currentSrc,bufferAhead:window.VachaCastTest?.bufferAhead||0,mediaBufferAhead:window.VachaCastTest?.mediaBufferAhead||0,reserveAhead:window.VachaCastTest?.reserveAhead||0,cacheBytes:window.VachaCastTest?.cacheBytes||0,events:window.VachaCastTest?.events||[]}}''')
def main():
 parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['smoke','offline','background','status']);parser.add_argument('--url',default='http://127.0.0.1:19880/');parser.add_argument('--channel',default='chrome');parser.add_argument('--offline-seconds',type=int,default=600);a=parser.parse_args()
 private=ROOT/'private';private.mkdir(exist_ok=True);progress=private/'browser-progress.json'
 if a.mode=='background':
  assert os.name=='nt','Use foreground mode outside Windows'
  with (private/'offline-run.log').open('wb') as log:p=subprocess.Popen([sys.executable,str(Path(__file__)),'offline','--url',a.url,'--channel',a.channel,'--offline-seconds',str(a.offline_seconds)],stdout=log,stderr=log,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.DETACHED_PROCESS)
  print(json.dumps({'started':True,'pid':p.pid}));return
 if a.mode=='status':print(progress.read_text() if progress.exists() else 'No progress');return
 report={'mode':a.mode,'url':a.url,'started':time.time(),'passed':False}
 def update(stage,**details):progress.write_text(json.dumps({'stage':stage,'at':time.time(),**details},indent=2))
 try:
  with sync_playwright() as p:
   launch={'headless':True,'args':['--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling','--disable-renderer-backgrounding']}
   if a.channel=='chromium':launch['executable_path']='/usr/bin/chromium'
   else:launch['channel']=a.channel
   browser=p.chromium.launch(**launch)
   context=browser.new_context(viewport={'width':1440,'height':900});page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   response=page.goto(a.url,wait_until='domcontentloaded',timeout=30000);assert response.status==200
   page.wait_for_function("document.documentElement.classList.contains('is-ready')&&document.querySelector('#startup-loader').hidden",timeout=30000)
   page.wait_for_function("!document.querySelector('audio').paused&&document.querySelector('audio').currentTime>1",timeout=20000)
   info=page.evaluate("""()=>({cards:document.querySelectorAll('.cover').length,cover:document.querySelector('#draggable-cover > img').currentSrc,artist:document.querySelector('#draggable-cover .track-artist').textContent,title:document.querySelector('#draggable-cover .track-title').textContent,loaded:[...document.querySelectorAll('.cover > img')].every(i=>i.complete&&i.naturalWidth>0),overflow:document.documentElement.scrollWidth>innerWidth})""")
   assert info['cards']==5 and info['loaded'] and any(s in info['cover'] for s in ['/covers/','/api/station/']) and not info['overflow'],info
   report['desktop']=info;report['direct']=state(page);assert not errors,errors
   if a.mode=='smoke':
    page.screenshot(path=str(private/'prototype-desktop.png'))
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(1000)
    report['mobile_layout']=page.evaluate('({width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,cards:document.querySelectorAll(".cover").length})');assert not report['mobile_layout']['overflow']
    page.screenshot(path=str(private/'prototype-mobile.png'))
    page.select_option('#engine-mode','hls');page.wait_for_timeout(3000)
    page.wait_for_function("VachaCastTest.mode==='hls'&&!document.querySelector('audio').paused&&document.querySelector('audio').currentTime>1",timeout=30000)
    first=state(page);page.wait_for_timeout(12000);last=state(page);assert last['time']-first['time']>10 and last['error'] is None,(first,last)
    report['hls']={'first':first,'last':last};report['page_errors']=errors;assert not errors,errors
   else:
    # Do not play during server-window accumulation: playing live cannot create
    # a ten-minute reserve when future audio has not been published yet.
    page.locator('audio').evaluate('a=>a.pause()')
    deadline=time.monotonic()+900
    while True:
     text=urllib.request.urlopen(a.url+'hls/live.m3u8',timeout=5).read().decode()
     seconds=sum(float(line.split(':')[1].split(',')[0]) for line in text.splitlines() if line.startswith('#EXTINF'))
     update('waiting_for_server_window',server_window_seconds=seconds,required=680)
     if seconds>=680:break
     assert time.monotonic()<deadline,'Server window did not grow'
     page.wait_for_timeout(5000)
    page.select_option('#engine-mode','hls');deadline=time.monotonic()+120
    while state(page)['bufferAhead']<a.offline_seconds+30:
     current=state(page);update('loading_client_buffer',**current)
     assert time.monotonic()<deadline,('Browser did not buffer enough',current)
     page.wait_for_timeout(2000)
    before=state(page);assert not before['paused'];update('offline_started',before=before)
    context.set_offline(True);started=time.monotonic();samples=[]
    while time.monotonic()-started<a.offline_seconds:
     page.wait_for_timeout(min(10000,max(1,(a.offline_seconds-(time.monotonic()-started))*1000)))
     current=state(page);samples.append({'elapsed':time.monotonic()-started,**current});update('offline',elapsed=time.monotonic()-started,before=before,current=current)
    after=state(page);elapsed=time.monotonic()-started
    assert after['time']-before['time']>=elapsed-3,(before,after,elapsed)
    # Record any rebuffer after the disconnect; no silent fallback to MP3.
    assert after['src'].startswith('blob:') and not after['paused'] and after['error'] is None,after
    assert not any(e['name'] in ['waiting','error','ended'] and e['wall']>=time.time()*1000-elapsed*1000 for e in after['events']),after
    context.set_offline(False);page.wait_for_timeout(15000);recovered=state(page)
    assert recovered['time']>after['time']+12 and recovered['bufferAhead']>after['bufferAhead']+5,recovered
    report['offline']={'requested_seconds':a.offline_seconds,'elapsed_seconds':elapsed,'before':before,'after':after,'recovered':recovered,'samples':samples}
   report['passed']=True;browser.close()
 except Exception as e:report['error']=str(e)
 report['ended']=time.time();(private/f'browser-{a.mode}.json').write_text(json.dumps(report,indent=2));update('completed',passed=report['passed'],error=report.get('error'))
 print(json.dumps(report))
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
