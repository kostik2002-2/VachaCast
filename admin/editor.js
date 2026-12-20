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
  let poll;
  function inform(value){
    const t=value.track, q=value.recognition;
    const missing=[['artist','исполнитель'],['title','название'],['album','альбом']].filter(([k])=>!t[k]?.trim()||t[k]==='Без названия').map(([,label])=>label);
    if(t.art==='/covers/fallback.svg')missing.push('обложка');
    const el=$('recognition-info');
    el.hidden=!missing.length;
    if(!missing.length)return;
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
        }catch{inform(value);}
      },q.waiting?12000:3000);
    }
  }
  function apply(value, metadata = true) {
    inform(value);
    revision = value.revision;
    if ('source_filename' in value) $('source-filename').textContent = value.source_filename || 'Имя исходного файла не сохранено';
    if (metadata) {
      $('edit-artist').value = value.track.artist; $('edit-title').value = value.track.title; $('edit-album').value = value.track.album;
      dirty = false;
    }
    $('edit-cover').src = /^\/covers\/[a-f0-9]{64}\.webp$/.test(value.track.art) ? value.track.art : '/covers/fallback.svg';
    $('remove-cover').disabled = value.track.art === '/covers/fallback.svg';
  }
  function busy(value) {
    saving = value;
    $('cover-dropzone').setAttribute('aria-busy', String(value));
    $('cover-dropzone').classList.remove('is-dragging');
    $('cover-ready').textContent = value ? 'Дождитесь сохранения' : 'Сохранится автоматически';
    for (const form of [$('metadata-form'), $('cover-form')]) for (const input of form.elements) input.disabled = value;
  }
  async function action(callback, status) {
    if (saving) return;
    busy(true); $('editor-error').hidden = true; $(status).textContent = '';
    try { await callback(); }
    catch (error) { $(status).textContent = ''; failure(error.message); }
    finally { busy(false); $('remove-cover').disabled = $('edit-cover').getAttribute('src') === '/covers/fallback.svg'; }
  }
  $('metadata-form').addEventListener('input', () => { dirty = true; $('metadata-status').textContent = ''; });
  $('metadata-form').addEventListener('submit', event => {
    event.preventDefault();
    void action(async () => {
      const value = await request(base, {method: 'POST', headers: {'content-type': 'application/json', 'x-vachacast-csrf': csrf},
        body: JSON.stringify({revision, artist: $('edit-artist').value, title: $('edit-title').value, album: $('edit-album').value})});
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
