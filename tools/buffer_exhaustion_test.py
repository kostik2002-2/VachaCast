"""Exercise a short real reserve exhaustion without changing the server."""
import json,time
from playwright.sync_api import sync_playwright
from browser_test import ROOT,state
def main():
 report={'passed':False,'scenario':'seek near published edge, then disconnect 70 s'}
 try:
  with sync_playwright() as p:
   browser=p.chromium.launch(channel='chrome',headless=True,args=['--autoplay-policy=no-user-gesture-required'])
   context=browser.new_context();page=context.new_page();page.goto('http://127.0.0.1:19880/',wait_until='domcontentloaded')
   page.wait_for_function("document.documentElement.classList.contains('is-ready')",timeout=30000)
   page.select_option('#engine-mode','hls')
   page.wait_for_function("window.VachaCastHls?.levels[0]?.details?.edge>60",timeout=30000)
   page.evaluate("()=>{const h=VachaCastHls;document.querySelector('audio').currentTime=h.levels[0].details.edge-25}")
   page.wait_for_function("VachaCastTest.mediaBufferAhead>12&&!document.querySelector('audio').paused",timeout=30000)
   before=state(page);assert 5<before['bufferAhead']<45,before
   started=time.monotonic();context.set_offline(True);page.wait_for_timeout(70000);after=state(page)
   assert 8<after['time']-before['time']<45,(before,after)
   assert after['bufferAhead']<1 and after['error'] is None,after
   assert any(e['name']=='waiting' for e in after['events']),after
   context.set_offline(False)
   page.wait_for_function("value=>document.querySelector('audio').currentTime>value+3",arg=after['time'],timeout=45000)
   recovered=state(page);assert not recovered['paused'] and recovered['error'] is None,recovered
   report.update(passed=True,before=before,after=after,recovered=recovered,observed_seconds=time.monotonic()-started)
   browser.close()
 except Exception as e:report['error']=str(e)
 (ROOT/'private/buffer-exhaustion.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
