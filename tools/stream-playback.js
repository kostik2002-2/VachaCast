/* Site delivery is owner-selected. No listener-facing transport selector. */
(() => {
  'use strict';
  const audio=document.querySelector('#live-audio');
  if(!audio)return;
  const button=document.querySelector('#live-play'),status=document.querySelector('#live-status');
  const state={mode:'direct',bufferAhead:0,mediaBufferAhead:0,reserveAhead:0,cacheBytes:0,cacheSegments:0,waiting:true,message:'Получаем настройки плеера…'};
  // Retained for the existing timeline/gallery integration, not an interactive test mode.
  window.PomexaTest=state;
  let settings=null,ready=false,wanted=false,hls=null,reserve=null,native=false,nativeAligned=false;
  let request=null,timer=0,suspended=false,generation=0,lastRefresh=0,connecting=null,nativeTimer=0;
  function message(text){state.message=text;if(status)status.textContent=text;}
  function busy(value){const was=state.waiting;state.waiting=value;if(value)button?.setAttribute('aria-busy','true');else button?.removeAttribute('aria-busy');if(was&&!value)void window.RadioPomexaRefresh?.();}
  function reset({preserveView=false}={}){
    window.PomexaPlaybackView?.stop({preserveView});
    generation++;connecting=null;clearTimeout(nativeTimer);hls?.destroy();hls=null;window.PomexaHls=null;reserve?.stop();reserve=null;
    native=false;nativeAligned=false;
    audio.pause();audio.removeAttribute('src');audio.load();
    Object.assign(state,{bufferAhead:0,mediaBufferAhead:0,reserveAhead:0,cacheBytes:0,cacheSegments:0});
  }
  function failed(error){
    if(error.name==='AbortError')return;
    busy(false);message(error.name==='NotAllowedError'?'Нажмите Play, чтобы включить радио.':error.message);
    window.dispatchEvent(new CustomEvent('vachacast-playback-error',{detail:error}));
  }
  async function alignNative(){
    if(!native || !wanted || !ready || nativeAligned || !audio.seekable.length)return;
    const end=audio.seekable.end(audio.seekable.length-1),target=end-settings.delay_seconds;
    if(target<audio.seekable.start(0)){
      busy(true);message('Плеер подготавливает HLS с задержкой 10 минут…');return;
    }
    nativeAligned=true;clearTimeout(nativeTimer);audio.currentTime=target;
    try{await audio.play();busy(false);}catch(error){failed(error);}
  }
  async function connect(){
    if(!wanted || suspended || !settings)return;
    if(settings.mode==='hls' && !ready){busy(true);message('Накапливаем запас HLS: для этого режима нужны 10 минут эфира.');return;}
    const cycle=generation;
    busy(true);message(settings.mode==='mp3'?'Подключаемся к эфиру…':'Подключаемся к HLS…');
    if(settings.mode==='mp3'){
      if(audio.paused || !audio.getAttribute('src'))audio.src=settings.mp3;
      await audio.play();if(cycle===generation)busy(false);return;
    }
    if(hls){
      const target=hls.liveSyncPosition;
      if(audio.paused && Number.isFinite(target) && Math.abs(audio.currentTime-target)>7)audio.currentTime=target;
      await audio.play();if(cycle===generation)busy(false);return;
    }
    if(native){nativeAligned=false;await alignNative();return;}
    if(window.Hls?.isSupported() && window.PomexaSegmentCache){
      reserve=window.PomexaSegmentCache.create(window.Hls);
      hls=new window.Hls({loader:reserve.Loader,enableWorker:true,startPosition:-1,maxBufferLength:120,maxMaxBufferLength:180,maxBufferSize:8*1024*1024,backBufferLength:15,liveSyncDuration:settings.delay_seconds,liveMaxLatencyDuration:Infinity,maxLiveSyncPlaybackRate:1});
      window.PomexaHls=hls;window.PomexaPlaybackView?.start(hls);reserve.start();
      hls.on(window.Hls.Events.ERROR,(_event,data)=>{
        if(!data.fatal || cycle!==generation)return;
        if(!ready){busy(true);message('Накапливаем запас HLS…');}
        else if(data.type===window.Hls.ErrorTypes.NETWORK_ERROR)hls.startLoad(-1);
        else if(data.type===window.Hls.ErrorTypes.MEDIA_ERROR)hls.recoverMediaError();
        else failed(new Error('Не удалось воспроизвести HLS. Нажмите Play для повторной попытки.'));
      });
      hls.on(window.Hls.Events.MANIFEST_PARSED,()=>{if(cycle===generation && wanted)audio.play().then(()=>{if(cycle===generation)busy(false);}).catch(error=>{if(cycle===generation)failed(error);});});
      hls.loadSource(settings.hls);hls.attachMedia(audio);return;
    }
    if(audio.canPlayType('application/vnd.apple.mpegurl')){
      native=true;audio.src=settings.hls;audio.load();message('Подготавливаем HLS с задержкой 10 минут…');nativeTimer=setTimeout(()=>{if(cycle===generation && wanted && !nativeAligned)failed(new Error('Браузер не смог подготовить HLS с задержкой 10 минут.'));},20000);return;
    }
    throw new Error('Этот браузер не поддерживает выбранный HLS-поток.');
  }
  function start(){
    if(!connecting){const task=connect();connecting=task;task.finally(()=>{if(connecting===task)connecting=null;}).catch(()=>{});}
    return connecting;
  }
  async function refresh(){
    if(request)return request;
    request=(async()=>{
      const response=await fetch('/api/playback',{cache:'no-store',signal:AbortSignal.timeout(6000)});
      if(!response.ok)throw new Error('Не удалось получить настройки плеера.');
      const value=await response.json();
      if(!['mp3','hls'].includes(value.settings?.mode) || value.delay_seconds!==(value.settings.mode==='hls'?600:0) || !['/listen/vachacast/radio.mp3','/listen/pomexa/radio.mp3'].includes(value.mp3) || value.hls!=='/hls/live.m3u8')throw new Error('Некорректные настройки плеера.');
      const changed=settings && settings.mode!==value.settings.mode,wasReady=ready;
      if(changed || (settings?.mode==='hls' && ready && !value.ready))reset();
      settings={...value.settings,delay_seconds:value.delay_seconds,mp3:value.mp3,hls:value.hls};ready=value.ready===true;lastRefresh=Date.now();
      state.mode=settings.mode==='hls'?'hls':'direct';document.documentElement.dataset.playbackMode=settings.mode;
      if(changed)void window.RadioPomexaRefresh?.();
      window.dispatchEvent(new CustomEvent('vachacast-playback-policy',{detail:{mode:settings.mode,delay_seconds:settings.delay_seconds,ready}}));
      if(wanted && (changed || (!wasReady && ready)))void start().catch(failed);
    })().finally(()=>{request=null;});return request;
  }
  function poll(){
    clearTimeout(timer);if(suspended)return;
    void refresh().catch(()=>{}).finally(()=>{if(!suspended)timer=setTimeout(poll,state.waiting?2000:10000);});
  }
  window.VachaCastPlayback={
    state,
    async ready(){if(!settings)await refresh();return settings;},
    async play(){
      wanted=true;
      if(!settings || (navigator.onLine && Date.now()-lastRefresh>10000))await refresh();
      if(wanted)return start();
    },
    stop({preserveView=true}={}){wanted=false;reset({preserveView});busy(false);},
    refresh,
    policy(){return settings?{...settings,ready}:null;}
  };
  for(const event of ['loadedmetadata','progress','durationchange'])audio.addEventListener(event,()=>{void alignNative();});
  audio.addEventListener('seeked',()=>{
    if(native && nativeAligned && audio.seekable.length){
      const lag=audio.seekable.end(audio.seekable.length-1)-audio.currentTime;
      if(Math.abs(lag-settings.delay_seconds)>15){audio.pause();failed(new Error('Браузер не смог установить задержку HLS 10 минут.'));}
    }
  });
  setInterval(()=>{
    let ahead=0;for(let i=0;i<audio.buffered.length;i++)if(audio.currentTime>=audio.buffered.start(i)&&audio.currentTime<=audio.buffered.end(i))ahead=audio.buffered.end(i)-audio.currentTime;
    const cached=reserve&&hls?reserve.measure(hls,audio.currentTime,ahead):{reserveAhead:ahead,cacheBytes:0,cacheSegments:0};
    Object.assign(state,cached,{mediaBufferAhead:ahead,bufferAhead:Math.max(ahead,cached.reserveAhead)});
  },1000);
  window.addEventListener('pagehide',()=>{suspended=true;clearTimeout(timer);window.VachaCastPlayback.stop({preserveView:false});});
  window.addEventListener('pageshow',()=>{suspended=false;poll();});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden && !suspended)poll();});
  poll();
})();
