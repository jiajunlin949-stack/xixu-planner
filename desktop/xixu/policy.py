"""一处定义任务占用、重复与候选时段，让 UI 和事务写入复用同一规则。"""

from dataclasses import replace
from datetime import datetime, timedelta

from .domain import Event, Kind, Problem


class CalendarPolicy:
    OPEN = 8
    CLOSE = 22

    def __init__(self, events: tuple[Event, ...]):
        self.events = events

    @classmethod
    def in_window(cls, request: Event) -> bool:
        open_at = request.begin.replace(hour=cls.OPEN, minute=0)
        close_at = request.begin.replace(hour=cls.CLOSE, minute=0)
        return request.begin >= open_at and request.end <= close_at

    def duplicate(self, request: Event) -> Event | None:
        return next(
            (e for e in self.events if e.uid != request.uid and e.signature == request.signature),
            None,
        )

    def blocked(self, request: Event) -> tuple[Event, ...]:
        return tuple(e for e in self.events if e.uid != request.uid and e.overlaps(request))

    def deadlines(self, request: Event) -> tuple[Event, ...]:
        return tuple(
            e
            for e in self.events
            if e.uid != request.uid
            and e.kind == Kind.DEADLINE
            and not e.done
            and request.begin <= e.begin < request.end
        )

    def first_fit(self, request: Event) -> Event | None:
        """按开始时间扫描不相交区间。游标只前移，在推荐窗 [08:00, 22:00] 内找同日最早空档。"""
        if not request.occupies:
            return request
        left = max(request.begin, request.begin.replace(hour=self.OPEN, minute=0))
        stop = request.begin.replace(hour=self.CLOSE, minute=0)
        duration = timedelta(minutes=request.minutes)
        for item in sorted(self.events, key=lambda e: e.begin):
            if item.uid == request.uid or not item.occupies or item.end <= left:
                continue
            if item.begin >= left + duration:
                break
            left = item.end
        return replace(request, begin=left) if left + duration <= stop else None

    def nearest_earlier(self, request: Event, floor: datetime | None = None) -> Event | None:
        """后向无空档时，在 [max(08:00, floor), request.begin) 内找最接近原时刻的同日空档。"""
        if not request.occupies:
            return request
        earliest = request.begin.replace(hour=self.OPEN, minute=0)
        if floor is not None and floor > earliest:
            earliest = floor
        right = min(request.begin, request.begin.replace(hour=self.CLOSE, minute=0))
        duration = timedelta(minutes=request.minutes)
        if right - duration < earliest:
            return None
        for item in sorted(self.events, key=lambda e: e.end, reverse=True):
            if item.uid == request.uid or not item.occupies or item.begin >= right:
                continue
            if item.end <= right - duration:
                break
            right = min(right, item.begin)
        return replace(request, begin=right - duration) if right - duration >= earliest else None

    def validate(self, event: Event) -> None:
        if self.duplicate(event):
            raise Problem("这个名称和时间已经登记。")
        hit = self.blocked(event)
        if hit:
            raise Problem(f"与「{hit[0].title}」{hit[0].slot} 重叠，请换一个时段。")
