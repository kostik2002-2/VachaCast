/* Regression: a jingle must never replace a musical card or a truthful count. */
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const {musicOnly,isJingle}=require('./playback-view.js');
const {reportedCount}=require('./listener-count.js');
const song=n=>({id:n.toString(16).repeat(64),artist:'Artist',title:'Track '+n,album:'Test',art:''});
const row=n=>({play_id:n,played_at:n*100,duration:30,elapsed:4,playlist:n===4?'Джинглы':'Основная ротация',song:song(n)});
const gallery=n=>({now_playing:row(n),song_history:(n===4?[3,2,1]:n===5?[3,2,1]:[2,1]).map(row),upcoming:(n===5?[6,7]:[5,6]).map(row),is_online:true});
const ids=view=>[...view.song_history.slice(0,2).reverse(),view.now_playing,...view.upcoming.slice(0,2)].map(r=>r.play_id);
assert.deepEqual(ids(musicOnly(gallery(3))),[1,2,3,5,6]);
assert.deepEqual(ids(musicOnly(gallery(4))),[1,2,3,5,6]);
assert.deepEqual(ids(musicOnly(gallery(5))),[2,3,5,6,7]);
assert.equal(musicOnly(gallery(4)).now_playing.elapsed,30);
assert.equal(musicOnly({now_playing:row(4),song_history:[],upcoming:[]}).now_playing.song.id,'music-pending');
assert.equal(isJingle({playlist:{name:' Джингл '}}),true);
assert.equal(isJingle({is_jingle:true}),true);
assert.equal(isJingle({playlist:{is_jingle:true}}),true);
assert.equal(isJingle({playlist:'Music',song:{title:'Jingle Bells'}}),false);
const old={current:0,measurement:'icecast_connections',total_all_transports:null};
assert.equal(reportedCount(old,'hls'),null);
assert.equal(reportedCount(old,'mp3'),0);
assert.equal(reportedCount({...old,total_all_transports:12},'hls'),12);
assert.equal(reportedCount({current:2,measurement:'active_audio_clients'},'hls'),2);
for(const value of [null,{}, {total_all_transports:-1},{total_all_transports:'12'}])assert.equal(reportedCount(value,'hls'),null);

function tag(events){
 const payload=Buffer.concat([Buffer.from('org.vachacast.timeline.v1\0'),Buffer.from(JSON.stringify({schema_version:1,events}))]);
 const frame=Buffer.alloc(10);frame.write('PRIV');frame.writeUInt32BE(payload.length,4);
 const size=payload.length+10;
 return Buffer.concat([Buffer.from([73,68,51,3,0,0,(size>>21)&127,(size>>14)&127,(size>>7)&127,size&127]),frame,payload]);
}
const audio={currentTime:0,paused:false};
let preview=4,unavailable=false;
const context={Uint8Array,DataView,TextDecoder,URL,AbortController,DOMException,
 location:{href:'https://radio.example.org/'},navigator:{onLine:true},
 document:{querySelector:()=>audio},setInterval:()=>0,
 fetch:async path=>{
   if(unavailable)throw Error('offline');
   const n=Number(new URL(path,'https://radio.example.org').searchParams.get('play_id'))||preview;
   return {ok:true,json:async()=>gallery(n)};
 }};
context.window=context;vm.createContext(context);
vm.runInContext(fs.readFileSync(require.resolve('./playback-view.js'),'utf8'),context);
const api=context.VachaCastPlaybackView;
const actualIds=view=>Array.from(ids(view));
(async()=>{
 // An initial page opened during a jingle must already show a musical center.
 assert.deepEqual(actualIds(await api.presentation()),[1,2,3,5,6]);
 const direct=await api.direct({...gallery(4),now_playing:{...row(4),playlist:'Music'}});
 assert.deepEqual(actualIds(direct),[1,2,3,5,6],'gallery context corrects mislabeled direct metadata');
 const fragments=[3,4,5].map((n,i)=>({url:'https://radio.example.org/hls/segment-'+n+'.mp3',start:i*6}));
 api.start({latestLevelDetails:{fragments}});
 fragments.forEach((f,i)=>{
   const n=i+3;
   api.ingest(f.url,tag([{play_id:n,played_at:n*100,duration:30,elapsed_seconds:0,offset_seconds:0,song:song(n)}]));
 });
 await api.presentation();
 assert.equal(api.snapshot().now_playing.play_id,3);
 audio.currentTime=6;
 // Before fetching the new context, keep the last safe musical presentation.
 assert.equal(api.snapshot().now_playing.play_id,3);
 assert.deepEqual(actualIds(await api.presentation()),[1,2,3,5,6]);
 assert.equal(api.progress().elapsed,30,'jingle cannot advance the last song beyond its duration');
 audio.paused=true;api.stop({preserveView:true});audio.currentTime=0;
 assert.deepEqual(actualIds(api.snapshot()),[1,2,3,5,6],'stop retains musical cards during a jingle');
 api.start({latestLevelDetails:{fragments}});audio.paused=false;
 fragments.forEach((f,i)=>{const n=i+3;api.ingest(f.url,tag([{play_id:n,played_at:n*100,duration:30,elapsed_seconds:0,offset_seconds:0,song:song(n)}]));});
 audio.currentTime=12;
 assert.deepEqual(actualIds(await api.presentation()),[2,3,5,6,7]);
 unavailable=true;audio.currentTime=6;
 assert.deepEqual(actualIds(api.snapshot()),[1,2,3,5,6],'cached context stays musical offline');
 api.stop();
 console.log('PASS: initial jingle, direct metadata correction, HLS music/jingle/music, pause, offline and honest listener count');
})().catch(error=>{api.stop();console.error(error);process.exitCode=1;});
