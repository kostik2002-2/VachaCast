"""Repeatable low-concurrency audit measurements, synthetic disposable data only."""
import argparse,concurrent.futures,http.cookiejar,json,os,secrets,socket,sqlite3,statistics,subprocess,tempfile,threading,time,urllib.error,urllib.request
from pathlib import Path
def summary(values):
 v=sorted(values);return {'samples':len(v),'median_ms':round(statistics.median(v),3),'p95_ms':round(v[min(len(v)-1,int(len(v)*.95))],3),'max_ms':round(max(v),3)}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--phase',required=True);a=ap.parse_args()
 results={'phase':a.phase,'catalog_size':10000,'http_concurrency':1,'public_station_contacted':False}
 with tempfile.TemporaryDirectory(prefix='vachacast-audit-runtime-') as tmp:
  root=Path(tmp);data=root/'data';site=root/'site';site.mkdir()
  (site/'index.html').write_text('<!doctype html><title>Audit fixture</title>')
  for name in ['.env','station.sqlite3','.git/config','backup.sql','nested/.env']:
   f=site/name;f.parent.mkdir(exist_ok=True,parents=True);f.write_text('AUDIT_SYNTHETIC_SENTINEL')
  password=secrets.token_hex(24)
  with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
  env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(site),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24),'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','VACHACAST_TRUSTED_PROXIES':''}
  binary=str(a.binary.resolve());subprocess.run([binary,'check'],env=env,check=True,capture_output=True)
  # A verified Online Backup before modifying the disposable catalog.
  backup=root/'before.sqlite3';subprocess.run([binary,'backup',str(backup)],env=env,check=True,capture_output=True)
  with sqlite3.connect(backup) as db:assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  with sqlite3.connect(data/'vachacast.sqlite3') as db:
   db.executemany('INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash) VALUES(?,?,?,?,?,?,?,?,?)',[(f'{i:064x}',f'Band {i%1000}',f'Title {i}',f'Album {i%100}','/covers/fallback.svg',120.,f'library/{i:064x}.mp3',str(i),str(i)) for i in range(10000)])
   db.executemany('INSERT INTO plays(track_id,started,ended,status) VALUES(?,?,?,?)',[(f'{i:064x}',float(i*120),float((i+1)*120),'completed') for i in range(10000)])
   db.executemany('INSERT INTO queue(track_id) VALUES(?)',[(f'{i:064x}',) for i in range(10)])
  results['db_integrity_before']=True
  log=(root/'engine.log').open('wb');proc=subprocess.Popen([binary,'serve'],env=env,stdout=log,stderr=log)
  base=f'http://127.0.0.1:{port}';jar=http.cookiejar.CookieJar();owner=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
  def req(path,body=None,client=None):
   payload=None if body is None else json.dumps(body).encode();r=urllib.request.Request(base+path,payload,{'Content-Type':'application/json'})
   try:response=(client.open(r,timeout=10) if client else urllib.request.urlopen(r,timeout=10))
   except urllib.error.HTTPError as e:response=e
   with response:raw=response.read();return response.status,raw,response.headers
  try:
   for _ in range(200):
    assert proc.poll() is None
    try:req('/api/status');break
    except OSError:time.sleep(.05)
   status,body,_=req('/admin/api/login',{'password':password},owner);assert status==200
   results['static_status']={p:req('/'+p)[0] for p in ['.env','%2eenv','.git/config','station.sqlite3','backup.sql','nested/.env']}
   paths=['/api/nowplaying','/api/status','/api/history','/admin/api/library?page=0','/admin/api/tracks/'+f'{9999:064x}']
   results['latency']={}
   for path in paths:
    for _ in range(3):req(path,client=owner)
    values=[]
    for _ in range(30):
     start=time.perf_counter();status,raw,_=req(path,client=owner);assert status==200;values.append((time.perf_counter()-start)*1000)
    results['latency'][path]=summary(values)
   def process_stats():
    stat=Path(f'/proc/{proc.pid}/stat').read_text().split()
    rss=int(Path(f'/proc/{proc.pid}/status').read_text().split('VmRSS:')[1].split()[0])
    return int(stat[13])+int(stat[14]),rss
   t0,rss=process_stats();start=time.monotonic();time.sleep(2);t1,rss1=process_stats()
   results['idle']={'duration_seconds':round(time.monotonic()-start,3),'cpu_one_core_percent':round((t1-t0)/os.sysconf('SC_CLK_TCK')/(time.monotonic()-start)*100,3),'rss_kib':rss1}
   def login_burst():
    statuses=[]
    for _ in range(6):statuses.append(req('/admin/api/login',{'password':password})[0])
    return statuses
   with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    jobs=[pool.submit(login_burst) for _ in range(4)];latencies=[]
    while any(not j.done() for j in jobs):
     start=time.perf_counter();assert req('/api/playback')[0]==200;latencies.append((time.perf_counter()-start)*1000);time.sleep(.005)
    results['auth_burst']={'api_playback':summary(latencies),'login_statuses':[j.result() for j in jobs]}
   with sqlite3.connect(data/'vachacast.sqlite3') as db:
    results['query_plans']={'membership_by_track':db.execute('EXPLAIN QUERY PLAN SELECT playlist_id FROM playlist_tracks WHERE track_id=?',('0'*64,)).fetchall()}
    results['foreign_key_check_ok']=db.execute('PRAGMA foreign_key_check').fetchall()==[]
   # Restoring a backup is tested in a separate path, never over live data.
   restored=root/'restored';restored.mkdir();(restored/'vachacast.sqlite3').write_bytes(backup.read_bytes())
   subprocess.run([binary,'check'],env={**env,'VACHACAST_DATA':str(restored)},check=True,capture_output=True)
   results['backup_restored_in_isolation']=True
  finally:
   proc.terminate();proc.wait(timeout=15);log.close()
 a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(results,indent=2));print(json.dumps(results),flush=True)
if __name__=='__main__':main()
