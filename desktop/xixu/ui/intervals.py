"""同轴绘制请求、占用与备选。读屏文本使用与图形相同的真实记录。"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QWidget

from .kit import Ink


class IntervalView(QWidget):
    def __init__(self, plan):
        super().__init__()
        self.setFixedHeight(116)
        self.rows = (
            ("原定", (plan.requested,), Ink.theme.fire),
            ("已占", plan.conflicts, Ink.theme.cool),
            ("建议", (plan.event,), Ink.theme.accent),
        )
        all_events = (plan.requested, plan.event, *plan.conflicts)
        self.lo = min(self.minute(e.begin) for e in all_events)
        self.hi = max(self.minute(e.end) for e in all_events)
        self.setAccessibleName(
            "；".join(f"{s} " + "、".join(e.slot for e in rows) for s, rows, _ in self.rows)
        )

    @staticmethod
    def minute(t):
        return t.hour * 60 + t.minute

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left, width = 45, max(40, self.width() - 52)
        span_total = max(1, self.hi - self.lo)
        unit = width / span_total
        p.setFont(Ink.font(12, True))
        for i, (caption, rows, color) in enumerate(self.rows):
            y = 6 + i * 28
            p.setPen(QColor(Ink.SUB))
            p.drawText(0, y, 42, 20, Qt.AlignLeft | Qt.AlignVCenter, caption)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#DCE2EE"))
            p.drawRoundedRect(QRectF(left, y, width, 20), 5, 5)
            for item in rows:
                begin = left + (self.minute(item.begin) - self.lo) * unit
                span = max(2, item.minutes * unit)
                bar = QRectF(begin, y, span, 20)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(color))
                p.drawRoundedRect(bar, 4, 4)
                text = f"{item.minutes} 分钟"
                if span > p.fontMetrics().horizontalAdvance(text) + 9:
                    p.setPen(QColor("white"))
                    p.drawText(bar, Qt.AlignCenter, text)
        p.setPen(QColor(Ink.SUB))
        tick_font = Ink.font(12, True, "Segoe UI")
        p.setFont(tick_font)
        fm = QFontMetricsF(tick_font)
        label_w = max(44.0, fm.horizontalAdvance("23:59") + 6.0)
        lo_text = f"{self.lo // 60:02}:{self.lo % 60:02}"
        hi_text = f"{self.hi // 60:02}:{self.hi % 60:02}"
        ticks = [(self.lo, Qt.AlignLeft, lo_text), (self.hi, Qt.AlignRight, hi_text)]
        mid = self.minute(self.rows[-1][1][0].begin)
        mid_x = left + (mid - self.lo) * unit
        lo_right = left + label_w
        hi_left = left + width - label_w
        # 确保中间刻度文字与左右端点标签保持至少 12px 清晰间距，避免小窗挤压重叠
        if mid_x - label_w / 2 > lo_right + 12 and mid_x + label_w / 2 < hi_left - 12:
            ticks.append((mid, Qt.AlignHCenter, f"{mid // 60:02}:{mid % 60:02}"))
        box_w = int(label_w) + 6
        for n, alignment, text in ticks:
            x = left + (n - self.lo) * unit
            p.drawLine(int(x), 88, int(x), 92)
            dx = 0 if alignment == Qt.AlignLeft else box_w if alignment == Qt.AlignRight else box_w // 2
            p.drawText(int(x) - dx, 93, box_w, 18, alignment | Qt.AlignVCenter, text)
        p.end()
