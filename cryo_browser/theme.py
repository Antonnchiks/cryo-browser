"""Темы стихий Genshin Impact для интерфейса и стартовой страницы."""
import re

# Общее для всех тем: золото и кремовый, как в меню игры.
_COMMON = {"gold": "#d3bc8e", "cream": "#ece5d8", "dark": "#3b4255"}

THEMES = {
    "cryo": dict(title="Крио", icon="❄", bg="#2b3347", bg2="#3b4660", hover="#4b5a7a",
                 accent="#9fd6e3", tint="#bfe6ee", g1="#1d2740", g2="#34476b", g3="#5a7fa8"),
    "pyro": dict(title="Пиро", icon="🔥", bg="#3a2626", bg2="#4f3331", hover="#6a4540",
                 accent="#f2956b", tint="#f8c9ae", g1="#2a1514", g2="#5a2a22", g3="#a8573a"),
    "hydro": dict(title="Гидро", icon="💧", bg="#22344f", bg2="#2f4a70", hover="#3f6190",
                  accent="#6fb4ff", tint="#b5d9ff", g1="#14233d", g2="#274a7a", g3="#4a86c4"),
    "anemo": dict(title="Анемо", icon="🌀", bg="#213f42", bg2="#2c5559", hover="#3b6f74",
                  accent="#7be3c3", tint="#b9f1de", g1="#12292c", g2="#25666a", g3="#4aa798"),
    "electro": dict(title="Электро", icon="⚡", bg="#31284f", bg2="#413568", hover="#56467f",
                    accent="#c299ff", tint="#e0c9ff", g1="#1d1633", g2="#4a3a82", g3="#8466c4"),
    "dendro": dict(title="Дендро", icon="🌿", bg="#2a4128", bg2="#38563a", hover="#4a704b",
                   accent="#a4dc70", tint="#d0f0b3", g1="#162616", g2="#35602f", g3="#6aa04a"),
    "geo": dict(title="Гео", icon="💎", bg="#433922", bg2="#5a4c2d", hover="#75633a",
                accent="#f2cc62", tint="#f9e4a2", g1="#2a2212", g2="#6a5526", g3="#b39440"),
}
for _t in THEMES.values():
    _t.update(_COMMON)


MODES = {"dark": ("🌙", "Тёмная"), "light": ("☀", "Светлая"), "system": ("🖥", "Как в системе")}


def theme(name):
    """Данные стихии: название, значок, акцент, градиенты обоев."""
    return THEMES.get(name, THEMES["cryo"])


def _rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a, b, t):
    """Смешивает цвета: t=0 → a, t=1 → b."""
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(round(x * (1 - t) + y * t) for x, y in zip(ra, rb))


def _rgba(hex_color, alpha):
    r, g, b = _rgb(hex_color)
    return f"rgba({r},{g},{b},{alpha})"


def palette(name, mode="dark"):
    """Общие переменные оформления: основа (тёмная/светлая) + акцент выбранной стихии.

    Основа задаёт фон и текст, стихия — только акцент и оттенок. Поэтому все
    7 стихий одинаково работают поверх обеих основ.
    """
    t = dict(theme(name))
    if mode == "light":
        acc = mix(t["accent"], "#1d2740", 0.38)  # потемнее, чтобы был виден на светлом
        t.update(
            mode="light", accent=acc, tint=mix(t["accent"], "#ffffff", 0.55),
            bg=mix("#f6f3ec", t["accent"], 0.12), bg2=mix("#e8e3d6", t["accent"], 0.22),
            gold="#b39a63", text="#2b3347", text_dim="#56607a", on_accent="#ffffff", hover_text="#1d2740",
            surface="#ffffff", surface_text="#2b3347", surface_focus="#fbfaf6", btn_text="#2b3347",
            sep="rgba(43,51,71,.2)", tb_bg="rgba(43,51,71,.06)",
            g1=mix(t["g1"], "#ffffff", 0.78), g2=mix(t["g2"], "#ffffff", 0.68), g3=mix(t["g3"], "#ffffff", 0.52),
            panel="rgba(255,255,255,.72)", veil1="rgba(255,255,255,.20)", veil2="rgba(255,255,255,.45)",
            tshadow="0 1px 8px rgba(255,255,255,.8)", flake=acc,
        )
        t["hover"] = mix(t["bg2"], acc, 0.30)
    else:
        t.update(
            mode="dark", text=t["cream"], text_dim="#cdd6e4", on_accent=t["bg"], hover_text="#ffffff",
            surface=t["cream"], surface_text=t["dark"], surface_focus="#f7f3ea", btn_text="#3b4255",
            sep="rgba(59,66,85,.25)", tb_bg="rgba(236,229,216,0.08)",
            panel="rgba(20,28,48,.6)", veil1="rgba(20,28,48,.30)", veil2="rgba(20,28,48,.55)",
            tshadow="0 2px 12px rgba(0,0,0,.6)", flake="#ffffff",
        )
    t["accent_a"] = _rgba(t["accent"], 0.28)
    t["accent_b"] = _rgba(t["accent"], 0.45)
    return t


_QSS = """
* { font-family: "Noto Sans", "Ubuntu", sans-serif; font-size: 13px; }
QMainWindow { background: @bg@; }

QToolBar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 @bg2@, stop:1 @bg@);
    border: none; border-bottom: 2px solid @gold@; padding: 6px 10px; spacing: 6px;
}
QToolButton {
    color: @text@; background: @tb_bg@;
    border: 1px solid rgba(211,188,142,0.35); border-radius: 14px;
    padding: 5px 12px; font-size: 15px;
}
QToolButton:hover   { background: @accent_a@; border-color: @accent@; color: @hover_text@; }
QToolButton:pressed, QToolButton:checked { background: @accent_b@; }
QToolButton::menu-indicator { image: none; }

QLineEdit {
    color: @surface_text@; background: @surface@; border: 2px solid @gold@;
    border-radius: 16px; padding: 6px 16px;
    selection-background-color: @accent@; selection-color: @on_accent@;
}
QLineEdit:focus { border-color: @accent@; background: @surface_focus@; }

QTabWidget::pane { border: none; background: @bg@; }
QTabBar { background: @bg@; }
QTabBar::tab {
    color: @text_dim@; background: @bg2@; border: 1px solid rgba(211,188,142,0.4);
    border-bottom: none; border-top-left-radius: 12px; border-top-right-radius: 12px;
    padding: 7px 16px; margin-right: 3px; min-width: 90px;
}
QTabBar::tab:selected {
    color: @surface_text@;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 @surface@, stop:1 @tint@);
    border-color: @gold@; font-weight: bold;
}
QTabBar::tab:hover:!selected { background: @hover@; color: @hover_text@; }

QToolBar#bmbar { background: @bg@; border-bottom: 1px solid rgba(211,188,142,.35); padding: 2px 8px; }
QToolBar#bmbar QToolButton { font-size: 12px; padding: 2px 10px; border-radius: 10px; }
QToolBar#bmbar QLabel { color: @text_dim@; font-size: 12px; }

QProgressBar#loadbar { background: transparent; border: none; }
QProgressBar#loadbar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 @accent@, stop:1 @gold@); }
QProgressBar { background: @bg2@; border: 1px solid @gold@; border-radius: 6px; color: @text@; text-align: center; }
QProgressBar::chunk { background: @accent@; border-radius: 5px; }

QWidget#findbar { background: @bg2@; border-top: 2px solid @gold@; }
QWidget#findbar QLineEdit { padding: 4px 12px; }

QWidget#sidebar { background: @bg@; border-right: 2px solid @gold@; }
QWidget#sidebar QToolButton { font-size: 12px; padding: 4px 8px; }
QListWidget#tablist { background: @bg@; color: @text@; border: none; outline: 0; }
QListWidget#tablist::item { padding: 6px 8px; border-radius: 10px; margin: 2px 4px; }
QListWidget#tablist::item:selected { background: @accent_b@; color: @hover_text@; border: 1px solid @gold@; }
QListWidget#tablist::item:hover:!selected { background: @hover@; }

QStatusBar { background: @bg@; color: @text_dim@; border-top: 1px solid rgba(211,188,142,.35); }

QMessageBox, QFileDialog, QInputDialog { background: @surface@; color: @surface_text@; }
QMessageBox QLabel, QInputDialog QLabel { color: @surface_text@; }
QPushButton { color: @btn_text@; background: @gold@; border: none; border-radius: 12px; padding: 6px 18px; }
QPushButton:hover { background: @accent@; }
QDialog { background: @bg@; color: @text@; }
QDialog QLabel, QCheckBox { color: @text@; }
QListWidget { background: @surface@; color: @surface_text@; border: 2px solid @gold@; border-radius: 8px; }
QListWidget::item:selected { background: @accent@; color: @on_accent@; }
QComboBox { color: @surface_text@; background: @surface@; border: 2px solid @gold@; border-radius: 10px; padding: 4px 10px; }
QMenu { background: @surface@; color: @surface_text@; border: 2px solid @gold@; padding: 4px; }
QMenu::item { padding: 6px 22px; border-radius: 6px; }
QMenu::item:selected { background: @accent@; color: @on_accent@; }
QMenu::separator { height: 1px; background: @sep@; margin: 4px 8px; }
"""


def build_qss(name, mode="dark"):
    t = palette(name, mode)
    return re.sub(r"@(\w+)@", lambda m: t[m.group(1)], _QSS)
