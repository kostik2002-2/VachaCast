/* Authenticated update controls; installation is performed by the host agent. */
'use strict';
(()=>{
 const shell=window.VachaCastShell;
 if(!shell)return;
 const $=id=>document.getElementById(id),live=document.querySelector('[data-broadcast-toggle]');
 const button=document.createElement('button');button.type='button';button.hidden=true;
 button.id='engine-update';button.className='btn btn-warning btn-sm';
 const note=document.createElement('span');note.className='engine-update-note small text-secondary';note.hidden=true;note.setAttribute('role','status');
 if(live){
   const group=document.createElement('div');group.className='engine-actions';
   live.before(group);group.append(button,note,live);
 }
 const check=$('update-check'),install=$('update-install'),checkStatus=$('update-check-status');
 const toast=document.createElement('dialog');toast.id='update-success';toast.className='update-success';
 toast.setAttribute('aria-label','Обновление установлено.');toast.textContent='Обновление установлено.';document.body.append(toast);
 const storage={get(key){try{return sessionStorage.getItem(key);}catch{return null;}},set(key,value){try{sessionStorage.setItem(key,value);}catch{}},remove(key){try{sessionStorage.removeItem(key);}catch{}}};
 let pending=null;try{pending=JSON.parse(storage.get('vachacast-update-pending'));}catch{}
 let timer=0,controller=null,busy=false,disposed=false,state=null,receivedAt=0,checkAfter=null,checkStarted=0,applyBusy=false,toastTimer=0,shown=null,actionError='',connectionError='';
 const stages={checking:'Проверяем обновления…',downloading:'Загружаем обновление…',building:'Готовим обновление…',backup:'Сохраняем базу…',installing:'Перезапускаем движок…',verifying:'Проверяем запуск…'};
 const stamp=value=>new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(new Date(value*1000))+' МСК';
 const duration=value=>{const s=Math.max(1,Math.ceil(value));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');};
 function showSuccess(data){
   const key=data.current_version+':'+data.installed_at;
   if(shown===key||storage.get('vachacast-update-seen')===key)return;
   shown=key;storage.set('vachacast-update-seen',key);
   if(!toast.open)toast.showModal();
   clearTimeout(toastTimer);toastTimer=setTimeout(()=>toast.close(),3000);
 }
 function render(){
   if(!state)return;
   const active=!!stages[state.stage],waiting=!!pending||applyBusy;
   const warm=!!state.installed_at&&state.hls&&!state.hls.ready&&!active&&!waiting;
   button.hidden=!state.enabled||(!state.available_version&&!active&&!waiting)||!!warm;
   button.disabled=active||waiting;
   button.textContent=stages[state.stage]||(waiting?'Готовим обновление…':'Доступно обновление '+state.available_version);
   button.title='Установить обновление VachaCast';
   note.hidden=!warm;
   if(warm){
     const age=(performance.now()-receivedAt)/1000;
     const remaining=state.hls.remaining_seconds-(state.hls.advancing?Math.min(age,6):0);
     note.textContent=age>12?'HLS заново накапливает запас, ожидаем данные…':'HLS заново накапливает запас, осталось '+duration(remaining);
   }
   document.querySelectorAll('[data-engine-updated]').forEach(el=>{el.textContent=state.installed_at?'Обновлено: '+stamp(state.installed_at):'Обновлено: дата недоступна';});
   if(check){
     check.disabled=!state.enabled||active||waiting||checkAfter!==null;
     install.hidden=!state.enabled||!state.available_version;install.disabled=active||waiting||checkAfter!==null;
     install.textContent='Установить '+(state.available_version||'обновление');
     $('update-version').textContent='Установлена версия '+state.current_version;
     checkStatus.textContent=!state.enabled?'Обновления не подключены к этой установке.':stages[state.stage]||(waiting?'Запрос принят. Готовим обновление…':checkAfter!==null?'Запрос принят. Проверяем обновления…':['failed','rolled_back'].includes(state.stage)?state.message:state.available_version?'Доступна версия '+state.available_version:state.last_checked?'Установлена актуальная версия. Проверено: '+stamp(state.last_checked):'Проверка ещё не выполнялась.');
   }
   if(['failed','rolled_back'].includes(state.stage)&&!waiting){note.hidden=false;note.textContent=state.message;}
   if(actionError||connectionError){note.hidden=false;note.textContent=actionError||connectionError;if(checkStatus)checkStatus.textContent=note.textContent;}
 }
 async function request(path,options={}){
   const session=await shell.getSession();
   const response=await fetch(path,{credentials:'same-origin',cache:'no-store',signal:controller?.signal,...options,
     headers:{'x-vachacast-csrf':session.csrf,...options.headers}});
   if(response.status===401){
     if(pending){
       const health=await fetch('/healthz',{cache:'no-store',signal:AbortSignal.timeout(6000)});
       if(health.ok){location.reload();return null;}
     }
     throw Error('Войдите в админку снова');
   }
   const data=await response.json();if(!response.ok)throw Error(data.message||'Не удалось проверить обновление');
   return data;
 }
 async function refresh(){
   clearTimeout(timer);
   if(disposed||busy)return;
   busy=true;controller=new AbortController();const timeout=setTimeout(()=>controller?.abort(),8000);
   try{
     const data=await request('/admin/api/updates');if(!data)return;
     if(state&&(state.stage!==data.stage||state.last_checked!==data.last_checked))actionError='';
     connectionError='';state=data;receivedAt=performance.now();
     const complete=data.stage==='complete'&&data.verified_version===data.current_version&&data.installed_at;
     const pendingComplete=complete&&pending?.version===data.current_version;
     if(pendingComplete||(complete&&Date.now()/1000-data.installed_at<120))showSuccess(data);
     if(pendingComplete||(pending&&data.last_checked!==pending.before&&['rolled_back','failed'].includes(data.stage))){
       pending=null;storage.remove('vachacast-update-pending');
     }
     if(checkAfter!==null&&data.last_checked!==checkAfter&&data.stage!=='checking')checkAfter=null;
     if(checkAfter!==null&&performance.now()-checkStarted>120000){checkAfter=null;throw Error('Проверка не завершилась. Повторите попытку.');}
     render();
   }catch(error){
     connectionError=pending?'Движок перезапускается. Ожидаем подключения…':error.name==='AbortError'?'Не удалось получить состояние. Повторите проверку.':error.message;render();
   }finally{
     clearTimeout(timeout);controller=null;busy=false;
     if(!disposed)timer=setTimeout(refresh,pending||checkAfter!==null||stages[state?.stage]||(state?.hls&&!state.hls.ready)?3000:60000);
   }
 }
 async function apply(){
   if(!state?.available_version||pending||applyBusy||stages[state.stage])return;
   const version=state.available_version;
   if(!confirm('Установить VachaCast '+version+'? Эфир будет перезапущен, запас HLS накопится заново. Музыка и сайт сохранятся.'))return;
   actionError='';applyBusy=true;render();
   try{
     const result=await request('/admin/api/updates/apply',{method:'POST',signal:AbortSignal.timeout(8000),headers:{'content-type':'application/json'},body:JSON.stringify({version})});
     if(!result?.accepted)throw Error('Не удалось передать запрос на обновление.');
     pending={version,before:state.last_checked};storage.set('vachacast-update-pending',JSON.stringify(pending));
   }catch(error){actionError=error.message;render();}
   finally{applyBusy=false;render();void refresh();}
 }
 button.addEventListener('click',()=>void apply());install?.addEventListener('click',()=>void apply());
 check?.addEventListener('click',async()=>{
   if(check.disabled)return;
   actionError='';checkAfter=state.last_checked;checkStarted=performance.now();render();
   try{await request('/admin/api/updates/check',{method:'POST',signal:AbortSignal.timeout(8000)});}
   catch(error){checkAfter=null;actionError=error.message;render();}
   void refresh();
 });
 document.addEventListener('visibilitychange',()=>{if(!document.hidden){render();void refresh();}});
 document.addEventListener('vachacast-session',()=>{disposed=false;void refresh();});
 document.addEventListener('vachacast-session-restored',()=>{disposed=false;void refresh();});
 window.addEventListener('pagehide',()=>{disposed=true;clearTimeout(timer);clearTimeout(toastTimer);controller?.abort();if(toast.open)toast.close();});
 setInterval(()=>{if(!disposed&&!document.hidden)render();},1000);
 shell.getSession().then(()=>refresh()).catch(()=>{});
})();
