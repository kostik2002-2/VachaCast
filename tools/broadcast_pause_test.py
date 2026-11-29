"""Own synthetic stream: durable global pause, frame continuity, HTTP protection and browser controls."""
import argparse,http.cookiejar,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request,hashlib
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from playlist_settings_test import frames,port
ROOT=Path(__file__).resolve().parents[1]
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--icecast',type=Path,required=True);ap.add_argument('--executable',type=Path,required=True);a=ap.parse_args()
 (ROOT/'private').mkdir(exist_ok=True);report={'passed':False,'checks':[]};processes=[]
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='pause-test-') as d:
  lab=Path(d);data=lab/'data';password=secrets.token_hex(24);source_password=secrets.token_hex(24);http_port,ice_port=port(),port();base=f'http://127.0.0.1:{http_port}'
  env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{http_port}','VACHACAST_ICECAST':f'127.0.0.1:{ice_port}','VACHACAST_SOURCE_PASSWORD':source_password,'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','RUST_LOG':'info'}
  (lab/'site').mkdir();(lab/'site/index.html').write_text('<title>Test player</title>Own isolated player')
  originals=[]
  for i,duration in enumerate([90,95,1]):
   p=lab/f'{i}.mp3';subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'sine=frequency={220+137*i}:duration={duration}','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-metadata',f'artist=Pause test {i}','-metadata',f'title=Pause synthetic {i}',str(p)],check=True,capture_output=True)
   subprocess.run([str(a.binary.resolve()),'import',str(p)],env=env,check=True,capture_output=True);originals.append(p)
  with sqlite3.connect(data/'vachacast.sqlite3') as c:
   ids=[c.execute('SELECT track_id FROM track_sources WHERE filename=?',(p.name,)).fetchone()[0] for p in originals]
   c.executemany('INSERT INTO playlist_tracks VALUES(?,?)',[('main',i) for i in ids[:2]])
  resources=a.icecast.resolve().parent.parent/'share/icecast2';cfg=lab/'icecast.xml'
  cfg.write_text(f'<icecast><location>Pause lab</location><admin>lab@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><source-timeout>5</source-timeout><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{source_password}</source-password><relay-password>{secrets.token_hex(24)}</relay-password><admin-user>admin</admin-user><admin-password>{secrets.token_hex(24)}</admin-password></authentication><listen-socket><port>{ice_port}</port><bind-address>127.0.0.1</bind-address></listen-socket><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot><pidfile>{lab}/icecast.pid</pidfile></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
  log=(lab/'ice.log').open('wb');processes.append(subprocess.Popen([str(a.icecast.resolve()),'-c',str(cfg)],stdout=log,stderr=log))
  jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));csrf=''
  def request(path,body=None,status=200,headers=None,anonymous=False):
   h={'content-type':'application/json','x-vachacast-csrf':csrf};h.update(headers or {})
   req=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),h)
   try:r=(urllib.request if anonymous else client).urlopen(req,timeout=5) if anonymous else client.open(req,timeout=5)
   except urllib.error.HTTPError as e:r=e
   raw=r.read();assert r.status==status,(path,r.status,raw[:200]);return json.loads(raw) if raw else None
  def wait(fn,seconds=12):
   end=time.monotonic()+seconds
   while True:
    v=fn()
    if v:return v
    assert time.monotonic()<end,'wait timeout';time.sleep(.05)
  def start():
   f=(lab/f'engine-{len(processes)}.log').open('wb');p=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=f,stderr=f);processes.append(p)
   def ready():
    assert p.poll() is None
    try:return request('/api/status')
    except OSError:return None
   wait(ready);return p
  def control(paused):
   old=request('/admin/api/broadcast')['broadcast'];return request('/admin/api/broadcast',{'paused':paused,'revision':old['revision']})['broadcast']
  def sql(text):
   with sqlite3.connect(data/'vachacast.sqlite3') as c:return c.execute(text).fetchall()
  captures=[]
  def collect():
   files=sorted((data/'hls').glob('*.mp3'),key=lambda p:int(p.stem.split('-')[-1]));
   if files:captures.append(b''.join(b''.join(frames(p.read_bytes())) for p in files))
  try:
   engine=start();request('/admin/api/broadcast',status=401,anonymous=True)
   csrf=request('/admin/api/login',{'password':password})['csrf'];original=request('/admin/api/broadcast')['broadcast'];assert original=={'paused':False,'revision':0}
   request('/admin/api/broadcast',{'paused':True,'revision':0},403,{'x-vachacast-csrf':''});request('/admin/api/broadcast',{'paused':True,'revision':0},403,{'Origin':'https://evil.invalid'})
   wait(lambda:request('/admin/api/air')['current']);time.sleep(7)
   first=request('/admin/api/air')['current'];control(True);paused=request('/admin/api/air');frozen=paused['current_elapsed'];before=sql('SELECT * FROM queue ORDER BY seq');plays=sql('SELECT count(*) FROM plays')[0][0];segments=len(list((data/'hls').glob('*.mp3')))
   assert paused['broadcast']['paused'];assert request('/healthz')['healthy']
   # Longer than Icecast source-timeout: heartbeat must keep this exact play alive.
   time.sleep(12)
   stopped=request('/admin/api/air');assert abs(stopped['current_elapsed']-frozen)<.1,(stopped['current_elapsed'],frozen)
   assert stopped['current']['play_id']==first['play_id'];assert sql('SELECT * FROM queue ORDER BY seq')==before;assert sql('SELECT count(*) FROM plays')[0][0]==plays
   assert len(list((data/'hls').glob('*.mp3')))==segments
   control(False);time.sleep(3);resumed=request('/admin/api/air');assert resumed['current']['play_id']==first['play_id'];assert 2.5<resumed['current_elapsed']-frozen<3.5
   assert request('/api/status')['is_online'];assert request('/admin/api/broadcast',{'paused':False,'revision':0})['broadcast']['revision']==2
   request('/admin/api/broadcast',{'paused':True,'revision':0},409)
   report['checks'].append('Authenticated CSRF/revision control; 12-second pause exceeds source timeout without ending current play, advancing queue/counter/HLS; resume same frame clock and play')
   # Date arrives during pause: event remains pending, consumed once after resume.
   p=request('/admin/api/playlists',{'name':'Scheduled pause fixture'},201)['playlist'];pid=p['id'];request('/admin/api/playlists/'+pid+'/tracks',{'revision':0,'ids':[ids[2]],'action':'move'},204)
   settings=request('/admin/api/playlists/'+pid+'/settings')['settings'];settings.update(enabled=True,schedule_at=int(time.time())+2,interrupt=True);request('/admin/api/playlists/'+pid+'/settings',settings,204)
   control(True);count=sql('SELECT count(*) FROM plays')[0][0];time.sleep(4);assert sql('SELECT count(*) FROM plays')[0][0]==count;assert request('/admin/api/playlists/'+pid+'/settings')['settings']['schedule_status']=='pending'
   control(False);wait(lambda:request('/admin/api/playlists/'+pid+'/settings')['settings']['schedule_status']=='played');wait(lambda:request('/admin/api/air')['current'] and request('/admin/api/air')['current']['reason']=='main');collect()
   report['checks'].append('Schedule stays pending while paused and plays once after resume; MP3/HLS remain available')
   control(True);engine.terminate();engine.wait(timeout=8);jar.clear();engine=start();csrf=request('/admin/api/login',{'password':password})['csrf'];assert request('/admin/api/broadcast')['broadcast']['paused'];n=sql('SELECT count(*) FROM plays')[0][0];time.sleep(2.5);assert sql('SELECT count(*) FROM plays')[0][0]==n;assert request('/healthz')['healthy'];control(False);wait(lambda:request('/admin/api/air')['current']);time.sleep(7)
   report['checks'].append('Paused intent survives restart; no new play until explicit resume; graceful shutdown while paused')
   with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=str(a.executable),headless=True)
    try:
     ctx=browser.new_context(viewport={'width':1440,'height':1000});media=ctx.new_page();air=ctx.new_page();errors=[]
     for page in [media,air]:page.on('pageerror',lambda e:errors.append(str(e)))
     media.goto(base+'/admin');media.locator('#password').fill(password);media.locator('#login-button').click();media.wait_for_url(base+'/admin/air');media.locator('.admin-header-nav a[href="/admin"]').click();expect(media.locator('#workspace')).to_be_visible();air.goto(base+'/admin/air');expect(air.locator('#air-workspace')).to_be_visible()
     air.locator('#air-player').click(position={'x':25,'y':27});air.wait_for_function('()=>!document.querySelector("#air-player").paused && document.querySelector("#air-player").currentTime>.5')
     media.locator('#air-status').click();expect(media.locator('#air-status')).to_have_text('Эфир на паузе');expect(media.locator('#air-status')).to_have_class('btn btn-sm btn-danger');expect(media.locator('#air-status')).to_have_attribute('title','Продолжить эфир');expect(air.locator('#air-live-status')).to_have_text('Эфир на паузе',timeout=12000)
     assert air.locator('#air-player').evaluate('(a)=>a.paused');progress=air.locator('#air-progress').get_attribute('value');air.wait_for_timeout(2300);assert air.locator('#air-progress').get_attribute('value')==progress
     assert air.locator('#air-upcoming').inner_text().count('После продолжения')>0
     air.locator('#air-live-status').click();expect(air.locator('#air-live-status')).to_have_text('Эфир идёт',timeout=10000);expect(media.locator('#air-status')).to_have_text('Эфир идёт',timeout=12000);expect(air.locator('#air-live-status')).to_have_attribute('title','Поставить эфир на паузу')
     air.wait_for_function('()=>!document.querySelector("#air-player").paused',timeout=10000)
     for page in [media,air]:
      for width in [1440,390,320]:
       page.set_viewport_size({'width':width,'height':900});assert page.evaluate('()=>document.documentElement.scrollWidth<=innerWidth')
       if width==1440:assert page.locator('.admin-header-right').bounding_box()['x']>width/2
     with ctx.expect_page() as popup:air.locator('#header-session-actions a').click()
     opened=popup.value;opened.wait_for_load_state();assert opened.url==base+'/';assert opened.evaluate('window.opener===null');opened.close();assert not errors,errors
     report['checks'].append('Both-page right navigation, new-tab player, live red/green toggle and tooltips, cross-tab sync, frozen progress and local audio pause/resume, 1440/390/320 no overflow')
    finally:browser.close()
   time.sleep(3);collect();known={hashlib.sha256(f).digest() for p in originals for f in frames(p.read_bytes())}
   for i,raw in enumerate(captures):
    assert all(hashlib.sha256(f).digest() in known for f in frames(raw));p=lab/f'captured-{i}.mp3';p.write_bytes(raw);decoded=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(p),'-f','null','-'],capture_output=True);assert decoded.returncode==0,decoded.stderr.decode()
   report.update(passed=True,frames=sum(len(frames(x)) for x in captures),source_bytes_unchanged=all((data/'library'/f'{ids[i]}.mp3').read_bytes()==p.read_bytes() for i,p in enumerate(originals)))
  finally:
   for p in reversed(processes):
    if p.poll() is None:p.terminate();p.wait(timeout=10)
   (ROOT/'private/broadcast-pause.json').write_text(json.dumps(report,indent=2))
 print(json.dumps(report,indent=2))
if __name__=='__main__':main()
