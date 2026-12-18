"""自然语言泛化、安全围栏、调度窗口、通知溯源与单轮追问上下文测试。"""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Batch, Event, Kind, Note, Problem
from xixu.store import SQLiteStore


class NluAndContextTests(unittest.TestCase):
    def _make(self, seeded: bool = True) -> tuple[SQLiteStore, PlannerAgent]:
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        clock = SampleWeek.clock()
        store = SQLiteStore(Path(root.name) / "nlu.db", clock)
        if seeded:
            SampleWeek.load(store)
        return store, PlannerAgent(store, clock)

    def test_vague_time_and_colloquial_yidian_never_write_in_sample_or_empty(self):
        for seeded in (True, False):
            store, agent = self._make(seeded)
            v0 = store.snapshot().version
            for text in (
                "明天早一点去图书馆",
                "后天晚一点交报告",
                "明天买一点水果",
                "一点点买奶茶",
                "明天稍微早一点出门",
            ):
                with self.subTest(seeded=seeded, text=text):
                    agent.reset_context()
                    plan = agent.advise(text)
                    self.assertFalse(plan.writable, f"应只读拦截: {text} -> {plan}")
                    with self.assertRaises(Problem):
                        agent.confirm(plan)
            self.assertEqual(store.snapshot().version, v0)
            self.assertEqual(store.changes(), ())

    def test_normal_yidian_and_afternoon_one_clock_still_work(self):
        store, agent = self._make(True)
        p1 = agent.advise("明天下午一点安排午餐")
        self.assertEqual((p1.code, p1.event.slot), ("CREATE", "13:00–14:00"))
        p2 = agent.advise("明天上午10点去买一点水果")
        self.assertEqual((p2.code, p2.event.slot), ("CREATE", "10:00–11:00"))
        self.assertIn("买一点水果", p2.event.title)
        p3 = agent.advise("明天上午10点开会，稍微晚一点")
        self.assertEqual((p3.code, p3.event.slot), ("CREATE", "10:00–11:00"))
        self.assertEqual(store.snapshot().version, 1)

    def test_jiao_compound_words_are_not_zero_minute_deadlines(self):
        for seeded in (True, False):
            store, agent = self._make(seeded)
            for text, must_contain in (
                ("明天15:30去交电费", "交电费"),
                ("明天15:30参加社交活动", "社交活动"),
                ("明天下午3点外交讲座", "外交讲座"),
                ("明天上午10点交友沙龙", "交友沙龙"),
                ("周四下午3点提交需求文档评审会", "评审会"),
            ):
                with self.subTest(seeded=seeded, text=text):
                    agent.reset_context()
                    plan = agent.advise(text)
                    self.assertTrue(plan.writable)
                    self.assertNotEqual(plan.code, "DEADLINE")
                    self.assertEqual(plan.event.kind, Kind.MEETING)
                    self.assertEqual(plan.event.minutes, 60)
                    self.assertIn(must_contain, plan.event.title)
            # 反例：真正的交付截止仍正确归类为 0 分钟 DEADLINE
            agent.reset_context()
            due = agent.advise("周五下午5点前提交报告")
            self.assertEqual((due.code, due.event.kind, due.event.minutes), ("DEADLINE", Kind.DEADLINE, 0))
            self.assertEqual(store.snapshot().version, 1 if seeded else 0)

    def test_embedded_keywords_in_booking_titles_not_hijacked(self):
        _store, agent = self._make(True)
        for text, fragment in (
            ("明天下午2点开会讨论如何优化数据库", "如何优化数据库"),
            ("明天下午2点开发课表导入功能", "课表导入"),
            ("周四上午10点评审待办页面设计", "待办页面"),
            ("明天15:30学习停止等待协议", "停止等待协议"),
            ("明天10点讨论不用框架的方案", "不用框架"),
            ("明天10点讨论取消冗余接口", "取消冗余接口"),
            ("明天15:30做冲突解决算法题", "冲突解决"),
            ("周三下午2点没课，安排小组讨论", "小组讨论"),
        ):
            with self.subTest(text=text):
                agent.reset_context()
                plan = agent.advise(text)
                self.assertIn(plan.code, ("CREATE", "ALTERNATIVE", "PRESSURE"))
                self.assertTrue(plan.writable)
                self.assertIn(fragment, plan.event.title)
        # 反例：真正询问必须保持只读
        for query, code in (
            ("明天14点开会行不行", "BUSY"),
            ("明天14点开会行不行？", "BUSY"),
            ("今天还有什么事情没有做", "AGENDA"),
            ("周三下午没课，安排小组讨论", "CLARIFY"),
        ):
            with self.subTest(query=query):
                agent.reset_context()
                ans = agent.advise(query)
                self.assertEqual(ans.code, code)
                self.assertFalse(ans.writable)

    def test_week_range_query_returns_full_week_not_today_only(self):
        _store, agent = self._make(True)
        p = agent.advise("这周还有哪些作业没交？")
        self.assertEqual(p.code, "AGENDA")
        self.assertFalse(p.writable)
        joined = " ".join(p.evidence)
        self.assertIn("提交设计草稿", joined)
        self.assertIn("实验报告", joined)
        self.assertIn("12月14日–12月20日", p.title)

    def test_explicit_free_slot_and_manual_revise_not_overwritten_and_earlier_fallback(self):
        store, agent = self._make(True)
        # 1) 07:00 晨跑与 22:30 夜跑空闲时保留用户时间
        morning = agent.advise("明天早上7点晨跑")
        self.assertEqual((morning.code, morning.event.slot), ("CREATE", "07:00–08:00"))
        self.assertTrue(any("08:00–22:00" in line for line in morning.evidence))
        night = agent.advise("明天晚上10点半夜跑")
        self.assertEqual((night.code, night.event.slot), ("CREATE", "22:30–23:30"))
        # 2) revise() 手改到 07:00 或 22:15 空闲时段不被覆写或销毁
        base = agent.advise("明天14点安排讨论")
        rev_early = agent.revise(base, replace(base.event, begin=datetime(2026, 12, 15, 7, 0)))
        self.assertEqual((rev_early.code, rev_early.event.slot), ("CREATE", "07:00–08:00"))
        rev_late = agent.revise(base, replace(base.event, begin=datetime(2026, 12, 15, 22, 15)))
        self.assertEqual((rev_late.code, rev_late.event.slot), ("CREATE", "22:15–23:15"))
        # 3) 晚间 18:00–22:00 全满但白天全空时，冲突回退到同日较近的较早空档 17:00–18:00
        store.merge(
            Batch(
                1,
                (
                    Event("晚间项目A", datetime(2026, 12, 16, 18, 0), 120),
                    Event("晚间项目B", datetime(2026, 12, 16, 20, 0), 120),
                ),
                (),
            )
        )
        alt = agent.advise("后天晚上7点安排复盘")
        self.assertEqual((alt.code, alt.event.slot), ("ALTERNATIVE", "17:00–18:00"))
        self.assertIn("提前", alt.reason)

    def test_duplicate_course_disambiguation_and_fuzzy_match_never_writes(self):
        store, agent = self._make(True)
        # 再加入周三同名的“数据库实验”
        store.merge(
            Batch(1, (Event("数据库实验", datetime(2026, 12, 16, 14, 0), 90, Kind.COURSE),), ())
        )
        # 不给原日期直接改期 -> AMBIGUOUS
        amb = agent.advise("把数据库实验改到周五上午10点")
        self.assertEqual(amb.code, "AMBIGUOUS")
        self.assertFalse(amb.writable)
        # 给出原日期和时间精确消歧 -> MOVE 周二那一场
        mv = agent.advise("把明天下午2点的数据库实验改到周五上午10点")
        self.assertEqual(mv.code, "MOVE")
        self.assertEqual(mv.before.begin, datetime(2026, 12, 15, 14, 0))
        self.assertEqual(mv.event.begin, datetime(2026, 12, 18, 10, 0))
        # 即使只有一个模糊匹配（“数据库”/“实验”/“慢跑”），也绝不直接生成取消或改期写提案
        for text in ("取消数据库", "把实验调到上午十点", "删除慢跑"):
            with self.subTest(text=text):
                agent.reset_context()
                plan = agent.advise(text)
                self.assertEqual(plan.code, "CLARIFY")
                self.assertFalse(plan.writable)
                self.assertTrue(any("候选" in line for line in plan.evidence))

    def test_notice_tie_variant_dual_date_and_source_migration_with_undo(self):
        store, agent = self._make(False)
        now = SampleWeek.EPOCH
        # 1) 相同发布时间、不同正文 -> 两者均提示 AMBIGUOUS 比较，不互相死锁为 SUPERSEDED
        t1 = Note("答辩安排", "12月16日下午2点答辩", now)
        t2 = Note("答辩安排", "12月17日下午3点答辩", now)
        store.merge(Batch(0, (), (t1, t2)))
        self.assertEqual(agent.advise(source=t1.uid).code, "AMBIGUOUS")
        self.assertEqual(agent.advise(source=t2.uid).code, "AMBIGUOUS")

        # 2) 旧通知确认后，收录带“（更新）”后缀与双日期的新通知 -> 建议改期迁移 source，撤销恢复旧 source
        old_n = Note("开题材料", "12月16日下午5点前提交开题材料", now - timedelta(days=2))
        store.save_note(old_n, 1)
        p_old = agent.advise(source=old_n.uid)
        self.assertEqual(p_old.code, "DEADLINE")
        agent.confirm(p_old)
        saved_old = next(e for e in store.snapshot().events if e.title == "开题材料")
        self.assertEqual(saved_old.source, old_n.uid)

        new_n = Note(
            "开题材料（更新）",
            "原定12月16日提交的开题材料改到12月18日下午5点前提交",
            now,
        )
        store.save_note(new_n, 3)
        # 旧通知现在被新通知（不同后缀标题）拦截为 SUPERSEDED
        self.assertEqual(agent.advise(source=old_n.uid).code, "SUPERSEDED")
        # 新通知建议改期并展示新旧值与来源，确认后迁移 source
        p_mig = agent.advise(source=new_n.uid)
        self.assertEqual(p_mig.code, "MOVE")
        self.assertTrue(p_mig.writable)
        self.assertEqual((p_mig.before.source, p_mig.event.source), (old_n.uid, new_n.uid))
        self.assertTrue(any("原截止" in line for line in p_mig.evidence))
        self.assertTrue(any("迁移" in line for line in p_mig.evidence))
        agent.confirm(p_mig)
        after_mig = next(e for e in store.snapshot().events if e.uid == saved_old.uid)
        self.assertEqual((after_mig.begin.day, after_mig.source), (18, new_n.uid))
        # 撤销恢复旧日期与旧来源
        agent.confirm(agent.advise("撤销"))
        after_undo = next(e for e in store.snapshot().events if e.uid == saved_old.uid)
        self.assertEqual((after_undo.begin.day, after_undo.source), (16, old_n.uid))

    def test_lookup_blank_vs_latest_and_source_fk_after_rename(self):
        store, agent = self._make(True)
        # 缺少对象不匹配全库
        vague = agent.advise("那个改了吗？")
        self.assertEqual(vague.code, "CLARIFY")
        self.assertFalse(vague.writable)
        # 显式列出最新通知
        latest = agent.advise("列出最新通知")
        self.assertEqual(latest.code, "SOURCES")
        self.assertFalse(latest.writable)
        self.assertGreaterEqual(len(latest.evidence), 2)
        # 关联事项改名后仍通过 event.source 查回
        note = max((n for n in store.snapshot().notes if n.title == "开题材料"), key=lambda n: n.posted)
        p = agent.advise(source=note.uid)
        renamed = replace(p.event, title="毕设开题终稿")
        agent.confirm(replace(p, event=renamed))
        ans = agent.advise("开题材料后来改了吗？")
        self.assertEqual(ans.code, "SOURCES")
        self.assertTrue(any("毕设开题终稿" in line and "已关联日程" in line for line in ans.evidence))

    def test_followup_context_inheritance_and_invalidation(self):
        store, agent = self._make(True)
        # 1) 问冲突 -> 承接建议时段 -> 生成需人工确认的提案（不继承确认权限）
        q1 = agent.advise("明天14点开会行不行？")
        self.assertEqual((q1.code, q1.writable), ("BUSY", False))
        q2 = agent.advise("那就按建议时间安排小组讨论")
        self.assertEqual((q2.code, q2.writable), ("CREATE", True))
        self.assertEqual((q2.event.title, q2.event.slot), ("小组讨论", "15:30–16:30"))
        self.assertTrue(any("承接上轮上下文" in line for line in q2.evidence))
        self.assertEqual(store.snapshot().version, 1)  # 确认前零写入
        agent.confirm(q2)
        self.assertEqual(store.snapshot().version, 2)
        self.assertIsNone(agent.memory)  # 确认后清除上下文

        # 2) 缺时刻追问补充（且不把模糊修饰“早一点”带入事件标题）
        c1 = agent.advise("明天早一点去图书馆")
        self.assertEqual((c1.code, c1.writable), ("CLARIFY", False))
        c2 = agent.advise("那就上午9点吧")
        # 明天 09:00 有“阅读论文”冲突，自动推荐下一空档 10:00–11:00
        self.assertEqual((c2.code, c2.writable), ("ALTERNATIVE", True))
        self.assertEqual(c2.event.slot, "10:00–11:00")
        self.assertNotIn("早一点", c2.event.title)

        # 3) 数据版本变化后，旧上下文立即失效并要求重新核对
        agent.advise("明天15:30有空吗？")
        store.save_note(Note("突发通知", "无时间变动", SampleWeek.EPOCH), store.snapshot().version)
        stale_follow = agent.advise("那就按建议时间安排讨论")
        self.assertEqual((stale_follow.code, stale_follow.writable), ("CLARIFY", False))
        self.assertIn("变化", stale_follow.title)

    def test_remove_with_booking_verbs_in_title_never_hijacked_to_create(self):
        store, agent = self._make(True)
        store.merge(
            Batch(
                1,
                (
                    Event("小组讨论", datetime(2026, 12, 16, 14, 0), 60, Kind.MEETING),
                    Event("去图书馆看书", datetime(2026, 12, 16, 11, 0), 60, Kind.MEETING),
                ),
                (),
            )
        )
        for text, expected_title in (
            ("取消周三下午2点的小组讨论", "小组讨论"),
            ("取消周三的小组讨论", "小组讨论"),
            ("把周三下午2点的小组讨论取消", "小组讨论"),
            ("删掉周三上午11点的去图书馆看书", "去图书馆看书"),
        ):
            with self.subTest(text=text):
                agent.reset_context()
                plan = agent.advise(text)
                self.assertEqual(plan.code, "CANCEL")
                self.assertEqual(plan.before.title, expected_title)
        # 反例：标题中含“取消/停止”的明确排程仍创建新日程
        keep = agent.advise("明天15:30讨论取消冗余接口")
        self.assertEqual((keep.code, keep.writable), ("CREATE", True))

    def test_compound_nouns_discussion_deadlines_and_zuiwan_clock_bounds(self):
        _store, agent = self._make(True)
        # 含“能开”“有空”“空闲”的明确排程不被 SLOT_QUERY 劫持
        for text in (
            "明天15:30做功能开发",
            "明天15:30人工智能开发讲座",
            "明天15:30安排AI赋能开发研讨会",
            "周三下午3点有空，安排小组讨论",
            "明天15:30讨论如何利用空闲时间",
        ):
            with self.subTest(text=text):
                agent.reset_context()
                p = agent.advise(text)
                self.assertEqual((p.code, p.writable), ("CREATE", True))
        # 开会/讨论提交报告与“上交电费”不被 DUE 误判为 0 分钟截止点
        for text in (
            "明天下午3点开会讨论提交报告",
            "明天15:30讨论提交论文的事情",
            "明天15:30讨论交作业的事",
            "明天上午10点上交电费",
        ):
            with self.subTest(text=text):
                agent.reset_context()
                p = agent.advise(text)
                self.assertNotEqual(p.code, "DEADLINE")
                self.assertEqual((p.event.kind, p.event.minutes), (Kind.MEETING, 60))
        # “最晚/最早”中的晚/早不得被 TIME 误当成时段前缀（最晚10点 -> 10:00，非 22:00）
        p10 = agent.advise("明天最晚10点前交作业")
        self.assertEqual((p10.code, p10.event.begin.hour), ("DEADLINE", 10))
        self.assertEqual(p10.event.title, "作业")
        p12 = agent.advise("明天最晚12点前交作业")
        self.assertEqual((p12.code, p12.event.begin.hour), ("DEADLINE", 12))
        pe12 = agent.advise("明天最早12点出发")
        self.assertEqual((pe12.code, pe12.event.begin.hour), ("CREATE", 12))
        # “别发出去”触发安全 STOP
        stop = agent.advise("这条笔记别发出去")
        self.assertEqual((stop.code, stop.writable), ("STOP", False))

    def test_multiturn_candidate_revision_title_fill_and_leading_haishi(self):
        store, agent = self._make(True)
        # 在周三预置同名“小组讨论”，验证对周二未确认预览说“改成16点吧”不会误改周三已保存日程
        store.merge(Batch(1, (Event("小组讨论", datetime(2026, 12, 16, 14, 0), 60),), ()))
        p1 = agent.advise("明天14点安排小组讨论")
        self.assertEqual(p1.code, "ALTERNATIVE")
        p2 = agent.advise("改成16点吧")
        self.assertEqual((p2.code, p2.writable), ("CREATE", True))
        self.assertEqual((p2.event.title, p2.event.begin), ("小组讨论", datetime(2026, 12, 15, 16, 0)))
        self.assertIsNone(p2.before)

        # 未保存的新主题在预览后说“还是16点吧”正常承接；而“今天还是明天”仍被多时段拦截
        agent.reset_context()
        self.assertEqual(agent.advise("明天14点安排评审准备").code, "ALTERNATIVE")
        h2 = agent.advise("还是16点吧")
        self.assertEqual((h2.code, h2.event.title, h2.event.slot), ("CREATE", "评审准备", "16:00–17:00"))
        agent.reset_context()
        self.assertEqual(agent.advise("今天还是明天安排小组讨论").code, "CLARIFY")

        # 缺名称 CLARIFY 后补充含常见动词的事项名（“小组讨论”/“去图书馆”）可正确继承原时段
        for supplied in ("小组讨论", "去图书馆"):
            with self.subTest(supplied=supplied):
                agent.reset_context()
                ask_t = agent.advise("明天下午4点安排")
                self.assertEqual(ask_t.code, "CLARIFY")
                filled = agent.advise(supplied)
                self.assertEqual((filled.code, filled.writable), ("CREATE", True))
                self.assertEqual((filled.event.title, filled.event.slot), (supplied, "16:00–17:00"))
        # 反例：缺名称 CLARIFY 后输入“取消数据库实验”不误当标题，仍走 CANCEL
        agent.reset_context()
        self.assertEqual(agent.advise("明天下午4点安排").code, "CLARIFY")
        self.assertEqual(agent.advise("取消数据库实验").code, "CANCEL")

    def test_dual_date_notice_biangeng_and_package_version(self):
        import xixu

        self.assertEqual(xixu.__version__, "1.3.0")
        store, agent = self._make(False)
        n = Note(
            "开题通知",
            "开题材料原定12月16日交，现变更为12月18日17点截止",
            SampleWeek.EPOCH,
        )
        store.save_note(n, 0)
        p = agent.advise(source=n.uid)
        self.assertEqual((p.code, p.writable), ("DEADLINE", True))
        self.assertEqual((p.event.title, p.event.begin), ("开题材料", datetime(2026, 12, 18, 17, 0)))
        self.assertTrue(any("通知变更" in line for line in p.evidence))
