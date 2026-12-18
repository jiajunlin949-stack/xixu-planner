"""SQLite 实现。每个读快照或原子命令拥有独立短连接，内置 FTS5 词法索引与安全回退。"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .domain import (
    Action,
    Batch,
    Change,
    Clock,
    Event,
    Note,
    NoteMatch,
    Problem,
    Proposal,
    Receipt,
    Snapshot,
    Stale,
)
from .policy import CalendarPolicy


class SQLiteStore:
    SCHEMA_VERSION = 2
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS state(
        id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL CHECK(version>=0));
    INSERT OR IGNORE INTO state VALUES(1,0);
    CREATE TABLE IF NOT EXISTS note(
        uid TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
        posted TEXT NOT NULL, imported TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS note_posted ON note(posted);
    CREATE TABLE IF NOT EXISTS event(
        uid TEXT PRIMARY KEY NOT NULL,
        title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 80),
        title_key TEXT NOT NULL CHECK(length(title_key) BETWEEN 1 AND 80),
        begin TEXT NOT NULL, minutes INTEGER NOT NULL, kind TEXT NOT NULL,
        place TEXT NOT NULL, done INTEGER NOT NULL CHECK(done IN(0,1)),
        source TEXT REFERENCES note(uid) ON DELETE RESTRICT,
        CHECK((kind='截止' AND minutes=0) OR (kind IN('日程','课程') AND minutes BETWEEN 1 AND 840)),
        UNIQUE(title_key,begin));
    CREATE INDEX IF NOT EXISTS event_begin_uid ON event(begin,uid);
    CREATE TABLE IF NOT EXISTS journal(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL, digest TEXT NOT NULL,
        recorded TEXT NOT NULL, version INTEGER NOT NULL UNIQUE,
        action TEXT NOT NULL, decision TEXT NOT NULL, old TEXT, new TEXT,
        reverses TEXT UNIQUE REFERENCES journal(token),
        CHECK(old IS NOT NULL OR new IS NOT NULL));
    CREATE TABLE IF NOT EXISTS ingest(
        version INTEGER PRIMARY KEY, imported TEXT NOT NULL, events INTEGER NOT NULL,
        notes INTEGER NOT NULL, skipped INTEGER NOT NULL);
    PRAGMA user_version=2;
    """
    FTS_SCHEMA = """
    CREATE VIRTUAL TABLE IF NOT EXISTS note_fts USING fts5(
        title, body, content='note', content_rowid='rowid', tokenize='trigram');
    CREATE TRIGGER IF NOT EXISTS note_ai AFTER INSERT ON note BEGIN
        INSERT INTO note_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
    END;
    CREATE TRIGGER IF NOT EXISTS note_ad AFTER DELETE ON note BEGIN
        INSERT INTO note_fts(note_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
    END;
    CREATE TRIGGER IF NOT EXISTS note_au AFTER UPDATE ON note BEGIN
        INSERT INTO note_fts(note_fts, rowid, title, body) VALUES ('delete', old.rowid, old.title, old.body);
        INSERT INTO note_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
    END;
    """
    QUERY_SPLIT = re.compile(r"[\s,，。；;、！？!?：:（）()【】\[\]「」《》\"'`*+~^|\\/]+")
    STOP_CHUNKS = re.compile(
        r"请问|帮我|给我|查一下|找一下|搜一下|看一下|有什么|是什么|怎么说|哪里|哪儿|哪些|如何|怎么|什么|关于|笔记里|资料里|原文里|通知里|里面|里边|老师|让我|叫我|说要|的|了|吗|呢|呀|啊"
    )

    def __init__(self, location: Path, clock: Clock, *, enable_fts: bool = True):
        self.path = location
        self.clock = clock
        # 仅缓存本进程最后一次完整、不可变的快照。跨实例写入同样递增版本。
        self.reuse = True
        self._last: Snapshot | None = None
        self._allow_fts = enable_fts
        self.fts_enabled = False
        location.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _initialize(self) -> None:
        with self._connection() as db:
            ver = db.execute("PRAGMA user_version").fetchone()[0]
            if ver > self.SCHEMA_VERSION:
                raise Problem("数据库来自更新版本，请用较新的汐序打开。")
            db.execute("PRAGMA journal_mode=WAL")
            if ver == 1:
                self._migrate_v1_to_v2(db)
            elif ver == 0:
                db.executescript(self.SCHEMA)
            else:
                db.execute("CREATE INDEX IF NOT EXISTS note_posted ON note(posted)")
                db.execute("CREATE INDEX IF NOT EXISTS event_begin_uid ON event(begin,uid)")
            self._ensure_fts(db)

    def _backup_before_migration(self, db: sqlite3.Connection) -> Path:
        base = self.path.with_name(f"{self.path.name}.v1.bak")
        target = base
        idx = 1
        while target.exists():
            target = self.path.with_name(f"{self.path.name}.v1.{idx}.bak")
            idx += 1
        out = sqlite3.connect(target)
        try:
            db.backup(out)
        finally:
            out.close()
        return target

    def _migrate_v1_to_v2(self, db: sqlite3.Connection) -> None:
        """从 v1 迁移至 v2：先完整备份、检测大小写/空白冲突，任何异常原子回滚。"""
        backup_path = self._backup_before_migration(db)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN IMMEDIATE")
        try:
            rows = db.execute("SELECT uid,title,begin,minutes,kind,place,done,source FROM event").fetchall()
            seen: dict[tuple[str, str], str] = {}
            conflicts: list[str] = []
            cleaned = []
            for r in rows:
                t = r["title"].strip()
                key = Event.canonical_title(t)
                sig = (key, r["begin"])
                if sig in seen:
                    conflicts.append(f"「{seen[sig]}」与「{t}」({r['begin']})")
                else:
                    seen[sig] = t
                cleaned.append(
                    (r["uid"], t, key, r["begin"], r["minutes"], r["kind"], r["place"].strip(), r["done"], r["source"])
                )
            if conflicts:
                raise Problem(
                    f"旧库存在规范化后重复的同时间事项：{conflicts[0]}。迁移已中止，原库与备份（{backup_path.name}）均已保留。"
                )
            db.execute(
                """CREATE TABLE event_v2(
                    uid TEXT PRIMARY KEY NOT NULL,
                    title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 80),
                    title_key TEXT NOT NULL CHECK(length(title_key) BETWEEN 1 AND 80),
                    begin TEXT NOT NULL, minutes INTEGER NOT NULL, kind TEXT NOT NULL,
                    place TEXT NOT NULL, done INTEGER NOT NULL CHECK(done IN(0,1)),
                    source TEXT REFERENCES note(uid) ON DELETE RESTRICT,
                    CHECK((kind='截止' AND minutes=0) OR (kind IN('日程','课程') AND minutes BETWEEN 1 AND 840)),
                    UNIQUE(title_key,begin))"""
            )
            db.executemany(
                "INSERT INTO event_v2(uid,title,title_key,begin,minutes,kind,place,done,source) VALUES(?,?,?,?,?,?,?,?,?)",
                cleaned,
            )
            db.execute("DROP TABLE event")
            db.execute("ALTER TABLE event_v2 RENAME TO event")
            db.execute("CREATE INDEX IF NOT EXISTS event_begin_uid ON event(begin,uid)")
            db.execute("DROP INDEX IF EXISTS note_time")
            db.execute("CREATE INDEX IF NOT EXISTS note_posted ON note(posted)")
            db.execute("UPDATE note SET title = trim(title) WHERE title != trim(title)")
            db.execute(f"PRAGMA user_version={self.SCHEMA_VERSION}")
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.execute("PRAGMA foreign_keys=ON")

    def _ensure_fts(self, db: sqlite3.Connection) -> None:
        if not self._allow_fts:
            self.fts_enabled = False
            return
        try:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='note_fts'"
            ).fetchone()
            db.executescript(self.FTS_SCHEMA)
            note_count = db.execute("SELECT count(*) FROM note").fetchone()[0]
            if not exists and note_count > 0:
                db.execute("INSERT INTO note_fts(note_fts) VALUES('rebuild')")
            elif note_count > 0:
                fts_count = db.execute("SELECT count(*) FROM note_fts").fetchone()[0]
                if fts_count != note_count:
                    db.execute("INSERT INTO note_fts(note_fts) VALUES('rebuild')")
            self.fts_enabled = True
        except sqlite3.OperationalError:
            self.fts_enabled = False

    def rebuild_search_index(self) -> bool:
        """显式重建 FTS5 全文索引；若当前运行库不支持 FTS5，返回 False 且不影响基础功能。"""
        if not self._allow_fts:
            self.fts_enabled = False
            return False
        with self._connection(True) as db:
            try:
                db.execute("INSERT INTO note_fts(note_fts) VALUES('rebuild')")
                self.fts_enabled = True
                return True
            except sqlite3.OperationalError:
                self.fts_enabled = False
                return False

    @staticmethod
    def _classify_sqlite_error(err: sqlite3.Error) -> Problem:
        msg = str(err).casefold()
        if isinstance(err, sqlite3.IntegrityError):
            return Problem("数据违反唯一性或来源引用约束，本次更改已回滚。")
        if any(
            token in msg
            for token in (
                "not a database",
                "malformed",
                "corrupt",
                "file is encrypted",
                "database disk image",
            )
        ):
            return Problem("资料文件可能已损坏或格式无效，请保留原文件并从完整备份恢复。")
        if isinstance(err, sqlite3.OperationalError):
            return Problem("数据库忙或没有写入权限，请关闭占用窗口并检查磁盘与目录权限后重试。")
        return Problem("资料读取或保存失败，请检查文件状态后重试。")

    @contextmanager
    def _connection(self, writing: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=4, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if writing:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.commit()
        except sqlite3.Error as err:
            if db.in_transaction:
                db.rollback()
            raise self._classify_sqlite_error(err) from err
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _version(db: sqlite3.Connection) -> int:
        return db.execute("SELECT version FROM state WHERE id=1").fetchone()[0]

    def _guard(self, db: sqlite3.Connection, version: int) -> None:
        if self._version(db) != version:
            raise Stale("预览之后资料发生了变化。本次没有写入，请按新日程重新核对。")

    @staticmethod
    def _bump(db: sqlite3.Connection) -> None:
        db.execute("UPDATE state SET version=version+1 WHERE id=1")

    @staticmethod
    def _events(db: sqlite3.Connection) -> tuple[Event, ...]:
        return tuple(
            Event.from_record(dict(r)) for r in db.execute("SELECT * FROM event ORDER BY begin,uid")
        )

    @staticmethod
    def _notes(db: sqlite3.Connection) -> tuple[Note, ...]:
        return tuple(
            Note(r["title"], r["body"], datetime.fromisoformat(r["posted"]), r["uid"])
            for r in db.execute("SELECT * FROM note ORDER BY posted DESC,rowid DESC")
        )

    @staticmethod
    def _pack(event: Event | None) -> str | None:
        return json.dumps(event.record(), ensure_ascii=False) if event else None

    @staticmethod
    def _unpack(value: str | None) -> Event | None:
        return Event.from_record(json.loads(value)) if value else None

    def _history(
        self, db: sqlite3.Connection, limit: int, undoable: bool = False
    ) -> tuple[Change, ...]:
        query = """SELECT a.*, b.token AS reversal FROM journal a
        LEFT JOIN journal b ON a.token=b.reverses """
        if undoable:
            query += "WHERE a.reverses IS NULL AND b.token IS NULL "
        rows = db.execute(query + "ORDER BY a.seq DESC LIMIT ?", (limit,))
        return tuple(
            Change(
                r["token"],
                datetime.fromisoformat(r["recorded"]),
                Action(r["action"]),
                r["decision"],
                self._unpack(r["old"]),
                self._unpack(r["new"]),
                bool(r["reversal"]),
            )
            for r in rows
        )

    def changes(self, count: int = 100) -> tuple[Change, ...]:
        with self._connection() as db:
            return self._history(db, count)

    def snapshot(self) -> Snapshot:
        with self._connection() as db:
            db.execute("BEGIN")
            version = self._version(db)
            previous = self._last
            if self.reuse and previous is not None and previous.version == version:
                return previous
            latest = self._history(db, 1, True)
            state = Snapshot(
                version, self._events(db), self._notes(db), latest[0] if latest else None
            )
            if self.reuse:
                self._last = state
            return state

    @classmethod
    def _query_terms(cls, query: str) -> tuple[str, tuple[str, ...]]:
        clean = unicodedata.normalize("NFKC", query).strip()
        if not clean:
            return "", ()
        raw_parts = [p for p in cls.QUERY_SPLIT.split(clean) if p]
        if not raw_parts:
            return "", ()
        terms: list[str] = []
        for part in raw_parts:
            if part not in terms:
                terms.append(part)
            reduced = cls.STOP_CHUNKS.sub(" ", part)
            for chunk in reduced.split():
                if len(chunk) >= 2 and chunk not in terms:
                    terms.append(chunk)
        return " ".join(raw_parts), tuple(terms)

    @staticmethod
    def _fts_literal(term: str) -> str:
        return '"' + term.replace('"', '""') + '"'

    @staticmethod
    def _excerpt(note: Note, terms: tuple[str, ...], width: int = 72) -> str:
        text = note.body.replace("\n", " ")
        low = text.casefold()
        hit = -1
        for term in sorted(terms, key=len, reverse=True):
            pos = low.find(term.casefold())
            if pos >= 0:
                hit = pos
                break
        if hit < 0:
            return text[:width] + ("…" if len(text) > width else "")
        start = max(0, hit - 14)
        end = min(len(text), start + width)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(text) else ""
        return prefix + text[start:end] + suffix

    @staticmethod
    def _like_escape(term: str) -> str:
        return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def _fts_query(
        self, db: sqlite3.Connection, expr: str, limit: int
    ) -> list[tuple[Note, str, float]]:
        sql = """
            SELECT n.uid, n.title, n.body, n.posted,
                   bm25(note_fts, 10.0, 1.0) AS rank,
                   snippet(note_fts, 1, '「', '」', '…', 20) AS snip
            FROM note_fts
            JOIN note n ON n.rowid = note_fts.rowid
            WHERE note_fts MATCH ?
            ORDER BY rank ASC, n.posted DESC, n.rowid DESC
            LIMIT ?
        """
        rows = db.execute(sql, (expr, limit)).fetchall()
        out = []
        for r in rows:
            note = Note(r["title"], r["body"], datetime.fromisoformat(r["posted"]), r["uid"])
            snip = (r["snip"] or note.body.replace("\n", " ")[:72]).replace("\n", " ")
            out.append((note, snip, float(r["rank"])))
        return out

    def search_notes(self, query: str, limit: int = 5) -> tuple[NoteMatch, ...]:
        """离线词法检索：优先 SQLite FTS5 trigram + BM25，短词/无扩展时可靠回退。"""
        if limit <= 0:
            return ()
        normalized, terms = self._query_terms(query)
        if not normalized or not terms:
            return ()
        long_terms = [t for t in terms if len(t) >= 3]
        with self._connection() as db:
            if self.fts_enabled and long_terms:
                try:
                    # 1) 完整短语优先（多词时用 AND 保证精确度）
                    primary = (
                        self._fts_literal(normalized)
                        if len(normalized) >= 3 and " " not in normalized
                        else " AND ".join(self._fts_literal(t) for t in long_terms[:6])
                    )
                    hits = self._fts_query(db, primary, limit)
                    if not hits and len(long_terms) > 1:
                        hits = self._fts_query(
                            db, " OR ".join(self._fts_literal(t) for t in long_terms[:8]), limit
                        )
                    if not hits:
                        # 仅对自然语言长句（>=6 字）切出 3-gram 片段作宽召回，避免短标题误命中相似词
                        shingles: list[str] = []
                        for t in long_terms:
                            if len(t) >= 6:
                                for i in range(len(t) - 2):
                                    g = t[i : i + 3]
                                    if g not in shingles:
                                        shingles.append(g)
                        if shingles:
                            hits = self._fts_query(
                                db, " OR ".join(self._fts_literal(g) for g in shingles[:12]), limit
                            )
                    if hits:
                        return tuple(
                            NoteMatch(note, snip, round(-score, 4), "fts5-bm25")
                            for note, snip, score in hits
                        )
                except sqlite3.OperationalError:
                    pass
            # 回退路径：处理 1-2 字中文短词、特殊符号或无 FTS5 环境，保持参数化安全查询
            return self._lexical_fallback(db, normalized, terms, limit)

    def _lexical_fallback(
        self, db: sqlite3.Connection, normalized: str, terms: tuple[str, ...], limit: int
    ) -> tuple[NoteMatch, ...]:
        clauses = []
        params: list[str] = []
        search_tokens = list(terms[:8])
        # 对纯中文段补充 2 字词窗、对混合中英文段提取完整英文/编号词元（绝不把英文词拆成 2 字符碎片）
        reduced_terms = [t for t in terms[1:] if len(t) >= 2]
        expand_pool = reduced_terms if reduced_terms else ([terms[0]] if len(terms[0]) >= 6 else [])
        for token in expand_pool:
            for ascii_word in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]{1,}", token):
                if ascii_word not in search_tokens:
                    search_tokens.append(ascii_word)
            for cjk_run in re.findall(r"[\u4e00-\u9fff]{2,}", token):
                if cjk_run not in search_tokens:
                    search_tokens.append(cjk_run)
                if len(cjk_run) >= 3:
                    for i in range(0, len(cjk_run) - 1):
                        bi = cjk_run[i : i + 2]
                        if bi not in search_tokens:
                            search_tokens.append(bi)
        for tok in search_tokens[:12]:
            pat = f"%{self._like_escape(tok)}%"
            clauses.append("(title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')")
            params.extend((pat, pat))
        if not clauses:
            return ()
        sql = (
            "SELECT uid, title, body, posted, rowid FROM note WHERE "
            + " OR ".join(clauses)
            + " ORDER BY posted DESC, rowid DESC"
        )
        rows = db.execute(sql, params).fetchall()
        scored: list[tuple[float, datetime, int, Note]] = []
        low_full = normalized.casefold()
        for r in rows:
            note = Note(r["title"], r["body"], datetime.fromisoformat(r["posted"]), r["uid"])
            t_low = note.title.casefold()
            b_low = note.body.casefold()
            score = 0.0
            if low_full in t_low:
                score += 20.0
            if low_full in b_low:
                score += 8.0
            for tok in terms:
                tl = tok.casefold()
                if tl in t_low:
                    score += 10.0 * min(len(tl), 6) / 3.0
                cnt = b_low.count(tl)
                if cnt:
                    score += min(cnt, 5) * (1.5 * min(len(tl), 6) / 3.0)
            if score == 0.0:
                for tok in search_tokens:
                    tl = tok.casefold()
                    if tl in t_low:
                        score += 3.0
                    elif tl in b_low:
                        score += 1.0
            if score > 0.0:
                scored.append((score, note.posted, int(r["rowid"]), note))
        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return tuple(
            NoteMatch(note, self._excerpt(note, tuple(search_tokens)), round(score, 4), "lexical-fallback")
            for score, _posted, _rid, note in scored[:limit]
        )

    @staticmethod
    def _insert_event(db: sqlite3.Connection, event: Event) -> None:
        rec = event.record()
        rec["title_key"] = event.title_key
        db.execute(
            """INSERT INTO event(uid,title,title_key,begin,minutes,kind,place,done,source)
                   VALUES(:uid,:title,:title_key,:begin,:minutes,:kind,:place,:done,:source)""",
            rec,
        )

    def _insert_note(self, db: sqlite3.Connection, note: Note) -> None:
        db.execute(
            "INSERT INTO note(uid,title,body,posted,imported) VALUES(?,?,?,?,?)",
            (
                note.uid,
                note.title,
                note.body,
                note.posted.isoformat(),
                self.clock.now().isoformat(),
            ),
        )

    def save_note(self, note: Note, version: int) -> None:
        self.merge(Batch(version, (), (note,)))

    def delete_note(self, uid: str, version: int) -> None:
        """受控删除原文：仅当没有任何日程引用该原文时允许删除，严禁级联删日程。"""
        with self._connection(True) as db:
            self._guard(db, version)
            exists = db.execute("SELECT title FROM note WHERE uid=?", (uid,)).fetchone()
            if not exists:
                raise Stale("该条原文已不存在，请刷新列表。")
            ref = db.execute("SELECT title, begin FROM event WHERE source=? LIMIT 1", (uid,)).fetchone()
            if ref:
                raise Problem(
                    f"仍有日程「{ref['title']}」({ref['begin']})关联此原文，请先取消或调整关联事项后再删除。"
                )
            db.execute("DELETE FROM note WHERE uid=?", (uid,))
            self._bump(db)

    def merge(self, batch: Batch) -> None:
        if not batch.events and not batch.notes:
            raise Problem("没有可以导入的新资料。")
        with self._connection(True) as db:
            self._guard(db, batch.version)
            known = {n.signature for n in self._notes(db)}
            for note in batch.notes:
                if note.signature in known:
                    raise Problem("这条通知已存在。")
                self._insert_note(db, note)
                known.add(note.signature)
            occupied = {}
            for saved in self._events(db):
                occupied.setdefault(saved.begin.date(), []).append(saved)
            for item in batch.events:
                day = occupied.setdefault(item.begin.date(), [])
                CalendarPolicy(tuple(day)).validate(item)
                self._insert_event(db, item)
                day.append(item)
            self._bump(db)
            db.execute(
                "INSERT INTO ingest VALUES(?,?,?,?,?)",
                (
                    batch.version + 1,
                    self.clock.now().isoformat(),
                    len(batch.events),
                    len(batch.notes),
                    len(batch.skipped),
                ),
            )

    def _check_transition(self, db: sqlite3.Connection, plan: Proposal) -> None:
        old, new = plan.before, plan.event
        if plan.action == Action.RESTORE:
            last = self._history(db, 1, True)
            if not last or (plan.undo_target, old, new) != (
                last[0].token,
                last[0].after,
                last[0].before,
            ):
                raise Stale("可撤销的操作已经改变，请刷新记录。")
        else:
            shape = {
                Action.INSERT: (False, True),
                Action.UPDATE: (True, True),
                Action.REMOVE: (True, False),
            }
            if plan.undo_target or shape.get(plan.action) != (bool(old), bool(new)):
                raise Problem("候选与操作类型不一致。")
        if old and new and old.uid != new.uid:
            raise Problem("修改不能替换事项标识。")
        if plan.action == Action.UPDATE and old == new:
            raise Problem("事项内容没有变化，无需保存。")
        events = self._events(db)
        if old and old not in events:
            raise Stale("原事项已经变化。")
        if new:
            if not old and any(e.uid == new.uid for e in events):
                raise Stale("同一标识已存在。")
            CalendarPolicy(events).validate(new)

    def apply(self, plan: Proposal) -> Receipt:
        if not plan.writable or not (plan.token or "").strip():
            raise Problem("查询或追问没有写入权限。")
        raw = json.dumps(asdict(plan), sort_keys=True, default=str, ensure_ascii=False)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        with self._connection(True) as db:
            previous = db.execute("SELECT * FROM journal WHERE token=?", (plan.token,)).fetchone()
            if previous:
                if previous["digest"] != digest:
                    raise Stale("请求标识已用于其他内容。")
                return Receipt(previous["version"], self._unpack(previous["new"]), True)
            self._guard(db, plan.version)
            self._check_transition(db, plan)
            if plan.before:
                db.execute("DELETE FROM event WHERE uid=?", (plan.before.uid,))
            if plan.event:
                self._insert_event(db, plan.event)
            self._bump(db)
            db.execute(
                """INSERT INTO journal(token,digest,recorded,version,action,decision,old,new,reverses)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    plan.token,
                    digest,
                    self.clock.now().isoformat(),
                    plan.version + 1,
                    plan.action.value,
                    plan.code,
                    self._pack(plan.before),
                    self._pack(plan.event),
                    plan.undo_target or None,
                ),
            )
            return Receipt(plan.version + 1, plan.event)

    def backup(self, destination: Path) -> None:
        """用 SQLite 在线备份协议获取一致副本，文件名冲突时保持原件不变。"""
        with destination.open("xb"):
            pass
        try:
            with self._connection() as db:
                out = sqlite3.connect(destination)
                try:
                    db.backup(out)
                finally:
                    out.close()
        except Exception:
            destination.unlink(missing_ok=True)
            raise
