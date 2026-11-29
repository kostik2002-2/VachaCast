"""Disposable HTTP regression for the play-anchored gallery."""
import argparse,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.request,urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);a=p.parse_args()
 (ROOT/'private').mkdir(exist_ok=True)
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='gallery-api-') as d:
  root=Path(d)
  with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
  env={**os.environ,'VACHACAST_DATA':str(root/'data'),'VACHACAST_SITE':str(root/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(20)}
  subprocess.run([str(a.binary.resolve()),'check'],env=env,check=True,capture_output=True)
  dbpath=root/'data/vachacast.sqlite3'
  with sqlite3.connect(dbpath) as db:
   for n in range(30):
    ident=f'{n:064x}'
    db.execute("INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash,enabled) VALUES(?,?,?,?,?,?,?,?,?,0)",(ident,'Artist',f'Song {n}','Album',f'/covers/{ident}.webp',240,f'library/{ident}.mp3',ident,ident))
    db.execute("INSERT INTO plays(track_id,started,ended,status) VALUES(?,?,?,'completed')",(ident,time.time()-(30-n)*240,time.time()-(29-n)*240))
   db.execute("UPDATE delivery_settings SET mode='hls'")
   before=db.execute('SELECT * FROM plays ORDER BY id').fetchall()
  log=(root/'engine.log').open('wb');proc=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=log,stderr=log)
  try:
   def get(query='',status=200):
    try:r=urllib.request.urlopen(f'http://127.0.0.1:{port}/api/playback/gallery'+query,timeout=5)
    except urllib.error.HTTPError as e:r=e
    assert r.status==status
    raw=r.read();value=json.loads(raw) if r.headers.get_content_type()=='application/json' else raw.decode();assert r.headers.get('Cache-Control')=='no-store' or status!=200
    return value
   for _ in range(100):
    assert proc.poll() is None
    try:initial=get();break
    except OSError:time.sleep(.05)
   old=get('?play_id=5')
   assert old['now_playing']['play_id']==5 and old['song_history'][0]['play_id']==4 and old['upcoming'][0]['play_id']==6
   assert 'path' not in old['now_playing']['song']
   assert initial['now_playing']['play_id']<30
   get('?play_id=0',400);get('?play_id=99999',404);get('?play_id=bad',400)
   with sqlite3.connect(dbpath) as db:assert db.execute('SELECT * FROM plays ORDER BY id').fetchall()==before
   report={'passed':True,'old_play_anchor_and_neighbors':True,'preview_uses_delay':True,'invalid_queries_rejected':True,'no_private_paths':True,'read_only':True}
  finally:proc.terminate();proc.wait(timeout=10);log.close()
 (ROOT/'private/gallery-api.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
