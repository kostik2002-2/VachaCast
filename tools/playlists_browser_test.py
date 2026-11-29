"""Exercise playlist creation/membership against an isolated real engine and synthetic uploads."""
import argparse,json,os,secrets,socket,subprocess,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import expect,sync_playwright
ROOT=Path(__file__).resolve().parents[1]
def open_playlist(page, identifier):
    button=page.locator('.library-nav [data-playlist="'+identifier+'"]')
    if identifier not in ['all','unassigned']:
        expect(page.locator('#playlist-menu-toggle')).to_be_enabled()
        page.locator('#playlist-menu-toggle').click()
    button.click();expect(button).to_have_attribute('aria-current','page')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--binary',type=Path,required=True);parser.add_argument('--executable',type=Path,required=True);parser.add_argument('--icecast',type=Path,required=True);args=parser.parse_args()
    (ROOT/'private').mkdir(exist_ok=True)
    report={'passed':False,'checks':[],'views':[]}
    with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='playlist-browser-') as directory:
        lab=Path(directory);fixtures=lab/'fixtures'
        subprocess.run(['python3',str(ROOT/'tools/generate_fixtures.py'),str(fixtures)],check=True,capture_output=True)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));ice_port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}';password=secrets.token_hex(24);source_password=secrets.token_hex(24)
        icecast=args.icecast.resolve();resources=icecast.parent.parent/'share/icecast2'
        cfg=lab/'icecast.xml'
        cfg.write_text(f'<icecast><location>Isolated lab</location><admin>lab@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{source_password}</source-password><relay-password>{secrets.token_hex(24)}</relay-password><admin-user>admin</admin-user><admin-password>{secrets.token_hex(24)}</admin-password></authentication><listen-socket><port>{ice_port}</port><bind-address>127.0.0.1</bind-address></listen-socket><fileserve>1</fileserve><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot><pidfile>{lab}/icecast.pid</pidfile></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
        ice_log=(lab/'icecast.log').open('wb');ice=subprocess.Popen([str(icecast),'-c',str(cfg)],stdout=ice_log,stderr=ice_log)
        long_track=fixtures/'long.mp3';subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=541.2:duration=120','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-metadata','artist=Long Browser Test','-metadata','title=Protected audio',str(long_track)],check=True,capture_output=True)

        env={**os.environ,'VACHACAST_DATA':str(lab/'data'),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':f'127.0.0.1:{ice_port}','VACHACAST_SOURCE_PASSWORD':source_password,'VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false'}
        log=(lab/'engine.log').open('wb');engine=subprocess.Popen([str(args.binary.resolve()),'serve'],cwd=ROOT,env=env,stdout=log,stderr=log)
        try:
            deadline=time.monotonic()+10
            while True:
                assert engine.poll() is None
                try:urllib.request.urlopen(base+'/api/status',timeout=1).close();break
                except OSError:assert time.monotonic()<deadline;time.sleep(.05)
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=str(args.executable),headless=True)
                try:
                    context=browser.new_context(viewport={'width':1440,'height':1100});page=context.new_page();errors=[];policy=[];external=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('console',lambda m:policy.append(m.text) if m.type=='error' and ('Content Security Policy' in m.text or 'Refused to' in m.text) else None)
                    page.on('request',lambda r:external.append(r.url) if not r.url.startswith(base+'/') else None)
                    page.goto(base+'/admin');page.locator('#login-view').wait_for(state='visible');page.locator('#password').fill(password);page.locator('#login-button').click();page.wait_for_url(base+'/admin/air');page.locator('.admin-header-nav a[href="/admin"]').click();page.locator('#workspace').wait_for(state='visible')
                    expect(page.locator('thead #playlist-move')).to_have_count(1)
                    expect(page.locator('#playlist-move')).to_be_disabled()
                    assert page.locator('.library-search #playlist-target').count()==0
                    assert page.locator('#playlist-move').inner_text()==''
                    expect(page.locator('#current-playlist')).to_have_text('Все треки')
                    expect(page.locator('#library-title')).to_have_text('Медиатека')
                    expect(page.locator('#library-count')).to_have_text('Треков: 0, исполнителей: 0, альбомов: 0')
                    expect(page.locator('#playlist-list [data-playlist="main"]')).to_have_text('Основная ротация (0)')
                    assert page.locator('#playlist-filter').count()==0
                    expect(page.locator('.library-nav > button, .library-nav .playlist-menu > button')).to_have_text(['Все треки','Не назначены','Плейлисты','Новый плейлист'])
                    assert page.locator('#selection-count').count()==0 and page.locator('#playlist-remove').count()==0
                    expect(page.locator('thead th')).to_have_text(['','Трек (0)','Плейлист','Действия'])
                    page.locator('#audio-file').set_input_files([str(long_track),str(fixtures/'test-1.mp3'),str(fixtures/'test-2.mp3')])
                    expect(page.locator('#upload-status')).to_have_text('Загружено: 3. Дубликатов: 0. Ошибок: 0.',timeout=60000)
                    expect(page.locator('#upload-dropzone')).to_be_enabled();expect(page.locator('.library-nav [data-playlist=\"'+'unassigned'+'\"]')).to_have_attribute('aria-current','page');expect(page.locator('#tracks tr')).to_have_count(3)
                    stats=context.request.get(base+'/admin/api/library').json()['media_stats']
                    summary='Треков: {tracks}, исполнителей: {artists}, альбомов: {albums}'.format(**stats)
                    expect(page.locator('#library-count')).to_have_text(summary);expect(page.locator('#track-count')).to_have_text('(3)')
                    page.locator('#select-page').check();expect(page.locator('#playlist-move')).to_be_enabled();page.locator('#select-page').uncheck()
                    create_posts=[]
                    page.on('request',lambda r:create_posts.append(r.url) if r.method=='POST' and r.url==base+'/admin/api/playlists' else None)
                    page.evaluate("""() => {
                      window.createDelays=[];let started=null;const d=document.querySelector('#create-dialog'),s=document.querySelector('#create-status');
                      new MutationObserver(()=>{
                        if(d.open && s.textContent==='Плейлист создан.' && started===null)started=performance.now();
                        if(!d.open && started!==null){window.createDelays.push(performance.now()-started);started=null;}
                      }).observe(d,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['open']});
                    }""")
                    page.locator('#playlist-new').click();expect(page.locator('#create-dialog')).to_be_visible();expect(page.locator('#playlist-name')).to_be_focused()
                    page.locator('#playlist-name').fill('   ');page.locator('#playlist-create').click();expect(page.locator('#create-error')).to_have_text('Введите название плейлиста.');assert not create_posts
                    page.keyboard.press('Escape');expect(page.locator('#create-dialog')).not_to_be_visible()
                    page.locator('#playlist-new').click();expect(page.locator('#playlist-name')).to_have_value('');expect(page.locator('#create-error')).to_be_hidden()
                    page.locator('#create-close').click();expect(page.locator('#create-dialog')).not_to_be_visible();assert not create_posts
                    name='<img src=x onerror="document.body.dataset.bad=1">'
                    pending_create=[]
                    def hold_create(route):
                        if route.request.method=='POST':pending_create.append(route)
                        else:route.continue_()
                    page.route(base+'/admin/api/playlists',hold_create)
                    page.locator('#playlist-new').click();page.locator('#playlist-name').fill(name);page.locator('#playlist-name').press('Enter')
                    expect(page.locator('#playlist-create')).to_be_disabled();expect(page.locator('#create-close')).to_be_disabled();expect(page.locator('#playlist-name')).to_be_disabled()
                    page.keyboard.press('Escape');expect(page.locator('#create-dialog')).to_be_visible();assert len(create_posts)==1 and len(pending_create)==1
                    response=pending_create[0].fetch();pending_create[0].fulfill(response=response);page.unroute(base+'/admin/api/playlists',hold_create)
                    expect(page.locator('#create-status')).to_have_text('Плейлист создан.');expect(page.locator('#create-dialog')).to_be_visible();expect(page.locator('#playlist-status')).to_have_text('')
                    expect(page.locator('#create-dialog')).not_to_be_visible(timeout=4500)
                    create_delays=page.evaluate('() => window.createDelays');assert len(create_delays)==1 and 1950<=create_delays[0]<3500,create_delays
                    other=context.request.get(base+'/admin/api/playlists').json()['items'][1]['id'];assert other!='main'
                    assert page.locator('body').get_attribute('data-bad') is None
                    assert page.locator('#playlist-new svg').count()==0;expect(page.locator('#playlist-new')).to_have_text('Новый плейлист')
                    # Server error remains in the creation window; no automatic retry/close.
                    page.locator('#playlist-new').click();page.locator('#playlist-name').fill(name);page.locator('#playlist-create').click()
                    expect(page.locator('#create-error')).to_contain_text('уже есть');expect(page.locator('#playlist-create')).to_be_enabled()
                    page.evaluate('() => new Promise(r=>setTimeout(r,2100))');expect(page.locator('#create-dialog')).to_be_visible();assert len(create_posts)==2
                    page.keyboard.press('Escape');expect(page.locator('#create-dialog')).not_to_be_visible()
                    # One focus supports slow typing across multiple debounced result refreshes.
                    page.locator('#search').click();page.locator('#search').press_sequentially('Synthetic chord',delay=260)
                    expect(page.locator('#search')).to_have_value('Synthetic chord');expect(page.locator('#search')).to_be_focused()
                    expect(page.locator('#nav-all')).to_have_attribute('aria-current','page');expect(page.locator('#tracks tr')).to_have_count(2)
                    page.keyboard.press('Control+A');page.keyboard.insert_text('Protected audio')
                    expect(page.locator('#search')).to_have_value('Protected audio');expect(page.locator('#tracks tr')).to_have_count(1);expect(page.locator('#search')).to_be_focused()
                    page.keyboard.press('Home');page.keyboard.press('ArrowRight');page.keyboard.insert_text('X')
                    expect(page.locator('#tracks tr')).to_have_count(0);expect(page.locator('#search')).to_be_focused()
                    assert page.locator('#search').evaluate('(e)=>e.selectionStart')==2
                    page.locator('#search').fill('');expect(page.locator('#tracks tr')).to_have_count(3);open_playlist(page,'unassigned')
                    # Dropdown keyboard and outside dismissal, including selection of main.
                    page.locator('#playlist-menu-toggle').focus();page.keyboard.press('ArrowDown')
                    expect(page.locator('#playlist-list [data-playlist="main"]')).to_be_focused();page.keyboard.press('Escape')
                    expect(page.locator('#playlist-list')).to_be_hidden();expect(page.locator('#playlist-menu-toggle')).to_be_focused()
                    page.locator('#playlist-menu-toggle').click();page.locator('#current-playlist').click();expect(page.locator('#playlist-list')).to_be_hidden()
                    def api(path):return context.request.get(base+path).json()
                    page.evaluate("""() => {
                      window.moveSuccessDelays=[]; let started=null;
                      const dialog=document.querySelector('#move-dialog'),status=document.querySelector('#move-status');
                      new MutationObserver(() => {
                        if (dialog.open && status.textContent.startsWith('Треки перенесены') && started===null) started=performance.now();
                        if (!dialog.open && started!==null) { window.moveSuccessDelays.push(performance.now()-started); started=null; }
                      }).observe(dialog,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['open']});
                    }""")
                    def expect_success():
                        expect(page.locator('#move-status')).to_contain_text('Треки перенесены')
                        expect(page.locator('#move-status')).to_be_visible();expect(page.locator('#move-dialog')).to_be_visible()
                        expect(page.locator('#playlist-status')).to_have_text('')
                        expect(page.locator('#playlist-target')).to_be_disabled()
                        expect(page.locator('#move-dialog')).not_to_be_visible(timeout=4500)
                        delay=page.evaluate('() => window.moveSuccessDelays.at(-1)');assert 1950<=delay<3500,delay
                    posts=[]
                    page.on('request',lambda request:posts.append(request.url) if request.method=='POST' and request.url.endswith('/tracks') else None)
                    def move_to(destination):
                        before=len(posts);page.locator('#playlist-move').click();expect(page.locator('#move-dialog')).to_be_visible();expect(page.locator('#playlist-target')).to_be_enabled()
                        assert page.locator('#move-dialog button[type="submit"]').count()==0
                        assert page.locator('#playlist-target option[value=""]:not([hidden])').count()==0
                        assert page.locator('#playlist-target').evaluate('(s)=>s.selectedOptions[0].textContent === [...s.options].find(o=>!o.hidden).textContent')
                        page.locator('#playlist-target').select_option(destination)
                        expect_success()
                        assert len(posts)==before+1
                    records=api('/admin/api/library')['items'];first=next(t for t in records if t['artist']=='Long Browser Test')
                    row=page.locator('#tracks tr').filter(has=page.locator('.track-title-link[href="/admin/tracks/'+first['id']+'"]'))
                    row.locator('.track-select').check()
                    # Escape cancels without mutation; errors remain inside the dialog.
                    loading=[]
                    page.route(base+'/admin/api/playlists',lambda route:loading.append(route),times=1)
                    page.locator('#playlist-move').click();expect(page.locator('#move-dialog')).to_be_visible()
                    page.evaluate("() => Promise.all(document.querySelector('#move-dialog').getAnimations().map(a=>a.finished))")
                    before_box=page.locator('#move-dialog').evaluate('(d)=>({y:d.getBoundingClientRect().y,height:d.getBoundingClientRect().height})')
                    assert len(loading)==1
                    assert page.locator('#playlist-target').evaluate('(s)=>s.selectedOptions[0].textContent.trim().length > 0')
                    assert not posts
                    response=loading[0].fetch();loading[0].fulfill(response=response);expect(page.locator('#playlist-target')).to_be_enabled()
                    page.evaluate('() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
                    after_box=page.locator('#move-dialog').evaluate('(d)=>({y:d.getBoundingClientRect().y,height:d.getBoundingClientRect().height})')
                    assert abs(before_box['height']-after_box['height'])<1 and abs(before_box['y']-after_box['y'])<1,(before_box,after_box)
                    page.emulate_media(reduced_motion='reduce');assert page.locator('#move-dialog').evaluate('(d)=>getComputedStyle(d).animationName')=='none'
                    page.emulate_media(reduced_motion='no-preference');page.keyboard.press('Escape');expect(page.locator('#move-dialog')).not_to_be_visible();assert not posts
                    page.route(base+'/admin/api/playlists/main/tracks',lambda route:route.fulfill(status=409,content_type='application/json',body=json.dumps({'message':'Плейлист изменился. Повторите выбор.'})),times=1)
                    page.locator('#playlist-move').click();expect(page.locator('#playlist-target')).to_be_enabled();page.locator('#playlist-target').press('ArrowDown')
                    page.locator('#playlist-target').press('Enter')
                    expect(page.locator('#move-error')).to_contain_text('Плейлист изменился');expect(page.locator('#move-dialog')).to_be_visible();assert len(posts)==1
                    page.evaluate('() => new Promise(r=>setTimeout(r,2100))');expect(page.locator('#move-dialog')).to_be_visible()
                    assert api('/admin/api/library?playlist=unassigned')['total']==3
                    page.locator('#move-close').click();expect(page.locator('#move-dialog')).not_to_be_visible()
                    # A held real request locks controls, prevents Escape, then succeeds once.
                    pending=[]
                    page.route(base+'/admin/api/playlists/main/tracks',lambda route:pending.append(route),times=1)
                    page.locator('#playlist-move').click();expect(page.locator('#playlist-target')).to_be_enabled()
                    for label,size in [('desktop',{'width':1440,'height':1100}),('mobile',{'width':390,'height':844}),('narrow',{'width':320,'height':700})]:
                        page.set_viewport_size(size);expect(page.locator('#move-dialog')).to_be_visible()
                        assert page.locator('#move-dialog').evaluate('(d)=>d.scrollWidth<=d.clientWidth')
                        assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth')
                        page.screenshot(path=str(ROOT/'private'/('move-dialog-'+label+'.png')))
                    page.set_viewport_size({'width':1440,'height':1100})
                    page.locator('#playlist-target').select_option('main');expect(page.locator('#playlist-target')).to_be_disabled();expect(page.locator('#move-close')).to_be_disabled();page.keyboard.press('Escape');expect(page.locator('#move-dialog')).to_be_visible()
                    assert len(pending)==1
                    response=pending[0].fetch();pending[0].fulfill(response=response)
                    expect_success()
                    assert len(posts)==2
                    expect(page.locator('#tracks tr')).to_have_count(2)
                    deadline=time.monotonic()+12
                    while (api('/api/nowplaying').get('now_playing') or {}).get('song',{}).get('id')!=first['id']:
                        assert time.monotonic()<deadline;time.sleep(.1)
                    page.locator('#select-page').check();move_to(other);expect(page.locator('#tracks tr')).to_have_count(0)
                    open_playlist(page, 'main');expect(page.locator('#tracks tr')).to_have_count(1)
                    page.locator('#search').fill('Synthetic chord');expect(page.locator('.library-nav [data-playlist=\"'+'all'+'\"]')).to_have_attribute('aria-current','page');expect(page.locator('#tracks tr')).to_have_count(2)
                    page.locator('#tracks .track-playlist a').first.click();expect(page.locator('.library-nav [data-playlist=\"'+other+'\"]')).to_have_attribute('aria-current','page');expect(page.locator('#search')).to_have_value('');expect(page.locator('#tracks tr')).to_have_count(2)
                    open_playlist(page, 'main');expect(page.locator('#tracks tr')).to_have_count(1)
                    page.locator('#select-page').check();move_to(other);expect(page.locator('#tracks tr')).to_have_count(0)
                    assert api('/admin/api/library?playlist='+other)['total']==3
                    assert all(len(t['playlists'])==1 for t in api('/admin/api/library')['items'])
                    open_playlist(page, other);expect(page.locator('#tracks tr')).to_have_count(3)
                    page.once('dialog',lambda d:d.dismiss());page.locator('#playlist-delete').click();expect(page.locator('#tracks tr')).to_have_count(3)
                    dialogs=[]
                    def accept(dialog):dialogs.append(dialog.message);dialog.accept()
                    page.once('dialog',accept);page.locator('#playlist-delete').click()
                    expect(page.locator('#playlist-status')).to_contain_text('Плейлист удалён.');expect(page.locator('#playlist-status')).to_contain_text('не удалён, потому что он в эфире');expect(page.locator('#playlist-status')).to_contain_text('Основная ротация')
                    expect(page.locator('#tracks tr')).to_have_count(1);assert 'все его треки' in dialogs[0]
                    assert api('/api/nowplaying')['now_playing']['song']['id']==first['id']
                    assert api('/admin/api/library?playlist=main')['total']==1
                    assert (lab/'data/library'/(first['id']+'.mp3')).read_bytes()==long_track.read_bytes()
                    open_playlist(page, 'main');expect(page.locator('#tracks tr')).to_have_count(1)
                    expect(page.locator('#playlist-delete')).to_be_hidden();expect(page.locator('#current-playlist')).to_have_text('Основная ротация')
                    expect(page.locator('#playlist-settings')).to_be_hidden();expect(page.locator('#track-count')).to_have_text('(1)')
                    session=api('/admin/api/session');main=next(t for t in api('/admin/api/playlists')['items'] if t['id']=='main')
                    protected=context.request.post(base+'/admin/api/playlists/main/delete',headers={'Origin':base,'X-VachaCast-CSRF':session['csrf']},data={'revision':main['revision']})
                    assert protected.status==403 and protected.json()['error']=='main_playlist_protected'
                    assert api('/admin/api/library?playlist=main')['total']==1
                    assert len(api('/admin/api/playlists')['items'])==1
                    page.locator('#select-page').check();expect(page.locator('#playlist-move')).to_be_enabled();page.locator('#select-page').uncheck()
                    page.locator('#audio-file').set_input_files(str(fixtures/'test-1.mp3'));expect(page.locator('#upload-status')).to_contain_text('Трек загружен:',timeout=60000);expect(page.locator('#upload-dropzone')).to_be_enabled();expect(page.locator('#tracks tr')).to_have_count(1)
                    open_playlist(page, 'all');expect(page.locator('#tracks tr')).to_have_count(2);page.locator('#select-page').check()
                    page.once('dialog',lambda d:d.dismiss());page.locator('#tracks-delete').click();expect(page.locator('#tracks tr')).to_have_count(2)
                    page.once('dialog',accept);page.locator('#tracks-delete').click();expect(page.locator('#tracks tr')).to_have_count(1);expect(page.locator('#playlist-status')).to_contain_text('не удалён, потому что он в эфире')
                    success_delays=page.evaluate('() => window.moveSuccessDelays')
                    page.reload();page.locator('#workspace').wait_for(state='visible');expect(page.locator('#tracks tr')).to_have_count(1)
                    assert api('/admin/api/library?playlist=unassigned')['total']==0
                    for image in page.locator('#tracks img').all():image.evaluate('(i)=>i.decode()')
                    for label,size in [('desktop',{'width':1440,'height':1100}),('mobile',{'width':390,'height':844}),('narrow',{'width':320,'height':700})]:
                        page.set_viewport_size(size);page.evaluate('() => scrollTo(0,0)')
                        assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth')
                        assert page.locator('.table-responsive').evaluate('(table)=>table.scrollWidth<=table.clientWidth')
                        title=page.locator('#current-playlist').bounding_box();menu=page.locator('.library-nav').bounding_box()
                        move=page.locator('#playlist-move').bounding_box();trash=page.locator('#tracks-delete').bounding_box();search=page.locator('#search').bounding_box()
                        assert move['x']+move['width']<=trash['x'] and abs(move['y']-trash['y'])<2
                        assert page.locator('.library-search #search').count()==1
                        header=page.locator('thead th').last.bounding_box()
                        assert trash['x']>=header['x'] and trash['x']+trash['width']<=header['x']+header['width']+1 and trash['y']>=header['y']
                        assert page.locator('thead #tracks-delete').count()==1
                        assert menu['y']>=title['y']+title['height']
                        heading=page.locator('.playlist-heading-row').bounding_box()
                        assert abs(search['width']/heading['width']-.25)<.005
                        assert abs(search['x']+search['width']-heading['x']-heading['width'])<1
                        assert abs(search['y']+search['height']/2-heading['y']-heading['height']/2-2)<1
                        assert page.locator('.library-search svg.bi-search').count()==1
                        assert not page.locator('#search').get_attribute('placeholder')
                        page.locator('#playlist-menu-toggle').click();expect(page.locator('#playlist-list')).to_be_visible()
                        dropdown=page.locator('#playlist-list').bounding_box();assert dropdown['x']>=0 and dropdown['x']+dropdown['width']<=size['width']
                        page.screenshot(path=str(ROOT/'private'/('playlist-menu-'+label+'.png')))
                        page.keyboard.press('Escape')
                        page.locator('#playlist-new').click();expect(page.locator('#create-dialog')).to_be_visible()
                        assert page.locator('#create-dialog').evaluate('(d)=>d.scrollWidth<=d.clientWidth')
                        page.screenshot(path=str(ROOT/'private'/('playlist-create-'+label+'.png')))
                        page.keyboard.press('Escape')
                        assert page.locator('#tracks .playlist-link').first.is_visible()
                        assert 'Эфир использует' not in page.locator('#workspace').inner_text()
                        page.screenshot(path=str(ROOT/'private'/('playlists-'+label+'.png')),full_page=True)
                        report['views'].append({'name':label,'width':size['width'],'no_overflow':True})
                    assert not errors and not policy and not external,(errors,policy,external)
                    report.update(passed=True,browser_version=browser.version,page_errors=errors,csp_errors=policy,external_requests=external,success_delays_ms=success_delays,create_success_delays_ms=create_delays,create_cancel_validation_error_and_lock_passed=True,playlist_menu_passed=True,loading_box_stable=True,reduced_motion_supported=True)
                    report['checks']=['Search retains focus during slow typing across debounce refreshes, whole-string insertion and mid-word caret position','Menu replaces selector/icon; create modal validates, cancels, locks pending, retains duplicate error and closes about2000ms after success','Stable loading box and reduced-motion support; success stays inside modal for about2000ms; one request per choice; MP3 bytes unchanged','Global search opens all tracks; playlist column links open the destination and clear search','Cancel/confirm playlist deletion; on-air song remains playing and moves to main; all other tracks trashed','Main delete/clear forbidden by UI and API; bulk delete skips on-air song; no selected counter or album/time columns','Only-main disabled; Escape cancel/error retained/pending locked; modal/table layout at 1440/390/320; header transfer left of trash, no JS/CSP/external errors']
                finally:browser.close()
        finally:engine.terminate();engine.wait(timeout=10);ice.terminate();ice.wait(timeout=10)
    (ROOT/'private/playlists-browser.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
