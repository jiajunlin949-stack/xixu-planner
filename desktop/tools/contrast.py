"""对照回放。固定日期和数据库，只改变时段、语气或一条日程。"""

import csv
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Action
from xixu.store import SQLiteStore


@dataclass(frozen=True)
class Case:
    group: str
    text: str
    decision: str
    action: Action = Action.READ
    slot: str = "-"


class Pairs:
    @staticmethod
    def cases():
        # 人工给出预期，不调用被测系统来产生标签。两点有实验，三点半刚好空闲。
        for moment, query, write in [
            ("明天下午两点", "BUSY", "ALTERNATIVE"),
            ("明天15:30", "FREE", "CREATE"),
        ]:
            for phrase in (
                "能开一小时组会吗",
                "能开会不",
                "开会行不行",
                "安排组会行不行",
                "可以开会嘛",
                "适合开会吗",
                "开会可以不",
                "方便开会吗",
                "约组会可不可以",
                "有空吗",
                "能不能开一小时组会",
                "可以开会么",
            ):
                yield Case("问空闲", moment + phrase, query)
            for phrase in ("安排组会", "帮我安排一小时组会", "约个组会", "安排组会，持续60分钟"):
                yield Case("明确安排", moment + phrase, write, Action.INSERT, "15:30–16:30")
            for phrase in ("不要安排组会", "不用安排组会", "别再帮我安排组会", "先不安排组会"):
                yield Case("否定", moment + phrase, "STOP")
        for q in (
            "查一查明天14点安排",
            "查下明天的课",
            "明天下午两点有安排嘛",
            "明天有几节课",
            "明天14点开会对吧",
            "查看明天14点的安排",
        ):
            yield Case("查日程", q, "AGENDA")
        for q in (
            "明天晚上12点交作业",
            "明晚十二点交作业",
            "明天晚间12:15交作业",
            "明天上午15点交作业",
        ):
            yield Case("时钟矛盾", q, "INVALID")
        for moment, slot in (
            ("中午十二点", "12:00"),
            ("凌晨12点", "00:00"),
            ("23:59", "23:59"),
            ("晚上九点", "21:00"),
        ):
            yield Case(
                "截止", "明天" + moment + "交作业", "DEADLINE", Action.INSERT, slot + " 截止"
            )
        for q in ("别把数据库实验取消", "别把实验报告删除", "请不要取消数据库实验"):
            yield Case("否定", q, "STOP")
        yield Case("变更", "取消数据库实验", "CANCEL", Action.REMOVE, "14:00–15:30")
        yield Case("变更", "把数据库实验改到明天上午10点", "MOVE", Action.UPDATE, "10:00–11:30")
        yield Case("变更", "已完成实验报告", "COMPLETE", Action.UPDATE, "17:00 截止")


class Replay:
    def __init__(self, path: Path):
        self.clock = SampleWeek.clock()
        self.db = SQLiteStore(path, self.clock)
        SampleWeek.load(self.db)
        self.agent = PlannerAgent(self.db, self.clock)

    def run(self):
        before = self.db.snapshot()
        for case in Pairs.cases():
            p = self.agent.advise(case.text)
            target = p.event or p.before
            got = p.code, p.action, target.slot if target else "-"
            want = case.decision, case.action, case.slot
            yield case, got, got == want
        # 重新打开，避免命中快照缓存掩盖副作用。
        reopened = SQLiteStore(self.db.path, self.clock)
        if reopened.snapshot() != before or reopened.changes():
            raise RuntimeError("提议阶段改变了数据库")


class Report:
    @staticmethod
    def main():
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(
            ["组别", "指令", "预期", "权限", "时间", "实际", "权限实测", "时间实测", "一致"]
        )
        groups, errors, unsafe = Counter(), [], 0
        with TemporaryDirectory() as temp:
            for c, observed, ok in Replay(Path(temp) / "demo.db").run():
                writer.writerow([c.group, c.text, c.decision, c.action, c.slot, *observed, int(ok)])
                groups[c.group] += 1
                if not ok:
                    errors.append(c.text)
                unsafe += int(c.action == Action.READ and observed[1] != Action.READ)
        print(
            f"{groups.total() - len(errors)}/{groups.total()}, 只读误给候选 {unsafe}，预览写入 0",
            file=sys.stderr,
        )
        if errors:
            raise SystemExit(1)


if __name__ == "__main__":
    Report.main()
