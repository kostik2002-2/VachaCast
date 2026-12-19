'use strict';
(() => {
  const $=id=>document.getElementById(id), isSettings=document.body.dataset.page==='settings';
  let csrf='',revision=0,dirty=false,changing=false,transitionRevision=0,transitionDirty=false,playbackRevision=0,playbackDirty=false;
  function message(id,text,error=false){const el=$(id);el.textContent=text;el.classList.toggle('text-danger',error);el.classList.toggle('text-success',!error);}
  function relogin(){location.replace(window.VachaCastShell.loginUrl());}
  async function request(path,options={}) {
    const response=await fetch(path,{cache:'no-store',credentials:'same-origin',...options});
    if(response.status===401){relogin();throw new Error('Войдите в админку');}
    if(!response.ok){const value=await response.json().catch(()=>({}));throw new Error(value.message||'Не удалось выполнить запрос. Повторите попытку.');}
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
    $('transition-smart').disabled = !processing;
    $('transition-seconds').disabled = !processing || smart;
    $('transition-mode').textContent = !processing ? 'Без обработки и наложения. Настройки переходов сохранены.' : smart ? 'Наложение около 0,65 секунды, при тихом затухании — до 3 секунд. На коротких треках сокращается.' : 'Длительность задаётся вручную.';
  }
  async function transitions(){
    try{const value=await(await request('/admin/api/transitions')).json();transitionRevision=value.settings.revision;
      if (!transitionDirty) {
        $('transition-seconds').value = String(value.settings.seconds);
        $('transition-smart').checked = !!value.settings.smart;
        $('sound-processing').checked = value.settings.processing;
      }
      $('sound-processing').disabled = false;
      $('transition-smart').disabled = false;
      showTransition();
      $('transition-save').disabled = false;
    }catch(error){message('transition-status',error.message,true);}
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
  async function boot(fresh=false){
    try{
      const session=await window.VachaCastShell.getSession();csrf=session.csrf;
      if(isSettings){
        const value=!fresh && window.VachaCastShell.identity ? {settings:window.VachaCastShell.identity} : await(await request('/admin/api/settings')).json();revision=value.settings.revision;
        $('station-name').value=value.settings.name;$('station-description').value=value.settings.description;
        document.dispatchEvent(new CustomEvent('vachacast-identity',{detail:value.settings}));
        void storage();void transitions();void playback();streamLinks();void listenerStatistics();
      }else{
        const value=window.VachaCastShell.about || await(await request('/admin/api/about')).json();$('about-version').textContent=value.version+' · экспериментальная версия';
        $('about-author').textContent=value.author;$('about-license').textContent=value.license;
      }
      $('page-boot').hidden=true;$('page-workspace').hidden=false;$('header-session-actions').hidden=false;
    }catch(error){$('page-boot').hidden=true;$('page-error').textContent=error.message;$('page-error').hidden=false;}
  }
  if(isSettings){
    setInterval(()=>void listenerStatistics(),30000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)void listenerStatistics();});
    for(const kind of ['mp3','hls'])$('stream-'+kind+'-copy').addEventListener('click',()=>void copyStream(kind));
    $('playback-mode').addEventListener('change',()=>{playbackDirty=true;playbackHint();message('playback-status','');});
    $('playback-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('playback-save').disabled)return;$('playback-save').disabled=true;message('playback-status','Сохраняем…');
      try{const value=await(await request('/admin/api/playback',{method:'POST',headers:headers(),body:JSON.stringify({mode:$('playback-mode').value,revision:playbackRevision})})).json();playbackRevision=value.settings.revision;playbackDirty=false;message('playback-status',value.message);}
      catch(error){message('playback-status',error.message,true);}finally{$('playback-save').disabled=false;}
    });
    $('sound-processing').addEventListener('change',()=>{transitionDirty=true;showTransition();message('transition-status','');});
    $('transition-smart').addEventListener('change', () => {
      transitionDirty = true;
      showTransition();
      message('transition-status', '');
    });
    $('transition-seconds').addEventListener('change',()=>{transitionDirty=true;message('transition-status','');});
    $('transitions-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('transition-save').disabled)return;$('transition-save').disabled=true;
      $('sound-processing').disabled = true;
      $('transition-smart').disabled = true;
      $('transition-seconds').disabled = true;
      message('transition-status','Сохраняем…');
      try{const value=await(await request('/admin/api/transitions',{method:'POST',headers:headers(),body:JSON.stringify({processing:$('sound-processing').checked,smart:$('transition-smart').checked,seconds:Number($('transition-seconds').value),revision:transitionRevision})})).json();
        transitionRevision=value.settings.revision;transitionDirty=false;message('transition-status','Настройка сохранена. Применится со следующей песни.');
        showTransition();
      }catch(error){message('transition-status',error.message,true);}finally{$('transition-save').disabled=false;$('sound-processing').disabled=false;showTransition();}
    });
    $('radio-form').addEventListener('input',()=>{dirty=true;message('radio-status','');});
    $('radio-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('radio-save').disabled)return;$('radio-save').disabled=true;message('radio-status','Сохраняем…');
      try{const value=await(await request('/admin/api/settings',{method:'POST',headers:headers(),body:JSON.stringify({name:$('station-name').value,description:$('station-description').value,revision})})).json();revision=value.settings.revision;dirty=false;
        $('station-name').value=value.settings.name;$('station-description').value=value.settings.description;
        document.dispatchEvent(new CustomEvent('vachacast-identity',{detail:value.settings}));message('radio-status','Настройки сохранены.');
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
    $('backup-download').addEventListener('click',async()=>{
      $('backup-download').disabled=true;message('backup-status','Создаём резервную копию…');
      try{const response=await request('/admin/api/backup',{method:'POST',headers:headers()});const blob=await response.blob();const url=URL.createObjectURL(blob);
        const a=document.createElement('a');a.href=url;a.download='VachaCast-backup-'+new Date().toISOString().replace(/[:.]/g,'-')+'.sqlite3';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);message('backup-status','Копия подготовлена и передана браузеру для скачивания.');
      }catch(error){message('backup-status',error.message,true);}finally{$('backup-download').disabled=false;}
    });
    window.addEventListener('beforeunload',event=>{if(dirty||transitionDirty||playbackDirty){event.preventDefault();event.returnValue='';}});
  }
  document.addEventListener('vachacast-session-restored',event=>{csrf=event.detail.csrf;if(!dirty&&!transitionDirty&&!playbackDirty)void boot(true);});
  void boot();
})();
