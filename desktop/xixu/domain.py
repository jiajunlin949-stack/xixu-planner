"""不可变的领域值。所有日期时间均为本地墙上时间，精度为分钟。"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from uuid import uuid4


class Problem(ValueError):
    """可以直接展示给用户的业务错误。"""


class Stale(Problem):
    """候选产生后，持久化的状态已经变化。"""


class Kind(StrEnum):
    MEETING = "日程"
    COURSE = "课程"
    DEADLINE = "截止"


class Action(StrEnum):
    READ = "只读"
    INSERT = "新增"
    UPDATE = "修改"
    REMOVE = "取消"
    RESTORE = "撤销"


class Clock:
    def __init__(self, instant: datetime | None = None):
        self._instant = instant

    def now(self) -> datetime:
        return (self._instant or datetime.now()).replace(second=0, microsecond=0)


@dataclass(frozen=True, slots=True)
class Note:
    title: str
    body: str
    posted: datetime
    uid: str = field(default_factory=lambda: uuid4().hex)

    TOPIC_TAG = re.compile(
        r"[【\[\(（]\s*(?:更新|补充|更正|修订|重发|最新|二次通知|二次|通知|提醒|重要)\s*[】\]\)）]"
    )
    TOPIC_TAIL = re.compile(
        r"(?:的)?(?:延期|改期|变更|更新|更正|补充|修订|调整)?(?:通知|公告|提醒|更新|更正|补充|修订)$"
    )

    def __post_init__(self):
        clean_title = self.title.strip() if isinstance(self.title, str) else ""
        if not 1 <= len(clean_title) <= 100 or not isinstance(self.body, str) or not 1 <= len(self.body.strip()) <= 30000:
            raise Problem("请填写标题和正文。标题最多 100 字，正文最多 30000 字。")
        if self.posted.tzinfo or not self.uid or "\x00" in self.body + clean_title:
            raise Problem("通知包含无效时间或字符。")
        object.__setattr__(self, "title", clean_title)

    @classmethod
    def normalize_topic(cls, title: str) -> str:
        """归一化同题通知前缀/后缀修饰（如“（更新）”“延期通知”），保留核心主题。"""
        base = title.strip()
        if not base:
            return ""
        stripped = cls.TOPIC_TAG.sub("", base).strip()
        stripped = re.sub(r"^关于", "", stripped).strip()
        prev = None
        while stripped != prev:
            prev = stripped
            candidate = cls.TOPIC_TAIL.sub("", stripped).strip(" ：:-—·")
            if len(candidate) >= 2:
                stripped = candidate
        return (stripped if len(stripped) >= 2 else base).casefold()

    @property
    def topic(self) -> str:
        return self.normalize_topic(self.title)

    @property
    def signature(self) -> tuple:
        return (self.title.strip(), self.body.strip(), self.posted.replace(microsecond=0))


@dataclass(frozen=True, slots=True)
class NoteMatch:
    """离线知识检索命中记录。"""

    note: Note
    snippet: str
    score: float
    engine: str


@dataclass(frozen=True, slots=True)
class Event:
    title: str
    begin: datetime
    minutes: int = 60
    kind: Kind = Kind.MEETING
    place: str = ""
    done: bool = False
    source: str | None = None
    uid: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self):
        clean_title = self.title.strip() if isinstance(self.title, str) else ""
        clean_place = self.place.strip() if isinstance(self.place, str) else ""
        if not 1 <= len(clean_title) <= 80 or len(clean_place) > 100:
            raise Problem("请填写事项名称，最长 80 字。地点最长 100 字。")
        if not self.uid or "\x00" in clean_title + clean_place:
            raise Problem("事项含无效字符。")
        if self.begin.tzinfo or self.begin.second or self.begin.microsecond:
            raise Problem("请选择本地日期与时间，精确到分钟。")
        if type(self.minutes) is not int or not isinstance(self.kind, Kind):
            raise Problem("无效的类型或时长。")
        if self.kind == Kind.DEADLINE:
            if self.minutes != 0:
                raise Problem("截止只标记一个时间点。")
        elif (
            not 1 <= self.minutes <= 840
            or self.begin.hour * 60 + self.begin.minute + self.minutes >= 1440
        ):
            raise Problem("请选择一天内 1 到 840 分钟的时段，跨日事项请拆分。")
        object.__setattr__(self, "title", clean_title)
        object.__setattr__(self, "place", clean_place)

    @staticmethod
    def canonical_title(title: str) -> str:
        """统一的名称规范键，Python 领域层与 SQLite title_key 共用同一口径。"""
        return title.strip().casefold()

    @property
    def title_key(self) -> str:
        return self.canonical_title(self.title)

    @property
    def end(self) -> datetime:
        return self.begin + timedelta(minutes=self.minutes)

    @property
    def occupies(self) -> bool:
        return not self.done and self.kind != Kind.DEADLINE

    @property
    def slot(self) -> str:
        return self.begin.strftime("%H:%M") + (f"–{self.end:%H:%M}" if self.minutes else " 截止")

    @property
    def when(self) -> str:
        return f"{self.begin:%m月%d日} {self.slot}"

    @property
    def signature(self) -> tuple:
        return self.title_key, self.begin

    def overlaps(self, other: Event) -> bool:
        return (
            self.occupies and other.occupies and self.begin < other.end and other.begin < self.end
        )

    def record(self) -> dict:
        return {
            **asdict(self),
            "begin": self.begin.isoformat(timespec="minutes"),
            "kind": self.kind.value,
        }

    @classmethod
    def from_record(cls, row: dict) -> Event:
        allowed = ("uid", "title", "begin", "minutes", "kind", "place", "done", "source")
        clean = {k: row[k] for k in allowed if k in row}
        return cls(
            **{
                **clean,
                "kind": Kind(clean["kind"]),
                "begin": datetime.fromisoformat(clean["begin"]),
                "done": bool(clean["done"]),
            }
        )


@dataclass(frozen=True, slots=True)
class Change:
    token: str
    recorded: datetime
    action: Action
    decision: str
    before: Event | None
    after: Event | None
    reverted: bool = False

    @property
    def label(self) -> str:
        return (self.after or self.before).title


@dataclass(frozen=True, slots=True)
class Snapshot:
    version: int
    events: tuple[Event, ...]
    notes: tuple[Note, ...]
    latest: Change | None
    _by_day: MappingProxyType = field(init=False, repr=False, compare=False)
    _notes_by_uid: MappingProxyType = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        grouped: dict[date, list[Event]] = {}
        for event in self.events:
            grouped.setdefault(event.begin.date(), []).append(event)
        object.__setattr__(
            self,
            "_by_day",
            MappingProxyType({d: tuple(items) for d, items in grouped.items()}),
        )
        object.__setattr__(
            self,
            "_notes_by_uid",
            MappingProxyType({n.uid: n for n in self.notes}),
        )

    def on(self, day: date) -> tuple[Event, ...]:
        return self._by_day.get(day, ())

    def in_range(self, start: date, span_days: int) -> tuple[Event, ...]:
        if span_days <= 1:
            return self.on(start)
        end = start + timedelta(days=span_days)
        return tuple(e for e in self.events if start <= e.begin.date() < end)

    def note(self, uid: str | None) -> Note | None:
        return self._notes_by_uid.get(uid) if uid else None


@dataclass(frozen=True, slots=True)
class Proposal:
    code: str
    title: str
    reason: str
    evidence: tuple[str, ...]
    version: int
    event: Event | None = None
    before: Event | None = None
    action: Action = Action.READ
    focus: date | None = None
    undo_target: str = ""
    requested: Event | None = None
    conflicts: tuple[Event, ...] = ()
    token: str = field(default_factory=lambda: uuid4().hex)

    @property
    def writable(self) -> bool:
        return self.action != Action.READ


@dataclass(frozen=True, slots=True)
class Receipt:
    version: int
    event: Event | None
    repeated: bool = False


@dataclass(frozen=True, slots=True)
class Batch:
    version: int
    events: tuple[Event, ...]
    notes: tuple[Note, ...]
    skipped: tuple[str, ...] = ()
