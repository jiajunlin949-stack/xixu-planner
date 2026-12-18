"""同时确认两个不同提案，校验失败方重算、精确重试、撤销与重启。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Stale
from xixu.store import SQLiteStore


class CompetingPlans:
    def __init__(self, path: Path):
        self.path = path
        self.clock = SampleWeek.clock()
        self.stores = [SQLiteStore(path, self.clock) for _ in range(2)]
        SampleWeek.load(self.stores[0])
        self.agents = [PlannerAgent(store, self.clock) for store in self.stores]
        self.prompts = ["明天15:30安排组会", "明天15:30安排答辩"]
        self.plans = [a.advise(s) for a, s in zip(self.agents, self.prompts, strict=True)]
        self.start = Barrier(2, timeout=10)

    def commit(self, i):
        self.start.wait()
        try:
            return self.agents[i].confirm(self.plans[i])
        except Stale:
            return None

    def check(self):
        before = self.stores[0].snapshot()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(self.commit, range(2)))
        if outcomes.count(None) != 1:
            raise AssertionError("必须有一份提案失效")
        lost = outcomes.index(None)
        won = 1 - lost
        receipt = self.agents[won].confirm(self.plans[won])
        if outcomes[won].repeated or not receipt.repeated or receipt.version != before.version + 1:
            raise AssertionError("重试没有返回原回执")
        fresh = self.stores[lost].snapshot()
        if len(self.stores[lost].changes()) != 1 or len(fresh.events) != len(before.events) + 1:
            raise AssertionError("日志或日程数不符")
        retry = self.agents[lost].advise(self.prompts[lost])
        if retry.code != "ALTERNATIVE" or retry.event.slot != "16:30–17:30":
            raise AssertionError("旧窗口未感知新占用")
        if not any("17:00" in line and "实验报告" in line for line in retry.evidence):
            raise AssertionError("备选时段丢失截止提醒")
        self.agents[won].confirm(self.agents[won].advise("撤销"))
        reopened = SQLiteStore(self.path, self.clock)
        final = reopened.snapshot()
        if (final.events, final.notes) != (before.events, before.notes):
            raise AssertionError("撤销恢复的内容不一致")
        if final.version != before.version + 2 or len(reopened.changes()) != 2:
            raise AssertionError("版本或日志数不符")
        with closing(sqlite3.connect(self.path)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise AssertionError("SQLite 完整性检查失败")
            if db.execute("PRAGMA foreign_key_check").fetchall():
                raise AssertionError("存在孤立引用")
        return self.plans[won].event.title


class Experiment:
    @staticmethod
    def run(count=30):
        with TemporaryDirectory() as folder:
            winners = [CompetingPlans(Path(folder) / f"{i}.db").check() for i in range(count)]
        print(json.dumps({"passed": len(winners), "winner_per_trial": winners}, ensure_ascii=False))


if __name__ == "__main__":
    Experiment.run()
