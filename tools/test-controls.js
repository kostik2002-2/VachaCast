/* Private laboratory controls, appended to a COPY of the approved site. */
(() => {
  const audio=document.querySelector('#live-audio');
  const panel=document.createElement('div');
  panel.style.cssText='position:fixed;bottom:8px;left:8px;z-index:99999;background:#17191cee;color:#eee;font:12px system-ui;padding:8px;border-radius:5px;max-width:90vw';
  panel.id='vachacast-lab-controls';
  const compact=matchMedia('(max-width:600px)');
  function placePanel(){panel.style.top=compact.matches?'8px':'';panel.style.bottom=compact.matches?'auto':'8px';}
  compact.addEventListener('change',placePanel);placePanel();
  panel.innerHTML='<label>Тест VachaCast <select id="engine-mode"><option value="direct">Прямой MP3</option><option value="hls">HLS с задержкой</option></select></label> <span id="engine-buffer">Буфер: —</span>';
  document.body.append(panel);
  let hls=null, reserve=null;
  window.VachaCastTest={mode:'direct',bufferAhead:0,events:[]};
  function log(name){VachaCastTest.events.push({name,time:audio.currentTime,wall:Date.now()});if(VachaCastTest.events.length>100)VachaCastTest.events.shift();}
  for(const name of ['playing','waiting','stalled','error','ended'])audio.addEventListener(name,()=>log(name));
  document.querySelector('#engine-mode').addEventListener('change',async event=>{
    audio.pause();if(hls){hls.destroy();hls=null;}if(reserve){reserve.stop();reserve=null;}window.VachaCastPlaybackView?.stop();
    const mode=event.target.value;VachaCastTest.mode=mode;
    window.RadioVachaCastWantPlayback?.();
    if(mode==='hls'){
      if(window.Hls&&Hls.isSupported()){
        reserve=VachaCastSegmentCache.create(Hls);
        hls=new Hls({loader:reserve.Loader,enableWorker:true,startPosition:0,maxBufferLength:120,maxMaxBufferLength:180,maxBufferSize:8*1024*1024,backBufferLength:15,liveSyncDuration:660,liveMaxLatencyDuration:Infinity});
        window.VachaCastHls=hls;
        VachaCastPlaybackView.start(hls);reserve.start();
        hls.loadSource('/hls/live.m3u8');hls.attachMedia(audio);
        hls.on(Hls.Events.ERROR,(_e,data)=>{log('hls:'+data.details);if(data.fatal){if(data.type===Hls.ErrorTypes.NETWORK_ERROR)hls.startLoad();else hls.recoverMediaError();}});
        hls.on(Hls.Events.MANIFEST_PARSED,()=>audio.play().catch(()=>{}));
      }else if(audio.canPlayType('application/vnd.apple.mpegurl')){audio.src='/hls/live.m3u8';await audio.play();}
      else{document.querySelector('#engine-buffer').textContent='HLS не поддерживается';return;}
    }else{audio.src='/listen/vachacast/radio.mp3';await audio.play();}
    void window.RadioVachaCastRefresh?.();
  });
  setInterval(()=>{
    let ahead=0;for(let i=0;i<audio.buffered.length;i++)if(audio.currentTime>=audio.buffered.start(i)&&audio.currentTime<=audio.buffered.end(i))ahead=audio.buffered.end(i)-audio.currentTime;
    const cached=reserve&&hls?reserve.measure(hls,audio.currentTime,ahead):{reserveAhead:0,cacheBytes:0,cacheSegments:0};
    Object.assign(VachaCastTest,cached,{mediaBufferAhead:ahead,bufferAhead:Math.max(ahead,cached.reserveAhead)});
    document.querySelector('#engine-buffer').textContent=`${VachaCastTest.mode==='hls'?'HLS · ':''}в плеере ${ahead.toFixed(1)} с · общий загруженный запас ${cached.reserveAhead.toFixed(1)} с`;
  },1000);
})();
