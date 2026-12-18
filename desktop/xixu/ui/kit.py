"""汐序桌面视觉基础。SVG 图标来自同项目移动端的 Lucide 资源。"""

import json
from functools import lru_cache
from pathlib import Path
from string import Template

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import Themes


class Ink:
    theme = Themes.PRISM
    TEXT = "#202838"
    SUB = "#485774"
    QUIET = "#4D5B78"
    RUST = "#A13C58"
    LINE = "#DFE4EF"

    @classmethod
    def styles(cls):
        theme = cls.theme
        return Template(cls.SHEET).substitute(
            primary=theme.primary,
            button=theme.button,
            glass=theme.glass,
            night=theme.night,
            hover=theme.hover,
            paper=theme.paper,
            tint=theme.tint,
        )

    SHEET = """
    QWidget { font-family:"Microsoft YaHei UI","Microsoft YaHei"; font-size:14px; color:#202838; }
    QWidget:disabled { color:#928F98; }
    QLabel { background:transparent; border:none; }
    QToolTip {background:$night; color:white; padding:6px; border:none;}
    QPushButton { border:1px solid transparent; background:transparent; padding:0 11px; border-radius:12px; font-weight:500; }
    QPushButton:hover { background:$tint; }
    QPushButton:pressed { background:$tint; }
    QPushButton:focus {border:1px solid $primary;}
    QPushButton[role="flat"] {text-align:left; color:#303D59; padding-left:12px; background:rgba(255,255,255,0.58); border:1px solid #DCE2F1; border-radius:14px;}
    QPushButton[role="nav"] { text-align:left; padding-left:14px; color:#435472; font-size:15px; }
    QPushButton[role="nav"]:hover {background:rgba(255,255,255,0.65);}
    QPushButton[role="selected"] { text-align:left; padding-left:14px; color:$night; background:$glass; border:1px solid white; border-radius:19px; font-size:15px; font-weight:bold;}
    QPushButton[role="flat"]:hover {background:#FFFFFF; border:1px solid #CFD5EB;}
    QPushButton[role="filled"] { background:$button; color:white; font-weight:bold; padding:0 15px; }
    QPushButton[role="filled"]:hover { background:$hover; }
    QPushButton[role="filled"]:disabled {background:#B2ADB8; color:white;}
    QPushButton[role="outline"] {background:white;border:1px solid #D8DEED;}
    QPushButton[role="outline"]:hover {background:$tint;border:1px solid $primary;}
    QPushButton[role="text"] {color:$primary;font-weight:600; padding:0 6px;}
    QPushButton[role="warn"] {color:#A13C58;background:#FFF3F7;}
    QPushButton[role="warn"]:hover {background:#F9E2E8;}
    QPushButton[role="small"] { padding:0; }
    QScrollArea {background:transparent; border:none;}
    QScrollBar:vertical {border:0px; background:transparent; width:6px;}
    QScrollBar::handle:vertical { background:#CED6E8; min-height:32px; border-radius:3px;}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
    QDialog {background:$paper;}
    QLineEdit,QDateEdit,QTimeEdit,QDateTimeEdit,QComboBox,QSpinBox,QPlainTextEdit {
        border:1px solid #D6DDEF;border-radius:12px;background:rgba(255,255,255,0.77);padding:8px 10px;
        selection-background-color:$primary;selection-color:white;}
    QLineEdit:focus,QDateEdit:focus,QTimeEdit:focus,QDateTimeEdit:focus,QComboBox:focus,QSpinBox:focus,QPlainTextEdit:focus {border:1px solid $primary;}
    QMenu {background:white;border:1px solid #D8DEED;padding:6px;}
    QMenu::item {padding:7px 19px;}
    QMenu::item:selected {background:$tint;}
    QMessageBox { background:white; }
    QCalendarWidget QAbstractItemView {background:white; color:#202838; selection-background-color:$primary;}
    QCalendarWidget QWidget#qt_calendar_navigationbar {background:$primary;}
    QCalendarWidget QToolButton {color:white; background:$primary; padding:6px;}
    """

    paths = json.loads(
        (Path(__file__).parent.parent / "assets" / "icons.json").read_text(encoding="utf8")
    )

    @classmethod
    @lru_cache(maxsize=192)
    def icon(cls, name: str, color: str = TEXT, side: int = 18) -> QIcon:
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none">{cls.paths[name]}</svg>'
        pix = QPixmap(side * 3, side * 3)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        QSvgRenderer(QByteArray(svg.encode())).render(p)
        p.end()
        pix.setDevicePixelRatio(3)
        return QIcon(pix)

    @staticmethod
    def font(size=14, bold=False, family="Microsoft YaHei UI") -> QFont:
        f = QFont(family)
        f.setPixelSize(size)
        f.setWeight(QFont.DemiBold if bold else QFont.Normal)
        return f


class Surface(QFrame):
    def __init__(self, color="transparent", radius=0, border="", name=""):
        super().__init__()
        self.setObjectName(name or "panel")
        props = f"background:{color};border-radius:{radius}px;border:{'1px solid ' + border if border else 'none'};"
        self.setStyleSheet(f"QFrame#{self.objectName()} {{{props}}}")


class Text(QLabel):
    def __init__(self, text: str, size=14, color=Ink.TEXT, bold=False, wrap=False, mono=False):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setText(str(text))
        face = "Segoe UI" if mono else "Microsoft YaHei UI"
        self.setStyleSheet(
            f"font-family:'{face}';font-size:{size}px;color:{color};font-weight:{'600' if bold else '400'};"
        )
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        if wrap:
            self.setWordWrap(True)
            self.setMinimumWidth(0)
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)

    def center(self):
        self.setAlignment(Qt.AlignCenter)
        return self


class Elide(Text):
    def __init__(self, text: str, *args, **kwargs):
        super().__init__(text, *args, **kwargs)
        self.original = text
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text if not text.startswith("<") else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.setText(
            self.fontMetrics().elidedText(self.original, Qt.ElideRight, max(1, self.width() - 1))
        )


class Button(QPushButton):
    COLORS = {
        "filled": "#FFFFFF",
        "nav": "#536481",
        "warn": Ink.RUST,
    }

    def __init__(
        self, caption="", icon="", role="plain", callback=None, height=38, side=17, tip="", name=""
    ):
        super().__init__(("  " if caption and icon else "") + caption)
        self.setProperty("role", role)
        self.setObjectName(name)
        self.setFixedHeight(height)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(tip or caption)
        self.setAutoDefault(False)
        if icon:
            color = (
                Ink.theme.night
                if role == "selected"
                else Ink.theme.primary
                if role == "text"
                else self.COLORS.get(role, Ink.SUB)
            )
            self.setIcon(Ink.icon(icon, color, side))
            self.setIconSize(QSize(side, side))
            if not caption:
                self.setFixedWidth(height)
                self.setStyleSheet("padding:0;")
        if tip:
            self.setToolTip(tip)
        if callback:
            self.clicked.connect(lambda _checked=False: callback())


class Symbol(QLabel):
    def __init__(self, name: str, color=Ink.SUB, size=18):
        super().__init__()
        self.setPixmap(
            Ink.icon(name, color, size).pixmap(QSize(size, size), self.devicePixelRatioF())
        )
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setScaledContents(True)


class Flow:
    @staticmethod
    def box(parent=None, margin=0, space=0, h=False) -> QLayout:
        layout = (QHBoxLayout if h else QVBoxLayout)(parent)
        layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
        layout.setSpacing(space)
        return layout

    @classmethod
    def row(cls, parent=None, margin=0, space=0):
        return cls.box(parent, margin, space, True)

    @staticmethod
    def rule(vertical=False) -> QWidget:
        w = Surface(Ink.LINE)
        if vertical:
            w.setFixedWidth(1)
        else:
            w.setFixedHeight(1)
        return w

    @staticmethod
    def clear(layout):
        while layout.count():
            obj = layout.takeAt(0)
            if obj.widget():
                obj.widget().hide()
                obj.widget().deleteLater()
            elif obj.layout():
                Flow.clear(obj.layout())

    @classmethod
    def scroll(cls, margin=0, space=0):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setStyleSheet("QWidget#pageBody{background:transparent;}")
        body.setObjectName("pageBody")
        area.setWidget(body)
        area.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        return area, cls.box(body, margin, space)
