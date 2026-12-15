"""Colors and the Qt stylesheet for the Murmr window (follows the OS light/dark mode)."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication


@dataclass(frozen=True)
class Palette:
    bg: str
    sidebar: str
    surface: str
    surface_hover: str
    border: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_text: str
    accent_hover: str
    keycap: str
    keycap_border: str
    danger: str
    success: str
    track_off: str


LIGHT = Palette(
    bg="#fdfdfd", sidebar="#17181e", surface="#ffffff", surface_hover="#f4f5f7",
    border="#e5e6ea", text="#191a20", muted="#60636e", faint="#70737e",
    accent="#087463", accent_text="#ffffff", accent_hover="#075e52",
    keycap="#fafafa", keycap_border="#dcdee3", danger="#b9334a", success="#087463",
    track_off="#adb0ba",
)

DARK = Palette(
    bg="#1c1d23", sidebar="#121318", surface="#23242b", surface_hover="#2b2d35",
    border="#32343d", text="#f3f3f6", muted="#bbbdc8", faint="#a1a4b2",
    accent="#7cebd0", accent_text="#102420", accent_hover="#97f1db",
    keycap="#2b2c35", keycap_border="#484b56", danger="#f46a80", success="#7cebd0",
    track_off="#545766",
)


def is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt < 6.5
        return QGuiApplication.palette().window().color().lightness() < 128


def current() -> Palette:
    return DARK if is_dark() else LIGHT


def _arrow(color: str) -> str:
    """A chevron SVG for combo boxes (Qt stylesheets need an image file)."""
    import tempfile
    from pathlib import Path

    path = Path(tempfile.gettempdir()) / f"whispa-chevron-{color.strip('#')}.svg"
    if not path.exists():
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            f'<path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="{color}" stroke-width="1.5" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding="utf-8")
    return path.as_posix()


def _font_family() -> str:
    if sys.platform == "win32":
        return 'font-family: "Segoe UI Variable Text", "Segoe UI";'
    if sys.platform == "darwin":
        return 'font-family: ".AppleSystemUIFont", "Helvetica Neue";'
    return ""


def stylesheet(p: Palette) -> str:
    return f"""
* {{ font-size: 13px; color: {p.text}; {_font_family()} }}
QWidget#root, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {p.bg}; }}
QWidget#sidebar {{ background: {p.sidebar}; }}
QLabel#brand {{ color: #fafaff; font-size: 23px; font-weight: 650; }}
QLabel#version {{ color: #9799a7; font-size: 11px; padding: 7px 0 0 25px; }}
QLabel#monitorCaption {{ color: #f6f6fa; font-size: 16px; font-weight: 600; }}
QLabel#monitorDetail, QLabel#hold {{ color: #afb1c1; font-size: 12px; }}
QLabel#sideKey {{ color: #edeef7; padding: 2px 6px; border-radius: 5px; border: 1px solid #484952;
    border-bottom-width: 2px; background: #2b2c34; font-weight: 600; font-size: 12px; }}
QPushButton#nav {{
    text-align: left; padding: 9px 11px; border-radius: 8px; border: 1px solid transparent;
    background: transparent; color: #c6c6d0; font-size: 14px; font-weight: 500; min-height: 20px;
}}
QPushButton#nav:hover {{ background: #25262e; color: #ffffff; }}
QPushButton#nav:checked {{ background: #303139; color: #ffffff; font-weight: 600; }}
QPushButton#nav:focus {{ border-color: #595c68; }}
QPushButton#nav:checked:focus {{ border-color: #41434e; }}
QLabel#h1 {{ font-size: 29px; font-weight: 650; }}
QLabel#h2 {{ font-size: 17px; font-weight: 600; }}
QLabel#rowTitle {{ font-weight: 600; }}
QLabel#sub, QLabel#muted {{ color: {p.muted}; }}
QLabel#faint {{ color: {p.faint}; font-size: 12px; }}
QLabel#day {{ color: {p.faint}; font-size: 11px; font-weight: 650; letter-spacing: 1.3px;
    padding: 30px 0 12px 0; }}
QLabel#statValue {{ font-size: 23px; font-weight: 600; }}
QLabel#statLabel {{ color: {p.muted}; font-size: 13px; }}
QLabel#error {{ color: {p.danger}; font-size: 12px; }}
QLabel#ok {{ color: {p.success}; font-size: 12px; }}
QLabel#time {{ color: {p.faint}; font-size: 12px; }}
QLabel#app {{ color: {p.muted}; font-size: 13px; font-weight: 600; }}
QLabel#entry {{ font-size: 15px; }}
QLabel#command {{ color: {p.accent}; font-size: 13px; font-weight: 500; }}
QLabel#keycap {{ background: {p.keycap}; border: 1px solid {p.keycap_border};
    border-bottom-width: 2px; border-radius: 6px; padding: 3px 9px; font-weight: 600; font-size: 12px; }}
QFrame#chipFrame {{ background: {p.surface_hover}; border: 1px solid {p.border}; border-radius: 12px; }}
QLabel#chip {{ background: transparent; padding: 3px 0 3px 11px; }}
QFrame#chipFrame QPushButton#icon {{ padding: 2px 8px 2px 4px; font-size: 11px; border-radius: 10px; }}
QLabel#arrow {{ color: {p.faint}; font-size: 15px; }}

QFrame#card {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#row {{ background: transparent; border: none; border-top: 1px solid {p.border}; }}
QFrame#row[first="true"] {{ border-top: none; }}
QFrame#entryRow {{ background: transparent; border: none; border-top: 1px solid {p.border}; }}

QPushButton {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px;
    padding: 6px 14px; font-weight: 600; min-height: 18px; }}
QPushButton:hover {{ background: {p.surface_hover}; }}
QPushButton#category {{ background: transparent; color: {p.muted}; padding: 6px 11px;
                         border: 1px solid transparent; border-radius: 7px; }}
QPushButton#category:hover {{ background: {p.surface_hover}; color: {p.text}; }}
QPushButton#category:checked {{ background: {p.surface_hover}; color: {p.accent}; font-weight: 600; }}
QPushButton#category:focus {{ border-color: {p.keycap_border}; }}
QPushButton:focus {{ border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.faint}; }}
QPushButton#menu {{ padding: 0; background: transparent; border: 1px solid transparent; border-radius: 6px; }}
QPushButton#menu:focus {{ border-color: {p.accent}; }}
QPushButton#menu:hover {{ background: {p.surface_hover}; }}
QPushButton#menu::menu-indicator {{ image: none; }}
QMenu {{ background: {p.surface}; color: {p.text}; padding: 5px; border: 1px solid {p.border}; }}
QMenu::item {{ padding: 7px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {p.surface_hover}; }}
QPushButton#primary {{ background: {p.accent}; color: {p.accent_text}; border: 1px solid {p.accent}; }}
QPushButton#primary:hover {{ background: {p.accent_hover}; border-color: {p.accent_hover}; }}
QPushButton#danger {{ background: {p.danger}; color: #ffffff; border: 1px solid {p.danger}; }}
QPushButton#danger:hover {{ background: #b91c1c; border-color: #b91c1c; }}
QPushButton#recording {{ background: {p.accent}; color: {p.accent_text}; border: 1px solid {p.accent}; }}
QPushButton#icon {{ background: transparent; border: none; padding: 4px 6px; color: {p.muted};
    font-size: 13px; border-radius: 6px; }}
QPushButton#icon:hover {{ background: {p.border}; color: {p.text}; }}
QPushButton#link {{ background: transparent; border: none; padding: 0; color: {p.muted};
    text-decoration: underline; font-weight: 500; }}

QLineEdit, QComboBox, QPlainTextEdit {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px;
    padding: 6px 10px; selection-background-color: {p.accent}; selection-color: {p.accent_text}; }}
QLineEdit, QComboBox {{ min-height: 18px; }}
QLineEdit#search {{ padding: 7px 9px 7px 6px; background: {p.surface_hover}; border-color: transparent; }}
QLineEdit#search:focus {{ background: {p.surface}; border-color: {p.keycap_border}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {p.accent}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{_arrow(p.muted)}"); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{ background: {p.surface}; border: 1px solid {p.border};
    selection-background-color: {p.surface_hover}; selection-color: {p.text}; outline: none; padding: 4px; }}

QScrollBar:vertical {{ width: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.faint}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 4px 8px; }}
"""
