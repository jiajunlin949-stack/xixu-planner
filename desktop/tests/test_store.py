import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from xixu.domain import Action, Batch, Clock, Event, Note, Problem, Proposal, Stale
from xixu.store import SQLiteStore


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.db"
        self.clock = Clock(datetime(2026, 12, 14, 9))
        self.store = SQLiteStore(self.path, self.clock)
        self.event = Event("日程 A", self.clock.now())
        self.proposal = Proposal("CREATE", "新增", "", (), 0, self.event, action=Action.INSERT)

    def test_restart_and_idempotency(self):
        first = self.store.apply(self.proposal)
        new = SQLiteStore(self.path, self.clock)
        again = new.apply(self.proposal)
        self.assertEqual((first.version, again.version, again.repeated), (1, 1, True))
        self.assertEqual(new.snapshot().events, (self.event,))
        self.assertEqual(len(new.changes()), 1)

    def test_racing_same_token(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(self.store.apply, [self.proposal] * 8))
        self.assertEqual(sum(not v.repeated for v in values), 1)
        self.assertEqual(len(self.store.changes()), 1)
        self.assertEqual({v.version for v in values}, {1})
        self.assertEqual(SQLiteStore(self.path, self.clock).snapshot().events, (self.event,))

    def test_stale_preview_after_note(self):
        self.store.save_note(Note("临时", "已改期", self.clock.now()), 0)
        with self.assertRaises(Stale):
            self.store.apply(self.proposal)

    def test_replay_different_payload(self):
        self.store.apply(self.proposal)
        with self.assertRaises(Stale):
            self.store.apply(replace(self.proposal, event=replace(self.event, title="另一件")))

    def test_write_guard(self):
        for proposal in [
            replace(self.proposal, action=Action.READ),
            replace(self.proposal, token="   "),
            replace(self.proposal, event=None),
            replace(self.proposal, action=Action.RESTORE),
        ]:
            with self.assertRaises(Problem):
                self.store.apply(proposal)
        self.assertEqual(self.store.snapshot().version, 0)

    def test_batch_rolls_back_note_and_event(self):
        batch = Batch(
            0, (self.event, Event("B", self.clock.now())), (Note("通知", "正文", self.clock.now()),)
        )
        with self.assertRaises(Problem):
            self.store.merge(batch)
        state = self.store.snapshot()
        self.assertEqual((state.version, state.events, state.notes), (0, (), ()))

    def test_transactional_journal_on_trigger_failure(self):
        db = sqlite3.connect(self.path)
        db.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON journal BEGIN SELECT RAISE(ABORT, 'fail'); END;"
        )
        db.close()
        with self.assertRaises(Problem):
            self.store.apply(self.proposal)
        self.assertEqual(self.store.snapshot().events, ())
        self.assertEqual(self.store.snapshot().version, 0)

    def test_orphan_reference_rejected(self):
        with self.assertRaises(Problem):
            self.store.apply(replace(self.proposal, event=replace(self.event, source="unknown")))
        self.assertFalse(self.store.changes())

    def test_same_version_reuses_immutable_view(self):
        first = self.store.snapshot()
        self.assertIs(first, self.store.snapshot())
        self.store.reuse = False
        self.assertIsNot(first, self.store.snapshot())

    def test_external_session_invalidates_read_cache(self):
        initial = self.store.snapshot()
        competitor = SQLiteStore(self.path, self.clock)
        competitor.apply(self.proposal)
        now = self.store.snapshot()
        self.assertGreater(now.version, initial.version)
        self.assertEqual(now.events, (self.event,))
        self.assertEqual(initial.events, ())

    def test_consistent_backup(self):
        self.store.apply(self.proposal)
        backup = self.path.with_name("copy.db")
        self.store.backup(backup)
        self.assertEqual(SQLiteStore(backup, self.clock).snapshot(), self.store.snapshot())
        with self.assertRaises(FileExistsError):
            self.store.backup(backup)

    def test_noop_update_rejected_without_version_bump(self):
        self.store.apply(self.proposal)
        noop = Proposal(
            "MANUAL_UPDATE", "修改", "", (), 1, self.event, self.event, action=Action.UPDATE
        )
        with self.assertRaises(Problem):
            self.store.apply(noop)
        self.assertEqual(self.store.snapshot().version, 1)
        self.assertEqual(len(self.store.changes()), 1)

    def test_query_plans_eliminate_temp_btree_and_preserve_stable_order(self):
        t = self.clock.now()
        n1 = Note("同刻通知", "第一条正文", t, "u1")
        n2 = Note("同刻通知", "第二条正文", t, "u2")
        self.store.merge(Batch(0, (self.event,), (n1, n2)))
        con = sqlite3.connect(self.path)
        try:
            plan_ev = [
                r[3] for r in con.execute("EXPLAIN QUERY PLAN SELECT * FROM event ORDER BY begin,uid")
            ]
            plan_note = [
                r[3]
                for r in con.execute(
                    "EXPLAIN QUERY PLAN SELECT * FROM note ORDER BY posted DESC,rowid DESC"
                )
            ]
        finally:
            con.close()
        self.assertFalse(any("TEMP B-TREE" in line for line in plan_ev), plan_ev)
        self.assertFalse(any("TEMP B-TREE" in line for line in plan_note), plan_note)
        # 反向索引扫描保持与原查询一致的 (posted DESC, rowid DESC) 稳定顺序
        self.assertEqual([n.uid for n in self.store.snapshot().notes], ["u2", "u1"])

    def test_canonical_title_key_blocks_case_and_space_dups_preserving_display(self):
        e1 = Event("  English Meeting  ", self.clock.now())
        self.assertEqual(e1.title, "English Meeting")
        self.store.apply(Proposal("CREATE", "新增", "", (), 0, e1, action=Action.INSERT))
        self.assertEqual(self.store.snapshot().events[0].title, "English Meeting")
        e2 = Event("english meeting", self.clock.now())
        with self.assertRaises(Problem):
            self.store.apply(Proposal("CREATE", "新增", "", (), 1, e2, action=Action.INSERT))
        con = sqlite3.connect(self.path)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO event(uid,title,title_key,begin,minutes,kind,place,done,source) "
                    "VALUES('dup','english meeting','english meeting',?,60,'日程','',0,NULL)",
                    (self.clock.now().isoformat(timespec="minutes"),),
                )
        finally:
            con.close()

    def test_v1_to_v2_migration_backs_up_and_backfills_fts(self):
        v1 = self.path.with_name("legacy_v1.db")
        con = sqlite3.connect(v1)
        con.executescript(
            """
            CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL);
            INSERT INTO state VALUES(1, 2);
            CREATE TABLE note(uid TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, posted TEXT NOT NULL, imported TEXT NOT NULL);
            CREATE INDEX note_time ON note(posted DESC);
            CREATE TABLE event(uid TEXT PRIMARY KEY, title TEXT NOT NULL, begin TEXT NOT NULL, minutes INTEGER NOT NULL, kind TEXT NOT NULL, place TEXT NOT NULL, done INTEGER NOT NULL, source TEXT REFERENCES note(uid) ON DELETE RESTRICT, UNIQUE(title, begin));
            CREATE INDEX event_time ON event(begin, done);
            CREATE TABLE journal(seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL, digest TEXT NOT NULL, recorded TEXT NOT NULL, version INTEGER NOT NULL UNIQUE, action TEXT NOT NULL, decision TEXT NOT NULL, old TEXT, new TEXT, reverses TEXT UNIQUE REFERENCES journal(token));
            CREATE TABLE ingest(version INTEGER PRIMARY KEY, imported TEXT NOT NULL, events INTEGER NOT NULL, notes INTEGER NOT NULL, skipped INTEGER NOT NULL);
            INSERT INTO note VALUES('n1', '  开题材料 ', '周四前提交开题报告与答辩提纲', '2026-12-14T08:30:00', '2026-12-14T09:00:00');
            INSERT INTO event VALUES('e1', ' 期末汇报 ', '2026-12-16T10:00', 60, '日程', ' B203 ', 0, 'n1');
            PRAGMA user_version=1;
            """
        )
        con.close()
        migrated = SQLiteStore(v1, self.clock)
        self.assertTrue(v1.with_name("legacy_v1.db.v1.bak").is_file())
        snap = migrated.snapshot()
        self.assertEqual(snap.version, 2)
        self.assertEqual(snap.events[0].title, "期末汇报")
        self.assertEqual(snap.events[0].place, "B203")
        self.assertEqual(snap.notes[0].title, "开题材料")
        hits = migrated.search_notes("开题报告")
        self.assertEqual([h.note.uid for h in hits], ["n1"])

    def test_v1_to_v2_migration_aborts_cleanly_on_case_conflict(self):
        bad = self.path.with_name("conflict_v1.db")
        con = sqlite3.connect(bad)
        con.executescript(
            """
            CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL);
            INSERT INTO state VALUES(1, 1);
            CREATE TABLE note(uid TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, posted TEXT NOT NULL, imported TEXT NOT NULL);
            CREATE TABLE event(uid TEXT PRIMARY KEY, title TEXT NOT NULL, begin TEXT NOT NULL, minutes INTEGER NOT NULL, kind TEXT NOT NULL, place TEXT NOT NULL, done INTEGER NOT NULL, source TEXT, UNIQUE(title, begin));
            CREATE TABLE journal(seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL, digest TEXT NOT NULL, recorded TEXT NOT NULL, version INTEGER NOT NULL UNIQUE, action TEXT NOT NULL, decision TEXT NOT NULL, old TEXT, new TEXT, reverses TEXT);
            CREATE TABLE ingest(version INTEGER PRIMARY KEY, imported TEXT NOT NULL, events INTEGER NOT NULL, notes INTEGER NOT NULL, skipped INTEGER NOT NULL);
            INSERT INTO event VALUES('a', 'English Meeting', '2026-12-16T10:00', 60, '日程', '', 0, NULL);
            INSERT INTO event VALUES('b', 'english meeting', '2026-12-16T10:00', 60, '日程', '', 0, NULL);
            PRAGMA user_version=1;
            """
        )
        con.close()
        with self.assertRaises(Problem) as ctx:
            SQLiteStore(bad, self.clock)
        self.assertIn("迁移已中止", str(ctx.exception))
        self.assertTrue(bad.with_name("conflict_v1.db.v1.bak").is_file())
        check = sqlite3.connect(bad)
        try:
            self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(check.execute("SELECT count(*) FROM event").fetchone()[0], 2)
        finally:
            check.close()

    def test_delete_note_respects_references_without_cascade(self):
        n_ref = Note("课程关联通知", "明天交作业", self.clock.now())
        n_free = Note("独立临时备忘", "仅记录灵感", self.clock.now())
        ev = Event("关联作业", self.clock.now(), 60, source=n_ref.uid)
        self.store.merge(Batch(0, (ev,), (n_ref, n_free)))
        with self.assertRaises(Problem) as ctx:
            self.store.delete_note(n_ref.uid, 1)
        self.assertIn("关联作业", str(ctx.exception))
        self.assertEqual(len(self.store.snapshot().events), 1)
        self.store.delete_note(n_free.uid, 1)
        self.assertEqual([n.uid for n in self.store.snapshot().notes], [n_ref.uid])
        self.assertEqual(self.store.search_notes("独立临时备忘"), ())

    def test_corrupted_db_reports_damage_message(self):
        broken = self.path.with_name("broken.sqlite3")
        broken.write_bytes(b"not a valid sqlite file at all" * 4)
        with self.assertRaises(Problem) as ctx:
            SQLiteStore(broken, self.clock)
        self.assertIn("损坏", str(ctx.exception))
