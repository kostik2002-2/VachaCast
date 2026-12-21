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
  function apply(value, metadata = true) {
    if ('report' in value) {
      $('report-editor').hidden = !value.report;
      $('label-name').textContent=value.report?.label || '';
      $('label-hint').hidden=!value.report?.label;
      reportRevision = value.report_revision;
      if(metadata) for(const field of reportFields) field.value=value.report?.[field.dataset.reportField] ?? '';
      syncLabel();
    }
    if(value.recognition){
      lastValue=value;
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
    $('refresh-metadata').disabled=saving || !!lastValue?.recognition?.pending;
    $('remove-cover').disabled = value.track.art === '/covers/fallback.svg';
  }
  function busy(value) {
    saving = value;
    $('cover-dropzone').setAttribute('aria-busy', String(value));
    $('cover-dropzone').classList.remove('is-dragging');
    $('cover-ready').textContent = value ? 'Дождитесь сохранения' : 'Сохранится автоматически';
    for (const form of [$('metadata-form'), $('cover-form')]) for (const input of form.elements) input.disabled = value;
    $('refresh-metadata').disabled=value || !!lastValue?.recognition?.pending;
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
        body: JSON.stringify({revision, artist: $('edit-artist').value, title: $('edit-title').value, album: $('edit-album').value, ...($('report-editor').hidden ? {} : {report:Object.fromEntries(reportFields.map(f=>[f.dataset.reportField,f.value])),report_revision:reportRevision})})});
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
