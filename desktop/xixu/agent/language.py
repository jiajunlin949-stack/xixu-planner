"""保守的中文单指令解析器。时间锚点通过调用者传入，不读取系统时间。"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum


class Intent(StrEnum):
    STOP = "停止"
    HELP = "帮助"
    AGENDA = "查看日程"
    AVAILABILITY = "查询空闲"
    CREATE = "安排时段"
    DEADLINE = "登记截止"
    MOVE = "改期"
    REMOVE = "取消事项"
    DONE = "标为完成"
    UNDO = "撤销变更"
    LOOKUP = "查找通知"


@dataclass(frozen=True, slots=True)
class Request:
    intent: Intent
    title: str = ""
    day: date | None = None
    start: time | None = None
    length: int | None = None
    error: str = ""
    multiple: bool = False
    default_due: bool = False
    week_word: bool = False
    original: str = ""
    inferred_year: bool = False
    span_days: int = 1
    range_label: str = ""
    source_day: date | None = None
    source_start: time | None = None
    shift_minutes: int | None = None
    notice_old_date: str = ""
    follow_up: bool = False


class TimeLexicon:
    NUM = r"[零〇一二两三四五六七八九十百\d]+"
    # 非时间数字保护：版本号（v1.2 / Python 3.12）与章节/实验编号（第2-3章 / 实验3.2）
    PROTECT_TECH = re.compile(
        r"(?<![A-Za-z0-9])(?:[vV]\d+(?:\.\d+)+(?:[-+][A-Za-z0-9.]+)?"
        r"|[A-Za-z][A-Za-z0-9+#_-]*\s+\d+(?:\.\d+)+"
        r"|[A-Za-z][A-Za-z0-9+#_-]*\d+\.\d+(?:\.\d+)*)"
    )
    PROTECT_SECTION = re.compile(
        r"第\s*\d+(?:[.-]\d+)+\s*[章节讲节页题回卷篇课次版步项条组阶段]?"
        r"|(?:实验|作业|任务|练习|习题|专题|单元|模块|迭代|阶段|版本|表|图|式|附录|讲义|课件|报告|材料|项目)\s*\d+(?:[.-]\d+)+"
        r"|\d+(?:[.-]\d+)+\s*[章节讲节页题回卷篇版]"
    )
    # 口语“一点”非钟点用法（早一点、晚一点、买一点水果、一点点）
    VAGUE_TIME = re.compile(
        r"(?:早|晚|稍早|稍晚)一点|改天|抽空|有空再|过几天|晚些|早些|大概|差不多"
    )
    ONE_O_CLOCK_FALSE = re.compile(
        r"(?:早|晚|快|慢|多|少|近|远|好|坏|大|小|轻|重|高|低|先|再|稍微|稍|有一|记|写|说|想|看|听|买|吃|喝|加|减|留|差|给|带|拿|找|学|读|做|补|提|推|拖|等|退|放|睡|起|走|来|去|聊|讲|省|花|分|送|借|还)"
        r"一点(?!半|一刻|三刻|整|\d|[零〇一二两三四五六七八九十]+分|到|至)"
        r"|一点(?:儿|点|水果|东西|时间|水|饭|菜|零食|奶茶|咖啡|钱|思路|建议|意见|修改|内容|资料|材料|问题|小事|活|事)"
    )
    # 优先识别小数时长与复合时长（1.5小时、1小时30分钟），避免被日期规则吞并
    LENGTH = re.compile(
        r"(?:持续|时长|用时|共|开)?\s*(?:"
        r"(?P<half>半)个?小时"
        r"|(?P<dec>\d+\.\d+)\s*个?小时"
        r"|(?P<hm_h>" + NUM + r")个?小时(?P<hm_m>" + NUM + r")分钟?"
        r"|(?P<n>" + NUM + r")(?P<u>个半小时|半小时|个小时|小时|分钟|分鍾))"
    )
    # “14-15点”只省略起点单位。排除分钟、年月日、ISO 日期内部的片段。
    SHORT_RANGE = re.compile(
        r"(?<![:./\d-])(" + NUM + r")(?=(?:到|至|[-—~–])" + NUM + r"[点时])"
    )
    # 收紧日期边界：禁止裸 M.D 小数误判为月日；保留 YYYY.MM.DD、M月D日、M/D、M-D
    DATE = re.compile(
        r"(?<![A-Za-z:\d.第\ue000])(?:"
        r"(?:(?P<year>\d{4})年)?(?P<month>" + NUM + r")月(?P<day>" + NUM + r")[日号]?"
        r"|(?P<iso_y>\d{4})[./-](?P<iso_m>\d{1,2})[./-](?P<iso_d>\d{1,2})(?![.\d节页章版])"
        r"|(?<![A-Za-z\d./-])(?P<md_m>\d{1,2})[/-](?P<md_d>\d{1,2})(?![.\d节页章版分钟点时-])"
        r")|大后天|明天|明早|明晚|后天|今天|今晚|今早|明日|今日|(?:下下|下|本|这)?(?:周|星期|礼拜)[一二三四五六天日1-7]"
    )
    TIME = re.compile(
        r"(?P<period>凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|(?<!最)晚|(?<!最)早)?\s*(?P<h>"
        + NUM
        + r")(?:(?:点|时)(?:(?P<half>半|一刻|三刻)|(?P<m>"
        + NUM
        + r")分?)?|:(?P<min>\d{1,2}))"
    )
    DIGITS = "零一二三四五六七八九"

    @classmethod
    def number(cls, s: str) -> int:
        s = s.replace("两", "二").replace("〇", "零")
        if s.isdigit():
            return int(s)
        for char, unit in (("百", 100), ("十", 10)):
            if char in s:
                a, b = s.split(char, 1)
                return (cls.number(a) if a else 1) * unit + (cls.number(b) if b else 0)
        return int("".join(str(cls.DIGITS.index(c)) for c in s))

    @classmethod
    def day(cls, m: re.Match, anchor: date) -> tuple[date, bool]:
        """解析日期并返回 (date, inferred_year)。不无条件补年，仅处理年末跨年初合理推断。"""
        word = m[0]
        if m["iso_y"]:
            return date(int(m["iso_y"]), int(m["iso_m"]), int(m["iso_d"])), False
        if m["month"] or m["md_m"]:
            explicit_year = m["year"]
            month = cls.number(m["month"]) if m["month"] else int(m["md_m"])
            day_no = cls.number(m["day"]) if m["day"] else int(m["md_d"])
            if explicit_year:
                return date(int(explicit_year), month, day_no), False
            # 仅当年末（10–12 月）提及次年初（1–3 月）且未写年份时推断为下一年，其余保留当年
            if anchor.month >= 10 and month <= 3:
                return date(anchor.year + 1, month, day_no), True
            return date(anchor.year, month, day_no), False
        if word.startswith(("今", "明", "后", "大后")):
            return anchor + timedelta(days={"今": 0, "明": 1, "后": 2, "大": 3}[word[0]]), False
        weekday = (
            "一二三四五六日".index(word[-1].replace("天", "日"))
            if not word[-1].isdigit()
            else int(word[-1]) - 1
        )
        return anchor + timedelta(days=weekday - anchor.weekday() + 7 * word.count("下")), False

    @classmethod
    def clock(cls, m: re.Match, period: str) -> time:
        raw_h = cls.number(m["h"])
        minute = cls.number(m["m"] or m["min"] or "0")
        if m["half"]:
            minute = {"半": 30, "一刻": 15, "三刻": 45}[m["half"]]
        h = raw_h
        if period == "凌晨":
            if raw_h == 12:
                h = 0
            elif not 0 <= raw_h <= 6:
                raise ValueError
        elif period in ("早", "早上", "早晨"):
            if not 4 <= raw_h <= 11:
                raise ValueError
        elif period == "上午":
            if not 5 <= raw_h <= 12:
                raise ValueError
        elif period == "中午":
            if 1 <= raw_h <= 2:
                h = raw_h + 12
            elif not 11 <= raw_h <= 14:
                raise ValueError
        elif period == "下午":
            if 1 <= raw_h <= 8:
                h = raw_h + 12
            elif not 13 <= raw_h <= 20:
                raise ValueError
        elif period in ("傍晚", "晚上", "晚间", "晚"):
            if 5 <= raw_h <= 11:
                h = raw_h + 12
            elif not 17 <= raw_h <= 23:
                raise ValueError
        return time(h, minute)

    @classmethod
    def duration(cls, m: re.Match) -> int:
        if m["half"]:
            return 30
        if m["dec"]:
            return round(float(m["dec"]) * 60)
        if m["hm_h"]:
            return 60 * cls.number(m["hm_h"]) + cls.number(m["hm_m"])
        n = cls.number(m["n"])
        return n if "分" in m["u"] else 60 * n + (30 if "半" in m["u"] else 0)


class Interpreter:
    WORDS = TimeLexicon
    STOP_FULL = re.compile(
        r"^(?:请|帮我|给我)?(?:算了|停止|停止操作|取消操作|不用了|不要了|先不了)[。.！!]*$"
    )
    NEG_ACTION = re.compile(
        r"(?:别(?:再)?(?:帮我|给我)?(?:(?:把|将)[^，,。；;]{1,20}?)?(?:安排|添加|新增|新建|创建|取消|删除|删掉|移除|改|调|挪|记|提交|上交|交|删|动|撤销|发(?:出去|送))"
        r"|(?:不要|不用|先不|不想|无需|不需要|暂不|不必)(?:再)?(?:帮我|给我)?(?:(?:把|将)[^，,。；;]{1,20}?)?(?:安排|添加|新增|新建|创建|取消|删除|删掉|移除|改|调|挪|记|提交|上交|交|删|动|撤销|操作|发(?:出去|送))"
        r"|停止(?:安排|添加|修改|取消|删除|操作|执行)"
        r"|不取消|不删了?|不安排|不提交|不交了|取消操作)"
    )
    END_QUESTION = re.compile(
        r"[?？]$|(?:吗|嘛|呢|么|行不行|可不可以|可以吗|可以不|行吗|行不|对吧|对不对|有空吗|方便吗|有没有|还没|没交|没做|没有做|没完成|没有完成|什么|哪些|多少|几点|几节|没)[？?。!！]*$"
    )
    START_QUERY = re.compile(
        r"^(?:请|帮我|给我)?(?:查(?:一查|一下|询|看|查|下)|看一下|看看|列出|显示|问一下|想知道|搜索|搜一下|找一下)"
    )
    INTERROGATIVE_CLAUSE = re.compile(
        r"(?:还有|有)(?:什么|哪些|多少|几[节个件项])|什么(?:事情|事|安排|作业|课)|哪些(?:事情|事|安排|作业|课)|没(?:有)?(?:做|完成|交)[？?。!！]*$"
    )
    QUESTION = re.compile(
        r"[?？吗嘛呢么]|如何|怎么|能否|可否|哪些|多少|何时|是否|几点|几节|还有|查(?:一查|一下|询|看|查|下)|看一下|看看|行不行|对吧|有没有|还没|没交|没做|没有做|没完成|没有完成|不[。!！]*$"
    )
    SLOT_QUERY = re.compile(
        r"(?:可以|(?<![功智赋技性效产热电水气核动能潜可])能|适合|方便)(?:[开约去做打踢]|参加)|行不行|(?:可以|行)[吗嘛么不]|(?:有|没)空(?:吗|嘛|么|不|[？?])|有空$|有没有空|是否有空|空档|空着|有时间|能不能|可不可以|有没有冲突|是否冲突|会冲突|冲突[吗嘛不？?]"
    )
    SLOT_QUERY_LOOSE = re.compile(r"有空|空闲")
    EXPLICIT_BOOKING = re.compile(
        r"(?:安排|新增|新建|创建|添加|预约|约个|定个|开会|讨论|评审|开发|学习|参加|复习|升级|去|买|做|准备|写|读|看|听|记下|登记|提醒)"
    )
    MOVE = r"改到|换到|调到|移到|改为|挪到|推迟到|提前到|延期至|延期到|延至|延后至|延后到|改至|改期至|改期到|改期为|变更为|变更到|变更至|调整为|调整到|调整至|改成"
    MOVE_RE = re.compile(MOVE)
    SHIFT_RE = re.compile(r"(?P<dir>推迟|延后|往后推|顺延|提前|往前调)(?!到|至)")
    # 仅真实交付/截止表达触发 DEADLINE；避免单字“交”误杀交电费、社交活动、外交讲座、交友沙龙及上交电费
    DUE = re.compile(
        r"截止|截至|到期|ddl"
        r"|(?:前|之前|以前)(?:必须)?(?:提交|上交|交付|交)(?!电费|水费|网费|话费|房租|物业费|费用|押金)"
        r"|(?:提交|上交|交付|交)[\u4e00-\u9fffA-Za-z0-9]{0,12}?(?:作业|报告|论文|材料|草稿|稿|登记表|表格|表|设计|文档|代码|实验|说明|方案|总结|ppt|申请|简历|清单|文案|心得|笔记|问卷|资料|作品|源码|复盘|提纲|开题)"
        r"|(?:^|[，,0-9点时分半日号天周])(?:提交|上交|交付)(?!电费|水费|网费|话费|房租|物业费|费用|押金)",
        re.I,
    )
    EVENT_NOUN = re.compile(
        r"评审会|会议|讨论会|分享会|讲座|沙龙|活动|研讨会|答辩|例会|班会|组会|开会|讨论|商量|沟通|对接"
    )
    DONE_RE = re.compile(
        r"已完成|完成了|标为完成|标记为完成|做完了|交完了|写完了|弄完了|搞定了|勾掉|打勾|(?:已经)?交了|^完成"
    )
    REMOVE_CMD = re.compile(
        r"^(?:请|帮我|给我|替我)?(?:取消|删除|删掉|删了|移除|去掉|撤掉|作废)"
        r"|(?:取消|删除|删掉|删了|移除|去掉|撤掉|作废|不去了)[。.！!]*$"
    )
    LOOKUP_CUE = re.compile(r"通知|消息|公告|原文|笔记|资料|知识库|后来|变更过|改了吗|那个改了")
    FOLLOW_UP_CUE = re.compile(
        r"^(?:那就|那|好[的吧]?|行[吧]?|就(?:按|用|排|定|改|换|在)|按(?:建议|刚才|那个|这个)|用(?:建议|刚才|那个|这个)|排在(?:建议|刚才|那个|这个)|改(?:成|到|为)?|换(?:成|到)?|还是)"
    )
    WEEK_RANGE = re.compile(r"(?P<which>这周|本周|这一周|下周|下一周|近一周|未来一周|未来7天|未来七天|近期|本月|这个月|下个月)(?![一二三四五六天日1-7])")
    CLEAN_BASE = (
        r"^(?:麻烦你|麻烦|请|帮我|给我|替我|我想|我得|我需要|我要|我|需要|想要|想|一下|把|将|在(?!线)|先|那就|那|还是|好的|好吧|就|"
        r"新建|新增|添加|安排|创建|预约|登记(?!表)|记下|记个|记得|提醒我|提醒|一场|一个|一次|去(?!交)|有个|有一场|定个|约个|"
        r"标记|完成了|已完成|完成|取消|删除|删掉|删了|移除|去掉|撤掉|勾掉|打勾|到|为|于|必须|的)+"
    )
    CLEAN_TARGET = (
        r"^(?:麻烦你|麻烦|请|帮我|给我|替我|我想|我得|我需要|我要|我|需要|想要|想|一下|把|将|在(?!线)|先|那就|那|还是|好的|好吧|就|"
        r"标记|完成了|已完成|完成|取消|删除|删掉|删了|移除|去掉|撤掉|勾掉|打勾|到|为|于|必须|的)+"
    )
    CLEAN_DUE_PREFIX = r"^(?:上交|提交|交付|提前交|交(?!电费|水费|网费|房租|友|流|通|接|换)|截止|截至|之前|前|ddl|的)+"

    def intent(self, s: str, notice: bool) -> Intent:
        if self.STOP_FULL.fullmatch(s) or self.NEG_ACTION.search(s):
            return Intent.STOP
        if not notice and self.LOOKUP_CUE.search(s) and (
            self.QUESTION.search(s)
            or re.search(r"最新|最近|全部|所有|列出|查|找|搜|变更|后来|改了|里|怎么说", s)
        ):
            # 若明确在安排一个含“资料/通知”的活动且非问句（如“明天15点整理项目资料”），不误劫持为 LOOKUP
            has_time = bool(self.WORDS.TIME.search(s))
            if not (has_time and self.EXPLICIT_BOOKING.search(s) and not self.END_QUESTION.search(s) and not self.START_QUERY.search(s)):
                return Intent.LOOKUP
        if self.SLOT_QUERY.search(s):
            return Intent.AVAILABILITY
        # 区分“用户在提问/删除”与“明确排程句的标题含如何/怎么/哪些/课表/待办/取消/空闲等词”
        has_date_or_time = bool(self.WORDS.DATE.search(s) or self.WORDS.TIME.search(s))
        booking_match = self.EXPLICIT_BOOKING.search(s)
        question_match = self.QUESTION.search(s)
        is_remove_cmd = not notice and bool(self.REMOVE_CMD.search(s))
        is_explicit_booking = (
            not notice
            and not is_remove_cmd
            and has_date_or_time
            and booking_match is not None
            and not self.END_QUESTION.search(s)
            and not self.START_QUERY.search(s)
            and not self.INTERROGATIVE_CLAUSE.search(s)
            and (question_match is None or booking_match.start() < question_match.start())
        )
        if not is_explicit_booking and self.SLOT_QUERY_LOOSE.search(s):
            return Intent.AVAILABILITY
        if not is_explicit_booking and (
            self.END_QUESTION.search(s)
            or self.START_QUERY.search(s)
            or self.INTERROGATIVE_CLAUSE.search(s)
            or question_match is not None
        ):
            if re.search(r"通知|消息|公告|原文|笔记|知识库|那个改了", s):
                return Intent.LOOKUP
            return (
                Intent.AGENDA
                if re.search(
                    r"日程|作业|截止|待办|安排|课|交|ddl|完成|会议|今天|明天|这周|本周|下周|周|星期|任务|考试|近期|本月",
                    s,
                )
                else Intent.HELP
            )
        if re.fullmatch(
            r"(?:请|帮我)?(?:撤销|撤回|回退|还原)(?:上次|上一条|最近|刚才|最后一次)?(?:操作|变更|修改)?[。.！!]*",
            s,
        ):
            return Intent.UNDO
        if self.DONE_RE.search(s):
            return Intent.DONE
        if not notice and (
            is_remove_cmd
            or (
                not is_explicit_booking
                and re.search(r"取消|删除|删掉|删了|移除|去掉|撤掉|作废|不去了", s)
            )
        ):
            return Intent.REMOVE
        if not notice and (self.MOVE_RE.search(s) or (self.SHIFT_RE.search(s) and self.WORDS.LENGTH.search(s))):
            return Intent.MOVE
        # 显式持续时长或会议/讲座/评审会类名词不判为 0 分钟截止点
        if self.DUE.search(s) and not self.EVENT_NOUN.search(s) and not self.WORDS.LENGTH.search(s):
            return Intent.DEADLINE
        if not is_explicit_booking and re.search(
            r"日程|课表|有哪些|待办|近期计划|今天的课|明天的课|^列出|这周.*(?:作业|课|安排|待办)|本周.*(?:作业|课|安排|待办)",
            s,
        ):
            return Intent.AGENDA
        if (
            self.EXPLICIT_BOOKING.search(s)
            or re.search(r"打算|我要|我想", s)
            or self.WORDS.TIME.search(s)
            or (self.FOLLOW_UP_CUE.search(s) and not notice)
        ):
            return Intent.CREATE
        return Intent.HELP

    def _title(self, text: str, intent: Intent) -> str:
        if intent == Intent.LOOKUP:
            text = re.sub(
                r"有什么变化|有什么改动|有什么更新|有什么变动|变化了吗|改动了吗|变动了吗|改了吗|有什么|什么时候|怎么说|哪里|哪儿|最后|最新|最近|全部|所有|列出|消息|通知|公告|原文|笔记里|资料里|知识库里|知识库|笔记|资料|后来|改了|变更过|变更|查找|查一下|找一下|搜一下|搜索|查询|查|还要|现在|是哪天|呢|吗|的|时间|截止|哪天|有没有|变了吗|那个|这个|那条|这条",
                "",
                text,
            )
        text = self.MOVE_RE.sub("", text)
        text = self.SHIFT_RE.sub("", text)
        # 保留英文字母与版本号间的单空格，仅清除中文标点与多余空白
        text = re.sub(r"[,，。；、;！!?？：:~（）「」《》]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        if intent == Intent.DEADLINE:
            text = re.sub(r"^(?:最晚|最早|至迟|不晚于)+", "", text)
            text = re.sub(
                r"(?:之前|前|以前)?(?:必须)?(?:交|提交|上交|交付|截止|截至|到期|ddl)+$",
                "",
                text,
                flags=re.I,
            )
            text = re.sub(self.CLEAN_BASE, "", text)
            text = re.sub(self.CLEAN_DUE_PREFIX, "", text, flags=re.I)
            text = re.sub(r"^(?:最晚|最早|至迟|不晚于|前|之前)+", "", text)
        else:
            text = re.sub(
                r"(?:(?:已经)?(?:做完了|交完了|写完了|弄完了|搞定了|交了|已完成|完成了)"
                r"(?:(?:请|帮我|给我|替我)?(?:把|将)?(?:它)?(?:取消了|已取消|取消|删除|删掉|删了|移除|去掉|撤掉|作废|不去了|勾掉|打勾|标为完成|标记为完成|完成))?"
                r"|(?:请|帮我|给我|替我)?(?:把|将)?(?:它)?(?:取消了|已取消|取消|删除|删掉|删了|移除|去掉|撤掉|作废|不去了|勾掉|打勾|标为完成|标记为完成|完成))+$",
                "",
                text,
            )
            clean_pat = (
                self.CLEAN_TARGET
                if intent in (Intent.REMOVE, Intent.DONE, Intent.MOVE)
                else self.CLEAN_BASE
            )
            text = re.sub(clean_pat, "", text)
            # 清理句首的无关前置短语（如“周三下午没课，安排小组讨论”中的“没课”及口语“早一点/最晚/最早”）
            text = re.sub(
                r"^(?:没课|有空|空闲|放学后|下课后|最晚|最早|(?:稍微|稍)?(?:早|晚)一点)+",
                "",
                text,
            )
            text = re.sub(clean_pat, "", text)
        return text.strip(" 的了吧-")

    @staticmethod
    def _mask(pattern: re.Pattern, text: str, vault: list[str]) -> str:
        def repl(m: re.Match) -> str:
            idx = len(vault)
            vault.append(m.group(0))
            return f"\ue000{idx}\ue000"

        return pattern.sub(repl, text)

    @staticmethod
    def _unmask(text: str, vault: list[str]) -> str:
        return re.sub(r"\ue000(\d+)\ue000", lambda m: vault[int(m.group(1))], text)

    @staticmethod
    def _week_span(which: str, anchor: date) -> tuple[date, int, str]:
        monday = anchor - timedelta(days=anchor.weekday())
        if which in ("这周", "本周", "这一周"):
            return monday, 7, "本周"
        if which in ("下周", "下一周"):
            return monday + timedelta(days=7), 7, "下周"
        if which in ("本月", "这个月"):
            first = anchor.replace(day=1)
            return first, calendar.monthrange(anchor.year, anchor.month)[1], "本月"
        if which == "下个月":
            year = anchor.year + (1 if anchor.month == 12 else 0)
            month = 1 if anchor.month == 12 else anchor.month + 1
            first = date(year, month, 1)
            return first, calendar.monthrange(year, month)[1], "下个月"
        return anchor, 7, "近7天"

    def parse(self, text: str, anchor: datetime, notice: bool = False) -> Request:
        raw = unicodedata.normalize("NFKC", text).strip()
        if not raw or len(raw) > 300:
            return Request(Intent.HELP, error="请一次给出一件事，最多 300 字。")
        raw = raw.replace("DDL", "ddl").replace("点钟", "点")
        # 1) 先保护版本号（v1.2 / Python 3.12）与章节号（第2-3章 / 实验3.2），避免去空格和日期正则破坏原题
        vault: list[str] = []
        protected = self._mask(self.WORDS.PROTECT_TECH, raw, vault)
        protected = self._mask(self.WORDS.PROTECT_SECTION, protected, vault)
        protected = re.sub(r"(?<=\d)\s+(?=\d)", ",", protected)
        s = re.sub(r"\s+", "", protected)
        # 2) 掩码口语“早一点/晚一点/买一点”避免被 TIME 误识为 01:00
        s = self._mask(self.WORDS.ONE_O_CLOCK_FALSE, s, vault)
        plain = self._unmask(s, vault)
        follow_up = bool(self.FOLLOW_UP_CUE.search(plain)) and not notice
        intent = self.intent(s, notice)
        if intent in (Intent.STOP, Intent.UNDO, Intent.HELP):
            return Request(intent, original=plain, follow_up=follow_up)
        try:
            return self._extract(s, plain, vault, intent, anchor, notice, follow_up)
        except (ValueError, OverflowError, IndexError):
            return Request(
                intent, error="请核对日期、钟点和时长。午夜用00:00，中午用12:00。", original=plain
            )

    def _extract_time_block(
        self, part: str, anchor: datetime
    ) -> tuple[date | None, time | None, int | None, bool, bool, str, str, bool]:
        """从单一片段提取 (day, start, length, week_word, inferred_year, period, rest, multiple)。"""
        words = self.WORDS
        # 先提取时长（含 1.5 小时小数），再处理简写区间与日期，最后提取钟点
        lengths = list(words.LENGTH.finditer(part))
        if len(lengths) > 1:
            return None, None, None, False, False, "", part, True
        length = words.duration(lengths[0]) if lengths else None
        rest = words.LENGTH.sub("", part)
        rest = words.SHORT_RANGE.sub(r"\1点", rest)
        days = list(words.DATE.finditer(rest))
        if len(days) > 1:
            return None, None, length, False, False, "", rest, True
        d, inferred_year = words.day(days[0], anchor.date()) if days else (None, False)
        term = days[0][0] if days else ""
        week = term.startswith(("周", "星期", "礼拜"))
        period = "晚" if term.endswith("晚") else ("早" if term.endswith("早") else "")
        rest = words.DATE.sub("", rest)
        clocks = list(words.TIME.finditer(rest))
        if len(clocks) > 2:
            return d, None, length, week, inferred_year, period, rest, True
        start = None
        if clocks:
            p0 = clocks[0]["period"] or period
            start = words.clock(clocks[0], p0)
            period = p0
        if len(clocks) == 2:
            join = rest[clocks[0].end() : clocks[1].start()]
            if length is not None or join not in ("到", "至", "-", "—", "~", "–"):
                return d, start, length, week, inferred_year, period, rest, True
            p1 = clocks[1]["period"]
            # 跨正午自动修正：如“上午11点到1点” -> 11:00–13:00
            if not p1 and 9 <= start.hour <= 12 and 1 <= words.number(clocks[1]["h"]) <= 5:
                finish = words.clock(clocks[1], "下午")
            else:
                finish = words.clock(clocks[1], p1 or period)
            length = finish.hour * 60 + finish.minute - start.hour * 60 - start.minute
            rest = rest[: clocks[0].start()] + rest[clocks[1].end() :]
        else:
            rest = words.TIME.sub("", rest)
        if length is not None and not 1 <= length <= 840:
            raise ValueError
        return d, start, length, week, inferred_year, period, rest, False

    def _extract(
        self,
        s: str,
        plain: str,
        vault: list[str],
        intent: Intent,
        anchor: datetime,
        notice: bool,
        follow_up: bool,
    ) -> Request:
        # 1) 多日/周范围日程查询（如“这周还有哪些作业没交？”）
        if intent == Intent.AGENDA:
            wm = self.WEEK_RANGE.search(s)
            if wm and not self.WORDS.DATE.search(self.WEEK_RANGE.sub("", s)):
                span_start, span_days, range_label = self._week_span(wm.group("which"), anchor.date())
                return Request(
                    intent,
                    day=span_start,
                    span_days=span_days,
                    range_label=range_label,
                    original=plain,
                    follow_up=follow_up,
                )

        # 2) 改期指令：分离“原事项（含可选原日期/时间消歧）”与“目标时段”
        if intent == Intent.MOVE:
            mm = self.MOVE_RE.search(s)
            if mm:
                left = s[: mm.start()]
                right = s[mm.end() :]
                s_day, s_start, _s_len, _sw, _siy, _sp, l_rest, l_mul = self._extract_time_block(
                    left, anchor
                )
                t_day, t_start, t_len, t_week, t_iy, _tp, r_rest, r_mul = self._extract_time_block(
                    right, anchor
                )
                if l_mul or r_mul:
                    return Request(intent, multiple=True, original=plain, follow_up=follow_up)
                if t_day is None and t_start is not None and s_day is not None:
                    t_day = s_day
                title_src = self._unmask(l_rest, vault)
                title = self._title(title_src, intent)
                if not title:
                    title = self._title(self._unmask(r_rest, vault), intent)
                return Request(
                    intent,
                    title,
                    t_day,
                    t_start,
                    t_len,
                    week_word=t_week,
                    original=plain,
                    inferred_year=t_iy,
                    source_day=s_day,
                    source_start=s_start,
                    follow_up=follow_up,
                )
            sm = self.SHIFT_RE.search(s)
            if sm:
                sign = -1 if sm.group("dir") in ("提前", "往前调") else 1
                s_day, s_start, s_len, _sw, _siy, _sp, rest, mul = self._extract_time_block(
                    s, anchor
                )
                if mul or s_len is None:
                    return Request(intent, multiple=mul, original=plain, follow_up=follow_up)
                title = self._title(self._unmask(rest, vault), intent)
                return Request(
                    intent,
                    title,
                    source_day=s_day,
                    source_start=s_start,
                    shift_minutes=sign * s_len,
                    original=plain,
                    follow_up=follow_up,
                )

        # 3) 双日期改期通知：如“原定12月16日提交的开题材料改到12月18日下午5点前提交”
        notice_old = ""
        work = s
        title_hint = ""
        if notice:
            rev = self.MOVE_RE.search(s)
            if rev:
                left_n, right_n = s[: rev.start()], s[rev.end() :]
                l_days = list(self.WORDS.DATE.finditer(left_n))
                r_days = list(self.WORDS.DATE.finditer(right_n))
                if len(l_days) == 1 and len(r_days) == 1:
                    notice_old = l_days[0][0]
                    work = right_n
                    l_clean = self.WORDS.TIME.sub("", self.WORDS.DATE.sub("", left_n))
                    l_clean = re.sub(r"(?:现|现在|目前|将|均)?$", "", l_clean.strip(" ，,。；;"))
                    if re.search(r"(?:原定|原本|原来|此前)", l_clean):
                        head_before = re.split(r"(?:原定|原本|原来|此前)", l_clean, maxsplit=1)[0].strip(
                            " ：:，,。；;"
                        )
                        if len(head_before) >= 2:
                            l_clean = head_before
                        else:
                            l_clean = re.sub(r"^(?:原定|原本|原来|此前|之前)", "", l_clean)
                    title_hint = self._title(self._unmask(l_clean, vault), intent)

        d, start, length, week, inferred_year, period, rest, mul = self._extract_time_block(
            work, anchor
        )
        if mul:
            return Request(intent, multiple=True, original=plain, follow_up=follow_up)
        default_due = intent == Intent.DEADLINE and not start
        has_vague = bool(self.WORDS.VAGUE_TIME.search(plain))
        if (
            default_due
            and not has_vague
            and not re.search("早上|上午|下午|傍晚|晚上|中午|凌晨", rest)
            and not period
        ):
            start = time(23, 59)
        rest_unmasked = self._unmask(rest, vault)
        title = self._title(rest_unmasked, intent)
        if not title and title_hint:
            title = title_hint
        return Request(
            intent,
            title,
            d,
            start,
            length,
            default_due=default_due,
            week_word=week,
            original=plain,
            inferred_year=inferred_year,
            notice_old_date=notice_old,
            follow_up=follow_up,
        )
