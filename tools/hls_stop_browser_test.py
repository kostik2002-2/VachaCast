"""Actual approved site + synthetic HLS/audio: stop keeps covers and resume refreshes them."""
import argparse,base64,json,mimetypes,os,re,struct,tarfile,tempfile,threading,time,traceback,zlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
def png(index):
 def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',8,8,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+bytes([(index*53)%256,(index*97)%256,(index*31)%256])*8)*8))+chunk(b'IEND',b'')
def tag(data,event):
 assert data[:3]==b'ID3' and data[3]==3
 end=10+sum((data[6+i]&127)<<(7*(3-i)) for i in range(4));frames=[];at=10
 while at+10<=end:
  size=int.from_bytes(data[at+4:at+8],'big')
  if not size:break
  frame=data[at:at+10+size]
  if not (frame[:4]==b'PRIV' and frame[10:].startswith(b'org.vachacast.timeline.v1\0')):frames.append(frame)
  at+=10+size
 payload=b'org.vachacast.timeline.v1\0'+json.dumps({'schema_version':1,'events':[event]}).encode()
 frames.append(b'PRIV'+struct.pack('>I',len(payload))+b'\0\0'+payload)
 body=b''.join(frames);n=len(body)
 return b'ID3\3\0\0'+bytes([(n>>21)&127,(n>>14)&127,(n>>7)&127,n&127])+body+data[end:]
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--executable',type=Path,required=True);a=ap.parse_args()
 report={'passed':False};policy={'mode':'mp3','revision':0,'hold_covers':False,'gallery_error':False};errors=[];counts={'audio':0};cover_gate=threading.Event();cover_gate.set()
 with tempfile.TemporaryDirectory(dir=ROOT/'private',prefix='hls-stop-') as d:
  lab=Path(d)
  with tarfile.open(ROOT/'private/hls-player-fixture.tar.gz','r:gz') as archive:
   for item in archive.getmembers():
    assert item.isfile() and '/' not in item.name and '\\' not in item.name and item.size<400000
    (lab/item.name).write_bytes(archive.extractfile(item).read())
  manifest=next(lab.glob('*.m3u8')).read_text();segments=[];duration=0;edge=0
  for line in manifest.splitlines():
   if line.startswith('#EXTINF:'):duration=float(line.split(':')[1].split(',')[0])
   elif line and not line.startswith('#'):
    segments.append((line,edge,duration));edge+=duration
  stamp=time.time()-edge;media={};songs=[]
  for i,(name,start,length) in enumerate(segments):
   ident=f'{1000+i:064x}';song={'id':ident,'artist':'Synthetic artist','title':f'Synthetic song {i}','album':'Fixture','art':f'/covers/{ident}.webp'}
   event={'play_id':i+1,'played_at':stamp+start,'offset_seconds':0,'elapsed_seconds':0,'duration':length,'song':song}
   media[name]=tag((lab/name).read_bytes(),event);songs.append({'song':song,'played_at':stamp+start,'duration':length,'elapsed':0,'playlist':'Music'})
  direct={'now_playing':songs[-4],'song_history':list(reversed(songs[-8:-4])),'upcoming':songs[-3:],'playing_next':songs[-3],'is_online':True}
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_GET(self):
    path=unquote(urlsplit(self.path).path);data=None;mime='application/octet-stream'
    if path=='/api/playback':data=json.dumps({'settings':{'mode':policy['mode'],'revision':policy['revision']},'delay_seconds':600 if policy['mode']=='hls' else 0,'mp3':'/listen/vachacast/radio.mp3','hls':'/hls/live.m3u8','ready':True}).encode();mime='application/json'
    elif path=='/api/playback/gallery':
     if policy['gallery_error']:self.send_error(503);return
     query=__import__('urllib.parse',fromlist=['parse_qs']).parse_qs(urlsplit(self.path).query)
     n=int(query.get('play_id',[21])[0])-1
     data=json.dumps({'now_playing':{**songs[n],'play_id':n+1},'song_history':list(reversed(songs[:n]))[:10],'upcoming':songs[n+1:n+11],'is_online':True}).encode();mime='application/json'
    elif path=='/api/nowplaying/vachacast':data=json.dumps(direct).encode();mime='application/json'
    elif path=='/future.json':data=json.dumps(songs[-3:]).encode();mime='application/json'
    elif path=='/hls/live.m3u8':data=manifest.encode();mime='application/vnd.apple.mpegurl'
    elif path.startswith('/hls/') and path[5:] in media:data=media[path[5:]];mime='audio/mpeg';counts['audio']+=1
    elif path.startswith('/covers/'):
     if policy['hold_covers']:cover_gate.wait(timeout=12)
     data=png(int(Path(path).stem,16)%256);mime='image/png'
    elif path=='/listen/vachacast/radio.mp3':data=b''.join(list(media.values())[:8]);mime='audio/mpeg'
    elif path in ['/js/playback-view.js','/js/stream-playback.js','/js/segment-cache.js']:data=(ROOT/'tools'/Path(path).name).read_bytes();mime='application/javascript'
    else:
     candidate=ROOT/'site'/('index.html' if path=='/' else path.lstrip('/'))
     if candidate.resolve().is_relative_to((ROOT/'site').resolve()) and candidate.is_file():data=candidate.read_bytes();mime=mimetypes.guess_type(str(candidate))[0] or mime
    if data is None:self.send_error(404);return
    self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers()
    try:self.wfile.write(data)
    except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
  server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
  try:
   with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=str(a.executable.resolve()),headless=True)
    try:
     ctx=browser.new_context(viewport={'width':1440,'height':1000});page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
     page.on('framenavigated',lambda f:report.setdefault('navigations',[]).append(f.url) if f==page.main_frame else None)
     page.goto(base);page.wait_for_function('()=>document.documentElement.classList.contains("is-ready")',timeout=30000)
     expect(page.locator('#startup-loader')).to_be_hidden(timeout=20000)
     def gallery():
      return page.locator('#vachacast-gallery .cover > img').evaluate_all('(els)=>els.map(e=>({src:e.currentSrc,alt:e.alt,art:e.dataset.art,ok:e.complete&&e.naturalWidth>0}))')
     page.wait_for_function('()=>VachaCastPlayback.policy()?.mode==="mp3"')
     if page.locator('#live-audio').evaluate('a=>a.paused'):page.locator('#live-play').click()
     page.wait_for_function('()=>!document.querySelector("#live-audio").paused&&document.querySelector("#live-audio").currentTime>.2')
     before=gallery();page.locator('#live-play').click();page.wait_for_timeout(5500)
     assert gallery()==before and all(row['ok'] for row in before)
     policy.update(mode='hls',revision=1);page.evaluate('VachaCastPlayback.refresh()');page.locator('#live-play').click()
     page.wait_for_function('()=>!document.querySelector("#live-audio").paused&&VachaCastPlaybackView.debug()?.cover_cached',timeout=30000)
     page.wait_for_function('()=>[...document.querySelectorAll("#vachacast-gallery .cover>img")].every(e=>e.complete&&e.naturalWidth>0&&e.currentSrc.startsWith("blob:"))',timeout=20000)
     page.wait_for_function('()=>!window.RadioVachaCastIsShifting?.()')
     before=gallery();label=page.locator('#live-title').inner_text()
     page.locator('#live-play').click();page.wait_for_function('()=>document.querySelector("#live-audio").paused&&!window.VachaCastHls')
     paused=page.evaluate('VachaCastPlaybackView.progress()');after_stop_requests=counts['audio']
     page.wait_for_timeout(6000)
     assert gallery()==before and page.locator('#live-title').inner_text()==label
     assert page.evaluate('VachaCastPlaybackView.progress()')==paused and counts['audio']==after_stop_requests
     assert page.locator('#live-audio').get_attribute('src') is None
     for width in [1440,390]:
      page.set_viewport_size({'width':width,'height':1000});assert all(row['ok'] for row in gallery())
     page.screenshot(path=str(ROOT/'private/hls-stop-paused-390.png'))
     old=page.evaluate('VachaCastPlaybackView.debug().play_id')
     # Resume must get a new timeline, while the stopped covers remain valid.
     page.locator('#live-play').click()
     page.wait_for_function('()=>!document.querySelector("#live-audio").paused&&VachaCastPlaybackView.debug()?.cover_cached',timeout=30000)
     target=page.evaluate('()=>{const d=VachaCastPlaybackView.debug();return document.querySelector("#live-audio").currentTime+d.duration-d.elapsed+1}')
     page.locator('#live-audio').evaluate('(a,t)=>a.currentTime=t',target)
     page.wait_for_function('id=>VachaCastPlaybackView.debug()?.play_id!==id',arg=old,timeout=15000)
     page.wait_for_function('()=>document.querySelector("#live-title").textContent.includes(VachaCastPlaybackView.debug().title)',timeout=15000)
     assert all(row['ok'] for row in gallery())
     # Repeated stops, including reconnect while offline, must not revoke displayed URLs.
     page.locator('#live-play').click();page.wait_for_timeout(400);held=gallery()
     ctx.set_offline(True);page.evaluate('RadioVachaCastRefresh()');page.wait_for_timeout(1000);assert gallery()==held
     ctx.set_offline(False);page.locator('#live-play').click()
     page.wait_for_function('()=>!document.querySelector("#live-audio").paused',timeout=30000)
     page.locator('#live-play').click();page.wait_for_timeout(1000);assert all(row['ok'] for row in gallery())
     page.evaluate('VachaCastPlayback.stop({preserveView:false})')
     assert not page.evaluate('(src)=>VachaCastPlaybackView.isArtworkURL(src)',before[0]['src'])
     assert not errors,errors
     # A cold HLS load must keep the splash until every gallery image is decoded.
     policy.update(mode='hls',hold_covers=True);cover_gate.clear()
     cold=browser.new_context(viewport={'width':390,'height':900});coldpage=cold.new_page()
     coldpage.goto(base,wait_until='domcontentloaded');coldpage.wait_for_timeout(1800)
     expect(coldpage.locator('#startup-loader')).to_be_visible()
     assert not coldpage.evaluate('document.documentElement.classList.contains("is-ready")')
     policy['hold_covers']=False;cover_gate.set()
     expect(coldpage.locator('#startup-loader')).to_be_hidden(timeout=30000)
     assert coldpage.locator('#vachacast-gallery .cover>img').evaluate_all('(els)=>els.length===5&&els.every(e=>e.complete&&e.naturalWidth>0&&!e.currentSrc.startsWith("data:"))')
     coldpage.screenshot(path=str(ROOT/'private/gallery-startup-390.png'));cold.close()
     # An unavailable initial gallery keeps a recoverable splash, never blank cards.
     policy['gallery_error']=True;broken=browser.new_context();failure=broken.new_page()
     failure.goto(base,wait_until='domcontentloaded');expect(failure.locator('#startup-retry')).to_be_visible(timeout=15000)
     assert not failure.evaluate('document.documentElement.classList.contains("is-ready")')
     policy['gallery_error']=False;failure.locator('#startup-retry').click()
     expect(failure.locator('#startup-loader')).to_be_hidden(timeout=30000);broken.close()
     report.update(cold_hls_waits_for_all_five_images=True,slow_artwork_keeps_splash=True,startup_failure_retry=True)
     report.update(passed=True,browser_version=browser.version,actual_site_button=True,mp3_stopped_gallery_preserved=True,hls_stopped_gallery_preserved=True,all_five_covers_decoded=True,title_and_progress_preserved=True,hls_audio_and_prefetch_released=True,stop_over_poll_interval=True,resume_tracks_refresh=True,offline_stopped_gallery_preserved=True,repeated_stop_resume=True,explicit_cleanup_revokes_urls=True,widths=[1440,390],errors=errors)
    except Exception:
     try:report['debug']=page.evaluate('()=>({src:document.querySelector("#live-audio").getAttribute("src"),paused:document.querySelector("#live-audio").paused,time:document.querySelector("#live-audio").currentTime,status:document.querySelector("#live-status").textContent,state:window.VachaCastPlayback?.state,meta:window.VachaCastPlaybackView?.debug()})')
     except Exception:pass
     report['errors']=errors
     raise
    finally:browser.close()
  except Exception:report['error']=traceback.format_exc()
  finally:server.shutdown();server.server_close()
 (ROOT/'private/hls-stop-browser.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(report,ensure_ascii=False),flush=True)
 if not report['passed']:raise SystemExit(1)
if __name__=='__main__':main()
