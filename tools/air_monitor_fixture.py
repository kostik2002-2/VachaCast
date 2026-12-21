"""Disposable Rust monitor fixture with synthetic upstream and an existing HLS archive."""
import json,os,secrets,socket,subprocess,sys,tarfile,tempfile,threading,time,urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
build=Path.home()/'.local/share/vachacast-build';export=Path(sys.argv[1]);archive=Path(sys.argv[2])
with tempfile.TemporaryDirectory(prefix='vachacast-air-monitor-') as folder:
 root=Path(folder);data=root/'data';(data/'hls').mkdir(parents=True)
 with tarfile.open(archive,'r:gz') as tar:
  for member in tar.getmembers():
   assert member.isfile() and '/' not in member.name and '\\' not in member.name and member.size<400000
   (data/'hls'/member.name).write_bytes(tar.extractfile(member).read())
 media=b''.join(p.read_bytes() for p in list((data/'hls').glob('*.mp3'))[:8])
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_SOURCE(self):self.send_error(503)
  def do_GET(self):
   if self.path!='/radio.mp3':self.send_error(404);return
   self.send_response(200);self.send_header('Content-Type','audio/mpeg');self.send_header('Content-Length',str(len(media)));self.end_headers()
   try:self.wfile.write(media)
   except (BrokenPipeError,ConnectionResetError):pass
 upstream=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=upstream.serve_forever,daemon=True).start()
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 password=secrets.token_hex(24)
 env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(root/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':f'127.0.0.1:{upstream.server_port}','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24),'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false'}
 log=(root/'engine.log').open('wb')
 proc=subprocess.Popen([str(build/'target/x86_64-unknown-linux-musl/release/vachacast-engine'),'serve'],env=env,stdout=log,stderr=log)
 try:
  for _ in range(100):
   assert proc.poll() is None
   try:
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/playback',timeout=1):break
   except OSError:time.sleep(.05)
  (export/'state.json').write_text(json.dumps({'base':f'http://127.0.0.1:{port}','password':password}))
  deadline=time.monotonic()+300
  while not (export/'stop').exists():
   assert proc.poll() is None and time.monotonic()<deadline;time.sleep(.2)
 finally:proc.terminate();proc.wait(timeout=10);log.close();upstream.shutdown();upstream.server_close()
