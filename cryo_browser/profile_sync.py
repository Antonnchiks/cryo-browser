"""Перенос профиля Крио между компьютерами: зашифрованный файл .cryo.

Формат: b"CRYO1\\n" + соль (16 байт) + токен Fernet (внутри zip с JSON-файлами).
Ключ получается из пароля через PBKDF2-SHA256 (600 000 итераций).
Менеджер паролей (vault.json) уже зашифрован своим мастер-паролем и кладётся как есть.
"""
import base64
import io
import json
import os
import time
import zipfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

import state
from state import DEFAULTS, IMAGE_EXT, VIDEO_EXT

MAGIC = b"CRYO1\n"
ITERATIONS = 600_000
SYNC_FILE = "cryo-profile.cryo"
MAX_WALLPAPERS_BYTES = 300 * 1024 * 1024
MAX_ENTRY_BYTES = 400 * 1024 * 1024

PARTS = {
    "bookmarks": "Закладки",
    "settings": "Настройки, темы, быстрые ссылки, правила сайтов, контейнеры",
    "history": "История",
    "wallpapers": "Обои (могут быть большими)",
    "vault": "Менеджер паролей (остаётся под своим мастер-паролем)",
}

# Что переносим из настроек: только то, что имеет смысл на другом компьютере.
SETTING_KEYS = (
    "search", "adblock", "random_wallpaper", "restore", "theme", "mode", "vertical_tabs",
    "block_third_party_cookies", "filters_auto", "quick_links", "containers", "groups",
    "site_rules", "no_save_hosts", "freeze_tabs", "freeze_minutes",
)


class SyncError(Exception):
    pass


def _key(password, salt):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _safe_name(name):
    n = Path(str(name)).name
    if not n or n.startswith(".") or Path(n).suffix.lower() not in (IMAGE_EXT | VIDEO_EXT):
        return None
    return n


def _valid_bookmark(b):
    return (isinstance(b, dict) and isinstance(b.get("url"), str) and isinstance(b.get("title"), str)
            and b["url"].startswith(("http://", "https://")))


def _valid_history(e):
    return (isinstance(e, dict) and isinstance(e.get("url"), str) and isinstance(e.get("title"), str)
            and isinstance(e.get("ts"), int) and e["url"].startswith(("http://", "https://")))


def _same_type(value, default):
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, type(default))


def export_profile(path, password, parts):
    """Сохраняет выбранные части профиля в зашифрованный файл. Возвращает список записанных частей."""
    if len(password) < 8:
        raise SyncError("Пароль должен быть не короче 8 символов")
    buf = io.BytesIO()
    done = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if "bookmarks" in parts:
            z.writestr("bookmarks.json", json.dumps(state.BOOKMARKS, ensure_ascii=False))
            done.append("bookmarks")
        if "settings" in parts:
            cfg = {k: state.CFG[k] for k in SETTING_KEYS if k in state.CFG}
            wp = state.CFG.get("wallpaper") or ""
            cfg["wallpaper_name"] = Path(wp).name if wp else ""
            z.writestr("settings.json", json.dumps(cfg, ensure_ascii=False))
            done.append("settings")
        if "history" in parts:
            z.writestr("history.json", json.dumps(state.HISTORY, ensure_ascii=False))
            done.append("history")
        if "vault" in parts and state.VAULT_FILE.exists():
            z.writestr("vault.json", state.VAULT_FILE.read_text(encoding="utf-8"))
            done.append("vault")
        if "wallpapers" in parts:
            total = 0
            for f in sorted(state.WALLPAPER_DIR.iterdir()):
                if f.is_file() and _safe_name(f.name):
                    total += f.stat().st_size
                    if total > MAX_WALLPAPERS_BYTES:
                        raise SyncError("Обои занимают больше 300 МБ — снимите галочку «Обои» или удалите лишние")
                    z.write(f, "wallpapers/" + f.name)
            done.append("wallpapers")
        z.writestr("meta.json", json.dumps({"app": "cryo", "version": state.VERSION, "ts": int(time.time()),
                                            "parts": done}))
    salt = os.urandom(16)
    token = Fernet(_key(password, salt)).encrypt(buf.getvalue())
    out = Path(path)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(MAGIC + salt + token)
    tmp.replace(out)
    return done


def peek_profile(path, password):
    """Расшифровывает файл и возвращает (zipfile в памяти, meta)."""
    raw = Path(path).read_bytes()
    if not raw.startswith(MAGIC) or len(raw) < len(MAGIC) + 17:
        raise SyncError("Это не файл профиля Крио")
    salt = raw[len(MAGIC):len(MAGIC) + 16]
    try:
        data = Fernet(_key(password, salt)).decrypt(raw[len(MAGIC) + 16:])
    except InvalidToken:
        raise SyncError("Неверный пароль или файл повреждён") from None
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        meta = json.loads(z.read("meta.json"))
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise SyncError("Файл профиля повреждён") from None
    return z, meta


def _read(z, name):
    info = z.getinfo(name)
    if info.file_size > MAX_ENTRY_BYTES:
        raise SyncError(f"Слишком большая запись {name}")
    return z.read(info)


def import_profile(path, password, parts):
    """Загружает выбранные части. Закладки и история объединяются, настройки заменяются.

    Возвращает словарь с итогами. Файлы берутся только по известным именам (никакого extractall).
    """
    z, meta = peek_profile(path, password)
    have = set(meta.get("parts", []))
    res = {"parts": [], "bookmarks_added": 0, "history_added": 0, "wallpapers": 0}

    if "bookmarks" in parts and "bookmarks" in have:
        data = json.loads(_read(z, "bookmarks.json"))
        urls = {b["url"] for b in state.BOOKMARKS}
        for b in data if isinstance(data, list) else []:
            if _valid_bookmark(b) and b["url"] not in urls:
                state.BOOKMARKS.append({"title": b["title"], "url": b["url"]})
                urls.add(b["url"])
                res["bookmarks_added"] += 1
        state.save_bookmarks()
        res["parts"].append("bookmarks")

    if "history" in parts and "history" in have:
        data = json.loads(_read(z, "history.json"))
        seen = {(e["url"], e["ts"]) for e in state.HISTORY}
        for e in data if isinstance(data, list) else []:
            if _valid_history(e) and (e["url"], e["ts"]) not in seen:
                state.HISTORY.append({"url": e["url"], "title": e["title"], "ts": e["ts"]})
                seen.add((e["url"], e["ts"]))
                res["history_added"] += 1
        state.HISTORY.sort(key=lambda e: e["ts"])
        del state.HISTORY[:-2000]
        state.save_history()
        res["parts"].append("history")

    if "wallpapers" in parts and "wallpapers" in have:
        total = 0
        for info in z.infolist():
            if not info.filename.startswith("wallpapers/"):
                continue
            name = _safe_name(info.filename[len("wallpapers/"):])
            total += info.file_size
            if not name or total > MAX_WALLPAPERS_BYTES:
                continue
            dest = state.WALLPAPER_DIR / name
            if not dest.exists():
                dest.write_bytes(z.read(info))
                res["wallpapers"] += 1
        res["parts"].append("wallpapers")

    if "settings" in parts and "settings" in have:
        data = json.loads(_read(z, "settings.json"))
        if not isinstance(data, dict):
            raise SyncError("Файл профиля повреждён")
        for k in SETTING_KEYS:
            if k in data and k in DEFAULTS and _same_type(data[k], DEFAULTS[k]):
                state.CFG[k] = data[k]
        if state.CFG.get("search") not in state.SEARCH:
            state.CFG["search"] = "DuckDuckGo"
        name = _safe_name(data.get("wallpaper_name") or "")
        if name and (state.WALLPAPER_DIR / name).exists():
            state.CFG["wallpaper"] = str(state.WALLPAPER_DIR / name)
        state.save_config()
        res["parts"].append("settings")

    if "vault" in parts and "vault" in have:
        data = json.loads(_read(z, "vault.json"))
        if not (isinstance(data, dict) and "salt" in data and "blob" in data):
            raise SyncError("Хранилище паролей в файле повреждено")
        tmp = state.VAULT_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, state.VAULT_FILE)
        res["parts"].append("vault")
    return res
