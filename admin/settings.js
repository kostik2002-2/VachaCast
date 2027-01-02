'use strict';
(() => {
  const $=id=>document.getElementById(id), isSettings=document.body.dataset.page==='settings';
  let csrf='',revision=0,dirty=false,changing=false,transitionRevision=0,transitionDirty=false,playbackRevision=0,playbackDirty=false;
  function message(id,text,error=false){const el=$(id);el.textContent=text;el.classList.toggle('text-danger',error);el.classList.toggle('text-success',!error);}
  let transitionLoaded=false,transitionSaving=false,transitionChanges=0,transitionSaved=null,transitionNoticeTimer;
  function transitionValue(){return {processing:$('sound-processing').checked,smart:$('transition-smart').checked,seconds:Number($('transition-seconds').value)};}
  const sameTransition=(a,b)=>a&&b&&a.processing===b.processing&&a.smart===b.smart&&a.seconds===b.seconds;
  function transitionNotice(text,error=false,expire=false){
    clearTimeout(transitionNoticeTimer);message('transition-status',text,error);
    if(expire)transitionNoticeTimer=setTimeout(()=>message('transition-status',''),3000);
  }
  function applyTransition(settings){
    transitionRevision=settings.revision;transitionSaved={processing:settings.processing,smart:settings.smart,seconds:settings.seconds};
    $('sound-processing').checked=settings.processing;$('transition-smart').checked=settings.smart;$('transition-seconds').value=String(settings.seconds);
    transitionLoaded=true;showTransition();
  }
  async function transitionRequest(options={}){
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
    try{return await(await request('/admin/api/transitions',{...options,signal:controller.signal})).json();}
    finally{clearTimeout(timeout);}
  }
  async function saveTransitions(){
    if(!transitionLoaded||transitionSaving)return;
    const sent=transitionValue(),cycle=transitionChanges;
    if(sameTransition(sent,transitionSaved)){transitionDirty=false;transitionNotice('Настройки сохранены',false,true);return;}
    transitionSaving=true;$('transitions-form').setAttribute('aria-busy','true');transitionNotice('Сохраняем…');
    let success=false;
    try{
      const value=await transitionRequest({method:'POST',headers:headers(),body:JSON.stringify({...sent,revision:transitionRevision})});
      transitionRevision=value.settings.revision;transitionSaved={processing:value.settings.processing,smart:value.settings.smart,seconds:value.settings.seconds};
      transitionDirty=!sameTransition(transitionValue(),transitionSaved);
      if(cycle===transitionChanges||!transitionDirty){applyTransition(value.settings);transitionDirty=false;transitionNotice('Настройки сохранены',false,true);}
      success=true;
    }catch(error){
      // A rejected revision is never retried over another tab's changes. Confirm
      // the actual server state before presenting the controls as saved.
      transitionChanges++;
      try{
        const value=await transitionRequest(),wanted=transitionValue();applyTransition(value.settings);transitionDirty=false;
        if(error.status!==409&&sameTransition(wanted,transitionSaved))transitionNotice('Настройки сохранены',false,true);
        else transitionNotice(error.status===409?'Настройки изменены в другой вкладке. Показаны актуальные значения.':'Не удалось сохранить изменение. Показаны настройки сервера.',true);
      }catch{
        transitionLoaded=false;transitionDirty=true;showTransition();
        transitionNotice('Не удалось подтвердить сохранение. Проверьте соединение и обновите страницу.',true);
      }
    }finally{
      transitionSaving=false;$('transitions-form').removeAttribute('aria-busy');
      if(success&&transitionDirty)void saveTransitions();
    }
  }
  function relogin(){location.replace(window.VachaCastShell.loginUrl());}
  async function request(path,options={}) {
    const response=await fetch(path,{cache:'no-store',credentials:'same-origin',...options});
    if(response.status===401){relogin();throw new Error('Войдите в админку');}
    if(!response.ok){const value=await response.json().catch(()=>({}));const error=new Error(value.message||'Не удалось выполнить запрос. Повторите попытку.');error.status=response.status;throw error;}
    return response;
  }
  const headers=()=>({'content-type':'application/json','x-vachacast-csrf':csrf});
  const bytes=value=>new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(value/1024/1024)+' МиБ';
  let listenerStatsBusy=false;
  async function listenerStatistics(){
    if(listenerStatsBusy||document.hidden)return;listenerStatsBusy=true;
    try{const value=await(await request('/admin/api/listener-statistics')).json();
      const number=new Intl.NumberFormat('ru-RU');for(const key of ['current','today','week','month','year'])$('listeners-'+key).textContent=number.format(value[key]);
      $('listeners-status').textContent=value.capacity_limited?'Достигнут предел учёта. Данные могут быть неполными.':'Обновлено '+new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'}).format(new Date(value.as_of*1000));
      $('listeners-status').classList.toggle('text-danger',value.capacity_limited);
      $('listeners-since').textContent='Учёт с '+new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',year:'numeric',timeZone:'Europe/Moscow'}).format(new Date(value.started_at*1000))+'. Более ранних данных нет.';
    }catch(error){$('listeners-status').textContent=error.message;$('listeners-status').classList.add('text-danger');}
    finally{listenerStatsBusy=false;}
  }
  async function storage(){
    try{const value=await(await request('/admin/api/storage')).json();
      for(const key of ['library','covers','trash','database'])$('storage-'+key).textContent=bytes(value[key+'_bytes']);
      $('storage-tracks').textContent=value.media.tracks;
    }catch(error){$('storage-error').textContent=error.message;}
  }
  function showTransition() {
    const processing = $('sound-processing').checked, smart = $('transition-smart').checked;
    $('sound-processing').disabled = !transitionLoaded;
    $('transition-smart').disabled = !transitionLoaded || !processing;
    $('transition-seconds').disabled = !transitionLoaded || !processing || smart;
    $('transition-mode').textContent = !processing ? 'Без обработки и наложения. Настройки переходов сохранены.' : smart ? 'Наложение около 0,65 секунды, при тихом затухании — до 3 секунд. На коротких треках сокращается.' : 'Длительность задаётся вручную.';
  }
  function renderLink(state,enabled=true){
    $('recognize-link').hidden=!enabled||!['pending','required'].includes(state);
    $('recognize-connect').textContent=state==='pending'?'Проверить подключение':'Подтвердить подключение';
    $('recognize-connect').dataset.action=state==='pending'?'status':'start';
  }
  if(isSettings)$('recognize-connect').onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try{
      const data=await(await request('/admin/api/autofill/link',{method:'POST',headers:headers(),body:JSON.stringify(button.dataset.action)})).json();
      renderLink(data.link);
      const a=$('recognize-url');
      if(data.url){a.href=data.url;a.hidden=false;}
      if(data.link!=='pending')a.hidden=true;
      message('fill-status',data.link==='approved'?'Подключение подтверждено.':data.link==='pending'?'Подтвердите доступ по ссылке и нажмите «Проверить подключение».':'Запросите новую ссылку.');
    }catch{message('fill-status','Повторите попытку позже.',true);}
    finally{button.disabled=false;}
  };
  let reportLoading;
  async function loadReports(){
    if($('rao-panel'))return;
    if(!reportLoading)reportLoading=new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.src='/admin/api/rao/panel.js';
      script.onload=()=>{
        try{
          const view=document.createElement('template');
          view.innerHTML=window.VachaCastReportsMarkup;
          $('rao-mount').replaceChildren(view.content);
          window.VachaCastReports({$,request,csrf});
          $('rao-panel').hidden=false;
          resolve();
        }catch(error){reject(error);}
      };
      script.onerror=reject;
      document.head.append(script);
    }).finally(()=>{reportLoading=null;});
    return reportLoading;
  }
  let lastSearchMode, modeNoticeTimer;
  function showSearchMode(value) {
    const indicator=$('fill-mode'), notice=$('fill-mode-notice');
    const mode=value.enabled ? value.search_mode : null;
    indicator.hidden=!mode;
    if (!mode) {
      lastSearchMode=undefined;
      notice.hidden=true;
      return;
    }
    indicator.textContent=mode==='basic'?'Базовый поиск':'Расширенный поиск';
    indicator.className='small mb-1 '+(mode==='basic'?'text-warning-emphasis':'text-success');
    if (lastSearchMode && lastSearchMode!==mode) {
      notice.textContent=mode==='basic'?'Расширенный поиск временно недоступен. Используется базовый поиск метаданных.':'Расширенный поиск метаданных снова доступен.';
      notice.hidden=false;
      clearTimeout(modeNoticeTimer);
      modeNoticeTimer=setTimeout(()=>{notice.hidden=true;},5000);
    }
    lastSearchMode=mode;
  }
  let fillPending=false,fillTimer;
  async function renderAccess(value) {
    const active=value.remaining>0, pending=value.grant==='pending' && !!value.code;
    const button=$('fill-install'), bot=$('fill-bot');
    button.hidden=active||pending;
    button.textContent=value.installed?'Запросить распознавания':'Подключить через Telegram';
    bot.hidden=!pending;
    if(pending)bot.href='https://t.me/VachaCastBot?start='+encodeURIComponent(value.code);
    else bot.removeAttribute('href');
    $('fill-balance').textContent=active?'Осталось распознаваний: '+value.remaining:
      pending?'Откройте бота, нажмите «Запустить» и укажите название станции. После одобрения поиск подключится автоматически. Ссылка действует сутки.':
      value.grant==='denied'?'Заявка отклонена.':value.installed?'Автопоиск приостановлен. Запросите новый лимит в Telegram.':'Доступ выдаётся по заявке. Расходуется одно распознавание за успешный поиск.';
    $('fill-control').hidden=!active;
    $('fill-enabled').checked=active&&value.enabled;
    renderLink(value.link,active&&value.enabled);
    showSearchMode({...value,enabled:active&&value.enabled});
    $('rao-install').hidden=!!value.rao_installed;
    $('rao-control').hidden=!value.rao_installed;
    $('rao-enabled').checked=!!value.rao;
    $('rao-off').hidden=!value.rao_installed||value.rao;
    $('rao-mount').hidden=!value.rao;
    if(value.rao) await loadReports();
    else if($('rao-panel')){
      $('rao-panel').open=false;
      $('rao-dialog').close();
    }
  }
  async function autofill(action){
    if(fillPending)return;
    fillPending=true;
    const button=$('fill-install'),toggle=$('fill-enabled');
    clearTimeout(fillTimer);
    button.disabled=toggle.disabled=$('rao-install').disabled=$('rao-enabled').disabled=true;
    message('rao-install-status','');
    if(action==='rao')$('rao-install').textContent='Подключаем…';
    if(action==='install')button.textContent='Подключаем…';
    message('fill-status','');
    try{
      const options=action?{method:'POST',headers:headers(),body:JSON.stringify(action)}:{};
      const value=await(await request('/admin/api/autofill',options)).json();
      await renderAccess(value);
      if(action==='rao'){
        $('rao-panel').open=true;
      }else if(action==='raoon'||action==='raooff'){
        message('rao-install-status',action==='raoon'?'Отчётность включена.':'Отчётность выключена.');
      }else if(action && action!=='install'){
        message('fill-status','Настройки сохранены.');
        fillTimer=setTimeout(()=>message('fill-status',''),3000);
      }
    }catch{
      if(action==='enable'||action==='disable')toggle.checked=action==='disable';
      if(action==='raoon'||action==='raooff')$('rao-enabled').checked=action==='raooff';
      message(action?.startsWith('rao')||$('rao-enabled').checked&&!$('rao-panel')?'rao-install-status':'fill-status','Не удалось подтвердить состояние. Повторите попытку.',true);
    }finally{
      $('rao-install').textContent='Подключить';
      $('rao-install').disabled=$('rao-enabled').disabled=false;
      if(button.textContent==='Подключаем…')button.textContent='Подключить через Telegram';
      button.disabled=toggle.disabled=fillPending=false;
    }
  }
  if(isSettings){
    setInterval(async()=>{
      if (!csrf || document.hidden || fillPending || (!$('fill-enabled').checked && $('fill-bot').hidden)) return;
      try {
        const value=await(await request('/admin/api/autofill',{signal:AbortSignal.timeout(6000)})).json();
        if (!fillPending) await renderAccess(value);
      } catch { }
    },5000);
    $('rao-enabled').onchange=e=>autofill(e.target.checked?'raoon':'raooff');
    $('rao-install').onclick=()=>autofill('rao');
    $('fill-install').onclick=()=>autofill('install');
    $('fill-enabled').onchange=e=>autofill(e.target.checked?'enable':'disable');
  }
  async function transitions(){
    const cycle=transitionChanges;
    try{
      const value=await transitionRequest();
      if(cycle!==transitionChanges||transitionSaving||transitionDirty)return;
      applyTransition(value.settings);
    }catch(error){transitionNotice(error.message,true);}
  }
  function streamLinks(){
    for(const [kind,path] of Object.entries({mp3:'/listen/vachacast/radio.mp3',hls:'/radio/hls/live.m3u8'})){
      const url=new URL(path,location.origin).href,link=$('stream-'+kind+'-link');link.href=url;link.textContent=url;
    }
    $('stream-links-scope').textContent=['localhost','127.0.0.1','[::1]'].includes(location.hostname)?'Адрес 127.0.0.1 доступен только на этом компьютере. Для агрегаторов понадобится публичный адрес станции.':'Ссылки используют текущий адрес админки. Для агрегаторов он должен быть доступен из интернета.';
  }
  async function copyStream(kind){
    const button=$('stream-'+kind+'-copy'),link=$('stream-'+kind+'-link');button.disabled=true;
    try{
      if(!navigator.clipboard?.writeText)throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(link.href);message('stream-links-status','Ссылка на '+kind.toUpperCase()+' скопирована.');
    }catch{
      const selection=getSelection(),range=document.createRange();range.selectNodeContents(link);selection?.removeAllRanges();selection?.addRange(range);
      message('stream-links-status','Не удалось скопировать автоматически. Скопируйте выделенную ссылку вручную.',true);
    }finally{button.disabled=false;}
  }
  function playbackHint(){ $('playback-hls-hint').hidden=$('playback-mode').value!=='hls'; }
  async function playback(){
    try{const value=await(await request('/admin/api/playback')).json();playbackRevision=value.settings.revision;
      if(!playbackDirty)$('playback-mode').value=value.settings.mode;
      playbackHint();$('playback-mode').disabled=false;$('playback-save').disabled=false;
    }catch(error){message('playback-status',error.message,true);}
  }
  async function airStatus(){
    if(!csrf || document.hidden)return;
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4500);
    try{
      const data=await(await request('/api/status',{signal:controller.signal})).json();
      window.VachaCastBroadcast.render(data.broadcast,data.is_online);
    }catch{
      $('settings-live-status').disabled=true;
      $('settings-live-status').textContent='Статус недоступен';
    }finally{clearTimeout(timer);}
  }
  async function boot(fresh=false){
    try{
      const session=await window.VachaCastShell.getSession();csrf=session.csrf;
      if(isSettings){
        const value=!fresh && window.VachaCastShell.identity ? {settings:window.VachaCastShell.identity} : await(await request('/admin/api/settings')).json();revision=value.settings.revision;
        $('station-name').value=value.settings.name;$('station-description').value=value.settings.description;
        document.dispatchEvent(new CustomEvent('vachacast-identity',{detail:value.settings}));
        window.VachaCastBroadcast.init(csrf);void airStatus();
        void autofill();void storage();void transitions();void playback();streamLinks();void listenerStatistics();
      }else{
        const value=window.VachaCastShell.about || await(await request('/admin/api/about')).json();$('about-version').textContent=value.version+' · экспериментальная версия';
        $('about-author').textContent=value.author;$('about-license').textContent=value.license;
      }
      $('page-boot').hidden=true;$('page-workspace').hidden=false;$('header-session-actions').hidden=false;
    }catch(error){$('page-boot').hidden=true;$('page-error').textContent=error.message;$('page-error').hidden=false;}
  }
  if(isSettings){
    setInterval(()=>void airStatus(),5000);
    document.addEventListener('visibilitychange',()=>void airStatus());
    setInterval(()=>void listenerStatistics(),30000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)void listenerStatistics();});
    for(const kind of ['mp3','hls'])$('stream-'+kind+'-copy').addEventListener('click',()=>void copyStream(kind));
    $('playback-mode').addEventListener('change',()=>{playbackDirty=true;playbackHint();message('playback-status','');});
    $('playback-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('playback-save').disabled)return;$('playback-save').disabled=true;message('playback-status','Сохраняем…');
      const mode=$('playback-mode').value;
      try{
        const value=await(await request('/admin/api/playback',{method:'POST',headers:headers(),body:JSON.stringify({mode,revision:playbackRevision})})).json();
        playbackRevision=value.settings.revision;
        playbackDirty=$('playback-mode').value!==value.settings.mode;
        message('playback-status',playbackDirty?'Режим изменён ещё раз. Сохраните новый выбор.':value.message,playbackDirty);
      }
      catch(error){message('playback-status',error.message,true);}finally{$('playback-save').disabled=false;}
    });
    for(const id of ['sound-processing','transition-smart','transition-seconds'])$(id).addEventListener('change',()=>{
      if(!transitionLoaded)return;
      transitionChanges++;transitionDirty=true;showTransition();void saveTransitions();
    });
    $('transitions-form').addEventListener('submit',event=>event.preventDefault());
    $('radio-form').addEventListener('input',()=>{dirty=true;message('radio-status','');});
    $('radio-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('radio-save').disabled)return;$('radio-save').disabled=true;message('radio-status','Сохраняем…');
      const name=$('station-name').value,description=$('station-description').value;
      try{
        const value=await(await request('/admin/api/settings',{method:'POST',headers:headers(),body:JSON.stringify({name,description,revision})})).json();
        revision=value.settings.revision;
        dirty=name!==$('station-name').value||description!==$('station-description').value;
        if(!dirty){$('station-name').value=value.settings.name;$('station-description').value=value.settings.description;}
        document.dispatchEvent(new CustomEvent('vachacast-identity',{detail:value.settings}));
        message('radio-status',dirty?'Есть новые изменения. Сохраните их отдельно.':'Настройки сохранены.',dirty);
      }catch(error){message('radio-status',error.message,true);}finally{$('radio-save').disabled=false;}
    });
    $('password-form').addEventListener('submit',async event=>{
      event.preventDefault();if(changing)return;
      if($('new-password').value!==$('confirm-password').value){message('password-status','Пароли не совпадают.',true);return;}
      if(new TextEncoder().encode($('new-password').value).length>256){message('password-status','Пароль должен занимать не более 256 байт.',true);return;}
      changing=true;$('password-save').disabled=true;message('password-status','Меняем пароль…');
      try{await request('/admin/api/password',{method:'POST',headers:headers(),body:JSON.stringify({current_password:$('current-password').value,new_password:$('new-password').value,confirmation:$('confirm-password').value})});
        $('password-form').reset();message('password-status','Пароль изменён. Все сеансы завершены. Войдите снова.');
        setTimeout(()=>location.replace('/admin?password-changed=1&next='+encodeURIComponent('/admin/settings')),2000);
      }catch(error){message('password-status',error.message,true);changing=false;$('password-save').disabled=false;}
    });
    $('station-backup').addEventListener('submit',event=>{
      if(!csrf){event.preventDefault();message('backup-status','Обновите страницу и повторите попытку.',true);return;}
      event.currentTarget.elements.namedItem('csrf').value=csrf;
      message('backup-status','Дождитесь окончания загрузки в браузере. До её завершения оставьте станцию включённой.');
    });
    $('backup-download').addEventListener('click',async()=>{
      $('backup-download').disabled=true;message('backup-status','Создаём резервную копию…');
      try{const response=await request('/admin/api/backup',{method:'POST',headers:headers()});const blob=await response.blob();const url=URL.createObjectURL(blob);
        const a=document.createElement('a');a.href=url;a.download='VachaCast-backup-'+new Date().toISOString().replace(/[:.]/g,'-')+'.sqlite3';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);message('backup-status','Копия подготовлена и передана браузеру для скачивания.');
      }catch(error){message('backup-status',error.message,true);}finally{$('backup-download').disabled=false;}
    });
    window.addEventListener('beforeunload',event=>{if(dirty||transitionDirty||playbackDirty){event.preventDefault();event.returnValue='';}});
  }
  document.addEventListener('vachacast-session-restored',event=>{csrf=event.detail.csrf;if(isSettings)window.VachaCastBroadcast.init(csrf);if(!dirty&&!transitionDirty&&!playbackDirty)void boot(true);});
  void boot();
})();
