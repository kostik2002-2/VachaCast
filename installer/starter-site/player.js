'use strict';
(() => {
  const byId = id => document.getElementById(id), audio = byId('audio'), button = byId('play');
  let wanted = false, nativeReady = null, hls = null, policy = null, online = false, polling = null, request = null;
  const say = text => { byId('status').textContent = text; };
  const buttonText = text => { byId('play-label').textContent = text; button.dataset.active = String(wanted); document.body.dataset.playing = String(wanted); };
  audio.volume = 0.8;
  byId('volume').addEventListener('input', event => { audio.volume = Number(event.target.value) / 100; });
  function localPath(value, fallback) {
    if (typeof value !== 'string' || !value) return fallback;
    try { const url = new URL(value, location.href); return url.origin === location.origin ? url.href : fallback; }
    catch (_) { return fallback; }
  }
  function release() {
    if (hls) { hls.destroy(); hls = null; }
    if (nativeReady) { audio.removeEventListener('loadedmetadata', nativeReady); nativeReady = null; }
    audio.pause(); audio.removeAttribute('src'); audio.load();
    wanted = false; buttonText('Слушать');
  }
  function failed() {
    if (!wanted) return;
    release(); say('Связь прервалась. Нажмите «Слушать», чтобы подключиться снова.');
  }
  audio.addEventListener('error', failed);
  audio.addEventListener('playing', () => {
    if (!wanted) return;
    buttonText('Остановить');
    say(policy?.settings.mode === 'hls' ? 'Вы слушаете эфир с запасом около 10 минут.' : 'Вы слушаете эфир.');
  });
  audio.addEventListener('waiting', () => { if (wanted) say('Загружаем звук…'); });
  function playAudio() { audio.play().catch(() => { if (wanted) { release(); say('Не удалось запустить звук. Нажмите «Слушать» ещё раз.'); } }); }
  function start() {
    if (!policy || !online || !policy.ready) return;
    wanted = true; buttonText('Отменить'); say('Подключаем звук…');
    if (policy.settings.mode !== 'hls') {
      audio.src = localPath(policy.mp3, '/listen/vachacast/radio.mp3'); playAudio(); return;
    }
    const src = localPath(policy.hls, '/hls/live.m3u8');
    if (window.Hls?.isSupported()) {
      hls = new Hls({liveSyncDuration: policy.delay_seconds, maxBufferLength: 610,
        maxMaxBufferLength: 610, maxBufferSize: 64 * 1024 * 1024, backBufferLength: 0,
        maxLiveSyncPlaybackRate: 1});
      hls.on(Hls.Events.MANIFEST_PARSED, () => { if (wanted) playAudio(); });
      hls.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) failed(); });
      hls.loadSource(src); hls.attachMedia(audio);
    } else if (audio.canPlayType('application/vnd.apple.mpegurl')) {
      nativeReady = () => {
        if (!wanted) return;
        if (audio.seekable.length) audio.currentTime = Math.max(audio.seekable.start(0), audio.seekable.end(audio.seekable.length - 1) - policy.delay_seconds);
        playAudio();
      };
      audio.addEventListener('loadedmetadata', nativeReady, {once: true});
      audio.src = src;
    } else { release(); say('Этот браузер не поддерживает HLS. Откройте сайт в современном браузере.'); }
  }
  button.addEventListener('click', () => {
    if (wanted) { release(); say('Воспроизведение остановлено.'); }
    else start();
  });
  async function json(path, signal) {
    const response = await fetch(path, {cache: 'no-store', signal});
    if (!response.ok) throw new Error('Request unavailable');
    return response.json();
  }
  async function poll() {
    request = new AbortController();
    const timeout = setTimeout(() => request?.abort(), 8000);
    try {
      const [state, nextPolicy] = await Promise.all([json('/api/nowplaying', request.signal), json('/api/playback', request.signal)]);
      if (policy && policy.settings.mode !== nextPolicy.settings.mode && wanted) {
        release(); say('Режим эфира изменился. Нажмите «Слушать».');
      }
      policy = nextPolicy; online = state.is_online;
      document.body.dataset.online = String(online && policy.ready);
      byId('connection-state').textContent = online && policy.ready ? 'В эфире' : online ? 'Готовим эфир' : 'Вне эфира';
      byId('transport').textContent = policy.settings.mode === 'hls' ? 'HLS' : 'MP3';
      byId('station').textContent = state.station.name || 'Радио';
      document.title = state.station.name || 'Радио';
      byId('description').textContent = state.station.description || '';
      let song = state.now_playing?.song;
      if (policy.settings.mode === 'hls' && policy.ready) {
        try { song = (await json('/api/playback/gallery', request.signal)).now_playing?.song || song; } catch (_) {}
      }
      if (song) {
        byId('track').textContent = song.title || 'Без названия';
        byId('artist').textContent = song.artist || '';
        const art = localPath(song.art, 'cover.svg');
        if (byId('cover').src !== art) byId('cover').src = art;
      }
      button.disabled = !wanted && (!online || !policy.ready);
      if (!wanted && !online) say('Эфир пока не запущен. Владелец готовит музыку.');
      else if (!wanted && !policy.ready) {
        const minutes = Math.max(1, Math.ceil((policy.delay_seconds - policy.published_hls_seconds + 6) / 60));
        say('Радиостанция впервые накапливает запас HLS. Осталось примерно ' + minutes + ' мин. Когда запас готов, слушателям не нужно ждать эти 10 минут.');
      } else if (!wanted && byId('status').textContent.startsWith('Подключаемся')) say('Эфир готов. Нажмите «Слушать».');
    } catch (_) { if (!wanted) { button.disabled = true; say('Не удалось связаться с радио. Проверяем соединение…'); } }
    finally { clearTimeout(timeout); request = null; if (!document.hidden) polling = setTimeout(poll, 5000); }
  }
  document.addEventListener('visibilitychange', () => {
    clearTimeout(polling);
    if (document.hidden) request?.abort();
    else if (!request) poll();
  });
  window.addEventListener('pagehide', () => { clearTimeout(polling); request?.abort(); release(); });
  poll();
})();
