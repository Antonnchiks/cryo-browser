"""Стартовая страница Браузера Крио: тема стихии, обои (картинка, GIF, видео), быстрые ссылки, таймер смолы."""
import html
import json
from pathlib import Path

from state import IMAGE_EXT, VIDEO_EXT
from theme import palette

PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; img-src file: data:; media-src file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action https:;">
<title>Новая вкладка</title>
<style>
  :root { --gold:__GOLD__; --text:__TEXT__; --accent:__ACCENT__; --navy:__BG__; --panel:__PANEL__;
          --on-accent:__ONACCENT__; --surface:__SURFACE__; --surface-text:__SURFACETEXT__; --tshadow:__TSHADOW__; }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    font-family: "Noto Sans", "Ubuntu", sans-serif; color: var(--text);
    background:
      radial-gradient(ellipse at 20% 10%, __GLOW__, transparent 55%),
      linear-gradient(160deg, __G1__ 0%, __G2__ 55%, __G3__ 100%);
    __WALLPAPER__
    display: flex; flex-direction: column; align-items: center; justify-content: center; overflow: hidden;
  }
  video#wp { position: fixed; inset: 0; width: 100%; height: 100%; object-fit: cover; z-index: 0; }
  .veil { position: fixed; inset: 0; z-index: 1; background: linear-gradient(to bottom, __VEIL1__, __VEIL2__); }
  main { position: relative; z-index: 3; text-align: center; width: min(680px, 92vw); }
  .emblem { width: 84px; height: 84px; margin: 0 auto 14px; transform: rotate(45deg);
    border: 3px solid var(--gold); background: var(--panel);
    display: flex; align-items: center; justify-content: center; box-shadow: 0 0 28px __GLOW__; }
  .emblem span { transform: rotate(-45deg); font-size: 40px; color: var(--accent); text-shadow: 0 0 14px var(--accent); }
  h1 { margin: 0 0 4px; font-size: 38px; letter-spacing: 4px; font-weight: 600; text-shadow: var(--tshadow); }
  .sub { margin: 0 0 22px; color: var(--gold); letter-spacing: 6px; font-size: 12px; text-transform: uppercase; }
  .line { height: 2px; background: linear-gradient(90deg, transparent, var(--gold), transparent); margin: 0 auto 22px; width: 80%; }
  form { display: flex; background: var(--surface); border: 2px solid var(--gold); border-radius: 30px;
         overflow: hidden; box-shadow: 0 6px 30px rgba(0,0,0,.45); }
  input { flex: 1; border: 0; outline: 0; background: transparent; padding: 16px 24px; font-size: 17px; color: var(--surface-text); }
  button { border: 0; background: var(--gold); color: __BTNTEXT__; padding: 0 26px; font-size: 20px; cursor: pointer; }
  button:hover { background: var(--accent); color: var(--on-accent); }
  .links { display: flex; flex-wrap: wrap; gap: 14px; justify-content: center; margin-top: 28px; }
  .links a { width: 96px; text-decoration: none; color: var(--text); font-size: 12px; text-align: center; }
  .links .tile { width: 58px; height: 58px; margin: 0 auto 6px; border-radius: 16px; transform: rotate(0deg);
    background: var(--panel); border: 2px solid var(--gold); display: flex; align-items: center;
    justify-content: center; font-size: 26px; color: var(--accent); transition: .15s; }
  .links a:hover .tile { background: var(--accent); color: var(--on-accent); transform: translateY(-3px); }
  .links a span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-shadow: var(--tshadow); }
  .resin { position: fixed; left: 18px; bottom: 18px; z-index: 3; background: var(--panel);
    border: 2px solid var(--gold); border-radius: 18px; padding: 10px 16px; font-size: 13px; min-width: 210px; }
  .resin b { font-size: 22px; color: var(--accent); }
  .resin .t { opacity: .85; margin-top: 2px; }
  .resin input { padding: 4px 8px; font-size: 13px; width: 70px; border: 1px solid var(--gold); border-radius: 8px; background: var(--surface); color: var(--surface-text); }
  .resin button { padding: 4px 10px; font-size: 12px; border-radius: 8px; margin-left: 4px; }
  .flake { position: fixed; top: -20px; color: __FLAKECOLOR__; opacity: .75; z-index: 2; pointer-events: none;
           animation: fall linear infinite; text-shadow: 0 0 6px var(--accent); }
  @keyframes fall { to { transform: translateY(110vh) rotate(360deg); } }
</style>
</head>
<body>
__VIDEO__
<div class="veil"></div>
<main>
  <div class="emblem"><span>__ICON__</span></div>
  <h1>БРАУЗЕР КРИО</h1>
  <p class="sub">Стихия · __ELEMENT__</p>
  <div class="line"></div>
  <form id="f"><input id="q" autofocus placeholder="Поиск или адрес сайта…" autocomplete="off"><button>__ICON__</button></form>
  <div class="links">__LINKS__</div>
</main>
<div class="resin" id="resin">
  <div>🌙 Оригинальная смола: <b id="rv">—</b></div>
  <div class="t" id="rt">укажи текущее значение</div>
  <div style="margin-top:6px"><input id="ri" type="number" min="0" max="160" placeholder="0–160"><button id="rb">Задать</button></div>
</div>
<script>
  const T = __SEARCH__;
  document.getElementById('f').addEventListener('submit', e => {
    e.preventDefault();
    const v = document.getElementById('q').value.trim();
    if (!v) return;
    if (!v.includes(' ') && v.includes('.')) location.href = /^https?:/.test(v) ? v : 'https://' + v;
    else location.href = T.replace('{}', encodeURIComponent(v));
  });
  const FLAKE = '__FLAKE__';
  for (let i = 0; i < 22; i++) {
    const s = document.createElement('div');
    s.className = 'flake'; s.textContent = FLAKE;
    s.style.left = Math.random() * 100 + 'vw';
    s.style.fontSize = (10 + Math.random() * 16) + 'px';
    s.style.animationDuration = (9 + Math.random() * 14) + 's';
    s.style.animationDelay = (-Math.random() * 20) + 's';
    document.body.appendChild(s);
  }
  // Таймер смолы: 1 единица за 8 минут, максимум 160
  const MAX = 160, STEP = 480000;
  let mem = null;
  function load() { try { return JSON.parse(localStorage.getItem('cryo_resin') || 'null'); } catch (e) { return mem; } }
  function save(o) { mem = o; try { localStorage.setItem('cryo_resin', JSON.stringify(o)); } catch (e) {} }
  function fmt(ms) { const m = Math.ceil(ms / 60000); return Math.floor(m / 60) + ' ч ' + (m % 60) + ' мин'; }
  function render() {
    const st = load(); if (!st) return;
    const now = Date.now();
    const cur = Math.min(MAX, st.v + Math.floor((now - st.ts) / STEP));
    document.getElementById('rv').textContent = cur + ' / ' + MAX;
    const left = st.ts + (MAX - st.v) * STEP - now;
    document.getElementById('rt').textContent = cur >= MAX ? 'смола полная — трать!' : 'до полной: ' + fmt(left);
  }
  document.getElementById('rb').onclick = () => {
    const v = parseInt(document.getElementById('ri').value, 10);
    if (isNaN(v) || v < 0 || v > MAX) return;
    save({v: v, ts: Date.now()}); render();
  };
  render(); setInterval(render, 5000);
</script>
</body>
</html>
"""


def _wallpaper_parts(wallpaper):
    """Возвращает (css, video_html) для выбранных обоев."""
    if not wallpaper or not Path(wallpaper).exists():
        return "", ""
    p = Path(wallpaper)
    uri = html.escape(p.resolve().as_uri(), quote=True)
    ext = p.suffix.lower()
    if ext in VIDEO_EXT:
        return "", f'<video id="wp" src="{uri}" autoplay loop muted playsinline></video>'
    if ext in IMAGE_EXT:
        return f"background: url('{uri}') center / cover no-repeat fixed !important;", ""
    return "", ""


def _links_html(links):
    parts = []
    for l in links:
        url = str(l.get("url", ""))
        if not url.startswith(("http://", "https://")):
            continue
        title = str(l.get("title") or url)
        letter = html.escape(title[:1].upper())
        parts.append(
            f'<a href="{html.escape(url, quote=True)}"><div class="tile">{letter}</div>'
            f"<span>{html.escape(title)}</span></a>"
        )
    return "".join(parts)


def write_new_tab(home, wallpaper, search, theme_name="cryo", quick_links=(), mode="dark"):
    t = palette(theme_name, mode)
    css, video = _wallpaper_parts(wallpaper)
    glow = t["accent"] + "59"  # ~35% прозрачности
    page = PAGE
    for key, value in {
        "__GOLD__": t["gold"], "__TEXT__": t["text"], "__ACCENT__": t["accent"], "__BG__": t["bg"],
        "__PANEL__": t["panel"], "__ONACCENT__": t["on_accent"], "__SURFACE__": t["surface"],
        "__SURFACETEXT__": t["surface_text"], "__TSHADOW__": t["tshadow"], "__VEIL1__": t["veil1"],
        "__VEIL2__": t["veil2"], "__BTNTEXT__": t["btn_text"], "__FLAKECOLOR__": t["flake"],
        "__GLOW__": glow, "__G1__": t["g1"], "__G2__": t["g2"], "__G3__": t["g3"],
        "__WALLPAPER__": css, "__VIDEO__": video, "__ICON__": t["icon"], "__ELEMENT__": t["title"],
        "__LINKS__": _links_html(quick_links), "__SEARCH__": json.dumps(search),
        "__FLAKE__": t["icon"] if theme_name == "cryo" else "✦",
    }.items():
        page = page.replace(key, value)
    out = Path(home) / "newtab.html"
    out.write_text(page, encoding="utf-8")
    return out
