from dataclasses import replace
from datetime import date, datetime

from PySide6.QtCore import QDate, QDateTime, Qt, QTime
from PySide6.QtWidgets import (
    QCalendarWidget,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QTimeEdit,
)

from ..domain import Batch, Event, Kind, Note, Problem
from .kit import Button, Flow, Ink, Text


class Sheet(QDialog):
    def __init__(self, parent, title, width=482):
        super().__init__(parent)
        self.setWindowTitle(title + " · 汐序")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setFixedWidth(width)
        self.box = Flow.box(self, 24, 11)
        self.box.addWidget(Text(title, 22, Ink.TEXT, True))
        self.error = Text("", 13, Ink.RUST, wrap=True)
        self.error.hide()

    def actions(self, confirm, callback, remove=None):
        self.box.addWidget(self.error)
        row = Flow.row(space=7)
        if remove:
            row.addWidget(Button("删除", "Trash2", "warn", remove, name="remove"))
        row.addStretch()
        row.addWidget(Button("返回", callback=self.reject))
        save = Button(confirm, "Check", "filled", callback, name="save")
        save.setDefault(True)
        row.addWidget(save)
        self.box.addLayout(row)

    def field(self, caption, widget, layout=None):
        container = Flow.box(space=5)
        container.addWidget(Text(caption, 13, Ink.SUB, True))
        container.addWidget(widget)
        (layout if layout is not None else self.box).addLayout(container)

    def invalid(self, text):
        self.error.setText(text)
        self.error.show()
        self.adjustSize()


class ChooseDay(Sheet):
    def __init__(self, parent, day: date):
        super().__init__(parent, "跳到日期", 400)
        self.calendar = QCalendarWidget()
        self.calendar.setFirstDayOfWeek(Qt.Monday)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.calendar.setSelectedDate(QDate(day))
        self.calendar.activated.connect(self.accept)
        self.box.addWidget(self.calendar)
        self.actions("查看", self.accept)


class EditEvent(Sheet):
    def __init__(
        self, parent, day: date, old: Event | None = None, revise=False, source: Note | None = None
    ):
        super().__init__(parent, "修改候选" if revise else "事项详情" if old else "新增事项")
        self.item = old
        self.value = old
        self.title = QLineEdit(old.title if old else "")
        self.title.setMaxLength(80)
        self.title.setObjectName("title")
        self.title.setPlaceholderText("例如，整理课程笔记")
        self.field("名称", self.title)
        row = Flow.row(space=12)
        self.kind = QComboBox()
        self.kind.addItems([k.value for k in Kind])
        self.kind.setCurrentText(old.kind.value if old else Kind.MEETING.value)
        self.field("类型", self.kind, row)
        self.day = QDateEdit(QDate(old.begin.date() if old else day))
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("yyyy-MM-dd")
        self.field("日期", self.day, row)
        self.box.addLayout(row)
        line = Flow.row(space=12)
        self.time = QTimeEdit(QTime(old.begin.time()) if old else QTime(14, 0))
        self.time.setDisplayFormat("HH:mm")
        self.field("钟点", self.time, line)
        self.duration = QSpinBox()
        self.duration.setRange(1, 840)
        self.duration.setSuffix(" 分钟")
        self.duration.setValue(old.minutes if old and old.minutes else 60)
        self.duration.setEnabled(self.kind.currentText() != Kind.DEADLINE.value)
        self.kind.currentTextChanged.connect(
            lambda s: self.duration.setEnabled(s != Kind.DEADLINE.value)
        )
        self.field("时长（截止点忽略）", self.duration, line)
        self.box.addLayout(line)
        self.place = QLineEdit(old.place if old else "")
        self.place.setMaxLength(100)
        self.field("地点（可选）", self.place)
        if source:
            self.box.addWidget(
                Text(f"原文《{source.title}》  {source.body[:95]}", 13, Ink.SUB, wrap=True)
            )
        self.actions(
            "核对变更" if old else "核对新增",
            self.save,
            self.remove if old and not revise else None,
        )

    def remove(self):
        self.value = None
        self.accept()

    def save(self):
        kind = Kind(self.kind.currentText())
        when = datetime.combine(self.day.date().toPython(), self.time.time().toPython())
        values = dict(
            title=self.title.text().strip(),
            begin=when,
            minutes=0 if kind == Kind.DEADLINE else self.duration.value(),
            kind=kind,
            place=self.place.text().strip(),
        )
        try:
            self.value = replace(self.item, **values) if self.item else Event(**values)
            if self.value == self.item:
                self.invalid("还没有修改内容。")
                return
        except Problem as exc:
            self.invalid(str(exc))
            return
        self.accept()


class WriteNote(Sheet):
    def __init__(self, parent, now: datetime):
        super().__init__(parent, "收录通知", 520)
        self.title = QLineEdit()
        self.title.setObjectName("subject")
        self.title.setPlaceholderText("同一件事请沿用同一标题")
        self.title.setMaxLength(100)
        self.field("主题", self.title)
        self.time = QDateTimeEdit(QDateTime(now))
        self.time.setDisplayFormat("yyyy-MM-dd  HH:mm")
        self.time.setCalendarPopup(True)
        self.field("原始时间（用于理解“明天”和“下周”）", self.time)
        self.body = QPlainTextEdit()
        self.body.setObjectName("body")
        self.body.setMinimumHeight(140)
        self.body.setPlaceholderText("粘贴原文。例如，明天下午 4 点前交策展说明。")
        self.field("原文", self.body)
        self.box.addWidget(
            Text("保留原文。时间或地点有变化时，收录一条同题新通知。", 13, Ink.SUB, wrap=True)
        )
        self.value = None
        self.actions("保存原文", self.save)

    def save(self):
        try:
            self.value = Note(
                self.title.text().strip(),
                self.body.toPlainText().strip(),
                self.time.dateTime().toPython().replace(second=0, microsecond=0),
            )
        except Problem as exc:
            self.invalid(str(exc))
            return
        self.accept()


class ReadNote(Sheet):
    def __init__(self, parent, note: Note):
        super().__init__(parent, "通知原文", 540)
        self.box.addWidget(Text(note.title, 17, Ink.theme.primary, True, wrap=True))
        self.box.addWidget(Text(f"原始时间   {note.posted:%Y-%m-%d %H:%M}", 13, Ink.SUB))
        body = QPlainTextEdit()
        body.setReadOnly(True)
        body.setPlainText(note.body)
        body.setMinimumHeight(220)
        self.box.addWidget(body)
        self.actions("提取日程", self.accept)


class InspectBatch(Sheet):
    def __init__(self, parent, batch: Batch):
        super().__init__(parent, "核对导入内容", 635)
        self.box.addWidget(
            Text(
                f"{len(batch.events)} 项日程  ·  {len(batch.notes)} 条原文  ·  跳过 {len(batch.skipped)} 条",
                16,
                Ink.theme.primary,
                True,
            )
        )
        rows = [f"{e.begin.year}年{e.when}　{e.title}" for e in batch.events]
        rows.extend(f"{n.posted:%Y-%m-%d %H:%M}　{n.title}" for n in batch.notes)
        if batch.skipped:
            rows += ["", "跳过原因", *batch.skipped]
        area = QPlainTextEdit()
        area.setReadOnly(True)
        area.setPlainText("\n".join(rows))
        area.setMinimumHeight(275)
        self.box.addWidget(area)
        self.box.addWidget(
            Text(
                "仅添加上述内容，保留已有记录。批量导入不支持单步撤销，建议先备份个人库。",
                14,
                Ink.SUB,
                wrap=True,
            )
        )
        if batch.events or batch.notes:
            self.actions("确认导入", self.accept)
        else:
            self.box.addWidget(Button("关闭", callback=self.reject))
