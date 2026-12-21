"""Copy existing deploy/ into isolated site/. Original source is read-only."""
import argparse,base64,hashlib,io,json,re,shutil,tarfile,urllib.request
from gallery_adapter import adapt as gallery_adapt
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def base_adapt_js(text):
 changes={
  'function stopStream() {':"function stopStream() {\n    if(window.VachaCastTest?.mode==='hls'){audio.pause();return;}",
  'function retryStream() {':"function retryStream() {\n    if(window.VachaCastTest?.mode==='hls')return;",
  'async function playStream() {':"async function playStream() {\n    if(window.VachaCastTest?.mode==='hls'){await audio.play().catch(()=>{});return;}",
  'if (wantsAudio) stopStream(); });':"if (wantsAudio && window.VachaCastTest?.mode!=='hls') stopStream(); });",
 }
 for old,new in changes.items():assert text.count(old)==1,old;text=text.replace(old,new)
 return text
def timeline_adapt_js(text):
 text=base_adapt_js(text)
 changes={
  "const response = await fetch(API,{cache:'no-store',signal:controller.signal});\n      if (!response.ok) throw new Error('HTTP '+response.status);\n      const data = await response.json();": "const playbackMode=window.VachaCastTest?.mode||'direct';\n      let data;\n      if(playbackMode==='hls')data=window.VachaCastPlaybackView.snapshot();\n      else{const response=await fetch(API,{cache:'no-store',signal:controller.signal});if(!response.ok)throw new Error('HTTP '+response.status);data=await response.json();}",
  'async function futureSongs(data, current, playedAt, signal) {': "async function futureSongs(data, current, playedAt, signal) {\n    if(window.VachaCastTest?.mode==='hls')return dedupe((data.upcoming||[]).map(row=>row.song),current).slice(0,2);",
  'if (typeof art !== \'string\' || !art) return fallback;': "if (typeof art !== 'string' || !art) return fallback;\n    if(window.VachaCastPlaybackView?.isArtworkURL(art))return art;",
  "if (/^https?:$/.test(url.protocol)) art = url.href;": "if (/^https?:$/.test(url.protocol)||window.VachaCastPlaybackView?.isArtworkURL(candidate)) art = url.href;",
  'if (controller.signal.aborted || document.hidden) return;': "if (controller.signal.aborted || document.hidden || playbackMode!==(window.VachaCastTest?.mode||'direct')) return;",
  "status.textContent = (jingle ?": "status.textContent = window.VachaCastTest?.mode==='hls' ? window.VachaCastPlaybackView.statusText() : (jingle ?",
  'const elapsed=Math.min(trackDuration,trackElapsed+(Date.now()-trackStart)/1000);': "const delayed=window.VachaCastTest?.mode==='hls'?window.VachaCastPlaybackView.progress():null;\n    const elapsed=delayed?delayed.elapsed:Math.min(trackDuration,trackElapsed+(Date.now()-trackStart)/1000);\n    const duration=delayed?delayed.duration:trackDuration;",
  'durationLabel.textContent=displayTime(trackDuration);': 'durationLabel.textContent=displayTime(duration);',
  "progressFill.style.width=(trackDuration?Math.max(0,Math.min(100,elapsed/trackDuration*100)):0)+'%';": "progressFill.style.width=(duration?Math.max(0,Math.min(100,elapsed/duration*100)):0)+'%';",
  'let vizContext;': 'window.RadioVachaCastRefresh=refresh;\n  window.RadioVachaCastWantPlayback=()=>{wantsAudio=true;};\n  let vizContext;',
 }
 for old,new in changes.items():assert text.count(old)==1,old;text=text.replace(old,new)
 return text
def adapt_js(text):
 text=timeline_adapt_js(text)
 old='const syncStitchPlayer=()=>{'
 assert text.count(old)==1
 return text.replace(old,"for(const event of ['timeupdate','seeking','seeked','pause','playing'])audio.addEventListener(event,()=>{if(window.VachaCastTest?.mode==='hls'){updateStitchProgress();status.textContent=window.VachaCastPlaybackView.statusText();}});\n  "+old)
def owner_policy_adapt_js(text):
 if 'if(window.VachaCastPlayback){++playAttempt;' in text:return text
 changes=[("    if(window.VachaCastTest?.mode==='hls'){audio.pause();return;}", '    if(window.VachaCastPlayback){++playAttempt;clearTimeout(retryTimer);retryTimer=0;window.VachaCastPlayback.stop();syncStitchPlayer();return;}'), ("    if(window.VachaCastTest?.mode==='hls'){await audio.play().catch(()=>{});return;}\n", "    if(window.VachaCastPlayback){\n      if(!wantsAudio)return;\n      const attempt=++playAttempt;\n      try{await window.VachaCastPlayback.play();if(attempt===playAttempt && !window.VachaCastPlayback.state.waiting){retryAttempt=0;button.removeAttribute('aria-busy');syncStitchPlayer();}void startViz();}\n      catch(error){if(attempt!==playAttempt || !wantsAudio)return;button.removeAttribute('aria-busy');if(error.name==='NotAllowedError'){wantsAudio=false;window.VachaCastPlayback.stop();syncStitchPlayer();}else{status.textContent=error.message;retryStream();}}\n      return;\n    }\n"), ('status.textContent=window.VachaCastPlaybackView.statusText();', 'status.textContent=window.VachaCastPlayback?.state.waiting?window.VachaCastPlayback.state.message:window.VachaCastPlaybackView.statusText();'), ("status.textContent = window.VachaCastTest?.mode==='hls' ? window.VachaCastPlaybackView.statusText()", "status.textContent = window.VachaCastPlayback?.state.waiting ? window.VachaCastPlayback.state.message : window.VachaCastTest?.mode==='hls' ? window.VachaCastPlaybackView.statusText()"), ("  audio.addEventListener('ended', retryStream);", "  audio.addEventListener('ended', retryStream);\n  window.addEventListener('vachacast-playback-error',()=>{wantsAudio=false;window.VachaCastPlayback.stop();syncStitchPlayer();});")]
 for old,new in changes:
  assert text.count(old)==1,old
  text=text.replace(old,new,1)
 return text

def main():
 p=argparse.ArgumentParser();p.add_argument('source',type=Path);a=p.parse_args()
 assert (a.source/'index.html').is_file()
 target=ROOT/'site'
 source_js=(a.source/'js/app.js').read_text(encoding='utf8');prior=adapt_js(source_js);adapted=gallery_adapt(owner_policy_adapt_js(prior))
 if target.exists():assert (target/'js/app.js').read_text(encoding='utf8') in [source_js,base_adapt_js(source_js),timeline_adapt_js(source_js),prior,adapted],'Test site was independently modified'
 else:shutil.copytree(a.source,target)
 (target/'js/app.js').write_text(adapted,encoding='utf8')
 shutil.copy2(ROOT/'tools/stream-playback.js',target/'js/stream-playback.js')
 (target/'js/test-controls.js').unlink(missing_ok=True)
 shutil.copy2(ROOT/'tools/segment-cache.js',target/'js/segment-cache.js')
 shutil.copy2(ROOT/'tools/playback-view.js',target/'js/playback-view.js')
 version='1.6.19'
 metadata=json.load(urllib.request.urlopen(f'https://registry.npmjs.org/hls.js/{version}',timeout=30))
 url=metadata['dist']['tarball'];assert url.startswith('https://registry.npmjs.org/hls.js/-/')
 archive=urllib.request.urlopen(url,timeout=30).read()
 expected=metadata['dist']['integrity'];actual='sha512-'+base64.b64encode(hashlib.sha512(archive).digest()).decode();assert actual==expected,'npm integrity mismatch'
 with tarfile.open(fileobj=io.BytesIO(archive),mode='r:gz') as tar:
  data=tar.extractfile('package/dist/hls.min.js').read();license_data=tar.extractfile('package/LICENSE').read()
 (target/'js/hls.min.js').write_bytes(data);(target/'js/hls.LICENSE').write_bytes(license_data)
 (ROOT/'private').mkdir(exist_ok=True)
 (ROOT/'private/site-copy.json').write_text(json.dumps({'source':str(a.source),'hls_js_version':version,'url':url,'hls_js_sha256':hashlib.sha256(data).hexdigest(),'original_js_sha256':hashlib.sha256((a.source/'js/app.js').read_bytes()).hexdigest()},indent=2))
 index=target/'index.html';text=index.read_text(encoding='utf8');assert '</body>' in text
 if 'js/test-controls.js' in text:text=text.replace('js/test-controls.js','js/stream-playback.js?v=0.4.0')
 if 'js/stream-playback.js' not in text:text=text.replace('</body>','<script src="js/hls.min.js"></script><script src="js/playback-view.js"></script><script src="js/segment-cache.js"></script><script src="js/stream-playback.js?v=0.4.0"></script></body>')
 for name,before in [('segment-cache.js','stream-playback.js'),('playback-view.js','segment-cache.js')]:
  if 'js/'+name not in text:text=text.replace('<script src="js/'+before,'<script src="js/'+name+'"></script><script src="js/'+before)
 for name in ['app.js','playback-view.js','stream-playback.js']:
  digest=hashlib.sha256((target/'js'/name).read_bytes()).hexdigest()[:12]
  text=re.sub(r'(src="js/'+re.escape(name)+r')(?:\?[^\"]*)?"',lambda m:m[1]+'?v='+digest+'"',text)
 index.write_text(text,encoding='utf8')
 # No indexing, no public canonical / sitemap for this private copy.
 (target/'robots.txt').write_text('User-agent: *\nDisallow: /\n')
 print(json.dumps({'copied':str(target),'hls_js_sha256':hashlib.sha256(data).hexdigest()}))
if __name__=='__main__':main()
