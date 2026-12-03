/* Public listener count. Unknown totals stay unknown instead of becoming zero. */
(() => {
  function reportedCount(value,mode) {
    const valid=n=>Number.isSafeInteger(n)&&n>=0;
    if(valid(value?.total_all_transports))return value.total_all_transports;
    if(value?.measurement==='active_audio_clients'&&valid(value.current))return value.current;
    if(mode==='mp3'&&value?.measurement==='icecast_connections'&&valid(value.current))return value.current;
    return null;
  }
  if(typeof module!=='undefined'&&module.exports){module.exports={reportedCount};return;}
  const element=document.getElementById('live-listeners');
  if(!element)return;
  let timer=0,request=null,stopped=false;
  const format=new Intl.NumberFormat('ru-RU');
  function render(count,message) {
    element.textContent='Слушателей: '+(count===null?'—':format.format(count));
    element.title=message;
  }
  async function refresh() {
    clearTimeout(timer);
    if(stopped||document.hidden||request)return;
    request=new AbortController();
    const timeout=setTimeout(()=>request?.abort(),6000);
    try {
      await window.VachaCastPlayback?.ready();
      const path=window.VachaCastSiteURL?window.VachaCastSiteURL('/api/listeners'):'/api/listeners';
      const response=await fetch(path,{cache:'no-store',signal:request.signal});
      if(!response.ok)throw new Error('Listener count unavailable');
      const value=await response.json();
      const count=reportedCount(value,window.VachaCastPlayback?.policy()?.mode);
      render(count,count===null?'Общий счётчик ожидает обновления сервера.':'Текущие подключения к радио по данным сервера.');
    } catch {
      render(null,'Не удалось обновить число слушателей.');
    } finally {
      clearTimeout(timeout);request=null;
      if(!stopped&&!document.hidden)timer=setTimeout(refresh,10000);
    }
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden){clearTimeout(timer);request?.abort();}
    else void refresh();
  });
  window.addEventListener('vachacast-playback-policy',()=>{if(!request)void refresh();});
  window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(timer);request?.abort();});
  window.addEventListener('pageshow',()=>{stopped=false;void refresh();});
  void refresh();
})();
