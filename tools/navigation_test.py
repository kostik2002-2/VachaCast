"""Real isolated HTTP/browser regression for server-authenticated navigation and asset caching.
No owner station or remote service is contacted or changed.
"""
import argparse, base64, http.cookiejar, json, os, re, secrets, socket, subprocess
import tempfile, time, urllib.error, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--binary',type=Path,required=True)
    ap.add_argument('--executable',type=Path,required=True)
    a=ap.parse_args();(ROOT/'private').mkdir(exist_ok=True)
    report={'passed':False,'checks':[]}
    with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='navigation-test-') as d:
        lab=Path(d);password=secrets.token_hex(24)
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        env={**os.environ,'VACHACAST_DATA':str(lab/'data'),'VACHACAST_SITE':str(lab/'site'),
             'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1',
             'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false',
             'VACHACAST_SOURCE_PASSWORD':secrets.token_hex(24)}
        fixture=lab/'fixture.mp3'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=duration=1',
                        '-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k',str(fixture)],check=True)
        imp=subprocess.run([str(a.binary.resolve()),'import',str(fixture)],env=env,check=True,capture_output=True,text=True)
        track=json.loads(imp.stdout.strip().splitlines()[-1])['id']
        jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args):return None
        anon=urllib.request.build_opener(NoRedirect())
        def req(path,body=None,opener=client,headers=None,status=200):
            r=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers or {'content-type':'application/json'})
            try:r=opener.open(r,timeout=10)
            except urllib.error.HTTPError as e:r=e
            raw=r.read();assert r.status==status,(path,r.status,raw[:200]);return raw,r.headers
        log=(lab/'engine.log').open('wb')
        p=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=log,stderr=log)
        try:
            for _ in range(100):
                try:req('/api/status');break
                except OSError:time.sleep(.05)
            paths=[('/admin','workspace'),('/admin/air','air-workspace'),('/admin/settings','page-workspace'),('/admin/about','page-workspace'),('/admin/tracks/'+track,'editor-workspace')]
            for path,_ in paths[1:]:
                _,h=req(path,opener=anon,status=303);assert h['Location']=='/admin?next='+path
            raw,h=req('/admin',opener=anon);assert h['Cache-Control']=='no-store'
            assert b'id="login-view" class="card login-card shadow-sm mx-auto" hidden' not in raw
            req('/admin/api/session',opener=anon,status=401)
            session=json.loads(req('/admin/api/login',{'password':password})[0])
            identity=json.loads(req('/admin/api/settings')[0])['settings']
            identity.update(name='Радио < & " тест',description='</head><script>bad()</script>')
            req('/admin/api/settings',identity,headers={'content-type':'application/json','x-vachacast-csrf':session['csrf']})
            for path,workspace in paths:
                raw,h=req(path);html=raw.decode();assert h['Cache-Control']=='no-store'
                assert 'id="header-session-actions" class="header-session-actions" hidden' not in html
                if workspace!='editor-workspace':assert f'id="{workspace}" hidden' not in html
                seed=json.loads(base64.b64decode(re.search(r'name="vachacast-bootstrap" content="([^"]+)"',html)[1]))
                assert seed['session']['csrf']==session['csrf'] and seed['identity']['name']==identity['name']
                assert identity['description'] not in html
            html=req('/admin')[0].decode();asset=re.search(r'src="(/admin/assets/shell.js\?v=[a-f0-9]+)"',html)[1]
            _,h=req(asset,opener=anon);assert h['Cache-Control']=='public, max-age=31536000, immutable'
            raw,h2=req(asset,opener=anon,headers={'If-None-Match':h['ETag']},status=304);assert not raw and h2['ETag']==h['ETag']
            for path in ['/admin/assets/shell.js','/admin/assets/shell.js?v=old']:
                assert req(path,opener=anon)[1]['Cache-Control']=='no-cache'
            assert req('/admin/api/session')[1]['Cache-Control']=='no-store'
            req('/admin/api/logout',{},headers={'x-vachacast-csrf':''},status=403)
            report['checks'].append('HTTP: authenticated header/workspace bootstrap, safe Unicode/base64, protected303, API401/CSRF403, HTML/API no-store, fingerprinted immutable assets and ETag304')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=str(a.executable.resolve()),headless=True,args=['--no-sandbox'])
                ctx=browser.new_context(viewport={'width':1440,'height':1000});page=ctx.new_page();errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(base+'/admin/settings');page.locator('#password').fill(password);page.locator('#login-button').click()
                expect(page.locator('#station-name')).to_have_value(identity['name'])
                page.add_init_script('''window.navObservations=[];document.addEventListener('DOMContentLoaded',()=>{
                  const check=()=>window.navObservations.push({actions:getComputedStyle(document.querySelector('#header-session-actions')).display,boot:[...document.querySelectorAll('#boot,#air-boot,#page-boot')].some(e=>!e.hidden)});
                  check();new MutationObserver(check).observe(document.querySelector('.admin-header'),{attributes:true,subtree:true});});''')
                requests=[];page.on('request',lambda r:requests.append(r.url))
                cdp=ctx.new_cdp_session(page)
                cdp.send('Network.emulateNetworkConditions',{'offline':False,'latency':150,'downloadThroughput':128*1024,'uploadThroughput':128*1024})
                timings=[]
                for path,workspace in [paths[3],paths[0],paths[1],paths[2],paths[3],paths[0]]:
                    requests.clear();start=time.monotonic()
                    page.locator('.admin-header-nav a[href="'+path+'"]').click()
                    page.wait_for_url(base+path);expect(page.locator('#'+workspace)).to_be_visible()
                    if workspace=='workspace':expect(page.locator('#tracks tr')).to_have_count(1)
                    if path=='/admin/settings':expect(page.locator('#station-name')).to_have_value(identity['name'])
                    page.wait_for_load_state('networkidle')
                    obs=page.evaluate('window.navObservations');assert obs and all(x['actions']!='none' and not x['boot'] for x in obs),obs
                    assert not any('/admin/api/session' in x for x in requests),requests
                    assert not any('/admin?next=' in x for x in requests),requests
                    assert page.locator('.admin-header-right a').count()==5
                    timings.append({'path':path,'seconds':round(time.monotonic()-start,3)})
                cache=page.evaluate("performance.getEntriesByType('resource').filter(x=>x.name.includes('/admin/assets/')).map(x=>({name:x.name.split('/').pop(),transfer:x.transferSize}))")
                assert cache and all(x['transfer']==0 for x in cache),cache
                page.goto(base+'/admin/tracks/'+track);expect(page.locator('#editor-workspace')).to_be_visible()
                for width in [1440,390,320]:
                    page.set_viewport_size({'width':width,'height':900})
                    for path,workspace in paths:
                        page.goto(base+path);expect(page.locator('#'+workspace)).to_be_visible()
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(path,width)
                page.goto(base+'/admin/settings');page.locator('#station-name').fill('Несохранённое')
                page.on('dialog',lambda dialog:dialog.accept())
                page.locator('.admin-header-nav a[href="/admin/about"]').click();page.wait_for_url(base+'/admin/about')
                page.go_back();expect(page.locator('#station-name')).to_have_value('Несохранённое')
                # Login return path must never leave this origin.
                page.goto(base+'/admin?next=//example.invalid');page.wait_for_timeout(300);assert page.url.startswith(base+'/admin')
                page.locator('#logout').click();expect(page.locator('#login-view')).to_be_visible()
                page.goto(base+'/admin/settings');expect(page.locator('#login-view')).to_be_visible()
                assert not errors,errors
                report['checks'].append('Chromium: real header clicks under150ms/128KiBps, no auth fetch/redirect/full-page boot/header disappearance, warm assets transfer0; all5 pages at1440/390/320, back preserves unsaved data, no open redirect, logout/relogin guards')
                report['navigation_timings_including_networkidle']=timings;report['warm_assets']=cache
                browser.close()
            report['passed']=True
        finally:
            p.terminate();p.wait(timeout=10);log.close()
            (ROOT/'private/navigation-validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
