"""Real synthetic audio, scheduler restart, frame-copy and modal checks. Own loopback lab only."""
import argparse, hashlib, http.cookiejar, json, os, secrets, socket, sqlite3, subprocess, tempfile, time, urllib.error, urllib.request
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); return s.getsockname()[1]

def frames(data):
    at = 0; result = []
    if data[:3] == b'ID3':
        size = 0
        for b in data[6:10]: size = (size << 7) | b
        at = 10 + size
    end = len(data) - (128 if data[-128:-125] == b'TAG' else 0)
    while at < end:
        h = int.from_bytes(data[at:at+4], 'big')
        assert h >> 21 == 0x7ff and (h >> 12) & 15 == 14
        size = 144 * 320000 // 44100 + ((h >> 9) & 1)
        assert at + size <= end
        frame = data[at:at+size]
        if frame[36:40] != b'Info': result.append(frame)
        at += size
    assert at == end
    return result

def main():
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--binary',type=Path,required=True); ap.add_argument('--icecast',type=Path,required=True); ap.add_argument('--executable',type=Path,required=True);args=ap.parse_args()
    (ROOT/'private').mkdir(exist_ok=True)
    report={'passed':False,'checks':[]}; processes=[]
    with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='playlist-settings-') as d:
        lab=Path(d); data=lab/'data';data.mkdir();password=secrets.token_hex(24); source_password=secrets.token_hex(24)
        http_port,ice_port=port(),port();base=f'http://127.0.0.1:{http_port}'
        env={**os.environ,'VACHACAST_DATA':str(data),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{http_port}','VACHACAST_ICECAST':f'127.0.0.1:{ice_port}','VACHACAST_SOURCE_PASSWORD':source_password,'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','RUST_LOG':'info'}
        binary=args.binary.resolve();originals=[]
        for i in range(5):
            p=lab/f'{i}.mp3'; duration=2.0 if i<2 else .65
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'sine=frequency={210+i*127}:duration={duration}','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-metadata','artist=Same','-metadata','title=Same','-metadata','album=Same',str(p)],check=True,capture_output=True)
            subprocess.run([str(binary),'import',str(p)],env=env,check=True,capture_output=True);originals.append(p)
        # Same exact audio is now accepted under an independent upload ID.
        result=subprocess.run([str(binary),'import',str(originals[2])],env=env,capture_output=True,check=True)
        repeated=json.loads(result.stdout.strip().splitlines()[-1])
        with sqlite3.connect(data/'vachacast.sqlite3') as c:
            c.execute('DELETE FROM track_sources WHERE track_id=?',(repeated['id'],));c.execute('DELETE FROM tracks WHERE id=?',(repeated['id'],))
        (data/'library'/f"{repeated['id']}.mp3").unlink()
        with sqlite3.connect(data/'vachacast.sqlite3') as c:
            ids=[c.execute('SELECT track_id FROM track_sources WHERE filename=?',(p.name,)).fetchone()[0] for p in originals]
            for i in range(5):assert (data/'library'/f'{ids[i]}.mp3').read_bytes()==originals[i].read_bytes()
            c.executemany('INSERT INTO playlist_tracks VALUES(?,?)',[('main',i) for i in ids[:2]])
        report['checks'].append('Five real MP3 imports retain source bytes; three different one-name jingles accepted; exact audio repeat accepted independently')
        icecast=args.icecast.resolve();resources=icecast.parent.parent/'share/icecast2';cfg=lab/'icecast.xml'
        cfg.write_text(f'<icecast><location>Isolated</location><admin>lab@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{source_password}</source-password><relay-password>{secrets.token_hex(24)}</relay-password><admin-user>admin</admin-user><admin-password>{secrets.token_hex(24)}</admin-password></authentication><listen-socket><port>{ice_port}</port><bind-address>127.0.0.1</bind-address></listen-socket><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot><pidfile>{lab}/icecast.pid</pidfile></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
        ice_log=(lab/'ice.log').open('wb');processes.append(subprocess.Popen([str(icecast),'-c',str(cfg)],stdout=ice_log,stderr=ice_log))
        jar=http.cookiejar.CookieJar();client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));csrf=''
        def request(path,body=None,status=200,csrf_override=None):
            headers={'Content-Type':'application/json'}
            if csrf_override is not False:headers['X-VachaCast-CSRF']=csrf_override or csrf
            r=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),headers)
            try:response=client.open(r,timeout=5)
            except urllib.error.HTTPError as e:response=e
            raw=response.read();assert response.status==status,(path,response.status,raw[:200])
            return json.loads(raw) if raw else None
        def wait(fn,timeout=20):
            deadline=time.monotonic()+timeout
            while True:
                value=fn()
                if value:return value
                assert time.monotonic()<deadline,'wait timed out';time.sleep(.04)
        def start():
            log=(lab/f'engine-{len(processes)}.log').open('wb');p=subprocess.Popen([str(binary),'serve'],env=env,cwd=ROOT,stdout=log,stderr=log);processes.append(p)
            def ready():
                assert p.poll() is None
                try:return request('/api/status')
                except OSError:return None
            wait(ready);return p
        def rows(sql,*params):
            with sqlite3.connect(data/'vachacast.sqlite3') as c:return c.execute(sql,params).fetchall()
        def plays():return rows('SELECT p.id,p.track_id,p.started,p.ended,p.status,o.kind FROM plays p JOIN play_origins o ON o.play_id=p.id ORDER BY p.id')
        def settings(id,**changes):
            s=request('/admin/api/playlists/'+id+'/settings')['settings'];s.update(changes);request('/admin/api/playlists/'+id+'/settings',s,204);return s
        saved_audio=[]
        def collect_hls():
            paths=sorted((data/'hls').glob('*.mp3'),key=lambda p:int(p.stem.split('-')[-1]))
            if paths:saved_audio.append(b''.join(b''.join(frames(p.read_bytes())) for p in paths))
        try:
            engine=start();request('/admin/api/air',status=401);csrf=request('/admin/api/login',{'password':password})['csrf']
            p=request('/admin/api/playlists',{'name':'Jingles'},201)['playlist'];pid=p['id']
            request('/admin/api/playlists/'+pid+'/tracks',{'revision':p['revision'],'action':'move','ids':ids[2:]},204)
            request('/admin/api/playlists/main/settings',status=400)
            s=request('/admin/api/playlists/'+pid+'/settings')['settings'];assert not s['enabled']
            request('/admin/api/playlists/'+pid+'/settings',s,403,False)
            request('/admin/api/playlists/'+pid+'/settings',{**s,'every':0},400)
            settings(pid,enabled=True,every=2)
            forecast=wait(lambda:(v if v['current'] else None) if (v:=request('/admin/api/air')) else None)
            assert len(forecast['upcoming'])==10 and any(p['reason']=='interval' for p in forecast['upcoming'])
            anchor=forecast['current']['play_id']
            expected=[(p['track']['id'],p['reason']) for p in forecast['upcoming']]
            wait(lambda:len([p for p in plays() if p[0]>anchor])>=10,40)
            actual=[(p[1],p[5]) for p in plays() if p[0]>anchor][:10]
            assert actual==expected,(actual,expected)
            report['checks'].append('Read-only ten-item Air forecast including random jingles matches the next ten real starts')
            request('/admin/api/playlists/'+pid+'/settings',s,409)
            wait(lambda: len([p for p in plays() if p[5]=='interval'])>=2,30)
            collect_hls();engine.terminate();engine.wait(timeout=10);jar.clear();engine=start();csrf=request('/admin/api/login',{'password':password})['csrf']
            wait(lambda:len([p for p in plays() if p[5]=='interval'])>=6,40)
            jingles=[p for p in plays() if p[5]=='interval'];assert len(set(p[1] for p in jingles[:3]))==3;assert len(set(p[1] for p in jingles[3:6]))==3;assert all(a[1]!=b[1] for a,b in zip(jingles,jingles[1:]))
            # Completed main tracks between interval starts, including a restart interruption.
            for a,b in zip(jingles,jingles[1:]):assert len([p for p in plays() if a[0]<p[0]<b[0] and p[4]=='completed' and p[5]=='main'])==2
            report['checks'].append('Real interval inserts after two completed main tracks; inserted tracks excluded; shuffled ID cycles persist across engine restart')
            settings(pid,every=None)
            # Wait for the beginning of a fresh main song, schedule before its natural end.
            def fresh_main():
                r=plays()[-1];return r if r[5]=='main' and r[4]=='playing' and time.time()-r[2]<.25 else None
            before=wait(fresh_main,5);scheduled=int(time.time())+1;settings(pid,schedule_at=scheduled,interrupt=False)
            forecast=request('/admin/api/air');assert not forecast['current']['will_interrupt'];assert forecast['upcoming'][0]['reason']=='scheduled'
            scheduled_play=wait(lambda:next((p for p in plays() if p[0]>before[0] and p[5]=='scheduled'),None),6)
            previous=next(p for p in plays() if p[0]==before[0]);assert previous[4]=='completed';assert scheduled_play[2]>=scheduled;assert scheduled_play[1]==forecast['upcoming'][0]['track']['id']
            assert request('/admin/api/playlists/'+pid+'/settings')['settings']['schedule_status']=='played'
            report['checks'].append('Exact-date one-shot waits for current track completion and is consumed once')
            before=wait(fresh_main,5);scheduled=int(time.time())+1;settings(pid,schedule_at=scheduled,interrupt=True)
            forecast=request('/admin/api/air');assert forecast['current']['will_interrupt'];assert forecast['upcoming'][0]['reason']=='scheduled'
            scheduled_play=wait(lambda:next((p for p in plays() if p[0]>before[0] and p[5]=='scheduled'),None),5)
            previous=next(p for p in plays() if p[0]==before[0]);assert previous[4]=='interrupted';assert scheduled_play[1]==forecast['upcoming'][0]['track']['id'];assert 0<=scheduled_play[2]-scheduled<.5,(scheduled_play[2],scheduled)
            count=len([p for p in plays() if p[5]=='scheduled']);collect_hls();engine.terminate();engine.wait(timeout=10);jar.clear();engine=start();csrf=request('/admin/api/login',{'password':password})['csrf'];time.sleep(2.5)
            assert len([p for p in plays() if p[5]=='scheduled'])==count
            report['checks'].append('Interrupt switches at a complete MP3 batch within 0.5 seconds in the lab; restart does not replay a consumed event')
            # Browser UI, arbitrary browser timezone: display is always explicit Moscow.
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=str(args.executable),headless=True)
                context=browser.new_context(viewport={'width':1440,'height':1000},timezone_id='America/Los_Angeles');page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(base+'/admin');page.locator('#password').fill(password);page.locator('#login-button').click();page.wait_for_url(base+'/admin/air');page.locator('.admin-header-nav a[href="/admin"]').click();expect(page.locator('#workspace')).to_be_visible()
                page.locator('#playlist-menu-toggle').click();page.locator('[data-playlist="'+pid+'"]').click();page.locator('#playlist-settings').click()
                expect(page.locator('#settings-save')).to_be_enabled();expect(page.locator('#settings-schedule-state')).to_contain_text('уже выполнен')
                page.locator('#settings-enabled').uncheck();page.locator('#settings-name').fill('Renamed jingles');page.locator('#settings-date').fill('2026-12-12T15:00');page.locator('#settings-interrupt').select_option('false')
                for width in [1440,390,320]:
                    page.set_viewport_size({'width':width,'height':900});box=page.locator('#settings-dialog').bounding_box();assert box['x']>=0 and box['x']+box['width']<=width+1
                    assert page.locator('#settings-dialog').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
                page.locator('#settings-save').click();expect(page.locator('#settings-status')).to_have_text('Настройки сохранены.');began=time.monotonic();expect(page.locator('#settings-close')).to_be_disabled();page.keyboard.press('Escape');expect(page.locator('#settings-dialog')).to_be_visible();expect(page.locator('#settings-dialog')).not_to_be_visible(timeout=4000);delay=time.monotonic()-began;assert 1.7<=delay<=3
                s=request('/admin/api/playlists/'+pid+'/settings')['settings'];assert s['name']=='Renamed jingles' and not s['enabled'] and s['schedule_at']==1797076800,s
                page.locator('#playlist-settings').click();expect(page.locator('#settings-date')).to_have_value('2026-12-12T15:00');page.locator('#settings-close').click();assert not errors,errors
                report['modal_delay_seconds']=round(delay,3);report['checks'].append('Settings modal rename, Moscow timezone roundtrip, date/mode controls, saved message, locked pending and two-second close at 1440/390/320px; no JS errors')
                # Same authenticated session follows the new header link into the Air page.
                page.set_viewport_size({'width':1440,'height':1100})
                page.locator('.admin-header-nav a[href="/admin/air"]').click();expect(page.locator('#air-workspace')).to_be_visible()
                assert page.locator('#air-refresh').count()==0;expect(page.locator('header #logout')).to_be_visible()
                expect(page.locator('#air-title')).to_have_text('Эфир');expect(page.locator('#air-history li')).to_have_count(10);expect(page.locator('#air-upcoming li')).to_have_count(10)
                assert context.request.get(base+'/admin/api/air').json()['history'][0]['play_id'] is not None
                assert page.locator('#air-history [data-reason="interval"]').count()>0 or page.locator('#air-history [data-reason="scheduled"]').count()>0
                assert page.locator('[draggable=true],#air-history button,#air-upcoming button').count()==0
                assert page.locator('#air-player').evaluate('(a)=>a.paused')
                page.locator('#air-player').click(position={'x':25,'y':27})
                page.wait_for_function('()=>{const a=document.querySelector("#air-player");return !a.paused && a.currentTime>.5 && a.error===null}',timeout=10000)
                page.locator('#air-player').evaluate('(a)=>{window.airAudio=a;}');page.wait_for_timeout(2400)
                assert page.locator('#air-player').evaluate('(a)=>a===window.airAudio && !a.paused && a.currentTime>1')
                for width in [1440,390,320]:
                    page.set_viewport_size({'width':width,'height':900});assert page.evaluate('()=>document.documentElement.scrollWidth<=innerWidth')
                    for selector in ['#air-player','#air-history','#air-upcoming']:
                        box=page.locator(selector).bounding_box();assert box['x']>=0 and box['x']+box['width']<=width+1
                page.locator('#air-player').evaluate('(a)=>a.pause()')
                def unavailable(route):route.fulfill(status=503,json={'message':'Тест недоступности'})
                page.route('**/admin/api/air',unavailable);expect(page.locator('#air-error')).to_contain_text('последние полученные данные');expect(page.locator('#air-history li')).to_have_count(10)
                page.unroute('**/admin/api/air',unavailable);expect(page.locator('#air-error')).to_be_hidden()
                saved=context.request.get(base+'/admin/api/air').json()
                def empty(route):route.fulfill(json={**saved,'current':None,'history':[],'upcoming':[],'is_online':False})
                page.route('**/admin/api/air',empty);expect(page.locator('#air-current-title')).to_have_text('Сейчас ничего не играет');expect(page.locator('#air-history-empty')).to_be_visible();expect(page.locator('#air-upcoming-empty')).to_be_visible()
                page.unroute('**/admin/api/air',empty)
                csrf_browser=context.request.get(base+'/admin/api/session').json()['csrf'];logout=context.request.post(base+'/admin/api/logout',data={},headers={'X-VachaCast-CSRF':csrf_browser});assert logout.status==204
                expect(page.locator('#air-login')).to_be_visible();assert page.locator('#air-player').evaluate('(a)=>a.paused && !a.getAttribute("src")')
                assert not errors,errors
                report['checks'].append('Air header navigation, 10 history/10 upcoming including inserted items, native MP3 playback survives refresh, 1440/390/320 layout, stale-data and empty states, session expiry stops audio, no reordering controls or JS errors')
                browser.close()
            collect_hls()
            known={hashlib.sha256(f).digest() for original in originals for f in frames(original.read_bytes())}
            for i,audio in enumerate(saved_audio):
                ff=frames(audio);assert all(hashlib.sha256(f).digest() in known for f in ff);out=lab/f'wire-{i}.mp3';out.write_bytes(audio)
                decoded=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(out),'-f','null','-'],capture_output=True);assert decoded.returncode==0,decoded.stderr.decode()
            report['frame_count']=sum(len(frames(audio)) for audio in saved_audio);report['checks'].append('Every captured HLS MPEG frame matches an original source frame; concatenated streams decode with FFmpeg -xerror across interval and interrupt transitions')
            report['passed']=True
        finally:
            for p in reversed(processes):
                if p.poll() is None:p.terminate();p.wait(timeout=10)
            (ROOT/'private/playlist-settings-test.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
