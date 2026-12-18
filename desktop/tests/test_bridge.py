import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.bridge import BackupExchange
from xixu.demo import SampleWeek
from xixu.domain import Kind, Note, Problem, Stale
from xixu.store import SQLiteStore


class BridgeTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        self.store = SQLiteStore(self.folder / "data.db", SampleWeek.clock())
        self.bridge = BackupExchange()
        self.path = self.folder / "backup.json"
        self.data = {"format": "xixu-backup", "schemaVersion": 10, "tasks": [], "notes": []}

    def read(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return self.bridge.preview(self.path, self.store.snapshot())

    def test_round_trip(self):
        sample = SQLiteStore(self.folder / "other.db", SampleWeek.clock())
        SampleWeek.load(sample)
        expected = sample.snapshot()
        self.bridge.export(self.path, expected, date(2026, 12, 14))
        batch = self.bridge.preview(self.path, self.store.snapshot())
        self.assertFalse(batch.skipped)
        self.store.merge(batch)
        result = self.store.snapshot()
        self.assertEqual(result.events, expected.events)
        self.assertEqual(result.notes, expected.notes)
        second = self.bridge.preview(self.path, result)
        self.assertEqual((len(second.events), len(second.notes), len(second.skipped)), (0, 0, 15))
        with self.assertRaises(FileExistsError):
            self.bridge.export(self.path, expected, date.today())

    def test_week_expansion_and_cancellation(self):
        row = {
            "course": "abc",
            "day": 1,
            "block": 0,
            "weeks": [1, 2, 3],
            "room": "A",
            "cancelledDates": ["2026-09-08"],
        }
        self.data.update(
            termStart="2026-08-31",
            courses=[{"id": "abc", "name": "实验"}],
            lessons=[row, dict(row, dateOverride="2026-09-09", period="3-4")],
        )
        b = self.read()
        self.assertEqual([e.begin.day for e in b.events], [1, 15, 9])
        self.assertEqual(b.events[2].slot, "10:15–11:40")
        self.assertEqual(b.events[2].kind, Kind.COURSE)

    def test_preview_skips_bad_data(self):
        self.data["notes"] = [
            None,
            {"id": "bad", "images": ["img"]},
            {"id": "1", "title": "通知", "text": "今天交报告", "createdAt": "2026-12-14T09:45:00"},
        ]
        self.data["tasks"] = [{"repeat": "week"}, {}]
        batch = self.read()
        self.assertEqual((len(batch.notes), len(batch.skipped)), (1, 4))
        self.assertEqual(self.store.snapshot().version, 0)
        self.store.save_note(Note("插入", "另一条", SampleWeek.EPOCH), 0)
        with self.assertRaises(Stale):
            self.store.merge(batch)

    def test_invalid_calendar_header_and_rows(self):
        row = {"course": "abc", "day": 1, "block": 0, "weeks": [1, 2], "room": "A"}
        self.data.update(
            termStart="2026-09-01", courses=[{"id": "abc", "name": "实验"}], lessons=[row]
        )
        with self.assertRaises(Problem):
            self.read()
        self.data.update(
            termStart="2026-08-31",
            lessons=[
                dict(row, block=-1),
                dict(row, period="1-23"),
                dict(row, day=7),
                dict(row, cancelledDates=["2026-09-01", "2026-09-08"]),
            ],
        )
        self.assertEqual(len(self.read().skipped), 4)

    def test_invalid_note_and_task_fields(self):
        base = {"id": "n", "title": "主题", "text": "正文", "createdAt": "2026-12-14T08:35:00"}
        self.data.update(
            notes=[dict(base, text=1), dict(base, id=""), dict(base, createdAt="")],
            tasks=[{"type": "unknown", "done": False}],
        )
        self.assertEqual(len(self.read().skipped), 4)
        self.data["notes"] = None
        with self.assertRaises(Problem):
            self.read()

    def test_export_cap_and_read_cap_preserve_target(self):
        SampleWeek.load(self.store)

        class Tiny(BackupExchange):
            MAX_BYTES = 100

        with self.assertRaises(Problem):
            Tiny.export(self.path, self.store.snapshot(), date.today())
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"x" * 120)
        with self.assertRaises(Problem):
            Tiny().preview(self.path, self.store.snapshot())
        self.assertEqual(self.path.stat().st_size, 120)

    def test_future_schema_rejected(self):
        self.data.update(schemaVersion=11)
        with self.assertRaises(Problem):
            self.read()

    def test_malformed_file(self):
        for raw in ("{}", "[1]", "not json"):
            self.path.write_text(raw, encoding="utf-8")
            with self.assertRaises(Problem):
                self.bridge.preview(self.path, self.store.snapshot())

    def test_optional_settings_missing_room_exam_and_invalid_periods(self):
        # scheduleSettings=null 与缺少 room 的合法课程不应被静默丢弃
        self.data.update(
            termStart="2026-08-31",
            scheduleSettings=None,
            courses=[{"id": "c1", "name": "软件工程"}],
            lessons=[
                {"course": "c1", "day": 0, "block": 0, "weeks": [1, 21]},
                {"course": "c1", "day": 1, "block": 1, "weeks": [1], "room": None},
                {"course": "c1", "day": 2, "block": 0, "weeks": [26]},
            ],
            tasks=[
                {
                    "id": "ex1",
                    "title": "数据结构期末考试",
                    "type": "exam",
                    "date": "2026-12-20",
                    "time": "09:00",
                    "done": False,
                    "location": "C201",
                },
                {
                    "id": "ex2",
                    "title": "无时间考试",
                    "type": "exam",
                    "date": "2026-12-21",
                    "done": False,
                },
            ],
        )
        batch = self.read()
        self.assertEqual(len(batch.events), 4)
        exam = next(e for e in batch.events if e.title == "数据结构期末考试")
        self.assertEqual((exam.minutes, exam.place, exam.kind), (120, "C201", Kind.MEETING))
        self.assertEqual(len(batch.skipped), 2)
        self.assertTrue(any("周次" in s for s in batch.skipped))
        self.assertTrue(any("考试" in s for s in batch.skipped))
        # 非法 periods（结束早于开始）应给出明确配置错误
        self.data["scheduleSettings"] = {"periods": [{"start": "10:00", "end": "09:00"}]}
        with self.assertRaises(Problem):
            self.read()
