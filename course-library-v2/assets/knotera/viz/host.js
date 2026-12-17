/* Running a visualisation program where it cannot do harm.
 *
 * A program is code a model wrote, so it runs in an iframe with sandbox="allow-scripts" only: an opaque origin, so
 * no access to knotera's page, storage or login; no popups, forms or navigation of the page; and a content security
 * policy of default-src 'none', so no requests of any kind. Everything it needs — KaTeX and the kit — is written into
 * the frame's document, so the frame never fetches anything. It reports its height and errors back by postMessage.
 *
 *   const viz = await KnoteraViz.mount(element, {code, theme: 'light', onError: message => …, onSize: height => …});
 *   viz.setTheme('dark'); viz.destroy();
 */
window.KnoteraViz = (() => {
  // next to this file; inlined into a page (the demo bundle) it has no address, and knotera's own layout is assumed
  const here = document.currentScript && document.currentScript.src ? new URL('.', document.currentScript.src) : new URL('assets/knotera/viz/', location.href);
  const sources = {};
  // srcdoc inherits the reader's CSP. Carry its nonce into the isolated frame's scripts.
  const nonce = document.currentScript?.nonce || '';
  const text = url => (sources[url] ||= fetch(url).then(r => { if (!r.ok) throw new Error('无法读取 ' + url); return r.text(); })
    .catch(e => { delete sources[url]; throw e; }));
  // keep inlined code from closing or commenting out its <script> element
  const inline = s => s.replace(/<\/(script)/gi, '<\\/$1').replace(/<!--/g, '<\\!--');
  const CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:";

  // the first thing in the frame: report errors, including the program's own SyntaxError, before anything can throw
  const BOOT_ERRORS = `window.__post = function (m) { m.knoteraViz = 1; parent.postMessage(m, '*'); };
addEventListener('error', function (e) { var m = String(e.message || e); if (!window.__program) window.__syntax = m; window.__post({type: 'error', message: m}); });
addEventListener('unhandledrejection', function (e) { window.__post({type: 'error', message: String(e.reason && e.reason.message || e.reason)}); });`;

  function documentFor(code, theme, kit, katex) {
    const html = `<!doctype html><html lang="zh-CN" style="color-scheme:${theme}"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body{margin:0;background:transparent}body{padding:1px}</style>
<script>${inline(katex)}</script><script>${inline(kit)}</script></head><body><div id="root"></div>
<script>${BOOT_ERRORS}</script>
<script>window.__program = function (K) {
${inline(code)}
};</script>
<script>(function () {
  var post = window.__post;
  var root = document.getElementById('root'), K = null, last = 0;
  addEventListener('message', function (e) {
    if (e.source !== parent || !e.data || e.data.type !== 'theme' || !K) return;
    document.documentElement.style.colorScheme = e.data.theme; K.setTheme(e.data.theme);
  });
  var size = function () { var h = Math.ceil(document.body.getBoundingClientRect().height); if (h !== last) { last = h; post({type: 'size', height: h}); } };
  new ResizeObserver(size).observe(document.body);
  // a program that does not parse never defines __program; its SyntaxError has already been posted
  if (typeof window.__program !== 'function') post({type: 'error', message: window.__syntax || '程序无法解析。', fatal: true});
  else try {
    K = KnoteraKit.run(root, window.__program, {theme: ${JSON.stringify(theme)}, math: 'mathml', onError: function (m) { post({type: 'error', message: m}); }});
    post({type: 'ready'});
  } catch (e) { post({type: 'error', message: String(e && e.message || e), fatal: true}); }
  size();
})();</script></body></html>`;
    return nonce ? html.replace(/<script>/g, `<script nonce="${nonce}">`) : html;
  }

  async function mount(container, o) {
    const theme = o.theme === 'dark' ? 'dark' : 'light';
    const [kit, katex] = await Promise.all([text(o.kitUrl || new URL('kit.js', here).href),
                                            text(o.katexUrl || new URL('../../../vendor/katex/katex.min.js', here).href)]);
    const frame = document.createElement('iframe');
    frame.setAttribute('sandbox', 'allow-scripts');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    frame.setAttribute('title', o.title || '可视化');
    frame.className = 'kviz-frame';
    frame.style.cssText = `display:block;width:100%;height:${o.height || 160}px;border:0;background:transparent;color-scheme:${theme}`;
    const errors = [];
    let settle;
    const ready = new Promise(resolve => { settle = resolve; });
    const listen = e => {
      if (e.source !== frame.contentWindow || !e.data || e.data.knoteraViz !== 1) return;
      const m = e.data;
      if (m.type === 'size' && Number.isFinite(m.height)) { frame.style.height = Math.max(40, Math.min(4000, m.height)) + 'px'; o.onSize && o.onSize(m.height); }
      else if (m.type === 'ready') settle({ok: true, errors});
      else if (m.type === 'error') {
        const message = String(m.message || '').slice(0, 500);
        errors.push(message);
        o.onError && o.onError(message, !!m.fatal);
        if (m.fatal) settle({ok: false, errors});
      }
    };
    addEventListener('message', listen);
    frame.srcdoc = documentFor(String(o.code), theme, kit, katex);
    container.appendChild(frame);
    return {
      frame, errors, ready,
      setTheme(name) { name = name === 'dark' ? 'dark' : 'light'; frame.style.colorScheme = name; frame.contentWindow && frame.contentWindow.postMessage({type: 'theme', theme: name}, '*'); },
      destroy() { removeEventListener('message', listen); frame.remove(); },
    };
  }

  return {mount};
})();
