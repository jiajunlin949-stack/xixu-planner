import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Batch, Event, Kind, Note, Problem, Stale
from xixu.store import SQLiteStore


class BoundaryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clock = SampleWeek.clock()
        self.now = self.clock.now()
        self.store = SQLiteStore(Path(tmp.name) / "x.db", self.clock)
        SampleWeek.load(self.store)
        self.agent = PlannerAgent(self.store, self.clock)

    def test_missing_inputs(self):
        for raw, code in [
            ("取消", "CLARIFY"),
            ("明天上午8点安排", "CLARIFY"),
            ("今日课表", "AGENDA"),
            ("今天的课", "AGENDA"),
            ("查一下未知通知", "MISSING"),
            ("明天上午11点安排半小时游泳", "CREATE"),
            ("明天中午一点安排散步", "CREATE"),
            ("明天凌晨十二点安排复习", "CREATE"),
            ("把数据库实验改到明天", "CLARIFY"),
            ("本周一和本周二安排阅读", "CLARIFY"),
            ("明天8点到9点再到十点安排唱歌", "CLARIFY"),
            ("明天23:59安排听歌", "INVALID"),
            ("明天下午五点半交实验报告", "AMBIGUOUS"),
            ("周五交登记表", "DEADLINE"),
            ("明天下午3点安排" + "长" * 81, "INVALID"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(self.agent.advise(raw).code, code)

    def test_finished_events_do_not_return_as_pending(self):
        p = self.agent.advise("今天还有哪些待办？")
        self.assertEqual(len(p.evidence), 3)
        self.assertFalse(any("还书" in fact for fact in p.evidence))
        self.assertEqual(self.agent.advise("谢谢").code, "HELP")

    def test_unfinished_questions_exclude_completed_items(self):
        for query in ("今天还有什么事情没有做", "今天有哪些事情没做", "今天还没完成什么"):
            with self.subTest(query=query):
                p = self.agent.advise(query)
                self.assertEqual(p.code, "AGENDA")
                self.assertEqual(len(p.evidence), 3)
                self.assertNotIn("还书", " ".join(p.evidence))
                self.assertFalse(p.writable)
        self.assertEqual(len(self.agent.advise("今天的日程").evidence), 4)

    def test_duplicate_at_alternative_is_not_proposed(self):
        occupied = Event("报告会", datetime(2026, 12, 15, 15, 30), 0, Kind.DEADLINE)
        self.store.merge(Batch(1, (occupied,), ()))
        self.assertEqual(self.agent.advise("明天14点安排报告会").code, "DUPLICATE")

    def test_old_preview_edit_fails(self):
        p = self.agent.advise("今天晚上6点安排用餐")
        self.agent.confirm(p)
        with self.assertRaises(Stale):
            self.agent.revise(p, p.event)
        with self.assertRaises(Problem):
            self.agent.revise(p, Event("其他记录", self.now))
        with self.assertRaises(Stale):
            self.agent.advise(source="absent")

    def test_manual_import_can_prevent_undo(self):
        self.agent.confirm(self.agent.advise("取消数据库实验"))
        self.store.merge(Batch(2, (Event("占用", datetime(2026, 12, 15, 14)),), ()))
        self.assertEqual(self.agent.advise("撤销").code, "BLOCKED")
        self.assertEqual(len(self.store.changes()), 1)

    def test_defenses_against_bad_records(self):
        bad = [
            lambda: Note("", "空", self.now),
            lambda: Note("时间", "空", datetime.now(UTC)),
            lambda: Event("", ""),
            lambda: Event("\x00", self.now),
            lambda: Event("错", self.now.replace(second=15)),
            lambda: Event("错", self.now, 5, Kind.DEADLINE),
        ]
        for f in bad:
            with self.assertRaises(Problem):
                f()
        with self.assertRaises(Problem):
            self.store.merge(Batch(1, (), ()))
        first = self.store.snapshot().notes[0]
        with self.assertRaises(Problem):
            self.store.save_note(replace(first, uid="clone"), 1)
        with self.assertRaises(Problem):
            self.store.merge(Batch(1, (Event("数据库实验", datetime(2026, 12, 15, 14)),), ()))

    def test_invalid_transitions(self):
        p = self.agent.advise("把数据库实验改到明天上午十一点")
        with self.assertRaises(Problem):
            self.store.apply(replace(p, event=replace(p.event, uid="forged")))
        with self.assertRaises(Stale):
            self.store.apply(replace(p, before=replace(p.before, title="不存在")))
        q = self.agent.advise("明天11点安排买书")
        with self.assertRaises(Stale):
            self.store.apply(replace(q, event=replace(q.event, uid=p.before.uid)))

    def test_midnight_free_honored_and_conflict_falls_back_to_window(self):
        # 1.3.0 语义演进依据：空闲的合法显式时段不再被强制改写至 08:00，但给出常规窗口提示；
        # 反例：若 00:00 已有占用冲突，系统仍只在 [08:00, 22:00] 推荐窗内寻找备选。
        free = self.agent.advise("明天凌晨十二点安排复习")
        self.assertEqual(free.code, "CREATE")
        self.assertEqual(free.event.slot, "00:00–01:00")
        self.assertTrue(any("08:00–22:00" in line for line in free.evidence))
        self.store.merge(Batch(1, (Event("夜班值守", datetime(2026, 12, 15, 0), 60),), ()))
        conflict = self.agent.advise("明天凌晨十二点安排复习")
        self.assertEqual(conflict.code, "ALTERNATIVE")
        self.assertEqual(conflict.event.slot, "08:00–09:00")

    def test_database_revision_guard(self):
        future = self.store.path.with_name("future.db")
        con = sqlite3.connect(future)
        con.execute("PRAGMA user_version=99")
        con.close()
        with self.assertRaises(Problem):
            SQLiteStore(future, self.clock)
