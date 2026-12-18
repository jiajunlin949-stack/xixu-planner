"""协调视图与业务端口。仅预览按钮或明示保存可以执行写操作。"""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import QFileDialog, QMainWindow, QMenu, QMessageBox, QStackedWidget, QWidget

from ..agent.engine import PlannerAgent
from ..bridge import BackupExchange
from ..domain import Action, Clock, Event, Problem, Proposal
from ..policy import CalendarPolicy
from ..ports import WorkspacePort
from .agenda import Agenda
from .assistant import Assistant
from .brand import Emblem
from .dialogs import ChooseDay, EditEvent, InspectBatch, ReadNote, WriteNote
from .kit import Button, Flow, Ink, Surface, Text
from .library import Data, History, Notes
from .theme import Themes


class Sidebar(Surface):
    switched = Signal(int)
    space = Signal()
    appearance = Signal(object)
    MENU = (
        ("日程", "CalendarDays"),
        ("通知原文", "NotebookTabs"),
        ("变更记录", "History"),
        ("资料交换", "Database"),
    )

    def __init__(self, demo: bool):
        super().__init__(Ink.theme.sky, name="sidebar")
        self.demo = demo
        self.setFixedWidth(178)
        self.box = Flow.box(self, (13, 26, 13, 17))
        brand = Flow.row(margin=(0, 0, 0, 0), space=4)
        self.mark = Emblem(54)
        brand.addWidget(self.mark)
        self.name = Text("汐序", 23, Ink.TEXT, True)
        brand.addWidget(self.name)
        brand.addStretch()
        self.box.addLayout(brand)
        self.box.addSpacing(30)
        self.nav = Flow.box(space=8)
        self.box.addLayout(self.nav)
        self.box.addStretch()
        self.palette_box = Flow.box()
        self.box.addLayout(self.palette_box)
        self.box.addSpacing(18)
        self.bottom = Flow.box(space=7)
        self.box.addLayout(self.bottom)
        self.selected = 0
        self.narrow = False
        self.select(0)
        self.build_space()

    @staticmethod
    def sample(palette):
        pix = QPixmap(96, 64)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for x, c in ((0, palette.primary), (34, palette.active)):
            p.setBrush(QColor(c))
            p.drawEllipse(x, 2, 59, 59)
        p.end()
        pix.setDevicePixelRatio(3)
        return QIcon(pix)

    def select_appearance(self):
        menu = QMenu(self)
        for palette in Themes.ALL:
            action = menu.addAction(self.sample(palette), palette.label)
            action.setData(palette.key)
        chosen = menu.exec(self.picker.mapToGlobal(QPoint(0, -menu.sizeHint().height())))
        if chosen:
            self.appearance.emit(Themes.find(chosen.data()))
        menu.deleteLater()

    def build_space(self):
        Flow.clear(self.palette_box)
        self.picker = Button(
            "" if self.narrow else "  " + Ink.theme.label,
            "",
            "nav",
            self.select_appearance,
            37,
            tip="切换外观",
            name="theme",
        )
        self.picker.setIcon(self.sample(Ink.theme))
        self.picker.setStyleSheet("font-size:13px;text-align:center;padding:0;")
        self.palette_box.addWidget(self.picker)
        Flow.clear(self.bottom)
        if not self.narrow:
            self.bottom.addWidget(
                Text("演示空间" if self.demo else "个人空间", 15, Ink.TEXT, True).center()
            )
            self.bottom.addWidget(
                Text("模拟日期  12 月 14 日" if self.demo else "仅保存在本机", 12, Ink.SUB).center()
            )
        title = "进入个人空间" if self.demo else "试用演示空间"
        btn = Button(
            "" if self.narrow else title,
            "ArrowLeftRight",
            "nav",
            self.space.emit,
            39,
            16,
            tip=title,
            name="switchSpace",
        )
        btn.setStyleSheet(
            "background:rgba(255,255,255,0.56); border:1px solid white; border-radius:17px; text-align:center;padding:0;font-size:13px;"
        )
        self.bottom.addWidget(btn)

    def fit(self, compact):
        if self.narrow != compact:
            self.narrow = compact
            self.setFixedWidth(80 if compact else 178)
            self.name.setVisible(not compact)
            self.select(self.selected)
            self.build_space()

    def select(self, i):
        self.selected = i
        Flow.clear(self.nav)
        for j, (caption, icon) in enumerate(self.MENU):
            btn = Button(
                "" if self.narrow else caption,
                icon,
                "selected" if i == j else "nav",
                lambda k=j: self.switched.emit(k),
                45,
                20,
                caption,
                f"nav{j}",
            )
            if self.narrow:
                btn.setStyleSheet("text-align:center;padding:0;")
            self.nav.addWidget(
                btn, alignment=Qt.AlignHCenter if self.narrow else Qt.AlignmentFlag(0)
            )


class Workbench(QMainWindow):
    appearance = Signal(object)

    def __init__(self, store: WorkspacePort, clock: Clock, demo=False, switch=None):
        super().__init__()
        self.store = store
        self.clock = clock
        self.demo = demo
        self.switch = switch
        self.agent = PlannerAgent(store, clock)
        self.exchange = BackupExchange()
        self.current = self.clock.now().date()
        self.setWindowIcon(Emblem.window_icon())
        self.setWindowTitle("汐序 · 日程工作台" + ("   |   演示空间" if demo else ""))
        self.setMinimumSize(940, 598)
        root = QWidget()
        self.setCentralWidget(root)
        base = Flow.row(root)
        self.sidebar = Sidebar(demo)
        self.pages = QStackedWidget()
        self.agenda = Agenda()
        self.notes = Notes()
        self.history = History()
        self.data = Data()
        for widget in (self.agenda, self.notes, self.history, self.data):
            self.pages.addWidget(widget)
        self.assistant = Assistant()
        base.addWidget(self.sidebar)
        base.addWidget(self.pages, 62)
        base.addWidget(Flow.rule(True))
        base.addWidget(self.assistant, 38)
        self.bind()
        self.refresh()
        self.resize(1330, 815)
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.midnight)
        self.clock_timer.start(30000)
        self.today = self.current

    def resume(self, old):
        """换肤保留草稿、日程与通知检索、单轮上下文及尚未确认的原提案，不重复调用智能体。"""
        self.current = old.current
        self.agenda.search.setText(old.agenda.search.text())
        self.notes.search.setText(old.notes.search.text())
        self.agent._memory = old.agent.memory
        self.navigate(old.pages.currentIndex())
        before = old.assistant
        panel = self.assistant
        if before.plan:
            panel.preview(before.query, before.plan, before.editable_query)
        elif before.result:
            panel.query = before.query
            panel.editable_query = before.editable_query
            panel.receipt(*before.result)
        elif before.message:
            panel.query = before.query
            panel.error(before.message, before.editable_query)
        panel.entry.setText(before.entry.text())
        panel.entry.setCursorPosition(before.entry.cursorPosition())
        self.sidebar.fit(old.width() < 1120)
        scrollers = (
            self.agenda.scroller,
            self.notes.area,
            self.history.area,
            self.data.area,
            panel.area,
        )
        prior = (old.agenda.scroller, old.notes.area, old.history.area, old.data.area, before.area)
        for widget, source in zip(scrollers, prior, strict=True):
            y = source.verticalScrollBar().value()
            QTimer.singleShot(
                0, widget, lambda w=widget, value=y: w.verticalScrollBar().setValue(value)
            )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "sidebar"):
            self.sidebar.fit(e.size().width() < 1120)

    def bind(self):
        self.sidebar.switched.connect(self.navigate)
        self.sidebar.appearance.connect(self.appearance)
        self.sidebar.space.connect(self.switch_space)
        self.agenda.selectDay.connect(self.select_day)
        self.agenda.jump.connect(self.jump)
        self.agenda.toggle.connect(self.toggle)
        self.agenda.edit.connect(self.edit)
        self.agenda.create.connect(self.edit)
        self.notes.add.connect(self.add_note)
        self.notes.extract.connect(self.extract)
        self.notes.inspect.connect(self.inspect)
        self.notes.deleteNote.connect(self.delete_note)
        self.history.undo.connect(self.undo)
        self.data.load.connect(self.load)
        self.data.export.connect(self.export)
        self.data.backup.connect(self.backup)
        self.assistant.ask.connect(self.ask)
        self.assistant.accept.connect(self.accept)
        self.assistant.change.connect(self.revise)
        self.assistant.dismissed.connect(self.agent.reset_context)
        self.assistant.undo.connect(self.undo)
        self.keys = []
        for key, handler in [
            ("Ctrl+N", self.edit),
            ("Ctrl+K", self.assistant.entry.setFocus),
            ("Ctrl+Z", self.undo),
            ("Alt+Left", lambda: self.agenda.shift(-1)),
            ("Alt+Right", lambda: self.agenda.shift(1)),
            ("Ctrl+T", lambda: self.select_day(self.clock.now().date())),
        ]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(handler)
            self.keys.append(shortcut)

    def midnight(self):
        actual = self.clock.now().date()
        if actual != self.today:
            if self.current == self.today:
                self.current = actual
            self.today = actual
            self.refresh()

    def switch_space(self):
        if not self.switch:
            return
        pending = self.assistant.entry.text().strip() or (
            self.assistant.plan and self.assistant.plan.writable
        )
        if pending and (
            QMessageBox.question(self, "切换空间", "未确认的候选和草稿不会带入另一空间。继续切换？")
            != QMessageBox.Yes
        ):
            return
        self.switch(not self.demo)

    def refresh(self, fresh=""):
        self.state = self.store.snapshot()
        i = self.pages.currentIndex()
        if i == 0:
            marked = self.agenda.display(self.state, self.current, self.clock.now().date(), fresh)
            if marked:
                QTimer.singleShot(
                    0, marked, lambda: self.agenda.scroller.ensureWidgetVisible(marked)
                )
            else:
                self.agenda.scroller.verticalScrollBar().setValue(0)
        elif i == 1:
            self.notes.display(self.state, self.store.search_notes)
        elif i == 2:
            self.history.display(self.store.changes())
        else:
            self.data.display(self.state)

    def navigate(self, i, fresh=""):
        if self.pages.currentIndex() != i:
            self.sidebar.select(i)
            self.pages.setCurrentIndex(i)
        self.refresh(fresh)

    def select_day(self, d):
        self.current = d
        self.navigate(0)

    def jump(self):
        dialog = ChooseDay(self, self.current)
        if dialog.exec():
            self.select_day(dialog.calendar.selectedDate().toPython())

    def reveal(self, text, plan, editable_query: bool = True):
        if plan.focus:
            self.select_day(plan.focus)
        self.assistant.preview(text, plan, editable_query)

    def ask(self, text):
        try:
            self.reveal(text, self.agent.advise(text), True)
        except Problem as exc:
            self.assistant.query = text
            self.assistant.error(str(exc), True)

    def undo(self):
        self.ask("撤销上次操作")

    def accept(self, plan):
        try:
            if plan is not self.assistant.plan:
                return
            receipt = self.agent.confirm(plan)
            self.current = plan.focus or self.current
            self.navigate(0, plan.event.uid if plan.event else "")
            self.assistant.receipt(plan, receipt, self.state, self.store.changes(1))
        except Problem as exc:
            self.assistant.error(str(exc), self.assistant.editable_query)
            self.refresh()

    def revise(self, plan):
        dialog = EditEvent(self, self.current, plan.event, True)
        if dialog.exec():
            try:
                if plan.code.startswith("MANUAL"):
                    self.manual(dialog.value, plan.before, plan.version)
                else:
                    self.reveal(
                        self.assistant.query,
                        self.agent.revise(plan, dialog.value),
                        self.assistant.editable_query,
                    )
            except Problem as exc:
                self.assistant.error(str(exc), self.assistant.editable_query)

    def edit(self, old=None):
        self.state = self.store.snapshot()
        state = self.state
        dialog = EditEvent(self, self.current, old, source=state.note(old.source) if old else None)
        if dialog.exec():
            self.manual(dialog.value, old, state.version)

    def toggle(self, event: Event):
        self.state = self.store.snapshot()
        self.manual(replace(event, done=not event.done), event, self.state.version)

    def manual(self, event, before, version):
        if event:
            try:
                CalendarPolicy(self.state.events).validate(event)
            except Problem as exc:
                self.assistant.error(str(exc), False)
                return
        action = Action.REMOVE if not event else Action.INSERT if not before else Action.UPDATE
        item = event or before
        label = action.value + "事项"
        facts = []
        if event:
            facts.extend(
                f"{e.begin:%H:%M}  {e.title}截止"
                for e in CalendarPolicy(self.state.events).deadlines(event)
            )
        only_toggle = bool(
            before
            and event
            and before.done != event.done
            and before.title == event.title
            and before.begin == event.begin
            and before.minutes == event.minutes
            and before.kind == event.kind
            and before.place == event.place
        )
        if before and event and before.done != event.done:
            label = "标记为已完成" if event.done else "恢复为待办"
        if before and event and before.title != event.title:
            facts.append(f"原名称 · {before.title}")
        if before and event and before.place != event.place:
            facts.append("原地点 · " + (before.place or "未填"))
        plan = Proposal(
            "MANUAL_TOGGLE" if only_toggle else "MANUAL_" + action.name,
            "核对" + label,
            "确认后才会保存。",
            tuple(facts),
            version,
            event,
            before,
            action,
            item.begin.date(),
        )
        self.reveal("手动" + label, plan, editable_query=False)

    def add_note(self):
        dialog = WriteNote(self, self.clock.now())
        if dialog.exec():
            try:
                self.state = self.store.snapshot()
                self.store.save_note(dialog.value, self.state.version)
                self.notes.search.clear()
                self.refresh()
                self.notes.area.verticalScrollBar().setValue(0)
            except Problem as exc:
                self.assistant.error(str(exc), False)

    def delete_note(self, note):
        if (
            QMessageBox.question(
                self,
                "删除原文",
                f"确认删除原文《{note.title}》？仅在没有任何日程引用此原文时允许删除，且不会级联删除日程。",
            )
            != QMessageBox.Yes
        ):
            return
        try:
            self.state = self.store.snapshot()
            self.store.delete_note(note.uid, self.state.version)
            self.refresh()
        except Problem as exc:
            self.assistant.error(str(exc), False)

    def inspect(self, note):
        if ReadNote(self, note).exec():
            self.extract(note)

    def extract(self, note):
        try:
            plan = self.agent.advise(source=note.uid)
            # 旧通知或歧义保留在原文列表，便于直接对照另一版本。
            if not plan.writable:
                plan = replace(plan, focus=None)
            self.reveal("从《" + note.title + "》提取日程", plan, editable_query=False)
        except Problem as exc:
            self.assistant.error(str(exc), False)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择汐序资料", "", "汐序 JSON (*.json)")
        if path:
            try:
                self.state = self.store.snapshot()
                batch = self.exchange.preview(Path(path), self.state)
                if InspectBatch(self, batch).exec():
                    self.store.merge(batch)
                    self.refresh()
                    QMessageBox.information(
                        self,
                        "已导入",
                        f"新增 {len(batch.events)} 项日程、{len(batch.notes)} 条原文。",
                    )
            except (Problem, OSError) as exc:
                QMessageBox.warning(self, "导入未完成", str(exc))

    def export(self):
        self.write_copy(False)

    def backup(self):
        self.write_copy(True)

    def write_copy(self, sqlite):
        suffix = "sqlite3" if sqlite else "json"
        suggested = f"Xixu-{self.clock.now():%Y%m%d-%H%M}.{suffix}"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存新副本（不覆盖已有文件）",
            suggested,
            f"汐序资料 (*.{suffix})",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if not path:
            return
        try:
            if sqlite:
                self.store.backup(Path(path))
            else:
                self.exchange.export(Path(path), self.store.snapshot(), self.clock.now().date())
        except FileExistsError:
            QMessageBox.warning(self, "原文件已保留", "请选择一个新的文件名。")
        except (Problem, OSError) as exc:
            QMessageBox.warning(self, "保存未完成", str(exc))
        else:
            QMessageBox.information(self, "已保存", "已在所选目录创建新副本。")
