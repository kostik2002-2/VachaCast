"""Disposable owner credential, real HTTP throttling and browser login layout; no remote station."""
import argparse,concurrent.futures,http.cookiejar,json,os,secrets,socket,subprocess,tempfile,time,urllib.error,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--binary',type=Path,required=True);ap.add_argument('--executable',type=Path,required=True);a=ap.parse_args()
 (ROOT/'private').mkdir(exist_ok=True);report={'passed':False,'checks':[],'views':[]}
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='login-security-') as d:
  lab=Path(d);password=secrets.token_urlsafe(36)
  with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
  base=f'http://127.0.0.1:{port}'
  env={**os.environ,'VACHACAST_DATA':str(lab/'data'),'VACHACAST_SITE':str(lab/'site'),'VACHACAST_BIND':f'127.0.0.1:{port}','VACHACAST_ICECAST':'127.0.0.1:1','VACHACAST_ADMIN_PASSWORD':password,'VACHACAST_ADMIN_SECURE_COOKIE':'false','VACHACAST_SOURCE_PASSWORD':secrets.token_urlsafe(36)}
  jar=http.cookiejar.CookieJar();owner=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
  def req(path,body=None,status=200,headers=None,client=None):
   h={'content-type':'application/json'};h.update(headers or {})
   q=urllib.request.Request(base+path,None if body is None else json.dumps(body).encode(),h)
   try:r=(client or urllib.request).open(q,timeout=15) if client else urllib.request.urlopen(q,timeout=15)
   except urllib.error.HTTPError as e:r=e
   raw=r.read();assert r.status==status,(path,r.status,raw[:200]);return (json.loads(raw) if raw and r.headers.get_content_type()=='application/json' else raw),r.headers
  log=(lab/'engine.log').open('wb');p=subprocess.Popen([str(a.binary.resolve()),'serve'],env=env,stdout=log,stderr=log)
  try:
   for _ in range(100):
    try:req('/api/status');break
    except OSError:time.sleep(.05)
   csrf=req('/admin/api/login',{'password':password},client=owner)[0]['csrf']
   for _ in range(2):req('/admin/api/login',{'password':password},403,{'Origin':'https://evil.invalid'})
   req('/admin/api/login',{'password':'x'*257},400)
   next_password=secrets.token_urlsafe(36)
   req('/admin/api/password',{'current_password':'[REDACTED_SECRET]','new_password':next_password,'confirmation':next_password},403,{'x-vachacast-csrf':csrf},client=owner)
   for i in range(4):req('/admin/api/login',{'password':'[REDACTED_SECRET]'},401,{'X-Forwarded-For':f'192.0.2.{i+1}'})
   started=time.monotonic();value,h=req('/admin/api/login',{'password':password},429)
   seconds=int(h['Retry-After']);assert 59<=seconds<=60 and value['retry_after_seconds']==seconds
   assert 'Set-Cookie' not in h
   req('/admin/api/password',{'current_password':password,'new_password':next_password,'confirmation':next_password},429,{'x-vachacast-csrf':csrf},client=owner)
   def burst(i):
    value,h=req('/admin/api/login',{'password':password if i%2 else '[REDACTED_SECRET]'},429,{'X-Forwarded-For':f'198.51.100.{i+1}'})
    return int(h['Retry-After'])
   with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:delays=list(pool.map(burst,range(16)))
   assert all(1<=x<=seconds for x in delays)
   assert req('/admin/api/session',client=owner)[0]['csrf']==csrf
   req('/admin/api/settings',client=owner);req('/admin/api/session',status=401)
   report['checks'].append('Five bad guesses across login/password-change lock the single owner across forged IP headers; password change is also throttled; correct password and16 concurrent requests get429/Retry-After with no cookie and no extension; existing owner session and APIs remain usable')
   # Exercise the real60-second expiration without shortening the production policy.
   while time.monotonic()-started<seconds+.1:time.sleep(min(.5,seconds+.1-(time.monotonic()-started)))
   req('/admin/api/login',{'password':password},client=owner)
   report['checks'].append('Real first cooldown expires automatically and the original password works; no restart or owner reset needed')
   with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=str(a.executable.resolve()),headless=True,args=['--no-sandbox'])
    try:
     ctx=browser.new_context(viewport={'width':1440,'height':900});page=ctx.new_page();errors=[]
     page.on('pageerror',lambda e:errors.append(str(e)))
     page.goto(base+'/admin');expect(page.locator('#login-view')).to_be_visible()
     for width in [1440,768,390,320]:
      page.set_viewport_size({'width':width,'height':900})
      expect(page.locator('.admin-header')).to_be_hidden();assert page.get_by_role('navigation').count()==0
      assert page.get_by_text('ДОСТУП ВЛАДЕЛЬЦА',exact=True).count()==0
      assert page.get_by_role('heading',name='Вход в админку').count()==0
      assert page.get_by_text('Медиатека и загрузка музыки для вашей станции.',exact=True).count()==0
      field=page.locator('#password').bounding_box();button=page.locator('#login-button').bounding_box()
      assert abs(field['width']-button['width'])<.1 and field['height']==button['height']==48,(field,button)
      assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
      report['views'].append({'width':width,'equal_controls':True,'no_navigation':True,'no_overflow':True})
     page.locator('#password').fill(password);page.locator('#login-button').click();page.wait_for_url(base+'/admin/air');expect(page.locator('#air-workspace')).to_be_visible()
     expect(page.locator('.admin-header')).to_be_visible();assert page.locator('.admin-header-nav a').all_text_contents()==['Эфир','Медиатека','Настройки','О программе']
     page.locator('#logout').click();expect(page.locator('#air-login')).to_be_visible();expect(page.locator('.admin-header')).to_be_hidden()
     field=page.locator('#air-password').bounding_box();button=page.locator('#air-login-button').bounding_box();assert field['width']==button['width'] and field['height']==button['height']==48
     page.locator('#air-password').fill(password);page.locator('#air-login-button').click();expect(page.locator('#air-workspace')).to_be_visible();expect(page.locator('.admin-header')).to_be_visible()
     page.locator('.admin-header-nav a[href="/admin"]').click();page.wait_for_url(base+'/admin');expect(page.locator('#workspace')).to_be_visible()
     page.locator('#logout').click();expect(page.locator('#login-view')).to_be_visible();expect(page.locator('.admin-header')).to_be_hidden()
     assert not errors,errors
     report['checks'].append('Browser: minimal signed-out form/no navigation before and after logout; equal48px controls at1440/768/390/320; loginAir, Air relogin and library navigation restore the header; noJS errors')
    finally:browser.close()
   report['passed']=True
  finally:
   p.terminate();p.wait(timeout=10);log.close();(ROOT/'private/login-security-validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
