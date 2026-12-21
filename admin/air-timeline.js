/* Audio cue reader shared by the private monitor; no playback controls. */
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
  function create() {
    const fragments=new Map();
    return {
      reset(){fragments.clear();},
      ingest(frag,payload){
        const value=parseTimeline(payload);
        if(!value||!Number.isFinite(frag?.start))return;
        fragments.set(frag.url,{start:frag.start,events:value.events});
        while(fragments.size>360)fragments.delete(fragments.keys().next().value);
      },
      position(audio,hls){
        if(!hls||audio.paused||audio.ended)return null;
        const cues=[];
        for(const value of fragments.values())for(const e of value.events)cues.push({...e,time:value.start+e.offset_seconds});
        cues.sort((a,b)=>a.time-b.time);
        const cue=selectCue(cues,audio.currentTime);
        return cue?{play_id:cue.play_id,elapsed:cue.elapsed}:null;
      }
    };
  }
  if(typeof module!=='undefined'&&module.exports){module.exports={parseTimeline,selectCue,create};return;}
  window.VachaCastAirTimeline={create};
})();
