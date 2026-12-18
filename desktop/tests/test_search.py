"""离线个人知识检索测试：SQLite FTS5 trigram + BM25、短词与符号回退、固定语料评测。"""

import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.demo import SampleWeek
from xixu.domain import Batch, Note
from xixu.store import SQLiteStore


class OfflineSearchTests(unittest.TestCase):
    CORPUS = (
        ("doc01", "课程汇报修改反馈", "周三预答辩后指导老师建议补充状态机终态圆、核对数据库唯一约束并演示只读问句。"),
        ("doc02", "软件工程结课要求", "第16章智能体设计专章须包含16.1至16.7，报告控制在40页以内并附目录。"),
        ("doc03", "开题材料延期通知", "原定12月16日提交的开题材料改到12月18日下午5点前提交教务系统。"),
        ("doc04", "数据库实验报告规范", "实验三需附EXPLAIN QUERY PLAN执行计划截图，验证索引是否消除临时B树排序。"),
        ("doc05", "澳门半日游攻略笔记", "上次错过龙环葡韵，下午先去龙环葡韵拍照再去官也街，16:30前回到外港码头。"),
        ("doc06", "澳门手信选购清单", "钜记杏仁饼和凤凰卷带给室友，注意手信订单里有取货码属于隐私不要发给外部。"),
        ("doc07", "图书馆借还书提醒", "一楼服务台支持自助还书，逾期每天扣0.2元，寒假前记得清零借阅记录。"),
        ("doc08", "操作系统复习提纲", "重点复习进程调度、死锁银行家算法、虚拟内存页面置换LRU与文件系统inode。"),
        ("doc09", "计算机网络重点整理", "停止等待协议、回退N帧GBN、选择重传SR以及TCP三次握手与拥塞控制慢启动。"),
        ("doc10", "线性代数期末范围", "矩阵特征值与特征向量、正交对角化、二次型标准化以及施密特正交化过程。"),
        ("doc11", "社团摄影展策展分工", "明晚前确认东湖边外拍样片，海报排版由宣传部负责，展板打印联系南区图文店。"),
        ("doc12", "实验室安全准入须知", "进入实验楼A301须登记学号并关闭电源，禁止在机房携带敞口饮料。"),
        ("doc13", "鸿蒙应用内测记录", "汐序鸿蒙0.8.12内测版采用蓝紫玻璃质感与浪花图标，与桌面版通过Schema v10交换。"),
        ("doc14", "宿舍水电费缴纳说明", "每月15日前在校园一卡通小程序缴纳电费与网费，余额低于10元会触发预警。"),
        ("doc15", "英语六级考场注意事项", "周六上午9点进场，携带2B铅笔、黑色签字笔、收音机耳机与有效学生证身份证。"),
        ("doc16", "项目组周例会纪要", "讨论室3确定本周迭代重点：修复口语问句误出确认按钮，增加双窗口并发争用测试。"),
        ("doc17", "算法竞赛刷题计划", "周四晚整理动态规划背包问题与区间贪心调度，用暴力预言机做对拍验证。"),
        ("doc18", "校园体育打卡规则", "本学期南区操场慢跑需累计完成24次有效里程，单次不少于2公里。"),
        ("doc19", "毕业实习双选会预告", "下周三体育馆举办秋招补录双选会，请提前打印三份纸质简历并准备项目演示。"),
        ("doc20", "个人隐私核对原则", "姓名、学号、手机号与订单取货码等敏感信息仅留在本机离线库，外发前必须勾选核对。"),
    )

    QUESTIONS = (
        ("老师让我汇报改什么", "doc01"),
        ("状态机终态圆", "doc01"),
        ("第16章智能体专章页数要求", "doc02"),
        ("开题材料改到哪天", "doc03"),
        ("EXPLAIN QUERY PLAN临时B树", "doc04"),
        ("龙环葡韵码头时间", "doc05"),
        ("杏仁饼凤凰卷手信", "doc06"),
        ("图书馆逾期扣费", "doc07"),
        ("银行家算法页面置换", "doc08"),
        ("停止等待协议拥塞控制", "doc09"),
        ("施密特正交化特征值", "doc10"),
        ("东湖边摄影展板打印", "doc11"),
        ("实验楼A301安全规定", "doc12"),
        ("鸿蒙内测Schema v10", "doc13"),
        ("宿舍交电费余额预警", "doc14"),
        ("六级收音机2B铅笔", "doc15"),
        ("讨论室3双窗口并发", "doc16"),
        ("区间贪心暴力预言机", "doc17"),
        ("南区操场慢跑打卡次数", "doc18"),
        ("双选会纸质简历", "doc19"),
    )

    def _build_store(self, *, enable_fts: bool = True) -> SQLiteStore:
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        clock = SampleWeek.clock()
        store = SQLiteStore(Path(root.name) / "kb.db", clock, enable_fts=enable_fts)
        notes = tuple(
            Note(title, body, clock.now() - timedelta(hours=i), uid)
            for i, (uid, title, body) in enumerate(self.CORPUS)
        )
        store.merge(Batch(0, (), notes))
        return store

    def test_fts5_trigram_bm25_and_short_word_and_symbol_safety(self):
        store = self._build_store(enable_fts=True)
        self.assertTrue(store.fts_enabled)
        # 3+ 字中文词走 FTS5 BM25
        hits = store.search_notes("数据库实验")
        self.assertTrue(hits)
        self.assertEqual(hits[0].note.uid, "doc04")
        self.assertEqual(hits[0].engine, "fts5-bm25")
        # 2 字短词自动走词法回退（trigram 不支持 <3 字）
        short = store.search_notes("手信")
        self.assertTrue(short)
        self.assertEqual(short[0].note.uid, "doc06")
        # 1 字短词
        one = store.search_notes("铅")
        self.assertEqual([h.note.uid for h in one], ["doc15"])
        # 空查询与纯符号查询安全返回空集
        for empty in ("", "   ", "？！...", '"""***', "AND OR NOT"):
            with self.subTest(empty=empty):
                self.assertEqual(store.search_notes(empty), ())
        # 特殊字面量（含引号、百分号、下划线、反斜杠）不抛异常
        for tricky in ('"开题"*', "0.2%_\\", "(龙环葡韵) OR NOT"):
            with self.subTest(tricky=tricky):
                self.assertIsInstance(store.search_notes(tricky), tuple)

    def test_trigger_sync_on_insert_delete_and_rebuild(self):
        store = self._build_store(enable_fts=True)
        n = Note("量子计算讲座", "周五晚在学术报告厅探讨量子纠错编码。", SampleWeek.EPOCH, "q1")
        store.save_note(n, 1)
        self.assertEqual(store.search_notes("量子纠错")[0].note.uid, "q1")
        store.delete_note("q1", 2)
        self.assertEqual(store.search_notes("量子纠错"), ())
        self.assertTrue(store.rebuild_search_index())
        self.assertEqual(store.search_notes("银行家算法")[0].note.uid, "doc08")

    def test_fallback_mode_without_fts5_keeps_startup_and_retrieval_working(self):
        store = self._build_store(enable_fts=False)
        self.assertFalse(store.fts_enabled)
        self.assertFalse(store.rebuild_search_index())
        hits = store.search_notes("龙环葡韵")
        self.assertEqual(hits[0].note.uid, "doc05")
        self.assertEqual(hits[0].engine, "lexical-fallback")

    def test_fixed_corpus_independent_questions_ranking_fts_and_fallback(self):
        for enable_fts in (True, False):
            store = self._build_store(enable_fts=enable_fts)
            top1 = 0
            top3 = 0
            for question, expected_uid in self.QUESTIONS:
                hits = store.search_notes(question, limit=3)
                uids = [h.note.uid for h in hits]
                if uids and uids[0] == expected_uid:
                    top1 += 1
                if expected_uid in uids:
                    top3 += 1
            with self.subTest(enable_fts=enable_fts):
                self.assertGreaterEqual(top1, 18, f"Top-1={top1}/20 (fts={enable_fts})")
                self.assertEqual(top3, 20, f"Top-3={top3}/20 (fts={enable_fts})")
