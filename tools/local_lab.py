"""Start or stop a scratch-only laboratory. Not a production installer."""
import argparse,hashlib,json,os,secrets,signal,subprocess,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['start','stop']);p.add_argument('--icecast',type=Path);a=p.parse_args()
 private=ROOT/'private';private.mkdir(exist_ok=True);state=private/'local-lab.json'
 if a.action=='stop':
  s=json.loads(state.read_text())
  for key in ['engine_pid','icecast_pid']:
   try:os.kill(s[key],signal.SIGTERM)
   except ProcessLookupError:pass
  print('Local laboratory stop requested');return
 assert not state.exists(),'Existing lab state; inspect first'
 assert a.icecast and a.icecast.is_file()
 data=ROOT/'data';data.mkdir(exist_ok=True);password=secrets.token_hex(24)
 env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SOURCE_PASSWORD':password,'RUST_LOG':'info'}
 binary=ROOT/'target/release/vachacast-engine';results=[]
 for f in ['test-0.flac','test-1.mp3','test-2.mp3','invalid-192.mp3','invalid-vbr.mp3','invalid-truncated.mp3']:
  source=private/'fixtures'/f
  before=hashlib.sha256(source.read_bytes()).hexdigest()
  r=subprocess.run([str(binary),'import',str(source)],env=env,capture_output=True,text=True,timeout=180)
  assert before==hashlib.sha256(source.read_bytes()).hexdigest()
  valid=f.startswith('test-');assert (r.returncode==0)==valid,(f,r.stdout,r.stderr)
  item={'file':f,'accepted':r.returncode==0,'original_unchanged':True,'stdout':r.stdout,'stderr':r.stderr}
  if valid:
   t=json.loads(r.stdout.strip().splitlines()[-1]);dest=data/'library'/(t['id']+'.mp3')
   item['duration']=t['duration'];item['artist']=t['artist'];item['cover']=t['art']
   if source.suffix=='.mp3':assert source.read_bytes()==dest.read_bytes();item['mp3_bytes_identical']=True
  results.append(item)
 # Duplicate through the same production importer.
 r=subprocess.run([str(binary),'import',str(private/'fixtures/test-1.mp3')],env=env,capture_output=True,text=True)
 assert r.returncode==0
 (private/'import-tests.json').write_text(json.dumps({'results':results,'repeat_import_accepted':True},indent=2))
 cfg=private/'local-icecast.xml';cfg.write_text(f'''<icecast><location>Laboratory</location><admin>local@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{password}</source-password><relay-password>{secrets.token_hex(24)}</relay-password><admin-user>admin</admin-user><admin-password>{secrets.token_hex(24)}</admin-password></authentication><listen-socket><port>18881</port><bind-address>127.0.0.1</bind-address></listen-socket><fileserve>1</fileserve><paths><basedir>{private}</basedir><logdir>{private}</logdir><webroot>{a.icecast.parent.parent}/share/icecast2/web</webroot><adminroot>{a.icecast.parent.parent}/share/icecast2/admin</adminroot><pidfile>{private}/icecast.pid</pidfile></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>''')
 with (private/'icecast.log').open('wb') as log:ice=subprocess.Popen([str(a.icecast),'-c',str(cfg)],stdout=log,stderr=log,start_new_session=True)
 time.sleep(1)
 with (private/'engine.log').open('wb') as log:engine=subprocess.Popen([str(binary),'serve'],env=env,stdout=log,stderr=log,start_new_session=True,cwd=ROOT)
 state.write_text(json.dumps({'engine_pid':engine.pid,'icecast_pid':ice.pid,'started':time.time()}))
 for _ in range(30):
  try:
   with urllib.request.urlopen('http://127.0.0.1:18880/healthz',timeout=2) as r:print(r.read().decode());return
  except Exception:time.sleep(1)
 raise RuntimeError('Local health check failed; inspect private logs')
if __name__=='__main__':main()
