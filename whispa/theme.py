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
    bg="#f4f7fa", sidebar="#111d2d", surface="#ffffff", surface_hover="#eaf2f5",
    border="#dce5ed", text="#162337", muted="#51647b", faint="#61738a",
    accent="#007865", accent_text="#ffffff", accent_hover="#006456",
    keycap="#f4f8fa", keycap_border="#c6d4e0", danger="#bd3e54", success="#08775f",
    track_off="#adbdcb",
)

DARK = Palette(
    bg="#101823", sidebar="#0b121f", surface="#172333", surface_hover="#21344b",
    border="#2b3b50", text="#f0f6ff", muted="#b2c2d7", faint="#92a7be",
    accent="#56e0c0", accent_text="#0c2426", accent_hover="#7ce9cf",
    keycap="#25364a", keycap_border="#40556d", danger="#e45a76", success="#5fe4bb",
    track_off="#465972",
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
QLabel#brand {{ color: #f6faff; font-size: 20px; font-weight: 700; padding-left: 4px; }}
QLabel#version {{ color: #91a6c0; font-size: 11px; padding-left: 6px; }}
QLabel#sideStatus {{ color: #d1deed; font-size: 12px; padding: 5px 6px; }}
QPushButton#nav {{
    text-align: left; padding: 10px 10px; border-radius: 10px; border: 1px solid transparent;
    background: transparent; color: #b6c6dc; font-weight: 500; min-height: 18px;
}}
QPushButton#nav:hover {{ background: #213449; color: #ffffff; }}
QPushButton#nav:checked {{ background: #1e4149; color: #80f3d6; font-weight: 600; }}
QPushButton#nav:focus {{ border-color: #56beaa; }}
QLabel#heroTitle {{ color: white; font-size: 25px; font-weight: 700; background: transparent; }}
QLabel#heroSubtitle {{ color: #d3e5f0; font-size: 13px; background: transparent; }}
QLabel#heroKey {{ color: #81f4db; font-size: 13px; font-weight: 650; background: transparent; }}
QFrame#metric {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 13px; }}
QLabel#empty {{ background: {p.surface}; padding: 28px 18px; border: 1px dashed {p.border};
    border-radius: 12px; color: {p.muted}; }}
QPushButton#jump {{ background: transparent; border: 1px solid {p.border}; border-radius: 13px;
    padding: 3px 11px; color: {p.muted}; font-weight: 500; font-size: 12px; }}
QPushButton#jump:hover {{ background: {p.surface}; color: {p.text}; }}

QLabel#h1 {{ font-size: 26px; font-weight: 700; }}
QLabel#h2 {{ font-size: 16px; font-weight: 650; }}
QLabel#rowTitle {{ font-weight: 600; }}
QLabel#sub, QLabel#muted {{ color: {p.muted}; }}
QLabel#faint {{ color: {p.faint}; font-size: 12px; }}
QLabel#day {{ color: {p.muted}; font-size: 12px; font-weight: 600; padding: 14px 4px 4px 4px; }}
QLabel#statValue {{ font-size: 24px; font-weight: 700; }}
QLabel#statLabel {{ color: {p.muted}; font-size: 12px; }}
QLabel#error {{ color: {p.danger}; font-size: 12px; }}
QLabel#ok {{ color: {p.success}; font-size: 12px; }}
QLabel#time {{ color: {p.faint}; font-size: 12px; }}
QLabel#app {{ color: {p.accent}; font-size: 12px; font-weight: 600; }}
QLabel#entry {{ font-size: 14px; }}
QLabel#command {{ color: #8b5cf6; font-size: 12px; font-weight: 600; }}
QLabel#keycap {{ background: {p.keycap}; border: 1px solid {p.keycap_border};
    border-bottom-width: 2px; border-radius: 6px; padding: 3px 9px; font-weight: 600; font-size: 12px; }}
QFrame#chipFrame {{ background: {p.surface_hover}; border: 1px solid {p.border}; border-radius: 12px; }}
QLabel#chip {{ background: transparent; padding: 3px 0 3px 11px; }}
QFrame#chipFrame QPushButton#icon {{ padding: 2px 8px 2px 4px; font-size: 11px; border-radius: 10px; }}
QLabel#arrow {{ color: {p.faint}; font-size: 15px; }}

QFrame#card {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#row {{ background: transparent; border: none; border-top: 1px solid {p.border}; }}
QFrame#row[first="true"] {{ border-top: none; }}
QFrame#entryRow {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QFrame#entryRow:hover {{ background: {p.surface_hover}; }}

QPushButton {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px;
    padding: 6px 14px; font-weight: 600; min-height: 18px; }}
QPushButton:hover {{ background: {p.surface_hover}; }}
QPushButton:focus {{ border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.faint}; }}
QPushButton#menu {{ padding: 4px; background: transparent; border: none; font-weight: 700;
    color: {p.muted}; border-radius: 6px; }}
QPushButton#menu:hover {{ background: {p.border}; }}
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
