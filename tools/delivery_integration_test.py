"""Real HTTP/Icecast schedule compensation on disposable synthetic audio only."""
import argparse,hashlib,http.cookiejar,io,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def port():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--icecast',type=Path,required=True);ap.add_argument('--warmup',action='store_true');a=ap.parse_args()
 (ROOT/'private').mkdir(exist_ok=True);lab=Path(tempfile.mkdtemp(dir=ROOT/'private',prefix='delivery-http-'));data=lab/'data';hp,ip=port(),port();base=f'http://127.0.0.1:{hp}'
 password=secrets.token_hex(24);source=secrets.token_hex(24);env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{hp}','VACHACAST_ICECAST':f'127.0.0.1:{ip}','VACHACAST_SOURCE_PASSWORD':source,'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','RUST_LOG':'info'}
 ids=[]
 for i,(freq,duration) in enumerate([(330,10),(880,10),(550,4)]):
  path=lab/f'{i}.mp3';subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'sine=frequency={freq}:duration={duration}','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k',str(path)],check=True)
  r=subprocess.run([str(a.binary.resolve()),'import',str(path)],env=env,check=True,capture_output=True,text=True);ids.append(json.loads(r.stdout.strip().splitlines()[-1])['id'])
 with sqlite3.connect(data/'vachacast.sqlite3') as db:
  db.executemany('INSERT INTO playlist_tracks VALUES(?,?)',[('main',i) for i in ids[:2]]);db.executemany('INSERT INTO queue(track_id) VALUES(?)',[(ids[i%2],) for i in range(10)])
 before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (data/'library').glob('*.mp3')}
 resources=a.icecast.resolve().parent.parent/'share/icecast2';cfg=lab/'icecast.xml';cfg.write_text(f'<icecast><location>Delivery test</location><admin>test@example.invalid</admin><hostname>localhost</hostname><limits><clients>10</clients><sources>2</sources><source-timeout>8</source-timeout></limits><authentication><source-password>{source}</source-password><relay-password>{source}</relay-password><admin-user>admin</admin-user><admin-password>{source}</admin-password></authentication><listen-socket><port>{ip}</port><bind-address>127.0.0.1</bind-address></listen-socket><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
 ilog=(lab/'ice.log').open('wb');elog=(lab/'engine.log').open('wb');ice=subprocess.Popen([str(a.icecast.resolve()),'-c',str(cfg)],stdout=ilog,stderr=ilog);engine=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=elog,stderr=elog)
 jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));csrf='';report={'passed':False}
 def req(path,body=None,status=200,headers=None,anonymous=False,raw=False):
  h={'content-type':'application/json','x-vachacast-csrf':csrf};h.update(headers or {});q=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),h)
  try:r=urllib.request.urlopen(q,timeout=10) if anonymous else client.open(q,timeout=10)
  except urllib.error.HTTPError as e:r=e
  data=r.read();assert r.status==status,(path,r.status,data[:250]);return data if raw else json.loads(data) if data else None
 def mode(value):
  s=req('/admin/api/playback')['settings'];return req('/admin/api/playback',{'mode':value,'revision':s['revision']})
 try:
  until=time.monotonic()+20
  while True:
   try:req('/api/status');break
   except OSError:assert time.monotonic()<until;time.sleep(.05)
  csrf=req('/admin/api/login',{'password':password})['csrf'];assert req('/api/playback',anonymous=True)['settings']=={'mode':'mp3','revision':0}
  req('/admin/api/playback',status=401,anonymous=True);req('/admin/api/playback',{'mode':'hls','revision':0},403,{'x-vachacast-csrf':''});req('/admin/api/playback',{'mode':'hls','revision':0},403,{'Origin':'https://evil.invalid'});req('/admin/api/playback',{'mode':'other','revision':0},422,raw=True)
  mode('hls');req('/admin/api/playback',{'mode':'mp3','revision':0},409)
  policy=req('/api/playback',anonymous=True);assert policy['delay_seconds']==600 and not policy['ready']
  p=req('/admin/api/playlists',{'name':'Scheduled podcast'},201)['playlist'];identifier=p['id']
  req('/admin/api/playlists/'+identifier+'/tracks',{'revision':0,'ids':[ids[2]],'action':'move'},204)
  path='/admin/api/playlists/'+identifier+'/settings'
  saved=req(path)['settings'];nominal=int(time.time())+606;saved.update(enabled=True,schedule_at=nominal,interrupt=True);req(path,saved,204)
  assert req(path)['settings']['schedule_at']==nominal and req(path)['schedule_server_at']==nominal-600
  started=None;until=time.monotonic()+15
  while time.monotonic()<until:
   current=req('/admin/api/air')['current']
   if current and current['reason']=='scheduled':started=current;break
   time.sleep(.05)
  assert started and abs(started['started_at']-(nominal-600))<.4,started
  assert req(path)['settings']['schedule_status']=='played';mode('mp3');mode('hls');assert req(path)['settings']['schedule_at']==nominal
  time.sleep(4.3)
  # After-end retains the full preceding track instead of applying an interrupt.
  current=req('/admin/api/air')['current'];after_nominal=int(time.time())+602
  s=req(path)['settings'];s.update(schedule_at=after_nominal,interrupt=False);req(path,s,204)
  next_start=None;until=time.monotonic()+15
  while time.monotonic()<until:
   item=req('/admin/api/air')['current']
   if item and item['reason']=='scheduled' and item['play_id']!=started['play_id']:next_start=item;break
   time.sleep(.05)
  assert next_start and next_start['started_at']>=after_nominal-600
  assert abs(next_start['started_at']-(current['started_at']+current['track']['duration']))<.4,(current,next_start)
  # New HLS dates inside the compensation window are rejected; no date changes.
  old=req(path)['settings'];bad={**old,'schedule_at':int(time.time())+300};req(path,bad,400);assert req(path)['settings']==old
  mode('mp3');s=req(path)['settings'];s['schedule_at']=int(time.time())+300;req(path,s,204)
  old_mode=req('/admin/api/playback')['settings'];req('/admin/api/playback',{'mode':'hls','revision':old_mode['revision']},409);assert req('/admin/api/playback')['settings']==old_mode
  s=req(path)['settings'];s['schedule_at']=int(time.time())+1200;req(path,s,204);mode('hls')
  # Authenticated SQLite export includes policy and nominal time unchanged.
  backup=lab/'backup.sqlite3';backup.write_bytes(req('/admin/api/backup',{},raw=True))
  with sqlite3.connect(backup) as db:
   assert db.execute('PRAGMA user_version').fetchone()[0]==10 and db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
   assert db.execute('SELECT mode FROM delivery_settings').fetchone()[0]=='hls'
   assert db.execute('SELECT schedule_at FROM playlist_settings WHERE playlist_id=?',(identifier,)).fetchone()[0]==s['schedule_at']
  decode=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',base+'/hls/live.m3u8','-t','2','-f','null','-'],capture_output=True,timeout=15);assert decode.returncode==0,decode.stderr
  if a.warmup:
   until=time.monotonic()+620;last=0
   while time.monotonic()<until:
    policy=req('/api/playback')
    if policy['ready']:break
    assert policy['published_hls_seconds']<606.01
    if time.monotonic()-last>30:print(json.dumps({'warmup_seconds':policy['published_hls_seconds']}),flush=True);last=time.monotonic()
    time.sleep(2)
   assert policy['ready'] and policy['published_hls_seconds']>=606
   report['actual_realtime_hls_warmup_seconds']=policy['published_hls_seconds']
  assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (data/'library').glob('*.mp3')}
  assert 'engine_retry' not in (lab/'engine.log').read_text()
  report.update(passed=True,session_csrf_origin_guards=True,cas_conflict=True,interrupt_offset_seconds=nominal-started['started_at'],after_end_offset_rule=True,nominal_dates_preserved=True,played_events_not_rearmed=True,near_cutover_rejected=True,cold_hls_not_ready=True,backup_schema10=True,originals_unchanged=True,hls_decode=True)
 finally:
  engine.terminate();engine.wait(timeout=10);ice.terminate();ice.wait(timeout=10);ilog.close();elog.close();(ROOT/'private/delivery-integration.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
if __name__=='__main__':main()
