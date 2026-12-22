"""Общее состояние Браузера Крио: пути, настройки, закладки, история."""
import copy
import json
import os
import sys
from pathlib import Path

APP_NAME = "Браузер Крио"
VERSION = "1.5.1"

if sys.platform == "win32":
    HOME = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "CryoBrowser"
elif sys.platform == "darwin":
    HOME = Path.home() / "Library" / "Application Support" / "cryo-browser"
else:
    HOME = Path.home() / ".config" / "cryo-browser"
WALLPAPER_DIR = HOME / "wallpapers"
DATA_DIR = HOME / "profile"
CONTAINER_DIR = HOME / "containers"
FILTER_DIR = HOME / "filters"
CONFIG_FILE = HOME / "config.json"
BOOKMARKS_FILE = HOME / "bookmarks.json"
HISTORY_FILE = HOME / "history.json"
VAULT_FILE = HOME / "vault.json"
for _d in (HOME, WALLPAPER_DIR, DATA_DIR, CONTAINER_DIR, FILTER_DIR):
    _d.mkdir(parents=True, exist_ok=True)

SEARCH = {
    "DuckDuckGo": "https://duckduckgo.com/?q={}",
    "Google": "https://www.google.com/search?q={}",
    "Яндекс": "https://yandex.ru/search/?text={}",
    "Bing": "https://www.bing.com/search?q={}",
    "Startpage": "https://www.startpage.com/do/search?q={}",
}

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
VIDEO_EXT = {".webm", ".mp4", ".ogv"}

# Цвета для контейнеров и групп: ключ → (эмодзи-квадрат, эмодзи-круг, hex, название)
COLORS = {
    "blue": ("🟦", "🔵", "#5aa9ff", "синий"),
    "green": ("🟩", "🟢", "#6fd08c", "зелёный"),
    "orange": ("🟧", "🟠", "#ffb45a", "оранжевый"),
    "purple": ("🟪", "🟣", "#b58cff", "фиолетовый"),
    "red": ("🟥", "🔴", "#ff6f6f", "красный"),
    "yellow": ("🟨", "🟡", "#f2d35c", "жёлтый"),
}

DEFAULTS = {
    "wallpaper": "",
    "search": "DuckDuckGo",
    "adblock": True,
    "random_wallpaper": False,
    "restore": False,
    "last_session": [],
    "pinned": [],
    "theme": "cryo",
    "mode": "dark",  # dark | light | system
    "vertical_tabs": False,
    "sidebar": False,
    "block_third_party_cookies": True,
    "filters_auto": True,
    "filters_updated": 0,
    "quick_links": [
        {"title": "Hoyolab", "url": "https://www.hoyolab.com/"},
        {"title": "Genshin Impact", "url": "https://genshin.hoyoverse.com/ru/home"},
        {"title": "Вики", "url": "https://genshin-impact.fandom.com/ru/wiki/Genshin_Impact_вики"},
        {"title": "YouTube", "url": "https://www.youtube.com/"},
    ],
    "containers": [
        {"name": "Работа", "color": "blue"},
        {"name": "Банк", "color": "green"},
        {"name": "Покупки", "color": "orange"},
        {"name": "Соцсети", "color": "purple"},
    ],
    "groups": {},
    "site_rules": {},
    "no_save_hosts": [],
    "google_login_fix": True, # Firefox-подпись на страницах входа Google
    "freeze_tabs": True,      # замораживать неактивные вкладки
    "freeze_minutes": 15,
    "sync_dir": "",           # папка для переноса профиля
}


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


CFG = copy.deepcopy(DEFAULTS)
CFG.update(read_json(CONFIG_FILE, {}))
if CFG["search"] not in SEARCH:
    CFG["search"] = "DuckDuckGo"
BOOKMARKS = read_json(BOOKMARKS_FILE, [])
HISTORY = read_json(HISTORY_FILE, [])


def save_config():
    write_json(CONFIG_FILE, CFG)


def save_bookmarks():
    write_json(BOOKMARKS_FILE, BOOKMARKS)


def save_history():
    write_json(HISTORY_FILE, HISTORY)


def collection():
    """Все обои пользователя (картинки, GIF, видео)."""
    ok = IMAGE_EXT | VIDEO_EXT
    return sorted(p for p in WALLPAPER_DIR.iterdir() if p.suffix.lower() in ok)
