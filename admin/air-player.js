/* Private, local-only Air player selection. Never writes station settings. */
'use strict';
(() => {
  const audio=document.getElementById('air-player'),toggle=document.getElementById('air-monitor-hls'),note=document.getElementById('air-monitor-note'),bar=document.getElementById('air-player-bar');
  const storageKey='vachacast-air-monitor-mode';
  const timeline=window.VachaCastAirTimeline.create();
  let mode='mp3',enabled=false,hls=null,cycle=0,timer=0,request=null,native=false,aligned=false,resume=false,resetting=false;
  try{if(localStorage.getItem(storageKey)==='hls')mode='hls';}catch{}
  function message(text){note.textContent=text;}
  function expired(){window.dispatchEvent(new Event('vachacast-auth-expired'));}
  function teardown(){
    cycle++;clearTimeout(timer);request?.abort();request=null;
    hls?.destroy();hls=null;timeline.reset();native=false;aligned=false;resume=false;
    resetting=true;audio.pause();audio.removeAttribute('src');audio.load();resetting=false;
  }
  async function play(){
    try{await audio.play();}
    catch(error){if(error.name==='NotAllowedError')message('Нажмите Play, чтобы включить выбранный режим.');else if(error.name!=='AbortError')message('Не удалось запустить монитор. Нажмите Play ещё раз.');}
  }
  function reflect(){
    toggle.checked=mode==='hls';bar.dataset.mode=mode;
    audio.setAttribute('aria-label',mode==='hls'?'Слушать HLS с задержкой 10 минут':'Слушать прямой MP3');
  }
  async function prepareHls(epoch){
    if(!enabled||mode!=='hls'||epoch!==cycle)return;
    const controller=new AbortController();request=controller;
    const timeout=setTimeout(()=>controller.abort(),6000);
    try{
      const r=await fetch('/admin/api/monitor',{credentials:'same-origin',cache:'no-store',signal:controller.signal});
      if(r.status===401){expired();return;}
      if(!r.ok)throw new Error('monitor unavailable');
      const policy=await r.json();
      if(!enabled||epoch!==cycle||mode!=='hls')return;
      if(policy.delay_seconds!==600||policy.hls!=='/admin/monitor-hls/live.m3u8')throw new Error('invalid monitor policy');
      if(!policy.hls_ready){
        const minutes=Math.max(1,Math.ceil((606-policy.published_hls_seconds)/60));
        message('HLS подготавливается: осталось около '+minutes+' мин. Переключатель действует только на этот плеер.');
        timer=setTimeout(()=>void prepareHls(epoch),3000);return;
      }
      message('HLS · карточка и списки учитывают задержку 10 минут и позицию воспроизведения.');
      if(window.Hls?.isSupported()){
        hls=new Hls({enableWorker:false,liveSyncDuration:600,liveMaxLatencyDuration:Infinity,maxLiveSyncPlaybackRate:1,maxBufferLength:30,maxMaxBufferLength:60,maxBufferSize:4*1024*1024,backBufferLength:15});
        hls.on(Hls.Events.FRAG_LOADED,(_event,data)=>{if(epoch===cycle)timeline.ingest(data.frag,data.payload);});
        hls.on(Hls.Events.ERROR,(_event,data)=>{
          if(epoch!==cycle)return;
          if(data.response?.code===401||data.networkDetails?.status===401){expired();return;}
          if(!data.fatal)return;
          if(data.type===Hls.ErrorTypes.NETWORK_ERROR)message('HLS временно недоступен. Переключите режим и попробуйте снова.');
          else if(data.type===Hls.ErrorTypes.MEDIA_ERROR)hls?.recoverMediaError();
          else message('Не удалось воспроизвести HLS в этом браузере.');
        });
        hls.on(Hls.Events.MANIFEST_PARSED,()=>{if(epoch===cycle&&resume)void play();});
        hls.loadSource(policy.hls);hls.attachMedia(audio);
      }else if(audio.canPlayType('application/vnd.apple.mpegurl')){
        native=true;audio.src=policy.hls;audio.load();
        timer=setTimeout(()=>{if(epoch===cycle&&!aligned)message('Не удалось подготовить HLS с задержкой 10 минут в этом браузере.');},20000);
      }else message('Этот браузер не поддерживает HLS. Можно выбрать MP3.');
    }catch(error){
      if(enabled&&epoch===cycle&&error.name!=='AbortError'){message('Не удалось подготовить HLS. Повторяем подключение…');timer=setTimeout(()=>void prepareHls(epoch),3000);}
    }finally{clearTimeout(timeout);if(request===controller)request=null;}
  }
  function setMode(value,keepPlaying=false){
    teardown();mode=value;resume=keepPlaying;reflect();
    document.dispatchEvent(new Event('vachacast-monitor-change'));
    try{localStorage.setItem(storageKey,mode);}catch{}
    if(!enabled)return;
    if(mode==='mp3'){
      audio.src='/admin/monitor.mp3';message('MP3 · прямой монитор серверного эфира. Буфер плеера может добавлять задержку.');
      if(resume)void play();
    }else void prepareHls(cycle);
  }
  toggle.addEventListener('change',()=>setMode(toggle.checked?'hls':'mp3',!audio.paused&&!audio.ended));
  audio.addEventListener('play',()=>{
    if(resetting)return;
    resume=true;
    if(hls){
      const target=hls.liveSyncPosition;
      if(Number.isFinite(target)&&Math.abs(target-audio.currentTime)>7)audio.currentTime=target;
    }
  });
  audio.addEventListener('pause',()=>{if(!resetting)resume=false;});
  function align(){
    if(!native||aligned||!audio.seekable.length)return;
    const target=audio.seekable.end(audio.seekable.length-1)-600;
    if(target<audio.seekable.start(0))return;
    aligned=true;clearTimeout(timer);audio.currentTime=target;
    if(resume)void play();
  }
  for(const event of ['loadedmetadata','durationchange','progress'])audio.addEventListener(event,align);
  window.VachaCastAirMonitor={
    init(){if(enabled)return;enabled=true;setMode(mode);},
    reset(){enabled=false;teardown();},
    get mode(){return mode;},
    position(){return timeline.position(audio,hls);},
    get hls(){return hls;}
  };
  reflect();
})();
