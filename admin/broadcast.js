'use strict';
(() => {
  const button = document.querySelector('[data-broadcast-toggle]');
  let csrf = '', state, online = false, pending = false;
  function render(value, isOnline = online) {
    if (!value || (state && value.revision < state.revision)) return;
    state = value; online = isOnline;
    button.textContent = state.paused ? 'Эфир на паузе' : online ? 'Эфир идёт' : 'Поток неактивен';
    button.className = 'btn btn-sm ' + (state.paused ? 'btn-danger' : online ? 'btn-success' : 'btn-outline-secondary');
    button.title = state.paused ? 'Продолжить эфир' : 'Поставить эфир на паузу';
    button.setAttribute('aria-label', button.title); button.setAttribute('aria-pressed', String(state.paused));
    button.disabled = !csrf || pending;
  }
  window.VachaCastBroadcast = {
    init(token) { csrf = token; if (state) render(state); },
    reset() { csrf = ''; state = undefined; button.disabled = true; },
    render
  };
  button.addEventListener('click', async () => {
    if (!csrf || !state || pending) return;
    pending = true; render(state);
    const errorBox = document.getElementById('app-error') || document.getElementById('air-error') || document.getElementById('page-error');
    const controller = new AbortController(); const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch('/admin/api/broadcast', {signal:controller.signal,method:'POST',cache:'no-store',credentials:'same-origin',headers:{'content-type':'application/json','x-vachacast-csrf':csrf},body:JSON.stringify({paused:!state.paused,revision:state.revision})});
      const value = await response.json();
      if (response.status === 401) { window.VachaCastBroadcast.reset(); document.dispatchEvent(new Event('vachacast-auth-expired')); return; }
      if (value.broadcast) render(value.broadcast);
      if (!response.ok) throw new Error(value.message || 'Не удалось изменить состояние эфира.');
      errorBox.hidden = true;
      document.dispatchEvent(new CustomEvent('vachacast-broadcast-change', {detail:value.broadcast}));
    } catch (error) { errorBox.textContent = error.name === 'AbortError' ? 'Не удалось получить подтверждение. Дождитесь обновления состояния эфира.' : error.message; errorBox.hidden = false; }
    finally { clearTimeout(timeout); pending = false; if (state) render(state); }
  });
})();
