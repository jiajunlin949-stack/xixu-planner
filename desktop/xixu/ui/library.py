from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLineEdit

from ..domain import Action, Snapshot
from .kit import Button, Elide, Flow, Ink, Surface, Symbol, Text


class Page(Surface):
    def __init__(self, title, subtitle):
        super().__init__(Ink.theme.canvas, name="page")
        self.base = Flow.box(self, (30, 28, 30, 18), 13)
        self.head = Flow.row(space=6)
        self.head.addWidget(Text(title, 28, Ink.TEXT, True))
        self.head.addStretch()
        self.base.addLayout(self.head)
        self.base.addWidget(Text(subtitle, 14, Ink.SUB, wrap=True))
        self.bar = Flow.row()
        self.base.addLayout(self.bar)
        self.area, self.rows = Flow.scroll((0, 4, 5, 10), 14)
        self.base.addWidget(self.area, 1)

    def empty(self, tip):
        self.rows.addStretch()
        self.rows.addWidget(Text(tip, 17, Ink.SUB, True, wrap=True).center())


class Notes(Page):
    add = Signal()
    inspect = Signal(object)
    extract = Signal(object)
    deleteNote = Signal(object)

    def __init__(self):
        super().__init__("通知原文", "按原始时间倒序排列。支持离线词法检索（SQLite FTS5 + BM25）与同题新旧对照。")
        self.head.addWidget(Button("收录", "Plus", "filled", self.add.emit, name="newNote"))
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("搜索主题或原文（离线 FTS5 词法排序）")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(Ink.icon("Search"), QLineEdit.LeadingPosition)
        self.bar.addWidget(self.search)
        self.items = ()
        self._search_fn = None
        self.search.textChanged.connect(self.draw)

    def display(self, state: Snapshot, search_fn=None):
        self.items = state.notes
        if search_fn is not None:
            self._search_fn = search_fn
        self.draw()

    def draw(self):
        Flow.clear(self.rows)
        raw_key = self.search.text().strip()
        key = raw_key.casefold()
        # 与 SafetyRule 统一使用 Note.topic 判定同题最新时间与同时刻冲突
        latest: dict[str, object] = {}
        bodies_at_latest: dict[str, set[str]] = {}
        for note in self.items:
            topic = note.topic
            if topic not in latest or note.posted > latest[topic]:
                latest[topic] = note.posted
                bodies_at_latest[topic] = {note.body.strip()}
            elif note.posted == latest[topic]:
                bodies_at_latest[topic].add(note.body.strip())

        snippets: dict[str, str] = {}
        engine_hint = ""
        if raw_key and self._search_fn is not None:
            hits = self._search_fn(raw_key, 50)
            ordered = tuple(h.note for h in hits)
            snippets = {h.note.uid: h.snippet for h in hits}
            if hits:
                engine_hint = (
                    "离线词法排序 · SQLite FTS5 + BM25"
                    if hits[0].engine == "fts5-bm25"
                    else "离线词法匹配 · 短词/精确回退"
                )
        elif raw_key:
            ordered = tuple(
                n for n in self.items if key in (n.title + " " + n.body).casefold()
            )
        else:
            ordered = self.items

        if engine_hint:
            self.rows.addWidget(Text(f"{engine_hint}  ·  命中 {len(ordered)} 条", 12, Ink.SUB))

        shown = 0
        for note in ordered:
            if shown >= 50:
                self.rows.addWidget(
                    Text("仅展示前 50 条，请用更具体的关键词筛选。", 13, Ink.SUB, wrap=True)
                )
                break
            shown += 1
            card = Surface("rgba(255,255,255,0.76)", 17, "#E1E5F1")
            box = Flow.box(card, (18, 13, 16, 10), 7)
            bar = Flow.row(space=9)
            bar.addWidget(Elide(note.title, 17, Ink.TEXT, True), 1)
            bar.addWidget(Text(f"{note.posted:%m月%d日  %H:%M}", 13, Ink.QUIET))
            box.addLayout(bar)
            preview_body = snippets.get(note.uid) or note.body.replace("\n", "  ")[:95]
            body = Text(preview_body, 14, Ink.SUB, wrap=True)
            box.addWidget(body)
            ops = Flow.row(space=5)
            topic = note.topic
            if latest[topic] > note.posted:
                ops.addWidget(Text("有同题新记录", 12, Ink.RUST, True))
            elif len(bodies_at_latest[topic]) > 1 and note.posted == latest[topic]:
                ops.addWidget(Text("同时刻多版本 · 请对照", 12, Ink.RUST, True))
            ops.addStretch()
            ops.addWidget(
                Button(
                    "",
                    "Trash2",
                    "small",
                    lambda n=note: self.deleteNote.emit(n),
                    30,
                    15,
                    "删除原文（无关联日程时可用）",
                    f"deleteNote{shown}",
                )
            )
            ops.addWidget(Button("原文", "", "plain", lambda n=note: self.inspect.emit(n), 32))
            ops.addWidget(
                Button(
                    "提取日程",
                    "ScanText",
                    "text",
                    lambda n=note: self.extract.emit(n),
                    32,
                    16,
                    name=f"extract{shown}",
                )
            )
            box.addLayout(ops)
            self.rows.addWidget(card)
        if not shown:
            self.empty("未找到匹配内容" if key else "把第一条通知收进来")
        self.rows.addStretch()


class History(Page):
    undo = Signal()

    def __init__(self):
        super().__init__("变更记录", "最近 100 次日程变更。撤销会追加一条记录，并保留原操作。")
        self.head.addWidget(
            Button("撤销上次", "Undo2", "outline", self.undo.emit, name="historyUndo")
        )

    def display(self, changes):
        Flow.clear(self.rows)
        for c in changes:
            box = Flow.box(space=6)
            title = Flow.row(space=8)
            title.addWidget(
                Symbol("RotateCcw" if c.action == Action.RESTORE else "Check", Ink.theme.primary)
            )
            title.addWidget(Elide(f"{c.action.value}  {c.label}", 16, Ink.TEXT, True), 1)
            if c.reverted:
                title.addWidget(Text("已撤销", 13, Ink.RUST))
            title.addWidget(Text(f"{c.recorded:%m-%d %H:%M}", 13, Ink.QUIET))
            box.addLayout(title)
            if c.before:
                box.addWidget(Text("原先    " + self.describe(c.before), 14, Ink.SUB, wrap=True))
            if c.after:
                box.addWidget(
                    Text("现在    " + self.describe(c.after), 14, Ink.theme.primary, wrap=True)
                )
            box.addWidget(
                Text(
                    "操作来源    "
                    + ("手动编辑" if c.decision.startswith("MANUAL") else "智能体 · " + c.decision),
                    12,
                    Ink.QUIET,
                )
            )
            self.rows.addLayout(box)
            self.rows.addWidget(Flow.rule())
        if not changes:
            self.empty("确认第一项变更后，可以在这里查看")
        self.rows.addStretch()

    @staticmethod
    def describe(e):
        return (
            f"{e.begin.year}年{e.when}   {e.title}"
            + (" · 已完成" if e.done else " · 待办")
            + (" · " + e.place if e.place else "")
        )


class Data(Page):
    load = Signal()
    export = Signal()
    backup = Signal()

    def __init__(self):
        super().__init__("资料交换", "通过文件与汐序移动端交换资料。数据只写到你选择的本地目录。")
        self.stats = Text("", 15, Ink.theme.primary, True, wrap=True)
        self.bar.addWidget(self.stats)
        for icon, title, desc, action, signal in [
            (
                "FolderInput",
                "导入汐序资料",
                "预览 JSON 课表、单次事项、文字笔记和碎片。重复、冲突或含附件的项目会列出原因。",
                "选择文件",
                self.load,
            ),
            (
                "FileDown",
                "导出交换副本",
                "只含单次事项和文字原文。课程转为单次任务。手机端的整库恢复会替换数据，请先备份。",
                "导出 JSON",
                self.export,
            ),
            (
                "Database",
                "完整备份",
                "保存当前空间的 SQLite 一致副本，包含来源、日程与变更记录。文件未加密，请妥善保管。",
                "备份本机库",
                self.backup,
            ),
        ]:
            card = Surface("rgba(255,255,255,0.76)", 17, "#E1E5F1")
            box = Flow.box(card, 16, 9)
            head = Flow.row(space=8)
            head.addWidget(Symbol(icon, Ink.theme.primary, 20))
            head.addWidget(Text(title, 17, Ink.TEXT, True))
            head.addStretch()
            head.addWidget(Button(action, "", "outline", signal.emit, 34))
            box.addLayout(head)
            box.addWidget(Text(desc, 14, Ink.SUB, wrap=True))
            self.rows.addWidget(card)
        self.rows.addStretch()

    def display(self, state):
        self.stats.setText(
            f"{len(state.events)} 项日程     {len(state.notes)} 条原文     本机版本 {state.version}"
        )
