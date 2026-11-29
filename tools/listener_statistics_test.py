"""Disposable HTTP audio-delivery statistics test; no existing station is contacted."""
import argparse,hashlib,http.cookiejar,http.server,json,os,secrets,socket,sqlite3,subprocess,tempfile,threading,time,urllib.error,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--binary',type=Path,required=True);a=ap.parse_args();binary=str(a.binary.resolve());report={'passed':False}
    (ROOT/'private').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='listener-stats-') as tmp:
        lab=Path(tmp);data=lab/'data';audio=lab/'synthetic.mp3';password=secrets.token_hex(24)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k',str(audio)],check=True)
        payload=audio.read_bytes()
        class Upstream(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path!='/radio.mp3':self.send_error(404);return
                self.send_response(200);self.send_header('content-type','audio/mpeg');self.send_header('content-length',str(len(payload)));self.end_headers();self.wfile.write(payload)
            def log_message(self,*args):pass
        upstream=http.server.ThreadingHTTPServer(('127.0.0.1',0),Upstream);threading.Thread(target=upstream.serve_forever,daemon=True).start()
        hp=port();base=f'http://127.0.0.1:{hp}';env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{hp}','VACHACAST_ICECAST':f'127.0.0.1:{upstream.server_port}','VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24),'VACHACAST_TRUSTED_PROXIES':''}
        subprocess.run([binary,'check'],env=env,check=True,capture_output=True)
        # An actual pre-feature schema8 DB: migration may only add statistics.
        with sqlite3.connect(data/'vachacast.sqlite3') as c:
            c.executescript('DROP TABLE listener_days; DROP TABLE listener_stats_meta; PRAGMA user_version=8;')
            tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            before={t:c.execute(f'SELECT * FROM {t} ORDER BY rowid').fetchall() for t in tables}
        jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));processes=[];csrf=''
        def req(path,ua='Statistics fixture',anonymous=True,body=None,status=200,method=None,headers=None):
            h={'user-agent':ua,'content-type':'application/json','x-vachacast-csrf':csrf};h.update(headers or {})
            q=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),h,method=method)
            try:r=urllib.request.urlopen(q,timeout=10) if anonymous else client.open(q,timeout=10)
            except urllib.error.HTTPError as e:r=e
            raw=r.read();assert r.status==status,(path,r.status,raw[:300]);return json.loads(raw) if r.headers.get_content_type()=='application/json' and raw else raw
        def start():
            log=(lab/f'engine-{len(processes)}.log').open('wb');p=subprocess.Popen([binary,'serve'],env=env,stdout=log,stderr=log);processes.append(p)
            until=time.monotonic()+10
            while True:
                assert p.poll() is None
                try:req('/api/status');return p
                except OSError:assert time.monotonic()<until;time.sleep(.05)
        def totals():return req('/admin/api/listener-statistics',anonymous=False)
        try:
            engine=start();csrf=req('/admin/api/login',body={'password':password},anonymous=False)['csrf']
            with sqlite3.connect(data/'vachacast.sqlite3') as c:
                assert c.execute('PRAGMA user_version').fetchone()[0]==10
                for t,rows in before.items():assert c.execute(f'SELECT * FROM {t} ORDER BY rowid').fetchall()==rows,t
            req('/admin/api/listener-statistics',status=401);req('/admin/monitor.mp3',status=401)
            assert totals()['today']==0
            (data/'hls').mkdir(exist_ok=True);(data/'hls/live.m3u8').write_text('#EXTM3U\n#EXTINF:1,\nfixture.mp3\n');(data/'hls/fixture.mp3').write_bytes(payload)
            req('/hls/live.m3u8');req('/hls/fixture.mp3',method='HEAD');req('/hls/missing.mp3',status=404)
            assert totals()['today']==0
            assert req('/listen/vachacast/radio.mp3')==payload
            first=totals();assert first['today']==1 and first['current']==1
            for _ in range(3):assert req('/hls/fixture.mp3')==payload;assert req('/listen/vachacast/radio.mp3')==payload
            req('/hls/fixture.mp3',headers={'Range':'bytes=0-100'},status=206)
            req('/listen/vachacast/radio.mp3',headers={'x-forwarded-for':'198.51.100.123'})
            assert totals()['today']==1
            req('/hls/fixture.mp3',ua='Different Player');assert totals()['today']==2
            assert req('/admin/monitor.mp3',ua='Owner Monitor',anonymous=False)==payload
            assert totals()['today']==2
            backup=lab/'download.sqlite3';backup.write_bytes(req('/admin/api/backup',anonymous=False,body={}))
            with sqlite3.connect(backup) as c:
                assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and c.execute('SELECT count(*) FROM listener_days').fetchone()[0]==2
                salt=c.execute('SELECT salt FROM listener_stats_meta').fetchone()[0]
                rows=c.execute('SELECT fingerprint FROM listener_days').fetchall();assert all(len(r[0])==32 for r in rows)
            engine.terminate();engine.wait(timeout=10);jar.clear();engine=start();csrf=req('/admin/api/login',anonymous=False,body={'password':password})['csrf']
            persisted=totals();assert persisted['today']==2 and persisted['current']==0
            req('/listen/vachacast/radio.mp3');assert totals()['today']==2
            with sqlite3.connect(data/'vachacast.sqlite3') as c:assert c.execute('SELECT salt FROM listener_stats_meta').fetchone()[0]==salt
            report.update(passed=True,schema8_to9_preserves_all_old_tables=True,anonymous_api_401=True,monitor_authenticated_and_excluded=True,mp3_hls_reconnect_range_dedup=True,playlist_head_missing_not_counted=True,untrusted_forwarded_ignored=True,audio_bytes_unchanged=True,backup_and_restart_preserve_counts_and_salt=True,raw_identity_not_stored=True)
        finally:
            for p in processes:
                if p.poll() is None:p.terminate();p.wait(timeout=10)
            upstream.shutdown();upstream.server_close()
            (ROOT/'private/listener-statistics-http.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
