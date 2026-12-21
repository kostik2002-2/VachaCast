"""Disposable loopback Rust fixture for browser audit, using only a synthetic HLS archive."""
import json,os,secrets,socket,sqlite3,subprocess,sys,tarfile,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
export,archive,binary=map(Path,sys.argv[1:4]);export.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='vachacast-audit-browser-') as folder:
 root=Path(folder);data=root/'data';(data/'hls').mkdir(parents=True)
 with tarfile.open(archive,'r:gz') as tar:
  for member in tar.getmembers():
   assert member.isfile() and '/' not in member.name and '\\' not in member.name and member.size<400000
   (data/'hls'/member.name).write_bytes(tar.extractfile(member).read())
 media=b''.join(p.read_bytes() for p in sorted((data/'hls').glob('*.mp3'))[:8])
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_GET(self):
   if self.path!='/radio.mp3':self.send_error(404);return
   self.send_response(200);self.send_header('Content-Type','audio/mpeg');self.send_header('Content-Length',str(len(media)));self.end_headers()
   try:self.wfile.write(media)
   except (BrokenPipeError,ConnectionResetError):pass
 upstream=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=upstream.serve_forever,daemon=True).start()
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 password=secrets.token_hex(24);cached=Path.home()/'.local/share/vachacast-build'
 env={**os.environ,'PATH':str(cached/'bin')+':'+os.environ['PATH'],'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(root/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':f'127.0.0.1:{upstream.server_port}','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24),'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false'}
 subprocess.run([str(binary),'check'],env=env,check=True,capture_output=True)
 with sqlite3.connect(data/'vachacast.sqlite3') as db:
  for n in range(24):
   ident=f'{n+1000:064x}'
   db.execute('INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash,enabled) VALUES(?,?,?,?,?,?,?,?,?,0)',(ident,'Audit Band','Duplicate' if n<2 else f'Title {n:02}','Album','/covers/fallback.svg',30.,f'library/{ident}.mp3',ident,ident))
 log=(root/'engine.log').open('wb');proc=subprocess.Popen([str(binary),'serve'],env=env,stdout=log,stderr=log)
 try:
  import urllib.request
  for _ in range(200):
   assert proc.poll() is None
   try:
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/playback',timeout=1):break
   except OSError:time.sleep(.05)
  state=export/'state.json';state.write_text(json.dumps({'base':f'http://127.0.0.1:{port}','password':password}))
  deadline=time.monotonic()+600
  while not (export/'stop').exists():
   assert proc.poll() is None and time.monotonic()<deadline;time.sleep(.2)
 finally:
  proc.terminate();proc.wait(timeout=10);log.close();upstream.shutdown();upstream.server_close()
  if (export/'state.json').exists():(export/'state.json').unlink()
