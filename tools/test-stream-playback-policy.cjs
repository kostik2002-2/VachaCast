'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.resolve(__dirname,'..');
function player(source,policy){
 const attrs=new Map();let plays=0;
 const audio={paused:true,buffered:{length:0},seekable:{length:0},currentTime:0,
  addEventListener(){},pause(){this.paused=true;},load(){},removeAttribute(n){attrs.delete(n);},
  getAttribute(n){return n==='src'?this.src:attrs.get(n);},canPlayType(){return '';},
  async play(){plays++;this.paused=false;}};
 const button={setAttribute(){},removeAttribute(){}},status={textContent:''};
 const document={hidden:false,documentElement:{dataset:{}},addEventListener(){},
  querySelector(q){return {'#live-audio':audio,'#live-play':button,'#live-status':status}[q]||null;}};
 const window={VachaCastSiteURL:value=>value,addEventListener(){},dispatchEvent(){}};
 const context={window,document,navigator:{onLine:true},Date,console,
  AbortSignal:{timeout(){return {};}},CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},
  setTimeout(){return 1;},clearTimeout(){},setInterval(){},
  fetch:async()=>({ok:true,json:async()=>policy})};
 vm.runInNewContext(source,context);
 return {api:window.VachaCastPlayback,audio,plays:()=>plays};
}
function policy(mp3,mode='mp3',ready=true){
 return {settings:{mode},mp3,hls:'/hls/live.m3u8',delay_seconds:mode==='hls'?600:0,ready};
}
async function verify(file){
 const source=fs.readFileSync(file,'utf8');
 for(const route of ['/listen/vachacast/radio.mp3','/listen/pomexa/radio.mp3']){
  const p=player(source,policy(route));
  assert.equal((await p.api.ready()).mp3,route);
  await p.api.play();
  assert.equal(p.audio.src,route);
  assert.equal(p.plays(),1);
  const h=player(source,policy(route,'hls',false));
  assert.equal((await h.api.ready()).mode,'hls');
  await h.api.play();
  assert.equal(h.plays(),0,'HLS must wait for its existing reserve');
 }
 for(const route of ['https://external.example/stream.mp3','//external.example/radio.mp3','/unexpected.mp3']){
  const p=player(source,policy(route));
  await assert.rejects(p.api.ready(),/Некорректные настройки плеера/);
  assert.equal(p.plays(),0);
 }
 const malformed=policy('/listen/vachacast/radio.mp3');malformed.delay_seconds=600;
 await assert.rejects(player(source,malformed).api.ready(),/Некорректные настройки плеера/);
}
(async()=>{
 const files=[path.join(root,'tools/stream-playback.js')];
 const local=path.join(root,'site/js/stream-playback.js');if(fs.existsSync(local))files.push(local);
 files.push(...process.argv.slice(2).map(file=>path.resolve(file)));
 for(const file of files)await verify(file);
 console.log('PASS: new and legacy routes play; HLS warming is preserved; foreign routes and malformed policies are rejected ('+files.length+' players)');
})().catch(error=>{console.error(error);process.exitCode=1;});
