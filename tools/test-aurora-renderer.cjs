/* Exercise rendering work at a 144 Hz refresh rate and lifecycle transitions. */
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let now=0,id=0,hidden=false,booting=true,gradients=0,draws=0,analyserReads=0;
const jobs=new Map(),windowEvents=new Map(),documentEvents=new Map(),audioEvents=new Map();
const listener=map=>(name,fn)=>{if(!map.has(name))map.set(name,[]);map.get(name).push(fn);};
const emit=(map,name)=>{for(const fn of map.get(name)||[])fn();};
const schedule=(fn,delay)=>{jobs.set(++id,{fn,at:now+delay});return id;};
const advance=ms=>{
 const end=now+ms;let steps=0;
 while(jobs.size){
  const first=[...jobs].sort((a,b)=>a[1].at-b[1].at)[0];
  if(first[1].at>end)break;
  assert.ok(++steps<10000,'scheduler must not spin');
  now=first[1].at;jobs.delete(first[0]);first[1].fn(now);
 }
 now=end;
};
const painter=()=>({setTransform(){},clearRect(){},fillRect(){},drawImage(){draws++;},
 createLinearGradient(){gradients++;return {addColorStop(){}};}});
const canvas={width:0,height:0,getContext:()=>painter()};
const audio={paused:false,ended:false,addEventListener:listener(audioEvents),
 pause(){throw Error('renderer must not control audio');}};
const reduced={matches:false,addEventListener(name,fn){this.onChange=fn;}};
const portrait={matches:false,addEventListener(name,fn){this.onChange=fn;}};
const context={
 document:{get hidden(){return hidden;},documentElement:{classList:{contains:()=>booting}},
  getElementById:name=>name==='live-audio'?audio:canvas,createElement:()=>({getContext:()=>painter()}),
  addEventListener:listener(documentEvents)},
 matchMedia:query=>query.includes('reduced-motion')?reduced:portrait,
 innerWidth:1440,innerHeight:900,devicePixelRatio:2,
 performance:{now:()=>now},Uint8Array,
 requestAnimationFrame:fn=>schedule(fn,1000/144-(now%(1000/144))+0.00001),
 cancelAnimationFrame:n=>jobs.delete(n),setTimeout:(fn,delay)=>schedule(fn,Math.max(1,delay)),clearTimeout:n=>jobs.delete(n),
 addEventListener:listener(windowEvents),
 RadioVachaCastAuroraAnalyser:{context:{state:'running'},getByteTimeDomainData(array){analyserReads++;array.fill(148);}}
};
context.window=context;vm.createContext(context);
vm.runInContext(fs.readFileSync(require.resolve('./aurora-renderer.js'),'utf8'),context);
assert.equal(jobs.size,0,'booting scene must not animate');
booting=false;emit(windowEvents,'vachacast-ready');emit(windowEvents,'vachacast-ready');
assert.equal(jobs.size,1,'duplicate ready events cannot create two render loops');
advance(1000);
const playing=context.RadioVachaCastAuroraMonitor.frames;
assert.ok(playing>=20&&playing<=31,playing);
assert.ok(gradients<80,'gradients must be cached rather than allocated per strand');
assert.ok(analyserReads>0&&draws>0,'renderer must still respond to real analyser data');
assert.equal(context.RadioVachaCastAuroraMonitor.mode,'live');
audio.paused=true;emit(audioEvents,'pause');const pausedStart=context.RadioVachaCastAuroraMonitor.frames;
advance(1000);assert.ok(context.RadioVachaCastAuroraMonitor.frames-pausedStart<=11);
hidden=true;emit(documentEvents,'visibilitychange');const stopped=context.RadioVachaCastAuroraMonitor.frames;
advance(2000);assert.equal(context.RadioVachaCastAuroraMonitor.frames,stopped);assert.equal(jobs.size,0);
hidden=false;emit(documentEvents,'visibilitychange');advance(200);
emit(windowEvents,'pagehide');emit(audioEvents,'pause');assert.equal(jobs.size,0,'pause during pagehide cannot restart rendering');
advance(200);emit(windowEvents,'pageshow');advance(200);assert.ok(jobs.size>0);
reduced.matches=true;reduced.onChange();const reducedStart=context.RadioVachaCastAuroraMonitor.frames;
advance(1000);assert.equal(context.RadioVachaCastAuroraMonitor.frames-reducedStart,1);assert.equal(jobs.size,0);
context.innerWidth=3840;context.innerHeight=2160;emit(windowEvents,'resize');advance(100);
assert.ok(canvas.width*canvas.height<=2000000,'4K raster must respect the pixel budget');
reduced.matches=false;reduced.onChange();audio.paused=false;emit(audioEvents,'playing');advance(1000);
assert.ok(jobs.size<=1,'only one timer or RAF may be pending');
emit(windowEvents,'pagehide');assert.equal(jobs.size,0);
console.log('PASS: frame cap at 144 Hz, cached gradients, live analyser, pause, hidden, pagehide/pageshow, reduced motion and 4K budget');
