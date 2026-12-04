/* Authenticated update controls; installation itself is performed by the host agent. */
'use strict';
(()=>{
 const shell=window.VachaCastShell,actions=document.getElementById('header-session-actions');
 if(!shell||!actions)return;
 const button=document.createElement('button');button.type='button';button.hidden=true;
 button.id='engine-update';button.textContent='Доступно обновление';
 const note=document.createElement('span');note.className='small text-secondary';note.hidden=true;note.setAttribute('role','status');
 actions.prepend(button);actions.append(note);
 let timer=0,controller=null,busy=false,target=null,installing=false,disposed=false,lastChecked=null,requestedAfter=null;
 const stages={checking:'Проверяем обновления…',downloading:'Загружаем обновление…',building:'Готовим обновление…',backup:'Сохраняем базу…',installing:'Перезапускаем движок…',verifying:'Проверяем запуск…'};
 async function request(path,options={}){
   const session=await shell.getSession();
   const response=await fetch(path,{credentials:'same-origin',cache:'no-store',signal:controller?.signal,...options,
     headers:{'x-vachacast-csrf':session.csrf,...options.headers}});
   if(response.status===401){
     if(installing){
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
     if(installing&&data.last_checked!==requestedAfter&&['complete','rolled_back','failed'].includes(data.stage))installing=false;
     lastChecked=data.last_checked;target=data.available_version;
     button.hidden=!data.enabled||(!target&&!stages[data.stage]);button.disabled=!!stages[data.stage];
     button.textContent=stages[data.stage]||(target?'Доступно обновление '+target:'Обновление');
     button.title='Обновление перезапустит эфир. HLS заново накопит около 10 минут запаса.';
     note.hidden=!data.enabled||!['complete','rolled_back','failed'].includes(data.stage);
     note.textContent=data.message||'';
   }catch(error){if(installing){note.hidden=false;note.textContent='Движок перезапускается. Ожидаем подключения…';}}
   finally{clearTimeout(timeout);controller=null;busy=false;if(!disposed)timer=setTimeout(refresh,installing?3000:60000);}
 }
 button.addEventListener('click',async()=>{
   if(!target||installing)return;
   if(!confirm('Установить VachaCast '+target+'? Эфир будет перезапущен, запас HLS накопится заново (около 10 минут). Музыка и сайт сохранятся.'))return;
   button.disabled=true;requestedAfter=lastChecked;
   try{await request('/admin/api/updates/apply',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({version:target})});installing=true;note.hidden=false;note.textContent='Запрос принят. Готовим обновление…';}
   catch(error){note.hidden=false;note.textContent=error.message;button.disabled=false;}
   void refresh();
 });
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)void refresh();});
 document.addEventListener('vachacast-session',()=>{disposed=false;void refresh();});
 document.addEventListener('vachacast-session-restored',()=>{disposed=false;void refresh();});
 window.addEventListener('pagehide',()=>{disposed=true;clearTimeout(timer);controller?.abort();});
 shell.getSession().then(()=>refresh()).catch(()=>{});
})();
