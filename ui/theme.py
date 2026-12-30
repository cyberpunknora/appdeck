"""Темы приложения: токены B2 Graphite, палитра Qt и общий QSS.

Здесь только Qt и оформление. Бизнес-модули не импортируются, чтобы
``gui_qt.py`` и ``ui/`` оставались визуальным слоем. Все цвета интерфейса
берутся отсюда: литералы в других модулях не нужны.

Тема — светлая или почти чёрная тёмная (``ui.theme``: ``dark``/``light``/
``system``), акцент — один из пяти пресетов (``ui.accent``: ``mono`` по
умолчанию, ``copper``/``brass``/``plum``/``sage``). Токены заданы для обеих
баз и всех пресетов; ``set_theme``/``apply`` обновляют модульные константы
и QSS, чтобы переключение применялось без перезапуска.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt as _Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"

# Отступы 4/8/12/16, радиусы и шрифты — единые токены B2 Graphite.
SPACING_SM = 4
SPACING_MD = 8
SPACING_LG = 12
SPACING_XL = 16
SPACING = (SPACING_SM, SPACING_MD, SPACING_LG, SPACING_XL)
RADIUS_SM = 6
RADIUS_MD = 10
RADIUS_LG = 12
RADIUS_XL = 16
RADIUS_POPUP = 14
RADIUS_CONTROL = 18
RADIUS_PILL = 999
FONT_FAMILY = (
    '"Inter", "Segoe UI Variable Text", "Segoe UI", '
    '"Microsoft YaHei UI", "Microsoft YaHei", sans-serif'
)
FONT_UI = "Segoe UI Variable Text"
FONT_FALLBACK = "Segoe UI"
MONO_FAMILY = '"Cascadia Mono", "Consolas", monospace'

THEME_MODES: tuple[str, ...] = ("system", "dark", "light")
ACCENT_KEYS: tuple[str, ...] = ("mono", "copper", "brass", "plum", "sage")
DEFAULT_THEME = "dark"
DEFAULT_ACCENT = "mono"

# База не зависит от акцента (docs/design/final.css, 18.0b).
_BASE: dict[str, dict[str, str]] = {
    "light": {
        "page": "#e8e6e2",
        "bg": "#f6f5f3",
        "surface": "#fbfaf8",
        "surface_solid": "#fffdfb",
        "surface_alt": "#f0ede8",
        "surface_hover": "#eae7e2",
        "surface_pressed": "#e0dcd6",
        "border": "#e0dcd6",
        "border_strong": "#d2cdc6",
        "text": "#1b1a18",
        "text_muted": "#64615c",
        "text_disabled": "#94908a",
        "selection_bg": "#e6e2dc",
        "hover_row": "#eeebe6",
        "icon_hover_bg": "#e3dfd9",
        "menu_hover": "#e6e2dc",
        "grid": "#ece9e4",
        "success": "#486852",
        "success_soft": "#edf2ee",
        "danger": "#974a3f",
        "danger_soft": "#f6ecea",
        "warning": "#795b2d",
        "favorite": "#795b2d",
        "shadow": "#000000",
        "white": "#ffffff",
    },
    "dark": {
        "page": "#060607",
        "bg": "#0d0d0e",
        "surface": "#131314",
        "surface_solid": "#18181a",
        "surface_alt": "#1a1a1c",
        "surface_hover": "#202021",
        "surface_pressed": "#272728",
        "border": "#2c2c2d",
        "border_strong": "#363637",
        "text": "#f0f0f0",
        "text_muted": "#a3a3a4",
        "text_disabled": "#6e6e6f",
        "selection_bg": "#272728",
        "hover_row": "#222224",
        "icon_hover_bg": "#2e2e30",
        "menu_hover": "#2b2b2d",
        "grid": "#212122",
        "success": "#8fae96",
        "success_soft": "#252f27",
        "danger": "#cf8a80",
        "danger_soft": "#2c2524",
        "warning": "#c2a067",
        "favorite": "#c2a067",
        "shadow": "#000000",
        "white": "#ffffff",
    },
}

# Пресеты акцента: accent, hover, pressed, soft, border, on_accent.
_ACCENTS: dict[str, dict[str, dict[str, str]]] = {
    "light": {
        "mono": {
            "accent": "#4f4c48",
            "accent_hover": "#615d58",
            "accent_pressed": "#3e3b38",
            "accent_soft": "#efeeec",
            "accent_border": "#cdc9c3",
            "on_accent": "#fbfbfa",
        },
        "copper": {
            "accent": "#85553b",
            "accent_hover": "#744a33",
            "accent_pressed": "#623e2a",
            "accent_soft": "#f3ede8",
            "accent_border": "#d9c8bd",
            "on_accent": "#ffffff",
        },
        "brass": {
            "accent": "#705e3a",
            "accent_hover": "#5f5031",
            "accent_pressed": "#4e4128",
            "accent_soft": "#f2efe7",
            "accent_border": "#d6ccb9",
            "on_accent": "#ffffff",
        },
        "plum": {
            "accent": "#73596c",
            "accent_hover": "#614b5b",
            "accent_pressed": "#4f3d4a",
            "accent_soft": "#f1ecef",
            "accent_border": "#d5c7d1",
            "on_accent": "#ffffff",
        },
        "sage": {
            "accent": "#506558",
            "accent_hover": "#435548",
            "accent_pressed": "#36453b",
            "accent_soft": "#edf0ed",
            "accent_border": "#c8d2cb",
            "on_accent": "#ffffff",
        },
    },
    "dark": {
        "mono": {
            "accent": "#c7c4be",
            "accent_hover": "#d2cfc8",
            "accent_pressed": "#b4b1ab",
            "accent_soft": "#232323",
            "accent_border": "#454542",
            "on_accent": "#141415",
        },
        "copper": {
            "accent": "#b18569",
            "accent_hover": "#b7886b",
            "accent_pressed": "#a37255",
            "accent_soft": "#28211d",
            "accent_border": "#4f3c32",
            "on_accent": "#1a0f08",
        },
        "brass": {
            "accent": "#a68b5c",
            "accent_hover": "#b59a6d",
            "accent_pressed": "#927a54",
            "accent_soft": "#26231d",
            "accent_border": "#473e30",
            "on_accent": "#171206",
        },
        "plum": {
            "accent": "#a3869a",
            "accent_hover": "#a58498",
            "accent_pressed": "#94738a",
            "accent_soft": "#252025",
            "accent_border": "#433842",
            "on_accent": "#170f15",
        },
        "sage": {
            "accent": "#7d9483",
            "accent_hover": "#8aa190",
            "accent_pressed": "#6d8474",
            "accent_soft": "#212522",
            "accent_border": "#38423b",
            "on_accent": "#0f1611",
        },
    },
}

# Совместимость с прежними именами токенов.
_current_mode = DEFAULT_THEME
_current_accent = DEFAULT_ACCENT

BG = ""
SURFACE = ""
SURFACE_ALT = ""
SURFACE_HOVER = ""
SURFACE_PRESSED = ""
BORDER = ""
BORDER_STRONG = ""
TEXT = ""
TEXT_MUTED = ""
TEXT_DISABLED = ""
TEXT_2 = ""
TEXT_3 = ""
PAGE = ""
SURFACE_SOLID = ""
ACCENT = ""
ACCENT_HOVER = ""
ACCENT_PRESSED = ""
ACCENT_SOFT = ""
ACCENT_BORDER = ""
ON_ACCENT = ""
SELECTION_BG = ""
HOVER_ROW_BG = ""
GRID_LINE = ""
GREEN = ""
GREEN_HOVER = ""
GREEN_PRESSED = ""
GREEN_DISABLED = ""
RED = ""
YELLOW = ""
PURPLE = ""
WHITE = ""
SHADOW = ""
SUCCESS = ""
SUCCESS_DISABLED = ""
DANGER = ""
WARNING = ""
FAVORITE = ""
ICON_TEXT = ""
ICON_MUTED = ""
ICON_DISABLED = ""
ICON_FAVORITE = ""
ICON_HIDDEN = ""
ICON_LOCK = ""
ICON_ADMIN = ""
ICON_RUNNING = ""
RUNNING_TEXT = ""
ICON_DANGER = ""
ICON_RENAME = ""
ICON_HOVER_BG = ""
MENU_HOVER = ""
PROFILE_ACCENT = ""
PROFILE_ERROR = ""
TOKENS: dict[str, str] = {}


def _apply_tokens(mode: str, accent: str) -> None:
    """Обновить модульные константы под выбранные тему и акцент."""

    global BG, SURFACE, SURFACE_ALT, SURFACE_HOVER, SURFACE_PRESSED
    global BORDER, BORDER_STRONG, TEXT, TEXT_MUTED, TEXT_DISABLED, TEXT_2
    global TEXT_3, PAGE, SURFACE_SOLID, ACCENT, ACCENT_HOVER, ACCENT_PRESSED
    global ACCENT_SOFT, ACCENT_BORDER, ON_ACCENT, SELECTION_BG, HOVER_ROW_BG
    global GRID_LINE, GREEN, GREEN_HOVER, GREEN_PRESSED, GREEN_DISABLED
    global RED, YELLOW, PURPLE, WHITE, SHADOW, SUCCESS, SUCCESS_DISABLED
    global DANGER, WARNING, FAVORITE, ICON_TEXT, ICON_MUTED, ICON_DISABLED
    global ICON_FAVORITE, ICON_HIDDEN, ICON_LOCK, ICON_ADMIN, ICON_RUNNING
    global RUNNING_TEXT, ICON_DANGER, ICON_RENAME, ICON_HOVER_BG
    global MENU_HOVER
    global PROFILE_ACCENT, PROFILE_ERROR, TOKENS

    base = _BASE[mode]
    palette = _ACCENTS[mode][accent]

    PAGE = base["page"]
    BG = base["bg"]
    SURFACE = base["surface"]
    SURFACE_SOLID = base["surface_solid"]
    SURFACE_ALT = base["surface_alt"]
    SURFACE_HOVER = base["surface_hover"]
    SURFACE_PRESSED = base["surface_pressed"]
    BORDER = base["border"]
    BORDER_STRONG = base["border_strong"]
    TEXT = base["text"]
    TEXT_MUTED = base["text_muted"]
    TEXT_DISABLED = base["text_disabled"]
    TEXT_2 = base["text_muted"]
    TEXT_3 = base["text_disabled"]
    SELECTION_BG = base["selection_bg"]
    HOVER_ROW_BG = base["hover_row"]
    GRID_LINE = base["grid"]
    SHADOW = base["shadow"]
    WHITE = base["white"]

    ACCENT = palette["accent"]
    ACCENT_HOVER = palette["accent_hover"]
    ACCENT_PRESSED = palette["accent_pressed"]
    ACCENT_SOFT = palette["accent_soft"]
    ACCENT_BORDER = palette["accent_border"]
    ON_ACCENT = palette["on_accent"]

    SUCCESS = base["success"]
    DANGER = base["danger"]
    WARNING = base["warning"]
    FAVORITE = base["favorite"]
    GREEN = SUCCESS
    GREEN_HOVER = ACCENT_HOVER
    GREEN_PRESSED = ACCENT_PRESSED
    GREEN_DISABLED = ACCENT_BORDER
    RED = DANGER
    YELLOW = WARNING
    PURPLE = DANGER

    ICON_TEXT = TEXT_MUTED
    ICON_MUTED = "#727273" if mode == "dark" else "#7e7a73"
    ICON_DISABLED = "#5a5a5c" if mode == "dark" else "#b6b4af"
    ICON_FAVORITE = FAVORITE
    ICON_HIDDEN = WARNING
    ICON_LOCK = FAVORITE
    ICON_ADMIN = ACCENT
    ICON_RUNNING = SUCCESS
    RUNNING_TEXT = SUCCESS
    ICON_DANGER = DANGER
    ICON_RENAME = ACCENT
    ICON_HOVER_BG = base.get("icon_hover_bg", SURFACE_HOVER)
    MENU_HOVER = base.get("menu_hover", SURFACE_HOVER)

    PROFILE_ACCENT = ACCENT
    PROFILE_ERROR = DANGER

    TOKENS = {
        "page": PAGE,
        "bg": BG,
        "surface": SURFACE,
        "surface_solid": SURFACE_SOLID,
        "surface_alt": SURFACE_ALT,
        "surface_hover": SURFACE_HOVER,
        "surface_pressed": SURFACE_PRESSED,
        "border": BORDER,
        "border_strong": BORDER_STRONG,
        "text": TEXT,
        "text_muted": TEXT_MUTED,
        "text_disabled": TEXT_DISABLED,
        "accent": ACCENT,
        "accent_hover": ACCENT_HOVER,
        "accent_pressed": ACCENT_PRESSED,
        "accent_soft": ACCENT_SOFT,
        "accent_border": ACCENT_BORDER,
        "on_accent": ON_ACCENT,
        "selection_bg": SELECTION_BG,
        "hover_row": HOVER_ROW_BG,
        "icon_hover_bg": ICON_HOVER_BG,
        "menu_hover": MENU_HOVER,
        "grid": GRID_LINE,
        "success": SUCCESS,
        "danger": DANGER,
        "warning": WARNING,
        "favorite": FAVORITE,
        "green": GREEN,
        "green_hover": GREEN_HOVER,
        "green_pressed": GREEN_PRESSED,
        "green_disabled": GREEN_DISABLED,
        "red": RED,
        "yellow": YELLOW,
        "purple": PURPLE,
        "white": WHITE,
        "shadow": SHADOW,
        "font": FONT_FAMILY,
        "mono": MONO_FAMILY,
        "radius_sm": f"{RADIUS_SM}px",
        "radius_md": f"{RADIUS_MD}px",
        "radius_lg": f"{RADIUS_LG}px",
        "radius_xl": f"{RADIUS_XL}px",
        "radius_popup": f"{RADIUS_POPUP}px",
        "radius_control": f"{RADIUS_CONTROL}px",
        "radius_pill": f"{RADIUS_PILL}px",
    }


def normalize_mode(mode: object) -> str:
    """``system``/``dark``/``light``; неизвестное — к умолчанию."""

    return mode if mode in THEME_MODES else DEFAULT_THEME


def normalize_accent(accent: object) -> str:
    """Один из пяти пресетов; неизвестное — ``mono``."""

    return accent if accent in ACCENT_KEYS else DEFAULT_ACCENT


def system_prefers_dark() -> bool:
    """Указала ли система тёмное оформление (неизвестно — тёмная)."""

    app = QApplication.instance()
    if app is None:
        return True
    try:
        scheme = app.styleHints().colorScheme()
        return scheme != _Qt.ColorScheme.Light
    except Exception:
        return True


def resolve_mode(mode: object) -> str:
    """Итоговая тема: ``system`` раскрывается в ``dark``/``light``."""

    chosen = normalize_mode(mode)
    if chosen == "system":
        return "dark" if system_prefers_dark() else "light"
    return chosen


def current_mode() -> str:
    return _current_mode


def current_accent() -> str:
    return _current_accent


def accent_swatch(key: str, mode: str | None = None) -> tuple[str, str]:
    """Цвет акцента и текста на нём для кнопки-превью в настройках."""

    palette_mode = mode if mode in ("light", "dark") else resolve_mode("dark")
    palette = _ACCENTS[palette_mode][normalize_accent(key)]
    return palette["accent"], palette["on_accent"]


def set_theme(mode: object = DEFAULT_THEME, accent: object = DEFAULT_ACCENT) -> str:
    """Запомнить выбор и пересчитать токены; возвращает итоговую тему."""

    global _current_mode, _current_accent
    _current_mode = normalize_mode(mode)
    _current_accent = normalize_accent(accent)
    resolved = resolve_mode(_current_mode)
    _apply_tokens(resolved, _current_accent)
    return resolved


def build_palette() -> QPalette:
    """Палитра Qt под текущие токены, включая disabled-состояния."""

    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: BG,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: SURFACE,
        QPalette.ColorRole.AlternateBase: SURFACE_ALT,
        QPalette.ColorRole.ToolTipBase: SURFACE_ALT,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: SURFACE_ALT,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.BrightText: RED,
        QPalette.ColorRole.Link: ACCENT,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: ON_ACCENT,
        QPalette.ColorRole.PlaceholderText: TEXT_MUTED,
        QPalette.ColorRole.Light: SURFACE_HOVER,
        QPalette.ColorRole.Midlight: BORDER,
        QPalette.ColorRole.Mid: BORDER_STRONG,
        QPalette.ColorRole.Dark: PAGE,
        QPalette.ColorRole.Shadow: SHADOW,
    }
    for role, color in colors.items():
        palette.setColor(role, QColor(color))

    disabled = QPalette.ColorGroup.Disabled
    palette.setColor(disabled, QPalette.ColorRole.WindowText, QColor(TEXT_DISABLED))
    palette.setColor(disabled, QPalette.ColorRole.Text, QColor(TEXT_DISABLED))
    palette.setColor(disabled, QPalette.ColorRole.ButtonText, QColor(TEXT_DISABLED))
    palette.setColor(disabled, QPalette.ColorRole.Highlight, QColor(SURFACE_HOVER))
    palette.setColor(
        disabled, QPalette.ColorRole.HighlightedText, QColor(TEXT_DISABLED)
    )
    return palette


def stylesheet() -> str:
    """Общий QSS: окна, диалоги, таблицы, меню и прокрутка."""

    values = dict(TOKENS)
    check_name = (
        "check-dark.svg"
        if QColor(ON_ACCENT).lightness() < 128
        else "check.svg"
    )
    values["check_icon"] = (ASSETS_DIR / check_name).as_posix()
    arrow_name = (
        "chevron-muted-dark.svg"
        if QColor(SURFACE).lightness() < 128
        else "chevron-muted-light.svg"
    )
    values["combo_arrow"] = (ASSETS_DIR / arrow_name).as_posix()
    return QSS % values


def apply(
    app: QApplication,
    mode: object | None = None,
    accent: object | None = None,
) -> None:
    """Применить тему ко всему приложению, включая диалоги и меню."""

    if mode is None:
        mode = _current_mode
    if accent is None:
        accent = _current_accent
    resolved = set_theme(mode, accent)
    qss = stylesheet()
    signature = (resolved, _current_accent, qss)
    if getattr(app, "_opener_theme_signature", None) == signature:
        return
    app._opener_theme_signature = signature
    # setStyle("Fusion") пересоздаёт стиль (~35 мс) — достаточно один раз.
    if getattr(app, "_opener_style_ready", False) is not True:
        app.setStyle("Fusion")
        app._opener_style_ready = True
    # Палитра от акцента и темы зависит так же, как QSS; не трогаем её,
    # если ключ не изменился.
    palette_key = (resolved, _current_accent)
    if getattr(app, "_opener_palette_key", None) != palette_key:
        app._opener_palette_key = palette_key
        app.setPalette(build_palette())
    app.setStyleSheet(qss)


_apply_tokens(DEFAULT_THEME, DEFAULT_ACCENT)


QSS = """
    QWidget {
        font-family: %(font)s;
        font-size: 10pt;
        color: %(text)s;
    }
    QMainWindow, QWidget#central, QDialog, QStatusBar, QMessageBox, QInputDialog {
        background: %(bg)s;
    }
    QLabel:disabled, QCheckBox:disabled {
        color: %(text_disabled)s;
    }
    QMenu {
        background: %(surface_solid)s;
        border: 1px solid %(border_strong)s;
        border-radius: 10px;
        padding: 4px;
        font-size: 9.5pt;
    }
    QMenu::item {
        padding: 6px 26px 6px 10px;
        border-radius: 6px;
        color: %(text)s;
    }
    QMenu::icon {
        padding-left: 10px;
    }
    QMenu::item:selected {
        background: %(menu_hover)s;
        color: %(text)s;
    }
    QMenu::item:disabled {
        color: %(text_disabled)s;
    }
    QMenu::separator {
        height: 1px;
        background: %(border)s;
        margin: 4px 6px;
    }
    QLabel#menuHeader {
        color: %(text_muted)s;
        padding: 6px 10px 4px 10px;
        font-size: 8.5pt;
        font-weight: 600;
        background: transparent;
    }
    QToolTip {
        background: %(surface_alt)s;
        color: %(text)s;
        border: 1px solid %(border_strong)s;
        padding: 4px 6px;
    }
    QLineEdit, QPlainTextEdit {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: 17px;
        padding: 4px 12px;
        min-height: 20px;
        color: %(text)s;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text)s;
    }
    QLineEdit {
        min-height: 24px;
    }
    QPlainTextEdit {
        font-family: %(mono)s;
        font-size: 9pt;
        border-radius: 12px;
    }
    QLineEdit:focus, QPlainTextEdit:focus {
        border-color: %(accent)s;
    }
    QLineEdit:disabled, QPlainTextEdit:disabled {
        color: %(text_disabled)s;
        background: %(bg)s;
    }
    QFrame#searchField {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: %(radius_control)s;
    }
    QFrame#searchField:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
    }
    QFrame#searchField[focused="true"] {
        background: %(surface)s;
        border-color: %(accent)s;
    }
    QFrame#searchField[focused="true"]:hover {
        background: %(surface_hover)s;
    }
    QLineEdit#searchInput {
        background: transparent;
        border: none;
        border-radius: 0;
        padding: 0 4px 0 0;
        min-height: 0;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text)s;
    }
    QToolButton#searchClearButton {
        background: transparent;
        border: none;
        border-radius: 11px;
        padding: 0;
    }
    QToolButton#searchClearButton:hover {
        background: transparent;
    }
    QToolButton#searchClearButton:pressed {
        background: transparent;
    }
    QToolButton#searchClearButton:disabled {
        background: transparent;
    }
    QToolButton#searchAddButton {
        background: transparent;
        border: none;
        border-radius: 15px;
        padding: 0;
    }
    QToolButton#searchAddButton:hover {
        background: transparent;
    }
    QToolButton#searchAddButton:pressed {
        background: transparent;
    }
    QToolButton#searchAddButton:disabled {
        background: transparent;
    }
    QLineEdit#inlineRenameEditor {
        border: 1px solid %(accent)s;
        border-radius: 10px;
        padding: 0 8px;
        min-height: 0;
    }
    QPushButton, QToolButton {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 15px;
        padding: 4px 12px;
        min-height: 20px;
        color: %(text)s;
    }
    QPushButton#dialogButton {
        border-radius: 17px;
        min-height: 24px;
    }
    QDialog QPushButton#dialogButton {
        border-radius: 17px;
        min-height: 24px;
    }
    QFrame#dialogCard {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: 12px;
    }
    QFrame#dialogCard[soft="true"] {
        border: 1px solid %(border)s;
    }
    QFrame#infoBar {
        background: %(surface_solid)s;
        border: 1px solid %(border_strong)s;
        border-radius: 12px;
    }
    QLabel#infoBarText {
        color: %(text)s;
    }
    QToolButton#infoBarClose {
        background: transparent;
        border: none;
        border-radius: 12px;
        padding: 0;
    }
    QToolButton#infoBarClose:hover {
        background: %(surface_hover)s;
    }
    QToolButton#infoBarClose:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton:hover, QToolButton:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
    }
    QPushButton:pressed, QToolButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton:checked, QToolButton:checked {
        background: %(accent_soft)s;
        border-color: %(accent)s;
    }
    QPushButton:disabled, QToolButton:disabled {
        color: %(text_disabled)s;
        background: %(bg)s;
        border-color: %(border)s;
    }
    QFrame#iconPlaque {
        background: %(surface_alt)s;
        border: none;
        border-radius: %(radius_control)s;
    }
    QFrame#iconPlaque[compact="true"] {
        border-radius: 16px;
    }
    QToolButton#roundIconButton {
        background: transparent;
        border: none;
        border-radius: 15px;
        padding: 0;
    }
    QToolButton#roundIconButton[compact="true"] {
        border-radius: 13px;
    }
    QToolButton#roundIconButton:hover {
        background: transparent;
    }
    QToolButton#roundIconButton:pressed {
        background: transparent;
    }
    QToolButton#roundIconButton:disabled {
        background: transparent;
    }
    QToolButton#settingsButton, QToolButton#helpButton,
    QToolButton#bugButton {
        background: transparent;
        border: none;
        border-radius: %(radius_control)s;
        padding: 0;
    }
    QToolButton#settingsButton:hover, QToolButton#helpButton:hover,
    QToolButton#bugButton:hover {
        background: transparent;
    }
    QToolButton#settingsButton:pressed, QToolButton#helpButton:pressed,
    QToolButton#bugButton:pressed {
        background: transparent;
    }
    QToolButton#settingsButton:disabled, QToolButton#helpButton:disabled,
    QToolButton#bugButton:disabled {
        background: transparent;
        border: none;
    }
    QTabWidget#settingsTabs {
        background: transparent;
    }
    QTabWidget#settingsTabs::pane {
        border: none;
        background: transparent;
        top: 0px;
    }
    QTabBar#settingsTabBar {
        background: transparent;
    }
    QTabWidget#settingsTabs QTabBar::tab {
        background: transparent;
        border: none;
    }
    QLabel#settingsHeading {
        font-weight: 600;
    }
    QLabel#dialogTitle {
        font-size: 14pt;
        font-weight: 600;
    }
    QLabel#dialogBody {
        color: %(text_muted)s;
    }
    QLabel#settingsHint, QLabel#dialogHint {
        color: %(text_muted)s;
    }
    QLabel#settingsStatus {
        color: %(text_muted)s;
    }
    QLabel#settingsStatus[severity="success"] {
        color: %(success)s;
    }
    QLabel#settingsStatus[severity="error"] {
        color: %(danger)s;
    }
    QPushButton#accentPreview {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 15px;
        padding: 4px 10px;
        color: %(text)s;
    }
    QPushButton#accentPreview:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
    }
    QPushButton#accentPreview:checked {
        background: %(accent_soft)s;
        border: 2px solid %(accent)s;
    }
    QDialog#firstRunWindow {
        background: %(bg)s;
    }
    QLabel#firstRunTitle {
        color: %(text)s;
        font-size: 21pt;
        font-weight: 600;
    }
    QLabel#firstRunSubtitle {
        color: %(text_muted)s;
        font-size: 10.5pt;
    }
    QWidget#firstRunPage, QStackedWidget#firstRunStack {
        background: transparent;
    }
    QLabel#firstRunSection {
        color: %(text_muted)s;
        font-size: 9pt;
        font-weight: 600;
    }
    QFrame#featureCard {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: 12px;
    }
    QFrame#featureCard:hover {
        background: %(surface_alt)s;
        border-color: %(border_strong)s;
    }
    QLabel#featureIcon {
        background: %(surface_alt)s;
        border-radius: 10px;
    }
    QLabel#featureTitle {
        color: %(text)s;
        font-size: 10.5pt;
        font-weight: 600;
    }
    QLabel#featureText {
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QFrame#choiceCard {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: 12px;
    }
    QFrame#choiceCard:hover {
        background: %(surface_alt)s;
        border-color: %(border_strong)s;
    }
    QFrame#choiceCard[selected="true"] {
        background: %(accent_soft)s;
        border: 1px solid %(accent)s;
    }
    QFrame#choiceCard:focus {
        border-color: %(accent)s;
    }
    QCheckBox#firstRunSource {
        color: %(text)s;
        font-size: 11pt;
        font-weight: 600;
        spacing: 8px;
    }
    QLabel#firstRunSourceHint {
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QLabel#firstRunNote {
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QPushButton#firstRunStart {
        background: %(accent)s;
        border: none;
        border-radius: 22px;
        color: %(on_accent)s;
        font-size: 11pt;
        font-weight: 600;
        padding: 0 32px;
        min-height: 44px;
    }
    QPushButton#firstRunStart:hover {
        background: %(accent_hover)s;
    }
    QPushButton#firstRunStart:pressed {
        background: %(accent_pressed)s;
    }
    QPushButton#firstRunBack {
        background: transparent;
        border: 1px solid %(border_strong)s;
        border-radius: 22px;
        color: %(text)s;
        font-size: 10.5pt;
        padding: 0 20px;
        min-height: 42px;
    }
    QPushButton#firstRunBack:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
    }
    QPushButton#firstRunBack:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#firstRunStart:disabled, QPushButton#firstRunBack:disabled {
        background: transparent;
        border: 1px solid %(border)s;
        color: %(text_disabled)s;
    }
    QLabel#emptyState {
        color: %(text_muted)s;
        font-size: 11pt;
    }
    QFrame#profilesPlaque, QFrame#commandPlaque {
        background: %(surface_alt)s;
        border: none;
        border-radius: 20px;
    }
    QPushButton#primaryPill {
        background: %(accent)s;
        border: none;
        border-radius: 17px;
        color: %(on_accent)s;
        padding: 0 14px;
        min-height: 34px;
        font-weight: 600;
    }
    QPushButton#primaryPill:hover {
        background: %(accent_hover)s;
    }
    QPushButton#primaryPill:pressed {
        background: %(accent_pressed)s;
    }
    QPushButton#primaryPill:disabled {
        background: %(accent_soft)s;
        color: %(text_disabled)s;
    }
    QPushButton#ghostPill {
        background: transparent;
        border: none;
        border-radius: 17px;
        color: %(text)s;
        padding: 0 14px;
        min-height: 34px;
    }
    QPushButton#ghostPill:hover {
        background: %(surface_hover)s;
    }
    QPushButton#ghostPill:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#ghostPill:disabled {
        background: transparent;
        color: %(text_disabled)s;
    }
    QPushButton#ghostPill:disabled:hover {
        background: transparent;
    }
    QPushButton#filtersToggle, QPushButton#clearSelectionButton,
    QPushButton#panelToggle, QPushButton#bottomRefreshButton {
        background: transparent;
        border: none;
        border-radius: 15px;
        color: %(text)s;
        padding: 0 12px;
        min-height: 30px;
    }
    QPushButton#filtersToggle:hover, QPushButton#clearSelectionButton:hover,
    QPushButton#panelToggle:hover, QPushButton#bottomRefreshButton:hover {
        background: %(surface_hover)s;
    }
    QPushButton#filtersToggle:pressed, QPushButton#clearSelectionButton:pressed,
    QPushButton#panelToggle:pressed, QPushButton#bottomRefreshButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#filtersToggle:checked, QPushButton#panelToggle:checked {
        background: transparent;
        color: %(accent)s;
    }
    QPushButton#filtersToggle:checked:hover,
    QPushButton#panelToggle:checked:hover {
        background: %(surface_hover)s;
        color: %(accent)s;
    }
    QPushButton#bottomRefreshButton:disabled,
    QPushButton#filtersToggle:disabled,
    QPushButton#clearSelectionButton:disabled,
    QPushButton#panelToggle:disabled {
        background: transparent;
        color: %(text_disabled)s;
    }
    QPushButton#bottomRefreshButton:disabled:hover,
    QPushButton#filtersToggle:disabled:hover,
    QPushButton#clearSelectionButton:disabled:hover,
    QPushButton#panelToggle:disabled:hover {
        background: transparent;
    }
    QWidget#overlayHost {
        background: transparent;
    }
    QFrame#bottomBar {
        background: transparent;
        border: none;
        border-radius: 0;
    }
    QFrame#detailsPopup {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: %(radius_control)s;
    }
    QWidget#detailsHead {
        background: transparent;
    }
    QLabel#summaryItem {
        color: %(text_muted)s;
    }
    QFrame#summarySeparator {
        background: %(border)s;
        border: none;
    }
    QToolButton#panelClose {
        background: transparent;
        border: none;
        border-radius: 12px;
        padding: 0;
    }
    QToolButton#panelClose:hover {
        background: %(surface_hover)s;
    }
    QToolButton#panelClose:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#detailsClearButton {
        background: transparent;
        border: none;
        border-radius: 13px;
        color: %(text_muted)s;
        padding: 0 10px;
        font-size: 9pt;
    }
    QPushButton#detailsClearButton:hover {
        background: %(surface_hover)s;
        color: %(text)s;
    }
    QPushButton#detailsClearButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#detailsTab {
        background: transparent;
        border: none;
        border-radius: 0;
        color: %(text_muted)s;
        font-weight: 400;
        padding: 0 10px;
    }
    QPushButton#detailsTab:hover {
        color: %(text)s;
        background: transparent;
    }
    QPushButton#detailsTab:checked {
        color: %(text)s;
        font-weight: 600;
        border-bottom: 2px solid %(accent)s;
    }
    QWidget#detailsBody {
        background: transparent;
    }
    QScrollArea#settingsScroll, QScrollArea#settingsScroll > QWidget,
    QScrollArea#settingsScroll > QWidget > QWidget,
    QWidget#settingsContent {
        background: transparent;
        border: none;
    }
    QScrollArea#filterScroll, QScrollArea#filterScroll > QWidget,
    QScrollArea#filterScroll > QWidget > QWidget, QWidget#filterChips {
        background: transparent;
        border: none;
    }
    QWidget#summaryPanel, QFrame#summaryColumn {
        background: transparent;
        border: none;
    }
    QLabel#summaryColumnTitle {
        color: %(text)s;
        font-size: 10pt;
        font-weight: 600;
    }
    QLabel#summaryColumnSubtitle {
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QLabel#summaryColumnCount {
        color: %(text_muted)s;
        font-size: 9pt;
        font-weight: 600;
    }
    QListWidget#summaryList {
        background: transparent;
        border: none;
        padding: 0;
        color: %(text)s;
        outline: none;
    }
    QListWidget#summaryList::item {
        padding: 2px 4px;
        border-radius: 6px;
    }
    QListWidget#summaryList::item:hover {
        background: %(surface_hover)s;
    }
    QLabel#summaryEmpty {
        color: %(text_muted)s;
        font-style: italic;
        padding: 0;
    }
    QLabel#summaryNotice {
        color: %(warning)s;
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 12px;
        font-size: 9pt;
        padding: 6px 8px;
        margin-bottom: 6px;
    }
    QLabel#summaryEmptyState {
        color: %(warning)s;
        font-size: 10.5pt;
        padding: 12px;
    }
    QListWidget#logView, QPlainTextEdit#logView {
        background: %(surface_alt)s;
        border: none;
        border-radius: 12px;
        padding: 4px;
        color: %(text)s;
        outline: none;
        selection-background-color: %(accent_soft)s;
        selection-color: %(text)s;
    }
    QListWidget#logView::item {
        border: none;
        padding: 0;
    }
    QScrollArea#helpBrowser {
        background: transparent;
        border: none;
    }
    QScrollArea#helpBrowser > QWidget > QWidget,
    QWidget#helpContentBody {
        background: transparent;
    }
    QFrame#helpCard {
        background: %(surface)s;
        border: 1px solid %(border)s;
        border-radius: 12px;
    }
    QLabel#helpPageTitle {
        color: %(text)s;
        font-size: 14pt;
        font-weight: 600;
    }
    QLabel#helpCardTitle {
        color: %(text)s;
        font-size: 10.5pt;
        font-weight: 600;
    }
    QLabel#helpCardBody {
        color: %(text)s;
        font-size: 10pt;
    }
    QListWidget#helpTopics {
        background: transparent;
        border: none;
        padding: 0;
        outline: none;
        color: %(text)s;
    }
    QListWidget#helpTopics::item {
        min-height: 32px;
        padding: 0 10px;
        border-radius: 8px;
    }
    QListWidget#helpTopics::item:hover {
        background: %(surface_hover)s;
    }
    QListWidget#helpTopics::item:selected {
        background: %(selection_bg)s;
        color: %(text)s;
        font-weight: 600;
    }
    QWidget#hotkeyKeys {
        background: transparent;
    }
    QLabel#hotkeyKey {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 5px;
        padding: 1px 6px;
        font-family: %(mono)s;
        font-size: 8.5pt;
        font-weight: 600;
        color: %(text)s;
    }
    QLabel#hotkeyPlus {
        color: %(text_disabled)s;
        font-size: 8.5pt;
    }
    QLabel#hotkeyDescription {
        color: %(text)s;
    }
    QPushButton#filterChip {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 15px;
        padding: 0;
        min-height: 28px;
        color: %(text_muted)s;
    }
    QPushButton#filterChip:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
        color: %(text)s;
    }
    QPushButton#filterChip:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#filterChip:checked {
        background: %(accent)s;
        border-color: %(accent)s;
        color: %(on_accent)s;
    }
    QPushButton#filterClearChip {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 15px;
        padding: 0;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
    }
    QPushButton#filterClearChip:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
    }
    QPushButton#filterClearChip:pressed {
        background: %(surface_pressed)s;
    }
    QLabel#filterChipCaption {
        background: transparent;
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QLabel#filterChipCaption[active="true"] {
        color: %(on_accent)s;
        font-weight: 600;
    }
    QLabel#filterChipCount {
        background: transparent;
        color: %(text_disabled)s;
        font-size: 8pt;
    }
    QLabel#filterChipCount[active="true"] {
        color: %(on_accent)s;
    }
    QPushButton#profileChip {
        background: transparent;
        border: none;
        border-radius: 17px;
        padding: 0;
        min-height: 34px;
        color: %(text_muted)s;
    }
    QPushButton#profileChip:hover {
        background: %(surface_hover)s;
        color: %(text)s;
    }
    QPushButton#profileChip:pressed {
        background: %(surface_pressed)s;
    }
    QLabel#profileChipCaption {
        background: transparent;
        color: %(text_muted)s;
        font-size: 9pt;
    }
    QPushButton#profileCreateChip {
        background: transparent;
        border: none;
        border-radius: 17px;
        color: %(accent)s;
        padding: 0 12px;
        min-height: 34px;
        font-weight: 600;
    }
    QPushButton#profileCreateChip:hover {
        background: %(accent_soft)s;
        color: %(accent)s;
    }
    QPushButton#profileCreateChip:pressed {
        background: %(surface_pressed)s;
    }
    QToolButton#profileAddButton {
        background: transparent;
        border: none;
        border-radius: 17px;
        padding: 0;
        min-height: 34px;
    }
    QToolButton#profileAddButton:hover {
        background: %(surface_hover)s;
    }
    QToolButton#profileAddButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#primary {
        background: %(accent)s;
        border: none;
        border-radius: 17px;
        color: %(on_accent)s;
        padding: 5px 16px;
        min-height: 24px;
        font-weight: 600;
    }
    QPushButton#primary:hover {
        background: %(accent_hover)s;
    }
    QPushButton#primary:pressed {
        background: %(accent_pressed)s;
    }
    QPushButton#primary:disabled {
        background: %(accent_soft)s;
        color: %(text_disabled)s;
    }
    QPushButton#dangerButton {
        color: %(danger)s;
    }
    QPlainTextEdit#reportEdit {
        font-family: %(font)s;
        font-size: 10pt;
    }
    QPlainTextEdit#reportEdit[invalid="true"] {
        border-color: %(danger)s;
    }
    QLabel#reportError {
        color: %(danger)s;
    }
    QLineEdit#profileNameEdit[invalid="true"] {
        border-color: %(danger)s;
    }
    QLineEdit#profileNameEdit[invalid="true"]:focus {
        border-color: %(danger)s;
    }
    QLabel#profileError {
        color: %(danger)s;
    }
    QLabel#profileCount {
        color: %(text_muted)s;
    }
    QLabel#countCaption, QLabel#selectedCount {
        color: %(text)s;
    }
    QLabel#selectedCount {
        font-weight: 600;
    }
    QToolButton#profileColorButton {
        padding: 0;
        border-radius: 15px;
        min-width: 26px;
        max-width: 26px;
        min-height: 26px;
        max-height: 26px;
    }
    QToolButton#profileColorSwatch {
        padding: 0;
        border-radius: 13px;
        min-width: 22px;
        max-width: 22px;
        min-height: 22px;
        max-height: 22px;
    }
    QWidget#profileColorGrid {
        background: transparent;
    }
    QLabel#profileSectionTitle {
        color: %(text)s;
        font-weight: 600;
    }
    QLabel#profileSectionBadge {
        background: %(surface_hover)s;
        color: %(text_muted)s;
        border-radius: 9px;
        padding: 1px 8px;
        font-size: 9pt;
    }
    QLabel#profileAppList {
        color: %(text)s;
    }
    QLabel#profileAppEmpty {
        color: %(text_muted)s;
        font-style: italic;
    }
    QLabel#profileAppHint {
        color: %(text_muted)s;
    }
    QLabel#profilePreview {
        color: %(text_muted)s;
    }
    QFrame#profileDivider {
        background: %(border)s;
        border: none;
    }
    QPushButton#profilePickButton {
        background: transparent;
        border: 1px solid %(border_strong)s;
        border-radius: 17px;
        color: %(accent)s;
        padding: 0 12px;
        min-height: 32px;
        font-weight: 600;
    }
    QPushButton#profilePickButton:hover {
        background: %(accent_soft)s;
        border-color: %(accent)s;
    }
    QPushButton#profilePickButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#profileModeChip {
        background: transparent;
        border: 1px solid %(border_strong)s;
        border-radius: 15px;
        color: %(text_muted)s;
        padding: 0 10px;
        min-height: 28px;
    }
    QPushButton#profileModeChip:hover {
        background: %(surface_hover)s;
        border-color: %(accent_border)s;
        color: %(text)s;
    }
    QPushButton#profileModeChip:checked {
        background: %(accent_soft)s;
        border-color: %(accent)s;
        color: %(accent)s;
        font-weight: 600;
    }
    QFrame#tableCard {
        background: transparent;
        border: none;
        border-radius: %(radius_lg)s;
    }
    QTableView {
        background: %(surface)s;
        alternate-background-color: %(surface_alt)s;
        border: none;
        border-radius: 0;
        selection-background-color: %(selection_bg)s;
        selection-color: %(text)s;
        outline: none;
        color: %(text)s;
    }
    QTableView::item {
        border: none;
        padding: 0 6px;
    }
    QTableView::item:selected {
        background: %(selection_bg)s;
        color: %(text)s;
    }
    QTableView::indicator, QCheckBox::indicator {
        width: 16px;
        height: 16px;
        border: 1px solid %(border_strong)s;
        border-radius: 4px;
        background: %(bg)s;
    }
    QTableView::indicator:hover, QCheckBox::indicator:hover {
        border-color: %(accent)s;
    }
    QTableView::indicator:checked, QCheckBox::indicator:checked {
        background: %(accent)s;
        border-color: %(accent)s;
        image: url("%(check_icon)s");
    }
    QTableView::indicator:disabled, QCheckBox::indicator:disabled {
        background: %(surface_alt)s;
        border-color: %(border)s;
    }
    QHeaderView::section {
        background: %(surface_alt)s;
        border: none;
        border-right: 1px solid %(grid)s;
        border-bottom: 1px solid %(border)s;
        padding: 4px 6px;
        color: %(text_muted)s;
        font-weight: 600;
    }
    QHeaderView::section:hover {
        background: %(surface_hover)s;
        color: %(text)s;
    }
    QTableCornerButton::section {
        background: %(surface_alt)s;
        border: none;
    }
    QStatusBar {
        color: %(text_muted)s;
    }
    QStatusBar::item {
        border: none;
    }
    QComboBox {
        background: %(surface_alt)s;
        border: 1px solid %(border_strong)s;
        border-radius: 13px;
        padding: 3px 10px;
        color: %(text)s;
    }
    QComboBox::drop-down {
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 22px;
        border: none;
        background: transparent;
    }
    QComboBox::down-arrow {
        image: url("%(combo_arrow)s");
        width: 12px;
        height: 12px;
    }
    QComboBox:disabled {
        background: %(bg)s;
        border-color: %(border)s;
        color: %(text_disabled)s;
    }
    QComboBox QAbstractItemView {
        background: %(surface_solid)s;
        color: %(text)s;
        border: 1px solid %(border_strong)s;
        border-radius: %(radius_popup)s;
        padding: 5px;
        outline: none;
        selection-background-color: %(menu_hover)s;
        selection-color: %(text)s;
    }
    QComboBox QAbstractItemView::item {
        min-height: 28px;
        padding: 0 10px;
        border-radius: 9px;
        color: %(text)s;
    }
    QComboBox QAbstractItemView::item:hover,
    QComboBox QAbstractItemView::item:selected {
        background: transparent;
        color: %(text)s;
        border-radius: 9px;
    }
    QComboBoxPrivateContainer {
        background: transparent;
        border: none;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 12px;
        margin: 0;
    }
    QScrollBar::handle:vertical {
        background: %(border_strong)s;
        min-height: 24px;
        border-radius: 6px;
    }
    QScrollBar::handle:vertical:hover {
        background: %(text_disabled)s;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0;
    }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: transparent;
    }
    QScrollBar:horizontal {
        background: transparent;
        height: 12px;
        margin: 0;
    }
    QScrollBar::handle:horizontal {
        background: %(border_strong)s;
        min-width: 24px;
        border-radius: 6px;
    }
    QScrollBar::handle:horizontal:hover {
        background: %(text_disabled)s;
    }
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
        width: 0;
    }
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
        background: transparent;
    }
"""
