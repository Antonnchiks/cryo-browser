"""Импорт закладок из Firefox, Chrome/Chromium/Brave/Edge/Vivaldi и HTML-файлов."""
import json
import os
import shutil
import sys
import sqlite3
import tempfile
from html.parser import HTMLParser
from pathlib import Path


def find_sources():
    """Находит браузеры с закладками на этом компьютере: [(название, путь)]."""
    home = Path.home()
    out = []
    if sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        ff_dirs = [appdata / "Mozilla/Firefox/Profiles"]
        chromes = {
            "Google Chrome": local / "Google/Chrome/User Data",
            "Chromium": local / "Chromium/User Data",
            "Brave": local / "BraveSoftware/Brave-Browser/User Data",
            "Microsoft Edge": local / "Microsoft/Edge/User Data",
            "Vivaldi": local / "Vivaldi/User Data",
            "Яндекс Браузер": local / "Yandex/YandexBrowser/User Data",
            "Opera": appdata / "Opera Software/Opera Stable",
        }
    else:
        ff_dirs = [home / ".mozilla/firefox", home / "snap/firefox/common/.mozilla/firefox",
                   home / ".var/app/org.mozilla.firefox/.mozilla/firefox"]
        chromes = {
            "Google Chrome": home / ".config/google-chrome",
            "Chromium": home / ".config/chromium",
            "Chromium (snap)": home / "snap/chromium/common/chromium",
            "Brave": home / ".config/BraveSoftware/Brave-Browser",
            "Microsoft Edge": home / ".config/microsoft-edge",
            "Vivaldi": home / ".config/vivaldi",
        }
    for base in ff_dirs:
        if base.is_dir():
            for p in sorted(base.glob("*/places.sqlite")):
                out.append((f"Firefox ({p.parent.name})", p))
    for name, base in chromes.items():
        profs = ["Default"] + [f"Profile {i}" for i in range(1, 6)]
        if name == "Opera":
            profs = [""]
        for prof in profs:
            p = base / prof / "Bookmarks"
            if p.is_file():
                out.append((f"{name} ({prof or 'основной'})", p))
    return out


def _firefox(path):
    with tempfile.TemporaryDirectory() as tmp:
        # Firefox держит базу открытой, поэтому читаем копию вместе с журналом WAL
        for suffix in ("", "-wal"):
            src = Path(str(path) + suffix)
            if src.exists():
                shutil.copy2(src, Path(tmp) / ("places.sqlite" + suffix))
        con = sqlite3.connect(str(Path(tmp) / "places.sqlite"))
        try:
            rows = con.execute(
                "SELECT b.title, p.url FROM moz_bookmarks b JOIN moz_places p ON b.fk = p.id "
                "WHERE b.type = 1 AND p.url LIKE 'http%'"
            ).fetchall()
        finally:
            con.close()
    return [{"title": t or u, "url": u} for t, u in rows]


def _walk_json(node, out):
    if isinstance(node, dict):
        url = node.get("url") or node.get("uri")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            out.append({"title": node.get("name") or node.get("title") or url, "url": url})
        for v in node.values():
            if isinstance(v, (dict, list)):
                _walk_json(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk_json(v, out)


class _HtmlLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self._href, self._text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            if self._href.startswith(("http://", "https://")):
                self.links.append({"title": "".join(self._text).strip() or self._href, "url": self._href})
            self._href = None


def load_bookmarks(path):
    path = Path(path)
    name = path.name.lower()
    if name.endswith(".sqlite"):
        found = _firefox(path)
    elif name == "bookmarks" or name.endswith(".json"):
        found = []
        _walk_json(json.loads(path.read_text(encoding="utf-8")), found)
    else:
        parser = _HtmlLinks()
        parser.feed(path.read_text(encoding="utf-8", errors="ignore"))
        found = parser.links
    seen, unique = set(), []
    for b in found:
        if b["url"] not in seen:
            seen.add(b["url"])
            unique.append(b)
    return unique
