"""Browser injection and pagination regression on an explicitly supplied local fixture."""
import argparse,base64,json,subprocess,time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--state',type=Path,required=True);ap.add_argument('--executable',type=Path,required=True);a=ap.parse_args()
 state=json.loads(a.state.read_text());base=state['base'];assert base.startswith('http://127.0.0.1:')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=str(a.executable),headless=True)
  try:
   ctx=browser.new_context();page=ctx.new_page();errors=[]
   page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(base+'/admin');page.locator('#password').fill(state['password']);page.locator('#login-button').click();page.wait_for_url(base+'/admin/air')
   page.goto(base+'/admin');expect(page.locator('#tracks tr')).to_have_count(20)
   page.locator('#next-page').click();expect(page.locator('#tracks tr')).to_have_count(4)
   page.locator('#previous-page').click();expect(page.locator('#tracks tr')).to_have_count(20)
   page.locator('[data-playlist="duplicates"]').click();expect(page.locator('#tracks tr')).to_have_count(2)
   csrf=ctx.request.get(base+'/admin/api/session').json()['csrf'];headers={'x-vachacast-csrf':csrf}
   audio=ROOT/'private/xss.mp3'
   subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=612:duration=1','-ar','44100','-ac','2','-c:a','libmp3lame','-b:a','320k','-y',str(audio)],check=True,capture_output=True)
   attack='<img src=x onerror=window.__auditXss=1>'
   metadata=base64.b64encode(json.dumps({'artist':attack,'title':attack,'album':attack}).encode()).decode()
   response=ctx.request.post(base+'/admin/api/uploads',headers={**headers,'content-type':'application/octet-stream','x-vachacast-metadata':metadata},data=audio.read_bytes());assert response.status==202
   job=response.json()['id'];deadline=time.monotonic()+40
   while True:
    value=ctx.request.get(base+'/admin/api/uploads/'+job).json()
    if value['status']!='processing':assert value['status']=='completed',value;break
    assert time.monotonic()<deadline;time.sleep(.1)
   page.goto(base+'/admin');page.locator('#search').fill(attack)
   expect(page.locator('#tracks tr')).to_have_count(1);expect(page.get_by_text(attack,exact=True).first).to_be_visible()
   assert page.locator('img[src="x"]').count()==0 and page.evaluate('window.__auditXss') is None
   settings=ctx.request.get(base+'/admin/api/settings').json()['settings'];settings['name']=attack
   assert ctx.request.post(base+'/admin/api/settings',headers=headers,data=settings).ok
   page.reload();assert page.evaluate('window.__auditXss') is None and page.locator('img[src="x"]').count()==0
   assert ctx.request.post(base+'/admin/api/settings',data=settings).status==403
   assert ctx.request.post(base+'/admin/api/settings',headers={**headers,'Origin':'https://evil.invalid'},data=settings).status==403
   assert ctx.request.get(base+'/admin/api/session',headers={'Origin':'https://evil.invalid'}).headers.get('access-control-allow-origin') is None
   page.locator('#logout').click();expect(page.locator('#login-view')).to_be_visible()
   assert page.evaluate('window.__auditXss') is None and page.locator('img[src="x"]').count()==0 and not errors
   for _ in range(5):assert ctx.request.post(base+'/admin/api/login',data={'password':'[REDACTED_SECRET]'}).status==401
   blocked=ctx.request.post(base+'/admin/api/login',data={'password':state['password']});assert blocked.status==429 and 1<=int(blocked.headers['retry-after'])<=60
   seconds=int(blocked.headers['retry-after']);time.sleep(seconds+.1)
   assert ctx.request.post(base+'/admin/api/login',data={'password':state['password']}).status==200
   result={'passed':True,'pagination':[20,4],'duplicates':2,'uploaded_metadata_xss_inert':True,'station_name_xss_inert':True,'csrf_and_origin_rejected':True,'no_cors_grant':True,'logout':True,'throttle_real_expiration':True,'browser_version':browser.version}
   (ROOT/'private/browser-security.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
  finally:browser.close()
if __name__=='__main__':main()
