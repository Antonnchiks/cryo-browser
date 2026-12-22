"""Диалоги Браузера Крио."""
import time
from datetime import datetime

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QPainter, QPen, QPixmap
from PyQt6.QtWebEngineCore import QWebEngineDownloadRequest
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import filters
import profile_sync
from pathlib import Path

from state import (
    APP_NAME, BOOKMARKS, CFG, COLORS, DEFAULTS, HISTORY, SEARCH, VERSION,
    save_config, save_history,
)
from theme import MODES, THEMES

CHOICES = [("Спрашивать", "ask"), ("Разрешить", "allow"), ("Запретить", "deny")]


class DownloadsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Загрузки")
        self.resize(520, 380)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        lay.addWidget(self.list)

    def add(self, item, target):
        row = QWidget()
        v = QVBoxLayout(row)
        title = QLabel(target.name)
        bar = QProgressBar()
        bar.setRange(0, 100)
        h = QHBoxLayout()
        status = QLabel("Загрузка…")
        open_btn = QPushButton("Открыть папку")
        open_btn.clicked.connect(
            lambda _=False: QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))
        )
        h.addWidget(status, 1)
        h.addWidget(open_btn)
        v.addWidget(title)
        v.addWidget(bar)
        v.addLayout(h)

        def update(*_):
            total, got = item.totalBytes(), item.receivedBytes()
            if total > 0:
                bar.setValue(int(got * 100 / total))
            status.setText(f"{got / 1048576:.1f} МБ" + (f" из {total / 1048576:.1f} МБ" if total > 0 else ""))
            S = QWebEngineDownloadRequest.DownloadState
            state = item.state()
            if state == S.DownloadCompleted:
                bar.setValue(100)
                status.setText("✔ Готово")
            elif state in (S.DownloadCancelled, S.DownloadInterrupted):
                status.setText("✖ Прервано")

        for sig in (item.receivedBytesChanged, item.totalBytesChanged, item.stateChanged):
            sig.connect(update)
        li = QListWidgetItem()
        li.setSizeHint(row.sizeHint())
        self.list.insertItem(0, li)
        self.list.setItemWidget(li, row)


class HistoryDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("История")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по истории…")
        self.search.textChanged.connect(self.fill)
        self.list = QListWidget()
        self.list.itemActivated.connect(self.open_item)
        clear = QPushButton("Очистить историю")
        clear.clicked.connect(self.clear)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        lay.addWidget(clear)
        self.fill()

    def fill(self):
        q = self.search.text().lower()
        self.list.clear()
        shown = 0
        for e in reversed(HISTORY):
            if q and q not in e["url"].lower() and q not in e["title"].lower():
                continue
            when = datetime.fromtimestamp(e["ts"]).strftime("%d.%m %H:%M")
            it = QListWidgetItem(f"{when}  {e['title'][:60]}\n{e['url'][:100]}")
            it.setData(Qt.ItemDataRole.UserRole, e["url"])
            self.list.addItem(it)
            shown += 1
            if shown >= 300:
                break

    def open_item(self, item):
        self.win.add_tab(QUrl(item.data(Qt.ItemDataRole.UserRole)))
        self.accept()

    def clear(self):
        HISTORY.clear()
        save_history()
        self.win.refresh_completer()
        self.fill()


class QuickLinksDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Быстрые ссылки на стартовой странице")
        self.resize(480, 360)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, slot in (("Добавить", self.add), ("Удалить", self.remove), ("Вверх", self.up), ("По умолчанию", self.reset)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.links = [dict(l) for l in CFG["quick_links"]]
        self.fill()

    def fill(self):
        self.list.clear()
        for l in self.links:
            self.list.addItem(f"{l['title']} — {l['url']}")

    def add(self):
        title, ok = QInputDialog.getText(self, "Новая ссылка", "Название:")
        if not ok or not title.strip():
            return
        url, ok = QInputDialog.getText(self, "Новая ссылка", "Адрес (https://…):")
        url = url.strip()
        if ok and url:
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            self.links.append({"title": title.strip(), "url": url})
            self.fill()

    def remove(self):
        i = self.list.currentRow()
        if i >= 0:
            del self.links[i]
            self.fill()

    def up(self):
        i = self.list.currentRow()
        if i > 0:
            self.links[i - 1], self.links[i] = self.links[i], self.links[i - 1]
            self.fill()
            self.list.setCurrentRow(i - 1)

    def reset(self):
        self.links = [dict(l) for l in DEFAULTS["quick_links"]]
        self.fill()

    def apply(self):
        CFG["quick_links"] = self.links
        save_config()
        self.accept()


class ContainersDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Контейнеры (раздельные куки и входы)")
        self.resize(420, 320)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("В каждом контейнере свои куки и аккаунты: сайты не свяжут их между собой."))
        self.list = QListWidget()
        lay.addWidget(self.list)
        row = QHBoxLayout()
        add = QPushButton("Добавить")
        add.clicked.connect(self.add)
        rem = QPushButton("Удалить")
        rem.clicked.connect(self.remove)
        row.addWidget(add)
        row.addWidget(rem)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.accept)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.fill()

    def fill(self):
        self.list.clear()
        for c in CFG["containers"]:
            self.list.addItem(f"{COLORS[c['color']][0]}  {c['name']}")

    def add(self):
        name, ok = QInputDialog.getText(self, "Новый контейнер", "Название:")
        name = name.strip()
        if not ok or not name or any(c["name"] == name for c in CFG["containers"]):
            return
        names = [v[3] for v in COLORS.values()]
        label, ok = QInputDialog.getItem(self, "Новый контейнер", "Цвет:", names, 0, False)
        if ok:
            key = next(k for k, v in COLORS.items() if v[3] == label)
            CFG["containers"].append({"name": name, "color": key})
            save_config()
            self.fill()

    def remove(self):
        i = self.list.currentRow()
        if i >= 0:
            del CFG["containers"][i]
            save_config()
            self.fill()


class SettingsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Настройки Крио")
        self.resize(480, 0)
        form = QFormLayout(self)

        self.engine = QComboBox()
        self.engine.addItems(SEARCH.keys())
        self.engine.setCurrentText(CFG["search"])
        self.theme = QComboBox()
        for key, t in THEMES.items():
            self.theme.addItem(f"{t['icon']}  {t['title']}", key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(CFG["theme"])))
        self.mode = QComboBox()
        for key, (icon, title) in MODES.items():
            self.mode.addItem(f"{icon}  {title}", key)
        self.mode.setCurrentIndex(max(0, self.mode.findData(CFG.get("mode", "dark"))))
        self.adblock = QCheckBox("Блокировать рекламу и трекеры")
        self.adblock.setChecked(CFG["adblock"])
        self.cookies = QCheckBox("Блокировать сторонние куки")
        self.cookies.setChecked(CFG["block_third_party_cookies"])
        self.auto = QCheckBox("Обновлять списки блокировки раз в 3 дня")
        self.auto.setChecked(CFG["filters_auto"])
        self.restore = QCheckBox("Восстанавливать вкладки при запуске")
        self.restore.setChecked(CFG["restore"])
        self.vertical = QCheckBox("Вертикальные вкладки (боковая панель)")
        self.vertical.setChecked(CFG["vertical_tabs"])
        self.g_login = QCheckBox("Совместимость входа в Google (подпись Firefox на страницах входа)")
        self.g_login.setChecked(CFG.get("google_login_fix", True))
        self.freeze = QCheckBox("❄ Замораживать неактивные вкладки (освобождает память)")
        self.freeze.setChecked(CFG["freeze_tabs"])
        self.freeze_min = QSpinBox()
        self.freeze_min.setRange(1, 240)
        self.freeze_min.setSuffix(" мин")
        self.freeze_min.setValue(int(CFG["freeze_minutes"]))
        self.freeze_min.setEnabled(self.freeze.isChecked())
        self.freeze.toggled.connect(self.freeze_min.setEnabled)

        self.filter_status = QLabel(self._filter_text())
        self.filter_status.setWordWrap(True)
        upd = QPushButton("Обновить списки блокировки сейчас")
        upd.clicked.connect(self.update_now)

        form.addRow("Поисковик:", self.engine)
        form.addRow("Оформление:", self.mode)
        form.addRow("Стихия (акцент):", self.theme)
        form.addRow(self.adblock)
        form.addRow(self.cookies)
        form.addRow(self.auto)
        form.addRow(self.filter_status)
        form.addRow(upd)
        form.addRow(self.restore)
        form.addRow(self.vertical)
        form.addRow(self.g_login)
        form.addRow(self.freeze)
        form.addRow("Замораживать через:", self.freeze_min)
        for text, slot in (("Перенос профиля (экспорт / импорт)…", win.show_sync),
                           ("Быстрые ссылки…", win.edit_quick_links),
                           ("Контейнеры…", win.edit_containers),
                           ("Очистить данные просмотра…", win.clear_data)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=slot: s())
            form.addRow(b)
        form.addRow(QLabel(f"{APP_NAME} {VERSION} · Qt WebEngine"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.apply)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _filter_text(self):
        st = self.win.blocker.stats()
        when = CFG["filters_updated"]
        stamp = datetime.fromtimestamp(when).strftime("%d.%m.%Y %H:%M") if when else "ещё не обновлялись"
        num = lambda n: f"{n:,}".replace(",", " ")  # 93351 → «93 351»
        text = (f"Правил блокировки: {num(st['network'])} сетевых, {num(st['cosmetic'])} для скрытия блоков\n"
                f"Обновление: {stamp}")
        return text if st["loaded"] else text + "\n(списки ещё загружаются…)"

    def update_now(self):
        self.filter_status.setText("Загружаю списки…")
        self.win.update_filters(manual=True, on_done=lambda: self.filter_status.setText(self._filter_text()))

    def apply(self):
        CFG["search"] = self.engine.currentText()
        CFG["theme"] = self.theme.currentData()
        CFG["mode"] = self.mode.currentData()
        CFG["adblock"] = self.adblock.isChecked()
        CFG["block_third_party_cookies"] = self.cookies.isChecked()
        CFG["filters_auto"] = self.auto.isChecked()
        CFG["restore"] = self.restore.isChecked()
        CFG["vertical_tabs"] = self.vertical.isChecked()
        scripts_changed = CFG.get("google_login_fix", True) != self.g_login.isChecked()
        CFG["google_login_fix"] = self.g_login.isChecked()
        CFG["freeze_tabs"] = self.freeze.isChecked()
        CFG["freeze_minutes"] = self.freeze_min.value()
        self.win.blocker.enabled = CFG["adblock"]
        save_config()
        if scripts_changed:
            self.win.sync_site_rules()  # переустановит скрипты и перезагрузит вкладку
        self.win.apply_theme()
        self.win.set_vertical(CFG["vertical_tabs"])
        self.accept()


class SiteDialog(QDialog):
    """Права и защита для одного сайта."""

    def __init__(self, win, host):
        super().__init__(win)
        self.win, self.host = win, host
        self.setWindowTitle(f"Настройки сайта {host}")
        rules = CFG["site_rules"].get(host, {})
        form = QFormLayout(self)
        self.shield = QCheckBox("Щит Крио включён (блокировать рекламу и трекеры)")
        self.shield.setChecked(rules.get("shield") != "off")
        form.addRow(self.shield)
        self.combos = {}
        for key, label in (("camera", "Камера:"), ("mic", "Микрофон:"), ("location", "Геолокация:")):
            cb = QComboBox()
            for text, val in CHOICES:
                cb.addItem(text, val)
            cb.setCurrentIndex(max(0, cb.findData(rules.get(key, "ask"))))
            self.combos[key] = cb
            form.addRow(label, cb)
        self.js = QCheckBox("Разрешить JavaScript")
        self.js.setChecked(rules.get("js", "allow") != "deny")
        form.addRow(self.js)
        reset = QPushButton("Сбросить всё для этого сайта")
        reset.clicked.connect(self.reset)
        form.addRow(reset)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.apply)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def reset(self):
        CFG["site_rules"].pop(self.host, None)
        save_config()
        self.win.sync_site_rules()
        self.accept()

    def apply(self):
        rules = {}
        for key, cb in self.combos.items():
            if cb.currentData() != "ask":
                rules[key] = cb.currentData()
        if not self.js.isChecked():
            rules["js"] = "deny"
        if not self.shield.isChecked():
            rules["shield"] = "off"
        if rules:
            CFG["site_rules"][self.host] = rules
        else:
            CFG["site_rules"].pop(self.host, None)
        save_config()
        self.win.sync_site_rules()
        self.accept()


class PasswordsDialog(QDialog):
    def __init__(self, win, vault):
        super().__init__(win)
        self.win, self.vault = win, vault
        self.setWindowTitle("Менеджер паролей")
        self.resize(520, 420)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по сайту или логину…")
        self.search.textChanged.connect(self.fill)
        self.list = QListWidget()
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, slot in (("Показать пароль", self.show_pw), ("Копировать", self.copy_pw),
                           ("Удалить", self.delete), ("Заблокировать", self.lock)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        self.fill()

    def fill(self):
        q = self.search.text().lower()
        self.list.clear()
        for it in sorted(self.vault.items, key=lambda x: x["host"]):
            if q and q not in it["host"].lower() and q not in it["user"].lower():
                continue
            li = QListWidgetItem(f"{it['host']} — {it['user'] or '(без логина)'}")
            li.setData(Qt.ItemDataRole.UserRole, (it["host"], it["user"]))
            self.list.addItem(li)

    def _current(self):
        li = self.list.currentItem()
        if not li:
            return None
        host, user = li.data(Qt.ItemDataRole.UserRole)
        return next((i for i in self.vault.items if i["host"] == host and i["user"] == user), None)

    def show_pw(self):
        it = self._current()
        if it:
            QMessageBox.information(self, it["host"], f"Логин: {it['user']}\nПароль: {it['password']}")

    def copy_pw(self):
        it = self._current()
        if not it:
            return
        cb = QApplication.clipboard()
        cb.setText(it["password"])
        pw = it["password"]
        QTimer.singleShot(30000, lambda: cb.clear() if cb.text() == pw else None)
        self.win.statusBar().showMessage("Пароль скопирован, буфер очистится через 30 секунд", 5000)

    def delete(self):
        it = self._current()
        if it and QMessageBox.question(self, "Удалить", f"Удалить пароль для {it['host']}?") == QMessageBox.StandardButton.Yes:
            self.vault.remove(it["host"], it["user"])
            self.fill()

    def lock(self):
        self.vault.lock()
        self.accept()


class RegionGrabber(QDialog):
    """Выделение области для скриншота: рисует снимок страницы и даёт обвести прямоугольник."""

    def __init__(self, pixmap, parent=None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.pix = pixmap
        self.setFixedSize(pixmap.deviceIndependentSize().toSize())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.start = None
        self.sel = QRect()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.pix)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if not self.sel.isNull():
            p.drawPixmap(self.sel, self.pix, self._scaled(self.sel))
            p.setPen(QPen(QColor("#d3bc8e"), 2))
            p.drawRect(self.sel)
        p.setPen(QColor("#ffffff"))
        p.drawText(14, 24, "Выдели область мышью · Esc — отмена")

    def _scaled(self, r):
        d = self.pix.devicePixelRatio()
        return QRect(int(r.x() * d), int(r.y() * d), int(r.width() * d), int(r.height() * d))

    def mousePressEvent(self, e):
        self.start = e.position().toPoint()
        self.sel = QRect(self.start, self.start)

    def mouseMoveEvent(self, e):
        if self.start:
            self.sel = QRect(self.start, e.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, _e):
        if self.sel.width() > 5 and self.sel.height() > 5:
            self.accept()
        else:
            self.sel = QRect()
            self.start = None
            self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.reject()

    def result_pixmap(self):
        return self.pix.copy(self._scaled(self.sel))


class SyncDialog(QDialog):
    """Экспорт и импорт профиля в зашифрованный файл (для переноса между ПК)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Перенос профиля")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        info = QLabel("Профиль сохраняется в файл .cryo, зашифрованный вашим паролем. "
                      "Файл можно положить в папку синхронизации (Syncthing, Dropbox, Git…) "
                      "и загрузить на другом компьютере. Закладки и история при загрузке "
                      "объединяются, настройки заменяются.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.boxes = {}
        for key, title in profile_sync.PARTS.items():
            cb = QCheckBox(title)
            cb.setChecked(key in ("bookmarks", "settings"))
            self.boxes[key] = cb
            lay.addWidget(cb)
        row = QHBoxLayout()
        b1 = QPushButton("Сохранить в файл…")
        b1.clicked.connect(self.export_file)
        b2 = QPushButton("Загрузить из файла…")
        b2.clicked.connect(self.import_file)
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)
        lay.addWidget(QLabel("Папка синхронизации:"))
        self.dir_label = QLabel()
        self.dir_label.setWordWrap(True)
        lay.addWidget(self.dir_label)
        row2 = QHBoxLayout()
        pick = QPushButton("Выбрать папку…")
        pick.clicked.connect(self.pick_dir)
        push = QPushButton("⬆ Отправить в папку")
        push.clicked.connect(lambda: self.export_file(to_dir=True))
        pull = QPushButton("⬇ Забрать из папки")
        pull.clicked.connect(lambda: self.import_file(from_dir=True))
        for b in (pick, push, pull):
            row2.addWidget(b)
        lay.addLayout(row2)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText("Закрыть")
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self._show_dir()

    def _show_dir(self):
        d = CFG.get("sync_dir") or ""
        self.dir_label.setText(f"{d}\nФайл: {profile_sync.SYNC_FILE}" if d else "не выбрана")

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Папка синхронизации", CFG.get("sync_dir") or str(Path.home()))
        if d:
            CFG["sync_dir"] = d
            save_config()
            self._show_dir()

    def _parts(self):
        parts = [k for k, cb in self.boxes.items() if cb.isChecked()]
        if not parts:
            QMessageBox.information(self, "Перенос профиля", "Отметьте, что переносить.")
        return parts

    def _password(self, confirm):
        pw, ok = QInputDialog.getText(self, "Пароль профиля", "Пароль для файла профиля:",
                                      QLineEdit.EchoMode.Password)
        if not ok:
            return None
        if confirm:
            pw2, ok = QInputDialog.getText(self, "Пароль профиля", "Повторите пароль:", QLineEdit.EchoMode.Password)
            if not ok:
                return None
            if pw != pw2:
                QMessageBox.warning(self, "Пароль профиля", "Пароли не совпадают.")
                return None
        return pw

    def _dir_path(self):
        d = CFG.get("sync_dir")
        if not d:
            QMessageBox.information(self, "Перенос профиля", "Сначала выберите папку синхронизации.")
            return None
        return Path(d) / profile_sync.SYNC_FILE

    def export_file(self, to_dir=False):
        parts = self._parts()
        if not parts:
            return
        if to_dir is True:
            path = self._dir_path()
            if not path:
                return
        else:
            name = datetime.now().strftime("Крио профиль %Y-%m-%d.cryo")
            p, _ = QFileDialog.getSaveFileName(self, "Сохранить профиль", str(Path.home() / name),
                                               "Профиль Крио (*.cryo)")
            if not p:
                return
            path = Path(p if p.endswith(".cryo") else p + ".cryo")
        pw = self._password(confirm=True)
        if pw is None:
            return
        try:
            done = profile_sync.export_profile(path, pw, parts)
        except (profile_sync.SyncError, OSError) as e:
            QMessageBox.warning(self, "Перенос профиля", f"Не удалось сохранить: {e}")
            return
        QMessageBox.information(self, "Перенос профиля",
                                f"Готово: {path}\nСохранено: {', '.join(profile_sync.PARTS[k].split(',')[0].split(' (')[0] for k in done)}.\n"
                                "Запомните пароль: без него файл не открыть.")

    def import_file(self, from_dir=False):
        parts = self._parts()
        if not parts:
            return
        if from_dir is True:
            path = self._dir_path()
            if not path:
                return
            if not path.exists():
                QMessageBox.information(self, "Перенос профиля", f"В папке нет файла {profile_sync.SYNC_FILE}.")
                return
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Загрузить профиль", str(Path.home()),
                                               "Профиль Крио (*.cryo)")
            if not p:
                return
            path = Path(p)
        if "vault" in parts and QMessageBox.question(
                self, "Менеджер паролей",
                "Пароли на этом компьютере будут ЗАМЕНЕНЫ паролями из файла (мастер-пароль станет тот, "
                "что был на другом компьютере). Продолжить?") != QMessageBox.StandardButton.Yes:
            return
        pw = self._password(confirm=False)
        if pw is None:
            return
        try:
            res = profile_sync.import_profile(path, pw, parts)
        except (profile_sync.SyncError, OSError, ValueError) as e:
            QMessageBox.warning(self, "Перенос профиля", f"Не удалось загрузить: {e}")
            return
        self.win.after_profile_import()
        QMessageBox.information(
            self, "Перенос профиля",
            f"Готово. Закладок добавлено: {res['bookmarks_added']}, записей истории: {res['history_added']}, "
            f"обоев: {res['wallpapers']}." + ("\nНастройки применены." if "settings" in res["parts"] else ""))
