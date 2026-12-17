(() => {
  const id = document.currentScript?.dataset.account;
  const owner = document.currentScript?.dataset.owner === '1';
  if (!/^[a-z0-9_-]{1,64}$/.test(id || '')) return;
  const prefix = 'knotera-account:' + id + ':';
  const get = Storage.prototype.getItem, set = Storage.prototype.setItem, remove = Storage.prototype.removeItem, key = Storage.prototype.key;
  if (owner) {
    for (const storage of [localStorage,sessionStorage]) {
      const keys=[];for(let i=0;i<storage.length;i++){const k=key.call(storage,i);if(k?.startsWith('course-library-v2.')||k?.startsWith('knotera.'))keys.push(k);}
      for(const k of keys)if(get.call(storage,prefix+k)===null)set.call(storage,prefix+k,get.call(storage,k));
    }
  }
  Storage.prototype.getItem = function(k) { return get.call(this, prefix + k); };
  Storage.prototype.setItem = function(k,v) { return set.call(this, prefix + k,v); };
  Storage.prototype.removeItem = function(k) { return remove.call(this, prefix + k); };
  Storage.prototype.clear = function() { const keys=[]; for(let i=0;i<this.length;i++){const k=key.call(this,i);if(k?.startsWith(prefix))keys.push(k);}keys.forEach(k=>remove.call(this,k)); };
  if (window.indexedDB && !owner) { const open=indexedDB.open.bind(indexedDB); indexedDB.open=(name,...args)=>open(prefix+name,...args); }
  const install = () => {
    const link = document.createElement('a');
    link.href = '/account/'; link.textContent = '账号与服务';
    const menu = document.querySelector('#meMenu');
    if (menu) {
      // The reader's 「我」 menu: ordinary rows, like 「收藏到 knotera」, above its closing note.
      const out = document.createElement('button');
      out.type = 'button'; out.textContent = '退出登录'; out.onclick = () => location.assign('/account/');
      for (const row of [link, out]) { row.className = 'prow'; row.setAttribute('role', 'menuitem'); menu.insertBefore(row, menu.querySelector('.note')); }
      fetch('/account/api/me').then(r => r.ok ? r.json() : null).then(me => {
        if (!me) return;
        const who = document.createElement('span');
        who.className = 'n'; who.textContent = who.title = me.email || me.login;
        who.style.cssText = 'max-width:150px;overflow:hidden;text-overflow:ellipsis;';
        link.appendChild(who);
        out.onclick = async () => {
          out.disabled = true;
          try { await fetch('/account/api/logout', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': me.csrf}, body: '{}'}); }
          finally { location.assign('/account/'); }
        };
      }).catch(() => {});
      return;
    }
    const target = document.querySelector('#mePop') || document.querySelector('header') || document.body;
    link.style.cssText = 'display:inline-block;padding:7px 12px;color:inherit;font:13px system-ui;text-decoration:none;border:1px solid #aaa6;border-radius:8px;margin:6px;';
    target.appendChild(link);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install();
  const original = window.fetch;
  window.fetch = async (...args) => {
    const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, location.href);
    if (url.origin === location.origin) {
      const init={...(args[1]||{})};
      init.headers=new Headers(args[1]?.headers || (args[0] instanceof Request ? args[0].headers : {}));
      init.headers.set('X-Knotera-Account',id);args[1]=init;
    }
    const result = await original(...args);
    if (url.origin === location.origin && (result.status === 401 || result.status === 409)) location.assign('/account/');
    return result;
  };
  const send=XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send=function(...args){this.setRequestHeader('X-Knotera-Account',id);return send.apply(this,args);};
})();
