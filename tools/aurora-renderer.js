/* Audio-reactive curtains: cached gradient sprites and bounded redraw work. */
(() => {
  const canvas=document.getElementById('vachacast-aurora-canvas');
  if(!canvas)return;
  const ctx=canvas.getContext('2d',{alpha:true});
  if(!ctx)return;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  const portraitLayout=matchMedia('(max-width:1440px) and (orientation:portrait)');
  const audio=document.getElementById('live-audio');
  let w=0,h=0,frame=0,timer=0,lastPaint=0,curtainHeight=1,step=5,columns=[],suspended=false;
  let light=.32,targetLight=.32,flash=0,nextBeat=0,lastTime=0;
  let doubleHit=false,nextDouble=0,idlePhase=0,liveEnergy=0,livePulse=0,averageRms=0;
  const random=(min,max)=>min+Math.random()*(max-min);
  const colors=[[170,24,51],[190,28,56],[91,53,123]];
  const bands=[{y:-.09,amp:18,strength:.26,phase:.4},{y:0,amp:23,strength:.37,phase:2.5},{y:.09,amp:20,strength:.24,phase:4.5}];
  const motion=colors.map(()=>({shift:0,goalShift:0,size:1,goalSize:1,tint:0,goalTint:0,next:0}));
  // Build the long, smooth tail once; no per-frame filters or extra layers.
  const tailProfile=Array.from({length:65},(_,i)=>{
    const t=i/64,edge=Math.min(1,t/.12,(1-t)/.12);
    const feather=edge*edge*edge*(edge*(edge*6-15)+10);
    return {t,alpha:Math.exp(-.5*((t-.5)/.145)**2)*feather};
  });
  const sprites=colors.map(()=>{
    const image=document.createElement('canvas');image.width=1;image.height=512;
    return {image,ctx:image.getContext('2d'),hue:''};
  });
  const lerp=(a,b,f)=>a+(b-a)*f;
  const waveform=new Uint8Array(1024);
  const monitor={mode:'random',frames:0};window.RadioVachaCastAuroraMonitor=monitor;
  const isPlaying=()=>!!audio&&!audio.paused&&!audio.ended;
  const targetFPS=()=>isPlaying()?30:10;
  const visible=()=>!suspended&&!document.hidden&&!document.documentElement.classList.contains('is-booting');

  function spriteFor(index,hue){
    const sprite=sprites[index];
    if(sprite.hue!==hue){
      const paint=sprite.ctx,grad=paint.createLinearGradient(0,0,0,512);
      for(const {t,alpha} of tailProfile)grad.addColorStop(t,'rgba('+hue+','+alpha+')');
      paint.clearRect(0,0,1,512);paint.fillStyle=grad;paint.fillRect(0,0,1,512);
      sprite.hue=hue;
    }
    return sprite.image;
  }
  function stop(){
    cancelAnimationFrame(frame);clearTimeout(timer);frame=0;timer=0;lastTime=0;lastPaint=0;
  }
  function schedule(){
    if(frame||timer||!visible())return;
    const queue=()=>{timer=0;if(visible())frame=requestAnimationFrame(draw);};
    const wait=reduced.matches?0:Math.max(0,lastPaint+1000/targetFPS()-performance.now());
    if(wait>0)timer=setTimeout(queue,wait);else queue();
  }
  function resize(){
    stop();w=innerWidth;h=innerHeight;
    // The effect is a soft background. Bound high-DPI/4K raster work independently
    // of the sharp album artwork and text, whose resolution is unchanged.
    const d=Math.min(devicePixelRatio||1,1.25,Math.sqrt(2000000/Math.max(1,w*h)));
    canvas.width=Math.max(1,Math.floor(w*d));canvas.height=Math.max(1,Math.floor(h*d));
    ctx.setTransform(canvas.width/Math.max(1,w),0,0,canvas.height/Math.max(1,h),0,0);
    const portrait=portraitLayout.matches;
    const curtainWidth=portrait?Math.max(w,h*1900/846):w;
    const curtainLeft=(curtainWidth-w)/2;
    curtainHeight=portrait?1.5:1;step=Math.max(5,Math.floor(curtainWidth/190));
    columns=[];
    for(let x=-step;x<w+step;x+=step){
      const p=(x+curtainLeft)/curtainWidth;
      const envelope=Math.pow(Math.sin(Math.PI*Math.max(0,Math.min(1,p))),.55);
      columns.push({x,p,envelope});
    }
    monitor.width=canvas.width;monitor.height=canvas.height;
    schedule();
  }
  function draw(time){
    frame=0;if(!visible())return;
    lastPaint=performance.now();
    const dt=Math.min(.12,Math.max(0,(time-(lastTime||time))*.001));lastTime=time;
    const playing=isPlaying();
    if(playing&&time>=nextBeat){
      const hardHit=Math.random()<.36;
      targetLight=hardHit?random(1.85,2.65):random(1.05,1.9);
      flash=hardHit?random(1.6,2.35):random(.65,1.45);
      nextBeat=time+random(190,610);
      if(Math.random()<.31){doubleHit=true;nextDouble=time+random(80,140);}
    }
    if(playing&&doubleHit&&time>=nextDouble){flash=Math.max(flash,random(1.35,2.25));targetLight=Math.max(targetLight,random(1.65,2.45));doubleHit=false;}
    if(!playing){doubleHit=false;nextBeat=time;monitor.mode='idle';}
    light+=(targetLight-light)*Math.min(1,dt*(playing?24:1.2));
    targetLight+=((playing?.18:.08)-targetLight)*Math.min(1,dt*(playing?9:1));
    flash*=Math.exp(-dt*(playing?13:17));idlePhase+=dt*.37;
    let drive=playing?light:.82+.14*Math.sin(idlePhase),pulse=playing?flash:0;
    const analyser=window.RadioVachaCastAuroraAnalyser;
    if(playing&&analyser&&analyser.context.state==='running'){
      analyser.getByteTimeDomainData(waveform);
      let sum=0;
      for(let j=0;j<waveform.length;j++){const z=(waveform[j]-128)/128;sum+=z*z;}
      const rms=Math.sqrt(sum/waveform.length);
      averageRms+=(rms-averageRms)*Math.min(1,dt*2.2);
      const onset=Math.max(0,rms-averageRms);
      livePulse=Math.max(livePulse*Math.exp(-dt*13),Math.min(2.5,onset*15));
      liveEnergy+=(Math.min(1.8,rms*5)-liveEnergy)*Math.min(1,dt*18);
      if(rms>.008){drive=.25+liveEnergy*1.5;pulse=livePulse*2.7;}
      monitor.mode=rms>.008?'live':'random';monitor.rms=+rms.toFixed(3);monitor.pulse=+livePulse.toFixed(2);
    }
    motion.forEach(m=>{
      if(time>=m.next){m.goalShift=random(playing?-.14:-.13,playing?.14:.13);m.goalSize=random(.88,1.12);m.goalTint=random(0,playing?.3:.12);m.next=time+random(playing?2000:3300,playing?4700:6500);}
      const ease=Math.min(1,dt*(playing?.6:.30));
      m.shift=lerp(m.shift,m.goalShift,ease);m.size=lerp(m.size,m.goalSize,ease);m.tint=lerp(m.tint,m.goalTint,ease);
    });
    ctx.clearRect(0,0,w,h);
    const center=h*.50;ctx.globalCompositeOperation='lighter';
    for(let i=0;i<bands.length;i++){
      const band=bands[i],m=motion[i],other=colors[(i+1)%3];
      const hue=colors[i].map((c,j)=>Math.round(lerp(c,other[j],m.tint))).join(',');
      const image=spriteFor(i,hue),length=h*.30*m.size*curtainHeight;
      for(const {x,p,envelope} of columns){
        const moving=p+m.shift+(!playing?.018*Math.sin(idlePhase+p*3):0);
        const crest=center+curtainHeight*(band.y*h+Math.sin(moving*13.2+band.phase+(!playing?idlePhase*.45:0))*band.amp*.72+Math.sin(moving*27.1+band.phase+(!playing?idlePhase*.2:0))*band.amp*.16);
        const folds=.5+.5*Math.sin(moving*37+band.phase+(!playing?idlePhase*.7:0));
        const beam=(.30+.70*Math.pow(folds,3))*band.strength*(.19+drive+pulse*2.2);
        const alpha=Math.min(.93,beam*envelope);
        if(alpha<.004)continue;
        const strandLength=length*(.48+.52*Math.sin(moving*17+band.phase+(!playing?idlePhase*.5:0))**2);
        ctx.globalAlpha=alpha;
        const span=strandLength*1.75,peak=crest+strandLength*.0185;
        ctx.drawImage(image,x,peak-span*.5,step+2,span);
      }
    }
    ctx.globalAlpha=1;ctx.globalCompositeOperation='source-over';monitor.frames++;monitor.targetFPS=targetFPS();
    if(!reduced.matches)schedule();
  }
  resize();addEventListener('resize',resize,{passive:true});
  portraitLayout.addEventListener('change',resize);
  document.addEventListener('visibilitychange',()=>{stop();schedule();});
  addEventListener('pagehide',()=>{suspended=true;stop();});
  addEventListener('pageshow',()=>{suspended=false;schedule();});addEventListener('vachacast-ready',schedule);
  reduced.addEventListener('change',()=>{stop();schedule();});
  for(const event of ['playing','pause','ended'])audio?.addEventListener(event,()=>{stop();schedule();});
})();
