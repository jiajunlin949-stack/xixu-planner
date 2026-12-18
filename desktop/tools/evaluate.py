"""固定夹具的规则回放、单日高密度、混合读写与离线检索端到端基准。所有样例均为合成数据。"""

import argparse
import csv
import json
import math
import platform
import sqlite3
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from xixu.agent.engine import PlannerAgent
from xixu.demo import SampleWeek
from xixu.domain import Action, Batch, Event, Kind, Note, Proposal
from xixu.store import SQLiteStore


class Evaluation:
    UTTERANCES = (
        "明天下午两点安排小组讨论",
        "明天还有哪些作业没交",
        "明天早上九点有空吗",
        "周五下午三点前提交策展说明",
        "把数据库实验调到明天上午十点",
    )
    CASES = Path(__file__).resolve().parents[1] / "tests" / "acceptance.tsv"
    BASE = SampleWeek.EPOCH

    def __init__(self, output: Path, root: Path):
        self.output = output
        self.root = root
        self.clock = SampleWeek.clock()
        output.mkdir(parents=True, exist_ok=True)

    def fixture(self, size: int, tag: str = "cases") -> SQLiteStore:
        store = SQLiteStore(self.root / f"{tag}_{size}.db", self.clock)
        rows = [
            Event("数据库实验", datetime(2026, 12, 15, 14), 90, Kind.COURSE, "实验楼 A301"),
            Event("实验报告", datetime(2026, 12, 15, 17), 0, Kind.DEADLINE),
        ]
        rows.extend(
            Event(
                "观察笔记" + str(i),
                self.BASE - timedelta(days=1 + i // 6) + timedelta(hours=2 * (i % 6)),
                45,
            )
            for i in range(size - 2)
        )
        notes = tuple(
            Note(
                f"教务通知{i}",
                f"第{i}号教学备忘：周五前提交实验草稿与阶段总结，主题编号K{i:04d}。",
                self.BASE - timedelta(days=i),
            )
            for i in range(size // 5)
        )
        store.merge(Batch(0, tuple(rows), notes))
        return store

    def density_fixture(self, target_day_count: int, total: int = 2000) -> SQLiteStore:
        """构造总规模固定、目标日包含高密度不重叠短事项的测试库。"""
        store = SQLiteStore(self.root / f"density_{target_day_count}.db", self.clock)
        tue = datetime(2026, 12, 15, 8, 0)
        rows = []
        # 在目标日 08:00-21:00 均匀铺设短事项，保留 14:00 占用以稳定触发 first_fit 搜索
        step = max(5, min(12, 720 // max(1, target_day_count)))
        for i in range(target_day_count):
            start_min = 480 + i * step
            if start_min + 4 >= 1320:
                break
            rows.append(
                Event(
                    f"当日任务{i}",
                    tue.replace(hour=start_min // 60, minute=start_min % 60),
                    max(2, step - 2),
                )
            )
        remain = max(0, total - len(rows))
        rows.extend(
            Event(
                f"历史归档{i}",
                self.BASE - timedelta(days=1 + i // 6) + timedelta(hours=2 * (i % 6)),
                45,
            )
            for i in range(remain)
        )
        notes = tuple(
            Note(f"密度通知{i}", "周五前提交实验草稿", self.BASE - timedelta(days=i))
            for i in range(400)
        )
        store.merge(Batch(0, tuple(rows), notes))
        return store

    @staticmethod
    def csv_file(path, rows):
        with path.open("w", encoding="utf-8-sig", newline="") as out:
            w = csv.DictWriter(out, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    def playback(self):
        agent = PlannerAgent(self.fixture(2), self.clock)
        records = []
        with self.CASES.open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                agent.reset_context()
                p = agent.advise(row["utterance"])
                target = p.event or p.before
                at = target.begin.strftime("%Y-%m-%d %H:%M") if target else "-"
                ok = row["rule"] == p.code and at == row["at"] and p.writable == (row["at"] != "-")
                records.append(
                    {
                        **row,
                        "actual": p.code,
                        "actual_at": at,
                        "writable": int(p.writable),
                        "pass": int(ok),
                    }
                )
        self.csv_file(self.output / "rules.csv", records)
        return {
            "cases": len(records),
            "pass": sum(x["pass"] for x in records),
            "codes": len({x["actual"] for x in records}),
            "no_write": sum(not x["writable"] for x in records),
            "unexpected_writes": agent.store.snapshot().version - 1,
        }

    @staticmethod
    def stats(samples):
        values = sorted(samples)
        return {
            "n": len(values),
            "median_ms": round(statistics.median(values), 3),
            "p95_ms": round(values[math.ceil(0.95 * len(values)) - 1], 3),
            "max_ms": round(values[-1], 3),
        }

    def bench(self, count):
        """实验 A：历史分布下的快照重建 vs 版本复用配对基准（同条件测量）。"""
        all_rows = []
        report = []
        for size in (50, 500, 2000):
            fresh = self.fixture(size)
            agents = {"rebuild": PlannerAgent(fresh, self.clock)}
            fresh.reuse = False
            agents["reuse"] = PlannerAgent(SQLiteStore(fresh.path, self.clock), self.clock)
            steps = {k: [] for k in agents}
            for index in range(-10, count):
                query = self.UTTERANCES[index % len(self.UTTERANCES)]
                equal = set()
                for mode in list(agents)[:: (-1 if index % 2 else 1)]:
                    agent = agents[mode]
                    agent.reset_context()
                    start = perf_counter_ns()
                    p = agent.advise(query)
                    ms = (perf_counter_ns() - start) / 1e6
                    equal.add((p.code, p.action, p.event.begin if p.event else None, p.evidence))
                    if index >= 0:
                        steps[mode].append(ms)
                        all_rows.append(
                            {
                                "mode": mode,
                                "events": size,
                                "notes": size // 5,
                                "pair": index + 1,
                                "input": query,
                                "rule": p.code,
                                "ms": f"{ms:.6f}",
                            }
                        )
                if len(equal) != 1:
                    raise AssertionError("两种读取策略结果不一致")
            for k, v in steps.items():
                report.append({"mode": k, "events": size, "notes": size // 5, **self.stats(v)})
        self.csv_file(self.output / "latency.csv", all_rows)
        return report

    def bench_density(self, count):
        """实验 B：总库 2000 条下，目标日高密度（5/20/50/100 项）对排程与冲突扫描的伸缩性。"""
        all_rows = []
        summary = []
        for target_n in (5, 20, 50, 100):
            store = self.density_fixture(target_n, total=2000)
            agent = PlannerAgent(store, self.clock)
            samples = []
            for idx in range(-10, count):
                agent.reset_context()
                t0 = perf_counter_ns()
                p = agent.advise("明天上午8点安排高密测试讨论，持续30分钟")
                ms = (perf_counter_ns() - t0) / 1e6
                if idx >= 0:
                    samples.append(ms)
                    all_rows.append(
                        {
                            "target_day_events": target_n,
                            "total_events": 2000,
                            "round": idx + 1,
                            "code": p.code,
                            "ms": f"{ms:.6f}",
                        }
                    )
            summary.append({"target_day_events": target_n, "total_events": 2000, **self.stats(samples)})
        self.csv_file(self.output / "density.csv", all_rows)
        return summary

    def bench_mixed_workload(self, count):
        """实验 C：2000/400 规模下不同写操作占比（0%/10%/30%/50%）的缓存命中率与时延退化。"""
        all_rows = []
        summary = []
        for write_pct in (0, 10, 30, 50):
            store = self.fixture(2000, tag=f"mixed_{write_pct}")
            agent = PlannerAgent(store, self.clock)
            # 先预热建立初始版本缓存
            agent.advise("明天下午两点安排小组讨论")
            samples = []
            read_hits = 0
            read_total = 0
            expected_ver = store.snapshot().version
            base_day = datetime(2027, 2, 1, 9, 0)
            stride = int(round(100 / write_pct)) if write_pct else 0
            for idx in range(count):
                is_write = bool(write_pct) and (idx % stride == 0)
                if is_write:
                    ev = Event(f"混合写{idx}", base_day + timedelta(days=idx // 4, hours=2 * (idx % 4)), 45)
                    plan = Proposal("MANUAL_INSERT", "新增", "", (), expected_ver, ev, action=Action.INSERT)
                    t0 = perf_counter_ns()
                    store.apply(plan)
                    ms = (perf_counter_ns() - t0) / 1e6
                    expected_ver += 1
                    op = "write"
                else:
                    read_total += 1
                    if store._last is not None and store._last.version == expected_ver:
                        read_hits += 1
                    t0 = perf_counter_ns()
                    agent.reset_context()
                    agent.advise(self.UTTERANCES[idx % len(self.UTTERANCES)])
                    ms = (perf_counter_ns() - t0) / 1e6
                    op = "read"
                samples.append(ms)
                all_rows.append(
                    {
                        "write_pct": write_pct,
                        "step": idx + 1,
                        "op": op,
                        "ms": f"{ms:.6f}",
                    }
                )
            summary.append(
                {
                    "write_pct": write_pct,
                    "read_ops": read_total,
                    "write_ops": count - read_total,
                    "cache_hit_rate": round(read_hits / read_total, 4) if read_total else 0.0,
                    **self.stats(samples),
                }
            )
        self.csv_file(self.output / "mixed_workload.csv", all_rows)
        return summary

    def bench_search(self, count):
        """实验 D：离线知识库检索开销（FTS5+BM25 vs 词法回退，400 与 2000 条原文规模）。"""
        all_rows = []
        summary = []
        queries = ("主题编号K0015", "实验草稿", "教学备忘", "阶段总结", "教务通知")
        for note_count in (400, 2000):
            for enable_fts in (True, False):
                mode = "fts5-bm25" if enable_fts else "lexical-fallback"
                store = SQLiteStore(
                    self.root / f"search_{note_count}_{mode}.db", self.clock, enable_fts=enable_fts
                )
                notes = tuple(
                    Note(
                        f"教务通知{i}",
                        f"第{i}号教学备忘：周五前提交实验草稿与阶段总结，主题编号K{i:04d}。",
                        self.BASE - timedelta(hours=i),
                    )
                    for i in range(note_count)
                )
                store.merge(Batch(0, (), notes))
                samples = []
                rounds = min(count, 100)
                for idx in range(-10, rounds):
                    q = queries[idx % len(queries)]
                    t0 = perf_counter_ns()
                    hits = store.search_notes(q, limit=5)
                    ms = (perf_counter_ns() - t0) / 1e6
                    if idx >= 0:
                        samples.append(ms)
                        all_rows.append(
                            {
                                "notes": note_count,
                                "mode": mode,
                                "round": idx + 1,
                                "query": q,
                                "hits": len(hits),
                                "ms": f"{ms:.6f}",
                            }
                        )
                summary.append({"notes": note_count, "mode": mode, **self.stats(samples)})
        self.csv_file(self.output / "search_bench.csv", all_rows)
        return summary

    def commit_time(self, count):
        store = self.fixture(200)
        agent = PlannerAgent(store, self.clock)
        timings = []
        for i in range(-5, count):
            agent.reset_context()
            p = agent.advise("明天下午两点安排临时会议")
            if p.code != "ALTERNATIVE":
                raise AssertionError("复原失败")
            t = perf_counter_ns()
            receipt = agent.confirm(p)
            state = store.snapshot()
            log = store.changes(1)
            ms = (perf_counter_ns() - t) / 1e6
            if receipt.event not in state.events or log[0].token != p.token:
                raise AssertionError("回读不一致")
            if i >= 0:
                timings.append({"round": i + 1, "ms": round(ms, 6)})
            agent.confirm(agent.advise("撤销"))
        self.csv_file(self.output / "writes.csv", timings)
        return self.stats([v["ms"] for v in timings])

    def run(self, count):
        results = {
            "version": "1.3.0",
            "command": "python -m tools.evaluate " + " ".join(sys.argv[1:]),
            "python": platform.python_version(),
            "os": platform.system() + " " + platform.release(),
            "processor": platform.processor(),
            "sqlite": sqlite3.sqlite_version,
            "anchor": str(self.BASE),
            "decision": self.playback(),
            "latency": self.bench(count),
            "density": self.bench_density(count),
            "mixed_workload": self.bench_mixed_workload(count),
            "search": self.bench_search(count),
            "write_and_verify": self.commit_time(max(30, count // 2)),
        }
        content = json.dumps(results, ensure_ascii=False, indent=2)
        (self.output / "summary.json").write_text(content, encoding="utf-8")
        print(content)
        if results["decision"]["pass"] != results["decision"]["cases"]:
            raise SystemExit(1)

    @classmethod
    def main(cls):
        parser = argparse.ArgumentParser()
        parser.add_argument("--out", type=Path, default=Path("build/results"))
        parser.add_argument("--n", type=int, default=200)
        args = parser.parse_args()
        if not 20 <= args.n <= 5000:
            parser.error("n must be between 20 and 5000")
        with TemporaryDirectory() as tmp:
            cls(args.out, Path(tmp)).run(args.n)


if __name__ == "__main__":
    Evaluation.main()
