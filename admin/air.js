'use strict';
(() => {
  const $ = id => document.getElementById(id);
  let resumeAudio = false, csrf = '', timer, pending, snapshot, receivedAt = 0, sequence = 0, authenticated = false;
  const time = new Intl.DateTimeFormat('ru-RU', {timeZone:'Europe/Moscow',hour:'2-digit',minute:'2-digit',second:'2-digit'});
  const day = new Intl.DateTimeFormat('ru-RU', {timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',year:'numeric'});
  const reason = entry => entry.playlist.name + (entry.reason === 'intro' ? ' · Джингл перед треком' : entry.reason === 'paired' ? ' · После джингла' : entry.reason === 'scheduled' ? ' · По расписанию' : entry.reason === 'interval' ? ' · По интервалу' : '');
  const cover = track => /^\/covers\/[a-f0-9]{64}\.webp$/.test(track.art) ? track.art : '/covers/fallback.svg';
  const duration = value => { const s = Math.max(0, Math.ceil(value)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2,'0'); };
  function loginView() {
    window.VachaCastShell.clearSession(); authenticated = false; resumeAudio = false; window.VachaCastBroadcast.reset(); csrf = ''; $('header-session-actions').hidden = true; sequence++; clearTimeout(timer); pending?.abort(); snapshot = undefined;
    window.VachaCastAirMonitor.reset();
    $('air-boot').hidden = true; $('air-workspace').hidden = true; $('air-login').hidden = false;
    $('air-password').value = ''; $('air-password').focus();
  }
  async function request(path, options = {}) {
    const response = await fetch(path, {cache:'no-store',credentials:'same-origin',...options});
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) loginView();
    if (!response.ok) throw new Error(data.message || 'Не удалось обновить эфир. Повторите попытку.');
    return data;
  }
  function trackRow(entry) {
    const row = document.createElement('li'); row.className = 'air-track-item';
    row.dataset.trackId = entry.track.id; row.dataset.reason = entry.reason;
    const img = document.createElement('img'); img.className = 'air-track-cover'; img.alt = ''; img.loading = 'lazy'; img.fetchPriority = 'low';
    const art = cover(entry.track);
    img.src = art.endsWith('.webp') ? art.replace('/covers/', '/admin/thumbs/v1/') : art;
    const details = document.createElement('div'); details.className = 'air-track-details';
    const title = document.createElement('p'); title.className = 'air-track-title'; title.textContent = entry.track.title;
    const artist = document.createElement('p'); artist.className = 'air-track-artist'; artist.textContent = entry.track.artist;
    const origin = document.createElement('p'); origin.className = 'air-track-origin'; origin.textContent = reason(entry);
    details.append(title, artist, origin);
    const timing = document.createElement('div'); timing.className = 'air-track-time';
    const date = new Date(entry.started_at * 1000), now = new Date(snapshot.server_time * 1000);
    const stamp = document.createElement('time'); stamp.dateTime = date.toISOString(); stamp.textContent = snapshot.broadcast?.paused && entry.estimated ? 'После продолжения' : time.format(date);
    stamp.title = day.format(date) + ' ' + time.format(date) + ' МСК';
    if (day.format(date) !== day.format(now)) { const label = document.createElement('div'); label.textContent = day.format(date); timing.append(label); }
    timing.append(stamp);
    const status = entry.will_interrupt ? 'Будет прерван' : entry.status === 'interrupted' ? 'Прерван' : entry.status === 'failed' ? 'Ошибка' : '';
    if (status) { const hint = document.createElement('span'); hint.className = 'air-track-status'; hint.textContent = status; timing.append(hint); }
    row.append(img, details, timing); return row;
  }
  function tick() {
    if (!snapshot?.current) return;
    const current = snapshot.current, at = snapshot.server_time + (performance.now() - receivedAt) / 1000;
    const delta = snapshot.monitor?.clock_advancing===false ? 0 : (performance.now() - receivedAt) / 1000;
    const full = Math.max(0.01, current.track.duration);
    const elapsed = Math.min(full, Math.max(0, (snapshot.current_elapsed ?? snapshot.server_time - current.started_at) + delta));
    $('air-progress').max = full; $('air-progress').value = elapsed;
    $('air-elapsed').textContent = duration(elapsed);
    const remaining = Math.max(0, (snapshot.current_remaining ?? current.expected_end - snapshot.server_time) - delta);
    $('air-remaining').textContent = remaining <= 0 ? 'Ожидаем обновления…' : 'Осталось ' + duration(remaining);
  }
  function syncAudio(state) {
    const audio = $('air-player');
    if (state?.paused && !audio.paused) { resumeAudio = true; audio.pause(); }
    else if (state && !state.paused && resumeAudio) { resumeAudio = false; audio.play().catch(() => {}); }
  }
  function render(data) {
    if (data.monitor?.mode==='mp3' && data.broadcast?.paused && snapshot?.broadcast?.paused && data.current?.play_id === snapshot.current?.play_id) {
      data.current_elapsed = snapshot.current_elapsed; data.current_remaining = snapshot.current_remaining;
    }
    snapshot = data; receivedAt = performance.now();
    window.VachaCastBroadcast.render(data.broadcast, data.is_online); syncAudio(data.broadcast);
    $('air-delivery-note').textContent=data.monitor?.mode==='hls'?(data.monitor.ready?'HLS: карточка и списки синхронизированы с задержанным потоком.':'HLS накапливает запас. Данные появятся, когда поток будет готов.'):'MP3: карточка и списки показывают прямой эфир.';
    const current = data.current;
    $('air-current-title').textContent = current ? current.track.title : 'Сейчас ничего не играет';
    $('air-current-artist').textContent = current?.track.artist || '';
    $('air-current-origin').textContent = current ? reason(current) : '';
    const image = cover(current?.track || {}); if ($('air-current-cover').getAttribute('src') !== image) $('air-current-cover').src = image;
    $('air-progress-area').hidden = !current; tick();
    for (const section of ['history','upcoming']) {
      const items = data[section].slice(0,10);
      $('air-' + section).replaceChildren(...items.map(trackRow));
      $('air-' + section + '-count').textContent = items.length + ' / 10';
      $('air-' + section + '-empty').hidden = items.length !== 0;
    }
  }
  async function refresh() {
    if (!authenticated) return;
    clearTimeout(timer); pending?.abort(); const controller = new AbortController(); pending = controller; const cycle = ++sequence;
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const monitor=window.VachaCastAirMonitor,mode=monitor.mode;
      const params=new URLSearchParams({mode}),position=monitor.position();
      if(mode==='hls'&&position){params.set('play_id',position.play_id);params.set('elapsed',position.elapsed);}
      const data=await request('/admin/api/air?'+params,{signal:controller.signal});
      if(cycle!==sequence||mode!==monitor.mode)return;
      render(data);$('air-error').hidden=true;
    }
    catch (error) { if (cycle === sequence && authenticated) { const message = error.name === 'AbortError' ? 'Сервер не отвечает. Повторите попытку.' : error.message; $('air-error').textContent = snapshot ? message + ' Показаны последние полученные данные.' : message; $('air-error').hidden = false; } }
    finally { clearTimeout(timeout); if (cycle === sequence) { if (authenticated) timer = setTimeout(refresh, document.hidden ? 10000 : 2000); } }
  }
  function workspace(session) {
    window.VachaCastShell.setSession(session); authenticated = true; csrf = session.csrf; window.VachaCastBroadcast.init(csrf); $('header-session-actions').hidden = false; $('air-boot').hidden = true; $('air-login').hidden = true; $('air-workspace').hidden = false;
    window.VachaCastAirMonitor.init();
    void refresh();
  }
  $('air-login-form').addEventListener('submit', async event => {
    event.preventDefault(); $('air-login-button').disabled = true; $('air-login-error').hidden = true;
    try { const session = await request('/admin/api/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({password:$('air-password').value})}); $('air-password').value = ''; workspace(session); }
    catch (error) { $('air-login-error').textContent = error.message; $('air-login-error').hidden = false; }
    finally { $('air-login-button').disabled = false; }
  });
  $('logout').addEventListener('click', async () => {
    $('logout').disabled = true;
    try { await request('/admin/api/logout', {method:'POST',headers:{'x-vachacast-csrf':csrf}}); loginView(); }
    catch (error) { if (authenticated) { $('air-error').textContent = error.message; $('air-error').hidden = false; } }
    finally { $('logout').disabled = false; }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && authenticated) void refresh(); });
  window.addEventListener('pagehide', () => { authenticated = false; clearTimeout(timer); pending?.abort(); window.VachaCastAirMonitor.reset(); });
  document.addEventListener('vachacast-session-restored',event=>workspace(event.detail));
  setInterval(()=>{if(!document.hidden)tick();}, 250);
  document.addEventListener('vachacast-monitor-change',()=>{snapshot=undefined;void refresh();});
  document.addEventListener('vachacast-auth-expired', loginView);
  document.addEventListener('vachacast-broadcast-change', event => { syncAudio(event.detail); void refresh(); });
  window.VachaCastShell.getSession().then(workspace).catch(() => loginView());
})();
