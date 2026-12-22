#!/usr/bin/env python3
"""Браузер Крио 1.3 — браузер на PyQt6 / Qt WebEngine для Linux (Ubuntu) и Windows."""
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import zlib
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QSize, QStandardPaths, QStringListModel, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PyQt6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)

try:  # Qt >= 6.8
    from PyQt6.QtWebEngineCore import QWebEnginePermission
except ImportError:
    QWebEnginePermission = None
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import filters
import importer
from adblock import COSMETIC_CSS, GOOGLE_LOGIN_HOSTS, GOOGLE_LOGIN_JS, AdBlocker
from engine import DOC, FONT, IMAGE, MEDIA, OBJECT, OTHER, PING, SCRIPT, STYLE, SUBDOC, WS, XHR
from dialogs import (
    ContainersDialog,
    DownloadsDialog,
    HistoryDialog,
    PasswordsDialog,
    QuickLinksDialog,
    RegionGrabber,
    SyncDialog,
    SettingsDialog,
    SiteDialog,
)
from newtab import write_new_tab
from reader import FILL_JS, PASSWORD_CAPTURE_JS, READER_JS
from state import (
    APP_NAME, BOOKMARKS, CFG, COLORS, HISTORY, HOME, SEARCH, VERSION,
    CONTAINER_DIR, DATA_DIR, collection, save_bookmarks, save_config, save_history,
)
from theme import MODES, THEMES, build_qss, palette, theme

try:
    from vault import Vault

    VAULT = Vault()
except ImportError:  # нет python3-cryptography
    VAULT = None

def system_is_dark():
    """Тёмная ли тема в системе (Qt ≥ 6.5 спрашивает систему, иначе смотрим на палитру)."""
    from PyQt6.QtGui import QGuiApplication, QPalette
    try:
        cs = QGuiApplication.styleHints().colorScheme()
        if cs == Qt.ColorScheme.Dark:
            return True
        if cs == Qt.ColorScheme.Light:
            return False
    except AttributeError:
        pass
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def effective_mode(mode=None):
    mode = mode or CFG.get("mode", "dark")
    if mode == "system":
        return "dark" if system_is_dark() else "light"
    return mode if mode in ("dark", "light") else "dark"


# Домены входа, которым разрешены сторонние куки (иначе вход в аккаунт зацикливается)
LOGIN_COOKIE_HOSTS = ("accounts.google.com", "accounts.youtube.com", "login.microsoftonline.com",
                      "login.live.com", "appleid.apple.com", "id.vk.com", "passport.yandex.ru")

RISKY = (".sh", ".run", ".deb", ".appimage", ".exe", ".bat", ".jar", ".desktop",
         ".py", ".bin", ".rpm", ".msi", ".scr", ".com", ".ps1", ".vbs", ".cmd", ".lnk", ".reg")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
WINDOWS = []      # открытые окна
ALL_WINDOWS = []  # все созданные окна (для корректного завершения)

# Какие запросы разрешений сайта мы понимаем (остальные — всегда отказ)
PERM_NEW, PERM_OLD = {}, {}
_NAMES = (("MediaVideoCapture", "camera"), ("MediaAudioCapture", "mic"),
          ("MediaAudioVideoCapture", "camera+mic"), ("Geolocation", "location"))
if QWebEnginePermission is not None:
    for _n, _c in _NAMES:
        if hasattr(QWebEnginePermission.PermissionType, _n):
            PERM_NEW[getattr(QWebEnginePermission.PermissionType, _n)] = _c
for _n, _c in _NAMES:
    if hasattr(QWebEnginePage.Feature, _n):
        PERM_OLD[getattr(QWebEnginePage.Feature, _n)] = _c
PERM_TEXT = {"camera": "камеру", "mic": "микрофон", "location": "геолокацию"}


def _build_type_bits():
    """Тип ресурса Qt → тип правила AdBlock (имена перечисления зависят от версии Qt)."""
    rt = QWebEngineUrlRequestInfo.ResourceType
    bits = {}
    for name, bit in (("Script", SCRIPT), ("Image", IMAGE), ("Stylesheet", STYLE), ("Object", OBJECT),
                      ("PluginResource", OBJECT), ("Xhr", XHR), ("SubFrame", SUBDOC), ("Ping", PING),
                      ("CspReport", PING), ("Media", MEDIA), ("FontResource", FONT), ("MainFrame", DOC),
                      ("WebSocket", WS), ("Favicon", IMAGE)):
        v = getattr(rt, "ResourceType" + name, None)
        if v is not None:
            bits[v] = bit
    return bits, rt.ResourceTypeMainFrame


TYPE_BITS, MAIN_FRAME = _build_type_bits()


def is_newtab(url):
    if not url.isLocalFile():
        return False
    try:
        return os.path.normcase(os.path.realpath(url.toLocalFile())) == os.path.normcase(os.path.realpath(HOME / "newtab.html"))
    except OSError:
        return False


def container_color(name):
    return next((c["color"] for c in CFG["containers"] if c["name"] == name), "blue")


# ───────────────────────── сеть и безопасность ─────────────────────────
def firefox_identity():
    """(User-Agent, navigator.appVersion) Firefox'а для страниц входа в Google."""
    if sys.platform == "win32":
        osname, appver = "Windows NT 10.0; Win64; x64", "5.0 (Windows)"
    elif sys.platform == "darwin":
        osname, appver = "Macintosh; Intel Mac OS X 10.15", "5.0 (Macintosh)"
    else:
        osname, appver = "X11; Linux x86_64", "5.0 (X11)"
    return f"Mozilla/5.0 ({osname}; rv:140.0) Gecko/20100101 Firefox/140.0", appver


FIREFOX_UA, FIREFOX_APPVER = firefox_identity()


class Interceptor(QWebEngineUrlRequestInterceptor):
    def __init__(self, blocker):
        super().__init__()
        self.blocker = blocker

    def interceptRequest(self, info):
        url = info.requestUrl()
        rt = info.resourceType()
        if self.blocker.is_blocked(url.host(), url.toString(), info.firstPartyUrl().host(),
                                   TYPE_BITS.get(rt, OTHER), rt == MAIN_FRAME):
            info.block(True)
            return
        if CFG.get("google_login_fix", True) and url.host() in GOOGLE_LOGIN_HOSTS:
            info.setHttpHeader(b"User-Agent", FIREFOX_UA.encode())
        info.setHttpHeader(b"DNT", b"1")
        info.setHttpHeader(b"Sec-GPC", b"1")


class SafePage(QWebEnginePage):
    def __init__(self, profile, win, container=None, parent=None):
        super().__init__(profile, parent)
        self.win = win
        self.container = container
        self._upgraded_host = None
        self.shard = False
        if QWebEnginePermission is not None and hasattr(self, "permissionRequested"):
            self.permissionRequested.connect(self._permission_new)
        else:
            self.featurePermissionRequested.connect(self._permission_old)
        self.certificateError.connect(lambda e: e.rejectCertificate())
        self.urlChanged.connect(self._url_changed_cosmetics)
        self.fullScreenRequested.connect(self._fullscreen)
        self.loadFinished.connect(self._load_finished)

    # --- права сайта ---
    def _permission_new(self, perm):
        ok = self.win.permission_decision(perm.origin().host(), PERM_NEW.get(perm.permissionType()), self.shard)
        perm.grant() if ok else perm.deny()

    def _permission_old(self, origin, feature):
        ok = self.win.permission_decision(origin.host(), PERM_OLD.get(feature), self.shard)
        policy = (QWebEnginePage.PermissionPolicy.PermissionGrantedByUser if ok
                  else QWebEnginePage.PermissionPolicy.PermissionDeniedByUser)
        self.setFeaturePermission(origin, feature, policy)

    def _fullscreen(self, request):
        request.accept()
        self.win.set_fullscreen(request.toggleOn())

    # --- навигация ---
    def prepare_cosmetics(self, url):
        """Скрипт скрытия рекламы для сайта, на который переходим из адресной строки.

        Его нужно подставить ДО начала перехода: позже страница уже создаётся без него."""
        if not hasattr(self, "scripts"):
            return
        host = url.host() if url.scheme() in ("http", "https") else ""
        src = self.win.blocker.cosmetic_script(host)
        coll = self.scripts()
        for old in coll.find("cryo-hide"):
            coll.remove(old)
        if src:
            sc = QWebEngineScript()
            sc.setName("cryo-hide")
            sc.setSourceCode(src)
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
            sc.setRunsOnSubFrames(False)
            coll.insert(sc)

    def _url_changed_cosmetics(self, url):
        """Переходы по ссылкам и редиректы: сигнал приходит уже в новой странице, подставляем скрипт в неё."""
        if url.scheme() not in ("http", "https"):
            return
        src = self.win.blocker.cosmetic_script(url.host())
        if src:
            self.runJavaScript(src, QWebEngineScript.ScriptWorldId.ApplicationWorld)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if is_main_frame:
            rules = CFG["site_rules"].get(url.host(), {})
            self.settings().setAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled, rules.get("js") != "deny"
            )
            if (url.scheme() == "http" and url.host() not in LOCAL_HOSTS
                    and url.host() not in self.win.http_ok):
                secure = QUrl(url)
                secure.setScheme("https")
                self._upgraded_host = secure.host()
                QTimer.singleShot(0, lambda: self.setUrl(secure))
                return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def _load_finished(self, ok):
        host, self._upgraded_host = self._upgraded_host, None
        if ok or not host or self.url().host() != host:
            return
        answer = QMessageBox.warning(
            self.win, "Нет защищённого соединения",
            f"Не удалось открыть {host} через HTTPS.\n\n"
            "Открыть по обычному HTTP? Данные на таком сайте могут перехватить.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.win.http_ok.add(host)
            plain = self.url()
            plain.setScheme("http")
            self.setUrl(plain)

    def javaScriptConsoleMessage(self, level, message, line, source):
        # Консоль страницы нам не нужна, кроме сигнала о форме с паролем от нашего скрипта.
        if not message.startswith("__CRYO_PW__"):
            return
        try:
            data = json.loads(message[len("__CRYO_PW__"):])
            user, pwd = str(data.get("u", "")), str(data.get("p", ""))
        except (ValueError, AttributeError):
            return
        host = self.url().host()
        if host and pwd:
            QTimer.singleShot(0, lambda: self.win.offer_save_password(host, user, pwd))

    def createWindow(self, _type):
        # Клик колёсиком по ссылке открывает вкладку в фоне, остальное — с переключением
        background = _type == QWebEnginePage.WebWindowType.WebBrowserBackgroundTab
        # Вкладки, открытые из осколка, остаются в той же одноразовой сессии (нужно для входа через всплывающие окна)
        shard = self.profile() if self.shard else None
        return self.win.add_tab(switch=not background, container=self.container, shard=shard).page()


# ───────────────────────── вспомогательные виджеты ─────────────────────────
class CryoView(QWebEngineView):
    """Вкладка: перед переходом готовит скрипты скрытия рекламы для нового сайта."""

    def setUrl(self, url):
        page = self.page()
        if isinstance(page, SafePage):
            page.prepare_cosmetics(url)
        super().setUrl(url)

    def load(self, url, *args):
        page = self.page()
        if isinstance(page, SafePage):
            page.prepare_cosmetics(url)
        super().load(url, *args)


class CryoTabs(QTabWidget):
    def bar(self):
        return self.tabBar()  # tabBar() защищён в Qt, доступен только из подкласса


class TabList(QListWidget):
    closeRequested = pyqtSignal(int)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            it = self.itemAt(e.position().toPoint())
            if it:
                self.closeRequested.emit(self.row(it))
                return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete and self.currentRow() >= 0:
            self.closeRequested.emit(self.currentRow())
            return
        super().keyPressEvent(e)


# ───────────────────────── главное окно ─────────────────────────
class CryoWindow(QMainWindow):
    def __init__(self, blocker, private=False, urls=None):
        super().__init__()
        self.private = private
        self.blocker = blocker
        ALL_WINDOWS.append(self)
        self.http_ok = set()
        self.closed_tabs = []
        self.profiles = {}
        self.shards = []  # профили «осколков» (одноразовых сессий)
        self._script_refs = {}
        self._interceptors = []
        self._upd = None
        self._pw_prompt = False
        self._sync_site_off()
        self.setWindowTitle(APP_NAME + (" — приватный режим" if private else ""))
        self.resize(1280, 800)
        self.profile = self._make_profile("cryo", None if private else DATA_DIR)

        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.tabs = CryoTabs()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        bar = self.tabs.bar()
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._bar_menu)
        bar.tabMoved.connect(lambda *_: self._sync_sidebar())
        bar.installEventFilter(self)  # закрытие вкладки колёсиком мыши

        self.progress = QProgressBar()
        self.progress.setObjectName("loadbar")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(3)
        self.progress.hide()
        self._build_findbar()
        self._build_sidebar()
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.progress)
        col.addWidget(self.tabs, 1)
        col.addWidget(self.findbar)
        outer.addWidget(self.sidebar)
        outer.addWidget(right, 1)
        self.setCentralWidget(central)

        self.downloads = DownloadsDialog(self)
        self._build_toolbar()
        self.apply_theme(reload_tabs=False)
        self.refresh_bookmarks()
        self.refresh_completer()
        self._apply_layout()

        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.shield_btn.setText(f"⛨ {self.blocker.count}"))
        self.timer.start(1000)
        self._cur_view = None
        self.freeze_timer = QTimer(self)
        self.freeze_timer.timeout.connect(self.freeze_idle_tabs)
        self.freeze_timer.start(30000)
        self._startup(urls)

    # ---------- запуск ----------
    def _startup(self, urls):
        if not self.private:
            for e in CFG["pinned"]:
                self.add_tab(QUrl(e["url"]), container=e.get("container"), pinned=True, group=e.get("group"))
        if urls:
            for u in urls:
                self.add_tab(QUrl.fromUserInput(u))
        elif CFG["restore"] and CFG["last_session"] and not self.private:
            for e in CFG["last_session"]:
                e = {"url": e} if isinstance(e, str) else e
                self.add_tab(QUrl(e["url"]), container=e.get("container"), group=e.get("group"))
        if not any(not self.tabs.widget(i).pinned for i in range(self.tabs.count())):
            self.add_tab(QUrl("cryo://newtab"))

    # ---------- профили и скрипты ----------
    def _make_profile(self, name, path, shard=False):
        if path is None:
            p = QWebEngineProfile(self)  # без записи на диск
        else:
            Path(path).mkdir(parents=True, exist_ok=True)
            p = QWebEngineProfile(name, self)
            p.setPersistentStoragePath(str(path))
            p.setCachePath(str(Path(path) / "cache"))
            p.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        p.cookieStore().setCookieFilter(self._cookie_filter)
        icpt = Interceptor(self.blocker)
        self._interceptors.append(icpt)
        p.setUrlRequestInterceptor(icpt)
        p.setHttpUserAgent(re.sub(r"QtWebEngine/\S+\s*", "", p.httpUserAgent()))
        p._cryo_icpt = icpt
        if shard:
            self.shards.append(p)  # до установки скриптов: им важно знать, что это осколок
        p.downloadRequested.connect(self._download)
        W = QWebEngineSettings.WebAttribute
        s = p.settings()
        s.setAttribute(W.LocalContentCanAccessRemoteUrls, False)
        s.setAttribute(W.AllowRunningInsecureContent, False)
        s.setAttribute(W.PluginsEnabled, False)
        s.setAttribute(W.FullScreenSupportEnabled, True)
        s.setAttribute(W.ScrollAnimatorEnabled, True)
        self._install_scripts(p)
        return p

    @staticmethod
    def _cookie_filter(req):
        if (not req.thirdParty) or (not CFG["block_third_party_cookies"]):
            return True
        # Входы через Google/Microsoft и т.п. используют сторонние куки между своими доменами
        host = req.origin.host().lower()
        return any(host == d or host.endswith("." + d) for d in LOGIN_COOKIE_HOSTS)

    def get_profile(self, container):
        if self.private or not container:
            return self.profile
        if container not in self.profiles:
            slug = f"{re.sub(r'[^A-Za-z0-9]+', '', container)[:12]}{zlib.crc32(container.encode()):08x}"
            self.profiles[container] = self._make_profile(f"cryo-{slug}", CONTAINER_DIR / slug)
        return self.profiles[container]

    def _all_profiles(self):
        return [self.profile, *self.profiles.values(), *self.shards]

    @staticmethod
    def _script(name, src, world, point, subframes):
        sc = QWebEngineScript()
        sc.setName(name)
        sc.setSourceCode(src)
        sc.setInjectionPoint(point)
        sc.setWorldId(world)
        sc.setRunsOnSubFrames(subframes)
        return sc

    def _install_scripts(self, profile):
        coll = profile.scripts()
        for old in self._script_refs.pop(profile, []):
            coll.remove(old)
        refs = []
        World, Point = QWebEngineScript.ScriptWorldId, QWebEngineScript.InjectionPoint
        off = json.dumps(sorted(self.blocker.site_off))

        def wrap(src):
            return f"(function(){{const OFF={off};if(OFF.includes(location.hostname))return;{src}}})();"

        if self.blocker.enabled:
            css_js = (
                "(function add(){const t=document.head||document.documentElement;"
                "if(!t){setTimeout(add,5);return;}"
                "const st=document.createElement('style');"
                f"st.textContent={json.dumps(COSMETIC_CSS)};t.appendChild(st);}})();"
            )
            refs.append(self._script("cryo-cosmetic", wrap(css_js), World.MainWorld, Point.DocumentCreation, True))
        if CFG.get("google_login_fix", True):
            gl = GOOGLE_LOGIN_JS.replace("__UA__", json.dumps(FIREFOX_UA)).replace("__APPVER__", json.dumps(FIREFOX_APPVER))
            refs.append(self._script("cryo-google-login", gl, World.MainWorld, Point.DocumentCreation, True))
        if VAULT is not None and not self.private and not any(profile is s for s in self.shards):
            refs.append(self._script("cryo-passwords", PASSWORD_CAPTURE_JS, World.ApplicationWorld, Point.DocumentReady, False))
        for sc in refs:
            coll.insert(sc)
        self._script_refs[profile] = refs

    # ---------- интерфейс ----------
    def _action(self, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(lambda _=False: slot())
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        self.toolbar.addAction(a)
        return a

    def _shortcut(self, seq, slot):
        a = QAction(self)
        a.setShortcut(QKeySequence(seq))
        a.triggered.connect(lambda _=False: slot())
        self.addAction(a)
        return a

    def _menu_button(self, text, menu, tooltip=""):
        b = QToolButton()
        b.setText(text)
        b.setMenu(menu)
        b.setToolTip(tooltip)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.toolbar.addWidget(b)
        return b

    def _build_toolbar(self):
        self.toolbar = tb = QToolBar("Навигация")
        tb.setMovable(False)
        self.addToolBar(tb)
        self._action("◀", lambda: self.current_view().back(), "Alt+Left")
        self._action("▶", lambda: self.current_view().forward(), "Alt+Right")
        self._action("⟳", lambda: self.current_view().reload(), "F5")
        self._action("❄", lambda: self.navigate_to("cryo://newtab"), "Alt+Home")

        self.urlbar = QLineEdit()
        self.urlbar.setPlaceholderText("Поиск или адрес…")
        self.urlbar.returnPressed.connect(self._go)
        self.completer = QCompleter(QStringListModel([]), self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setMaxVisibleItems(10)
        self.completer.activated.connect(lambda _t: QTimer.singleShot(0, self._go))
        self.urlbar.setCompleter(self.completer)
        tb.addWidget(self.urlbar)

        self.star = self._action("☆", self.toggle_bookmark, "Ctrl+D")
        self._action("＋", lambda: self.add_tab(QUrl("cryo://newtab")), "Ctrl+T")
        self._action("📖", self.reader_mode, "Ctrl+Alt+R").setToolTip("Режим чтения (Ctrl+Alt+R)")

        self.key_menu = QMenu(self)
        self.key_menu.aboutToShow.connect(self._fill_key_menu)
        self._menu_button("🔑", self.key_menu, "Пароли")

        self.wp_menu = QMenu(self)
        self.wp_menu.aboutToShow.connect(self._build_wallpaper_menu)
        self._menu_button("🖼 Обои", self.wp_menu)

        self.shield_menu = QMenu(self)
        self.shield_menu.aboutToShow.connect(self._fill_shield_menu)
        self.shield_btn = self._menu_button("⛨ 0", self.shield_menu, "Щит Крио")

        self.cont_menu = QMenu("◈ Новая вкладка в контейнере", self)
        self.cont_menu.aboutToShow.connect(self._fill_containers)
        self.import_menu = QMenu("⇩ Импорт закладок", self)
        self.import_menu.aboutToShow.connect(self._fill_import_menu)

        menu = QMenu(self)
        menu.addAction("📜 История (Ctrl+H)", self.show_history)
        menu.addAction("⬇ Загрузки (Ctrl+J)", self.downloads.show)
        if not self.private:
            menu.addAction("◇ Новый осколок (Ctrl+Alt+N)", self.new_shard)
        menu.addAction("🕶 Приватное окно (Ctrl+Shift+N)", self.open_private)
        menu.addAction("🔍 Найти на странице (Ctrl+F)", self.show_find)
        menu.addSeparator()
        menu.addAction("▤ Боковая панель (Ctrl+B)", self.toggle_sidebar)
        self.vert_action = menu.addAction("⫴ Вертикальные вкладки")
        self.vert_action.setCheckable(True)
        self.vert_action.setChecked(CFG["vertical_tabs"])
        self.vert_action.toggled.connect(self.set_vertical)
        menu.addAction("★ Панель закладок (Ctrl+Shift+B)", self.toggle_bmbar)
        menu.addAction("📌 Закрепить / открепить вкладку (Ctrl+Alt+P)", lambda: self.toggle_pin(self.current_view()))
        menu.addSeparator()
        menu.addAction("📖 Режим чтения (Ctrl+Alt+R)", self.reader_mode)
        shots = menu.addMenu("📸 Скриншот")
        shots.addAction("Видимая область (Ctrl+Shift+S)", self.screenshot_visible)
        shots.addAction("Выделить область (Ctrl+Alt+S)", self.screenshot_region)
        shots.addAction("Страница целиком в PDF", self.save_pdf)
        menu.addMenu(self.cont_menu)
        mode_menu = menu.addMenu("🌗 Оформление (светлое / тёмное)")
        self.mode_group = QActionGroup(self)
        self.mode_actions = {}
        for key, (icon, title) in MODES.items():
            a = mode_menu.addAction(f"{icon} {title}")
            a.setCheckable(True)
            a.setChecked(CFG.get("mode", "dark") == key)
            self.mode_group.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.set_mode(k))
            self.mode_actions[key] = a
        theme_menu = menu.addMenu("🎨 Тема (стихия)")
        self.theme_group = QActionGroup(self)
        self.theme_actions = {}
        for key, t in THEMES.items():
            a = theme_menu.addAction(f"{t['icon']} {t['title']}")
            a.setCheckable(True)
            a.setChecked(CFG["theme"] == key)
            self.theme_group.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            self.theme_actions[key] = a
        menu.addSeparator()
        menu.addAction("🔑 Менеджер паролей…", self.show_passwords)
        menu.addAction("⚙ Права и защита этого сайта…", self.show_site_settings)
        menu.addMenu(self.import_menu)
        menu.addAction("💾 Перенос профиля…", self.show_sync)
        menu.addAction("⚙ Настройки", self.show_settings)
        menu.addAction("О браузере", self.show_about)
        self._menu_button("☰", menu)

        self.addToolBarBreak()
        self.bmbar = QToolBar("Закладки")
        self.bmbar.setMovable(False)
        self.bmbar.setObjectName("bmbar")
        self.addToolBar(self.bmbar)

        sc = self._shortcut
        sc("Ctrl+W", lambda: self.close_tab(self.tabs.currentIndex()))
        sc("Ctrl+Shift+T", self.reopen_tab)
        sc("Ctrl+L", lambda: (self.urlbar.setFocus(), self.urlbar.selectAll()))
        sc("F6", lambda: (self.urlbar.setFocus(), self.urlbar.selectAll()))
        sc("Ctrl+F", self.show_find)
        sc("Ctrl+H", self.show_history)
        sc("Ctrl+J", self.downloads.show)
        sc("Ctrl+B", self.toggle_sidebar)
        sc("Ctrl+Shift+N", self.open_private)
        sc("Ctrl+Alt+N", lambda: self.new_shard() if not self.private else None)
        sc("Ctrl+Shift+B", self.toggle_bmbar)
        sc("Ctrl+Alt+P", lambda: self.toggle_pin(self.current_view()))
        sc("Ctrl+Shift+S", self.screenshot_visible)
        sc("Ctrl+Alt+S", self.screenshot_region)
        sc("F11", lambda: self.set_fullscreen(not self.isFullScreen()))
        for seq, d in (("Ctrl+=", 0.1), ("Ctrl++", 0.1), ("Ctrl+-", -0.1), ("Ctrl+0", 0)):
            sc(seq, lambda d=d: self.zoom(d))

    def _build_findbar(self):
        self.findbar = QWidget()
        self.findbar.setObjectName("findbar")
        h = QHBoxLayout(self.findbar)
        h.setContentsMargins(10, 4, 10, 4)
        self.findedit = QLineEdit()
        self.findedit.setPlaceholderText("Найти на странице…")
        self.findedit.textChanged.connect(lambda t: self.current_view().findText(t))
        self.findedit.returnPressed.connect(lambda: self.current_view().findText(self.findedit.text()))
        prev = QPushButton("▲")
        prev.clicked.connect(lambda: self.current_view().findText(self.findedit.text(), QWebEnginePage.FindFlag.FindBackward))
        nxt = QPushButton("▼")
        nxt.clicked.connect(lambda: self.current_view().findText(self.findedit.text()))
        close = QPushButton("✕")
        close.clicked.connect(self.hide_find)
        for w in (self.findedit, prev, nxt, close):
            h.addWidget(w)
        self.findbar.hide()
        self.esc_action = QAction(self)
        self.esc_action.setShortcut(QKeySequence("Escape"))
        self.esc_action.triggered.connect(self.hide_find)
        self.esc_action.setEnabled(False)
        self.addAction(self.esc_action)

    def show_find(self):
        self.findbar.show()
        self.esc_action.setEnabled(True)
        self.findedit.setFocus()
        self.findedit.selectAll()

    def hide_find(self):
        self.findbar.hide()
        self.esc_action.setEnabled(False)
        v = self.current_view()
        if v:
            v.findText("")

    # ---------- боковая панель ----------
    def _build_sidebar(self):
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(270)
        lay = QVBoxLayout(self.sidebar)
        lay.setContentsMargins(6, 8, 6, 6)
        row = QHBoxLayout()
        self.sb_buttons = []
        for i, text in enumerate(("▤ Вкладки", "★ Закладки", "📜 История")):
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _=False, i=i: self._sidebar_page(i))
            row.addWidget(b)
            self.sb_buttons.append(b)
        self.sb_buttons[0].setChecked(True)
        lay.addLayout(row)
        self.sb_stack = QStackedWidget()

        p0 = QWidget()
        l0 = QVBoxLayout(p0)
        l0.setContentsMargins(0, 6, 0, 0)
        self.newtab_btn = QToolButton()
        self.newtab_btn.setText("＋ Новая вкладка")
        self.newtab_btn.setSizePolicy(self.newtab_btn.sizePolicy().horizontalPolicy(), self.newtab_btn.sizePolicy().verticalPolicy())
        self.newtab_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.newtab_btn.clicked.connect(lambda _=False: self.add_tab(QUrl("cryo://newtab")))
        self.tablist = TabList()
        self.tablist.setObjectName("tablist")
        self.tablist.setIconSize(QSize(16, 16))
        self.tablist.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tablist.customContextMenuRequested.connect(self._list_menu)
        self.tablist.currentRowChanged.connect(self._sidebar_select)
        self.tablist.closeRequested.connect(self.close_tab)
        l0.addWidget(self.newtab_btn)
        l0.addWidget(self.tablist)

        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(0, 6, 0, 0)
        self.sb_bm_search = QLineEdit()
        self.sb_bm_search.setPlaceholderText("Поиск по закладкам…")
        self.sb_bm_search.textChanged.connect(self._fill_sb_bookmarks)
        self.sb_bm = QListWidget()
        self.sb_bm.itemClicked.connect(lambda it: self.current_view().setUrl(QUrl(it.data(Qt.ItemDataRole.UserRole))))
        l1.addWidget(self.sb_bm_search)
        l1.addWidget(self.sb_bm)

        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(0, 6, 0, 0)
        self.sb_hist = QListWidget()
        self.sb_hist.itemClicked.connect(lambda it: self.current_view().setUrl(QUrl(it.data(Qt.ItemDataRole.UserRole))))
        l2.addWidget(self.sb_hist)
        for p in (p0, p1, p2):
            self.sb_stack.addWidget(p)
        lay.addWidget(self.sb_stack)

    def _sidebar_page(self, i):
        self.sb_stack.setCurrentIndex(i)
        self.sb_buttons[i].setChecked(True)
        if i == 1:
            self._fill_sb_bookmarks()
        elif i == 2:
            self._fill_sb_history()

    def _fill_sb_bookmarks(self):
        q = self.sb_bm_search.text().lower()
        self.sb_bm.clear()
        for b in BOOKMARKS:
            if q and q not in b["title"].lower() and q not in b["url"].lower():
                continue
            it = QListWidgetItem(f"★ {b['title'][:40]}\n{b['url'][:60]}")
            it.setData(Qt.ItemDataRole.UserRole, b["url"])
            self.sb_bm.addItem(it)

    def _fill_sb_history(self):
        self.sb_hist.clear()
        for e in reversed(HISTORY[-150:]):
            it = QListWidgetItem(f"{e['title'][:40]}\n{e['url'][:60]}")
            it.setData(Qt.ItemDataRole.UserRole, e["url"])
            self.sb_hist.addItem(it)

    def _sync_sidebar(self):
        if not hasattr(self, "tablist"):
            return
        self.tablist.blockSignals(True)
        self.tablist.clear()
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            line2 = [v.url().host()] if v.url().host() else []
            if v.container:
                line2.append(f"{COLORS[container_color(v.container)][0]} {v.container}")
            if v.group:
                line2.append(f"{COLORS[CFG['groups'].get(v.group, 'blue')][1]} {v.group}")
            text = ("📌 " if v.pinned else "") + (v.title() or "Новая вкладка")[:30]
            if line2:
                text += "\n" + "  ·  ".join(line2)
            self.tablist.addItem(QListWidgetItem(self.tabs.tabIcon(i), text))
        self.tablist.setCurrentRow(self.tabs.currentIndex())
        self.tablist.blockSignals(False)

    def _sidebar_select(self, row):
        if 0 <= row < self.tabs.count():
            self.tabs.setCurrentIndex(row)

    def _apply_layout(self):
        vertical = CFG["vertical_tabs"]
        self.sidebar.setVisible(CFG["sidebar"] or vertical)
        self.tabs.bar().setVisible(not vertical)

    def toggle_sidebar(self):
        if CFG["vertical_tabs"]:
            self.set_vertical(False)
            CFG["sidebar"] = False
        else:
            CFG["sidebar"] = not CFG["sidebar"]
        save_config()
        self._apply_layout()

    def set_vertical(self, on):
        CFG["vertical_tabs"] = bool(on)
        save_config()
        self.vert_action.blockSignals(True)
        self.vert_action.setChecked(bool(on))
        self.vert_action.blockSignals(False)
        if on:
            self._sidebar_page(0)
        self._apply_layout()

    def eventFilter(self, obj, ev):
        if (obj is self.tabs.bar() and ev.type() == QEvent.Type.MouseButtonRelease
                and ev.button() == Qt.MouseButton.MiddleButton):
            i = obj.tabAt(ev.position().toPoint())
            if i >= 0:
                self.close_tab(i)
                return True
        return super().eventFilter(obj, ev)

    # ---------- вкладки ----------
    def current_view(self):
        return self.tabs.currentWidget()

    def add_tab(self, url=None, switch=True, container=None, pinned=False, group=None, shard=None):
        """shard: True — новая одноразовая сессия, профиль — вкладка в уже открытом осколке."""
        if self.private:
            container = shard = None
        if shard:
            container, pinned, group = None, False, None
            prof = self._make_profile(None, None, shard=True) if shard is True else shard
        else:
            prof = self.get_profile(container)
        view = CryoView()
        view.container, view.pinned, view.group = container, pinned, group
        view.shard = prof if shard else None
        view.last_active, view.frozen, view.progress_now = time.time(), False, 100
        page = SafePage(prof, self, container, view)
        page.shard = bool(shard)
        view.setPage(page)
        view.titleChanged.connect(lambda t, v=view: self._set_title(v, t))
        view.urlChanged.connect(lambda u, v=view: self._url_changed(v, u))
        view.iconChanged.connect(lambda ic, v=view: self._set_icon(v, ic))
        view.loadProgress.connect(lambda p, v=view: self._progress(v, p))
        view.loadFinished.connect(lambda ok, v=view: self._loaded(v, ok))
        page.linkHovered.connect(lambda u: self.statusBar().showMessage(u))
        page.pdfPrintingFinished.connect(self._pdf_done)
        idx = self.tabs.addTab(view, "Новая вкладка")
        if switch:
            self.tabs.setCurrentIndex(idx)
        self._refresh_tabs()
        if url is not None:
            self._load(view, url)
        if shard is True:
            self.statusBar().showMessage(
                "◇ Осколок: куки, кэш и данные сайтов исчезнут при закрытии вкладки", 8000)
        return view

    def new_shard(self, url=None):
        return self.add_tab(QUrl("cryo://newtab") if url is None else url, shard=True)

    def _dispose_view(self, w):
        """Удаляет вкладку; профиль осколка уничтожается вместе с последней его вкладкой."""
        prof = getattr(w, "shard", None)
        if prof is None:
            w.deleteLater()
            return

        def go():
            sip.delete(w)  # вместе с ним удаляется страница; профиль можно удалять только после неё
            if any(getattr(self.tabs.widget(i), "shard", None) is prof for i in range(self.tabs.count())):
                return
            for s in list(self.shards):
                if s is prof:
                    self.shards.remove(s)
            self._script_refs.pop(prof, None)
            icpt = getattr(prof, "_cryo_icpt", None)
            sip.delete(prof)  # всё содержимое осколка хранилось только в памяти
            if icpt in self._interceptors:
                self._interceptors.remove(icpt)
        QTimer.singleShot(0, go)

    def _newtab_page(self):
        return write_new_tab(HOME, self._wallpaper(), SEARCH[CFG["search"]], CFG["theme"], CFG["quick_links"],
                             self.ui_mode())

    def _load(self, view, url):
        if isinstance(url, str):
            url = QUrl(url)
        if url.scheme() == "cryo":
            view.setUrl(QUrl.fromLocalFile(str(self._newtab_page())))
        else:
            view.setUrl(url)

    def _wallpaper(self):
        if CFG["random_wallpaper"]:
            files = collection()
            if files:
                return str(random.choice(files))
        return CFG["wallpaper"]

    def navigate_to(self, text):
        self._load(self.current_view(), QUrl(text))

    def _go(self):
        text = self.urlbar.text().strip()
        if not text:
            return
        if text.startswith("cryo://"):
            self.navigate_to(text)
            return
        if re.match(r"^(localhost|\d{1,3}(\.\d{1,3}){3})(:\d+)?(/.*)?$", text):
            url = QUrl("http://" + text)
        elif re.match(r"^[a-z]+://", text) or (" " not in text and "." in text):
            url = QUrl.fromUserInput(text)
        else:
            url = QUrl(SEARCH[CFG["search"]].format(quote(text)))
        self.current_view().setUrl(url)

    def _tab_text(self, v):
        u = v.url()
        title = v.title() or (u.toString() if u.isValid() and not u.isEmpty() and not is_newtab(u) else "Новая вкладка")
        prefix = ("📌" if v.pinned else "") + ("❄" if getattr(v, "frozen", False) else "")
        if getattr(v, "shard", None) is not None:
            prefix += "◇"
        if v.container:
            prefix += COLORS[container_color(v.container)][0]
        if v.group:
            prefix += COLORS[CFG["groups"].get(v.group, "blue")][1]
        return (prefix + " " if prefix else "") + title

    def _refresh_tabs(self):
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            full = self._tab_text(v)
            self.tabs.setTabText(i, full[:28])
            tip = [full]
            if getattr(v, "shard", None) is not None:
                tip.append("Осколок: одноразовая сессия, ничего не сохраняется")
            if v.container:
                tip.append(f"Контейнер: {v.container}")
            if v.group:
                tip.append(f"Группа: {v.group}")
            self.tabs.setTabToolTip(i, "\n".join(tip))
        self._sync_sidebar()

    def _set_title(self, view, title):
        self._refresh_tabs()
        if view is self.current_view():
            self.setWindowTitle(f"{title} — {APP_NAME}" if title else APP_NAME)

    def _set_icon(self, view, icon):
        i = self.tabs.indexOf(view)
        if i >= 0:
            self.tabs.setTabIcon(i, icon)
            self._sync_sidebar()

    def _url_changed(self, view, url):
        if view is self.current_view():
            self.urlbar.setText("" if is_newtab(url) else url.toString())
            self._update_star()

    def _tab_changed(self, i):
        v = self.tabs.widget(i)
        prev = self._cur_view
        if prev is not None and prev is not v:
            prev.last_active = time.time()
        self._cur_view = v
        if v is not None:
            v.last_active = time.time()
            self.thaw_tab(v)
            self._url_changed(v, v.url())
            self.progress.hide()
            self.tablist.blockSignals(True)
            self.tablist.setCurrentRow(i)
            self.tablist.blockSignals(False)

    # ---------- заморозка неактивных вкладок ----------
    def freeze_tab(self, view):
        """Выгружает страницу из памяти (адрес и заголовок остаются, при открытии страница загрузится заново)."""
        if view is self.current_view() or view.frozen:
            return False
        page = view.page()
        state_cls = QWebEnginePage.LifecycleState
        try:
            page.setLifecycleState(state_cls.Discarded)
        except AttributeError:
            return False
        view.frozen = True
        self._refresh_tabs()
        return True

    def thaw_tab(self, view):
        if not getattr(view, "frozen", False):
            return
        view.frozen = False
        try:
            view.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)
        except AttributeError:
            pass
        self._refresh_tabs()

    def freeze_idle_tabs(self, force_after=None):
        if not CFG.get("freeze_tabs") and force_after is None:
            return
        limit = force_after if force_after is not None else CFG.get("freeze_minutes", 15) * 60
        now = time.time()
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if v is self.current_view() or v.frozen or now - v.last_active < limit:
                continue
            u = v.url()
            if u.isEmpty() or is_newtab(u) or u.scheme() not in ("http", "https", "file"):
                continue
            if 0 < v.progress_now < 100 or v.page().recentlyAudible():
                continue  # грузится или играет звук/видео
            self.freeze_tab(v)

    def _progress(self, view, p):
        view.progress_now = p
        if view is self.current_view():
            self.progress.setValue(p)
            self.progress.setVisible(0 < p < 100)

    def _loaded(self, view, ok):
        view.progress_now = 100
        if view is self.current_view():
            self.progress.hide()
        url = view.url()
        if ok and not self.private and getattr(view, "shard", None) is None and url.scheme() in ("http", "https"):
            s = url.toString()
            if not HISTORY or HISTORY[-1]["url"] != s:
                HISTORY.append({"url": s, "title": view.title() or s, "ts": int(time.time())})
                del HISTORY[:-2000]
                save_history()
                self.refresh_completer()

    def close_tab(self, i):
        if i < 0 or i >= self.tabs.count():
            return
        w = self.tabs.widget(i)
        if w.pinned and QMessageBox.question(
            self, "Закреплённая вкладка", "Закрыть закреплённую вкладку?"
        ) != QMessageBox.StandardButton.Yes:
            return
        if self.tabs.count() <= 1:
            self.close()
            return
        u = w.url()
        if u.scheme() in ("http", "https") and getattr(w, "shard", None) is None:
            self.closed_tabs.append({"url": u.toString(), "container": w.container})
        self.tabs.removeTab(i)
        self._dispose_view(w)
        self._refresh_tabs()

    def close_others(self, keep):
        for i in reversed(range(self.tabs.count())):
            w = self.tabs.widget(i)
            if w is not keep and not w.pinned:
                self.close_tab(i)

    def reopen_tab(self):
        if self.closed_tabs:
            e = self.closed_tabs.pop()
            self.add_tab(QUrl(e["url"]), container=e.get("container"))

    def toggle_pin(self, view):
        if view is None:
            return
        if getattr(view, "shard", None) is not None:
            self.statusBar().showMessage("◇ Осколок нельзя закрепить: он исчезает при закрытии", 5000)
            return
        view.pinned = not view.pinned
        i = self.tabs.indexOf(view)
        others = sum(1 for k in range(self.tabs.count()) if self.tabs.widget(k) is not view and self.tabs.widget(k).pinned)
        self.tabs.bar().moveTab(i, others)
        self._refresh_tabs()

    def set_group(self, view, name):
        if name and name not in CFG["groups"]:
            keys = list(COLORS)
            CFG["groups"][name] = keys[len(CFG["groups"]) % len(keys)]
            save_config()
        view.group = name or None
        self._refresh_tabs()

    def _new_group(self, view):
        name, ok = QInputDialog.getText(self, "Новая группа", "Название группы:")
        if ok and name.strip():
            self.set_group(view, name.strip())

    def _tab_menu(self, i, pos):
        view = self.tabs.widget(i)
        m = QMenu(self)
        is_shard = getattr(view, "shard", None) is not None
        if not is_shard:
            m.addAction("Открепить" if view.pinned else "📌 Закрепить", lambda: self.toggle_pin(view))
        gm = m.addMenu("Группа")
        gm.setEnabled(not is_shard)
        for g in sorted(CFG["groups"]):
            gm.addAction(f"{COLORS[CFG['groups'][g]][1]} {g}", lambda _=False, g=g: self.set_group(view, g))
        gm.addAction("➕ Новая группа…", lambda: self._new_group(view))
        if view.group:
            gm.addAction("Убрать из группы", lambda: self.set_group(view, None))
        if not self.private and not is_shard and CFG["containers"]:
            cm = m.addMenu("◈ Открыть в контейнере")
            target = QUrl("cryo://newtab") if is_newtab(view.url()) else view.url()
            for c in CFG["containers"]:
                cm.addAction(f"{COLORS[c['color']][0]} {c['name']}",
                             lambda _=False, n=c["name"]: self.add_tab(target, container=n))
        m.addSeparator()
        if not self.private and not is_shard and view.url().scheme() in ("http", "https"):
            m.addAction("◇ Открыть в осколке", lambda: self.new_shard(view.url()))
        if is_shard:
            m.addAction("Дублировать (в новом осколке)", lambda: self.new_shard(view.url()))
        else:
            m.addAction("Дублировать", lambda: self.add_tab(view.url(), container=view.container))
        if view.frozen:
            m.addAction("☀ Разбудить", lambda: self.thaw_tab(view))
        elif view is not self.current_view():
            m.addAction("❄ Заморозить сейчас", lambda: self.freeze_tab(view))
        m.addAction("Перезагрузить", view.reload)
        m.addAction("Закрыть другие", lambda: self.close_others(view))
        m.addAction("Закрыть", lambda: self.close_tab(self.tabs.indexOf(view)))
        m.exec(pos)

    def _bar_menu(self, pos):
        bar = self.tabs.bar()
        i = bar.tabAt(pos)
        if i >= 0:
            self._tab_menu(i, bar.mapToGlobal(pos))

    def _list_menu(self, pos):
        it = self.tablist.itemAt(pos)
        if it:
            self._tab_menu(self.tablist.row(it), self.tablist.mapToGlobal(pos))

    def _fill_containers(self):
        m = self.cont_menu
        m.clear()
        m.addAction("Личное (по умолчанию)", lambda: self.add_tab(QUrl("cryo://newtab")))
        if self.private:
            return
        m.addAction("◇ Осколок (одноразовая сессия)", self.new_shard)
        for c in CFG["containers"]:
            m.addAction(f"{COLORS[c['color']][0]} {c['name']}",
                        lambda _=False, n=c["name"]: self.add_tab(QUrl("cryo://newtab"), container=n))
        m.addSeparator()
        m.addAction("Управление контейнерами…", self.edit_containers)

    def zoom(self, delta):
        v = self.current_view()
        v.setZoomFactor(1.0 if delta == 0 else max(0.25, min(5.0, v.zoomFactor() + delta)))

    def set_fullscreen(self, on):
        self.showFullScreen() if on else self.showNormal()
        for w in (self.toolbar, self.bmbar, self.statusBar()):
            w.setVisible(not on)
        if on:
            self.sidebar.hide()
            self.tabs.bar().hide()
        else:
            self._apply_layout()

    # ---------- закладки ----------
    def _update_star(self):
        v = self.current_view()
        marked = bool(v) and any(b["url"] == v.url().toString() for b in BOOKMARKS)
        self.star.setText("★" if marked else "☆")

    def toggle_bookmark(self):
        v = self.current_view()
        if getattr(v, "shard", None) is not None:
            self.statusBar().showMessage("◇ В осколке закладки не сохраняются", 5000)
            return
        url = v.url().toString()
        if not url.startswith("http"):
            return
        for b in BOOKMARKS:
            if b["url"] == url:
                BOOKMARKS.remove(b)
                break
        else:
            BOOKMARKS.append({"title": v.title() or url, "url": url})
        save_bookmarks()
        self._bookmarks_changed()

    def _bookmarks_changed(self):
        self.refresh_bookmarks()
        self.refresh_completer()
        self._update_star()
        if self.sb_stack.currentIndex() == 1:
            self._fill_sb_bookmarks()

    def toggle_bmbar(self):
        self.bmbar.setVisible(not self.bmbar.isVisible())

    def refresh_bookmarks(self):
        for act in self.bmbar.actions():
            self.bmbar.removeAction(act)
            act.deleteLater()
        for b in BOOKMARKS[:10]:
            btn = QToolButton()
            btn.setText("★ " + b["title"][:20])
            btn.setToolTip(b["url"])
            btn.clicked.connect(lambda _=False, u=b["url"]: self.current_view().setUrl(QUrl(u)))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, bb=b, w=btn: self._bookmark_menu(bb, w, pos))
            self.bmbar.addWidget(btn)
        rest = BOOKMARKS[10:]
        if rest:
            more = QMenu(self)
            for b in rest[:80]:
                more.addAction(b["title"][:50], lambda _=False, u=b["url"]: self.current_view().setUrl(QUrl(u)))
            mb = QToolButton()
            mb.setText(f"» Ещё {len(rest)}")
            mb.setMenu(more)
            mb.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            self.bmbar.addWidget(mb)
        if not BOOKMARKS:
            self.bmbar.addWidget(QLabel("  Нажми ☆ (Ctrl+D), чтобы добавить закладку, или импортируй из ☰"))

    def _bookmark_menu(self, bm, widget, pos):
        m = QMenu(self)
        m.addAction("Открыть в новой вкладке", lambda: self.add_tab(QUrl(bm["url"])))

        def remove():
            if bm in BOOKMARKS:
                BOOKMARKS.remove(bm)
            save_bookmarks()
            self._bookmarks_changed()

        m.addAction("Удалить закладку", remove)
        m.exec(widget.mapToGlobal(pos))

    def refresh_completer(self):
        seen, items = set(), []
        for u in [b["url"] for b in BOOKMARKS] + [e["url"] for e in reversed(HISTORY[-500:])]:
            if u not in seen:
                seen.add(u)
                items.append(u)
        self.completer.setModel(QStringListModel(items))

    def _fill_import_menu(self):
        m = self.import_menu
        m.clear()
        for label, path in importer.find_sources():
            m.addAction(label, lambda _=False, p=path: self.import_bookmarks(p))
        m.addAction("Из файла (HTML, JSON, places.sqlite)…", lambda: self.import_bookmarks(None))

    def import_bookmarks(self, path=None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Файл закладок", str(Path.home()),
                "Закладки (*.html *.htm *.json *.sqlite Bookmarks);;Все файлы (*)",
            )
            if not path:
                return
        try:
            found = importer.load_bookmarks(path)
        except Exception as e:
            QMessageBox.warning(self, "Импорт не удался", f"Не удалось прочитать закладки:\n{e}")
            return
        have = {b["url"] for b in BOOKMARKS}
        new = [b for b in found if b["url"] not in have]
        BOOKMARKS.extend(new)
        save_bookmarks()
        self._bookmarks_changed()
        QMessageBox.information(self, "Импорт закладок",
                                f"Добавлено: {len(new)}\nПропущено дублей: {len(found) - len(new)}")

    # ---------- обои и тема ----------
    def _build_wallpaper_menu(self):
        m = self.wp_menu
        m.clear()
        m.addAction("➕ Добавить обои (картинки, GIF, видео)…", self.add_wallpapers)
        files = collection()
        if files:
            sub = m.addMenu("🖼 Моя коллекция")
            for f in files[:40]:
                sub.addAction(f.stem[:32], lambda _=False, p=str(f): self.set_wallpaper(p))
        rnd = m.addAction("🎲 Случайные обои на каждой вкладке")
        rnd.setCheckable(True)
        rnd.setChecked(CFG["random_wallpaper"])
        rnd.toggled.connect(self._set_random)
        m.addAction("🚫 Убрать обои", lambda: self.set_wallpaper(""))

    def add_wallpapers(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите обои для новой вкладки",
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation),
            "Обои (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.webm *.mp4 *.ogv)",
        )
        from state import WALLPAPER_DIR

        last = ""
        for p in paths:
            dest = WALLPAPER_DIR / Path(p).name
            if Path(p).resolve() != dest.resolve():
                shutil.copy(p, dest)
            last = str(dest)
        if last:
            self.set_wallpaper(last)

    def set_wallpaper(self, path):
        CFG["wallpaper"] = path
        save_config()
        self.refresh_newtabs()

    def _set_random(self, on):
        CFG["random_wallpaper"] = on
        save_config()
        self.refresh_newtabs()

    def refresh_newtabs(self):
        self._newtab_page()
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if is_newtab(v.url()):
                v.reload()

    def ui_mode(self):
        """Окно приватного режима всегда тёмное."""
        return "dark" if self.private else effective_mode()

    def set_mode(self, mode):
        CFG["mode"] = mode
        save_config()
        for w in list(WINDOWS):
            w.apply_theme()

    def set_theme(self, key):
        CFG["theme"] = key
        save_config()
        self.apply_theme()

    def apply_theme(self, reload_tabs=True):
        extra = "QToolBar{background:#1c2030;}" if self.private else ""
        self.setStyleSheet(build_qss(CFG["theme"], self.ui_mode()) + extra)
        if hasattr(self, "mode_actions") and CFG.get("mode", "dark") in self.mode_actions:
            self.mode_actions[CFG.get("mode", "dark")].setChecked(True)
        if hasattr(self, "theme_actions") and CFG["theme"] in self.theme_actions:
            self.theme_actions[CFG["theme"]].setChecked(True)
        if reload_tabs:
            self.refresh_newtabs()

    # ---------- чтение, скриншоты, PDF ----------
    def reader_mode(self):
        t = palette(CFG["theme"], self.ui_mode())
        js = (READER_JS.replace("__BG__", t["bg"]).replace("__TEXT__", t["text"])
              .replace("__ACCENT__", t["accent"]).replace("__GOLD__", t["gold"]))
        self.current_view().page().runJavaScript(
            js, lambda ok: None if ok else self.statusBar().showMessage(
                "Здесь нечего читать: страница не похожа на статью", 5000)
        )

    @staticmethod
    def _pictures_dir():
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        d = Path(base or str(Path.home())) / "Скриншоты Крио"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_shot(self, pix):
        path = self._pictures_dir() / datetime.now().strftime("Крио %Y-%m-%d %H-%M-%S.png")
        pix.save(str(path))
        QApplication.clipboard().setPixmap(pix)
        self.statusBar().showMessage(f"Скриншот сохранён: {path} (и скопирован в буфер обмена)", 8000)
        return path

    def screenshot_visible(self):
        return self._save_shot(self.current_view().grab())

    def screenshot_region(self):
        v = self.current_view()
        dlg = RegionGrabber(v.grab(), self)
        dlg.move(v.mapToGlobal(QPoint(0, 0)))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._save_shot(dlg.result_pixmap())

    def save_pdf(self):
        v = self.current_view()
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        name = re.sub(r'[\\/:*?"<>|]+', "_", v.title() or "страница")[:60]
        path = Path(base) / f"{name}.pdf"
        v.page().printToPdf(str(path))
        self.statusBar().showMessage("Готовлю PDF…", 3000)

    def _pdf_done(self, path, ok):
        self.statusBar().showMessage(f"PDF сохранён: {path}" if ok else "Не удалось сохранить PDF", 8000)

    # ---------- права сайтов и щит ----------
    def _sync_site_off(self):
        self.blocker.site_off = {h for h, r in CFG["site_rules"].items() if r.get("shield") == "off"}

    def sync_site_rules(self):
        self._sync_site_off()
        for p in self._all_profiles():
            self._install_scripts(p)
        v = self.current_view()
        if v:
            v.reload()

    def permission_decision(self, host, cat, ephemeral=False):
        if cat is None:
            return False
        rules = CFG["site_rules"].get(host, {})
        if ephemeral:  # осколок: только запреты из правил, «разрешить всегда» не действует и не запоминается
            rules = {k: v for k, v in rules.items() if v == "deny"}
        parts = cat.split("+")
        verdicts = [rules.get(p, "ask") for p in parts]
        if "deny" in verdicts:
            return False
        if all(v == "allow" for v in verdicts):
            return True
        return self._ask_permission(host, parts, ephemeral)

    def _ask_permission(self, host, parts, ephemeral=False):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Запрос разрешения")
        box.setText(f"Сайт {host} просит доступ: {', '.join(PERM_TEXT[p] for p in parts)}.")
        remember = QCheckBox("Запомнить выбор для этого сайта")
        if not ephemeral:
            box.setCheckBox(remember)
        allow = box.addButton("Разрешить", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Запретить", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        ok = box.clickedButton() is allow
        if remember.isChecked() and not ephemeral:
            rules = CFG["site_rules"].setdefault(host, {})
            for p in parts:
                rules[p] = "allow" if ok else "deny"
            save_config()
        return ok

    def show_site_settings(self):
        host = self.current_view().url().host()
        if not host:
            self.statusBar().showMessage("Откройте сайт, чтобы настроить его права", 4000)
            return
        SiteDialog(self, host).exec()

    def _fill_shield_menu(self):
        m = self.shield_menu
        m.clear()
        host = self.current_view().url().host() if self.current_view() else ""
        if host:
            a = m.addAction(f"Щит включён для {host}")
            a.setCheckable(True)
            a.setChecked(host not in self.blocker.site_off)
            a.toggled.connect(lambda on, h=host: self.toggle_site_shield(h, on))
            m.addAction("⚙ Права и защита этого сайта…", self.show_site_settings)
        m.addAction(f"ℹ Заблокировано запросов: {self.blocker.count}", self.show_shield_info)

    def toggle_site_shield(self, host, on):
        rules = CFG["site_rules"].setdefault(host, {})
        if on:
            rules.pop("shield", None)
        else:
            rules["shield"] = "off"
        if not rules:
            CFG["site_rules"].pop(host, None)
        save_config()
        self.sync_site_rules()

    # ---------- пароли ----------
    def vault_ready(self, create=True):
        if VAULT is None:
            QMessageBox.warning(self, "Нет модуля", "Для менеджера паролей нужен пакет cryptography:\n"
                                "Linux: sudo apt install python3-cryptography\n"
                                "Windows: pip install cryptography")
            return False
        if VAULT.unlocked:
            return True
        P = QLineEdit.EchoMode.Password
        if not VAULT.exists():
            if not create:
                return False
            pw, ok = QInputDialog.getText(
                self, "Мастер-пароль",
                "Придумай мастер-пароль (минимум 8 символов).\nЕго нельзя восстановить, если забудешь:", P)
            if not ok:
                return False
            if len(pw) < 8:
                QMessageBox.warning(self, "Слишком короткий", "Нужно минимум 8 символов.")
                return False
            pw2, ok = QInputDialog.getText(self, "Мастер-пароль", "Повтори мастер-пароль:", P)
            if not ok or pw2 != pw:
                QMessageBox.warning(self, "Не совпало", "Пароли не совпали, хранилище не создано.")
                return False
            VAULT.create(pw)
            return True
        for _ in range(3):
            pw, ok = QInputDialog.getText(self, "Хранилище паролей", "Мастер-пароль:", P)
            if not ok:
                return False
            if VAULT.unlock(pw):
                return True
            QMessageBox.warning(self, "Ошибка", "Неверный мастер-пароль")
        return False

    def show_passwords(self):
        if self.vault_ready():
            PasswordsDialog(self, VAULT).exec()

    def offer_save_password(self, host, user, pwd):
        if self.private or VAULT is None or self._pw_prompt or len(pwd) > 500:
            return
        if host in CFG["no_save_hosts"]:
            return
        if VAULT.unlocked and any(i["user"] == user and i["password"] == pwd for i in VAULT.for_host(host)):
            return
        self._pw_prompt = True
        try:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("Сохранить пароль?")
            box.setText(f"Сохранить пароль для {host}?\nЛогин: {user or '(не указан)'}")
            save = box.addButton("Сохранить", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Не сейчас", QMessageBox.ButtonRole.RejectRole)
            never = box.addButton("Никогда для этого сайта", QMessageBox.ButtonRole.DestructiveRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is never:
                CFG["no_save_hosts"].append(host)
                save_config()
            elif clicked is save and self.vault_ready():
                VAULT.add(host, user, pwd)
                self.statusBar().showMessage(f"Пароль для {host} сохранён в зашифрованном хранилище", 5000)
        finally:
            self._pw_prompt = False

    def _fill_key_menu(self):
        m = self.key_menu
        m.clear()
        if VAULT is None:
            m.addAction("Нужен пакет python3-cryptography").setEnabled(False)
        elif not VAULT.unlocked:
            m.addAction("🔓 Разблокировать хранилище", lambda: self.vault_ready(create=False))
        else:
            host = self.current_view().url().host()
            logins = VAULT.for_host(host) if host else []
            for it in logins:
                m.addAction(f"Войти как {it['user'] or '(без логина)'}", lambda _=False, it=it: self.fill_login(it))
            if not logins:
                m.addAction("Для этого сайта ничего не сохранено").setEnabled(False)
        m.addSeparator()
        m.addAction("Менеджер паролей…", self.show_passwords)
        if VAULT is not None and VAULT.unlocked:
            m.addAction("🔒 Заблокировать хранилище", VAULT.lock)

    def fill_login(self, item):
        js = FILL_JS.replace("__USER__", json.dumps(item["user"])).replace("__PASS__", json.dumps(item["password"]))
        self.current_view().page().runJavaScript(
            js, lambda ok: None if ok else self.statusBar().showMessage("На странице нет поля пароля", 4000))

    # ---------- списки блокировки ----------
    def maybe_update_filters(self):
        if CFG["filters_auto"] and not self.private and time.time() - CFG["filters_updated"] > 3 * 86400:
            QTimer.singleShot(4000, self.update_filters)

    def update_filters(self, manual=False, on_done=None):
        if self._upd is not None and self._upd.isRunning():
            return
        self._upd = filters.UpdateThread(self)

        def done(res):
            ok = [k for k, v in res.items() if isinstance(v, int)]

            def finished():
                st = self.blocker.stats()
                if ok:
                    num = lambda n: f"{n:,}".replace(",", " ")  # 93351 → «93 351»
                    msg = (f"Списки блокировки обновлены: {num(st['network'])} сетевых правил, "
                           f"{num(st['cosmetic'])} для скрытия блоков")
                else:
                    msg = "Не удалось обновить списки блокировки (нет сети?)"
                self.statusBar().showMessage(msg, 8000)
                if manual:
                    bad = [f"{k}: {v}" for k, v in res.items() if not isinstance(v, int)]
                    if bad:
                        QMessageBox.information(self, "Обновление списков",
                                                "Часть списков не загрузилась:\n" + "\n".join(bad))
                if on_done:
                    try:
                        on_done()
                    except RuntimeError:
                        pass  # диалог уже закрыт

            if ok:
                CFG["filters_updated"] = int(time.time())
                save_config()
                self.blocker.reload_async(finished)  # разбор новых списков идёт в фоне
            else:
                finished()

        self._upd.done.connect(done)
        self._upd.start()

    # ---------- окна и диалоги ----------
    def show_history(self):
        HistoryDialog(self).exec()

    def show_sync(self):
        SyncDialog(self).exec()

    def after_profile_import(self):
        """Применяет загруженный профиль без перезапуска."""
        self.blocker.enabled = CFG["adblock"]
        for w in list(WINDOWS):
            w.apply_theme()
            w.refresh_bookmarks()
            w.refresh_completer()
            w.sync_site_rules()
        self.set_vertical(CFG["vertical_tabs"])
        if VAULT is not None:
            VAULT.lock()

    def show_settings(self):
        SettingsDialog(self).exec()

    def edit_quick_links(self):
        if QuickLinksDialog(self).exec():
            self.refresh_newtabs()

    def edit_containers(self):
        ContainersDialog(self).exec()

    def show_about(self):
        QMessageBox.about(
            self, "О браузере",
            f"<b>{APP_NAME}</b> {VERSION}<br>Ледяной браузер на Qt WebEngine.<br>"
            "Без рекламы, с защитой приватности.",
        )

    def open_private(self):
        w = CryoWindow(self.blocker, private=True)
        WINDOWS.append(w)
        w.show()

    def show_shield_info(self):
        QMessageBox.information(
            self, "Щит Крио",
            f"Заблокировано запросов: {self.blocker.count}\n"
            f"Правил блокировки: {self.blocker.stats()['network']} сетевых, "
            f"{self.blocker.stats()['cosmetic']} для скрытия блоков\n\n"
            "• реклама и трекеры блокируются, списки обновляются сами\n"
            "• только HTTPS, плохие сертификаты отклоняются\n"
            "• сторонние куки отключены\n"
            "• камера, микрофон и геолокация — только с твоего разрешения\n"
            "• опасные файлы (.sh, .deb, .exe…) скачиваются только после подтверждения",
        )

    def clear_data(self):
        if QMessageBox.question(self, "Очистка", "Удалить куки, кэш и историю во всех контейнерах?") \
                != QMessageBox.StandardButton.Yes:
            return
        for p in self._all_profiles():
            p.clearHttpCache()
            p.cookieStore().deleteAllCookies()
            p.clearAllVisitedLinks()
        HISTORY.clear()
        save_history()
        self.refresh_completer()

    def _download(self, item):
        name = item.downloadFileName()
        if name.lower().endswith(RISKY):
            ans = QMessageBox.warning(
                self, "Опасный файл",
                f"Файл «{name}» может быть программой и навредить системе.\n"
                f"Источник: {item.url().host()}\n\nВсё равно скачать?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                item.cancel()
                return
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        dl = Path(base or str(Path.home() / "Downloads"))
        dl.mkdir(parents=True, exist_ok=True)
        target = dl / name
        n = 1
        while target.exists():
            target = dl / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        item.setDownloadDirectory(str(dl))
        item.setDownloadFileName(target.name)
        item.accept()
        self.downloads.add(item, target)
        self.downloads.show()

    def shutdown(self):
        """Корректное завершение: сначала страницы, потом профили (иначе Qt зависает при выходе)."""
        if getattr(self, "_down", False):
            return
        self._down = True
        self.timer.stop()
        if self._upd is not None and self._upd.isRunning():
            self._upd.terminate()
            self._upd.wait(1000)
        self.blocker.wait_loaded()
        for i in reversed(range(self.tabs.count())):
            v = self.tabs.widget(i)
            self.tabs.removeTab(i)
            sip.delete(v)  # вместе с ним удаляется и страница
        for p in self._all_profiles():
            sip.delete(p)  # профиль сам сбрасывает куки на диск (осколки — только память, сбрасывать нечего)
        self.shards.clear()

    def closeEvent(self, event):
        if not self.private:
            pinned, session = [], []
            for i in range(self.tabs.count()):
                v = self.tabs.widget(i)
                if v.url().scheme() not in ("http", "https") or getattr(v, "shard", None) is not None:
                    continue
                entry = {"url": v.url().toString(), "container": v.container, "group": v.group}
                (pinned if v.pinned else session).append(entry)
            CFG["pinned"], CFG["last_session"] = pinned, session
            save_config()
        if self in WINDOWS:
            WINDOWS.remove(self)
        super().closeEvent(event)


def main():
    if sys.platform == "win32":
        try:  # своя иконка и группировка на панели задач Windows
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CryoBrowser.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("cryo-browser")
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("cryo-browser")
    try:  # режим «как в системе»: следим за переключением темы в ОС (Qt ≥ 6.5)
        app.styleHints().colorSchemeChanged.connect(
            lambda *_: [w.apply_theme() for w in list(WINDOWS) if CFG.get("mode") == "system"])
    except AttributeError:
        pass
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    for icon in (Path(__file__).parent / "icon.png", here / "icon.png", here / "cryo_browser" / "icon.png"):
        if icon.exists():
            app.setWindowIcon(QIcon(str(icon)))
            break
    blocker = AdBlocker()
    blocker.enabled = CFG["adblock"]
    blocker.reload_async()  # списки разбираются в фоне, окно открывается сразу
    win = CryoWindow(blocker, urls=sys.argv[1:] or None)
    WINDOWS.append(win)
    win.show()
    win.maybe_update_filters()
    code = app.exec()
    # Завершаем по порядку; если Qt всё же зависнет, через 8 секунд выходим принудительно.
    threading.Timer(8, lambda: os._exit(code)).start()
    for w in list(ALL_WINDOWS):
        w.shutdown()
    os._exit(code)


if __name__ == "__main__":
    main()
