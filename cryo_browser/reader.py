"""Режим чтения: вытаскивает статью со страницы и показывает её в чистом виде."""

READER_JS = r"""
(function () {
  const BAD = 'script,style,nav,aside,footer,header,form,iframe,button,svg,noscript,select,input,textarea,'
            + '[role=navigation],[role=banner],[aria-hidden=true]';
  const score = new Map();
  for (const p of document.querySelectorAll('p')) {
    const t = (p.innerText || '').trim();
    if (t.length < 60) continue;
    const s = 1 + Math.min(Math.floor(t.length / 100), 3);
    const a = p.parentElement; if (!a) continue;
    score.set(a, (score.get(a) || 0) + s);
    const g = a.parentElement; if (g) score.set(g, (score.get(g) || 0) + s / 2);
  }
  let best = null, bs = 0;
  for (const [el, s] of score) {
    const len = (el.innerText || '').length || 1;
    let links = 0; el.querySelectorAll('a').forEach(a => links += (a.innerText || '').length);
    const adj = s * (1 - Math.min(links / len, 0.9));
    if (adj > bs) { bs = adj; best = el; }
  }
  if (!best || bs < 4) return false;
  const art = best.closest('article'); if (art) best = art;

  const ALLOW = {H1:1,H2:1,H3:1,H4:1,P:1,UL:1,OL:1,LI:1,BLOCKQUOTE:1,PRE:1,CODE:1,
                 STRONG:1,B:1,EM:1,I:1,BR:1,FIGURE:1,FIGCAPTION:1,A:1,IMG:1};
  function walk(src, dst) {
    for (const n of src.childNodes) {
      if (n.nodeType === 3) { dst.appendChild(document.createTextNode(n.nodeValue)); continue; }
      if (n.nodeType !== 1 || n.matches(BAD)) continue;
      const tag = n.tagName;
      if (tag === 'IMG') {
        const s = n.currentSrc || n.src;
        if (/^https?:/.test(s)) { const im = document.createElement('img'); im.src = s; im.alt = n.alt || ''; dst.appendChild(im); }
        continue;
      }
      if (ALLOW[tag]) {
        const el = document.createElement(tag.toLowerCase());
        if (tag === 'A' && /^https?:/.test(n.href)) el.href = n.href;
        walk(n, el); dst.appendChild(el);
      } else { walk(n, dst); }
    }
  }
  const body = document.createElement('div'); walk(best, body);
  const words = (body.innerText || body.textContent || '').trim().split(/\s+/).length;
  const h1 = best.querySelector('h1');
  const title = (h1 && h1.innerText.trim()) || document.title;
  if (h1) { const first = body.querySelector('h1'); if (first) first.remove(); }

  const style = document.createElement('style');
  style.textContent = `
    html,body{margin:0;background:__BG__;color:__TEXT__;}
    #cryo-reader{max-width:720px;margin:0 auto;padding:48px 24px 96px;font:19px/1.75 Georgia,'Noto Serif',serif;}
    #cryo-reader h1{font:600 34px/1.25 'Noto Sans',sans-serif;color:__ACCENT__;margin:.4em 0 .2em;}
    #cryo-reader h2,#cryo-reader h3,#cryo-reader h4{font-family:'Noto Sans',sans-serif;color:__GOLD__;margin-top:1.6em;}
    #cryo-reader a{color:__ACCENT__;} #cryo-reader img{max-width:100%;height:auto;border-radius:10px;margin:12px 0;}
    #cryo-reader blockquote{border-left:3px solid __GOLD__;margin:1em 0;padding:.2em 1em;opacity:.9;}
    #cryo-reader pre{background:rgba(0,0,0,.3);padding:12px;border-radius:8px;overflow:auto;font-size:15px;}
    #cryo-reader .meta{color:__GOLD__;font:13px 'Noto Sans',sans-serif;letter-spacing:1px;margin-bottom:28px;}
    #cryo-reader button{background:__GOLD__;color:#3b4255;border:0;border-radius:14px;padding:6px 16px;cursor:pointer;font:13px 'Noto Sans',sans-serif;}
  `;
  const wrap = document.createElement('div'); wrap.id = 'cryo-reader';
  const back = document.createElement('button'); back.textContent = '← Вернуться к странице';
  back.onclick = () => location.reload();
  const h = document.createElement('h1'); h.textContent = title;
  const meta = document.createElement('div'); meta.className = 'meta';
  meta.textContent = '❄ РЕЖИМ ЧТЕНИЯ · ≈ ' + Math.max(1, Math.round(words / 200)) + ' мин';
  wrap.append(back, h, meta, body);
  for (const a of [...document.documentElement.attributes]) document.documentElement.removeAttribute(a.name);
  for (const a of [...document.body.attributes]) document.body.removeAttribute(a.name);
  const ttl = document.createElement('title'); ttl.textContent = document.title || title;
  document.head.replaceChildren(ttl, style);
  document.body.replaceChildren(wrap);
  window.scrollTo(0, 0);
  return true;
})();
"""

# Перехват отправки форм с паролем (запускается в изолированном мире страницы).
PASSWORD_CAPTURE_JS = r"""
(function () {
  let last = 0;
  function send(pw) {
    try {
      const now = Date.now(); if (now - last < 2000 || !pw.value) return;
      const scope = pw.form || document;
      let user = '';
      for (const c of scope.querySelectorAll('input')) {
        const t = (c.getAttribute('type') || 'text').toLowerCase();
        if (c !== pw && ['text', 'email', 'tel'].includes(t) && c.value &&
            (c.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING)) user = c.value;
      }
      last = now;
      console.log('__CRYO_PW__' + JSON.stringify({u: user, p: pw.value}));
    } catch (e) {}
  }
  document.addEventListener('submit', e => {
    const pw = e.target.querySelector && e.target.querySelector('input[type=password]');
    if (pw) send(pw);
  }, true);
  document.addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target && e.target.type === 'password') send(e.target);
  }, true);
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('button,input[type=submit]'); if (!b) return;
    const f = b.form || b.closest('form'); const pw = f && f.querySelector('input[type=password]');
    if (pw) send(pw);
  }, true);
})();
"""

# Подстановка логина и пароля в форму (значения приходят как JSON-строки).
FILL_JS = r"""
(function (user, pass) {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const pw = [...document.querySelectorAll('input[type=password]')].find(vis);
  if (!pw) return false;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  function put(el, v) { setter.call(el, v); el.dispatchEvent(new Event('input', {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true})); }
  const scope = pw.form || document;
  let userEl = null;
  for (const c of scope.querySelectorAll('input')) {
    const t = (c.getAttribute('type') || 'text').toLowerCase();
    if (c !== pw && ['text', 'email', 'tel'].includes(t) && vis(c) &&
        (c.compareDocumentPosition(pw) & Node.DOCUMENT_POSITION_FOLLOWING)) userEl = c;
  }
  if (userEl && user) put(userEl, user);
  put(pw, pass);
  return true;
})(__USER__, __PASS__);
"""
