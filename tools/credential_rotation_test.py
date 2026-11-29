"""Real credential rotation and restart checks in a new loopback-only temporary lab."""
import argparse,hashlib,http.cookiejar,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request
from pathlib import Path
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
 result={'passed':False,'public_station_changed':False};binary=str(args.binary.resolve())
 with tempfile.TemporaryDirectory(prefix='vachacast-credential-rotation-') as temporary:
  lab=Path(temporary);data=lab/'data'
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
  base=f'http://127.0.0.1:{port}';initial=secrets.token_hex(24);replacement=secrets.token_hex(24)
  env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24),'VACHACAST_ADMIN_PASSWORD':initial,'VACHACAST_ADMIN_SECURE_COOKIE':'false'}
  subprocess.run([binary,'check'],env=env,check=True,capture_output=True)
  before=lab/'before.sqlite3';subprocess.run([binary,'backup',str(before)],env=env,check=True,capture_output=True)
  with sqlite3.connect(before) as db:assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  def client():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
  owner,second=client(),client()
  def request(opener,path,body=None,status=200,headers=None):
   payload=None if body is None else json.dumps(body).encode()
   req=urllib.request.Request(base+path,payload,{'Content-Type':'application/json',**(headers or {})})
   try:r=opener.open(req,timeout=15)
   except urllib.error.HTTPError as e:r=e
   with r:
    raw=r.read();assert r.status==status,(path,r.status,status)
    return (json.loads(raw) if raw and r.headers.get_content_type()=='application/json' else None),r.headers
  processes=[];logs=[]
  def start(secure=False):
   log=(lab/('secure.log' if secure else 'engine-'+str(len(processes))+'.log')).open('wb');logs.append(log)
   p=subprocess.Popen([binary,'serve'],env={**env,'VACHACAST_ADMIN_SECURE_COOKIE':str(secure).lower()},stdout=log,stderr=log);processes.append(p)
   for _ in range(200):
    assert p.poll() is None
    try:request(client(),'/api/status');return p
    except OSError:time.sleep(.05)
   raise AssertionError('fixture did not start')
  try:
   p=start()
   csrf,h=request(owner,'/admin/api/login',{'password':initial})
   assert all(flag in h['Set-Cookie'] for flag in ['HttpOnly','SameSite=Strict','Path=/admin','Max-Age=28800'])
   request(second,'/admin/api/login',{'password':initial})
   form={'current_password':initial,'new_password':replacement,'confirmation':replacement}
   request(owner,'/admin/api/password',form,403)
   request(owner,'/admin/api/password',form,403,{'x-vachacast-csrf':csrf['csrf'],'Origin':'https://evil.invalid'})
   changed,h=request(owner,'/admin/api/password',form,200,{'x-vachacast-csrf':csrf['csrf']})
   assert changed['changed'] and changed['reauthenticate'] and 'Max-Age=0' in h['Set-Cookie']
   request(owner,'/admin/api/session',status=401);request(second,'/admin/api/session',status=401)
   request(client(),'/admin/api/login',{'password':initial},401)
   request(owner,'/admin/api/login',{'password':replacement})
   p.terminate();p.wait(timeout=10)
   p=start()
   request(owner,'/admin/api/session',status=401)
   request(client(),'/admin/api/login',{'password':initial},401)
   request(owner,'/admin/api/login',{'password':replacement})
   p.terminate();p.wait(timeout=10)
   p=start(secure=True)
   secure_client=client();_,h=request(secure_client,'/admin/api/login',{'password':replacement})
   assert '; Secure' in h['Set-Cookie']
   request(secure_client,'/admin/api/session',status=401)
   p.terminate();p.wait(timeout=10)
   restored=lab/'restored';restored.mkdir();(restored/'vachacast.sqlite3').write_bytes(before.read_bytes())
   subprocess.run([binary,'check'],env={**env,'VACHACAST_DATA':str(restored)},check=True,capture_output=True)
   result.update(passed=True,two_sessions_revoked=True,old_password_rejected=True,new_password_accepted=True,rotation_survives_restart=True,bootstrap_env_does_not_override_saved_verifier=True,csrf_and_foreign_origin_rejected=True,secure_cookie_emitted=True,secure_cookie_not_sent_over_http=True,backup_integrity_and_isolated_restore=True,binary_sha256=hashlib.sha256(args.binary.read_bytes()).hexdigest())
  finally:
   for p in reversed(processes):
    if p.poll() is None:p.terminate();p.wait(timeout=10)
   for log in logs:log.close()
 args.output.parent.mkdir(exist_ok=True,parents=True);args.output.write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result))
if __name__=='__main__':main()
