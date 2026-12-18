"""汐序备份的显式投影。读写副本，永不自动恢复或替换移动端资料。"""

import json
import re
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from .domain import Batch, Event, Kind, Note, Problem, Snapshot
from .policy import CalendarPolicy


class Semester:
    """读取移动端课表周次、取消的具体日期、单次调入和课节时间。"""

    MAX_WEEK = 25
    BLOCKS = ((1, 2), (3, 4), (6, 7), (8, 9), (11, 12), (13, 14), (5,))
    DEFAULT = (
        ("08:30", "09:10"),
        ("09:15", "09:55"),
        ("10:15", "10:55"),
        ("11:00", "11:40"),
        ("11:45", "12:25"),
        ("14:00", "14:40"),
        ("14:45", "15:25"),
        ("15:45", "16:25"),
        ("16:30", "17:10"),
        ("17:15", "17:55"),
        ("19:00", "19:40"),
        ("19:40", "20:20"),
        ("20:30", "21:10"),
        ("21:10", "21:50"),
    )

    def __init__(self, raw: dict):
        courses = raw.get("courses")
        if not isinstance(courses, list):
            raise Problem("课程清单缺失或格式无效。")
        self.names = {item["id"]: item["name"] for item in courses}
        self.monday = date.fromisoformat(raw["termStart"])
        if self.monday.weekday() != 0:
            raise Problem("学期起点必须为星期一。")
        settings = raw.get("scheduleSettings")
        if settings is None:
            slots = None
        elif isinstance(settings, dict):
            slots = settings.get("periods")
        else:
            raise Problem("课节配置格式无效。")
        self.slots = self._parse_periods(slots) if slots else self.DEFAULT

    @staticmethod
    def _parse_periods(slots: object) -> tuple[tuple[str, str], ...]:
        if not isinstance(slots, list) or len(slots) > 30:
            raise Problem("课节时间表格式无效或超出上限。")
        parsed = []
        for p in slots:
            if not isinstance(p, dict) or not isinstance(p.get("start"), str) or not isinstance(p.get("end"), str):
                raise Problem("课节缺少有效的起止时间。")
            start = time.fromisoformat(p["start"])
            end = time.fromisoformat(p["end"])
            if end <= start:
                raise Problem("课节结束时间必须晚于开始时间。")
            parsed.append((start.strftime("%H:%M"), end.strftime("%H:%M")))
        return tuple(parsed)

    def expand(self, row: dict) -> tuple[Event, ...]:
        numbers = [int(x) for x in re.findall(r"\d+", str(row.get("period", "")))]
        if not numbers:
            blocks = row.get("spans") or [row["block"]]
            if any(type(i) is not int or not 0 <= i < len(self.BLOCKS) for i in blocks):
                raise Problem("无效的课节编号。")
            numbers = [n for i in blocks for n in self.BLOCKS[i]]
        if min(numbers) < 1 or max(numbers) > len(self.slots):
            raise Problem("找不到对应的课节。")
        start = time.fromisoformat(self.slots[min(numbers) - 1][0])
        end = time.fromisoformat(self.slots[max(numbers) - 1][1])
        minutes = end.hour * 60 + end.minute - start.hour * 60 - start.minute
        room_val = row.get("room")
        if room_val is None:
            room = ""
        elif isinstance(room_val, str):
            room = room_val.strip()
        else:
            raise Problem("教室字段格式无效。")
        if row.get("dateOverride"):
            days = [date.fromisoformat(row["dateOverride"])]
        else:
            day_val = row["day"]
            weeks = row["weeks"]
            if (
                type(day_val) is not int
                or not 0 <= day_val <= 6
                or not isinstance(weeks, list)
                or not weeks
                or any(type(w) is not int or not 1 <= w <= self.MAX_WEEK for w in weeks)
            ):
                raise Problem("周次或星期无效。")
            days = [
                self.monday + timedelta(days=(w - 1) * 7 + day_val)
                for w in sorted(set(weeks))
            ]
        return tuple(
            Event(
                self.names[row["course"]],
                datetime.combine(day, start),
                minutes,
                Kind.COURSE,
                room,
            )
            for day in days
            if day.isoformat() not in (row.get("cancelledDates") or [])
        )


class BackupExchange:
    MAX_BYTES = 16 * 1024 * 1024
    MAX_ROWS = 5000
    ERRORS = (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError)

    @staticmethod
    def _local(v: str) -> datetime:
        if not isinstance(v, str) or len(v) < 16:
            raise Problem("缺少原始日期。")
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return t.astimezone().replace(tzinfo=None) if t.tzinfo else t

    @staticmethod
    def _uid(tag: str, row: dict) -> str:
        value = row["id"]
        if not isinstance(value, str) or not value or len(value) > 200:
            raise Problem("标识不合法。")
        if re.fullmatch("[a-f0-9]{32}", value):
            return value
        return uuid5(NAMESPACE_URL, "xixu/" + tag + "/" + value).hex

    def _note(self, row: dict) -> Note:
        if row.get("images") or row.get("archive"):
            raise Problem("包含附件或归档，保留在原备份。")
        body = row["text"]
        if not isinstance(body, str) or not body.strip():
            raise Problem("正文格式不合法。")
        raw_title = row.get("title")
        title = (
            raw_title.strip()
            if isinstance(raw_title, str) and raw_title.strip()
            else body.strip().splitlines()[0][:70]
        )
        return Note(
            title,
            body,
            self._local(row.get("updatedAt") or row["createdAt"]),
            self._uid("note", row),
        )

    def _task(self, row: dict, sources: dict[str, str]) -> Event:
        ref = row.get("xixuSource")
        if ref is not None and (not isinstance(ref, str) or ref not in sources):
            raise Problem("来源通知缺失、冲突或无法导入，未生成关联事项。")
        if row.get("repeat") not in ("none", "", None) or row.get("images"):
            raise Problem("重复任务或附件请在移动端保留。")
        if (
            row["type"] not in ("task", "meeting", "exam", "homework")
            or type(row["done"]) is not bool
        ):
            raise Problem("未知类别或状态。")
        due = row["type"] == "homework"
        kind = (
            Kind.DEADLINE if due else Kind.COURSE if row.get("xixuKind") == "课程" else Kind.MEETING
        )
        when = row.get("time") or ("23:59" if due else "")
        if not when and row["type"] == "exam":
            raise Problem("考试事项缺少具体开始钟点。")
        begin = datetime.combine(date.fromisoformat(row["date"]), time.fromisoformat(when))
        est = row.get("estimateMinutes")
        if not due and est is not None and (type(est) is not int or est <= 0):
            raise Problem("预计时长无效。")
        length = 0 if due else (est or (120 if row["type"] == "exam" else 60))
        place_val = row.get("xixuPlace")
        if place_val is None:
            place_val = row.get("location") or ""
        if not isinstance(place_val, str):
            raise Problem("地点字段格式无效。")
        return Event(
            row["title"],
            begin,
            length,
            kind,
            place_val,
            row["done"],
            source=sources.get(ref),
            uid=self._uid("task", row),
        )

    def preview(self, path: Path, state: Snapshot) -> Batch:
        if path.stat().st_size > self.MAX_BYTES:
            raise Problem("文件大于 16 MiB。请导入无附件 JSON 副本。")
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, RecursionError) as err:
            raise Problem("没有识别出 UTF-8 JSON 文件。") from err
        if not isinstance(raw, dict) or raw.get("format") not in ("xixu-backup", "xixu-timetable"):
            raise Problem("请选择汐序 JSON 备份或课表。")
        if type(raw.get("schemaVersion")) is not int or not 1 <= raw["schemaVersion"] <= 10:
            raise Problem("无法识别备份版本。支持第 1 至 10 版。")
        groups = ("notes", "scratchEntries", "lessons", "tasks")
        if any(
            not isinstance(raw.get(k, []), list) or len(raw.get(k, [])) > self.MAX_ROWS
            for k in groups
        ):
            raise Problem("备份表结构错误或单类资料超过 5000 条。")
        try:
            semester = Semester(raw) if raw.get("lessons") else None
        except Problem:
            raise
        except self.ERRORS as exc:
            raise Problem("学期日期或课程配置无效。") from exc
        events, notes, skips = [], [], []
        by_day = {}
        ids = set()
        for e in state.events:
            by_day.setdefault(e.begin.date(), []).append(e)
            ids.add(e.uid)
        # 先解析同一副本中的原文。外部标识不能单独指向本机私有记录。
        source_counts = Counter(
            row["id"]
            for row in raw.get("notes", [])
            if isinstance(row, dict) and isinstance(row.get("id"), str)
        )
        sources: dict[str, str] = {}
        note_ids = {n.uid: n.signature for n in state.notes}
        keys = {n.signature: n.uid for n in state.notes}
        for key, label in zip(groups, ("备忘", "碎片", "课表", "事项"), strict=True):
            for i, row in enumerate(raw.get(key, []), 1):
                prefix = f"{label} {i}"
                try:
                    if not isinstance(row, dict):
                        raise Problem("记录结构无效。")
                    if key in ("notes", "scratchEntries"):
                        n = self._note(row)
                        if n.uid in note_ids and note_ids[n.uid] != n.signature:
                            raise Problem("通知标识与原文不一致，未覆盖。")
                        if key == "notes":
                            if source_counts[row["id"]] != 1:
                                raise Problem("来源标识重复，无法区分原文。")
                            sources[row["id"]] = keys.get(n.signature, n.uid)
                        if n.signature in keys:
                            raise Problem("重复或同标识，未覆盖。")
                        notes.append(n)
                        note_ids[n.uid] = n.signature
                        keys[n.signature] = n.uid
                        continue
                    expanded = (
                        semester.expand(row) if key == "lessons" else (self._task(row, sources),)
                    )
                    if not expanded:
                        raise Problem("已调出，未生成占用。")
                    for item in expanded:
                        if len(events) >= self.MAX_ROWS:
                            raise Problem("单批次最多 5000 个事项。")
                        day = by_day.setdefault(item.begin.date(), [])
                        try:
                            if item.uid in ids:
                                raise Problem("标识重复。")
                            CalendarPolicy(tuple(day)).validate(item)
                        except Problem as exc:
                            skips.append(f"{prefix} · {item.begin:%m-%d}  {exc}")
                            continue
                        events.append(item)
                        day.append(item)
                        ids.add(item.uid)
                except self.ERRORS as exc:
                    skips.append(
                        f"{prefix}  "
                        + (str(exc) if isinstance(exc, Problem) else "日期、钟点或字段不完整。")
                    )
        return Batch(state.version, tuple(events), tuple(notes), tuple(skips))

    @classmethod
    def export(cls, path: Path, state: Snapshot, today: date) -> None:
        if len(state.notes) > cls.MAX_ROWS or len(state.events) > cls.MAX_ROWS:
            raise Problem("交换资料超过 5000 条，请使用完整数据库备份。")
        data = {
            "format": "xixu-backup",
            "schemaVersion": 10,
            "termStart": (today - timedelta(days=today.weekday())).isoformat(),
            "courses": [],
            "lessons": [],
            "tasks": [],
            "notes": [],
            "agentHistory": [],
            "scratchEntries": [],
            "ocrCorrectionRules": {},
            "agentPreferences": {},
        }
        for e in state.events:
            data["tasks"].append(
                {
                    "id": e.uid,
                    "title": e.title,
                    "type": "homework" if e.kind == Kind.DEADLINE else "task",
                    "course": "",
                    "date": e.begin.date().isoformat(),
                    "time": e.begin.strftime("%H:%M"),
                    "plan": "",
                    "repeat": "none",
                    "reminders": [],
                    "images": [],
                    "sessions": [],
                    "done": e.done,
                    "note": e.place,
                    "estimateMinutes": e.minutes,
                    "xixuPlace": e.place,
                    "xixuKind": e.kind.value,
                    **({"xixuSource": e.source} if e.source else {}),
                }
            )
        for n in state.notes:
            stamp = n.posted.astimezone().isoformat()
            data["notes"].append(
                {
                    "id": n.uid,
                    "title": n.title,
                    "text": n.body,
                    "category": "笔记",
                    "course": "",
                    "images": [],
                    "createdAt": stamp,
                    "updatedAt": stamp,
                }
            )
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        if len(payload) > cls.MAX_BYTES:
            raise Problem("交换副本过大，请使用完整数据库备份。")
        with path.open("xb") as f:
            f.write(payload)
