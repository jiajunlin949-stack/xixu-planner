"""不复制真实课表。演示空间的系统时钟与资料全部可复现。"""

from datetime import datetime, timedelta

from .domain import Batch, Clock, Event, Kind, Note
from .ports import AgendaPort


class SampleWeek:
    EPOCH = datetime(2026, 12, 14, 9)

    @classmethod
    def clock(cls) -> Clock:
        return Clock(cls.EPOCH)

    @classmethod
    def load(cls, store: AgendaPort) -> None:
        if store.snapshot().version:
            return
        mon = cls.EPOCH
        tue = mon + timedelta(days=1)
        notes = (
            Note("开题材料", "12月16日下午5点前提交开题材料", mon - timedelta(days=3, hours=1)),
            Note("开题材料", "开题材料改到12月18日下午5点前提交", mon - timedelta(minutes=15)),
            Note("展览分工", "明天下午4点前提交策展说明", mon - timedelta(minutes=25)),
            Note("读书会", "请各自选一段喜欢的文字，见面时分享。", mon - timedelta(hours=12)),
        )
        events = (
            Event("图书馆还书", mon.replace(hour=8), 30, place="一楼服务台", done=True),
            Event("软件工程", mon.replace(hour=10), 90, Kind.COURSE, "教学楼 B203"),
            Event("整理调研访谈", mon.replace(hour=14), 60, place="图书馆"),
            Event("提交设计草稿", mon.replace(hour=20), 0, Kind.DEADLINE),
            Event("阅读论文", tue.replace(hour=9), 60, place="图书馆"),
            Event("数据库实验", tue.replace(hour=14), 90, Kind.COURSE, "实验楼 A301"),
            Event("实验报告", tue.replace(hour=17), 0, Kind.DEADLINE),
            Event("操场慢跑", tue.replace(hour=19), 45, place="南区操场"),
            Event("项目例会", mon + timedelta(days=2, hours=1), 45, place="讨论室 3"),
            Event("复习线性代数", mon + timedelta(days=3, hours=6), 60),
            Event("校园摄影散步", mon + timedelta(days=5, hours=7), 90, place="东湖边"),
        )
        store.merge(Batch(0, events, notes))
