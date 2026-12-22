"""Блокировщик рекламы и трекеров для Браузера Крио."""
import json
import os
import sys

from PyQt6.QtCore import QThread, pyqtSignal

from engine import OTHER, FilterEngine, host_chain
from state import FILTER_DIR, HOME

# Встроенный минимум: работает даже до первой загрузки списков.
BUILTIN_DOMAINS = {
    "doubleclick.net", "googlesyndication.com", "googleadservices.com",
    "adservice.google.com", "amazon-adsystem.com", "adnxs.com", "adsrvr.org",
    "advertising.com", "taboola.com", "outbrain.com", "criteo.com", "criteo.net",
    "rubiconproject.com", "pubmatic.com", "openx.net", "casalemedia.com",
    "moatads.com", "smartadserver.com", "adform.net", "yieldmo.com", "teads.tv",
    "mgid.com", "revcontent.com", "zedo.com", "adcolony.com", "ads.yahoo.com",
    "yandexadexchange.net", "an.yandex.ru", "awaps.yandex.net", "adfox.ru",
    "mc.yandex.ru", "ads.vk.com", "ad.mail.ru", "popads.net", "propellerads.com",
    "exoclick.com", "juicyads.com", "adsterra.com", "hilltopads.net", "clickadu.com",
    "google-analytics.com", "googletagmanager.com", "googletagservices.com",
    "scorecardresearch.com", "quantserve.com", "hotjar.com", "mixpanel.com",
    "segment.io", "fullstory.com", "mouseflow.com", "crazyegg.com",
    "connect.facebook.net", "analytics.twitter.com", "ads-twitter.com",
    "px.ads.linkedin.com", "bat.bing.com", "clarity.ms", "demdex.net",
    "everesttech.net", "krxd.net", "bluekai.com", "appsflyer.com", "amplitude.com",
}

# Эти домены нельзя блокировать никогда: на них держатся сайты и видео.
ALLOW = {"gstatic.com", "googlevideo.com", "ytimg.com", "youtube.com", "youtu.be",
         "google.com", "googleusercontent.com", "ggpht.com"}

CUSTOM_LIST = HOME / "blocklist.txt"


def _load_custom():
    """Свой список: по домену в строке или формат hosts (0.0.0.0 domain)."""
    out = set()
    if not CUSTOM_LIST.exists():
        return out
    for line in CUSTOM_LIST.read_text(errors="ignore").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        dom = line.split()[-1].lower()
        if "." in dom and dom not in ("localhost", "localhost.localdomain"):
            out.add(dom)
    return out


class FilterLoader(QThread):
    """Читает и разбирает списки в фоне, чтобы окно открывалось сразу."""
    done = pyqtSignal(object)

    def run(self):
        eng = FilterEngine()
        try:
            eng.load_dir(FILTER_DIR)
            for f in FILTER_DIR.glob("*.txt"):  # старые списки доменов (версии 1.2.x)
                eng.block_domains.update(x for x in f.read_text(errors="ignore").split() if "." in x)
        except OSError:
            pass
        self.done.emit(eng)


# Скрипт скрытия рекламных блоков. Данные подставляются отдельно (как JSON), тело не меняется.
_COSMETIC_BODY = r"""
  // Скрипт может прийти с опозданием (от предыдущего сайта): применяем только к своему сайту и один раз.
  if (location.hostname !== HOST || window.__cryoHide) return;
  window.__cryoHide = true;
  const hostCss = HOSTCSS;
  function add(text) {
    const t = document.head || document.documentElement;
    if (!t) { setTimeout(() => add(text), 5); return; }
    const s = document.createElement('style'); s.textContent = text; t.appendChild(s);
  }
  const base = hostCss + GENCSS;
  if (base) add(base);
  if (!IDS.size && !CLS.size) return;
  const seen = new Set(); let q = []; let timer = null;
  function consider(el) {
    if (el.id && IDS.has(el.id) && !seen.has('#' + el.id)) { seen.add('#' + el.id); q.push('#' + CSS.escape(el.id)); }
    const cl = el.classList;
    if (cl && cl.length) for (const c of cl) {
      if (CLS.has(c) && !seen.has('.' + c)) { seen.add('.' + c); q.push('.' + CSS.escape(c)); }
    }
  }
  function scan(root) {
    if (!root || root.nodeType !== 1) return;
    consider(root);
    for (const k of root.querySelectorAll('[id],[class]')) consider(k);
  }
  function flush() {
    timer = null; if (!q.length) return;
    const text = q.map(s => s + '{display:none!important}').join('\n'); q = []; add(text);
  }
  function schedule() { if (!timer) timer = setTimeout(flush, 60); }
  function init() {
    scan(document.documentElement); schedule();
    new MutationObserver(ms => {
      for (const m of ms) {
        if (m.type === 'attributes') consider(m.target);
        else for (const n of m.addedNodes) scan(n);
      }
      schedule();
    }).observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'id']});
  }
  if (document.readyState !== 'loading') init();
  else document.addEventListener('DOMContentLoaded', init, {once: true});
"""


class AdBlocker:
    def __init__(self):
        self.enabled = True
        self.count = 0
        self.site_off = set()  # сайты, где щит выключен
        self.builtin = BUILTIN_DOMAINS | _load_custom()
        self.engine = FilterEngine()  # пустой, пока списки не загрузились
        self.loaded = False
        self._loader = None
        self._queued = None
        if os.environ.get("CRYO_BLOCK_LOG"):  # диагностика: запускайте  CRYO_BLOCK_LOG=1 cryo-browser
            inner = self.is_blocked

            def logged(host, url, *args, **kw):
                r = inner(host, url, *args, **kw)
                if r and any(x in host for x in ("youtube", "googlevideo", "ytimg", "google", "gstatic", "ggpht")):
                    print("[блок]", url[:220], file=sys.stderr, flush=True)
                return r
            self.is_blocked = logged

    # ---------- загрузка списков ----------
    def reload_async(self, on_done=None):
        if self._loader is not None and self._loader.isRunning():
            self._queued = on_done or (lambda: None)  # перечитаем сразу после текущей загрузки
            return
        self.builtin = BUILTIN_DOMAINS | _load_custom()
        loader = FilterLoader()
        loader.done.connect(lambda eng: self._set_engine(eng, on_done))
        self._loader = loader
        loader.start()

    def _set_engine(self, eng, on_done):
        self.engine = eng  # одно присваивание: поток запросов видит либо старый, либо новый движок
        self.loaded = True
        queued, self._queued = self._queued, None
        if queued is not None:
            if on_done:
                on_done()
            self._loader.wait(2000)  # поток уже закончил работу, ждём его полного выхода
            self.reload_async(queued)
        elif on_done:
            on_done()

    def wait_loaded(self):
        if self._loader is not None:
            self._loader.wait(15000)

    def stats(self):
        e = self.engine
        return {"network": e.network_rules + len(self.builtin), "cosmetic": e.cosmetic_rules, "loaded": self.loaded}

    # ---------- решения ----------
    def _site_disabled(self, first_party, host):
        if not self.site_off:
            return False
        for h in (first_party, host):
            if h and any(x in self.site_off for x in host_chain(h.lower())):
                return True
        return False

    def is_blocked(self, host, url, first_party="", rtype=OTHER, main_frame=False):
        if not self.enabled or not host:
            return False
        host = host.lower()
        fp = (first_party or "").lower()
        if self._site_disabled(fp, host):
            return False
        eng = self.engine
        if eng.site_allowed(host, fp):
            return False
        # 1) блокировка по домену
        in_allow = any(host == a or host.endswith("." + a) for a in ALLOW)
        if not in_allow or host in self.builtin or host in eng.block_domains:
            chain = host_chain(host)[:-1]
            if any(h in self.builtin for h in chain) or eng.domain_blocked(host):
                if eng.excepted(url.lower(), host, fp, rtype):
                    return False
                self.count += 1
                return True
        if main_frame:
            return False  # переходы на страницы по шаблонным правилам не режем
        # 2) шаблонные правила EasyList
        if eng.match_network(url.lower(), host, fp, rtype):
            self.count += 1
            return True
        return False

    def cosmetic_script(self, host):
        """Скрипт, скрывающий рекламные блоки на странице этого сайта (или пустая строка)."""
        if not self.enabled or not host:
            return ""
        host = host.lower()
        if self._site_disabled("", host) or self.engine.site_allowed(host, ""):
            return ""
        css, generic_off = self.engine.host_css(host)
        if generic_off:
            gcss, ids, cls = '""', "[]", "[]"
        else:
            gcss, ids, cls = self.engine.generic_js()
        if not css and gcss == '""' and ids == "[]" and cls == "[]":
            return ""
        return ("(function(){const HOST=%s,HOSTCSS=%s,GENCSS=%s,IDS=new Set(%s),CLS=new Set(%s);"
                % (json.dumps(host), json.dumps(css), gcss, ids, cls)) + _COSMETIC_BODY + "})();"


COSMETIC_CSS = """
ins.adsbygoogle, .adsbygoogle, [id^="google_ads"], [id^="div-gpt-ad"],
iframe[src*="doubleclick.net"], iframe[src*="googlesyndication"],
.ad-banner, .ad-container, .ad-slot, .advert, .advertisement, .ads-banner,
[class*="sponsored-"], [data-ad-slot], [data-google-query-id],
.yandex-rtb, [id^="yandex_rtb"], [class*="adfox"],
#masthead-ad, ytd-ad-slot-renderer, ytd-in-feed-ad-layout-renderer,
ytd-banner-promo-renderer, ytd-statement-banner-renderer,
ytd-display-ad-renderer, ytd-promoted-sparkles-web-renderer,
ytd-player-legacy-desktop-watch-ads-renderer, ytd-companion-slot-renderer,
.ytp-ad-overlay-container, .ytp-ad-module, #player-ads,
ytd-merch-shelf-renderer, ytd-engagement-panel-section-list-renderer[target-id="engagement-panel-ads"]
{ display: none !important; }
"""

# Общий кусочек: функции-обёртки выглядят «родными» (toString), чтобы сайт не заметил подмену.
JS_MASK = r"""
  const __nat = new WeakMap();
  const __ts = Function.prototype.toString;
  const __fake = function toString() { return __nat.has(this) ? __nat.get(this) : __ts.call(this); };
  __nat.set(__fake, 'function toString() { [native code] }');
  try { Object.defineProperty(Function.prototype, 'toString', { value: __fake, writable: true, configurable: true }); } catch (e) {}
  function mask(fn, name) { __nat.set(fn, 'function ' + name + '() { [native code] }'); return fn; }
"""

# Вход в аккаунт Google: страницы входа отказывают встроенным браузерам (QtWebEngine).
# Как у qutebrowser и других: на страницах входа представляемся Firefox'ом
# (заголовок User-Agent задаёт перехватчик запросов, здесь — то, что видит скрипт страницы).
GOOGLE_LOGIN_HOSTS = ("accounts.google.com", "accounts.youtube.com")

GOOGLE_LOGIN_JS = r"""
(function () {
  if (!/^accounts\.(google|youtube)\.com$/.test(location.hostname)) return;
  if (window.__cryoGL) return; window.__cryoGL = true;
  __MASK__
  const UA = __UA__;
  const N = Navigator.prototype;
  function def(k, v) {
    const d = Object.getOwnPropertyDescriptor(N, k);
    const g = mask(function () { return v; }, 'get ' + k);
    try { Object.defineProperty(N, k, { get: g, set: d && d.set, enumerable: d ? d.enumerable : true, configurable: true }); } catch (e) {}
  }
  def('userAgent', UA);
  def('appVersion', __APPVER__);
  def('vendor', '');
  def('productSub', '20100101');
  def('userAgentData', undefined);
  try { delete window.chrome; } catch (e) {}
})();
""".replace("__MASK__", JS_MASK)

