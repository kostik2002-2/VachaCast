'use strict';
(() => {
  const $ = id => document.getElementById(id);
  if (new URLSearchParams(location.search).get('password-changed') === '1') $('password-change-notice').hidden = false;
  let csrf = '', page = 0, pageSize = 20, total = 0, searchTimer, libraryRequest, airTimer;
  let filter = 'all', playlists = [], libraryLoading = false, playlistBusy = false;
  const selected = new Set();
  let moveIds = [], moveDestinations = [], moveRequest, movePending = false, moveCloseTimer, moveCycle = 0;
  let visibleTracks = [];
  let settingsLoading = false, settingsPending = false, settingsCloseTimer, settingsCycle = 0, settingsId = '', settingsOriginal;
  let createPending = false, createCloseTimer, createCycle = 0;
  const mutationHeaders = () => ({'content-type': 'application/json', 'x-vachacast-csrf': csrf});
  let maxUpload = 128 * 1024 * 1024;
  function loginView() {
    window.VachaCastShell.clearSession(); csrf = ''; window.VachaCastBroadcast.reset(); $('header-session-actions').hidden = true; clearInterval(airTimer); libraryRequest?.abort();
    moveRequest?.abort(); if ($('move-dialog').open) $('move-dialog').close();
    if ($('settings-dialog').open) $('settings-dialog').close();
    if ($('create-dialog').open) $('create-dialog').close(); closePlaylistMenu();
    $('boot').hidden = true; $('workspace').hidden = true; $('login-view').hidden = false;
    $('password').value = ''; $('password').focus();
  }
  function alertError(message) { $('app-error').textContent = message; $('app-error').hidden = false; }
  async function request(url, options = {}) {
    const response = await fetch(url, {cache: 'no-store', credentials: 'same-origin', ...options});
    const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
    if (response.status === 401) loginView();
    if (!response.ok) throw new Error(data.message || 'Не удалось выполнить запрос. Повторите попытку.');
    return data;
  }
  async function airStatus() {
    try {
      const data = await request('/api/status');
      window.VachaCastBroadcast.render(data.broadcast, data.is_online);
    } catch { $('air-status').textContent = 'Статус недоступен'; }
  }
  // Official Bootstrap Icons SVG paths; MIT license in admin/vendor/bootstrap-icons.LICENSE.
  const iconPaths = {"pencil-square": [{"d": "M15.502 1.94a.5.5 0 0 1 0 .706L14.459 3.69l-2-2L13.502.646a.5.5 0 0 1 .707 0l1.293 1.293zm-1.75 2.456-2-2L4.939 9.21a.5.5 0 0 0-.121.196l-.805 2.414a.25.25 0 0 0 .316.316l2.414-.805a.5.5 0 0 0 .196-.12l6.813-6.814z"}, {"fill-rule": "evenodd", "d": "M1 13.5A1.5 1.5 0 0 0 2.5 15h11a1.5 1.5 0 0 0 1.5-1.5v-6a.5.5 0 0 0-1 0v6a.5.5 0 0 1-.5.5h-11a.5.5 0 0 1-.5-.5v-11a.5.5 0 0 1 .5-.5H9a.5.5 0 0 0 0-1H2.5A1.5 1.5 0 0 0 1 2.5z"}], "trash": [{"d": "M5.5 5.5A.5.5 0 0 1 6 6v6a.5.5 0 0 1-1 0V6a.5.5 0 0 1 .5-.5m2.5 0a.5.5 0 0 1 .5.5v6a.5.5 0 0 1-1 0V6a.5.5 0 0 1 .5-.5m3 .5a.5.5 0 0 0-1 0v6a.5.5 0 0 0 1 0z"}, {"d": "M14.5 3a1 1 0 0 1-1 1H13v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V4h-.5a1 1 0 0 1-1-1V2a1 1 0 0 1 1-1H6a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1h3.5a1 1 0 0 1 1 1zM4.118 4 4 4.059V13a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V4.059L11.882 4zM2.5 3h11V2h-11z"}]};
  iconPaths['check-lg'] = [{d:'M12.736 3.97a.733.733 0 0 1 1.047 1.026l-7.5 7.656a.733.733 0 0 1-1.065-.02l-3.5-3.75a.733.733 0 1 1 1.072-1l2.977 3.19 6.969-7.102z'}];
  iconPaths['plus-lg'] = [{'fill-rule': 'evenodd', d: 'M8 2a.5.5 0 0 1 .5.5v5h5a.5.5 0 0 1 0 1h-5v5a.5.5 0 0 1-1 0v-5h-5a.5.5 0 0 1 0-1h5v-5A.5.5 0 0 1 8 2'}];
  iconPaths['arrow-right'] = [{'fill-rule': 'evenodd', d: 'M1 8a.5.5 0 0 1 .5-.5h11.793l-3.147-3.146a.5.5 0 0 1 .708-.708l4 4a.5.5 0 0 1 0 .708l-4 4a.5.5 0 0 1-.708-.708L13.293 8.5H1.5A.5.5 0 0 1 1 8'}];
  // Bootstrap Icons v1.13.1 gear.svg; upstream SVG and MIT notice in admin/vendor.
  iconPaths['gear'] = [{"d": "M8 4.754a3.246 3.246 0 1 0 0 6.492 3.246 3.246 0 0 0 0-6.492M5.754 8a2.246 2.246 0 1 1 4.492 0 2.246 2.246 0 0 1-4.492 0"}, {"d": "M9.796 1.343c-.527-1.79-3.065-1.79-3.592 0l-.094.319a.873.873 0 0 1-1.255.52l-.292-.16c-1.64-.892-3.433.902-2.54 2.541l.159.292a.873.873 0 0 1-.52 1.255l-.319.094c-1.79.527-1.79 3.065 0 3.592l.319.094a.873.873 0 0 1 .52 1.255l-.16.292c-.892 1.64.901 3.434 2.541 2.54l.292-.159a.873.873 0 0 1 1.255.52l.094.319c.527 1.79 3.065 1.79 3.592 0l.094-.319a.873.873 0 0 1 1.255-.52l.292.16c1.64.893 3.434-.902 2.54-2.541l-.159-.292a.873.873 0 0 1 .52-1.255l.319-.094c1.79-.527 1.79-3.065 0-3.592l-.319-.094a.873.873 0 0 1-.52-1.255l.16-.292c.893-1.64-.902-3.433-2.541-2.54l-.292.159a.873.873 0 0 1-1.255-.52zm-2.633.283c.246-.835 1.428-.835 1.674 0l.094.319a1.873 1.873 0 0 0 2.693 1.115l.291-.16c.764-.415 1.6.42 1.184 1.185l-.159.292a1.873 1.873 0 0 0 1.116 2.692l.318.094c.835.246.835 1.428 0 1.674l-.319.094a1.873 1.873 0 0 0-1.115 2.693l.16.291c.415.764-.42 1.6-1.185 1.184l-.291-.159a1.873 1.873 0 0 0-2.693 1.116l-.094.318c-.246.835-1.428.835-1.674 0l-.094-.319a1.873 1.873 0 0 0-2.692-1.115l-.292.16c-.764.415-1.6-.42-1.184-1.185l.159-.291A1.873 1.873 0 0 0 1.945 8.93l-.319-.094c-.835-.246-.835-1.428 0-1.674l.319-.094A1.873 1.873 0 0 0 3.06 4.377l-.16-.292c-.415-.764.42-1.6 1.185-1.184l.292.159a1.873 1.873 0 0 0 2.692-1.115z"}];
  iconPaths.clock = [{fill:'none',stroke:'currentColor','stroke-width':'1.7','stroke-linecap':'round',d:'M15 8a7 7 0 1 1-14 0 7 7 0 1 1 14 0M8 4v4l3 2'}];
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    for (const [key, value] of Object.entries({viewBox: '0 0 16 16', fill: 'currentColor', class: 'bi bi-' + name, 'aria-hidden': 'true', focusable: 'false'})) svg.setAttribute(key, value);
    for (const attributes of iconPaths[name]) {
      const path = document.createElementNS(svg.namespaceURI, 'path');
      for (const [key, value] of Object.entries(attributes)) path.setAttribute(key, value);
      svg.append(path);
    }
    return svg;
  }
  function setIconHint(control, message) {
    control.title = message;
    let holder = control.parentElement;
    if (!holder?.classList.contains('icon-hint')) {
      holder = document.createElement('span'); holder.className = 'icon-hint';
      control.replaceWith(holder); holder.append(control);
    }
    holder.title = message; holder.hidden = control.hidden;
  }
  function trackRow(track) {
    const editUrl = '/admin/tracks/' + encodeURIComponent(track.id);
    const row = document.createElement('tr'), name = document.createElement('td');
    const selection = document.createElement('td'); selection.className = 'ps-3 selection-cell';
    const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.className = 'form-check-input track-select'; checkbox.value = track.id; checkbox.checked = selected.has(track.id); checkbox.setAttribute('aria-label', 'Выбрать ' + track.artist + ' — ' + track.title);
    checkbox.addEventListener('change', () => { if (checkbox.checked) selected.add(track.id); else selected.delete(track.id); selectionControls(); }); selection.append(checkbox);
    const group = document.createElement('div'); group.className = 'd-flex align-items-center gap-3';
    const cover = document.createElement('img'); cover.className = 'track-cover'; cover.alt = ''; cover.loading = 'lazy';
    cover.fetchPriority = 'low';
    cover.addEventListener('error', () => {
      if (/^\/covers\/[a-f0-9]{64}\.webp$/.test(track.art)) cover.src = track.art;
    }, {once:true});
    cover.src = /^\/covers\/[a-f0-9]{64}\.webp$/.test(track.art) ? track.art.replace('/covers/', '/admin/thumbs/v1/') : '/covers/fallback.svg';
    const coverLink = document.createElement('a'); coverLink.className = 'track-cover-link'; coverLink.href = editUrl; coverLink.setAttribute('aria-label', 'Открыть редактор обложки: ' + track.title); coverLink.append(cover);
    const details = document.createElement('div'); details.className = 'track-description';
    const title = document.createElement('a'); title.className = 'track-name track-title-link'; title.href = editUrl; title.textContent = track.title;
    const artist = document.createElement('div'); artist.className = 'track-artist'; artist.textContent = track.artist;
    const status = track.metadata_state || (track.metadata_complete ? 'complete' : '');
    if (status) {
      const badge = document.createElement('span');
      const [color, label] = {
        searching: ['primary', 'Идёт поиск метаданных'],
        waiting: ['warning', 'Ожидание повторной попытки'],
        complete: ['success', 'Все поля метаданных заполнены']
      }[status];
      badge.className = 'metadata-badge ms-1 text-' + color;
      badge.title = label;
      badge.setAttribute('role','img');
      badge.setAttribute('aria-label',label);
      if (status === 'searching') {
        badge.classList.add('spinner-border','spinner-border-sm');
      } else {
        const mark = icon(status === 'waiting' ? 'clock' : 'check-lg');
        mark.setAttribute('width','12'); mark.setAttribute('height','12');
        badge.append(mark);
      }
      title.append(badge);
    }
    details.append(title, artist); group.append(coverLink, details); name.append(group);
    const membership = document.createElement('td'); membership.className = 'track-playlist';
    if (track.playlists?.length) {
      for (const playlist of track.playlists) {
        const link = document.createElement('a'); link.href = '/admin?playlist=' + encodeURIComponent(playlist.id); link.textContent = playlist.name; link.className = 'playlist-link';
        link.addEventListener('click', event => { event.preventDefault(); showPlaylist(playlist.id); }); membership.append(link);
      }
    } else membership.textContent = 'Не назначен';
    const actions = document.createElement('td'); actions.className = 'track-actions pe-3';
    const groupActions = document.createElement('div'); groupActions.className = 'actions-group';
    const edit = document.createElement('a'); edit.className = 'btn btn-outline-secondary btn-sm'; edit.append(icon('pencil-square')); edit.title = 'Редактировать'; edit.setAttribute('aria-label', 'Редактировать ' + track.title); edit.href = editUrl;
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'btn btn-outline-danger btn-sm'; remove.append(icon('trash')); remove.title = 'Удалить'; remove.setAttribute('aria-label', 'Удалить ' + track.title);
    remove.addEventListener('click', () => void removeTrack(track, remove));
    groupActions.append(edit, remove); setIconHint(edit, 'Редактировать данные и обложку трека'); setIconHint(remove, 'Удалить трек из библиотеки'); actions.append(groupActions);
    row.append(selection, name, membership, actions); return row;
  }
  async function removeTrack(track, button) {
    button.disabled = true; $('app-error').hidden = true;
    try {
      const current = await request('/admin/api/tracks/' + encodeURIComponent(track.id));
      if (!window.confirm('Удалить «' + current.track.artist + ' — ' + current.track.title + '» из библиотеки и очереди? Копия файла останется в корзине сервера.')) return;
      await request('/admin/api/tracks/' + encodeURIComponent(track.id) + '/delete', {method: 'POST', headers: {'content-type': 'application/json', 'x-vachacast-csrf': csrf}, body: JSON.stringify({revision: current.revision})});
      if (page > 0 && total - 1 <= page * pageSize) page--;
      await library();
    } catch (error) { alertError(error.message); }
    finally { button.disabled = false; }
  }
  function selectionControls() {
    const locked = libraryLoading || playlistBusy;
    const blocked = locked || uploading;
    const boxes = Array.from($('tracks').querySelectorAll('.track-select'));
    for (const box of boxes) box.disabled = locked;
    $('select-page').checked = boxes.length > 0 && selected.size === boxes.length;
    $('select-page').indeterminate = selected.size > 0 && selected.size < boxes.length;
    $('select-page').disabled = locked || !boxes.length;
    for (const button of document.querySelectorAll('.library-nav [data-playlist], #playlist-menu-toggle')) button.disabled = locked;
    if (locked) closePlaylistMenu();
    // Refreshing search results must not blur the field or interrupt typing.
    $('search').disabled = playlistBusy;
    $('playlist-move').disabled = blocked || !selected.size || !playlists.length || $('move-dialog').open;
    $('tracks-delete').disabled = blocked || !selected.size;
    $('playlist-delete').hidden = filter === 'all' || filter === 'unassigned' || filter === 'duplicates' || filter === 'main' || !!playlists.find(p=>p.id===filter)?.is_protected;
    $('playlist-delete').disabled = blocked;
    const currentPlaylist = playlists.find(p => p.id === filter);
    $('playlist-heading-actions').hidden = !currentPlaylist || filter === 'main';
    const deleteLabel = currentPlaylist ? 'Удалить плейлист «' + currentPlaylist.name + '» и его треки' : 'Удалить плейлист и его треки';
    $('playlist-delete').title = deleteLabel; $('playlist-delete').setAttribute('aria-label', deleteLabel);
    $('playlist-new').disabled = blocked;
    setIconHint($('playlist-move'), playlists.length ? 'Перенести выбранные треки в плейлист' : 'Список плейлистов ещё не загружен');
    $('playlist-settings').disabled = blocked || !currentPlaylist || filter === 'main' || settingsLoading || $('settings-dialog').open;
    setIconHint($('playlist-settings'), 'Настройки плейлиста');
    setIconHint($('playlist-delete'), deleteLabel);
    setIconHint($('tracks-delete'), 'Удалить выбранные треки из библиотеки');
    for (const input of $('playlist-create-form').elements) input.disabled = createPending;
    $('previous-page').disabled = locked || page === 0;
    $('next-page').disabled = locked || (page + 1) * pageSize >= total;
  }
  function closePlaylistMenu() {
    $('playlist-list').hidden = true; $('playlist-menu-toggle').setAttribute('aria-expanded', 'false');
  }
  function playlistOptions(data) {
    playlists = data.playlists;
    $('playlist-list').replaceChildren(...playlists.map(playlist => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'dropdown-item';
      button.dataset.playlist = playlist.id; button.textContent = playlist.name + ' (' + playlist.track_count + ')';
      return button;
    }));
    for (const button of document.querySelectorAll('.library-nav [data-playlist]')) {
      const active = button.dataset.playlist === filter;
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
    }
    $('playlist-menu-toggle').classList.toggle('active', filter !== 'all' && filter !== 'unassigned' && filter !== 'duplicates');
    $('current-playlist').textContent = filter === 'all' ? 'Все треки' : filter === 'unassigned' ? 'Не назначены' : filter === 'duplicates' ? 'Дубликаты' : playlists.find(p => p.id === filter)?.name || 'Плейлист';
  }
  function updateStats(stats) {
    $('library-count').textContent = `Треков:\u00a0${stats.tracks}, исполнителей:\u00a0${stats.artists}, альбомов:\u00a0${stats.albums}`;
  }
  let recognitionTimer;
  function showRecognition(data,completed=''){
    const el=$('recognition-status'), q=data.recognition;
    clearTimeout(recognitionTimer);
    const needsLink=['pending','required'].includes(q?.link);
    if(q?.grant==='empty' && q.automatic){
      el.textContent='Распознавания закончились. Запросите новый лимит в настройках. Файлы сохранены.';
    }else if(q?.pending && needsLink){
      el.textContent='Файлы сохранены. Для распознавания откройте «Настройки» → «Автозаполнение треков» и подтвердите подключение.';
    }else if(q?.waiting){
      el.textContent='Сервис определения треков сейчас недоступен. '+(q.waiting===1?'Файл сохранён.':'Файлы сохранены. В очереди: '+q.waiting+'.')+' Когда связь восстановится, найденные теги и обложки добавятся автоматически.';
    }else if(completed){
      el.textContent='Добавлены метаданные: '+completed;
      recognitionTimer=setTimeout(()=>{el.hidden=true;},5000);
    }else if(q?.pending){
      el.textContent='Определяем треки…';
    }else{el.hidden=true;return;}
    el.hidden=false;
  }
  function applyQueue(data) {
    const queue = data.recognition;
    for (const track of data.items) {
      const state = queue?.tracks?.[track.id];
      track.metadata_state = state && ['pending','required'].includes(queue.link) ? 'waiting' : state;
    }
  }
  const queueKey = data => JSON.stringify(data.recognition);
  const stillSearching = data => data.autofill_pending || data.recognition?.pending > 0;
  function followAutofill(controller, url, previous, delay = 900) {
    const signal = controller.signal;
    if (signal.aborted || !csrf) return;
    setTimeout(async () => {
      if (signal.aborted || !csrf) return;
      if (document.hidden || playlistBusy || uploading) {
        followAutofill(controller, url, previous);
        return;
      }
      try {
        // Check the queue independently of the first library snapshot.
        const state = await request('/admin/api/autofill/status', {signal});
        if (signal.aborted || !csrf) return;
        if (stillSearching(state) && queueKey(state) === previous) {
          showRecognition(state);
          followAutofill(controller, url, previous, state.recognition.waiting ? 3000 : 1000);
          return;
        }
        const data = await request(url, {signal});
        if (signal.aborted || !csrf) return;
        if (playlistBusy || uploading) {
          followAutofill(controller, url, previous);
          return;
        }
        applyQueue(data);
        const changed=data.items.filter(t=>{
          const old=visibleTracks.find(v=>v.id===t.id);
          return old && ['artist','title','album','art'].some(k=>old[k]!==t[k]);
        });
        showRecognition(data,changed.map(t=>t.artist+' — '+t.title).join(', '));
        const rows = $('tracks');
        const reordered = visibleTracks.length !== data.items.length ||
          data.items.some((track, i) => track.id !== visibleTracks[i].id);
        if (reordered) {
          const ids = new Set(data.items.map(t => t.id));
          for (const id of selected) if (!ids.has(id)) selected.delete(id);
          visibleTracks = data.items;
          rows.replaceChildren(...visibleTracks.map(trackRow));
          selectionControls();
        } else {
          data.items.forEach((fresh, index) => {
            const track = visibleTracks[index];
            if (['artist','title','album','art','metadata_complete','metadata_state'].some(k => track[k] !== fresh[k])) {
              rows.children[index].replaceWith(trackRow(fresh));
              visibleTracks[index] = fresh;
            }
          });
        }
        updateStats(data.media_stats);
        if (stillSearching(data) || stillSearching(state)) {
          followAutofill(controller, url, queueKey(data));
        }
      } catch (error) {
        if (error.name !== 'AbortError' && csrf) followAutofill(controller, url, previous, Math.min(delay * 2,10000));
      }
    }, delay);
  }
  async function library(afterUpload = false) {
    libraryRequest?.abort(); const controller = new AbortController(); libraryRequest = controller;
    selected.clear(); libraryLoading = true; selectionControls();
    try {
      const url = `/admin/api/library?${new URLSearchParams({search: $('search').value.trim(), page: String(page), playlist: filter})}`;
      const data = await request(url, {signal: controller.signal});
      if (controller.signal.aborted) return;
      total = data.total; pageSize = data.page_size;
      const lastPage = Math.max(0, Math.ceil(total / pageSize) - 1);
      if (page > lastPage) { page = lastPage; await library(); return; }
      playlistOptions(data);
      applyQueue(data);
      visibleTracks = data.items; total = data.total; pageSize = data.page_size; $('tracks').replaceChildren(...data.items.map(trackRow));
      updateStats(data.media_stats);
      showRecognition(data);
      if (afterUpload || stillSearching(data)) followAutofill(controller, url, queueKey(data));
      $('track-count').textContent = '(' + total + ')';
      $('empty').textContent = $('search').value.trim() ? 'По этому запросу ничего не найдено.' : filter === 'unassigned' ? 'Неназначенных треков нет.' : filter === 'duplicates' ? 'Дубликатов нет.' : filter !== 'all' ? 'Плейлист пока пуст. Выберите треки в библиотеке и перенесите их сюда.' : 'В библиотеке пока нет треков. Загрузите первый файл.';
      $('empty').hidden = data.items.length !== 0;
      $('page-label').textContent = total ? `${page * pageSize + 1}–${Math.min(total, (page + 1) * pageSize)} из ${total}` : 'Пока пусто';
    } catch (error) {
      if (error.name !== 'AbortError' && csrf) { $('tracks').replaceChildren(); total = 0; alertError(error.message); }
    } finally { if (!controller.signal.aborted) { libraryLoading = false; selectionControls(); } }
  }
  $('select-page').addEventListener('change', () => {
    for (const box of $('tracks').querySelectorAll('.track-select')) { box.checked = $('select-page').checked; if (box.checked) selected.add(box.value); else selected.delete(box.value); }
    selectionControls();
  });
  document.querySelector('.library-nav').addEventListener('click', event => {
    const button = event.target.closest('[data-playlist]');
    if (button && !button.disabled) showPlaylist(button.dataset.playlist);
  });
  $('playlist-menu-toggle').addEventListener('click', () => {
    const open = $('playlist-list').hidden;
    $('playlist-list').hidden = !open; $('playlist-menu-toggle').setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', event => { if (!event.target.closest('.playlist-menu')) closePlaylistMenu(); });
  document.querySelector('.playlist-menu').addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); closePlaylistMenu(); $('playlist-menu-toggle').focus({preventScroll: true}); }
    else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      event.preventDefault(); $('playlist-list').hidden = false; $('playlist-menu-toggle').setAttribute('aria-expanded', 'true');
      const items = Array.from($('playlist-list').querySelectorAll('button:not(:disabled)'));
      const current = items.indexOf(document.activeElement);
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : event.key === 'ArrowDown' ? (current + 1) % items.length : (current < 1 ? items.length : current) - 1;
      items[index]?.focus({preventScroll: true});
    }
  });
  $('playlist-target').addEventListener('change', () => void moveSelected());
  function finishCreateOperation() {
    createPending = false; playlistBusy = false; $('create-dialog').removeAttribute('aria-busy'); selectionControls();
  }
  function closeCreateDialog() { if (!createPending) $('create-dialog').close(); }
  $('create-close').addEventListener('click', closeCreateDialog);
  $('create-dialog').addEventListener('cancel', event => { event.preventDefault(); closeCreateDialog(); });
  $('create-dialog').addEventListener('close', () => {
    if ($('create-dialog').open) return;
    createCycle++; clearTimeout(createCloseTimer); createCloseTimer = undefined;
    if (createPending) finishCreateOperation();
  });
  $('playlist-new').addEventListener('click', () => {
    if (playlistBusy || uploading || libraryLoading || $('create-dialog').open) return;
    closePlaylistMenu(); clearTimeout(searchTimer); createCycle++;
    clearTimeout(createCloseTimer); createCloseTimer = undefined;
    $('playlist-name').value = ''; $('create-status').textContent = ''; $('create-error').hidden = true;
    $('create-dialog').showModal(); $('playlist-name').focus({preventScroll: true});
  });
  $('playlist-create-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (createPending || playlistBusy || uploading || libraryLoading || !$('create-dialog').open) return;
    const name = $('playlist-name').value.trim();
    if (!name) { $('create-error').textContent = 'Введите название плейлиста.'; $('create-error').hidden = false; $('playlist-name').focus(); return; }
    const cycle = createCycle;
    createPending = true; playlistBusy = true; selectionControls();
    $('create-dialog').setAttribute('aria-busy', 'true'); $('create-error').hidden = true;
    $('create-status').textContent = ''; $('app-error').hidden = true; $('playlist-status').textContent = '';
    let succeeded = false;
    try {
      await request('/admin/api/playlists', {method: 'POST', headers: mutationHeaders(), body: JSON.stringify({name})});
      if (cycle !== createCycle || !$('create-dialog').open) return;
      await library();
      if (cycle !== createCycle || !$('create-dialog').open) return;
      succeeded = true; $('create-status').textContent = 'Плейлист создан.';
      $('create-dialog').removeAttribute('aria-busy');
      createCloseTimer = setTimeout(() => {
        if (cycle !== createCycle) return;
        createCloseTimer = undefined; $('create-dialog').close(); finishCreateOperation();
      }, 2000);
    } catch (error) {
      if (cycle === createCycle && $('create-dialog').open) { $('create-error').textContent = error.message; $('create-error').hidden = false; }
    } finally { if (!succeeded && cycle === createCycle) finishCreateOperation(); }
  });
  function showPlaylist(id) {
    closePlaylistMenu(); clearTimeout(searchTimer); filter = id; page = 0; $('search').value = ''; $('playlist-status').textContent = ''; void library();
  }
  function settingsFields() {
    $('settings-interval-fields').hidden = !$('settings-interval-enabled').checked;
    $('settings-every').disabled = settingsPending || !$('settings-interval-enabled').checked;
    $('settings-every').required = $('settings-interval-enabled').checked;
    $('settings-schedule-fields').hidden = !$('settings-schedule-enabled').checked;
    $('settings-date').disabled = settingsPending || !$('settings-schedule-enabled').checked;
    $('settings-date').required = $('settings-schedule-enabled').checked;
    $('settings-interrupt').disabled = settingsPending || !$('settings-schedule-enabled').checked;
  }
  function finishSettings() {
    settingsPending = false; playlistBusy = false;
    for (const control of $('playlist-settings-form').elements) control.disabled = false;
    $('settings-dialog').removeAttribute('aria-busy'); settingsFields(); selectionControls();
    const system=!!playlists.find(p=>p.id===settingsId)?.is_protected;$('settings-jingle').disabled=system;
  }
  function closeSettings() { if (!settingsPending) $('settings-dialog').close(); }
  $('settings-close').addEventListener('click', closeSettings);
  $('settings-dialog').addEventListener('cancel', event => { event.preventDefault(); closeSettings(); });
  $('settings-dialog').addEventListener('close', () => {
    if ($('settings-dialog').open) return;
    settingsCycle++; clearTimeout(settingsCloseTimer); settingsCloseTimer = undefined;
    settingsOriginal = undefined; settingsId = ''; finishSettings();
  });
  $('settings-interval-enabled').addEventListener('change', settingsFields);
  $('settings-schedule-enabled').addEventListener('change', settingsFields);
  $('playlist-settings').addEventListener('click', async () => {
    if (playlistBusy || libraryLoading || uploading || filter === 'main' || !playlists.some(p => p.id === filter) || settingsLoading || $('settings-dialog').open) return;
    settingsLoading = true;
    settingsId = filter; settingsOriginal = undefined; const cycle = ++settingsCycle;
    $('settings-error').hidden = true; $('settings-status').textContent = '';
    $('settings-name').value = playlists.find(p => p.id === settingsId).name;
    $('settings-enabled').checked = false; $('settings-interval-enabled').checked = false; $('settings-schedule-enabled').checked = false;
    $('settings-schedule-state').textContent = ''; settingsFields();
    $('settings-save').disabled = true; selectionControls();
    try {
      const data = await request('/admin/api/playlists/' + encodeURIComponent(settingsId) + '/settings');
      if (cycle !== settingsCycle || filter !== settingsId || !csrf) return;
      const s = data.settings; settingsOriginal = s;
      $('settings-delivery-hint').textContent=data.playback_delay_seconds?'HLS: сервер запускает выпуск на 10 минут раньше. Здесь указано желаемое время прослушивания. Запуск после песни может произойти позже.':'Здесь указано время запуска на сервере. Запуск после песни может произойти позже.';
      $('settings-jingle').checked = !!s.jingle;
      const system=!!playlists.find(p=>p.id===settingsId)?.is_protected;
      $('settings-name').readOnly=system;$('settings-jingle').disabled=system;
      $('folder-intro-panel').hidden=system;
      if(!system)await loadIntroduction();
      $('settings-name').value = s.name; $('settings-enabled').checked = s.enabled;
      $('settings-interval-enabled').checked = s.every !== null; $('settings-every').value = s.every ?? 4;
      $('settings-schedule-enabled').checked = s.schedule_at !== null;
      $('settings-date').value = s.schedule_at === null ? '' : new Date((s.schedule_at + 10800) * 1000).toISOString().slice(0,16);
      $('settings-interrupt').value = String(s.interrupt);
      $('settings-schedule-state').textContent = s.schedule_status === 'played' ? 'Разовый запуск уже выполнен. Для нового запуска измените дату.' : s.schedule_status === 'skipped' ? 'Запуск пропущен.' : s.schedule_status === 'pending' ? (s.enabled ? 'Запуск запланирован.' : 'Запуск сохранён. Включите участие в эфире.') : '';
      $('settings-order-hint').hidden = (playlists.find(p => p.id === settingsId)?.track_count ?? 0) <= 1;
      settingsFields(); $('settings-save').disabled = false; $('settings-dialog').showModal(); $('settings-name').focus({preventScroll: true});
    } catch (error) { if (cycle === settingsCycle && filter === settingsId && csrf) alertError(error.message); }
    finally { settingsLoading = false; selectionControls(); }
  });
  $('playlist-settings-form').addEventListener('submit', async event => {
    event.preventDefault(); if (settingsPending || playlistBusy || uploading || !settingsOriginal || !$('settings-dialog').open) return;
    const cycle = settingsCycle;
    const schedule_at = $('settings-schedule-enabled').checked ? Date.parse($('settings-date').value + ':00+03:00') / 1000 : null;
    const every = $('settings-interval-enabled').checked ? Number($('settings-every').value) : null;
    if ((schedule_at !== null && !Number.isSafeInteger(schedule_at)) || (every !== null && (!Number.isSafeInteger(every) || every < 1 || every > 10000))) {
      $('settings-error').textContent = 'Проверьте дату и количество песен.'; $('settings-error').hidden = false; return;
    }
    const body = {name: $('settings-name').value.trim(), revision: settingsOriginal.revision, enabled: $('settings-enabled').checked, jingle: $('settings-jingle').checked, every, schedule_at, interrupt: $('settings-interrupt').value === 'true'};
    settingsPending = true; playlistBusy = true; selectionControls();
    for (const control of $('playlist-settings-form').elements) control.disabled = true;
    $('settings-dialog').setAttribute('aria-busy','true'); $('settings-error').hidden = true; $('settings-status').textContent = '';
    let succeeded = false;
    try {
      await request('/admin/api/playlists/' + encodeURIComponent(settingsId) + '/settings', {method: 'POST', headers: mutationHeaders(), body: JSON.stringify(body)});
      if (cycle !== settingsCycle || !$('settings-dialog').open) return;
      await library();
      if (cycle !== settingsCycle || !$('settings-dialog').open) return;
      succeeded = true; $('settings-status').textContent = 'Настройки сохранены.'; $('settings-dialog').removeAttribute('aria-busy');
      settingsCloseTimer = setTimeout(() => { if (cycle !== settingsCycle) return; settingsCloseTimer = undefined; $('settings-dialog').close(); }, 2000);
    } catch (error) { if (cycle === settingsCycle && $('settings-dialog').open) { $('settings-error').textContent = error.message; $('settings-error').hidden = false; } }
    finally { if (!succeeded && cycle === settingsCycle) finishSettings(); }
  });
  let currentIntroduction=null;
  async function loadIntroduction(){
    const data=await request('/admin/api/playlists/'+encodeURIComponent(settingsId)+'/intro');
    currentIntroduction=data.track;
    $('folder-intro-editor').hidden=!data.track;
    $('folder-intro-title-input').value=data.track?.title||'';
    $('folder-intro-cover-preview').src=data.track?.art||'/covers/fallback.svg';
    $('folder-intro-cover-file').value='';
    const audio=$('folder-intro-audio');audio.pause();audio.removeAttribute('src');audio.hidden=!data.track;
    $('folder-intro-remove').hidden=!data.track;
    if(data.track)audio.src='/admin/api/playlists/'+encodeURIComponent(settingsId)+'/intro/audio?v='+data.track.id;
    $('folder-intro-status').textContent=data.track?'Загружен · '+Math.ceil(data.track.duration)+' секунд.':'Не загружен. MP3 320 CBR или FLAC · до 120 секунд, 32 МиБ.';
    $('folder-intro-file').value='';
  }
  async function changeIntroduction(remove=false){
    if(settingsPending||!settingsOriginal)return;
    const file=$('folder-intro-file').files[0];
    if(!remove&&!file){$('folder-intro-status').textContent='Выберите MP3 или FLAC.';return;}
    if(file&&file.size>32*1024*1024){$('folder-intro-status').textContent='Максимум 32 МиБ.';return;}
    settingsPending=true;playlistBusy=true;selectionControls();$('settings-save').disabled=true;
    $('folder-intro-upload').disabled=true;$('folder-intro-remove').disabled=true;
    $('folder-intro-status').textContent=remove?'Удаляем…':'Загружаем и проверяем…';
    try{
      await request('/admin/api/playlists/'+encodeURIComponent(settingsId)+'/intro',{method:remove?'DELETE':'POST',headers:{'x-vachacast-csrf':csrf,'x-vachacast-revision':String(settingsOriginal.revision),...(!remove?{'content-type':'application/octet-stream'}:{})},...(!remove?{body:file}:{})});
      const data=await request('/admin/api/playlists/'+encodeURIComponent(settingsId)+'/settings');settingsOriginal.revision=data.settings.revision;
      await loadIntroduction();await library();
    }catch(error){$('folder-intro-status').textContent=error.message;}
    finally{settingsPending=false;playlistBusy=false;$('settings-save').disabled=false;$('folder-intro-upload').disabled=false;$('folder-intro-remove').disabled=false;selectionControls();}
  }
  async function editIntroduction(cover=false){
    if(settingsPending||!settingsOriginal||!currentIntroduction)return;
    const file=$('folder-intro-cover-file').files[0],title=$('folder-intro-title-input').value.trim();
    if(cover&&(!file||file.size>8*1024*1024)){$('folder-intro-status').textContent='Выберите обложку до 8 МиБ.';return;}
    if(!cover&&!title){$('folder-intro-status').textContent='Введите название джингла.';return;}
    settingsPending=true;playlistBusy=true;selectionControls();$('settings-save').disabled=true;
    for(const id of ['folder-intro-upload','folder-intro-remove','folder-intro-save','folder-intro-cover-upload'])$(id).disabled=true;
    $('folder-intro-status').textContent='Сохраняем…';
    try{
      const path='/admin/api/playlists/'+encodeURIComponent(settingsId)+'/intro/'+(cover?'cover':'metadata');
      await request(path,{method:'POST',headers:{'x-vachacast-csrf':csrf,'x-vachacast-revision':String(settingsOriginal.revision),'content-type':cover?'application/octet-stream':'application/json'},body:cover?file:JSON.stringify({revision:settingsOriginal.revision,track_id:currentIntroduction.id,title})});
      const data=await request('/admin/api/playlists/'+encodeURIComponent(settingsId)+'/settings');settingsOriginal.revision=data.settings.revision;
      await loadIntroduction();$('folder-intro-status').textContent=cover?'Обложка сохранена.':'Название сохранено.';await library();
    }catch(error){$('folder-intro-status').textContent=error.message;}
    finally{settingsPending=false;playlistBusy=false;$('settings-save').disabled=false;for(const id of ['folder-intro-upload','folder-intro-remove','folder-intro-save','folder-intro-cover-upload'])$(id).disabled=false;selectionControls();}
  }
  $('folder-intro-save').addEventListener('click',()=>void editIntroduction());
  $('folder-intro-cover-upload').addEventListener('click',()=>void editIntroduction(true));
  $('folder-intro-upload').addEventListener('click',()=>void changeIntroduction());
  $('folder-intro-remove').addEventListener('click',()=>void changeIntroduction(true));
  $('settings-dialog').addEventListener('close',()=>{$('folder-intro-audio').pause();$('folder-intro-audio').removeAttribute('src');});
  $('playlist-settings').append(icon('gear')); $('playlist-move').append(icon('arrow-right'));
  $('tracks-delete').append(icon('trash')); $('playlist-delete').append(icon('trash'));
  function closeMoveDialog() {
    if (!movePending) $('move-dialog').close();
  }
  $('move-close').addEventListener('click', closeMoveDialog);
  $('move-dialog').addEventListener('cancel', event => { event.preventDefault(); closeMoveDialog(); });
  $('move-dialog').addEventListener('close', () => {
    if ($('move-dialog').open) return;
    moveCycle++; clearTimeout(moveCloseTimer); moveCloseTimer = undefined;
    if (movePending) finishMoveOperation();
    moveRequest?.abort(); moveIds = []; moveDestinations = [];
    $('playlist-target').value = ''; selectionControls();
  });
  function fillMoveDestinations(items) {
    const display = document.createElement('option');
    // Display the first real destination while keeping every destination selectable.
    // The hidden display option is excluded from the opened list.
    display.value = ''; display.textContent = items[0]?.name || ''; display.hidden = true; display.disabled = true;
    $('playlist-target').replaceChildren(display);
    for (const playlist of items) {
      const option = document.createElement('option'); option.value = playlist.id; option.textContent = playlist.name; $('playlist-target').append(option);
    }
    $('playlist-target').value = '';
  }
  async function openMoveDialog() {
    if (playlistBusy || uploading || libraryLoading || !selected.size || !playlists.length || $('move-dialog').open) return;
    clearTimeout(searchTimer);
    moveCycle++; clearTimeout(moveCloseTimer); moveCloseTimer = undefined;
    moveIds = Array.from(selected); moveDestinations = [];
    $('move-status').className = 'small text-secondary mb-0';
    $('move-error').hidden = true; $('move-status').textContent = '';
    $('move-description').textContent = 'Перенесите выбранные треки (' + moveIds.length + ') в другой плейлист из списка.';
    fillMoveDestinations(playlists); $('playlist-target').disabled = true;
    $('move-close').disabled = false; $('move-dialog').showModal(); $('move-dialog').focus({preventScroll: true}); selectionControls();
    const controller = new AbortController(); moveRequest = controller;
    try {
      const data = await request('/admin/api/playlists', {signal: controller.signal});
      if (controller.signal.aborted || !$('move-dialog').open) return;
      moveDestinations = data.items;
      if (!moveDestinations.length) throw new Error('Не удалось получить плейлисты. Обновите страницу и повторите перенос.');
      fillMoveDestinations(moveDestinations); $('playlist-target').disabled = false; $('move-status').textContent = ''; $('playlist-target').focus({preventScroll: true});
    } catch (error) {
      if (error.name !== 'AbortError' && $('move-dialog').open) { $('move-error').textContent = error.message; $('move-error').hidden = false; $('move-status').textContent = ''; }
    }
  }
  function finishMoveOperation() {
    movePending = false; playlistBusy = false; $('move-close').disabled = false; $('playlist-target').disabled = false;
    $('move-dialog').removeAttribute('aria-busy'); selectionControls();
  }
  async function moveSelected() {
    if (movePending || playlistBusy || uploading || !$('move-dialog').open || !moveIds.length) return;
    const playlist = moveDestinations.find(p => p.id === $('playlist-target').value); if (!playlist) return;
    const ids = [...moveIds], cycle = moveCycle;
    let succeeded = false;
    movePending = true; playlistBusy = true; selectionControls(); $('playlist-target').disabled = true; $('move-close').disabled = true;
    $('move-dialog').setAttribute('aria-busy', 'true'); $('move-error').hidden = true; $('move-status').textContent = 'Переносим треки…';
    $('app-error').hidden = true; $('playlist-status').textContent = '';
    try {
      await request('/admin/api/playlists/' + encodeURIComponent(playlist.id) + '/tracks', {method: 'POST', headers: mutationHeaders(), body: JSON.stringify({revision: playlist.revision, ids, action: 'move'})});
      if (cycle !== moveCycle || !$('move-dialog').open) return;
      succeeded = true;
      $('move-status').className = 'small text-success mb-0';
      $('move-status').textContent = 'Треки перенесены.';
      $('move-dialog').removeAttribute('aria-busy');
      moveCloseTimer = setTimeout(() => {
        if (cycle !== moveCycle) return;
        moveCloseTimer = undefined; $('move-dialog').close(); finishMoveOperation();
        if (csrf) void library();
      }, 2000);
    } catch (error) {
      if (cycle !== moveCycle) return;
      if ($('move-dialog').open) { $('move-error').textContent = error.message; $('move-error').hidden = false; $('move-status').textContent = ''; $('playlist-target').value = ''; }
      else if (csrf) alertError(error.message);
    } finally {
      if (!succeeded && cycle === moveCycle) finishMoveOperation();
    }
  }
  function deletionMessage(result, playlist) {
    const messages = [playlist ? (result.playlist_deleted ? 'Плейлист удалён.' : 'Основная ротация очищена.') : 'Готово.', 'Удалено треков: ' + result.deleted + '.'];
    for (const track of result.kept) messages.push('Трек «' + track.artist + ' — ' + track.title + '» не удалён, потому что он в эфире.' + (playlist ? ' Он перенесён в плейлист «Основная ротация».' : '') + ' Его можно удалить позже.');
    return messages.join(' ');
  }
  async function deleteSelection(wholePlaylist) {
    if (playlistBusy || uploading || libraryLoading || (!wholePlaylist && !selected.size)) return;
    const playlist = wholePlaylist ? playlists.find(p => p.id === filter) : null;
    if (wholePlaylist && (!playlist || playlist.id === 'main')) return;
    const chosen = visibleTracks.filter(t => selected.has(t.id));
    const warning = wholePlaylist
      ? ('Удалить плейлист «' + playlist.name + '»?') + ' Будут удалены все его треки из библиотеки и других плейлистов (' + playlist.track_count + '). Играющий трек останется в основном плейлисте; его можно удалить позже. Копии файлов останутся в корзине сервера.'
      : 'Удалить выбранные треки (' + chosen.length + ') из библиотеки и всех плейлистов? Играющий трек не будет удалён. Копии файлов останутся в корзине сервера.';
    if (!window.confirm(warning)) return;
    playlistBusy = true; selectionControls(); $('app-error').hidden = true; $('playlist-status').textContent = '';
    try {
      let url, body;
      if (wholePlaylist) { url = '/admin/api/playlists/' + encodeURIComponent(playlist.id) + '/delete'; body = {revision: playlist.revision}; }
      else {
        const tracks = [];
        for (const track of chosen) { const detail = await request('/admin/api/tracks/' + encodeURIComponent(track.id)); tracks.push({id: track.id, revision: detail.revision}); }
        url = '/admin/api/tracks/delete'; body = {tracks};
      }
      const result = await request(url, {method: 'POST', headers: mutationHeaders(), body: JSON.stringify(body)});
      page = 0; if (wholePlaylist) {filter = 'all'; $('search').value = ''; clearTimeout(searchTimer);}
      await library(); $('playlist-status').textContent = deletionMessage(result, wholePlaylist);
    } catch (error) { alertError(error.message); }
    finally { playlistBusy = false; selectionControls(); }
  }
  $('playlist-move').addEventListener('click', () => void openMoveDialog());
  $('tracks-delete').addEventListener('click', () => void deleteSelection(false));
  $('playlist-delete').addEventListener('click', () => void deleteSelection(true));
  window.addEventListener('pagehide',()=>{
    if(csrf && !$('workspace').hidden){
      history.replaceState({...history.state,library:{page,filter,search:$('search').value,y:window.scrollY}},'');
    }
  });
  async function workspace(session, afterLogin = false) {
    const next = new URLSearchParams(location.search).get('next');
    if (next && (/^\/admin\/(?:settings|about|air)\/?$/.test(next) || /^\/admin\/tracks\/[a-f0-9]{64}$/.test(next))) { location.replace(next); return; }
    if (afterLogin) { location.replace('/admin/air'); return; }
    window.VachaCastShell.setSession(session); csrf = session.csrf; window.VachaCastBroadcast.init(csrf); $('header-session-actions').hidden = false; maxUpload = session.max_upload_bytes || maxUpload;
    $('login-view').hidden = true; $('boot').hidden = true; $('workspace').hidden = false;
    $('app-error').hidden = true; $('upload-status').textContent = ''; const saved=history.state?.library;
    page=saved?.page ?? 0;filter=saved?.filter ?? 'all';$('search').value=saved?.search ?? '';
    await library();
    if(saved) window.scrollTo({top:saved.y,behavior:'instant'});
    await airStatus(); clearInterval(airTimer); airTimer = setInterval(airStatus, 5000);
  }
  $('login-form').addEventListener('submit', async event => {
    event.preventDefault(); $('login-button').disabled = true; $('login-error').hidden = true;
    try {
      const session = await request('/admin/api/login', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({password: $('password').value})});
      $('password').value = ''; await workspace(session, true);
    } catch (error) { $('login-error').textContent = error.message; $('login-error').hidden = false; }
    finally { $('login-button').disabled = false; }
  });
  $('logout').addEventListener('click', async () => {
    try { await request('/admin/api/logout', {method: 'POST', headers: {'x-vachacast-csrf': csrf}}); loginView(); }
    catch (error) { alertError(error.message); }
  });
  $('search').addEventListener('input', () => { libraryRequest?.abort(); clearTimeout(searchTimer); searchTimer = setTimeout(() => { page = 0; if (filter !== 'duplicates') filter = 'all'; $('playlist-status').textContent = ''; void library(); }, 200); });
  $('previous-page').addEventListener('click', () => { if (page > 0) { page--; void library(); } });
  $('next-page').addEventListener('click', () => { if ((page + 1) * pageSize < total) { page++; void library(); } });
  let uploading = false;
  function busy(value) {
    uploading = value;
    $('audio-file').disabled = value; $('upload-dropzone').disabled = value;
    $('upload-dropzone').setAttribute('aria-busy', String(value));
    $('upload-dropzone').classList.remove('is-dragging');
    $('upload-ready').textContent = value ? 'Дождитесь завершения загрузки' : 'Загрузка начнётся автоматически';
    $('logout').disabled = value; selectionControls();
  }
  function setItem(item, state, message) {
    item.state = state;
    item.row.dataset.state = state;
    item.status.textContent = message;
    item.status.className = 'small upload-item-status ' + ({
      completed: 'text-success', failed: 'text-danger',
      stopped: 'text-secondary', processing: 'text-primary', uploading: 'text-primary'
    }[state] || 'text-secondary');
  }
  function queue(files) {
    const items = files.map(file => {
      const row = document.createElement('li'); row.className = 'list-group-item px-0';
      const name = document.createElement('div'); name.className = 'small fw-semibold upload-file-name'; name.textContent = file.name;
      const status = document.createElement('div');
      row.append(name, status);
      const item = {file, row, status}; setItem(item, 'queued', 'Ожидает загрузки'); return item;
    });
    $('upload-queue').replaceChildren(...items.map(item => item.row));
    $('upload-results').hidden = false;
    return items;
  }
  function problem(message, fatal = false) {
    return Object.assign(new Error(message), {fatal});
  }
  function upload(item, label) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest(); xhr.open('POST', '/admin/api/uploads'); xhr.responseType = 'json'; xhr.timeout = 300000;
      xhr.setRequestHeader('content-type', 'application/octet-stream'); xhr.setRequestHeader('x-vachacast-csrf', csrf);
      xhr.setRequestHeader('x-vachacast-metadata', btoa('{}'));
      xhr.setRequestHeader('x-vachacast-filename', btoa(String.fromCharCode(...new TextEncoder().encode(item.file.name))));
      xhr.upload.onprogress = event => {
        if (event.lengthComputable) {
          const percent = Math.round(event.loaded / event.total * 100); $('upload-meter').value = percent;
          const message = percent === 100 ? 'Файл передан, ожидаем подтверждение…' : 'Загрузка: ' + percent + '%';
          setItem(item, 'uploading', message); $('upload-status').textContent = label + message;
        }
      };
      xhr.onload = () => {
        if (xhr.status === 401) loginView();
        if (xhr.status === 202 && typeof xhr.response?.id === 'string') resolve(xhr.response);
        else reject(problem(xhr.response?.message || 'Не удалось загрузить файл. Проверьте библиотеку перед повторной загрузкой.',
          xhr.status === 0 || xhr.status === 202 || xhr.status === 401 || xhr.status === 403 || xhr.status === 409 || xhr.status >= 500));
      };
      xhr.onerror = () => reject(problem('Соединение прервано. Проверьте библиотеку перед повторной загрузкой.', true));
      xhr.ontimeout = () => reject(problem('Время ожидания истекло. Проверьте библиотеку перед повторной загрузкой.', true));
      xhr.send(item.file);
    });
  }
  async function prepare(job) {
    const deadline = Date.now() + 15 * 60 * 1000;
    while (Date.now() < deadline) {
      let result;
      try { result = await request('/admin/api/uploads/' + encodeURIComponent(job.id)); }
      catch (error) { throw problem(error.message + ' Проверьте библиотеку перед повторной загрузкой.', true); }
      if (result.status === 'failed') throw problem(result.error || 'Файл не прошёл проверку.');
      if (result.status === 'completed' && result.track) return result.track;
      if (result.status !== 'processing') throw problem('Состояние обработки неизвестно. Проверьте библиотеку.', true);
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    throw problem('Обработка ещё идёт. Проверьте библиотеку через несколько минут.', true);
  }
  $('upload-dropzone').addEventListener('click', () => { if (!uploading) $('audio-file').click(); });
  $('audio-file').addEventListener('change', () => {
    const files = Array.from($('audio-file').files);
    $('audio-file').value = '';
    void startUpload(files);
  });
  const isFileDrag = event => Array.from(event.dataTransfer?.types || []).includes('Files');
  let dragDepth = 0;
  $('upload-dropzone').addEventListener('dragenter', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault(); dragDepth++;
    if (!uploading) $('upload-dropzone').classList.add('is-dragging');
  });
  $('upload-dropzone').addEventListener('dragover', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault(); event.dataTransfer.dropEffect = uploading ? 'none' : 'copy';
  });
  $('upload-dropzone').addEventListener('dragleave', event => {
    if (!isFileDrag(event)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) $('upload-dropzone').classList.remove('is-dragging');
  });
  $('upload-dropzone').addEventListener('drop', event => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    void startUpload(Array.from(event.dataTransfer.files));
  });
  // Dropping outside the upload area must not navigate away from the library.
  for (const name of ['dragover', 'drop']) window.addEventListener(name, event => {
    if (!isFileDrag(event) || $('workspace').hidden) return;
    event.preventDefault();
    if (name === 'drop') { dragDepth = 0; $('upload-dropzone').classList.remove('is-dragging'); }
  });
  window.addEventListener('beforeunload', event => {
    if (uploading) { event.preventDefault(); event.returnValue = ''; }
  });
  async function startUpload(files) {
    if (uploading || !csrf || !files.length) return;
    const items = queue(files);
    busy(true); $('upload-status').className = 'small mt-3 mb-0 text-secondary'; $('upload-status').textContent = 'Загружаем файлы…';
    let added = 0, failed = 0, stopped = 0, singleMessage = '';
    try {
      for (const [index, item] of items.entries()) {
        const label = items.length > 1 ? (index + 1) + ' из ' + items.length + ': ' : '';
        try {
          if (!/\.(flac|mp3)$/i.test(item.file.name)) throw problem('Выберите файл FLAC или MP3.');
          if (!item.file.size || item.file.size > maxUpload) throw problem('Выберите непустой файл размером до 128 МиБ.');
          $('upload-progress').hidden = false; $('upload-meter').value = 0;
          setItem(item, 'uploading', 'Загрузка…'); $('upload-status').textContent = label + 'Загрузка…';
          const job = await upload(item, label);
          $('upload-progress').hidden = true; setItem(item, 'processing', 'Проверяем и подготавливаем трек…');
          $('upload-status').textContent = label + 'Проверяем и подготавливаем трек…';
          await prepare(job);
          singleMessage = 'Трек загружен: ' + item.file.name;
          setItem(item, 'completed', singleMessage); added++;
        } catch (error) {
          singleMessage = 'Трек не загружен: ' + error.message;
          failed++; setItem(item, 'failed', 'Не загружен: ' + error.message);
          if (error.fatal) {
            for (const remaining of items.slice(index + 1)) {
              setItem(remaining, 'stopped', 'Не отправлен: загрузка остановлена.'); stopped++;
            }
            break;
          }
        }
      }
      if (added && csrf) { clearTimeout(searchTimer); $('search').value = ''; page = 0; filter = 'unassigned'; await library(true); }
      $('upload-status').textContent = items.length === 1 ? singleMessage
        : 'Загружено: ' + added + '. Ошибок: ' + failed + '.'
          + (stopped ? ' Не отправлено: ' + stopped + '. Проверьте библиотеку и подключение перед повторной загрузкой.' : '');
      $('upload-status').className = 'small mt-3 mb-0 alert p-3 ' + (failed || stopped ? 'alert-danger' : added ? 'alert-success' : 'alert-secondary');
    } finally { busy(false); $('upload-progress').hidden = true; }
  }
  document.addEventListener('vachacast-auth-expired', loginView);
  document.addEventListener('vachacast-broadcast-change', () => void airStatus());
  document.addEventListener('vachacast-session-restored',event=>void workspace(event.detail));
  window.VachaCastShell.getSession().then(workspace).catch(error => {
    loginView(); if (!error.message.includes('Войдите')) { $('login-error').textContent = error.message; $('login-error').hidden = false; }
  });
})();
