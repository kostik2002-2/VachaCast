"use strict";
(() => {
  const node=document.querySelector('meta[name="vachacast-bootstrap"]');
  let seed={};
  if(node){try{seed=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(node.content),c=>c.charCodeAt(0))));}catch{}}
  let session=Object.hasOwn(seed,'authenticated') ? (seed.session || null) : undefined, pending;
  let identity=seed.identity;
  const loginUrl=()=>'/admin?next='+encodeURIComponent(location.pathname+location.search);
  function clearSession(){document.body.classList.add('admin-login');session=null;const actions=document.getElementById('header-session-actions');if(actions)actions.hidden=true;}
  function setSession(value){document.body.classList.remove('admin-login');session=value;const actions=document.getElementById('header-session-actions');if(actions)actions.hidden=false;document.dispatchEvent(new Event('vachacast-session'));}
  function getSession(revalidate=false){
    if(!revalidate && session!==undefined)return session?Promise.resolve(session):Promise.reject(new Error('Войдите в админку'));
    if(pending)return pending;
    pending=fetch('/admin/api/session',{cache:'no-store',credentials:'same-origin'}).then(async response=>{
      if(!response.ok){if(response.status===401)clearSession();throw new Error(response.status===401?'Войдите в админку':'Не удалось проверить сеанс. Повторите попытку.');}
      const value=await response.json();setSession(value);return value;
    }).finally(()=>{pending=undefined;});
    return pending;
  }
  const applyLoginStation=name=>{const el=document.getElementById('login-station-name');if(el){const text=(name||'').trim();el.textContent=text;el.hidden=!text;}};
  const applyIdentity=value=>{identity=value;document.querySelectorAll('[data-station-name]').forEach(el=>{el.textContent=value.name;});applyLoginStation(value.name);};
  window.VachaCastShell={loginUrl,getSession,setSession,clearSession,get identity(){return identity;},about:seed.about};
  document.addEventListener('vachacast-identity',event=>applyIdentity(event.detail));
  if(identity)applyIdentity(identity);
  else applyLoginStation(seed.station_name);
  const logout=document.querySelector('[data-shell-logout]');
  logout?.addEventListener('click',async()=>{
    logout.disabled=true;
    try{
      const value=await getSession();const response=await fetch('/admin/api/logout',{method:'POST',credentials:'same-origin',headers:{'x-vachacast-csrf':value.csrf}});
      if(response.ok||response.status===401){clearSession();location.replace('/admin');}
      else{const error=await response.json();throw new Error(error.message||'Не удалось выйти');}
    }catch(error){const el=document.getElementById('page-error')||document.getElementById('editor-error');if(el){el.textContent=error.message;el.hidden=false;}}
    finally{logout.disabled=false;}
  });
  window.addEventListener('pageshow',event=>{
    if(event.persisted)getSession(true).then(value=>document.dispatchEvent(new CustomEvent('vachacast-session-restored',{detail:value}))).catch(()=>location.replace(loginUrl()));
  });
  const header=document.querySelector('.admin-header');
  const updateHeader=()=>document.documentElement.style.setProperty('--admin-header-height',header.getBoundingClientRect().height+'px');
  new ResizeObserver(updateHeader).observe(header);updateHeader();
})();
