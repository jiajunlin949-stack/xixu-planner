"""规则智能体协调器。支持单轮显式槽位追问，严守人工确认与事务版本隔离。"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time

from ..domain import Action, Clock, Event, Problem, Proposal, Receipt, Snapshot, Stale
from ..policy import CalendarPolicy
from ..ports import AgendaPort
from .language import Intent, Interpreter, Request
from .rules import ChangeRule, Context, LookupRule, Rule, SafetyRule, ScheduleRule


@dataclass(frozen=True, slots=True)
class TurnMemory:
    """仅保存上一轮明确的非歧义槽位。不保存或继承任何写入确认权限。"""

    version: int
    code: str
    intent: Intent
    day: date | None = None
    start: time | None = None
    suggested_begin: datetime | None = None
    minutes: int | None = None
    title: str = ""
    missing_field: str = ""


class PlannerAgent:
    USE_SUGGESTED = re.compile(r"(?:建议|刚才|那个|这个|推荐)(?:的)?(?:时间|空档|时段)")
    BARE_FILL = re.compile(r"^(?:那就|那|好[的吧]?|行[吧]?|就|改[成到为]?|换[成到]?|排在|定在)?")

    def __init__(self, store: AgendaPort, clock: Clock):
        self.store = store
        self.clock = clock
        self.language = Interpreter()
        self.rules: tuple[Rule, ...] = (SafetyRule(), LookupRule(), ChangeRule(), ScheduleRule())
        self._memory: TurnMemory | None = None

    @property
    def memory(self) -> TurnMemory | None:
        return self._memory

    def reset_context(self) -> None:
        """切换空间、放弃候选或回到示例页时清除上下文记忆。"""
        self._memory = None

    def _apply_context(
        self, req: Request, state: Snapshot, text: str
    ) -> tuple[Request, tuple[str, ...], Proposal | None]:
        mem = self._memory
        if mem is None or req.error:
            return req, (), None
        # 显式指代“建议时间/那个空档”但数据版本已变更：强制清记忆并要求重新核对
        uses_suggested = bool(self.USE_SUGGESTED.search(req.original))
        if mem.version != state.version:
            self._memory = None
            if uses_suggested or req.follow_up:
                ctx = Context(req, state, self.clock.now(), store=self.store)
                return (
                    req,
                    (),
                    ctx.reply(
                        "CLARIFY",
                        "日程已变化，请重新核对",
                        "上一轮对话之后日程版本已更新，原上下文已清除。请重新给出日期、时间和事项名。",
                    ),
                )
            return req, (), None

        # 情况 1：用户承接上一轮推荐时段（如“那就按建议时间安排小组讨论”）
        if uses_suggested and mem.suggested_begin is not None:
            inherited_day = req.day or mem.suggested_begin.date()
            inherited_start = req.start or mem.suggested_begin.time()
            inherited_len = req.length or mem.minutes
            # 清理标题中的指代短语与引导动词（如“按建议时间安排小组讨论” -> “小组讨论”）
            target_intent = Intent.CREATE if req.intent in (Intent.CREATE, Intent.HELP) else req.intent
            cleaned_title = re.sub(
                r"(?:按|用|排在|定在|就用|改到)?(?:建议|刚才|那个|这个|推荐)(?:的)?(?:时间|空档|时段)",
                "",
                req.title,
            ).strip(" 的了吧-")
            cleaned_title = self.language._title(cleaned_title, target_intent) if cleaned_title else ""
            title = cleaned_title or mem.title
            notes = (
                f"承接上轮上下文：日期 {inherited_day:%Y-%m-%d}，建议时段 {inherited_start:%H:%M}"
                + (f"（{inherited_len} 分钟）" if inherited_len else "")
                + (f"，事项「{title}」" if title and not cleaned_title else "")
                + "；仍需你手动确认后才会保存。",
            )
            return (
                replace(
                    req,
                    intent=target_intent,
                    day=inherited_day,
                    start=inherited_start,
                    length=inherited_len,
                    title=title,
                ),
                notes,
                None,
            )

        # 情况 2：上一轮为缺少钟点/名称的 CLARIFY，本轮补充缺失槽位
        if mem.code == "CLARIFY":
            if mem.missing_field == "time" and req.day is None and req.start is not None and mem.day is not None:
                title = req.title if (req.title and req.title not in ("吧", "行", "好")) else mem.title
                notes = (
                    f"承接上轮上下文：沿用日期 {mem.day:%Y-%m-%d}"
                    + (f" 与事项「{title}」" if title else "")
                    + "；仍需确认后才会保存。",
                )
                return (
                    replace(
                        req,
                        intent=mem.intent if mem.intent in (Intent.CREATE, Intent.DEADLINE, Intent.AVAILABILITY) else Intent.CREATE,
                        day=mem.day,
                        length=req.length or mem.minutes,
                        title=title,
                    ),
                    notes,
                    None,
                )
            if (
                mem.missing_field == "title"
                and (
                    req.intent == Intent.HELP
                    or (
                        req.intent == Intent.CREATE
                        and req.day is None
                        and req.start is None
                        and req.length is None
                        and not req.follow_up
                    )
                )
                and req.day is None
                and req.start is None
                and mem.day is not None
                and mem.start is not None
            ):
                supplied = text.strip(" ，。！？!?.、")
                if 1 <= len(supplied) <= 40:
                    notes = (
                        f"承接上轮上下文：沿用时段 {mem.day:%Y-%m-%d} {mem.start:%H:%M}；仍需确认后才会保存。",
                    )
                    return (
                        replace(
                            req,
                            intent=mem.intent if mem.intent in (Intent.CREATE, Intent.DEADLINE) else Intent.CREATE,
                            day=mem.day,
                            start=mem.start,
                            length=mem.minutes,
                            title=supplied,
                        ),
                        notes,
                        None,
                    )

        # 情况 3：明确承接词追问同一天的另一时段（如问完“明天14点有空吗”后说“那16点有空吗？”、“还是16点吧”或未确认预览后说“改成16点吧”）
        if req.follow_up and req.day is None and req.start is not None and mem.day is not None:
            inherited_len = req.length or mem.minutes
            title = req.title or mem.title
            target_intent = req.intent
            # 若上一轮是尚未落库的新建/冲突预览或空闲查询，本轮说“改成16点吧”（无目标名）应修订候选时段，绝不误改已保存的同名旧日程
            if (
                req.intent == Intent.MOVE
                and not req.title
                and mem.code in ("ALTERNATIVE", "CREATE", "PRESSURE", "DEADLINE", "BUSY", "FREE")
            ):
                target_intent = (
                    mem.intent if mem.intent in (Intent.CREATE, Intent.DEADLINE) else Intent.CREATE
                )
            notes = (
                f"承接上轮上下文：沿用日期 {mem.day:%Y-%m-%d}"
                + (f"（{inherited_len} 分钟）" if inherited_len else "")
                + (f"，事项「{title}」" if title and not req.title else "")
                + "；仍需你手动确认后才会保存。"
                if target_intent != Intent.AVAILABILITY
                else f"承接上轮上下文：沿用日期 {mem.day:%Y-%m-%d}"
                + (f"（{inherited_len} 分钟）" if inherited_len else "")
                + "。",
            )
            return (
                replace(req, intent=target_intent, day=mem.day, length=inherited_len, title=title),
                notes,
                None,
            )
        return req, (), None

    def _record_memory(self, req: Request, plan: Proposal, state: Snapshot) -> None:
        if plan.code in ("STOP", "INVALID", "AMBIGUOUS", "SUPERSEDED", "HELP", "UNDO", "NOTHING"):
            self._memory = None
            return
        if plan.code in ("BUSY", "FREE"):
            suggested = None
            if plan.code == "BUSY" and req.day and req.start:
                dur = req.length or 60
                probe = Event("检查", datetime.combine(req.day, req.start), dur)
                policy = CalendarPolicy(state.on(req.day))
                alt = policy.first_fit(probe) or policy.nearest_earlier(probe, floor=self.clock.now())
                if alt is not None:
                    suggested = alt.begin
            elif plan.code == "FREE" and req.day and req.start:
                suggested = datetime.combine(req.day, req.start)
            self._memory = TurnMemory(
                version=state.version,
                code=plan.code,
                intent=req.intent,
                day=req.day,
                start=req.start,
                suggested_begin=suggested,
                minutes=req.length or 60,
                title="",
            )
            return
        if plan.code == "CLARIFY":
            if req.day and not req.start and req.intent in (Intent.CREATE, Intent.DEADLINE, Intent.AVAILABILITY):
                self._memory = TurnMemory(
                    version=state.version,
                    code="CLARIFY",
                    intent=req.intent,
                    day=req.day,
                    minutes=req.length,
                    title=req.title,
                    missing_field="time",
                )
            elif req.day and req.start and not req.title and req.intent in (Intent.CREATE, Intent.DEADLINE):
                self._memory = TurnMemory(
                    version=state.version,
                    code="CLARIFY",
                    intent=req.intent,
                    day=req.day,
                    start=req.start,
                    minutes=req.length,
                    missing_field="title",
                )
            else:
                self._memory = None
            return
        if plan.event is not None:
            self._memory = TurnMemory(
                version=state.version,
                code=plan.code,
                intent=req.intent,
                day=plan.event.begin.date(),
                start=plan.event.begin.time(),
                suggested_begin=plan.event.begin,
                minutes=plan.event.minutes or None,
                title=plan.event.title,
            )

    def advise(self, text: str = "", source: str | None = None) -> Proposal:
        state = self.store.snapshot()
        note = state.note(source)
        now = self.clock.now()
        if source and note is None:
            raise Stale("来源已失效，请重新选择通知。")
        req = self.language.parse(
            note.body if note else text, note.posted if note else now, notice=bool(note)
        )
        inherited: tuple[str, ...] = ()
        if not note:
            req, inherited, stale_reply = self._apply_context(req, state, text)
            if stale_reply is not None:
                return stale_reply
        ctx = Context(req, state, now, note, self.store, inherited)
        try:
            for rule in self.rules:
                plan = rule.evaluate(ctx)
                if plan is not None:
                    if not note:
                        self._record_memory(req, plan, state)
                    return plan
        except Problem as exc:
            self._memory = None
            return ctx.reply("INVALID", "请核对输入", str(exc))
        self._memory = None
        return ctx.reply(
            "HELP",
            "我能帮你核对时间",
            "试试「明天14点有空吗」「周五交读书报告」「查资料 开题材料」或「撤销上次操作」。",
        )

    def revise(self, plan: Proposal, event: Event) -> Proposal:
        if (
            not plan.event
            or plan.action not in (Action.INSERT, Action.UPDATE)
            or event.uid != plan.event.uid
        ):
            raise Problem("这项操作不能编辑。")
        state = self.store.snapshot()
        if plan.version != state.version:
            raise Stale("预览已过期，请重新查询。")
        req = replace(
            self.language.parse("", self.clock.now()),
            intent=Intent.CREATE,
            day=event.begin.date(),
            start=event.begin.time(),
            error="",
        )
        return ScheduleRule.plan(
            Context(req, state, self.clock.now(), state.note(event.source), self.store),
            event,
            plan.before,
        )

    def confirm(self, plan: Proposal) -> Receipt:
        receipt = self.store.apply(plan)
        self._memory = None
        return receipt
