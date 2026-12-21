/* Metadata is carried inside the same immutable MP3 segments as the audio. */
(() => {
  const owner = 'org.vachacast.timeline.v1';
  function parseTimeline(data) {
    try {
      const b = new Uint8Array(data);
      if (b.length < 10 || String.fromCharCode(...b.slice(0,3)) !== 'ID3' || b[3] !== 3 || b[5] !== 0 || b.slice(6,10).some(x=>x>127)) return null;
      const end = 10 + [...b.slice(6,10)].reduce((n,x)=>(n*128)+x,0);
      if (end > b.length || end > 300000) return null;
      const view = new DataView(b.buffer,b.byteOffset,b.byteLength);
      for (let at=10; at+10<=end;) {
        const id=String.fromCharCode(...b.slice(at,at+4)), size=view.getUint32(at+4);
        if (!size || at+10+size>end) return null;
        if (id==='PRIV' && b[at+8]===0 && b[at+9]===0) {
          const payload=b.subarray(at+10,at+10+size), zero=payload.indexOf(0);
          if (zero>=0 && new TextDecoder().decode(payload.subarray(0,zero))===owner) {
            const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(payload.subarray(zero+1)));
            if (value.schema_version!==1 || !Array.isArray(value.events) || !value.events.length || value.events.length>231) return null;
            let prior=-1;
            for (const e of value.events) {
              if (!Number.isSafeInteger(e.play_id) || e.play_id<1 || !Number.isFinite(e.played_at) || !Number.isFinite(e.offset_seconds) || e.offset_seconds<0 || e.offset_seconds>=6.01 || e.offset_seconds<prior || !Number.isFinite(e.elapsed_seconds) || e.elapsed_seconds<0 || !Number.isFinite(e.duration) || e.duration<=0 || !/^[a-f0-9]{64}$/.test(e.song?.id) || !['artist','title','album','art'].every(k=>typeof e.song[k]==='string'&&e.song[k].length<8192)) return null;
              prior=e.offset_seconds;
            }
            return value;
          }
        }
        at+=10+size;
      }
    } catch {}
    return null;
  }
  function selectCue(cues,time) {
    let selected=null;
    for (const cue of cues) { if(cue.time>time+.001)break; selected=cue; }
    return selected ? {...selected,elapsed:Math.max(0,Math.min(selected.duration,selected.elapsed_seconds+time-selected.time))} : null;
  }
  function isJingle(row) {
    const playlist=row?.playlist;
    const label=typeof playlist==='string'?playlist:playlist?.name||'';
    return row?.is_jingle===true || playlist?.is_jingle===true || /^(jingles?|джинглы|джингл)$/i.test(String(label).trim());
  }
  function musicOnly(value) {
    const original=value.now_playing||{};
    const duringJingle=isJingle(original);
    const past=(value.song_history||[]).filter(row=>row.song?.id&&!isJingle(row));
    let current=duringJingle?past.shift():original;
    if(!current?.song)current={song:{id:'music-pending',artist:'',title:'Ожидаем музыкальный трек',album:'',art:''},played_at:0,duration:0,elapsed:0,remaining:0,playlist:'Music'};
    else if(duringJingle)current={...current,elapsed:Number(current.duration)||0,remaining:0};
    const distinct=rows=>{const seen=new Set([current.song.id]);return rows.filter(row=>row.song?.id&&!isJingle(row)&&!seen.has(row.song.id)&&(seen.add(row.song.id),true));};
    return {...value,now_playing:current,song_history:distinct(past),upcoming:distinct(value.upcoming||[]),during_jingle:duringJingle};
  }
  if (typeof module!=='undefined' && module.exports) { module.exports={parseTimeline,selectCue,isJingle,musicOnly}; return; }
  const audio=document.querySelector('#live-audio');
  const timelines=new Map(), positions=new Map(), covers=new Map(), pending=new Set(), jobs=[], blobs=new Set();
  const limit=12*1024*1024;
  const contexts=new Map(), contextRequests=new Map(), pinned=new Set();
  let preview=null;
  let hls=null, active=false, generation=0, coverBytes=0, workers=0, controller=null, previousKey='', retained=null, lastPresentation=null;
  const key=url=>new URL(url,location.href).href;
  function pump() {
    while(active && workers<4 && jobs.length) {
      const path=jobs.shift(), epoch=generation, signal=controller.signal; workers++;
      void (async()=>{
        try {
          const r=await fetch(path,{cache:'no-store',signal});
          if(!r.ok)throw new Error('cover unavailable');
          const blob=await r.blob();
          if(blob.size>2*1024*1024 || !blob.type.startsWith('image/') || epoch!==generation)return;
          const url=URL.createObjectURL(blob);blobs.add(url);covers.set(path,{url,size:blob.size});coverBytes+=blob.size;
          while(coverBytes>limit && covers.size) { const first=[...covers.keys()].find(path=>!pinned.has(path));if(!first)break;const item=covers.get(first);coverBytes-=item.size;blobs.delete(item.url);URL.revokeObjectURL(item.url);covers.delete(first); }
        } catch {} finally { if(epoch===generation){workers--;pending.delete(path);pump();} }
      })();
    }
  }
  function queueCover(path) {
    if(!active || !/^\/(?:api\/station\/(?:vachacast|1)\/art\/|covers\/)[a-f0-9]{64}\.webp$/.test(path) || covers.has(path) || pending.has(path))return;
    pending.add(path);jobs.push(path);pump();
  }
  function artwork(song) {
    const cached=covers.get(song.art);
    if(cached){covers.delete(song.art);covers.set(song.art,cached);return {...song,art:cached.url};}
    queueCover(song.art);return song;
  }

  async function contextFor(playId, signal) {
    const id=playId||'preview', cached=contexts.get(id);
    if(cached && Date.now()-cached.at<5000)return cached.data;
    if(contextRequests.has(id))return contextRequests.get(id);
    const epoch=generation;
    const task=(async()=>{
      const response=await fetch('/api/playback/gallery'+(playId?'?play_id='+playId:''),{cache:'no-store',signal});
      if(!response.ok)throw new Error('Не удалось загрузить обложки соседних треков');
      const value=await response.json();
      if(!/^[a-f0-9]{64}$/.test(value.now_playing?.song?.id)||!Array.isArray(value.song_history)||!Array.isArray(value.upcoming)||(playId&&value.now_playing.play_id!==playId))throw new Error('Некорректная история эфира');
      if(epoch!==generation)throw new DOMException('Playback changed','AbortError');
      contexts.set(id,{data:value,at:Date.now()});while(contexts.size>24)contexts.delete(contexts.keys().next().value);
      return value;
    })().finally(()=>{if(contextRequests.get(id)===task)contextRequests.delete(id);});
    contextRequests.set(id,task);return task;
  }
  function decorate(value) {
    value=musicOnly(value);
    const current=value.now_playing.song;
    const distinct=rows=>{const seen=new Set([current.id]);return rows.filter(r=>r.song?.id&&!seen.has(r.song.id)&&(seen.add(r.song.id),true));};
    const past=distinct(value.song_history), future=distinct(value.upcoming);
    pinned.clear();
    for(const song of [...past.slice(0,2).map(r=>r.song),current,...future.slice(0,2).map(r=>r.song)])pinned.add(song.art);
    const row=r=>({...r,song:artwork(r.song)});
    lastPresentation={...value,now_playing:row(value.now_playing),song_history:past.map(row),upcoming:future.map(row)};
    return lastPresentation;
  }

  function allCues() {
    const details=hls?.latestLevelDetails || hls?.levels[hls.currentLevel]?.details;
    const rows=[];
    // Keep known media positions after the live manifest slides: the browser
    // can still hold and play those older fragments, including while paused.
    for(const frag of details?.fragments||[]) {
      if(Number.isFinite(frag.start))positions.set(key(frag.url),frag.start);
    }
    while(positions.size>360)positions.delete(positions.keys().next().value);
    for(const [url,value] of timelines) {
      const start=positions.get(url);
      if(start===undefined)continue;
      for(const event of value.events)rows.push({...event,time:start+event.offset_seconds});
    }
    return rows.sort((a,b)=>a.time-b.time);
  }
  function current() { return selectCue(allCues(),audio.currentTime); }
  function clear({preserveView=false}={}) {
    // Capture before the transport resets media time or detaches MediaSource.
    if(preserveView){const cue=current();if(cue)retained={cue,snapshot:api.snapshot()};}
    else {retained=null;preview=null;lastPresentation=null;contexts.clear();pinned.clear();}
    active=false;generation++;controller?.abort();hls=null;timelines.clear();positions.clear();jobs.length=0;pending.clear();workers=0;
    // The stopped gallery still owns these URLs; keep the bounded artwork cache.
    if(!preserveView){for(const url of blobs)URL.revokeObjectURL(url);blobs.clear();covers.clear();coverBytes=0;}
    previousKey='';
  }
  const api={
    start(instance){clear({preserveView:true});hls=instance;active=true;controller=new AbortController();},
    stop:clear,
    ingest(url,data){
      if(!active || typeof data==='string')return;
      const value=parseTimeline(data);if(!value)return;
      timelines.set(key(url),value);while(timelines.size>360){const oldest=timelines.keys().next().value;timelines.delete(oldest);positions.delete(oldest);}
      for(const e of value.events)queueCover(e.song.art);
    },
    isArtworkURL(url){return blobs.has(url);},
    isJingle,musicOnly,
    async direct(value,{signal}={}){
      if(!value.now_playing?.song)return musicOnly(value);
      let context=await contextFor(null,signal);
      const matches=()=>context.now_playing.song.id===value.now_playing.song.id && Math.abs(context.now_playing.played_at-value.now_playing.played_at)<1;
      if(!matches()){contexts.delete('preview');context=await contextFor(null,signal);}
      const current=matches()?{...value.now_playing,playlist:context.now_playing.playlist,is_jingle:context.now_playing.is_jingle}:context.now_playing;
      return musicOnly({...value,now_playing:current,song_history:context.song_history,upcoming:context.upcoming});
    },
    async presentation({signal}={}){
      const cue=current();
      if(!cue && retained)return retained.snapshot;
      if(cue){await contextFor(cue.play_id,signal);return api.snapshot();}
      preview=await contextFor(null,signal);return decorate(preview);
    },
    progress(){const value=api.snapshot().now_playing;return {elapsed:Number(value?.elapsed)||0,duration:Number(value?.duration)||0};},
    snapshot(){
      const cues=allCues(), cue=selectCue(cues,audio.currentTime);
      if(!cue && retained)return retained.snapshot;
      if(!cue && preview)return decorate(preview);
      if(!cue)return {now_playing:{song:{id:'hls-pending',artist:'Радио',title:'Ожидаем данные эфира',album:'',art:''},played_at:0,duration:0,elapsed:0},song_history:[],upcoming:[],is_online:false};
      retained=null;
      const context=contexts.get(cue.play_id)?.data;
      if(!context)return lastPresentation||musicOnly({now_playing:null,song_history:[],upcoming:[],is_online:false});
      return decorate({...context,now_playing:{...context.now_playing,song:cue.song,play_id:cue.play_id,played_at:cue.played_at,duration:cue.duration,elapsed:cue.elapsed,remaining:Math.max(0,cue.duration-cue.elapsed)},is_online:true});
    },
    statusText(){
      const cue=current()||retained?.cue;if(!cue)return '● HLS · метаданные пока недоступны';
      const delay=Math.max(0,Math.round(Date.now()/1000-cue.played_at-cue.elapsed));
      return `● HLS · задержка ${delay} с${audio.paused?' · пауза':(!navigator.onLine?' · без сети':'')}`;
    },
    debug(){const cue=current()||retained?.cue;return cue?{play_id:cue.play_id,title:cue.song.title,artist:cue.song.artist,elapsed:cue.elapsed,duration:cue.duration,cover_cached:covers.has(cue.song.art),media_time:audio.currentTime}:null;}
  };
  window.VachaCastPlaybackView=api;
  setInterval(()=>{
    if(window.VachaCastTest?.mode!=='hls')return;
    const cue=current(), next=cue?.play_id||'pending';
    if(window.VachaCastTest)VachaCastTest.metadata=api.debug();
    if(next!==previousKey && !window.RadioVachaCastIsShifting?.()){previousKey=next;void window.RadioVachaCastRefresh?.();}
  },200);
})();
