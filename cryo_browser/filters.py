"""Автообновление списков блокировки (формат AdBlock Plus / uBlock и hosts)."""
import re
import urllib.request

from PyQt6.QtCore import QThread, pyqtSignal

from state import FILTER_DIR

LISTS = {
    "EasyList": "https://easylist.to/easylist/easylist.txt",
    "EasyPrivacy": "https://easylist.to/easylist/easyprivacy.txt",
    "uBlock-filters": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/filters.txt",
    "uBlock-unbreak": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/unbreak.txt",
    "RU-AdList": "https://easylist-downloads.adblockplus.org/advblock.txt",
    "AdGuard-DNS": "https://adguardteam.github.io/AdGuardSDNSFilter/Filters/filter.txt",
    "StevenBlack": "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts",
}

MAX_BYTES = 30 * 1024 * 1024
MIN_LINES = 50  # меньше — считаем, что скачалась не та страница, и старый список не трогаем
_HOSTS_RE = re.compile(r"^(?:0\.0\.0\.0|127\.0\.0\.1)\s+([a-z0-9][a-z0-9._-]*\.[a-z]{2,24})\s*(?:#.*)?$", re.I)
_SKIP_HOSTS = {"localhost.localdomain", "local", "broadcasthost", "ip6-localhost", "ip6-loopback"}
_UNSUPPORTED = ("#?#", "#$#", "#%#", "#@?#", "#@$#", "##+js(", "#@#+js(")


def clean(text):
    """Оставляет только строки, которые умеет разбирать движок (меньше места и быстрее загрузка)."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] == "!" or line[0] == "[":
            continue
        m = _HOSTS_RE.match(line)
        if m:
            dom = m.group(1).lower()
            if dom not in _SKIP_HOSTS and not dom.replace(".", "").isdigit():
                out.append(f"||{dom}^")
            continue
        if line[0] == "#" and not line.startswith(("##", "#@#")):
            continue  # комментарий в hosts-файле
        if any(u in line for u in _UNSUPPORTED):
            continue
        if len(line) > 2000:
            continue
        out.append(line)
    return "\n".join(out)


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "CryoBrowser-filter-updater"})
    with urllib.request.urlopen(req, timeout=40) as resp:  # HTTPS с проверкой сертификата
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("список слишком большой")
    return data.decode("utf-8", errors="ignore")


def update_all():
    """Скачивает все списки. Возвращает {имя: число строк или строка с ошибкой}."""
    results = {}
    for name, url in LISTS.items():
        try:
            text = clean(download(url))
            n = text.count("\n") + 1 if text else 0
            if n < MIN_LINES:
                raise ValueError("в списке слишком мало правил")
            tmp = FILTER_DIR / f"{name}.abp.tmp"
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(FILTER_DIR / f"{name}.abp")
            results[name] = n
        except Exception as e:  # один список не должен ломать остальные
            results[name] = f"ошибка: {e}"
    if any(isinstance(v, int) for v in results.values()):
        for old in FILTER_DIR.glob("*.txt"):  # списки доменов старых версий больше не нужны
            try:
                old.unlink()
            except OSError:
                pass
    return results


class UpdateThread(QThread):
    done = pyqtSignal(dict)

    def run(self):
        self.done.emit(update_all())
