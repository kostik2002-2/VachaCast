"""Actual isolated Icecast/FFmpeg transitions; generated tones only, never an owner station."""
import argparse,hashlib,http.cookiejar,json,os,secrets,socket,sqlite3,subprocess,tempfile,threading,time,urllib.error,urllib.request
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
def port():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def frames(data):
 result=[];i=0
 while i+4<=len(data):
  if data[i:i+3]==b'ID3' and i+10<=len(data):i+=10+sum((data[i+6+j]&127)<<(7*(3-j)) for j in range(4));continue
  h=int.from_bytes(data[i:i+4],'big')
  if h>>21!=2047 or (h>>19)&3!=3 or (h>>17)&3!=1 or (h>>12)&15!=14 or (h>>10)&3!=0:i+=1;continue
  n=144*320000//44100+((h>>9)&1)
  if i+n>len(data):break
  frame=data[i:i+n];i+=n
  if frame[36:40] not in [b'Info',b'Xing']:result.append(frame)
 return result

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--icecast',type=Path,required=True);ap.add_argument('--seconds',nargs='+',type=int,default=[0,1,2,3]);ap.add_argument('--controls',action='store_true');ap.add_argument('--smart',action='store_true');ap.add_argument('--starts',type=int,default=3);a=ap.parse_args()
 (ROOT/'private').mkdir(exist_ok=True);report={'passed':False,'modes':[]}
 if a.smart and (a.controls or a.starts<3):
  ap.error("Smart exercise needs at least three tracks and separate manual controls")
 for fade in a.seconds:
  lab=Path(tempfile.mkdtemp(dir=ROOT/'private',prefix=f'transition-{fade}-'));data=lab/'data';hp,ip=port(),port();base=f'http://127.0.0.1:{hp}'
  password=secrets.token_hex(24);source=secrets.token_hex(24);env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{hp}','VACHACAST_ICECAST':f'127.0.0.1:{ip}','VACHACAST_SOURCE_PASSWORD':source,'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','RUST_LOG':'info'}
  originals=[];ids=[]
  for i,freq in enumerate([330,880,550] if a.controls else [330,880]):
   envelope=['-af','afade=t=in:d=3,afade=t=out:st=7:d=3,adelay=500:all=1,apad=pad_dur=0.5'] if a.smart else []
   path=lab/f'{i}.mp3';subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'sine=frequency={freq}:duration=10',*envelope,'-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-metadata',f'artist=Transition{i}','-metadata',f'title=Tone{i}',str(path)],check=True)
   item=subprocess.run([str(a.binary.resolve()),'import',str(path)],env=env,check=True,capture_output=True,text=True);ids.append(json.loads(item.stdout.strip().splitlines()[-1])['id']);originals.append(path)
  with sqlite3.connect(data/'vachacast.sqlite3') as db:
   db.executemany('INSERT INTO playlist_tracks VALUES(?,?)',[('main',i) for i in ids[:2]]);db.executemany('INSERT INTO queue(track_id) VALUES(?)',[(ids[i%2],) for i in range(12)]);db.execute('UPDATE audio_settings SET transition_seconds=?',(fade,))
   if a.smart:db.execute('INSERT INTO smart_transitions VALUES(1)')
  before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (data/'library').glob('*.mp3')}
  resources=a.icecast.resolve().parent.parent/'share/icecast2';cfg=lab/'icecast.xml';cfg.write_text(f'<icecast><location>Transition lab</location><admin>test@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><source-timeout>8</source-timeout><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{source}</source-password><relay-password>{source}</relay-password><admin-user>admin</admin-user><admin-password>{source}</admin-password></authentication><listen-socket><port>{ip}</port><bind-address>127.0.0.1</bind-address></listen-socket><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
  ilog=(lab/'ice.log').open('wb');elog=(lab/'engine.log').open('wb');ice=subprocess.Popen([str(a.icecast.resolve()),'-c',str(cfg)],stdout=ilog,stderr=ilog);engine=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=elog,stderr=elog)
  jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));csrf='';recording=bytearray();finish=threading.Event();capture_errors=[]
  def req(path,body=None,status=200,headers=None,anonymous=False):
   h={'content-type':'application/json','x-vachacast-csrf':csrf};h.update(headers or {});q=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),h)
   try:r=urllib.request.urlopen(q,timeout=10) if anonymous else client.open(q,timeout=10)
   except urllib.error.HTTPError as e:r=e
   raw=r.read();assert r.status==status,(path,r.status,raw[:200]);return json.loads(raw) if raw else None
  try:
   end=time.monotonic()+20
   while True:
    try:req('/api/status');break
    except OSError:assert time.monotonic()<end;time.sleep(.05)
   csrf=req('/admin/api/login',{'password':password})['csrf'];assert req('/admin/api/transitions')['settings']['seconds']==fade
   req('/admin/api/transitions',status=401,anonymous=True);req('/admin/api/transitions',{'seconds':fade,'revision':0},403,{'x-vachacast-csrf':''});req('/admin/api/transitions',{'seconds':fade,'revision':0},403,{'Origin':'https://evil.invalid'});req('/admin/api/transitions',{'seconds':4,'revision':0},400)
   def capture():
    try:
     until=time.monotonic()+20
     while True:
      try:response=urllib.request.urlopen(base+'/listen/vachacast/radio.mp3',timeout=15);break
      except urllib.error.HTTPError:assert time.monotonic()<until;time.sleep(.05)
     with response:
      while not finish.is_set():
       chunk=response.read(4096)
       if not chunk:break
       recording.extend(chunk)
    except Exception as e:capture_errors.append(str(e))
   thread=threading.Thread(target=capture,daemon=True);thread.start()
   starts=[];end=time.monotonic()+max(40,a.starts*11);protected=False
   while len(starts)<a.starts:
    assert engine.poll() is None,'engine exited'
    air=req('/admin/api/air');current=air['current']
    if current and (not starts or current['play_id']!=starts[-1]['play_id']):
     starts.append(current)
     if fade and not a.smart and len(starts)==2:
      old=starts[0]['track']['id'];revision=req('/admin/api/tracks/'+old)['revision'];req('/admin/api/tracks/'+old+'/delete',{'revision':revision},409);protected=True
    if time.monotonic()>=end:raise AssertionError('No three real track starts: '+json.dumps(req('/api/status')))
    time.sleep(.08)
   control_result=None
   if a.controls:
    def wait_next(previous,timeout=18):
     until=time.monotonic()+timeout
     while time.monotonic()<until:
      cur=req('/admin/api/air')['current']
      if cur and cur['play_id']!=previous['play_id']:return cur
      time.sleep(.06)
     raise AssertionError('No next track during control exercise')
    def set_fade(seconds):
     old=req('/admin/api/transitions')['settings'];new=req('/admin/api/transitions',{'seconds':seconds,'revision':old['revision']})['settings']
     assert new['seconds']==seconds
     req('/admin/api/transitions',{'seconds':seconds,'revision':old['revision']},409)
    set_fade(1);first=wait_next(starts[-1]);time.sleep(.3)
    broadcast=req('/admin/api/broadcast')['broadcast'];req('/admin/api/broadcast',{'paused':True,'revision':broadcast['revision']})
    saved=req('/admin/api/air')['current'];time.sleep(2)
    assert req('/admin/api/air')['current']['play_id']==saved['play_id']
    broadcast=req('/admin/api/broadcast')['broadcast'];req('/admin/api/broadcast',{'paused':False,'revision':broadcast['revision']})
    second=wait_next(first);assert abs(second['started_at']-first['started_at']-11)<.5,(first,second)
    set_fade(0);third=wait_next(second);until=time.monotonic()+5
    while req('/admin/api/transitions')['active_seconds']!=0:
     assert time.monotonic()<until;time.sleep(.05)
    assert abs(third['started_at']-second['started_at']-10)<.5
    set_fade(3);fourth=wait_next(third);assert abs(fourth['started_at']-third['started_at']-7.1)<.5
    fifth=wait_next(fourth);assert abs(fifth['started_at']-fourth['started_at']-7)<.5
    playlist=req('/admin/api/playlists',{'name':'Scheduled synthetic tone'},201)['playlist']
    # Configure the disposable database only. Owner storage is never used.
    with sqlite3.connect(data/'vachacast.sqlite3') as db:db.execute('INSERT INTO playlist_tracks VALUES(?,?)',(playlist['id'],ids[2]))
    def schedule(interrupt):
     due=int(time.time())+2
     with sqlite3.connect(data/'vachacast.sqlite3') as db:
      db.execute("INSERT OR REPLACE INTO playlist_settings(playlist_id,enabled,schedule_at,interrupt,schedule_status) VALUES(?,1,?,?, 'pending')",(playlist['id'],due,int(interrupt)))
     return due
    due=schedule(True);scheduled=wait_next(fifth)
    assert scheduled['reason']=='scheduled' and abs(scheduled['started_at']-due)<.4,scheduled
    after=wait_next(scheduled);assert abs(after['started_at']-scheduled['started_at']-10)<.5
    due=schedule(False);later=wait_next(after)
    assert later['reason']=='scheduled' and later['started_at']>=due and abs(later['started_at']-after['started_at']-10)<.5,later
    control_result={'live_1_0_3_changes':True,'pause_2s_without_advance':True,'stale_revision_rejected':True,'interrupt_schedule':True,'after_end_schedule':True,'one_capture_connection':not capture_errors and thread.is_alive()}
    assert control_result['one_capture_connection']
   time.sleep(fade+1);finish.set();thread.join(timeout=3)
   assert len(recording)>300000 and not capture_errors,(len(recording),capture_errors)
   differences=[starts[i+1]['started_at']-starts[i]['started_at'] for i in range(len(starts)-1)]
   expected=10-fade if fade else 10.031020408163265
   if a.smart:
    with sqlite3.connect(data/'vachacast.sqlite3') as db:
     profiles={k:json.loads(v) for k,v in db.execute('SELECT track_id,profile FROM audio_profiles')}
    assert len(profiles)==2 and all(9.9<p['duration']<10.4 for p in profiles.values()),profiles
    for i,interval in enumerate(differences[1:],1):
     previous=profiles[starts[i]['track']['id']]
     following=profiles[starts[i+1]['track']['id']]
     overlap=min(previous['tail'],following['head'])
     assert overlap>0 and abs(interval-(previous['duration']-overlap))<.4,(profiles,interval)
   else:assert all(abs(d-expected)<.4 for d in differences),(fade,differences,expected)
   wire=frames(bytes(recording));assert len(wire)>250
   capture=lab/'capture.mp3';capture.write_bytes(b''.join(wire))
   raw=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(capture),'-f','f32le','-ar','44100','-ac','2','pipe:1'],check=True,capture_output=True).stdout
   stereo=np.frombuffer(raw,dtype='<f4').reshape(-1,2)
   assert np.isfinite(stereo).all() and np.max(np.abs(stereo))<1
   pcm=stereo.mean(axis=1)
   n=4096;hop=882;win=np.hanning(n);tones=[win*np.exp(-2j*np.pi*f*np.arange(n)/44100) for f in [330,880]];both=[]
   for i in range(0,len(pcm)-n,hop):
    segment=pcm[i:i+n];amps=[2*abs(np.dot(segment,t))/win.sum() for t in tones];both.append(all(v>.01 for v in amps))
   lengths=[];count=0
   for value in both+[False]:
    if value:count+=1
    elif count:lengths.append(count*hop/44100);count=0
   longest=max(lengths,default=0)
   if a.smart:assert longest<3.25,longest
   elif fade:assert fade*.65<=longest<=(3.25 if a.controls else fade+.25),(fade,longest,lengths)
   else:
    assert req('/admin/api/transitions')['mode']=='pcm_crossfade_mp3'
    assert longest<=.15,longest
   hls_decode=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',base+'/hls/live.m3u8','-t','2','-f','null','-'],capture_output=True,timeout=15)
   assert hls_decode.returncode==0,hls_decode.stderr.decode('utf8','replace')
   assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (data/'library').glob('*.mp3')}
   report['modes'].append({'seconds':fade,'smart':a.smart,'controls':control_result,'start_intervals':differences,'both_tones_seconds':longest,'wire_frames':len(wire),'sample_peak':float(np.max(np.abs(stereo))),'hls_decode':True,'outgoing_track_protected':protected if fade else None,'original_library_unchanged':True})
   print(json.dumps(report['modes'][-1]),flush=True)
  except Exception:
   print('FAIL_LOG_DIRECTORY',lab,flush=True);raise
  finally:
   finish.set();engine.terminate()
   try:engine.wait(timeout=10)
   except subprocess.TimeoutExpired:engine.kill();engine.wait()
   ice.terminate();ice.wait(timeout=10);ilog.close();elog.close()
   (ROOT/'private/transitions-integration.json').write_text(json.dumps(report,indent=2))
 report['passed']=True;(ROOT/'private/transitions-integration.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
if __name__=='__main__':main()
