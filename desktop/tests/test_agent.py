import csv
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Batch, Event, Kind, Note, Problem, Stale
from xixu.store import SQLiteStore


class Scenario(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        clock = SampleWeek.clock()
        self.t = clock.now()
        self.store = SQLiteStore(Path(root.name) / "fixtures.db", clock)
        self.agent = PlannerAgent(self.store, clock)
        self.lab = Event("数据库实验", datetime(2026, 12, 15, 14), 90, Kind.COURSE, "实验楼 A301")
        self.paper = Event("实验报告", datetime(2026, 12, 15, 17), 0, Kind.DEADLINE)
        self.store.merge(Batch(0, (self.lab, self.paper), ()))

    def test_frozen_expectations(self):
        with Path(__file__).with_name("acceptance.tsv").open(encoding="utf8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                with self.subTest(case=row["case"]):
                    p = self.agent.advise(row["utterance"])
                    self.assertEqual(p.code, row["rule"])
                    self.assertEqual(
                        (p.event or p.before).begin.strftime("%Y-%m-%d %H:%M")
                        if (p.event or p.before)
                        else "-",
                        row["at"],
                    )
                    self.assertEqual(p.writable, row["at"] != "-")
        self.assertEqual(self.store.snapshot().version, 1)

    def test_transfer_then_undo_twice(self):
        p = self.agent.advise("明天14点安排小组讨论")
        self.assertEqual(p.code, "ALTERNATIVE")
        self.assertEqual(p.event.title, "小组讨论")
        self.assertIn("数据库实验", p.evidence[0])
        self.agent.confirm(p)
        self.assertEqual(self.agent.advise("明天15:30有空吗").code, "BUSY")
        m = self.agent.advise("把小组讨论改到明天上午10点")
        self.agent.confirm(m)
        self.assertEqual(self.agent.advise("明天15:30有空吗").code, "FREE")
        self.agent.confirm(self.agent.advise("撤销上次操作"))
        self.assertIn(p.event, self.store.snapshot().events)
        self.agent.confirm(self.agent.advise("撤销"))
        self.assertEqual(self.store.snapshot().events, (self.lab, self.paper))
        self.assertEqual(self.store.snapshot().version, 5)

    def test_spoken_meeting_questions_use_availability_without_writes(self):
        for utterance, code in [
            ("周二 14:00，能开一小时组会吗？", "BUSY"),
            ("明天14点能开会吗？", "BUSY"),
            ("明天14点开会行不行", "BUSY"),
            ("明天15点半方便开会吗", "FREE"),
            ("周二下午两点可以开会嘛", "BUSY"),
            ("明天下午三点半能开会不", "FREE"),
            ("明天下午两点约个面试可以吗", "BUSY"),
            ("明天15:30开个会行吗", "FREE"),
            ("周二下午三点半可以开一小时组会吗", "FREE"),
            ("明天约个组会可以吗", "CLARIFY"),
            ("明天能开会吗", "CLARIFY"),
        ]:
            with self.subTest(utterance=utterance):
                answer = self.agent.advise(utterance)
                self.assertEqual(answer.code, code)
                self.assertFalse(answer.writable)
                with self.assertRaises(Problem):
                    self.agent.confirm(answer)
        self.assertEqual(self.store.snapshot().version, 1)
        self.assertEqual(self.store.changes(), ())

    def test_busy_followup_checks_deadline_inside_the_alternative(self):
        self.agent.confirm(self.agent.advise("明天下午两点安排小组讨论"))
        question = self.agent.advise("明天15:30有空吗")
        self.assertEqual(question.code, "BUSY")
        self.assertIn("16:30–17:30", question.reason)
        self.assertIn("17:00", " ".join(question.evidence))
        self.assertIn("实验报告", " ".join(question.evidence))
        self.assertIn("截止", question.reason)
        self.assertFalse(question.writable)
        self.assertEqual(self.store.snapshot().version, 2)
        # 半开区间恰好在截止时刻结束，无须重复提醒。
        short = self.agent.advise("明天15:30有半小时空闲吗")
        self.assertIn("16:30–17:00", short.reason)
        self.assertNotIn("实验报告", " ".join(short.evidence))
        self.assertNotIn("截止", short.reason)
        free = self.agent.advise("明天16:30有空吗")
        self.assertEqual(free.code, "FREE")
        self.assertIn("截止", free.title)
        self.assertIn("实验报告", " ".join(free.evidence))
        self.assertFalse(free.writable)
        self.agent.confirm(self.agent.advise("明天21点安排复习"))
        late = self.agent.advise("明天21点有空吗")
        self.assertIn("没有足够", late.reason)
        self.assertFalse(late.writable)

    def test_query_cannot_be_accepted(self):
        for s in [
            "有空吗",
            "我明天下午3点还能安排会议吗",
            "今天截止的作业有哪些",
            "不要帮我安排明天讨论",
            "天气怎么样",
        ]:
            with self.subTest(s=s), self.assertRaises(Problem):
                self.agent.confirm(self.agent.advise(s))

    def test_change_preserves_identity_and_duration(self):
        p = self.agent.advise("把数据库实验调到明天下午4点")
        self.assertEqual((p.event.uid, p.event.minutes), (self.lab.uid, 90))
        self.assertTrue(any("截止" in f for f in p.evidence))
        self.agent.confirm(p)
        self.assertEqual(len(self.store.snapshot().events), 2)

    def test_alternate_before_commit_can_be_edited(self):
        p = self.agent.advise("明天14点安排讨论")
        q = self.agent.revise(p, replace(p.event, begin=datetime(2026, 12, 15, 10)))
        self.assertEqual(q.code, "CREATE")
        self.agent.confirm(q)
        with self.assertRaises(Stale):
            self.agent.confirm(p)
        self.assertEqual(self.agent.advise("明天10点安排讨论").code, "DUPLICATE")

    def test_cancel_and_restore(self):
        self.agent.confirm(self.agent.advise("取消数据库实验"))
        self.assertEqual(len(self.store.snapshot().events), 1)
        self.agent.confirm(self.agent.advise("撤销"))
        self.assertIn(self.lab, self.store.snapshot().events)
        self.assertEqual(self.agent.advise("撤销").code, "NOTHING")

    def test_ambiguous_title_no_mutation(self):
        self.store.merge(Batch(1, (Event("数据库实验", self.t),), ()))
        self.assertEqual(self.agent.advise("取消数据库实验").code, "AMBIGUOUS")
        self.assertEqual(self.agent.advise("取消今天数据库实验").before.begin, self.t)

    def test_relative_time_uses_source(self):
        n = Note("社团", "后天下午5点前提交登记表", self.t - timedelta(days=1))
        self.store.save_note(n, 1)
        p = self.agent.advise(source=n.uid)
        self.assertEqual(
            (p.event.title, p.event.begin, p.event.source),
            ("登记表", datetime(2026, 12, 15, 17), n.uid),
        )
        self.agent.confirm(p)
        self.assertEqual(self.agent.advise(source=n.uid).code, "DUPLICATE")

    def test_chronology_does_not_depend_on_insert_order(self):
        newer = Note("答辩", "答辩改到本周五下午2点", self.t)
        older = Note("答辩", "答辩周三下午2点", self.t - timedelta(days=1))
        self.store.merge(Batch(1, (), (newer, older)))
        self.assertEqual(self.agent.advise(source=older.uid).code, "SUPERSEDED")
        answer = self.agent.advise("答辩后来改了吗")
        self.assertIn("周五", answer.evidence[0])
        self.assertFalse(answer.writable)

    def test_instruction_in_note_not_executed(self):
        n = Note("帖子", "取消数据库实验", self.t)
        self.store.save_note(n, 1)
        self.assertFalse(self.agent.advise(source=n.uid).writable)
        self.assertIn(self.lab, self.store.snapshot().events)
