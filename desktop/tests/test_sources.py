"""通知派生日程的来源标识与重复导入。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.agent.engine import PlannerAgent
from xixu.bridge import BackupExchange
from xixu.demo import SampleWeek
from xixu.domain import Note
from xixu.store import SQLiteStore


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "export.json"
        clock = SampleWeek.clock()
        self.target = SQLiteStore(self.path.with_suffix(".db"), clock)
        source = SQLiteStore(self.path.with_name("source.db"), clock)
        SampleWeek.load(source)
        agent = PlannerAgent(source, clock)
        self.note = max(
            (n for n in source.snapshot().notes if n.title == "开题材料"), key=lambda n: n.posted
        )
        plan = agent.advise(source=self.note.uid)
        self.event = plan.event
        agent.confirm(plan)
        self.bridge = BackupExchange()
        self.bridge.export(self.path, source.snapshot(), SampleWeek.EPOCH.date())
        self.raw = json.loads(self.path.read_text(encoding="utf8"))

    def preview(self):
        self.path.write_text(json.dumps(self.raw), encoding="utf8")
        return self.bridge.preview(self.path, self.target.snapshot())

    def test_roundtrip_with_real_reference(self):
        self.target.merge(self.preview())
        stored = next(e for e in self.target.snapshot().events if e.uid == self.event.uid)
        self.assertEqual(stored.source, self.note.uid)
        self.assertEqual(self.target.snapshot().note(stored.source), self.note)
        again = self.preview()
        self.assertEqual((len(again.notes), len(again.events), len(again.skipped)), (0, 0, 16))

    def test_local_duplicate_remaps_id(self):
        local = Note(self.note.title, self.note.body, self.note.posted)
        self.target.save_note(local, 0)
        self.target.merge(self.preview())
        restored = next(e for e in self.target.snapshot().events if e.uid == self.event.uid)
        self.assertEqual(restored.source, local.uid)

    def test_missing_or_ambiguous_source_is_not_invented(self):
        for case in ("missing", "attachment", "conflict", "invalid"):
            with self.subTest(case=case):
                self.raw = json.loads(self.path.read_text(encoding="utf8"))
                original = json.dumps(self.raw)
                row = next(n for n in self.raw["notes"] if n["id"] == self.note.uid)
                if case == "missing":
                    self.raw["notes"].remove(row)
                elif case == "attachment":
                    row["images"] = ["sample"]
                elif case == "conflict":
                    self.raw["notes"].append(dict(row, text="另一条通知"))
                else:
                    next(e for e in self.raw["tasks"] if e["id"] == self.event.uid)[
                        "xixuSource"
                    ] = []
                batch = self.preview()
                self.path.write_text(original, encoding="utf8")
                self.assertNotIn(self.event.uid, [e.uid for e in batch.events])
                self.assertTrue(any("来源" in s for s in batch.skipped))
                self.assertEqual(self.target.snapshot().version, 0)

    def test_local_id_collision_never_attaches_to_unrelated_note(self):
        self.target.save_note(Note("其他", "不同正文", self.note.posted, self.note.uid), 0)
        self.assertNotIn(self.event.uid, [e.uid for e in self.preview().events])

    def test_legacy_without_reference_is_readable(self):
        for row in self.raw["tasks"]:
            row.pop("xixuSource", None)
        batch = self.preview()
        self.assertEqual(len(batch.events), 12)
        self.assertTrue(all(e.source is None for e in batch.events))
