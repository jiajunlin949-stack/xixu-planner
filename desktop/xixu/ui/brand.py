"""两处标题栏和桌面启动器都使用鸿蒙内测原图，保留透明度。"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QWidget


class Emblem(QWidget):
    ORIGINAL = Path(__file__).resolve().parents[1] / "assets" / "app_icon.png"

    def __init__(self, side: int, *, assistant=False):
        super().__init__()
        self.setObjectName("assistantEmblem" if assistant else "appEmblem")
        self.setAccessibleName("汐序助手" if assistant else "汐序")
        self.setFixedSize(side, side)
        self.logo = QPixmap(str(self.ORIGINAL))
        self.scaled = QPixmap()

    def paintEvent(self, event):
        # 只在首次绘制或跨屏倍率变化后重采样。
        edge = round(self.width() * self.devicePixelRatioF())
        if self.scaled.width() != edge:
            self.scaled = self.logo.scaled(edge, edge, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        with QPainter(self) as painter:
            painter.drawPixmap(self.rect(), self.scaled)

    @classmethod
    def window_icon(cls) -> QIcon:
        return QIcon(str(cls.ORIGINAL.with_name("mark.ico")))
