"""输入区保持稳定，决策结果按感知、判断、候选、回执依次呈现。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLineEdit

from ..domain import Action, Proposal, Receipt
from .brand import Emblem
from .intervals import IntervalView
from .kit import Button, Flow, Ink, Surface, Symbol, Text


class Assistant(Surface):
    ask = Signal(str)
    accept = Signal(object)
    change = Signal(object)
    dismissed = Signal()
    undo = Signal()

    def __init__(self):
        super().__init__(Ink.theme.tint, name="assistant")
        self.setMinimumWidth(330)
        self.setMaximumWidth(520)
        self.plan = None
        self.result = None
        self.message = ""
        self.query = ""
        self.editable_query = True
        self.layout_box = Flow.box(self, (23, 18, 23, 18), 0)
        top = Flow.row(space=5)
        top.addWidget(Emblem(44, assistant=True))
        top.addWidget(Text("汐序助手", 18, Ink.TEXT, True))
        top.addStretch()
        top.addWidget(Symbol("ShieldCheck", Ink.theme.primary, 16))
        top.addWidget(Text("本机处理", 12, Ink.SUB))
        self.layout_box.addLayout(top)
        self.layout_box.addSpacing(16)
        self.layout_box.addWidget(Flow.rule())
        self.area, self.body = Flow.scroll((0, 12, 6, 9), 10)
        self.layout_box.addWidget(self.area, 1)
        self.buttons = Flow.row(space=6)
        self.layout_box.addLayout(self.buttons)
        self.layout_box.addSpacing(12)
        bottom = Surface(Ink.theme.glass, 26, "#FFFFFF")
        row = Flow.row(bottom, (9, 7, 8, 7), 4)
        self.entry = QLineEdit()
        self.entry.setMaxLength(300)
        self.entry.setPlaceholderText("和汐序说点什么…")
        self.entry.setObjectName("prompt")
        self.entry.setAccessibleName("日程指令")
        self.entry.setStyleSheet(
            "border:none; background:transparent; padding:5px 3px;font-size:14px;"
        )
        self.entry.returnPressed.connect(self.submit)
        row.addWidget(self.entry, 1)
        send = Button("", "ArrowUp", "filled", self.submit, 38, 19, "发送指令 · Enter", "send")
        send.setStyleSheet("border-radius:19px;padding:0;")
        row.addWidget(send)
        self.layout_box.addWidget(bottom)
        self.layout_box.addSpacing(9)
        foot = Flow.row(space=4)
        foot.addWidget(Button("示例", "MessageCircle", "text", self.home, 30, 15, name="examples"))
        foot.addStretch()
        foot.addWidget(Button("撤销上次操作", "Undo2", "text", self.undo.emit, 30, 15, name="undo"))
        self.layout_box.addLayout(foot)
        self.home()

    def _clear(self):
        self.plan = None
        self.result = None
        self.message = ""
        Flow.clear(self.body)
        Flow.clear(self.buttons)
        self.area.verticalScrollBar().setValue(0)

    def home(self):
        self._clear()
        self.dismissed.emit()
        self.body.addStretch(2)
        mark = Surface(Ink.theme.glass, 20, "#FFFFFF", "agentWelcome")
        mark.setFixedSize(64, 64)
        Flow.box(mark).addWidget(
            Symbol("Sparkles", Ink.theme.primary, 29), alignment=Qt.AlignCenter
        )
        self.body.addWidget(mark, alignment=Qt.AlignHCenter)
        self.body.addSpacing(4)
        self.body.addWidget(
            Text("今天想先处理什么？", 24, Ink.theme.night, True, wrap=True).center()
        )
        self.body.addSpacing(10)
        for i, (icon, s) in enumerate(
            (
                ("Clock3", "明天下午两点安排小组讨论"),
                ("ListChecks", "这周还有哪些作业没交？"),
                ("NotebookTabs", "开题材料后来改了吗？"),
            )
        ):
            choice = Button(s, icon, "flat", lambda t=s: self.submit(t), 46, 17, name=f"example{i}")
            self.body.addWidget(choice)
        self.body.addStretch(3)

    def submit(self, text=None):
        value = (text if isinstance(text, str) else self.entry.text()).strip()
        if value:
            self.ask.emit(value)

    def bubble(self, text):
        box = Surface(Ink.theme.active, 15)
        Flow.box(box, (14, 12, 14, 12)).addWidget(
            Text(text, 14, Ink.theme.primary, True, wrap=True)
        )
        self.body.addWidget(box)

    def heading(self, icon, copy, color=None):
        color = color or Ink.theme.primary
        line = Flow.row(space=7)
        line.addWidget(Symbol(icon, color, 17))
        line.addWidget(Text(copy, 13, color, True))
        line.addStretch()
        self.body.addLayout(line)

    def preview(self, text: str, plan: Proposal, editable_query: bool = True):
        self._clear()
        if editable_query and self.entry.text().strip() == text:
            self.entry.clear()
        self.query = text
        self.editable_query = editable_query
        self.plan = plan
        self.bubble(text)
        self.body.addSpacing(5)
        warning = plan.code in (
            "ALTERNATIVE",
            "PRESSURE",
            "BUSY",
            "FULL",
            "INVALID",
            "AMBIGUOUS",
            "SUPERSEDED",
            "BLOCKED",
        )
        if plan.evidence or plan.code == "FREE":
            self.heading("ScanText", "核对记录" if plan.writable else "只读", warning and Ink.RUST)
            for f in plan.evidence:
                self.body.addWidget(Text(f, 14, Ink.SUB, wrap=True))
            self.body.addSpacing(3)
            self.body.addWidget(Flow.rule())
            self.body.addSpacing(4)
        self.body.addWidget(Text(plan.title, 20, Ink.TEXT, True, wrap=True))
        self.body.addWidget(Text(plan.reason, 14, Ink.SUB, wrap=True))
        if plan.writable:
            self.body.addSpacing(3)
            # 先展示目标变更卡再展示时间轴，保证紧凑窗口下无需滚动也能看清具体改动后再确认
            self._diff(plan)
            if plan.conflicts and plan.requested:
                self.body.addWidget(IntervalView(plan))
            self.buttons.addWidget(Button("放弃", "", "plain", self.discard, 39, name="dismiss"))
            self.buttons.addStretch()
            if plan.action in (Action.INSERT, Action.UPDATE) and plan.code not in (
                "COMPLETE",
                "MANUAL_TOGGLE",
            ):
                self.buttons.addWidget(
                    Button(
                        "",
                        "Pencil",
                        "outline",
                        lambda: self.change.emit(plan),
                        39,
                        16,
                        "修改候选",
                        "editPlan",
                    )
                )
            label = {
                Action.INSERT: "确认加入",
                Action.UPDATE: "确认修改",
                Action.REMOVE: "确认取消",
                Action.RESTORE: "确认撤销",
            }[plan.action]
            self.confirm = Button(
                label, "Check", "filled", lambda: self.accept.emit(plan), 40, 16, name="confirm"
            )
            self.buttons.addWidget(self.confirm)
        elif text and editable_query:
            self.buttons.addWidget(
                Button(
                    "重新编辑", "Pencil", "text", lambda: self.refill(text), 35, 16, name="refill"
                )
            )
            self.buttons.addStretch()
        self.body.addStretch()
        QTimer.singleShot(0, self.area, lambda: self.area.verticalScrollBar().setValue(0))

    def _diff(self, plan):
        box = Surface(Ink.theme.glass, 16, "#FFFFFF", "changeCard")
        layout = Flow.box(box, (15, 12, 15, 13), 5)
        target = plan.event or plan.before
        layout.addWidget(Text(target.title, 16, Ink.theme.primary, True, wrap=True))
        if plan.before and (not plan.event or plan.before.begin != plan.event.begin):
            layout.addWidget(Text("原定   " + plan.before.when, 13, Ink.RUST, wrap=True))
        if plan.event:
            layout.addWidget(
                Text(f"{target.begin.year}年{target.when}", 15, Ink.TEXT, True, wrap=True)
            )
            if target.place:
                layout.addWidget(Text(target.place, 13, Ink.SUB, wrap=True))
            if plan.before and target.done != plan.before.done:
                layout.addWidget(Text("已完成" if target.done else "待办", 14, Ink.theme.primary))
        if not plan.event:
            layout.addWidget(Text("将从日程中移除", 14, Ink.RUST, wrap=True))
        self.body.addWidget(box)

    def refill(self, text):
        self.entry.setText(text)
        self.entry.setFocus()
        self.entry.selectAll()

    def discard(self):
        self._clear()
        self.dismissed.emit()
        self.heading("ShieldCheck", "已放弃候选")
        self.body.addWidget(Text("日程保持原状。", 18, Ink.TEXT, True))
        self.body.addStretch()

    def receipt(self, plan: Proposal, r: Receipt, state, recent):
        self._clear()
        self.bubble(self.query)
        self.body.addSpacing(10)
        self.result = (plan, r, state, recent)
        self.heading("CircleCheck", "没有重复写入" if r.repeated else "已保存到本机")
        label = {
            Action.INSERT: "已加入日程",
            Action.UPDATE: "已更新日程",
            Action.REMOVE: "已取消安排",
            Action.RESTORE: "已撤销上次操作",
        }[plan.action]
        self.body.addWidget(Text(label, 21, Ink.TEXT, True, wrap=True))
        item = plan.event or plan.before
        self.body.addWidget(Text(f"{item.title}\n{item.when}", 15, Ink.SUB, wrap=True))
        self.body.addWidget(Flow.rule())
        actual = next((e for e in state.events if e.uid == item.uid), None)
        if (
            actual == plan.event
            and recent
            and recent[0].token == plan.token
            and recent[0].after == actual
        ):
            self.heading("CheckCheck", "已回读核对")
            self.body.addWidget(
                Text(f"日程与变更记录一致   ·   本机版本 {r.version}", 14, Ink.SUB, wrap=True)
            )
        else:
            self.body.addWidget(Text("日程随后又有变更，请核对当前记录。", 14, Ink.RUST, wrap=True))
        if actual and not actual.done:
            pending = [
                e
                for e in state.on(item.begin.date())
                if e.uid != item.uid and not e.done and e.begin >= item.end
            ]
            if pending:
                next_item = pending[0]
                gap = int((next_item.begin - item.end).total_seconds() // 60)
                self.body.addSpacing(8)
                self.heading("Clock3", "接下来")
                self.body.addWidget(
                    Text(f"{next_item.slot}   {next_item.title}", 15, Ink.TEXT, True, wrap=True)
                )
                self.body.addWidget(Text(f"两项之间相隔 {gap} 分钟。", 14, Ink.SUB, wrap=True))
        self.body.addStretch()
        self.buttons.addWidget(Button("继续安排", "Plus", "text", self.home, 36))
        self.buttons.addStretch()

    def error(self, text, retry_query: bool = True):
        self._clear()
        self.message = text
        self.editable_query = retry_query
        self.heading("CircleAlert", "未写入", Ink.RUST)
        self.body.addWidget(Text(text, 16, Ink.TEXT, True, wrap=True))
        if self.query and retry_query:
            self.body.addWidget(
                Button(
                    "重新核对",
                    "RefreshCw",
                    "outline",
                    lambda: self.refill(self.query),
                    name="retryQuery",
                )
            )
        self.body.addStretch()
