"""Actual repeated imports and duplicate browsing in a disposable loopback lab."""
import argparse,base64,http.cookiejar,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--binary',type=Path,required=True);args=ap.parse_args()
 (ROOT/'private').mkdir(exist_ok=True)
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='duplicates-') as temporary:
  lab=Path(temporary);password=secrets.token_hex(24)
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
  base=f'http://127.0.0.1:{port}'
  env={**os.environ,'VACHACAST_DATA':str(lab/'data'),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1','VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24)}
  def ffmpeg(*arguments):subprocess.run(['ffmpeg','-nostdin','-v','error',*arguments],check=True,capture_output=True,timeout=30)
  cover=lab/'cover.png'
  ffmpeg('-f','lavfi','-i','color=c=blue:s=64x64','-frames:v','1','-threads','1',str(cover))
  mp3=lab/'song.mp3'
  ffmpeg('-f','lavfi','-i','sine=frequency=330:duration=1','-i',str(cover),'-map','0:a','-map','1:v','-c:v','png','-disposition:v','attached_pic','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-threads','1','-metadata','artist=Группа','-metadata','title=Песня','-metadata','album=Первый',str(mp3))
  other=lab/'other.mp3'
  ffmpeg('-f','lavfi','-i','sine=frequency=770:duration=1','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k',str(other))
  flac=lab/'song.flac'
  ffmpeg('-f','lavfi','-i','sine=frequency=550:duration=1','-metadata','artist=FLAC Artist','-metadata','title=FLAC Song',str(flac))
  jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
  csrf=''
  def request(path,body=None,headers=None,status=200):
   values={'content-type':'application/json','x-vachacast-csrf':csrf,**(headers or {})}
   payload=json.dumps(body).encode() if body is not None and not isinstance(body,bytes) else body
   try:r=client.open(urllib.request.Request(base+path,payload,values),timeout=10)
   except urllib.error.HTTPError as e:r=e
   raw=r.read();assert r.status==status,(path,r.status,raw[:300])
   return json.loads(raw) if raw else None
  def upload(path,metadata=None):
   headers={'content-type':'application/octet-stream','x-vachacast-filename':base64.b64encode(path.name.encode()).decode(),'x-vachacast-metadata':base64.b64encode(json.dumps(metadata or {}).encode()).decode()}
   job=request('/admin/api/uploads',path.read_bytes(),headers,202)
   deadline=time.monotonic()+40
   while True:
    value=request('/admin/api/uploads/'+job['id'])
    if value['status']!='processing':assert value['status']=='completed',value;return value['track']
    assert time.monotonic()<deadline;time.sleep(.05)
  log=(lab/'engine.log').open('wb')
  proc=subprocess.Popen([str(args.binary.resolve()),'serve'],env=env,stdout=log,stderr=log)
  try:
   for _ in range(100):
    assert proc.poll() is None
    try:request('/api/status');break
    except OSError:time.sleep(.05)
   csrf=request('/admin/api/login',{'password':password})['csrf']
   first=upload(mp3);second=upload(mp3)
   assert first['id']!=second['id'] and first['art']!=second['art']
   for t in [first,second]:
    assert (lab/'data/library'/f"{t['id']}.mp3").read_bytes()==mp3.read_bytes()
    assert (lab/'data'/t['art'].lstrip('/')).is_file()
   assert request('/admin/api/library?playlist=duplicates')['total']==2
   third=upload(other,{'artist':' группа ','title':'ПЕСНЯ','album':'Другой альбом'})
   assert request('/admin/api/library?playlist=duplicates')['total']==3
   detail=request('/admin/api/tracks/'+third['id'])
   request('/admin/api/tracks/'+third['id'],{'revision':detail['revision'],'artist':'Группа','title':'Другая','album':'Другой'})
   assert request('/admin/api/library?playlist=duplicates')['total']==2
   detail=request('/admin/api/tracks/'+second['id'])
   request('/admin/api/tracks/'+second['id']+'/delete',{'revision':detail['revision']},status=204)
   assert request('/admin/api/library?playlist=duplicates')['total']==0
   assert (lab/'data/library'/f"{first['id']}.mp3").read_bytes()==mp3.read_bytes()
   assert (lab/'data'/first['art'].lstrip('/')).is_file()
   repeated=upload(mp3);assert repeated['id'] not in [first['id'],second['id']]
   assert request('/admin/api/library?playlist=duplicates')['total']==2
   f1=upload(flac);f2=upload(flac);assert f1['id']!=f2['id']
   assert request('/admin/api/library?playlist=duplicates')['total']==4
   with sqlite3.connect(lab/'data/vachacast.sqlite3') as db:
    assert db.execute('PRAGMA user_version').fetchone()[0]==10
    assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
    assert db.execute('SELECT count(*) FROM tracks WHERE audio_hash=(SELECT audio_hash FROM tracks WHERE id=?)',(first['id'],)).fetchone()[0]==3
    for i in range(24):
     ident=f'{i+1000:064x}'
     db.execute('INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash) VALUES(?,?,?,?,?,?,?,?,?)',(ident,'Page  Artist' if i%2 else 'page artist','Page Song','Album '+str(i),'/covers/fallback.svg',1.,f'library/{ident}.mp3',f'fixture-{i}',f'meta-{i}'))
   rows=[]
   for number in [0,1]:
    data=request(f'/admin/api/library?playlist=duplicates&search=page&page={number}')
    assert data['total']==24 and data['page_size']==20
    assert len(data['items'])==(20 if number==0 else 4)
    rows.extend(data['items'])
   assert len({r['id'] for r in rows})==24
   assert request('/admin/api/library?playlist=duplicates&search=nonexistent')['total']==0
   report={'passed':True,'exact_mp3_repeats_byte_identical':True,'cover_paths_independent':True,'same_audio_unique_ids':True,'same_artist_title_different_audio_and_album_included':True,'edit_and_delete_recompute_groups':True,'delete_keeps_other_copy':True,'reimport_after_deletion_new_id':True,'repeated_flac_accepted':True,'metadata_groups_before_search_and_pagination':True,'normalized_case_and_spaces':True,'pagination_counts':[20,4],'foreign_keys_ok':True,'schema':10}
  finally:proc.terminate();proc.wait(timeout=10);log.close()
 (ROOT/'private/duplicates-integration.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
