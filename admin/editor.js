'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const id = location.pathname.match(/^\/admin\/tracks\/([a-f0-9]{64})$/)?.[1];
  const base = '/admin/api/tracks/' + id;
  let csrf = '', revision = '', saving = false, dirty = false;
  function failure(message) { $('editor-error').textContent = message; $('editor-error').hidden = false; }
  async function request(url, options = {}) {
    let response;
    try { response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', ...options}); }
    catch { throw new Error('Соединение прервано. Проверьте сохранённые данные перед повторной отправкой.'); }
    const value = response.status === 204 ? {} : await response.json().catch(() => ({}));
    if (response.status === 401) throw new Error('Сессия завершилась. Вернитесь в библиотеку и войдите снова.');
    if (!response.ok) throw new Error(value.message || 'Не удалось выполнить действие. Проверьте трек перед повтором.');
    return value;
  }
  let poll, reportRevision, lastValue, refreshSnapshot;
  const reportFields = Array.from(document.querySelectorAll('[data-report-field]'));
  function snapshot(value) {
    return JSON.stringify([value.track.artist,value.track.title,value.track.album,value.track.art,value.report]);
  }
  function inform(value){
    clearTimeout(poll);
    const t=value.track, q=value.recognition;
    const missing=[['artist','исполнитель'],['title','название'],['album','альбом']].filter(([k])=>!t[k]?.trim()||t[k]==='Без названия').map(([,label])=>label);
    if(t.art==='/covers/fallback.svg')missing.push('обложка');
    const el=$('recognition-info');
    el.hidden=!missing.length;

    const hint='Не заполнено: '+missing.join(', ')+'. Можно дополнить вручную.';
    el.textContent=!q?.pending?hint:['pending','required'].includes(q.link)?'Подтвердите подключение в настройках автозаполнения. '+hint:q.waiting?'Сервис определения треков сейчас недоступен. Файл сохранён. Когда связь восстановится, найденные данные добавятся автоматически. '+hint:'Идёт распознавание. '+hint;
    if(q?.pending){
      clearTimeout(poll);
      poll=setTimeout(async()=>{
        if(dirty||saving||document.hidden){inform(value);return;}
        const previous=revision;
        try{
          const next=await request(base);
          if(!dirty&&!saving&&previous===revision)apply(next);
          else if(lastValue)inform(lastValue);
        }catch{inform(value);}
      },q.waiting?12000:3000);
    }
  }
  const kind=$('record-kind'), audio=$('editor-audio'), cues=$('cue-list');
  const clock=seconds=>Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
  let duration=0, searchTimer, searchVersion=0;
  function changed(){
    dirty=true;
    $('metadata-status').textContent='';
    summary();
  }
  function summary(){
    const n=cues.children.length;
    $('cue-summary').textContent=n?'Музыкальных фрагментов в записи — '+n+'. Сохраните данные после разметки.':'Список пуст. Запись без музыки не попадёт в отчёт.';
  }
  function layout(){
    const music=kind.value==='music', ad=kind.value==='ad';
    $('programme').hidden=music;
    $('music-fields').hidden=!music;
    $('audio-home').hidden=!music;
    $(music?'audio-home':'audio-slot').append(audio);
    $('music-heading').textContent=ad?'Музыка в ролике':'Музыка в выпуске';
    $('cue-info').textContent=(ad?'Для рекламы формируется отдельный Excel. ':'В основной отчёт попадёт только музыка из списка. ')+'Для целой песни достаточно длительности. Для отрывка поставьте плеер на начало и конец и нажмите соответствующие кнопки.';
    summary();
  }
  function seconds(value){
    const parts=value.trim().split(':');
    if(!/^\d{1,4}(:[0-5]\d){0,2}$/.test(value.trim()))return NaN;
    return parts.reduce((sum,n)=>sum*60+Number(n),0);
  }
  function addCue(fields=[],length=0,start=null){
    const box=document.createElement('details');
    const card=document.createElement('div');
    card.className='border rounded position-relative p-3 mb-3';
    card.append(box);
    box.innerHTML=`<summary class="fw-semibold pe-4"></summary>
      <div class="row g-2 mt-1">
        <label class="col-6">Начало<input class="form-control start" placeholder="мм:сс"></label>
        <label class="col-6">Конец<input class="form-control end" placeholder="мм:сс"></label>
        <div class="col-6"><button type="button" class="btn btn-sm btn-outline-primary begin">Начало здесь</button></div>
        <div class="col-6"><button type="button" class="btn btn-sm btn-outline-primary finish">Конец здесь</button></div>
      </div>
      <label class="my-2 w-100">Длительность звучания<input class="form-control length" placeholder="мм:сс или секунды"></label>
      <p class="small text-danger warning" role="status"></p>
      <div class="fields"></div>
`;
    const el=sel=>box.querySelector(sel);
    const remove=document.createElement('button');
    remove.type='button';
    remove.className='btn-close position-absolute top-0 end-0 m-3';
    remove.setAttribute('aria-label','Удалить фрагмент');
    remove.onclick=()=>{card.remove();changed();};
    card.append(remove);
    const inputs=['Название произведения','Название фонограммы','Автор музыки','Автор текста','Жанр','Исполнитель','Изготовитель фонограммы'].map((name,i)=>{
      const label=document.createElement('label'),input=document.createElement('input');
      label.className='w-100 mb-2';
      label.textContent=name;
      input.className='form-control';
      input.maxLength=240;
      input.value=fields[i]||'';
      label.append(input);
      if(i!==4)el('.fields').append(label);
      else input.value='ПЕСНЯ';
      return input;
    });
    const first=el('.start'),last=el('.end'),len=el('.length');
    len.value=length?clock(length):'';
    if(start!==null){first.value=clock(start);last.value=clock(start+length);}
    function update(){
      el('summary').textContent=([inputs[5].value,inputs[1].value||inputs[0].value].filter(Boolean).join(' — ')||'Новая композиция')+' · '+(len.value||'укажите время');
    }
    function range(){
      const diff=seconds(last.value)-seconds(first.value);
      len.value=diff>0?clock(diff):'';
      update();
    }
    for(const [button,input] of [['.begin',first],['.finish',last]]){
      el(button).onclick=()=>{input.value=clock(Math.round(audio.currentTime));range();changed();};
      input.inputMode='numeric';
      input.oninput=event=>{
        if (!event.inputType?.startsWith('delete') && /^\d{2,4}$/.test(input.value)) {
          input.value=input.value.slice(0,2)+':'+input.value.slice(2);
        }
        range();
      };
    }
    len.oninput=()=>{first.value='';last.value='';};
    box.oninput=update;
    card.readCue=()=>{
      const values=inputs.map(i=>i.value.trim());
      const from=first.value?seconds(first.value):null;
      const count=seconds(len.value);
      const invalid=!(count>0 && (from??0)+count<=duration) || (first.value||last.value) && (from===null || seconds(last.value)!==from+count);
      const warning=el('.warning');
      warning.textContent=invalid?'Проверьте время в пределах записи до '+clock(duration)+'.':!values[0]&&!values[1]?'Укажите название произведения или фонограммы.':'';
      if(warning.textContent){box.open=true;warning.scrollIntoView({block:'center'});throw Error(warning.textContent);}
      return {fields:values,start:from,seconds:count};
    };
    update();cues.append(card);summary();
    return box;
  }
  function programme(){
    if(kind.value==='music')return null;
    return {kind:kind.value,cues:Array.from(cues.children,b=>b.readCue())};
  }
  kind.onchange=()=>{layout();changed();};
  $('cue-manual').onclick=()=>{const box=addCue();box.open=true;box.querySelector('.fields input').focus();changed();};
  const search=$('cue-search'),results=$('cue-results');
  search.oninput=()=>{
    clearTimeout(searchTimer);
    const version=++searchVersion;
    results.replaceChildren();
    if(!search.value.trim())return;
    searchTimer=setTimeout(async()=>{
      try{
        const data=await request('/admin/api/library?playlist=all&page=0&search='+encodeURIComponent(search.value.trim()));
        if(version!==searchVersion)return;
        for(const t of data.items.filter(t=>t.id!==id)){
          const button=document.createElement('button');
          button.type='button';button.className='list-group-item list-group-item-action';
          button.textContent=t.artist+' — '+t.title+' · '+clock(Math.round(t.duration));
          button.onclick=async()=>{
            button.disabled=true;
            try{
              const detail=await request('/admin/api/tracks/'+t.id);
              if(version!==searchVersion||saving)return;
              const f=detail.report;
              if(!f||f.programme)throw Error('Выберите музыкальный трек.');
              const box=addCue([f.work,f.recording||t.title,f.composer,f.lyricist,f.genre,t.artist,f.producer],Math.round(t.duration));
              box.open=true;
              search.value='';results.replaceChildren();searchVersion++;changed();
              box.scrollIntoView({block:'start'});
            }catch(e){button.disabled=false;failure(e.message);}
          };
          results.append(button);
        }
        if(!results.children.length)results.textContent='Совпадений нет. Добавьте вручную.';
      }catch(e){if(version===searchVersion)results.textContent=e.message;}
    },300);
  };
  search.onkeydown=e=>{if(e.key==='Enter')e.preventDefault();};
  function apply(value, metadata = true) {
    if ('report' in value) {
      $('report-editor').hidden = !value.report;
      $('label-name').textContent=value.report?.label || '';
      $('label-hint').hidden=!value.report?.label;
      if(metadata){
        duration=Math.ceil(value.track.duration);
        const info=value.report?.programme;
        kind.value=info?.kind||'music';
        cues.replaceChildren();
        for(const cue of info?.cues||[])addCue(cue.fields,cue.seconds,cue.start);
        layout();
      }
      reportRevision = value.report_revision;
      if(metadata) for(const field of reportFields) field.value=value.report?.[field.dataset.reportField] ?? '';
      syncLabel();
    }
    if(value.recognition){
      lastValue=value;
      kind.hidden=!value.recognition.rao;
      document.querySelector('label[for="record-kind"]').hidden=kind.hidden;
      $('refresh-metadata').hidden=!value.recognition.automatic;
      if(value.recognition.automatic && !value.recognition.remaining)
        $('refresh-status').textContent='Автопоиск приостановлен. Запросите доступ в настройках.';
      inform(value);
      if(refreshSnapshot!==undefined){
        if(!value.report){
          $('refresh-status').textContent='Автозаполнение выключено.';
          refreshSnapshot=undefined;
        }else if(!value.recognition.pending){
          $('refresh-status').textContent=snapshot(value)===refreshSnapshot?'Новых данных не найдено.':'Метаданные обновлены.';
          refreshSnapshot=undefined;
        }else if(['pending','required'].includes(value.recognition.link)){
          $('refresh-status').textContent='Подтвердите подключение в настройках автозаполнения.';
        }else if(value.recognition.waiting){
          $('refresh-status').textContent='Сервис временно недоступен. Поиск повторится автоматически.';
        }
      }
    }
    revision = value.revision;
    if ('source_filename' in value) $('source-filename').textContent = value.source_filename || 'Имя исходного файла не сохранено';
    if (metadata) {
      $('edit-artist').value = value.track.artist; $('edit-title').value = value.track.title; $('edit-album').value = value.track.album;
      dirty = false;
    }
    $('edit-cover').src = /^\/covers\/[a-f0-9]{64}\.webp$/.test(value.track.art) ? value.track.art : '/covers/fallback.svg';
    $('refresh-metadata').disabled=saving || !lastValue?.recognition?.remaining || !!lastValue?.recognition?.pending;
    $('remove-cover').disabled = value.track.art === '/covers/fallback.svg';
  }
  function busy(value) {
    saving = value;
    $('cover-dropzone').setAttribute('aria-busy', String(value));
    $('cover-dropzone').classList.remove('is-dragging');
    $('cover-ready').textContent = value ? 'Дождитесь сохранения' : 'Сохранится автоматически';
    for (const form of [$('metadata-form'), $('cover-form')]) for (const input of form.elements) input.disabled = value;
    $('refresh-metadata').disabled=value || !lastValue?.recognition?.remaining || !!lastValue?.recognition?.pending;
  }
  async function action(callback, status) {
    if (saving) return;
    busy(true); $('editor-error').hidden = true; $(status).textContent = '';
    try { await callback(); }
    catch (error) { $(status).textContent = ''; failure(error.message); }
    finally { busy(false); $('remove-cover').disabled = $('edit-cover').getAttribute('src') === '/covers/fallback.svg'; }
  }
  $('metadata-form').addEventListener('input', () => { dirty = true; $('metadata-status').textContent = ''; });
  $('use-label').addEventListener('click',()=>{
    const field=$('report-producer');
    if($('label-hint').hidden || field.value.trim()) return;
    field.value=$('label-name').textContent;
    field.dispatchEvent(new Event('input',{bubbles:true}));
  });
  function syncLabel(){ $('use-label').hidden=!!$('report-producer').value.trim(); }
  $('report-producer').addEventListener('input',syncLabel);
  for (const id of ['edit-artist','edit-title','edit-album']) $(id).addEventListener('input',()=>{ $('label-hint').hidden=true; });
  $('refresh-metadata').addEventListener('click',()=>{
    void action(async()=>{
      await request(base+'/metadata',{method:'POST',headers:{'content-type':'application/json','x-vachacast-csrf':csrf},body:JSON.stringify({revision})});
      refreshSnapshot=snapshot(lastValue);
      $('refresh-status').textContent='Обновляем метаданные…';
      apply(await request(base));
    },'refresh-status');
  });
  $('metadata-form').addEventListener('submit', event => {
    event.preventDefault();
    void action(async () => {
      const value = await request(base, {method: 'POST', headers: {'content-type': 'application/json', 'x-vachacast-csrf': csrf},
        body: JSON.stringify({revision, artist: $('edit-artist').value, title: $('edit-title').value, album: $('edit-album').value, ...($('report-editor').hidden ? {} : {report:{...Object.fromEntries(reportFields.map(f=>[f.dataset.reportField,f.value])),programme:programme()},report_revision:reportRevision})})});
      apply(value); $('metadata-status').textContent = 'Данные сохранены.';
    }, 'metadata-status');
  });
  async function saveCover(file) {
    if (saving || !file) return;
    if (!file.size || file.size > 8 * 1024 * 1024 || !/\.(jpe?g|png|webp)$/i.test(file.name)) {
      failure('Выберите JPEG, PNG или WebP размером до 8 МиБ.'); return;
    }
    await action(async () => {
      $('cover-status').textContent = 'Загружаем и обрезаем обложку…';
      const value = await request(base + '/cover', {method: 'POST', headers: {'content-type': 'application/octet-stream', 'x-vachacast-csrf': csrf, 'x-vachacast-revision': revision}, body: file});
      apply(value, false); $('cover-status').textContent = 'Обложка сохранена.';
    }, 'cover-status');
  }
  $('cover-form').addEventListener('submit', event => event.preventDefault());
  $('cover-dropzone').addEventListener('click', () => { if (!saving) $('cover-file').click(); });
  $('cover-file').addEventListener('change', () => {
    const file = $('cover-file').files[0]; $('cover-file').value = ''; void saveCover(file);
  });
  const isFileDrag = event => Array.from(event.dataTransfer?.types || []).includes('Files');
  let dragDepth = 0;
  $('cover-dropzone').addEventListener('dragenter', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault(); dragDepth++;
    if (!saving) $('cover-dropzone').classList.add('is-dragging');
  });
  $('cover-dropzone').addEventListener('dragover', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault(); event.dataTransfer.dropEffect = saving ? 'none' : 'copy';
  });
  $('cover-dropzone').addEventListener('dragleave', event => {
    if (!isFileDrag(event)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) $('cover-dropzone').classList.remove('is-dragging');
  });
  $('cover-dropzone').addEventListener('drop', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    if (saving) return;
    const files = Array.from(event.dataTransfer.files);
    if (files.length !== 1) { failure('Перетащите одну обложку.'); return; }
    void saveCover(files[0]);
  });
  for (const name of ['dragover', 'drop']) window.addEventListener(name, event => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    if (name === 'drop') { dragDepth = 0; $('cover-dropzone').classList.remove('is-dragging'); }
  });
  $('remove-cover').addEventListener('click', () => {
    void action(async () => {
      const value = await request(base + '/cover/remove', {method: 'POST', headers: {'content-type': 'application/json', 'x-vachacast-csrf': csrf}, body: JSON.stringify({revision})});
      apply(value, false); $('cover-status').textContent = 'Обложка убрана.';
    }, 'cover-status');
  });
  window.addEventListener('beforeunload', event => { if (dirty || saving) { event.preventDefault(); event.returnValue = ''; } });
  document.addEventListener('vachacast-session-restored',event=>{csrf=event.detail.csrf;});
  (async () => {
    try {
      if (!id) throw new Error('Неверный адрес трека.');
      const session = await window.VachaCastShell.getSession(); csrf = session.csrf;
      apply(await request(base)); $('editor-audio').src = base + '/audio';
      $('editor-workspace').hidden = false;
    } catch (error) { failure(error.message); }
    finally { $('editor-loading').hidden = true; }
  })();
})();
