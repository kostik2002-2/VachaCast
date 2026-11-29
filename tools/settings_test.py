"""Isolated schema-5 migration, real HTTP, password rotation, backup and browser checks.

Uses only a temporary database, synthetic MP3 and random loopback port/passwords.
Never connects to or mutates an existing station.
"""
import argparse, hashlib, http.cookiejar, json, os, secrets, socket, sqlite3
import subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--binary', type=Path, required=True)
    ap.add_argument('--executable', type=Path, required=True)
    a = ap.parse_args()
    (ROOT / 'private').mkdir(exist_ok=True)
    report = {'passed': False, 'checks': []}
    processes = []
    with tempfile.TemporaryDirectory(dir=ROOT / 'private', prefix='settings-test-') as d:
        lab = Path(d); data = lab / 'data'; password = secrets.token_hex(24)
        new_password, third_password = secrets.token_hex(24), secrets.token_hex(24)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        env = {**os.environ, 'VACHACAST_DATA': str(data), 'VACHACAST_SITE': str(lab / 'site'),
               'VACHACAST_BIND': f'127.0.0.1:{port}', 'VACHACAST_ICECAST': '127.0.0.1:1',
               'VACHACAST_ADMIN_PASSWORD': password, 'VACHACAST_ADMIN_SECURE_COOKIE': 'false',
               'VACHACAST_SOURCE_PASSWORD': secrets.token_hex(24)}
        fixture = lab / 'settings-synthetic.mp3'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=440:duration=2',
                        '-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k',
                        '-metadata','artist=VachaCast Test','-metadata','title=Settings fixture',str(fixture)],check=True)
        imported = subprocess.run([str(a.binary.resolve()),'import',str(fixture)],env=env,check=True,capture_output=True,text=True)
        track_id = json.loads(imported.stdout.strip().splitlines()[-1])['id']
        with sqlite3.connect(data / 'vachacast.sqlite3') as c:
            # Simulate an actual schema-5 database: no new tables, existing pause retained.
            c.executescript('DROP TABLE radio_settings;DROP TABLE admin_credentials;UPDATE broadcast_control SET paused=1,revision=9;PRAGMA user_version=5;')
            tables = [x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            before = {t: c.execute('SELECT * FROM "' + t + '" ORDER BY rowid').fetchall() for t in tables}
        jar = http.cookiejar.CookieJar()
        client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        csrf = ''
        def request(path, body=None, status=200, headers=None, anonymous=False, method=None):
            h = {'content-type':'application/json','x-vachacast-csrf':csrf}; h.update(headers or {})
            req = urllib.request.Request(base+path, None if body is None else json.dumps(body).encode(), h, method=method)
            try:
                r = urllib.request.urlopen(req,timeout=15) if anonymous else client.open(req,timeout=15)
            except urllib.error.HTTPError as e:
                r = e
            raw = r.read(); assert r.status == status, (path,r.status,raw[:300])
            return (json.loads(raw) if r.headers.get_content_type()=='application/json' and raw else raw),r.headers
        def start(enabled=True):
            current = dict(env)
            if not enabled: current.pop('VACHACAST_ADMIN_PASSWORD')
            log = (lab / f'engine-{len(processes)}.log').open('wb')
            p = subprocess.Popen([str(a.binary.resolve()),'serve'],env=current,stdout=log,stderr=log)
            processes.append(p)
            end = time.monotonic()+15
            while True:
                assert p.poll() is None, 'engine stopped'
                try: request('/api/status'); return p
                except OSError:
                    assert time.monotonic()<end; time.sleep(.05)
        try:
            engine = start()
            with sqlite3.connect(data / 'vachacast.sqlite3') as c:
                assert c.execute('PRAGMA user_version').fetchone()[0]==6
                assert {t:c.execute('SELECT * FROM "'+t+'" ORDER BY rowid').fetchall() for t in tables}==before
            report['checks'].append('Schema5 to6 preserves all prior tables, tracks, sources, memberships, queue, bags and paused intent/revision')
            for path in ['settings','about','storage']:
                request('/admin/api/'+path,status=401,anonymous=True)
            request('/admin/api/backup',{},401,anonymous=True)
            request('/admin/api/password',{'current_password':password,'new_password':new_password,'confirmation':new_password},401,anonymous=True)
            csrf = request('/admin/api/login',{'password':password})[0]['csrf']
            value = request('/admin/api/settings')[0]['settings']; value.update(name='Тестовая станция',description='Музыка & речь')
            request('/admin/api/settings',value,403,{'x-vachacast-csrf':''})
            request('/admin/api/settings',value,403,{'Origin':'https://evil.invalid'})
            value = request('/admin/api/settings',value)[0]['settings']
            request('/admin/api/settings',{**value,'revision':0},409)
            request('/admin/api/settings',{**value,'name':'bad\r\nheader'},400)
            request('/admin/api/settings',{**value,'description':'x'*501},400)
            request('/admin/api/settings',{**value,'transition':'crossfade'},422)
            assert request('/api/nowplaying')[0]['station']['name']=='Тестовая станция'
            request('/admin/api/backup',{},403,{'x-vachacast-csrf':''})
            request('/admin/api/backup',{},403,{'Origin':'https://evil.invalid'})
            request('/admin/api/backup',status=405)
            info = request('/admin/api/storage')[0]
            assert info['media']['tracks']==1 and info['library_bytes']==fixture.stat().st_size
            request('/admin/assets/not-allowed',status=404)
            report['checks'].append('Session/CSRF/Origin guards, strict fields, validation and stale409; public identity and real storage sizes')
            change={'current_password':password,'new_password':new_password,'confirmation':new_password}
            request('/admin/api/password',change,403,{'Origin':'https://evil.invalid'})
            request('/admin/api/password',{**change,'confirmation':'different'},400)
            request('/admin/api/password',{**change,'current_password':'[REDACTED_SECRET]'},403)
            # Independent second owner session must also be revoked.
            secondjar=http.cookiejar.CookieJar(); second=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(secondjar))
            second.open(urllib.request.Request(base+'/admin/api/login',json.dumps({'password':password}).encode(),{'content-type':'application/json'})).close()
            assert request('/admin/api/password',change)[0]['changed']
            request('/admin/api/session',status=401)
            try: second.open(base+'/admin/api/session'); raise AssertionError('old session survived')
            except urllib.error.HTTPError as e: assert e.code==401
            request('/admin/api/login',{'password':password},401)
            csrf=request('/admin/api/login',{'password':new_password})[0]['csrf']
            with sqlite3.connect(data/'vachacast.sqlite3') as c:
                salt,stored=c.execute('SELECT salt,hash FROM admin_credentials').fetchone()
                assert stored==hashlib.pbkdf2_hmac('sha256',new_password.encode(),salt,600000)
            raw,headers=request('/admin/api/backup',{})
            assert raw.startswith(b'SQLite format 3\0') and headers.get('Cache-Control')=='no-store'
            downloaded=lab/'download.sqlite3';downloaded.write_bytes(raw)
            with sqlite3.connect(downloaded) as c:
                assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                assert c.execute('SELECT name FROM radio_settings').fetchone()[0]=='Тестовая станция'
                assert c.execute('SELECT count(*) FROM admin_credentials').fetchone()[0]==1
            assert not list(data.glob('.admin-backup-*'))
            engine.terminate();engine.wait(timeout=10);jar.clear();engine=start()
            request('/admin/api/login',{'password':password},401)
            csrf=request('/admin/api/login',{'password':new_password})[0]['csrf']
            assert request('/admin/api/settings')[0]['settings']['name']=='Тестовая станция'
            report['checks'].append('Password persists over restart, PBKDF2 matches independent Python implementation, old password and all old sessions fail; backup integrity and cleanup')
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=str(a.executable),headless=True)
                try:
                    report['browser']=browser.version
                    ctx=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
                    page=ctx.new_page(); errors=[]; csp=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('console',lambda m:csp.append(m.text) if m.type=='error' and ('Content Security Policy' in m.text or 'Refused to' in m.text) else None)
                    page.goto(base+'/admin/settings');expect(page.locator('#login-view')).to_be_visible()
                    assert 'next=' in page.url
                    expect(page.locator('.login-logo')).to_be_visible()
                    page.screenshot(path=str(ROOT/'private/vachacast-login.png'),full_page=True)
                    page.locator('#password').fill(new_password);page.locator('#login-button').click()
                    expect(page.locator('#page-workspace')).to_be_visible();assert page.url==base+'/admin/settings'
                    page.locator('#station-name').fill('VachaCast Test Radio');page.locator('#station-description').fill('Синтетический тест — музыка и речь')
                    page.locator('#radio-save').click();expect(page.locator('#radio-status')).to_have_text('Настройки сохранены.')
                    page.reload();expect(page.locator('#station-name')).to_have_value('VachaCast Test Radio')
                    with page.expect_download() as transfer:page.locator('#backup-download').click()
                    saved=transfer.value;saved.save_as(str(lab/'browser-backup.sqlite3'))
                    with sqlite3.connect(lab/'browser-backup.sqlite3') as c:assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                    for path,ready in [('/admin/settings','#page-workspace'),('/admin/about','#page-workspace'),('/admin','#workspace'),('/admin/air','#air-workspace'),('/admin/tracks/'+track_id,'#editor-workspace')]:
                        page.goto(base+path);expect(page.locator(ready)).to_be_visible()
                        assert page.title().startswith('VachaCast')
                        assert page.locator('link[rel="icon"]').get_attribute('href').split('?')[0]=='/admin/assets/vachacast-icon.png'
                        assert page.locator('.admin-header-nav a').all_text_contents()==['Эфир','Медиатека','Настройки','О программе']
                        assert page.locator('.admin-brand-logo').evaluate('(el)=>el.complete && el.naturalWidth>0')
                        for width in [1440,1024,768,390,320]:
                            page.set_viewport_size({'width':width,'height':450})
                            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
                            page.evaluate('window.scrollTo(0,document.documentElement.scrollHeight)')
                            assert abs(page.locator('.admin-header').bounding_box()['y'])<1,(path,width)
                            report.setdefault('views',[]).append({'path':path.split(track_id)[0],'width':width,'sticky_top':True})
                        page.set_viewport_size({'width':1440,'height':1000});page.evaluate('scrollTo(0,0)')
                        if path in ['/admin/settings','/admin/about']:
                            page.screenshot(path=str(ROOT/('private/vachacast-'+path.rsplit('/',1)[1]+'.png')),full_page=True)
                        if path=='/admin/settings':
                            page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(ROOT/'private/vachacast-settings-mobile.png'),full_page=True)
                    page.goto(base+'/admin/settings');expect(page.locator('#page-workspace')).to_be_visible()
                    page.locator('#current-password').fill(new_password);page.locator('#new-password').fill(third_password);page.locator('#confirm-password').fill('x'*30)
                    page.locator('#password-save').click();expect(page.locator('#password-status')).to_have_text('Пароли не совпадают.')
                    page.locator('#confirm-password').fill(third_password);page.locator('#password-save').click()
                    expect(page.locator('#password-status')).to_contain_text('Пароль изменён.')
                    expect(page.locator('#login-view')).to_be_visible(timeout=10000)
                    expect(page.locator('#password-change-notice')).to_be_visible()
                    page.locator('#password').fill(third_password);page.locator('#login-button').click();expect(page.locator('#page-workspace')).to_be_visible()
                    page.locator('#logout').click();expect(page.locator('#login-view')).to_be_visible()
                    assert not errors and not csp,(errors,csp)
                    report['checks'].append('Real browser: auth return path, branded login/favicon, metadata save/reload, SQLite download, password validation/rotation/relogin/logout; all5 pages sticky at5 widths without JS/CSP errors')
                finally:browser.close()
            assert fixture.read_bytes()==(data/'library'/f'{track_id}.mp3').read_bytes()
            engine.terminate();engine.wait(timeout=10);engine=start(False)
            for path in ['/admin','/admin/settings','/admin/about','/admin/api/settings','/admin/api/about','/admin/api/storage','/admin/assets/vachacast-logo.png']:
                request(path,status=404,anonymous=True)
            report['checks'].append('No MP3 re-encode or source mutation; removing admin env disables pages/API/assets even with a stored credential')
            report['passed']=True
        finally:
            for proc in reversed(processes):
                if proc.poll() is None:proc.terminate();proc.wait(timeout=10)
            (ROOT/'private/settings-validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
