"""Local bounded diagnostics. Never stores prompts, source text or credentials."""
import json
import time
import uuid
from datetime import datetime, timezone


class Telemetry:
    def __init__(self, store):
        self.store = store
        with store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS request_traces (id TEXT PRIMARY KEY, at TEXT NOT NULL, route TEXT NOT NULL, elapsed_ms INTEGER NOT NULL, sources INTEGER NOT NULL, confirmed INTEGER NOT NULL, outcome TEXT NOT NULL)')

            if 'timings' not in {row[1] for row in db.execute('PRAGMA table_info(request_traces)')}:
                db.execute("ALTER TABLE request_traces ADD COLUMN timings TEXT NOT NULL DEFAULT '{}'")

    def record(self, route, started, sources=0, confirmed=False, outcome='completed', timings=None):
        stages = {key: max(0, int(value)) for key, value in (timings or {}).items()
                  if key in ('retrieve_ms', 'rerank_ms', 'first_text_ms') and isinstance(value, (int, float))}
        with self.store.connection() as db:
            db.execute('INSERT INTO request_traces(id,at,route,elapsed_ms,sources,confirmed,outcome,timings) VALUES (?,?,?,?,?,?,?,?)', (uuid.uuid4().hex, datetime.now(timezone.utc).isoformat(), route, max(0, int((time.monotonic() - started) * 1000)), int(sources), int(confirmed), outcome, json.dumps(stages)))
            db.execute('DELETE FROM request_traces WHERE rowid NOT IN (SELECT rowid FROM request_traces ORDER BY rowid DESC LIMIT 300)')

    def recent(self):
        with self.store.connection() as db:
            return [{**dict(row), 'timings': json.loads(row['timings'])} for row in db.execute('SELECT * FROM request_traces ORDER BY rowid DESC LIMIT 300')]
