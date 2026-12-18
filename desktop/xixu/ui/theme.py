"""桌面端沿用鸿蒙端的分层底色、蓝紫操作色和莓红提醒色。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Palette:
    key: str
    label: str
    primary: str
    hover: str
    accent: str
    tint: str
    active: str
    wave: str
    horizon: str
    paper: str
    night: str = "#303D59"
    cool: str = "#365687"
    sun: str = "#C45970"
    fire: str = "#AC405A"

    @property
    def sky(self):
        return (
            f"qlineargradient(x1:0,y1:0,x2:0.37,y2:1,stop:0 {self.wave},"
            f"stop:0.52 {self.paper},stop:1 {self.horizon})"
        )

    @property
    def canvas(self):
        return (
            f"qlineargradient(x1:0,y1:0,x2:1,y2:0.8,stop:0 {self.tint},"
            f"stop:0.38 #FCFDFF,stop:0.74 {self.paper},stop:1 #FBF8F7)"
        )

    @property
    def glass(self):
        return (
            f"qlineargradient(x1:0,y1:0,x2:1,y2:0.5,stop:0 {self.wave},"
            f"stop:0.43 #FCFDFF,stop:0.87 {self.horizon},stop:1 {self.tint})"
        )

    @property
    def button(self):
        return f"qlineargradient(x1:0,y1:0,x2:1,y2:0.28,stop:0 {self.primary},stop:1 {self.accent})"


class Themes:
    PRISM = Palette(
        "prism",
        "月光蓝紫",
        "#41598B",
        "#384F80",
        "#695897",
        "#EDEFF9",
        "#DFD9F6",
        "#E0EEFF",
        "#EAE4FA",
        "#F8F9FD",
    )
    AMBER = Palette(
        "amber",
        "赤陶日落",
        "#893D48",
        "#742F39",
        "#94536C",
        "#F8ECEC",
        "#F6DCCF",
        "#FBEADB",
        "#F4DDE2",
        "#FCF9F9",
        night="#502933",
        cool="#5A527A",
    )
    MARINE = Palette(
        "marine",
        "晴海冰蓝",
        "#315592",
        "#1A437C",
        "#435798",
        "#E9F0FA",
        "#D1E2FF",
        "#D4E6FF",
        "#DCE3FA",
        "#F6F8FB",
        night="#233D61",
        cool="#6B4F80",
    )
    ALL = (PRISM, AMBER, MARINE)

    @classmethod
    def find(cls, key):
        # 原有的 iris 和 tide 默认设置自然迁移，保留用户指定的其他主题。
        return next((p for p in cls.ALL if p.key == key), cls.PRISM)
