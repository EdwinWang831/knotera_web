(() => {
  'use strict';
  const root = document.querySelector('#app'), nav = document.querySelector('#nav'), message = document.querySelector('#message');
  let me = null, registration = false, resetAvailable = false, tab = 'login', section = 'overview';
  let checkingSession = false, connectionLost = false;
  const connectionMessage = '连接暂时中断，正在自动重试；你的登录状态不会因此被清除。';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const statusName = {pending:'未启用',approved:'已启用',rejected:'未启用',suspended:'已暂停',deleting:'删除中'};
  // Where each provider hands out API keys; check these links when a provider moves its console.
  const providers = {dashscope:['阿里云百炼','https://bailian.console.aliyun.com/'],bigmodel:['智谱 BigModel','https://bigmodel.cn/usercenter/proj-mgmt/apikeys'],deepseek:['DeepSeek','https://platform.deepseek.com/api_keys'],siliconflow:['硅基流动','https://cloud.siliconflow.cn/account/ak'],openai:['OpenAI','https://platform.openai.com/api-keys'],openrouter:['OpenRouter','https://openrouter.ai/keys']};
  function note(text, error=false) { message.textContent=text; message.hidden=false; message.className=error?'error':''; }
  async function api(path, data) {
    const r = await fetch('/account/api/'+path, {method:data===undefined?'GET':'POST', headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':me?.csrf||''}, body:data===undefined?undefined:JSON.stringify(data)});
    const value = await r.json().catch(()=>null);
    if (!r.ok || value === null) {
      const error = new Error(value?.detail || '暂时无法连接网站，请稍后再试。');
      error.status = r.status;
      throw error;
    }
    return value;
  }
  async function action(button, fn) {
    button.disabled=true;
    try { await fn(); } catch(e) { note(e.message,true); } finally { button.disabled=!!button.dataset.cooldown; }
  }
  function auth() {
    nav.innerHTML='';
    document.body.dataset.view='auth';
    const closed=(tab==='register'&&!registration)||(tab==='reset'&&!resetAvailable);
    root.innerHTML=`<section class="card auth"><h1>欢迎来到 knotera</h1><p class="lede">你的书、笔记和学习记录，只属于你。</p><div class="tabs" role="tablist">${[['login','登录'],['register','注册'],['reset','找回密码']].map(([k,n])=>`<button type="button" role="tab" data-tab="${k}" aria-selected="${tab===k}">${n}</button>`).join('')}</div>${closed?'<p class="wnote">此功能暂未开放，管理员正在配置邮件服务。现有账号可正常登录。</p>':''}<form id="authform" class="form"><div class="field"><label for="email">${tab==='login'?'邮箱或现有用户名':'邮箱'}</label><input id="email" name="email" type="${tab==='login'?'text':'email'}" autocomplete="username" maxlength="254" required></div>${tab!=='login'?'<div class="field"><label for="code">邮箱验证码</label><div class="row"><input id="code" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" placeholder="6 位数字" required><button type="button" id="sendcode">获取验证码</button></div></div>':''}<div class="field"><label for="password">${tab==='reset'?'新密码':'密码'}</label><input id="password" name="password" type="password" autocomplete="${tab==='login'?'current-password':'new-password'}" ${tab==='login'?'':'minlength="12"'} maxlength="64" required>${tab!=='login'?'<small>至少 12 个字符，建议使用密码管理器生成。</small>':''}</div>${tab==='register'?'<p class="notice">验证邮箱后即可注册，书库和学习记录只属于你。模型调用使用你自己的 API Key；填写 Mathpix 为可选项。注册即表示同意<a href="/account/terms" target="_blank" rel="noopener">使用条款</a>和<a href="/account/privacy" target="_blank" rel="noopener">隐私政策</a>。</p>':''}<button class="primary full" type="submit" ${closed?'disabled':''}>${{login:'登录',register:'验证邮箱并注册',reset:'重置密码'}[tab]}</button></form></section>`;
    root.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;auth();});
    const f=root.querySelector('#authform');
    root.querySelector('#sendcode')?.addEventListener('click',e=>action(e.target,async()=>{
      if(!f.email.reportValidity())return;
      const r=await api('code',{email:f.email.value,purpose:tab==='reset'?'reset':'register'});note(r.message);
      let left=60;const b=e.target;b.dataset.cooldown='1';b.disabled=true;b.textContent=`${left} 秒后再发`;
      const timer=setInterval(()=>{left--;b.textContent=left?`${left} 秒后再发`:'获取验证码';b.disabled=left>0;if(!left){delete b.dataset.cooldown;clearInterval(timer);}},1000);
    }));
    f.onsubmit=e=>{e.preventDefault();action(f.querySelector('[type=submit]'),async()=>{
      const data=Object.fromEntries(new FormData(f));const r=await api(tab,data);note(r.message);
      if(tab==='reset'){tab='login';auth();return;}me=await api('me');await account();
    });};
  }
  function modelFields(tier,label,description) {
    const v=me.settings[tier];
    return `<fieldset><legend>${label}</legend><p class="notice">${description}</p><div class="field"><label for="${tier}-provider">服务商</label><select id="${tier}-provider" name="${tier}_provider">${Object.entries(providers).map(([k,[n]])=>`<option value="${k}" ${v.provider===k?'selected':''}>${n}</option>`).join('')}</select><a class="keylink" id="${tier}-console" target="_blank" rel="noopener"></a></div><div class="field"><label for="${tier}-model">模型名称</label><input id="${tier}-model" name="${tier}_model" value="${esc(v.model)}" list="${tier}-models" placeholder="填写服务商提供的模型名称" maxlength="160" autocomplete="off"><datalist id="${tier}-models"></datalist>${tier==='strong'?'<small>要让它查看页面图片，请选支持图片输入的模型。</small>':''}</div><div class="field"><label for="${tier}-key">API Key ${v.configured?'<span class="chip ok">已保存</span>':''}</label><input id="${tier}-key" name="${tier}_key" type="password" autocomplete="new-password" maxlength="512" placeholder="${v.configured?'留空保留现有 Key':'填写自己的 API Key'}"></div><div class="tierfoot"><button type="button" data-test="${tier}">测试连接</button><label class="check"><input type="checkbox" name="${tier}_clear">删除此模型配置</label></div><p class="result" id="${tier}-result" role="status" aria-live="polite"></p></fieldset>`;
  }
  const bytes=n=>n>=1024**3?`${+(n/1024**3).toFixed(2)} GB`:`${Math.round(n/1024**2)} MB`;
  const ready=()=>me.status==='approved'&&me.worker_status==='ready';
  const meter=(box,share)=>{const bar=box.querySelector('.meter i');if(bar)bar.style.width=(Math.min(1,share)*100).toFixed(1)+'%';};
  // The account page is grouped like a settings window; the address hash names the open group.
  function groups() {
    const own=me.legacy?[]:[['models','模型服务'],['ocr','文字识别'],['storage','存储空间']];
    return {user:[['overview','概览'],...own,['security','登录与安全']],admin:me.role==='admin'?[['mail','注册邮件'],['users','注册用户'],['quota','账号额度']]:[]};
  }
  const intro={overview:'账号状态和常用设置一览。',models:'调用模型的费用由你的服务商账号承担。JEV 自动选择由网站提供，不需要另填 Key。',ocr:'上传扫描版书籍和课件时，用来识别页面里的文字和公式。',storage:'书、课件和识别结果都保存在你自己的书库里。',security:'每次登录有效 7 天。',mail:'通过 Resend 发送注册验证码和找回密码邮件。',users:'查看注册者信息，管理账号的暂停与恢复。列表每 10 秒自动更新。',quota:'对所有邮箱注册账号生效，保存后立即生效。'};
  const pages={
    overview:()=>(me.legacy?'<section class="card"><p class="plain">你的书库和原有服务配置已保留。邮箱注册账号会在独立的数据空间中使用自己的模型服务。</p></section>':'<section class="card" id="start" hidden><header class="cardhead"><div><h2>开始使用</h2><p>完成下面几步，就可以在自己的书库里读书、提问。</p></div></header><ol class="steps"></ol></section>')+'<div class="tiles" id="tiles"></div>',
    models:()=>`<section class="card"><form id="settings" class="form"><div class="grid">${modelFields('weak','轻量模型','日常问答、整理和校对使用；开始学习前需要填写。')}${modelFields('strong','强模型','复杂推理、深入分析和复核使用，可选。')}</div><div class="actions"><p class="notice">Key 加密保存，保存后不会完整显示。服务更新会等待当前任务完成。</p><button class="primary" type="submit">保存模型设置</button></div></form></section>`,
    ocr:()=>`<section class="card"><form id="ocr" class="form"><fieldset><legend>Mathpix <span class="chip">可选</span></legend><p class="notice">未配置时使用本地中英文 OCR。复杂公式的识别效果可能较弱，建议对照原页。</p><div class="grid"><div class="field"><label for="math-id">App ID</label><input id="math-id" name="math_id" value="${esc(me.settings.mathpix.app_id)}" maxlength="160"><a class="keylink" href="https://accounts.mathpix.com/" target="_blank" rel="noopener">在 Mathpix 控制台创建 App ID 和 Key ↗</a></div><div class="field"><label for="math-key">App Key ${me.settings.mathpix.configured?'<span class="chip ok">已保存</span>':''}</label><input id="math-key" name="math_key" type="password" autocomplete="new-password" maxlength="512" placeholder="${me.settings.mathpix.configured?'留空保留已保存的 Key':'填写 Mathpix App Key'}"></div></div><label class="check"><input type="checkbox" name="math_clear">删除 Mathpix 配置，使用本地 OCR</label></fieldset><div class="actions"><p class="notice">Key 加密保存。服务更新会等待当前任务完成。</p><button class="primary" type="submit">保存识别设置</button></div></form></section>`,
    storage:()=>'<section class="card"><div id="usage"></div></section>',
    security:()=>`<section class="card"><div class="secrow"><div><b>这台设备</b><span>正在使用</span></div><button type="button" id="signout">退出登录</button></div><div class="secrow last"><div><b>其他设备</b><span id="sessions"></span></div><button type="button" id="others">退出其他设备</button></div></section><section class="card"><header class="cardhead"><div><h2>修改密码</h2><p>修改后所有设备都需要重新登录。${me.email?'忘记密码时，可以在登录页用邮箱找回。':''}</p></div></header><form id="passwordform" class="form"><div class="grid"><div class="field"><label for="oldpassword">原密码</label><input id="oldpassword" name="current" type="password" autocomplete="current-password" required></div><div class="field"><label for="newpassword">新密码</label><input id="newpassword" name="password" type="password" autocomplete="new-password" minlength="12" maxlength="64" required><small>至少 12 个字符。</small></div></div><div class="actions"><span></span><button class="primary" type="submit">修改并重新登录</button></div></form></section>${me.login||me.role==='admin'?'':'<section class="card"><header class="cardhead"><div><h2>删除账号</h2><p>账号和书库里的全部资料（书、课件、批注、问答、模型设置和 Key）都会从服务器上删除，不能恢复。</p></div></header><form id="deleteform" class="form"><div class="field"><label for="deletepassword">输入密码确认</label><input id="deletepassword" name="password" type="password" autocomplete="current-password" required></div><div class="actions"><span></span><button class="danger" type="submit">删除账号</button></div></form></section>'}`,
    mail:()=>'<section class="card" id="mailcard"></section>',
    users:()=>'<section class="card"><header class="cardhead"><div><h2>账号列表</h2><p>最近 300 个账号，新注册的在前。</p></div><button type="button" id="refreshusers">刷新列表</button></header><div id="users"></div></section>',
    quota:()=>'<section class="card"><form id="quotaform" class="form"><div class="field"><label for="storagegb">每个账号的存储上限（GB）</label><div class="row"><input id="storagegb" name="storage_gb" type="number" min="1" max="500" step="1" inputmode="numeric" required><button class="primary" type="submit">保存</button></div><small>书、课件和识别缓存都计入；处理中的临时文件可能短暂超出。</small></div></form></section><section class="card"><header class="cardhead"><div><h2>服务器磁盘</h2><p>用来判断可以给每个账号多少空间。</p></div></header><div id="disk"></div></section>',
  };
  const wire={
    models:()=>modelsForm(root.querySelector('#settings')),
    ocr:()=>{const f=root.querySelector('#ocr');f.onsubmit=e=>{e.preventDefault();action(f.querySelector('[type=submit]'),async()=>{
      const data=f.math_clear.checked?{mathpix:{clear:true}}:(f.math_id.value.trim()||f.math_key.value.trim())?{mathpix:{app_id:f.math_id.value,key:f.math_key.value}}:{};
      await saveSettings(data);
    });};},
    security:()=>{
      root.querySelector('#signout').onclick=e=>action(e.target,logout);
      root.querySelector('#others').onclick=e=>action(e.target,async()=>{const r=await api('sessions/others',{});me=await api('me');note(r.message);}).then(updateState);
      root.querySelector('#passwordform').onsubmit=e=>{e.preventDefault();action(e.target.querySelector('[type=submit]'),async()=>{const r=await api('password',Object.fromEntries(new FormData(e.target)));me=null;auth();note(r.message);});};
      const deletion=root.querySelector('#deleteform');
      if(deletion)deletion.onsubmit=e=>{e.preventDefault();if(!confirm('删除这个账号和书库里的全部资料？删除后不能恢复。'))return;action(e.target.querySelector('[type=submit]'),async()=>{const r=await api('delete',Object.fromEntries(new FormData(e.target)));me=null;auth();note(r.message);});};
    },
    mail:()=>mail(),
    users:async()=>{await users();root.querySelector('#refreshusers').onclick=e=>action(e.target,users);},
    quota:()=>quota(),
  };
  async function logout() {
    await api('logout',{});me=null;connectionLost=false;tab='login';history.replaceState(null,'',location.pathname);auth();note('已退出登录。');
  }
  async function saveSettings(data) {
    const r=await api('settings',data);me=await api('me');await show();note(r.message);
  }
  function renderStart() {
    const box=document.querySelector('#start');if(!box)return;
    const library=me.status!=='approved'?['wait','等待管理员启用账号。']:me.worker_status==='ready'?['done','独立的书库和服务已经就绪。']:me.worker_status==='error'?['bad','启动失败，系统会在几分钟后自动重试。']:['busy','正在准备独立的书库和服务，通常一两分钟。'];
    const weak=me.settings.weak.configured;
    box.hidden=ready()&&weak;
    const step=(state,title,text,extra='')=>`<li class="${state}"><i aria-hidden="true"></i><div><b>${title}</b><span>${text}</span></div>${extra}</li>`;
    box.querySelector('ol').innerHTML=step('done','验证邮箱',esc(me.email))+step(library[0],'准备个人书库',library[1])
      +step(weak?'done':'todo','填写轻量模型',weak?'已保存，可以随时修改。':'日常问答、整理和校对都要用到；使用你自己的 API Key。',weak?'':'<a class="button" href="#models">去填写</a>')
      +step('todo','开始阅读','上传第一本书或课件，划线、提问都会记在你自己的书库里。',ready()?'<a class="button primary" href="/course-library-v2/">进入我的书库</a>':'');
  }
  function renderTiles() {
    const box=document.querySelector('#tiles');if(!box)return;
    const tile=(href,label,value,detail,extra='')=>`<a class="tile" href="#${href}"><span>${label}</span><b>${value}</b><small>${detail}</small>${extra}</a>`;
    let html='';
    if(!me.legacy) {
      const w=me.settings.weak,m=me.settings.mathpix.configured;
      html+=tile('models','模型服务',w.configured?esc(providers[w.provider]?.[0]||w.provider):'还没有填写',w.configured?`轻量模型 · ${esc(w.model)}`:'开始学习前需要填写轻量模型');
      html+=tile('ocr','文字识别',m?'Mathpix':'本地 OCR',m?'公式识别使用你的 Mathpix':'可选：填写 Mathpix 改善公式识别');
      if(me.usage)html+=tile('storage','存储空间',bytes(me.usage.storage),`共 ${bytes(me.usage.storage_limit)}`,'<div class="meter"><i></i></div>');
    }
    html+=tile('security','登录与安全',`${me.sessions||1} 处登录`,me.sessions>1?'包括这台设备':'只有这台设备');
    box.innerHTML=html;
    if(me.usage)meter(box,me.usage.storage/me.usage.storage_limit);
  }
  function renderUsage() {
    const box=document.querySelector('#usage');if(!box||!me.usage)return;
    const u=me.usage,share=u.storage/u.storage_limit;
    box.innerHTML=`<div class="meterline"><span>书库存储</span><b>${bytes(u.storage)} / ${bytes(u.storage_limit)}</b></div><div class="meter${share>=.9?' full':''}"><i></i></div>${share>=1?'<p class="result bad">存储已满。删除不需要的资料后才能继续上传。</p>':''}<dl class="limits"><div><dt>单个文件</dt><dd>最大 ${bytes(u.upload_limit)}</dd></div><div><dt>强模型</dt><dd>每天最多 ${u.strong_daily_calls} 次深入分析，用完后当天改用轻量模型</dd></div><div><dt>模型费用</dt><dd>由你自己的服务商账号承担</dd></div></dl>`;
    meter(box,share);
  }
  function updateState() {
    const s=document.querySelector('#state');if(!s)return;
    let text=statusName[me.status]||me.status;
    if(me.status==='approved'&&me.worker_status!=='ready'&&me.worker_status!=='error')text+=' · 正在准备个人服务';
    if(me.worker_status==='error')text+=me.role==='admin'?' · '+me.error:' · 个人服务启动失败，系统会自动重试';
    s.textContent=text;
    s.dataset.tone=me.status==='suspended'||me.worker_status==='error'?'bad':me.status!=='approved'?'':me.worker_status==='ready'?'ok':'busy';
    const link=document.querySelector('#workspace');
    if(link)link.hidden=!ready();
    const others=document.querySelector('#sessions');
    if(others){others.textContent=me.sessions>1?`另有 ${me.sessions-1} 处登录`:'没有其他设备登录';root.querySelector('#others').disabled=me.sessions<2;}
    renderStart();renderTiles();renderUsage();
  }
  async function account() {
    document.body.dataset.view='account';
    nav.innerHTML='<button type="button" id="logout">退出登录</button>';
    nav.querySelector('#logout').onclick=e=>action(e.target,logout);
    const {user,admin}=groups(),link=([k,n])=>`<a href="#${k}" data-group="${k}">${n}</a>`;
    const since=me.login?'':`${new Date(me.created*1000).toLocaleDateString('zh-CN')} 注册`;
    root.innerHTML=`<div class="settings"><aside class="side"><div class="who"><b>${esc(me.email||me.login)}</b>${since?`<small>${since}</small>`:''}<p id="state"></p></div><nav class="groups" aria-label="设置分类">${user.map(link).join('')}${admin.length?`<span class="sep">管理</span>${admin.map(link).join('')}`:''}</nav><a id="workspace" class="button primary" href="/course-library-v2/" hidden>进入我的书库</a></aside><div class="pane" id="pane"></div></div>`;
    await show();
  }
  async function show() {
    const pane=root.querySelector('#pane');if(!pane)return;
    const {user,admin}=groups(),all=[...user,...admin],want=location.hash.slice(1);
    section=all.some(([k])=>k===want)?want:'overview';
    root.querySelectorAll('[data-group]').forEach(a=>a.dataset.group===section?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
    const current=root.querySelector('[aria-current=page]'),bar=current.parentElement;
    if(bar.scrollWidth>bar.clientWidth)bar.scrollLeft=current.offsetLeft-bar.offsetLeft-16;  // on phones the groups are one scrolling row
    const title=all.find(([k])=>k===section)[1];
    document.title=`${title} · knotera`;
    pane.innerHTML=`<header class="panehead"><h1>${title}</h1><p>${intro[section]}</p></header>${pages[section]()}`;
    updateState();
    await wire[section]?.();
  }
  function modelsForm(f) {
    for(const tier of ['weak','strong']) {
      const select=f.elements[tier+'_provider'],link=root.querySelector(`#${tier}-console`);
      const showLink=()=>{const [name,url]=providers[select.value];link.href=url;link.textContent=`在${/^[A-Za-z]/.test(name)?' ':''}${name}${/[A-Za-z]$/.test(name)?' ':''}控制台创建 API Key ↗`;};
      select.addEventListener('change',()=>{showLink();root.querySelector(`#${tier}-models`).innerHTML='';});showLink();
    }
    root.querySelectorAll('[data-test]').forEach(b=>b.onclick=()=>action(b,async()=>{
      const tier=b.dataset.test,out=root.querySelector(`#${tier}-result`);
      out.className='result';out.textContent='正在连接服务商…';
      try {
        const r=await api('settings/test',{tier,provider:f.elements[tier+'_provider'].value,model:f.elements[tier+'_model'].value,key:f.elements[tier+'_key'].value});
        out.className='result '+(r.ok?'ok':'bad');out.textContent=r.message+(!r.ok&&r.models.length?'可以从“模型名称”的下拉建议里选择。':'');
        root.querySelector(`#${tier}-models`).innerHTML=r.models.map(m=>`<option value="${esc(m)}"></option>`).join('');
      } catch(e) { out.className='result bad';out.textContent=e.message; }
    }));
    f.onsubmit=e=>{e.preventDefault();action(f.querySelector('[type=submit]'),async()=>{
      const data={};for(const tier of ['weak','strong']) {
        if(f.elements[tier+'_clear'].checked)data[tier]={clear:true};
        else if(f.elements[tier+'_model'].value.trim()||f.elements[tier+'_key'].value.trim())data[tier]={provider:f.elements[tier+'_provider'].value,model:f.elements[tier+'_model'].value,key:f.elements[tier+'_key'].value};
      }
      await saveSettings(data);
    });};
  }
  async function quota() {
    const q=await api('admin/quota'),f=root.querySelector('#quotaform'),box=root.querySelector('#disk');
    f.storage_gb.value=Math.round(q.storage_limit/1024**3);
    const used=q.disk.total-q.disk.free,worst=q.accounts*q.storage_limit;
    box.innerHTML=`<div class="meterline"><span>磁盘已用</span><b>${bytes(used)} / ${bytes(q.disk.total)}</b></div><div class="meter${q.disk.free<q.disk.total*.1?' full':''}"><i></i></div><dl class="limits"><div><dt>剩余空间</dt><dd>${bytes(q.disk.free)}</dd></div><div><dt>邮箱账号已用</dt><dd>${bytes(q.used)}</dd></div><div><dt>全部用满时</dt><dd>${q.accounts} 个账号 × ${bytes(q.storage_limit)} = ${bytes(worst)}</dd></div><div><dt>单个文件</dt><dd>最大 ${bytes(q.upload_limit)}</dd></div></dl>${worst>q.disk.free+q.used?'<p class="result bad">按当前上限，所有账号用满时会超过磁盘剩余空间。</p>':''}`;
    meter(box,used/q.disk.total);
    f.onsubmit=e=>{e.preventDefault();action(f.querySelector('[type=submit]'),async()=>{const r=await api('admin/quota',{storage_gb:Number(f.storage_gb.value)});me=await api('me');await quota();note(r.message);});};
  }
  async function mail() {
    const cfg=await api('admin/mail');
    root.querySelector('#mailcard').innerHTML=`<header class="cardhead"><div><h2>发信设置</h2><p>Resend 发信域名和 API Key。</p></div><span class="chip ${cfg.enabled?'ok':''}">${cfg.enabled?'注册已开放':cfg.tested?'测试邮件已发送 · 注册未开放':'注册未开放'}</span></header><div class="stack"><form id="mailform" class="form"><div class="grid"><div class="field"><label for="sender">发件邮箱</label><input id="sender" name="sender" type="email" value="${esc(cfg.sender)}" placeholder="accounts@notify.knotera.cn" required></div><div class="field"><label for="resendkey">Resend 发信 API Key ${cfg.configured?'<span class="chip ok">已保存</span>':''}</label><input id="resendkey" name="key" type="password" autocomplete="new-password" maxlength="512" placeholder="留空保留已保存的 Key"></div></div><div class="actions"><label class="check"><input name="enabled" type="checkbox" ${cfg.enabled?'checked':''} ${!cfg.tested?'disabled':''}>我已确认收到测试邮件，开放邮箱注册</label><button class="primary" type="submit">保存邮件配置</button></div></form><form id="testmail" class="form"><div class="field"><label for="testemail">测试收件邮箱</label><div class="row"><input id="testemail" name="email" type="email" placeholder="你能收到邮件的邮箱" required><button type="submit">发送测试邮件</button></div></div></form></div><details class="guide"><summary>Resend 免费方案怎么配置</summary><div><ol><li>在 Resend 添加发信域名 notify.knotera.cn。</li><li>把 Resend 提供的 DNS 记录原样添加到域名管理，并完成验证。</li><li>创建仅用于发信的 API Key，限制到该域名。</li><li>在上方填写发件邮箱和 Key，保存后发送测试邮件。</li><li>确认收到邮件，再勾选开放注册并保存。</li></ol><p class="notice">Resend 免费额度为每月 3,000 封、每天 100 封（以服务商最新条款为准）。网站对验证码另设了频率和总量限制。</p><a href="https://resend.com/domains" target="_blank" rel="noopener">打开 Resend 域名管理</a></div></details>`;
    const f=root.querySelector('#mailform');f.onsubmit=e=>{e.preventDefault();action(f.querySelector('button'),async()=>{await api('admin/mail',{sender:f.sender.value,key:f.key.value,enabled:f.enabled.checked});await mail();note('邮件配置已保存。');});};
    root.querySelector('#testmail').onsubmit=e=>{e.preventDefault();action(e.target.querySelector('button'),async()=>{const r=await api('admin/mail/test',{email:e.target.email.value});await mail();note(r.message);});};
  }
  async function users() {
    const r=await api('admin/users');
    const workerName={waiting:'准备中',preparing:'准备中',ready:'可用',stopped:'已停止',error:'需要检查'};
    const created=u=>new Date(u.created*1000).toLocaleString('zh-CN',{hour12:false});
    const tone={approved:'ok',suspended:'bad'};
    root.querySelector('#users').innerHTML=`<p class="notice">邮箱注册用户 <b class="count">${r.users.filter(u=>u.email&&!u.login).length}</b> 个</p><ul class="users">${r.users.map(u=>`<li class="user"><div class="uhead"><b>${esc(u.email||u.login)}</b><span class="chip ${tone[u.status]||''}">${esc(statusName[u.status])}</span></div><dl><div><dt>类型</dt><dd>${u.login?'现有账号':'邮箱注册'} · ${u.role==='admin'?'管理员':'普通用户'}</dd></div><div><dt>${u.login?'账号创建时间':'注册时间'}</dt><dd>${esc(created(u))}</dd></div><div><dt>个人服务</dt><dd class="${u.worker_status==='error'?'bad':''}">${esc(workerName[u.worker_status]||u.worker_status)}</dd></div></dl>${u.error?`<p class="uerr">${esc(u.error)}</p>`:''}${u.role!=='admin'?`<div class="uactions">${u.status!=='approved'?`<button type="button" data-id="${esc(u.id)}" data-status="approved">${u.status==='suspended'?'恢复账号':'启用账号'}</button>`:''}${u.status==='approved'?`<button type="button" class="danger" data-id="${esc(u.id)}" data-status="suspended">暂停账号</button>`:''}</div>`:''}</li>`).join('')}</ul>`;
    root.querySelectorAll('[data-status]').forEach(b=>b.onclick=()=>action(b,async()=>{await api('admin/users/'+b.dataset.id,{status:b.dataset.status});await users();note('账号状态已更新。');}));
  }
  async function checkSession(initial=false) {
    if(checkingSession || (!initial && !me && !connectionLost))return;
    checkingSession=true;
    try {
      const previous=me;
      me=await api('me');
      if(!previous || previous.id!==me.id)await account();
      else {updateState();if(me.role==='admin'&&section==='users')users().catch(()=>{});}
      if(connectionLost && message.textContent===connectionMessage)message.hidden=true;
      connectionLost=false;
    } catch(e) {
      if(e.status===401) {
        me=null;connectionLost=false;auth();
        if(!initial)note('登录已过期，请重新登录。');
      } else {
        connectionLost=true;
        if(!me) {
          document.body.dataset.view='connecting';nav.innerHTML='';
          root.innerHTML='<section class="card"><h1>暂时无法连接网站</h1><p class="notice">正在重新检查登录状态，恢复连接后会自动继续。</p><button type="button" id="retryconnection">重新连接</button></section>';
          root.querySelector('#retryconnection').onclick=()=>checkSession(true);
        }
        note(connectionMessage,true);
      }
    } finally {checkingSession=false;}
  }
  async function start() {
    try { const status=await api('status');registration=status.registration_enabled;resetAvailable=status.reset_available; } catch(e) {note(e.message,true);}
    await checkSession(true);
    addEventListener('hashchange',()=>{if(me&&root.querySelector('#pane')){message.hidden=true;show();}});
    setInterval(()=>checkSession(),10000);
  }
  start();
})();
