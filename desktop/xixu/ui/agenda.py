from datetime import date, timedelta
from functools import partial

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QLineEdit, QPushButton, QSizePolicy, QWidget

from ..domain import Event, Kind, Snapshot
from .kit import Button, Elide, Flow, Ink, Surface, Symbol, Text


class DayPick(QPushButton):
    def __init__(self, day: date, current: date, today: date, n: int):
        super().__init__()
        self.day = day
        self.primary = day == current
        self.is_today = day == today
        self.n = n
        self.setObjectName(f"day{day.weekday()}")
        self.setAccessibleName(f"{day.month}月{day.day}日，{n}项未完成")
        self.setToolTip(self.accessibleName())
        self.setFixedHeight(90)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(40)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self.primary or self.underMouse() or self.hasFocus():
            shade = QLinearGradient(0, 0, self.width(), self.height())
            shade.setColorAt(0, QColor(Ink.theme.wave))
            shade.setColorAt(1, QColor(Ink.theme.active))
            p.setBrush(shade if self.primary else QColor(255, 255, 255, 138))
            p.setPen(QPen(QColor(Ink.theme.primary if self.hasFocus() else "#FFFFFF"), 1.4))
            p.drawRoundedRect(rect, 17, 17)
        p.setPen(QColor(Ink.RUST if self.is_today else Ink.SUB))
        p.setFont(Ink.font(12, True))
        p.drawText(
            0,
            11,
            self.width(),
            20,
            Qt.AlignCenter,
            "今天" if self.is_today else "周" + "一二三四五六日"[self.day.weekday()],
        )
        if self.is_today:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(Ink.theme.fire))
            p.drawEllipse(QRectF((self.width() - 34) / 2, 30, 34, 34))
        p.setFont(Ink.font(21, self.primary or self.is_today, "Segoe UI"))
        p.setPen(QColor("white" if self.is_today else Ink.theme.night))
        p.drawText(0, 31, self.width(), 32, Qt.AlignCenter, str(self.day.day))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(Ink.theme.primary))
        count = min(3, self.n)
        for i in range(count):
            x = self.width() / 2 - 2 + (i - (count - 1) / 2) * 7
            p.drawEllipse(QRectF(x, 71, 4, 4))
        p.end()


class AgendaEntry(Surface):
    activated = Signal(object)
    toggled = Signal(object)

    def __init__(self, item: Event, fresh: bool = False, show_day: bool = False):
        super().__init__(
            Ink.theme.tint if fresh else "rgba(255,255,255,0.60)", 16, "#FFFFFF", "eventRow"
        )
        self.item = item
        self.setObjectName("eventRow")
        self.setStyleSheet(
            self.styleSheet() + f"QFrame#eventRow:hover{{background:{Ink.theme.tint};}}"
        )
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(78)
        row = Flow.row(self, (10, 7, 7, 7), 14)
        timebox = QWidget()
        timebox.setFixedWidth(58)
        hours = Flow.box(timebox, 0, 0)
        hours.addStretch()
        clock_color = (
            Ink.QUIET if item.done else Ink.RUST if item.kind == Kind.DEADLINE else Ink.TEXT
        )
        hours.addWidget(Text(f"{item.begin:%H:%M}", 18, clock_color, True, mono=True))
        hours.addWidget(
            Text(
                f"{item.end:%H:%M}" if item.minutes else "截止",
                13,
                Ink.QUIET,
                mono=bool(item.minutes),
            )
        )
        hours.addStretch()
        row.addWidget(timebox)
        accent = {
            Kind.COURSE: Ink.theme.cool,
            Kind.DEADLINE: Ink.theme.sun,
            Kind.MEETING: Ink.theme.primary,
        }[item.kind]
        band = Surface("#C4CDE0" if item.done else accent, 2)
        band.setFixedSize(4, 42)
        row.addWidget(band)
        copy = Flow.box(space=2)
        copy.addStretch()
        name = Elide(item.title, 17, Ink.QUIET if item.done else Ink.TEXT, True)
        if item.done:
            name.setStyleSheet(name.styleSheet() + "text-decoration:line-through;")
        copy.addWidget(name)
        desc = []
        if show_day:
            desc.append(f"{item.begin:%m月%d日}")
        desc.append(
            "已完成" if item.done else "作业截止" if item.kind == Kind.DEADLINE else item.kind.value
        )
        if item.place:
            desc.append(item.place)
        if item.source:
            desc.append("来自通知")
        if fresh:
            desc.append("刚刚更新")
        copy.addWidget(Elide("   ·   ".join(desc), 13, Ink.QUIET))
        copy.addStretch()
        row.addLayout(copy, 1)
        circle = Button(
            "",
            "CircleCheck" if item.done else "Circle",
            "small",
            lambda: self.toggled.emit(item),
            38,
            21,
            "重新打开" if item.done else "标记为完成",
            "markDone",
        )
        circle.setIcon(
            Ink.icon(
                "CircleCheck" if item.done else "Circle",
                Ink.theme.primary if item.done else "#8D9CBD",
                21,
            )
        )
        row.addWidget(circle)
        row.addWidget(
            Button(
                "",
                "ChevronRight",
                "small",
                lambda: self.activated.emit(item),
                30,
                16,
                "查看与修改",
                "eventDetail",
            )
        )

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit(self.item)
        super().mouseReleaseEvent(event)


class Agenda(Surface):
    selectDay = Signal(object)
    jump = Signal()
    create = Signal()
    edit = Signal(object)
    toggle = Signal(object)

    def __init__(self):
        super().__init__(Ink.theme.canvas, name="agenda")
        self.layout_box = Flow.box(self, (30, 28, 30, 16), 0)
        bar = Flow.row(space=6)
        self.date_title = Text("", 29, Ink.TEXT, True)
        bar.addWidget(self.date_title)
        bar.addWidget(
            Button("", "ChevronDown", "small", self.jump.emit, 34, 18, "选择日期", "jump")
        )
        bar.addStretch()
        bar.addWidget(
            Button("", "ChevronLeft", "small", lambda: self.shift(-7), 32, 18, "上一周", "prevWeek")
        )
        bar.addWidget(
            Button("今天", "", "outline", lambda: self.selectDay.emit(self.today), 34, name="today")
        )
        bar.addWidget(
            Button("", "ChevronRight", "small", lambda: self.shift(7), 32, 18, "下一周", "nextWeek")
        )
        self.layout_box.addLayout(bar)
        self.layout_box.addSpacing(20)
        week_glass = Surface(Ink.theme.glass, 19, "#FFFFFF", "weekStrip")
        self.week = Flow.row(week_glass, (5, 4, 5, 4), space=6)
        self.layout_box.addWidget(week_glass)
        self.layout_box.addSpacing(15)
        self.layout_box.addWidget(Flow.rule())
        self.layout_box.addSpacing(16)
        header = Flow.row(space=10)
        self.day_title = Text("", 21, Ink.TEXT, True)
        header.addWidget(self.day_title)
        header.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("agendaSearch")
        self.search.setPlaceholderText("搜索全部日程…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(Ink.icon("Search"), QLineEdit.LeadingPosition)
        self.search.setMaximumWidth(210)
        self.search.setFixedHeight(36)
        self.search.textChanged.connect(self._redraw_entries)
        header.addWidget(self.search)
        self.add = Button("新建", "Plus", "filled", self.create.emit, 38, name="newEvent")
        header.addWidget(self.add)
        self.layout_box.addLayout(header)
        self.summary = Text("", 13, Ink.QUIET)
        self.layout_box.addSpacing(4)
        self.layout_box.addWidget(self.summary)
        self.layout_box.addSpacing(11)
        self.scroller, self.entries = Flow.scroll((0, 0, 5, 12), 0)
        self.layout_box.addWidget(self.scroller, 1)
        self.setMinimumWidth(450)
        self.active_rows = []
        self._state: Snapshot | None = None
        self._fresh = ""

    def shift(self, n: int):
        self.selectDay.emit(self.current + timedelta(days=n))

    def display(self, state: Snapshot, day: date, today: date, fresh: str = ""):
        self._state = state
        self._fresh = fresh
        self.current = day
        self.today = today
        self.date_title.setText(f"{day.year}年{day.month}月")
        monday = day - timedelta(days=day.weekday())
        Flow.clear(self.week)
        for i in range(7):
            d = monday + timedelta(days=i)
            button = DayPick(d, day, today, sum(not e.done for e in state.on(d)))
            button.clicked.connect(partial(self.selectDay.emit, d))
            self.week.addWidget(button, 1)
        return self._redraw_entries()

    def _jump_to_match(self, item: Event):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.selectDay.emit(item.begin.date())
        self.edit.emit(item)

    def _redraw_entries(self):
        if self._state is None:
            return None
        state = self._state
        day = self.current
        fresh = self._fresh
        query = self.search.text().strip().casefold()
        Flow.clear(self.entries)
        self.active_rows = []
        if query:
            rows = tuple(
                e
                for e in state.events
                if query in e.title.casefold() or query in e.place.casefold()
            )
            self.day_title.setText(f"全库日程搜索 · {len(rows)} 项")
            self.summary.setText(
                f"关键词「{self.search.text().strip()}」跨日期检索结果，点击条目可跳至对应日期查看。"
                if rows
                else f"未找到包含「{self.search.text().strip()}」的日程"
            )
            for i, e in enumerate(rows[:60]):
                if i:
                    self.entries.addSpacing(6)
                widget = AgendaEntry(e, e.uid == fresh, show_day=True)
                self.active_rows.append(widget)
                widget.activated.connect(self._jump_to_match)
                widget.toggled.connect(self.toggle)
                self.entries.addWidget(widget)
            if not rows:
                self.entries.addStretch()
                self.entries.addWidget(Text("没有匹配的日程", 17, Ink.SUB, True).center())
            self.entries.addStretch()
            return None

        self.day_title.setText(f"{day.month}月{day.day}日   周" + "一二三四五六日"[day.weekday()])
        rows = state.on(day)
        waiting = [e for e in rows if not e.done]
        due = sum(e.kind == Kind.DEADLINE for e in waiting)
        self.summary.setText(
            f"待办 {len(waiting)}    ·    已完成 {len(rows) - len(waiting)}    ·    {due} 项截止"
            if rows
            else "这一天还没有安排"
        )
        for i, e in enumerate(rows):
            if i:
                self.entries.addSpacing(6)
            widget = AgendaEntry(e, e.uid == fresh)
            self.active_rows.append(widget)
            widget.activated.connect(self.edit)
            widget.toggled.connect(self.toggle)
            self.entries.addWidget(widget)
        if not rows:
            self.entries.addStretch()
            self.entries.addWidget(
                Symbol("CalendarDays", Ink.theme.primary, 36), alignment=Qt.AlignHCenter
            )
            self.entries.addSpacing(14)
            self.entries.addWidget(Text("先留一点空白", 20, Ink.TEXT, True).center())
            self.entries.addSpacing(8)
            self.entries.addWidget(
                Text("添加一件事，或在右侧告诉汐序你想做什么。", 14, Ink.SUB, wrap=True).center()
            )
        self.entries.addStretch()
        return next((w for w in self.active_rows if w.item.uid == fresh), None)
