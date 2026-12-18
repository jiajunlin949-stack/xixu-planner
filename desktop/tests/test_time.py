import random
import unittest
from datetime import time

from xixu.agent.language import Intent, Interpreter
from xixu.demo import SampleWeek
from xixu.domain import Event, Kind, Problem
from xixu.policy import CalendarPolicy


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.language = Interpreter()
        self.t = SampleWeek.EPOCH

    def test_clock_not_month(self):
        for text in ("今天15:00-16:00看书", "今天15：00—16：00看书", "今天下午三点到四点看书"):
            with self.subTest(text=text):
                q = self.language.parse(text, self.t)
                self.assertEqual((q.start, q.length, q.title), (time(15), 60, "看书"))

    def test_compact_time_range_without_mistaking_a_calendar_date(self):
        for text in (
            "明天14-15点安排组会",
            "明天下午两到三点安排组会",
            "明天下午2~3点安排组会",
            "12月15号14至15时安排组会",
        ):
            with self.subTest(text=text):
                q = self.language.parse(text, self.t)
                self.assertEqual(
                    (q.day.day, q.start, q.length, q.title), (15, time(14), 60, "组会")
                )
        self.assertEqual(self.language.parse("12-15 14点开会", self.t).day.day, 15)
        q = self.language.parse("明天14:30-15点开会", self.t)
        self.assertEqual((q.start, q.length), (time(14, 30), 30))

    def test_iso_date_and_clock(self):
        for date in ("2026-12-15", "2026/12/15", "2026年12月15日", "十二月十五日"):
            q = self.language.parse(date + " 16:30提交报告", self.t)
            self.assertEqual((q.day.day, q.start, q.title), (15, time(16, 30), "报告"))

    def test_no_accidental_deletion(self):
        for s in ["别删除讨论", "不要取消会议", "不取消会议", "不删了", "取消操作"]:
            self.assertEqual(self.language.parse(s, self.t).intent, Intent.STOP)

    def test_speech_forms(self):
        for s, when in [
            ("星期二下午两点一刻安排答辩", time(14, 15)),
            ("明晚七点半安排答辩", time(19, 30)),
            ("明天早上八点钟安排答辩", time(8)),
            ("明日中午十二点安排答辩", time(12)),
        ]:
            q = self.language.parse(s, self.t)
            self.assertEqual((q.start, q.title), (when, "答辩"))

    def test_invalid(self):
        for s in [
            "明天25点看书",
            "明天15:72看书",
            "二月三十日交作业",
            "明天9点到8点学习",
            "明天上午15点安排讨论",
            "明晚十二点交作业",
            "明天晚上12:15交论文",
            "明天早上12点吃午饭",
            "明天凌晨10点开会",
            "明天晚上2点讨论",
            "明天中午8点吃饭",
        ]:
            self.assertTrue(self.language.parse(s, self.t).error, s)

    def test_decimal_versions_chapters_colloquial_and_cross_boundaries(self):
        # 小数时长、复合时长
        q1 = self.language.parse("明天14点开1.5小时组会", self.t)
        self.assertEqual((q1.day.day, q1.start, q1.length, q1.title), (15, time(14), 90, "组会"))
        q2 = self.language.parse("明天10点开1小时30分钟例会", self.t)
        self.assertEqual((q2.start, q2.length), (time(10), 90))
        # 版本号、软件版本、章节号保留原题，不误拆为月日
        q3 = self.language.parse("明天下午2点讨论v1.2发布", self.t)
        self.assertFalse(q3.multiple)
        self.assertIn("v1.2", q3.title)
        q4 = self.language.parse("明天15:30升级Python 3.12环境", self.t)
        self.assertFalse(q4.multiple)
        self.assertIn("Python 3.12", q4.title)
        q5 = self.language.parse("明天15:30复习第2-3章", self.t)
        self.assertFalse(q5.multiple)
        self.assertIn("第2-3章", q5.title)
        # 口语“一点”非钟点与正常“下午一点”区分
        self.assertIsNone(self.language.parse("明天早一点去图书馆", self.t).start)
        self.assertIsNone(self.language.parse("明天买一点水果", self.t).start)
        q6 = self.language.parse("明天上午10点去买一点水果", self.t)
        self.assertEqual(q6.start, time(10))
        self.assertIn("买一点水果", q6.title)
        self.assertEqual(self.language.parse("明天下午一点安排午餐", self.t).start, time(13))
        # 跨午区间
        q7 = self.language.parse("明天上午11点到1点开会", self.t)
        self.assertEqual((q7.start, q7.length), (time(11), 120))
        # 跨年推断 vs 明确过去年份 vs 同年近期过去日期
        q8 = self.language.parse("1月5日下午2点考期末", self.t)
        self.assertEqual((q8.day.year, q8.day.month, q8.day.day, q8.inferred_year), (2027, 1, 5, True))
        q9 = self.language.parse("2026年1月5日下午2点考期末", self.t)
        self.assertEqual((q9.day.year, q9.inferred_year), (2026, False))
        q10 = self.language.parse("12月10日下午2点开会", self.t)
        self.assertEqual((q10.day.year, q10.day.month, q10.day.day, q10.inferred_year), (2026, 12, 10, False))

    def test_unreal_duration(self):
        for length in [-1, 0, 841, False]:
            with self.assertRaises(Problem):
                Event("边界", self.t, length)


class AllocationTests(unittest.TestCase):
    def test_adjacent_boundary(self):
        a = Event("A", SampleWeek.EPOCH)
        self.assertFalse(a.overlaps(Event("B", a.end)))
        self.assertFalse(a.overlaps(Event("C", a.begin, 0, Kind.DEADLINE)))

    def test_exhaustive_oracle_with_fixed_seed(self):
        r = random.Random(42)
        t = SampleWeek.EPOCH
        for _ in range(250):
            busy = [False] * 1440
            others = []
            for i in range(r.randrange(15)):
                start = r.randint(480, 1260)
                n = r.randint(1, 100)
                busy[start : start + n] = [True] * n
                others.append(Event(str(i), t.replace(hour=start // 60, minute=start % 60), n))
            origin = r.randint(420, 1320)
            n = r.randint(1, 90)
            req = Event("请求", t.replace(hour=origin // 60, minute=origin % 60), n)
            found = CalendarPolicy(tuple(others)).first_fit(req)
            expected = next(
                (k for k in range(max(480, origin), 1320 - n + 1) if not any(busy[k : k + n])), None
            )
            self.assertEqual(
                (found.begin.hour * 60 + found.begin.minute) if found else None, expected
            )
            # 同步用逐分钟暴力预言机验证同日提前回退算法 nearest_earlier
            floor = t.replace(hour=8, minute=0)
            earlier = CalendarPolicy(tuple(others)).nearest_earlier(req, floor=floor)
            cap = min(1320, origin)
            exp_earlier = next(
                (k for k in range(cap - n, 479, -1) if not any(busy[k : k + n])),
                None,
            )
            self.assertEqual(
                (earlier.begin.hour * 60 + earlier.begin.minute) if earlier else None, exp_earlier
            )

    def test_first_fit_whitebox_independent_paths(self):
        """对应 CalendarPolicy.first_fit 的 6 条白盒独立路径（V(G)=6）。"""
        t = SampleWeek.EPOCH
        # F1: 非占用型请求（截止点）直接返回原请求
        due = Event("提交", t.replace(hour=17), 0, Kind.DEADLINE)
        self.assertEqual(CalendarPolicy(()).first_fit(due), due)
        # F2: 空日程列表直接命中起点（循环 0 次，满足 left+d<=22:00）
        req = Event("讨论", t.replace(hour=10), 60)
        self.assertEqual(CalendarPolicy(()).first_fit(req).begin, t.replace(hour=10))
        # F3: 遍历到已结束/已完成项（continue 分支）后直接命中
        past_item = Event("早会", t.replace(hour=8), 60)
        done_item = Event("已办", t.replace(hour=10), 60, done=True)
        self.assertEqual(
            CalendarPolicy((past_item, done_item)).first_fit(req).begin, t.replace(hour=10)
        )
        # F4: 首个阻塞项起始晚于 left+d（break 提前终止分支）
        later = Event("实验", t.replace(hour=14), 90)
        self.assertEqual(CalendarPolicy((later,)).first_fit(req).begin, t.replace(hour=10))
        # F5: 冲突推进游标 left=item.end 后找到首个合法空档
        req_hit = Event("组会", t.replace(hour=14), 60)
        self.assertEqual(CalendarPolicy((later,)).first_fit(req_hit).begin, t.replace(hour=15, minute=30))
        # F6: 游标推进后越过 22:00 收口（返回 None 分支）
        full_late = Event("晚课", t.replace(hour=20), 120)
        self.assertIsNone(CalendarPolicy((full_late,)).first_fit(Event("晚会", t.replace(hour=20), 60)))
