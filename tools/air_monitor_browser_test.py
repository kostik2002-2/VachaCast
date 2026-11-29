"""Actual protected owner audio and independent MP3/HLS selection in Comet."""
import argparse,json,os,time,traceback
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--state',type=Path,required=True);ap.add_argument('--executable',type=Path,required=True);ap.add_argument('--headful',action='store_true');a=ap.parse_args()
 state=json.loads(a.state.read_text());base=state['base'];password=state['password'];report={'passed':False}
 try:
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=str(a.executable),headless=not a.headful)
   try:
    ctx=browser.new_context(viewport={'width':1440,'height':1000});page=ctx.new_page();errors=[];segments=[];writes=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    cdp=ctx.new_cdp_session(page);cdp.send('Network.enable')
    cdp.on('Network.requestWillBeSent',lambda p:report.setdefault('document_requests',[]).append({'url':p['request']['url'],'initiator':p.get('initiator')}) if p.get('type')=='Document' else None)
    page.on('framenavigated',lambda f:report.setdefault('navigations',[]).append(f.url) if f==page.main_frame else None)
    page.on('console',lambda m:errors.append(m.text) if m.type=='error' and 'Content Security Policy' in m.text else None)
    page.on('request',lambda r:segments.append(r.url) if '/monitor-hls/' in r.url and r.url.endswith('.mp3') else None)
    page.on('request',lambda r:writes.append(r.url) if r.method not in ['GET','HEAD'] else None)
    for path in ['/admin/api/monitor','/admin/monitor-hls/live.m3u8','/admin/monitor-hls/0123456789abcdef-0000000001.mp3']:
     assert ctx.request.get(base+path).status==401
    response=ctx.request.post(base+'/admin/api/login',data={'password':password});assert response.ok
    page.goto(base+'/admin/air')
    page.wait_for_function('()=>document.querySelector("#air-updated").textContent.length>0')
    page.wait_for_timeout(300)
    expect(page.locator('#air-workspace')).to_be_visible();expect(page.locator('#air-monitor-hls')).not_to_be_checked()
    def api(path):r=ctx.request.get(base+path);assert r.ok;return r.json()
    monitor=api('/admin/api/monitor');assert monitor['hls_ready'] and monitor['delay_seconds']==600
    before={p:api(p) for p in ['/admin/api/broadcast','/admin/api/playback','/admin/api/settings','/admin/api/listener-statistics']}
    before['/admin/api/playback']=before['/admin/api/playback']['settings']
    writes.clear()
    audio=page.locator('#air-player');expect(audio).to_have_attribute('src','/admin/monitor.mp3')
    audio.evaluate('a=>a.play()')
    page.wait_for_timeout(1000)
    report['mp3_debug']=page.evaluate('()=>{const a=document.querySelector("#air-player");return {paused:a.paused,time:a.currentTime,ready:a.readyState,error:a.error?.message,network:a.networkState,src:a.currentSrc,note:document.querySelector("#air-monitor-note").textContent}}')
    print(json.dumps({'mp3_debug':report['mp3_debug']}),flush=True)
    page.wait_for_function('()=>!document.querySelector("#air-player").paused&&document.querySelector("#air-player").currentTime>.2')
    page.locator('#air-monitor-hls').check()
    try:
     page.wait_for_function('()=>VachaCastAirMonitor.hls&&!document.querySelector("#air-player").paused&&document.querySelector("#air-player").currentTime>110',timeout=30000)
    except Exception:
     report['switch_debug']=page.evaluate('()=>{const a=document.querySelector("#air-player"),h=VachaCastAirMonitor.hls;return {paused:a.paused,time:a.currentTime,ready:a.readyState,error:a.error?.message,edge:h?.latestLevelDetails?.edge,hls:!!h,mode:VachaCastAirMonitor.mode,note:document.querySelector("#air-monitor-note").textContent}}')
     raise
    lag=page.evaluate('()=>VachaCastAirMonitor.hls.latestLevelDetails.edge-document.querySelector("#air-player").currentTime')
    assert 585<lag<610,lag
    assert segments and all('/admin/monitor-hls/' in s for s in segments)
    for width in [1440,768,390,320]:
     page.set_viewport_size({'width':width,'height':1000});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     if width==1440:
      bar=page.locator('#air-player-bar').bounding_box();switch=page.locator('.air-monitor-mode').bounding_box();assert switch['x']>bar['x']+bar['width']/2
     if width in [1440,390]:page.locator('#air-player-bar').screenshot(path=str(ROOT/f'private/air-monitor-{width}.png'))
    page.locator('#air-monitor-hls').uncheck()
    page.wait_for_function('()=>VachaCastAirMonitor.mode==="mp3"&&!document.querySelector("#air-player").paused&&document.querySelector("#air-player").currentTime>.1',timeout=15000)
    audio.evaluate('a=>a.pause()');page.locator('#air-monitor-hls').check()
    page.wait_for_function('()=>!!VachaCastAirMonitor.hls',timeout=15000);page.wait_for_timeout(1000);assert audio.evaluate('a=>a.paused')
    page.reload();expect(page.locator('#air-monitor-hls')).to_be_checked();page.wait_for_timeout(1000);assert audio.evaluate('a=>a.paused')
    second=browser.new_context();other=second.new_page();other.goto(base+'/admin');other.locator('#password').fill(password);other.locator('#login-button').click();other.wait_for_url(base+'/admin/air')
    expect(other.locator('#air-monitor-hls')).not_to_be_checked();second.close()
    page.locator('#air-monitor-hls').uncheck()
    cold={'value':True}
    def cold_policy(route):
     value=dict(monitor)
     if cold['value']:value.update(hls_ready=False,published_hls_seconds=120)
     route.fulfill(status=200,content_type='application/json',body=json.dumps(value))
    page.route('**/admin/api/monitor',cold_policy);page.locator('#air-monitor-hls').check()
    expect(page.locator('#air-monitor-note')).to_contain_text('подготавливается')
    assert page.evaluate('VachaCastAirMonitor.hls===null') and audio.get_attribute('src') is None
    cold['value']=False;page.wait_for_function('()=>!!VachaCastAirMonitor.hls',timeout=10000)
    page.unroute('**/admin/api/monitor',cold_policy)
    page.locator('#air-monitor-hls').uncheck();page.locator('#air-monitor-hls').check();page.locator('#air-monitor-hls').uncheck();page.wait_for_timeout(1000)
    assert page.evaluate('VachaCastAirMonitor.mode==="mp3"&&VachaCastAirMonitor.hls===null')
    for path,value in before.items():
     current=api(path)
     if path=='/admin/api/playback':current=current['settings']
     if path=='/admin/api/listener-statistics':
      assert current['today']==value['today'] and current['current']==value['current']
     else:assert current==value,path
    assert not writes,writes
    page.locator('#logout').click();expect(page.locator('#air-login')).to_be_visible()
    assert ctx.request.get(base+'/admin/api/monitor').status==401
    assert ctx.request.get(base+'/admin/monitor-hls/live.m3u8').status==401
    assert not errors,errors
    report.update(passed=True,browser_version=browser.version,actual_mp3_and_hls_audio=True,hls_delay_seconds=lag,switch_on_right_in_gray_bar=True,no_station_mutations=True,owner_monitor_excluded_from_statistics=True,selection_persists_locally=True,second_browser_defaults_mp3=True,paused_switch_does_not_autoplay=True,cold_hls_waits_and_recovers=True,rapid_switch_cancels_stale_load=True,protected_routes_and_logout=True,widths=[1440,768,390,320],errors=errors)
   finally:browser.close()
 except Exception:report['error']=traceback.format_exc().replace(password,'[REDACTED_SECRET]')
 (ROOT/'private/air-monitor-comet.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(report,ensure_ascii=False))
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
