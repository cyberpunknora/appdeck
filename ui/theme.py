"""Тёмная тема приложения: токены цветов, палитра и общий QSS.

Здесь только Qt и оформление. Бизнес-модули не импортируются, чтобы
``gui_qt.py`` и ``ui/`` оставались визуальным слоем. Все цвета интерфейса
берутся отсюда: литералы в других модулях не нужны.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"

# Фон окна и поверхностей.
BG = "#15171c"
SURFACE = "#1c1f26"
SURFACE_ALT = "#242832"
SURFACE_HOVER = "#2e333e"
SURFACE_PRESSED = "#383e4a"

# Границы и текст.
BORDER = "#363c47"
BORDER_STRONG = "#4d5665"
TEXT = "#e6e9ee"
TEXT_MUTED = "#9aa4b2"
TEXT_DISABLED = "#68707d"

# Акцент и состояния.
ACCENT = "#6cb6ff"
ACCENT_HOVER = "#8cc8ff"
ACCENT_PRESSED = "#4f9ee8"
ACCENT_SOFT = "#1e3a5c"
SELECTION_BG = "#203a58"
HOVER_ROW_BG = "#22262f"
GRID_LINE = "#2c313b"
GREEN = "#3fb950"
GREEN_HOVER = "#2ea043"
GREEN_PRESSED = "#238636"
GREEN_DISABLED = "#2f5d3c"
RED = "#f85149"
YELLOW = "#e3b341"
PURPLE = "#bc8cff"
WHITE = "#ffffff"
SHADOW = "#000000"

# Иконки в таблице и на кнопках.
ICON_TEXT = TEXT_MUTED
ICON_MUTED = "#7d8694"
ICON_DISABLED = "#4a515c"
ICON_FAVORITE = YELLOW
ICON_HIDDEN = PURPLE
ICON_LOCK = "#d4a72c"
ICON_ADMIN = ACCENT
ICON_RUNNING = GREEN
RUNNING_TEXT = "#56d364"
ICON_DANGER = RED
ICON_RENAME = ACCENT
ICON_HOVER_BG = "#343a45"

PROFILE_ACCENT = ACCENT
PROFILE_ERROR = RED

TOKENS = {
    "bg": BG,
    "surface": SURFACE,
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
    "selection_bg": SELECTION_BG,
    "hover_row": HOVER_ROW_BG,
    "grid": GRID_LINE,
    "green": GREEN,
    "green_hover": GREEN_HOVER,
    "green_pressed": GREEN_PRESSED,
    "green_disabled": GREEN_DISABLED,
    "red": RED,
    "yellow": YELLOW,
    "purple": PURPLE,
    "white": WHITE,
}


def build_palette() -> QPalette:
    """Палитра Qt: тёмные фоны и светлый текст, включая disabled-состояния."""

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
        QPalette.ColorRole.Highlight: SELECTION_BG,
        QPalette.ColorRole.HighlightedText: TEXT,
        QPalette.ColorRole.PlaceholderText: TEXT_MUTED,
        QPalette.ColorRole.Light: SURFACE_HOVER,
        QPalette.ColorRole.Midlight: BORDER,
        QPalette.ColorRole.Mid: BORDER_STRONG,
        QPalette.ColorRole.Dark: BG,
        QPalette.ColorRole.Shadow: "#0b0d10",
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
    values["check_icon"] = (ASSETS_DIR / "check.svg").as_posix()
    return QSS % values


def apply(app: QApplication) -> None:
    """Применить тему ко всему приложению, включая диалоги и меню."""

    app.setStyle("Fusion")
    app.setPalette(build_palette())
    app.setStyleSheet(stylesheet())


QSS = """
    QWidget {
        font-family: "Segoe UI";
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
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        padding: 4px;
    }
    QMenu::item {
        padding: 6px 28px 6px 16px;
        border-radius: 4px;
        color: %(text)s;
    }
    QMenu::icon {
        padding-left: 10px;
    }
    QMenu::item:selected {
        background: %(selection_bg)s;
        color: %(text)s;
    }
    QMenu::item:disabled {
        color: %(text_disabled)s;
    }
    QMenu::separator {
        height: 1px;
        background: %(border)s;
        margin: 4px 8px;
    }
    QLabel#menuHeader {
        color: %(text_muted)s;
        padding: 6px 10px 4px 10px;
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
        border: 1px solid %(border)s;
        border-radius: 5px;
        padding: 4px 8px;
        min-height: 20px;
        color: %(text)s;
        selection-background-color: %(selection_bg)s;
        selection-color: %(text)s;
    }
    QPlainTextEdit {
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 9pt;
        border-radius: 4px;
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
        border: 1px solid %(border)s;
        border-radius: 18px;
    }
    QFrame#searchField:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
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
        border-radius: 12px;
        padding: 0;
    }
    QToolButton#searchClearButton:hover {
        background: %(surface_hover)s;
    }
    QToolButton#searchClearButton:pressed {
        background: %(surface_pressed)s;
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
        background: %(surface_hover)s;
    }
    QToolButton#searchAddButton:pressed {
        background: %(surface_pressed)s;
    }
    QToolButton#searchAddButton:disabled {
        background: transparent;
    }
    QLineEdit#inlineRenameEditor {
        border: 1px solid %(accent)s;
        border-radius: 2px;
        padding: 0 4px;
        min-height: 0;
    }
    QPushButton, QToolButton {
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 5px;
        padding: 4px 12px;
        min-height: 20px;
        color: %(text)s;
    }
    QPushButton:hover, QToolButton:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
    }
    QPushButton:pressed, QToolButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton:checked, QToolButton:checked {
        background: %(selection_bg)s;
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
        border-radius: 18px;
    }
    QToolButton#roundIconButton {
        background: transparent;
        border: none;
        border-radius: 15px;
        padding: 0;
    }
    QToolButton#roundIconButton:hover {
        background: %(surface_hover)s;
    }
    QToolButton#roundIconButton:pressed {
        background: %(surface_pressed)s;
    }
    QToolButton#roundIconButton:disabled {
        background: transparent;
    }
    QToolButton#settingsButton, QToolButton#helpButton {
        background: transparent;
        border: none;
        border-radius: 18px;
        padding: 0;
    }
    QToolButton#settingsButton:hover, QToolButton#helpButton:hover {
        background: %(surface_hover)s;
    }
    QToolButton#settingsButton:pressed, QToolButton#helpButton:pressed {
        background: %(surface_pressed)s;
    }
    QLabel#settingsHeading {
        font-weight: 600;
    }
    QLabel#settingsHint {
        color: %(text_muted)s;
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
        border: 1px solid %(border)s;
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
        border: 1px solid %(border)s;
        border-radius: 10px;
    }
    QFrame#choiceCard:hover {
        background: %(surface_alt)s;
        border-color: %(border_strong)s;
    }
    QFrame#choiceCard[selected="true"] {
        background: %(selection_bg)s;
        border: 1px solid %(accent)s;
    }
    QFrame#choiceCard:focus {
        border-color: %(accent)s;
    }
    QCheckBox#firstRunSource {
        color: %(text)s;
        font-size: 11pt;
        font-weight: 600;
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
        border-radius: 10px;
        color: %(bg)s;
        font-size: 11pt;
        font-weight: 600;
        padding: 0 32px;
    }
    QPushButton#firstRunStart:hover {
        background: %(accent_hover)s;
    }
    QPushButton#firstRunStart:pressed {
        background: %(accent_pressed)s;
    }
    QPushButton#firstRunBack {
        background: transparent;
        border: 1px solid %(border)s;
        border-radius: 10px;
        color: %(text)s;
        font-size: 10.5pt;
        padding: 0 20px;
    }
    QPushButton#firstRunBack:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
    }
    QPushButton#firstRunBack:pressed {
        background: %(surface_pressed)s;
    }
    QLabel#emptyState {
        color: %(text_muted)s;
        font-size: 11pt;
    }
    QFrame#commandPlaque {
        background: %(surface_alt)s;
        border: none;
        border-radius: 20px;
    }
    QPushButton#primaryPill {
        background: %(green)s;
        border: none;
        border-radius: 16px;
        color: %(white)s;
        padding: 0 16px;
        font-weight: 600;
    }
    QPushButton#primaryPill:hover {
        background: %(green_hover)s;
    }
    QPushButton#primaryPill:pressed {
        background: %(green_pressed)s;
    }
    QPushButton#primaryPill:disabled {
        background: %(green_disabled)s;
        color: %(text_muted)s;
    }
    QPushButton#ghostPill {
        background: transparent;
        border: none;
        border-radius: 16px;
        color: %(text)s;
        padding: 0 12px;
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
    QPushButton#filtersToggle, QPushButton#panelToggle,
    QPushButton#bottomRefreshButton {
        background: transparent;
        border: 1px solid transparent;
        border-radius: 16px;
        color: %(text)s;
        padding: 0 12px;
    }
    QPushButton#filtersToggle:hover, QPushButton#panelToggle:hover,
    QPushButton#bottomRefreshButton:hover {
        background: %(surface_hover)s;
    }
    QPushButton#filtersToggle:pressed, QPushButton#panelToggle:pressed,
    QPushButton#bottomRefreshButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#filtersToggle:checked, QPushButton#panelToggle:checked {
        background: %(surface_hover)s;
    }
    QPushButton#bottomRefreshButton:disabled {
        background: transparent;
        color: %(text_disabled)s;
    }
    QWidget#overlayHost {
        background: transparent;
    }
    QFrame#bottomBar {
        background: %(surface)s;
        border: 1px solid %(border)s;
        border-radius: 14px;
    }
    QFrame#detailsPopup {
        background: %(surface)s;
        border: 1px solid %(border_strong)s;
        border-radius: 14px;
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
        border-radius: 5px;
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
        color: %(yellow)s;
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 6px;
        font-size: 9pt;
        padding: 6px 8px;
        margin-bottom: 6px;
    }
    QLabel#summaryEmptyState {
        color: %(yellow)s;
        font-size: 10.5pt;
        padding: 12px;
    }
    QPlainTextEdit#logView {
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 8px;
        padding: 8px;
        color: %(text)s;
        selection-background-color: %(selection_bg)s;
        selection-color: %(text)s;
    }
    QPlainTextEdit#logView:focus {
        border-color: %(accent)s;
    }
    QTextBrowser#helpBrowser {
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 8px;
        padding: 12px;
        color: %(text)s;
        selection-background-color: %(selection_bg)s;
        selection-color: %(text)s;
    }
    QTextBrowser#helpBrowser:focus {
        border-color: %(accent)s;
    }
    QLabel#hotkeyKeys {
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 9pt;
        font-weight: 600;
        color: %(accent)s;
    }
    QLabel#hotkeyDescription {
        color: %(text)s;
    }
    QPushButton#filterChip {
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 15px;
        padding: 0;
        min-height: 28px;
        color: %(text_muted)s;
    }
    QPushButton#filterChip:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
        color: %(text)s;
    }
    QPushButton#filterChip:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#filterChip:checked {
        background: %(selection_bg)s;
        border-color: %(accent)s;
        color: %(accent)s;
    }
    QPushButton#filterClearChip {
        background: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 15px;
        padding: 0;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
    }
    QPushButton#filterClearChip:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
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
        color: %(accent)s;
        font-weight: 600;
    }
    QLabel#filterChipCount {
        background: transparent;
        color: %(text_disabled)s;
        font-size: 8pt;
    }
    QLabel#filterChipCount[active="true"] {
        color: %(accent)s;
    }
    QFrame#profilesPlaque {
        background: %(surface_alt)s;
        border: none;
        border-radius: 20px;
    }
    QPushButton#profileChip {
        background: transparent;
        border: none;
        border-radius: 17px;
        padding: 0;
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
        padding: 0 10px;
        font-weight: 600;
    }
    QPushButton#profileCreateChip:hover {
        background: %(selection_bg)s;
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
    }
    QToolButton#profileAddButton:hover {
        background: %(surface_hover)s;
    }
    QToolButton#profileAddButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#primary {
        background: %(green)s;
        border: none;
        border-radius: 5px;
        color: %(white)s;
        padding: 5px 16px;
        font-weight: 600;
    }
    QPushButton#primary:hover {
        background: %(green_hover)s;
    }
    QPushButton#primary:pressed {
        background: %(green_pressed)s;
    }
    QPushButton#dangerButton {
        color: %(red)s;
    }
    QLabel#profileError {
        color: %(red)s;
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
        min-width: 26px;
        max-width: 26px;
        min-height: 26px;
        max-height: 26px;
    }
    QToolButton#profileColorSwatch {
        padding: 0;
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
        border: 1px solid %(border)s;
        border-radius: 15px;
        color: %(accent)s;
        padding: 0 12px;
        font-weight: 600;
    }
    QPushButton#profilePickButton:hover {
        background: %(selection_bg)s;
        border-color: %(accent)s;
    }
    QPushButton#profilePickButton:pressed {
        background: %(surface_pressed)s;
    }
    QPushButton#profileModeChip {
        background: transparent;
        border: 1px solid %(border)s;
        border-radius: 13px;
        color: %(text_muted)s;
        padding: 0 10px;
    }
    QPushButton#profileModeChip:hover {
        background: %(surface_hover)s;
        border-color: %(border_strong)s;
        color: %(text)s;
    }
    QPushButton#profileModeChip:checked {
        background: %(selection_bg)s;
        border-color: %(accent)s;
        color: %(accent)s;
        font-weight: 600;
    }
    QTableView {
        background: %(surface)s;
        alternate-background-color: %(surface_alt)s;
        border: 1px solid %(border)s;
        border-radius: 4px;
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
        width: 15px;
        height: 15px;
        border: 1px solid %(border_strong)s;
        border-radius: 3px;
        background: %(bg)s;
    }
    QTableView::indicator:hover, QCheckBox::indicator:hover {
        border-color: %(accent)s;
    }
    QTableView::indicator:checked, QCheckBox::indicator:checked {
        background: %(green)s;
        border-color: %(green_hover)s;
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
        border: 1px solid %(border)s;
        border-radius: 5px;
        padding: 3px 8px;
        color: %(text)s;
    }
    QComboBox QAbstractItemView {
        background: %(surface_alt)s;
        color: %(text)s;
        border: 1px solid %(border)s;
        selection-background-color: %(selection_bg)s;
        selection-color: %(text)s;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 12px;
        margin: 0;
    }
    QScrollBar::handle:vertical {
        background: %(surface_hover)s;
        min-height: 24px;
        border-radius: 6px;
    }
    QScrollBar::handle:vertical:hover {
        background: %(border_strong)s;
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
        background: %(surface_hover)s;
        min-width: 24px;
        border-radius: 6px;
    }
    QScrollBar::handle:horizontal:hover {
        background: %(border_strong)s;
    }
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
        width: 0;
    }
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
        background: transparent;
    }
"""
