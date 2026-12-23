"""All visual styling lives here: QPalette plus one QSS template filled from the design tokens.

Theme (Harbor, Plum, ...) and mode (light, dark, or match the computer) are separate choices.
A theme only changes colours, never layout, type or wording. Widgets that paint themselves
(charts, switches, masks) read colours from ``manager().colors`` and listen to ``changed``.
"""

from __future__ import annotations

import logging
from importlib import resources

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QLabel

from pyggy.ui.design import tokens

log = logging.getLogger(__name__)
FONT_FAMILY = "Figtree"
FALLBACK_FAMILIES = ["Figtree", "Segoe UI", "Helvetica Neue", "Arial"]
MODES = ("system", "light", "dark")  # "system" = match computer


FONT_FILES = (
    "Figtree-Regular.ttf",
    "Figtree-Medium.ttf",
    "Figtree-SemiBold.ttf",
    "Figtree-Bold.ttf",
)


def load_font() -> str:
    """Register the bundled Figtree weights (400, 500, 600, 700). Returns the family."""
    family = ""
    for name in FONT_FILES:
        path = resources.files("pyggy.ui.design") / "fonts" / name
        with resources.as_file(path) as file:
            font_id = QFontDatabase.addApplicationFont(str(file))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        family = family or (families[0] if families else "")
    if not family:
        log.warning("Figtree font could not be loaded; using a system font")
        return "Segoe UI"
    return family


def with_tabular_figures(font: QFont) -> QFont:
    """Turn on tabular figures so columns of numbers line up (needs Qt 6.7+)."""
    try:
        font.setFeature(QFont.Tag("tnum"), 1)
    except (AttributeError, TypeError):  # pragma: no cover - older Qt
        log.info("tabular figures not supported by this Qt")
    return font


def make_font(style: str, small: bool = False, family: str = FONT_FAMILY) -> QFont:
    t = tokens.type_style(style, small)
    font = QFont(family)
    font.setPixelSize(round(t.size))
    font.setWeight(QFont.Weight(t.weight))
    return with_tabular_figures(font)


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.theme = tokens.default_theme()
        self.mode = "system"
        self.small = False
        self.family = FONT_FAMILY
        self.colors: dict[str, str] = tokens.palette(self.theme, "light")
        self._app: QApplication | None = None

    # -- state ---------------------------------------------------------------------
    @property
    def dark(self) -> bool:
        if self.mode == "dark":
            return True
        if self.mode == "light":
            return False
        hints = QGuiApplication.styleHints()
        return bool(hints and hints.colorScheme() == Qt.ColorScheme.Dark)

    def color(self, role: str) -> QColor:
        return QColor(self.colors[role])

    def install(self, app: QApplication) -> None:
        self._app = app
        app.setStyle("Fusion")
        self.family = load_font()
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(self._system_scheme_changed)
        self.apply()

    def set_theme(self, theme: str | None = None, mode: str | None = None) -> None:
        if theme is not None:
            self.theme = theme if theme in tokens.theme_names() else tokens.default_theme()
        if mode is not None:
            self.mode = mode if mode in MODES else "system"
        self.apply()

    def set_small(self, small: bool) -> None:
        if small != self.small:
            self.small = small
            self.apply()

    def _system_scheme_changed(self) -> None:
        if self.mode == "system":
            self.apply()

    # -- applying --------------------------------------------------------------------
    def apply(self) -> None:
        self.colors = tokens.palette(self.theme, "dark" if self.dark else "light")
        app = self._app
        if app is not None:
            font = make_font("table", self.small, self.family)
            app.setFont(font)
            app.setPalette(build_palette(self.colors))
            app.setStyleSheet(build_qss(self.colors, self.small, self.family))
        self.changed.emit()


def build_palette(c: dict[str, str]) -> QPalette:
    p = QPalette()
    role = QPalette.ColorRole
    for qt_role, key in [
        (role.Window, "bg"),
        (role.WindowText, "ink"),
        (role.Base, "card"),
        (role.AlternateBase, "soft"),
        (role.Text, "ink"),
        (role.Button, "card"),
        (role.ButtonText, "ink"),
        (role.ToolTipBase, "tipbg"),
        (role.ToolTipText, "tipink"),
        (role.PlaceholderText, "muted"),
        (role.Highlight, "inv"),
        (role.Link, "inv"),
        (role.Mid, "rule"),
        (role.Midlight, "soft"),
        (role.Dark, "takeline"),
    ]:
        p.setColor(qt_role, QColor(c[key]))
    p.setColor(role.HighlightedText, QColor("#FFFFFF"))
    p.setColor(role.BrightText, QColor(c["warn"]))
    for group in (QPalette.ColorGroup.Disabled,):
        p.setColor(group, role.Text, QColor(c["muted"]))
        p.setColor(group, role.WindowText, QColor(c["muted"]))
        p.setColor(group, role.ButtonText, QColor(c["muted"]))
    return p


def _asset(name: str) -> str:
    """Filesystem path of a bundled design asset, for use in QSS url()."""
    path = resources.files("pyggy.ui.design") / name
    return str(path).replace("\\", "/")


def _chevron(color: str) -> str:
    """A small down chevron in the given colour, written once to the cache folder."""
    import tempfile
    from pathlib import Path

    folder = Path(tempfile.gettempdir()) / "pyggy-ui"
    folder.mkdir(exist_ok=True)
    path = folder / f"chevron-{color.lstrip('#')}.svg"
    if not path.exists():
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10">'
            f'<path d="M2 3.5l3 3 3-3" fill="none" stroke="{color}" stroke-width="1.5" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    return str(path).replace("\\", "/")


def _px(style: str, small: bool) -> str:
    t = tokens.type_style(style, small)
    return f"font-size: {round(t.size)}px; font-weight: {t.weight};"


def build_qss(c: dict[str, str], small: bool, family: str = FONT_FAMILY) -> str:
    r_summary, r_selector = tokens.radius("summary"), tokens.radius("selector")
    r_card, r_button, r_label = (
        tokens.radius("card"),
        tokens.radius("button"),
        tokens.radius("label"),
    )
    side_item = tokens.size("sidebar_item_small" if small else "sidebar_item")
    pad = tokens.space(3 if small else 4)  # card padding: 12 small, 16 normal
    return f"""
* {{ font-family: "{family}"; }}
QMainWindow, QWidget#page, QStackedWidget#pages, QScrollArea#pageScroll > QWidget > QWidget {{
    background: {c["bg"]};
}}
QWidget#sidebar {{ background: {c["bg"]}; }}
QLabel {{ color: {c["ink"]}; background: transparent; }}
QLabel[muted="true"] {{ color: {c["muted"]}; }}
QLabel#brand {{ {_px("tab_title", small)} padding: 0; }}
QLabel#startName {{ font-size: 34px; font-weight: 700; color: {c["ink"]}; }}
QLabel#startWord {{ font-size: 25px; font-weight: 600; color: {c["ink"]}; }}
QLabel#startTitle {{ font-size: {42 if small else 54}px; font-weight: 600; color: {c["ink"]}; }}
QLabel#setupTitle {{ {_px("first_run_title", small)} color: {c["ink"]}; }}
QLabel#startLead {{ font-size: {17 if small else 19}px; color: {c["ink"]}; }}
QPushButton[startButton="primary"], QPushButton[startButton="plain"],
QPushButton[startButton="quiet"] {{ min-height: 44px; padding: 0 22px; border-radius: 14px;
    font-size: 15px; font-weight: 600; border: none; background: {c["card"]}; color: {c["ink"]}; }}
QPushButton[startButton="primary"] {{ background: {c["hero"]}; color: {c["heroink"]}; }}
QPushButton[startButton="primary"]:hover {{ background: {c["herofill"]}; }}
QPushButton[startButton="quiet"] {{ background: transparent; }}
QPushButton[startButton="link"] {{ border: none; background: transparent; color: {c["inv"]};
    padding: 0; min-height: 24px; font-weight: 500; }}
QLineEdit#startPassword {{ min-height: 46px; border-radius: 14px; font-size: 17px;
    padding: 0 14px; border: 1px solid {c["takeline"]}; }}
QPushButton[pill="true"] {{ border-radius: 15px; padding: 0 14px; font-weight: 500;
    background: {c["card"]}; border: 1px solid {c["rule"]}; }}
QPushButton[pill="true"]:checked {{ background: {c["hero"]}; color: {c["heroink"]};
    border-color: {c["hero"]}; font-weight: 600; }}
QFrame#demoBanner {{ background: {c["sel"]}; border-radius: {r_summary}px; }}
QLabel#todayLine {{ {_px("summary", small)} font-size: 16px; }}
QLabel#tabTitle {{ {_px("tab_title", small)} }}
QLabel#cardTitle {{ {_px("card_title", small)} }}
QLabel[styleName="label"] {{ {_px("label", small)} color: {c["muted"]}; }}
QLabel[styleName="quiet"] {{ {_px("quiet_table", small)} }}
QLabel[styleName="cardFigure"] {{ {_px("card_figure", small)} }}

QListWidget#nav QScrollBar {{ height: 0; width: 0; }}
QListWidget#nav {{
    background: transparent; border: none; outline: none;
    {_px("quiet_table", small)} font-weight: 500;
}}
QListWidget#nav::item {{
    height: {side_item}px; padding: 0 10px; border-radius: {r_button}px;
    color: {c["muted"]}; margin: 0;
}}
QListWidget#nav::item:hover {{ background: {c["soft"]}; color: {c["ink"]}; }}
QListWidget#nav::item:selected {{
    background: {c["hero"]}; color: {c["heroink"]}; font-weight: 600;
}}
QListWidget#nav:focus {{ border: none; }}
QListWidget#serviceList {{ background: transparent; border: none; outline: none; }}
QListWidget#serviceList::item {{ padding: 9px 10px; border-bottom: 1px solid {c["rule"]};
    color: {c["ink"]}; }}
QListWidget#serviceList::item:hover {{ background: {c["soft"]}; }}
QListWidget#serviceList::item:selected {{ background: {c["sel"]}; color: {c["ink"]};
    border-radius: 8px; }}

QFrame[card="true"] {{ background: transparent; border: none; }}
QFrame[card="true"] QLabel {{ border: none; }}
QFrame[tile="hero"] {{ background: transparent; border: none; }}
QFrame[tile="hero"] QLabel {{ color: {c["heroink"]}; }}
QFrame[tile="butter"], QFrame[tile="sky"], QFrame[tile="mist"] {{
    background: transparent; border: none; }}
QFrame[tile="empty"] {{ background: transparent; border: 1.5px dashed {c["takeline"]};
    border-radius: {r_card}px; }}
QLabel#summary {{
    background: {c["mist"]}; border-radius: {r_summary}px; padding: 8px 14px;
    {_px("summary", small)}
}}
QFrame[banner="alert"] {{ background: {c["warnbg"]}; border: 1px solid {c["warn"]};
    border-radius: {r_card}px; }}
QFrame[banner="info"] {{ background: {c["card"]}; border: 1px solid {c["rule"]};
    border-radius: {r_card}px; }}

QLabel[tag="quiet"] {{ background: {c["soft"]}; color: {c["muted"]}; border-radius: {r_label}px;
    padding: 0 7px; {_px("label", small)} }}
QLabel[tag="warn"] {{ background: {c["warnbg"]}; color: {c["warn"]}; border-radius: {r_label}px;
    padding: 0 7px; {_px("label", small)} font-weight: 600; }}
QLabel[tag="good"] {{ background: {c["mist"]}; color: {c["ink"]}; border-radius: {r_label}px;
    padding: 0 7px; {_px("label", small)} }}
QLabel[tag="est"] {{ border: 1px solid {c["rule"]}; color: {c["muted"]};
    border-radius: {r_label}px; padding: 0 6px; {_px("label", small)} }}
QFrame[tile="hero"] QLabel[tag="est"] {{ border-color: rgba(255,255,255,0.45);
    color: {c["heroink"]}; }}

QPushButton {{
    min-height: {tokens.size("button") - 2}px; padding: 0 12px; background: {c["card"]};
    color: {c["ink"]}; border: 1px solid {c["rule"]}; border-radius: {r_button}px;
    font-weight: 600;
}}
QPushButton:hover {{ background: {c["soft"]}; }}
QPushButton:focus {{ border: 2px solid {c["inv"]}; }}
QPushButton:disabled {{ color: {c["muted"]}; background: {c["soft"]}; }}
QPushButton[kind="primary"] {{ background: {c["hero"]}; border-color: {c["hero"]};
    color: #FFFFFF; }}
QPushButton[kind="primary"]:hover {{ background: {c["herofill"]}; }}
QPushButton[kind="primary"]:disabled {{ background: {c["soft"]}; border-color: {c["rule"]};
    color: {c["muted"]}; }}
QPushButton[kind="danger"] {{ color: {c["warn"]}; }}
QPushButton#householdLink {{ border: none; background: transparent; color: {c["muted"]};
    text-align: left; padding: 6px 12px; }}
QPushButton#householdLink:hover {{ color: {c["ink"]}; text-decoration: underline; }}
QPushButton#backLink {{ border: none; background: transparent; color: {c["inv"]};
    padding: 4px 6px; }}
QPushButton#backLink:hover {{ text-decoration: underline; }}
QPushButton#heroLink {{ border: none; background: transparent; color: {c["heroink"]};
    padding: 2px 0; font-weight: 600; }}
QPushButton#heroLink:hover {{ text-decoration: underline; }}
QPushButton[guess="true"] {{ border: 1px dashed {c["inv"]}; }}
QPushButton:checkable:checked {{ background: {c["sel"]}; border-color: {c["inv"]};
    color: {c["ink"]}; }}
QPushButton[segment="true"] {{ border-radius: 0; border: none; background: transparent;
    color: {c["muted"]}; font-weight: 500; padding: 0 14px; }}
QPushButton[segment="true"]:checked {{ background: transparent; color: {c["ink"]};
    font-weight: 600; }}
QFrame[segmented="true"] {{ background: {c["card"]}; border: 1px solid {c["rule"]};
    border-radius: {r_selector}px; }}
QFrame[segmented="true"][onHero="true"] {{ background: rgba(255,255,255,0.10); border: none; }}
QFrame[onHero="true"] QPushButton[segment="true"] {{ color: {c["heroink"]}; padding: 0 10px; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox, QPlainTextEdit {{
    background: {c["card"]}; color: {c["ink"]}; border: 1px solid {c["rule"]};
    border-radius: {r_label}px; padding: 2px 6px; min-height: 22px;
    selection-background-color: {c["inv"]}; selection-color: #FFFFFF;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QComboBox:focus,
QPlainTextEdit:focus {{ border: 2px solid {c["inv"]}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {c["muted"]}; background: {c["soft"]}; }}
QLineEdit[needsValue="true"] {{ border-color: {c["mark"]}; background: {c["sel"]}; }}
QLineEdit[testValue="true"] {{ border-color: {c["a2"]}; background: {c["sel"]};
    font-weight: 600; }}
QComboBox QAbstractItemView {{ background: {c["card"]}; color: {c["ink"]};
    selection-background-color: {c["sel"]}; selection-color: {c["ink"]}; }}

QSlider {{ background: transparent; border: none; min-height: 24px; }}
QSlider:focus {{ border: none; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {c["mask"]}; }}
QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {c["on"]}; }}
QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -7px 0; border-radius: 9px;
    background: {c["on"]}; border: 3px solid {c["card"]}; }}
/* Not "QSlider:focus::handle": Qt applies that border to every slider, focused or not. */
QSlider::handle:horizontal:focus {{ border: 3px solid {c["inv"]}; }}

QTableView, QTableWidget {{
    background: {c["card"]}; color: {c["ink"]}; border: none; gridline-color: {c["rule"]};
    selection-background-color: {c["sel"]}; selection-color: {c["ink"]};
    alternate-background-color: {c["card"]}; outline: none;
}}
QTableView::item {{ border-bottom: 1px solid {c["rule"]}; padding: 0 4px; }}
QTableView::item:hover {{ background: {c["soft"]}; }}
QHeaderView::section {{
    background: {c["card"]}; color: {c["muted"]}; border: none;
    border-bottom: 1px solid {c["rule"]}; padding: 0 4px; {_px("label", small)}
}}
QTableCornerButton::section {{ background: {c["card"]}; border: none; }}

QGroupBox {{
    background: {c["card"]}; border: 1px solid {c["rule"]}; border-radius: {r_card}px;
    margin-top: 6px; padding: {pad + 18}px {pad}px {pad}px {pad}px; {_px("card_title", small)}
}}
QGroupBox::title {{ subcontrol-origin: padding; left: {pad}px; top: 8px; color: {c["ink"]}; }}
QGroupBox QLabel, QGroupBox QCheckBox {{ font-weight: 400; }}

QCheckBox {{ color: {c["ink"]}; spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {c["takeline"]};
    border-radius: 4px; background: {c["card"]}; }}
QCheckBox::indicator:checked {{ background: {c["inv"]}; border-color: {c["inv"]};
    image: url("{_asset("check.svg")}"); }}
QCheckBox::indicator:focus {{ border: 2px solid {c["inv"]}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button,
QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QDateEdit::drop-down {{ border: none; width: 22px; }}
QDateEdit::down-arrow {{ image: url("{_chevron(c["muted"])}"); width: 10px; height: 10px;
    margin-right: 8px; }}
QComboBox::down-arrow {{ image: url("{_chevron(c["muted"])}"); width: 10px; height: 10px;
    margin-right: 8px; }}
QToolTip {{ background: {c["tipbg"]}; color: {c["tipink"]}; border: none;
    border-radius: {r_button}px; padding: 7px 10px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c["mask"]}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {c["mask"]}; border-radius: 4px; }}
QMenu {{ background: {c["card"]}; color: {c["ink"]}; border: 1px solid {c["rule"]}; }}
QMenu::item:selected {{ background: {c["sel"]}; }}
QPushButton#typeMenu {{ text-align: left; font-weight: 500; padding: 0 10px; }}
QPushButton#typeMenu[need="true"] {{ border: 2px solid {c["inv"]}; font-weight: 600; }}
QMenu#typeMenuList {{ padding: 6px; }}
QMenu#typeMenuList::item {{ padding: 5px 16px 5px 24px; }}
QMenu#typeMenuList::item:disabled {{ color: {c["ink"]}; padding-left: 10px; }}
QStatusBar {{ background: {c["bg"]}; color: {c["muted"]}; }}
"""


_manager: ThemeManager | None = None


def manager() -> ThemeManager:
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager


# -- small helpers used by pages -----------------------------------------------------


def apply_base_style(app: QApplication) -> None:
    manager().install(app)


def set_theme(name: str) -> None:
    """Back-compat: 'system' / 'light' / 'dark' set the mode."""
    manager().set_theme(mode=name)


def headline(label: QLabel) -> QLabel:
    label.setObjectName("tabTitle")
    return label


def caption(label: QLabel) -> QLabel:
    label.setProperty("muted", True)
    label.setWordWrap(True)
    return label


def error_text(label: QLabel) -> QLabel:
    label.setObjectName("cardTitle")
    label.setWordWrap(True)
    return label
