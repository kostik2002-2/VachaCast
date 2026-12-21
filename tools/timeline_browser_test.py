"""Real delayed-metadata, cover, pause, seek and offline browser checks."""
import argparse,json,os,subprocess,sys,time,urllib.request
from playwright.sync_api import sync_playwright
from browser_test import ROOT
def main():
 p=argparse.ArgumentParser();p.add_argument('--background',action='store_true');p.add_argument('--url',default='http://127.0.0.1:19880/');p.add_argument('--channel',default='chrome');a=p.parse_args()
 if a.background:
  options={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.DETACHED_PROCESS} if os.name=='nt' else {'start_new_session':True}
  with (ROOT/'private/timeline-browser-run.log').open('wb') as log:proc=subprocess.Popen([sys.executable,str(__file__),'--url',a.url,'--channel',a.channel],cwd=ROOT,stdout=log,stderr=log,**options)
  print(json.dumps({'started':True,'pid':proc.pid}));return
 progress=ROOT/'private/timeline-browser-progress.json';report={'passed':False,'samples':[],'url':a.url,'channel':a.channel}
 def update(stage,**details):progress.write_text(json.dumps({'stage':stage,'at':time.time(),**details},indent=2))
 try:
  with sync_playwright() as p:
   launch={'headless':True,'args':['--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling']}
   if a.channel=='comet':
    from pathlib import Path
    executable=Path(os.environ['COMET_PATH']) if os.environ.get('COMET_PATH') else Path(os.environ['LOCALAPPDATA'])/'Perplexity/Comet/Application/comet.exe'
    assert executable.is_file(),'Comet executable not found'
    launch.update(executable_path=str(executable),headless=False)
   elif a.channel!='chromium':launch['channel']=a.channel
   browser=p.chromium.launch(**launch)
   report['browser_version']=browser.version
   context=browser.new_context(viewport={'width':1440,'height':900});page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(a.url,wait_until='domcontentloaded');page.wait_for_function("document.documentElement.classList.contains('is-ready')",timeout=30000)
   deadline=time.monotonic()+180
   while True:
    text=urllib.request.urlopen(a.url+'hls/live.m3u8',timeout=5).read().decode();seconds=sum(float(x.split(':')[1].split(',')[0]) for x in text.splitlines() if x.startswith('#EXTINF'))
    update('waiting_window',seconds=seconds)
    if seconds>=145:break
    assert time.monotonic()<deadline,'Window did not reach 145 s';page.wait_for_timeout(2000)
   page.select_option('#engine-mode','hls')
   page.wait_for_function("VachaCastPlaybackView.debug()?.cover_cached&&VachaCastTest.bufferAhead>125",timeout=45000)
   def presentation():
    page.wait_for_function("""()=>{const s=VachaCastPlaybackView.snapshot().now_playing.song,img=document.querySelector('#draggable-cover > img'),d=VachaCastPlaybackView.debug(),parts=document.querySelector('#stitch-elapsed').textContent.split(':').map(Number),shown=parts[0]*60+parts[1];return d?.cover_cached&&Math.abs(shown-d.elapsed)<1.2&&img.currentSrc===s.art&&img.complete&&img.naturalWidth>0&&document.querySelector('#live-title').textContent===[s.artist,s.title].join(' — ')}""",timeout=4000)
    return page.evaluate("""()=>({meta:VachaCastPlaybackView.debug(),shown:document.querySelector('#live-title').textContent,cover:document.querySelector('#draggable-cover > img').currentSrc,progress:document.querySelector('#stitch-elapsed').textContent,buffer:VachaCastTest.bufferAhead,time:document.querySelector('audio').currentTime,status:document.querySelector('#live-status').textContent})""")
   def verify_audio():
    # Measure decoded browser audio, independently of the ID3 song labels.
    measured=page.evaluate("""()=>{const a=window.RadioVachaCastAuroraAnalyser;if(!a)throw Error('No browser audio analyser');a.fftSize=32768;a.smoothingTimeConstant=0;const bins=new Float32Array(a.frequencyBinCount);a.getFloatFrequencyData(bins);let peak=Math.ceil(150*a.fftSize/a.context.sampleRate);for(let i=peak+1;i<Math.floor(650*a.fftSize/a.context.sampleRate);i++)if(bins[i]>bins[peak])peak=i;return {hz:peak*a.context.sampleRate/a.fftSize,db:bins[peak],title:VachaCastPlaybackView.debug().title}}""")
    expected=int(measured['title'].split()[-2]);assert measured['db']>-60 and abs(measured['hz']-expected)<4,measured
    return measured
   page.wait_for_function('window.RadioVachaCastAuroraAnalyser?.context.state==="running"',timeout=10000)
   page.evaluate('RadioVachaCastAuroraAnalyser.fftSize=32768');page.wait_for_timeout(800)
   first=presentation();report['delayed_first']=first;report['audio_frequency']=[verify_audio()]
   live=json.load(urllib.request.urlopen(a.url+'api/nowplaying'))
   played=page.evaluate('VachaCastPlaybackView.snapshot().now_playing.played_at');assert played<live['now_playing']['played_at']-10
   page.locator('#live-play').click();page.wait_for_timeout(1100);paused=presentation();assert page.locator('audio').evaluate('a=>a.paused')
   page.wait_for_timeout(2000);still=presentation();assert abs(still['time']-paused['time'])<.1 and still['progress']==paused['progress'];report['pause_frozen']=True
   page.locator('#live-play').click();page.wait_for_function("!document.querySelector('audio').paused",timeout=5000)
   for _ in range(2):
    target=page.evaluate("()=>{const d=VachaCastPlaybackView.debug();return document.querySelector('audio').currentTime+d.duration-d.elapsed+1.0}")
    previous=page.evaluate('VachaCastPlaybackView.debug().play_id');page.locator('audio').evaluate('(a,t)=>a.currentTime=t',target)
    page.wait_for_function('previous=>VachaCastPlaybackView.debug()?.play_id!==previous',arg=previous,timeout=15000)
    report.setdefault('seek_forward',[]).append(presentation())
    page.wait_for_timeout(800);report['audio_frequency'].append(verify_audio())
   page.locator('audio').evaluate('(a,t)=>a.currentTime=t',first['time']+1)
   page.wait_for_function('id=>VachaCastPlaybackView.debug()?.play_id===id',arg=first['meta']['play_id'],timeout=15000)
   report['seek_back']=presentation();assert abs(report['seek_back']['meta']['elapsed']-first['meta']['elapsed']-1)<2
   page.wait_for_timeout(800);report['audio_frequency'].append(verify_audio())
   page.wait_for_function('VachaCastTest.bufferAhead>110',timeout=30000)
   start=presentation();offline_wall=time.time()*1000;context.set_offline(True);started=time.monotonic();plays=set()
   while time.monotonic()-started<100:
    page.wait_for_timeout(min(2000,max(1,(100-(time.monotonic()-started))*1000)))
    state=presentation();plays.add(state['meta']['play_id']);report['samples'].append(state);update('offline',elapsed=time.monotonic()-started,current=state)
   after=presentation();elapsed=time.monotonic()-started
   assert after['time']-start['time']>=elapsed-2 and len(plays)>=3,(start,after,len(plays))
   events=page.evaluate('VachaCastTest.events');assert not any(e['name'] in ['waiting','error','ended'] and e['wall']>=offline_wall for e in events),events
   report['offline']={'elapsed_seconds':elapsed,'audio_advance':after['time']-start['time'],'distinct_plays':len(plays),'before':start,'after':after}
   report['audio_frequency'].append(verify_audio())
   context.set_offline(False);page.wait_for_timeout(12000);report['recovered']=presentation();assert report['recovered']['time']>after['time']+10
   page.select_option('#engine-mode','direct');page.wait_for_function("!document.querySelector('audio').paused&&document.querySelector('audio').currentSrc.includes('/listen/vachacast/radio.mp3')",timeout=20000)
   page.wait_for_function("document.querySelector('#draggable-cover > img').currentSrc.includes('/api/station/')",timeout=10000)
   report['direct_restored']=True;report['page_errors']=errors;assert not errors,errors
   report['passed']=True;browser.close()
 except Exception as e:report['error']=str(e)
 (ROOT/'private/timeline-browser.json').write_text(json.dumps(report,indent=2));update('completed',passed=report['passed'],error=report.get('error'))
 print(json.dumps({k:v for k,v in report.items() if k!='samples'}))
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
