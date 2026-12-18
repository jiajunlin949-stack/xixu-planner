"""补充验证。只读取打包的源码，在临时目录造数，结束后不保留数据库。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Event, Kind, Note
from xixu.policy import CalendarPolicy
from xixu.store import SQLiteStore


class IndependentChecks:
    def boundaries(self) -> None:
        # A:左对象占用 B:右对象占用 C:左起早于右止 D:右起早于左止
        cases = (
            ("P1", 14, 14, True, False, False),
            ("P2", 14, 14, False, True, False),
            ("P3", 15, 14, False, False, False),
            ("P4", 14, 15, False, False, False),
            ("P5", 14, 14, False, False, True),
        )
        for tag, left, right, done1, done2, want in cases:
            a = Event("甲", datetime(2026, 12, 15, left), 60, done=done1)
            b = Event("乙", datetime(2026, 12, 15, right), 60, done=done2)
            got = a.overlaps(b)
            conditions = (a.occupies, b.occupies, a.begin < b.end, b.begin < a.end)
            print(tag, "".join(str(int(x)) for x in conditions), got)
            if got != want or b.overlaps(a) != want:
                raise AssertionError(tag)

    def first_fit_paths(self) -> None:
        """白盒独立路径 F1–F6（CalendarPolicy.first_fit，环形复杂度 V(G)=6）。"""
        t = SampleWeek.EPOCH
        cases = (
            ("F1", (), Event("截止", t.replace(hour=17), 0, Kind.DEADLINE), "17:00 截止"),
            ("F2", (), Event("空表", t.replace(hour=10), 60), "10:00–11:00"),
            (
                "F3",
                (Event("早会", t.replace(hour=8), 60), Event("已办", t.replace(hour=10), 60, done=True)),
                Event("跳过分支", t.replace(hour=10), 60),
                "10:00–11:00",
            ),
            (
                "F4",
                (Event("实验", t.replace(hour=14), 90),),
                Event("提前终止", t.replace(hour=10), 60),
                "10:00–11:00",
            ),
            (
                "F5",
                (Event("实验", t.replace(hour=14), 90),),
                Event("冲突推进", t.replace(hour=14), 60),
                "15:30–16:30",
            ),
            (
                "F6",
                (Event("晚课", t.replace(hour=20), 120),),
                Event("越界无解", t.replace(hour=20), 60),
                "None",
            ),
        )
        for tag, existing, req, want in cases:
            got = CalendarPolicy(existing).first_fit(req)
            label = got.slot if got else "None"
            print(tag, label)
            if label != want:
                raise AssertionError((tag, label, want))

    def replay(self, db: SQLiteStore) -> None:
        SampleWeek.load(db)
        agent = PlannerAgent(db, SampleWeek.clock())

        def verify(version, size, tuesday, edits):
            view = db.snapshot()
            tue = datetime(2026, 12, 15).date()
            observed = (view.version, len(view.events), len(view.on(tue)), len(db.changes()))
            print(*observed)
            if observed != (version, size, tuesday, edits):
                raise AssertionError(observed)

        verify(1, 11, 4, 0)
        command = agent.advise("明天下午两点安排小组讨论")
        if command.code != "ALTERNATIVE" or command.event.slot != "15:30–16:30":
            raise AssertionError("alternative")
        verify(1, 11, 4, 0)
        agent.confirm(command)
        verify(2, 12, 5, 1)
        busy = agent.advise("明天15:30有空吗")
        if busy.code != "BUSY" or busy.writable:
            raise AssertionError("busy")
        notes = sorted(
            (n for n in db.snapshot().notes if n.title == "开题材料"), key=lambda n: n.posted
        )
        if agent.advise(source=notes[0].uid).code != "SUPERSEDED":
            raise AssertionError("obsolete notice")
        verify(2, 12, 5, 1)
        day = agent.advise(source=notes[1].uid)
        if day.event.begin != datetime(2026, 12, 18, 17) or day.event.source != notes[1].uid:
            raise AssertionError("notice")
        agent.confirm(day)
        verify(3, 13, 5, 2)
        agent.confirm(agent.advise("撤销"))
        verify(4, 12, 5, 3)
        if agent.advise("取消数据库实验").code != "CANCEL":
            raise AssertionError("user")
        note = Note("实验通知", "取消数据库实验", SampleWeek.EPOCH)
        db.save_note(note, 4)
        result = agent.advise(source=note.uid)
        if result.code != "CLARIFY" or result.writable:
            raise AssertionError("untrusted source")
        verify(5, 12, 5, 3)


if __name__ == "__main__":
    check = IndependentChecks()
    check.boundaries()
    check.first_fit_paths()
    with TemporaryDirectory() as root:
        check.replay(SQLiteStore(Path(root) / "probe.sqlite3", SampleWeek.clock()))
    print("OK")
