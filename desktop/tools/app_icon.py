"""以鸿蒙发布包中的原始 PNG 为源，构建含透明通道的多分辨率 ICO。"""

import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage

from xixu.ui.brand import Emblem


class AppIcon:
    SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    PATH = Emblem.ORIGINAL.with_name("mark.ico")

    @staticmethod
    def render(source: QImage, size: int) -> bytes:
        image = source.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        buffer = QBuffer()
        if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer, "PNG"):
            raise OSError(f"无法编码 {size} px 图标")
        return bytes(buffer.data())

    @classmethod
    def compile(cls) -> bytes:
        image = QImage(str(Emblem.ORIGINAL))
        if image.width() != image.height() or image.width() < max(cls.SIZES):
            raise ValueError("缺少完整的正方形图标原件")
        header = bytearray(struct.pack("<HHH", 0, 1, len(cls.SIZES)))
        data = bytearray()
        start = len(header) + 16 * len(cls.SIZES)
        for size in cls.SIZES:
            png = cls.render(image, size)
            n = size % 256
            header.extend(struct.pack("<4B2H2I", n, n, 0, 0, 1, 32, len(png), start + len(data)))
            data.extend(png)
        return bytes(header + data)


if __name__ == "__main__":
    app = QGuiApplication([])
    AppIcon.PATH.write_bytes(AppIcon.compile())
