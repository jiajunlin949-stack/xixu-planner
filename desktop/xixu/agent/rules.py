"""首个匹配结果生效。规则仅消费只读快照与只读检索端口，不接触写连接或窗口。"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from ..domain import Action, Event, Kind, Note, NoteMatch, Problem, Proposal, Snapshot
from ..policy import CalendarPolicy
from ..ports import AgendaPort
from .language import Intent, Request


@dataclass(frozen=True, slots=True)
class Context:
    req: Request
    state: Snapshot
    now: datetime
    note: Note | None = None
    store: AgendaPort | None = None
    inherited: tuple[str, ...] = ()

    def reply(
        self,
        code: str,
        title: str,
        reason: str,
        *facts: str,
        focus: date | None = None,
        event: Event | None = None,
        before: Event | None = None,
        action: Action = Action.READ,
        undo_target: str = "",
        requested: Event | None = None,
        conflicts: tuple[Event, ...] = (),
    ) -> Proposal:
        proof = tuple(s for s in (*self.inherited, *facts) if s)
        if self.note:
            proof += (f"来源《{self.note.title}》 · {self.note.posted:%Y-%m-%d %H:%M}",)
        if self.req.notice_old_date and self.req.day:
            proof += (f"通知变更：原定 {self.req.notice_old_date} → 按变更后 {self.req.day:%m月%d日} 提取。",)
        if self.req.week_word and self.req.day:
            proof += (f"按本周 {self.req.day:%Y-%m-%d} 理解。",)
        if self.req.inferred_year and self.req.day:
            proof += (f"跨年推断为 {self.req.day:%Y-%m-%d}，如需其他年份请注明。",)
        return Proposal(
            code,
            title,
            reason,
            proof,
            self.state.version,
            event,
            before,
            action,
            focus or (event.begin.date() if event else self.req.day),
            undo_target,
            requested,
            conflicts,
        )


class Rule(ABC):
    @abstractmethod
    def evaluate(self, ctx: Context) -> Proposal | None:
        """返回候选，或返回 None 让下一条规则接手。"""


class SafetyRule(Rule):
    REVISION_CUE = re.compile(r"改到|改为|改成|改至|延期|推迟|提前|调整为|更正|变更")

    def evaluate(self, ctx: Context) -> Proposal | None:
        q = ctx.req
        if q.intent == Intent.STOP:
            return ctx.reply("STOP", "已停止", "没有改动日程。")
        if q.error:
            return ctx.reply("INVALID", "请核对输入", q.error)
        if q.multiple or re.search(
            r"再帮我|然后|顺便|并且|或者|(?<!^)还是|每天|每周|每月|每个周|隔周", q.original
        ):
            return ctx.reply(
                "CLARIFY",
                "一次处理一个时段",
                "请只保留一个日期和一段明确的时间。周期安排请拆成单次事项。",
            )
        if ctx.note and q.intent not in (Intent.DEADLINE, Intent.CREATE):
            return ctx.reply(
                "CLARIFY",
                "这条通知需要人工核对",
                "通知只能作为资料提供新增或改期候选，不能直接授权删除、完成或撤销。",
            )
        if ctx.note:
            topic = ctx.note.topic
            peers = [
                n
                for n in ctx.state.notes
                if n.uid != ctx.note.uid and n.topic == topic
            ]
            newer = [n for n in peers if n.posted > ctx.note.posted]
            if newer:
                newest = newer[0]
                return ctx.reply(
                    "SUPERSEDED",
                    "存在同题新通知",
                    "先查看较新原文再决定，以免重复登记或采用过期时间。",
                    f"较新通知《{newest.title}》 · {newest.posted:%m月%d日 %H:%M} · {newest.body[:70]}",
                )
            tied = [
                n
                for n in peers
                if n.posted == ctx.note.posted and n.body.strip() != ctx.note.body.strip()
            ]
            if tied:
                return ctx.reply(
                    "AMBIGUOUS",
                    "同一时刻存在不同内容的同题通知",
                    "两条通知发布时间相同但正文不同，无法自动判新旧，请对照原文后手工确认。",
                    f"当前《{ctx.note.title}》 · {ctx.note.posted:%m月%d日 %H:%M} · {ctx.note.body[:55]}",
                    f"另条《{tied[0].title}》 · {tied[0].posted:%m月%d日 %H:%M} · {tied[0].body[:55]}",
                )
            # 异名新通知若正文显式提及本主题并含改期措辞，仅提示比较，不自动覆盖
            cross_updates = [
                n
                for n in ctx.state.notes
                if n.uid != ctx.note.uid
                and n.topic != topic
                and n.posted > ctx.note.posted
                and len(topic) >= 2
                and topic in n.body.casefold()
                and self.REVISION_CUE.search(n.body)
            ]
            if cross_updates:
                newest = cross_updates[0]
                return ctx.reply(
                    "AMBIGUOUS",
                    "发现可能相关的异名较新通知",
                    "不同标题的较新通知正文中提及该主题并含变更表述，请对照核实后再确认。",
                    f"相关通知《{newest.title}》 · {newest.posted:%m月%d日 %H:%M} · {newest.body[:68]}",
                )
        return None


class LookupRule(Rule):
    LIST_LATEST_CUE = re.compile(r"最新|最近|全部|所有|列出|有哪些")
    VAGUE_OBJECT_CUE = re.compile(r"那个|这个|那条|这条|它")

    def evaluate(self, ctx: Context) -> Proposal | None:
        q = ctx.req
        if q.intent == Intent.AGENDA:
            day = q.day or ctx.now.date()
            span = max(1, q.span_days)
            rows = ctx.state.in_range(day, span)
            if re.search(r"作业|截止|没交|ddl", q.original, re.I):
                rows = tuple(e for e in rows if e.kind == Kind.DEADLINE and not e.done)
            elif re.search(r"待办|未完成|没(?:有)?(?:做|完成)", q.original):
                rows = tuple(e for e in rows if not e.done)
            elif "课" in q.original:
                rows = tuple(e for e in rows if e.kind == Kind.COURSE)
            if span > 1:
                end_day = day + timedelta(days=span - 1)
                prefix = f"{q.range_label} " if q.range_label else ""
                limit = 8
                return ctx.reply(
                    "AGENDA",
                    f"{prefix}{day:%m月%d日}–{end_day:%m月%d日} · {len(rows)} 项",
                    f"已按完整区间检索，按时间排列（最多展示前 {limit} 项）。"
                    if rows
                    else "该日期范围内没有符合条件的记录。",
                    *(
                        f"{e.begin:%m月%d日} {e.slot}  {e.title}" + ("  ·  已完成" if e.done else "")
                        for e in rows[:limit]
                    ),
                    focus=day,
                )
            return ctx.reply(
                "AGENDA",
                f"{day:%m月%d日} · {len(rows)} 项",
                "按时间排列，最多显示前5项。" if rows else "这天没有符合条件的记录。",
                *(f"{e.slot}  {e.title}" + ("  ·  已完成" if e.done else "") for e in rows[:5]),
                focus=day,
            )
        if q.intent != Intent.LOOKUP:
            return None
        if not q.title:
            if self.LIST_LATEST_CUE.search(q.original) and not self.VAGUE_OBJECT_CUE.search(q.original):
                recent = ctx.state.notes[:5]
                if not recent:
                    return ctx.reply("MISSING", "当前还没有收录任何通知", "可在「通知原文」页收录第一条通知。")
                return ctx.reply(
                    "SOURCES",
                    f"最新通知 · 共 {len(ctx.state.notes)} 条",
                    "未指定主题关键词，按原始时间倒序列出最近记录（只读，日程保持不变）。",
                    *(f"《{m.title}》 {m.posted:%m月%d日 %H:%M}  {m.body[:56]}" for m in recent),
                )
            return ctx.reply(
                "CLARIFY",
                "想查找哪条通知或资料？",
                "请补充主题或原文关键词（如「开题材料后来改了吗」），或输入「列出最新通知」。",
            )
        hits: tuple[NoteMatch, ...] = ()
        if ctx.store is not None:
            hits = ctx.store.search_notes(q.title, limit=5)
        if hits:
            # 若命中多条同题记录，按发布时间倒序展示，保留相关性排序依据
            matches = [h.note for h in hits]
            top_engine = hits[0].engine
            snippets = {h.note.uid: h.snippet for h in hits}
        else:
            key = q.title.casefold()
            matches = [
                n
                for n in ctx.state.notes
                if key in n.title.casefold() or key in n.body.casefold()
            ]
            top_engine = "lexical-fallback"
            snippets = {m.uid: m.body.replace("\n", " ")[:68] for m in matches}
        if not matches:
            return ctx.reply("MISSING", "还没找到相关通知或笔记", "可以换成原文中的 2–4 字关键词再试。")
        # 若同主题有多版本，确保最新版本排在首位以便核对
        top_topic = matches[0].topic
        same_topic_all = [n for n in ctx.state.notes if n.topic == top_topic]
        if len(same_topic_all) > 1:
            ordered = list(same_topic_all)
            for m in matches:
                if m not in ordered:
                    ordered.append(m)
            matches = ordered
        n = matches[0]
        matched_uids = {m.uid for m in matches[:3]}
        by_source = [e for e in ctx.state.events if e.source in matched_uids]
        by_title = [
            e
            for e in ctx.state.events
            if e.source is None
            and (e.title_key == n.title.casefold() or Note.normalize_topic(e.title) == n.topic)
            and e not in by_source
        ]
        same_time = sum(m.posted == n.posted for m in matches) > 1
        engine_label = (
            "离线词法检索（SQLite FTS5 + BM25）"
            if top_engine == "fts5-bm25"
            else "离线词法匹配（短词/精确回退）"
        )
        facts: list[str] = []
        for m in matches[:3]:
            snip = snippets.get(m.uid) or m.body.replace("\n", " ")[:68]
            facts.append(f"《{m.title}》 {m.posted:%m月%d日 %H:%M}  {snip}")
        for e in by_source[:3]:
            src_note = ctx.state.note(e.source)
            src_tag = f"来源《{src_note.title}》{src_note.posted:%m-%d}" if src_note else "已关联来源"
            done_tag = " · 已完成" if e.done else ""
            facts.append(f"已关联日程  {e.title} · {e.when}（{src_tag}{done_tag}）")
        for e in by_title[:2]:
            done_tag = " · 已完成" if e.done else ""
            facts.append(f"同名日程补充  {e.title} · {e.when}（未绑定来源{done_tag}）")
        if not by_source and not by_title:
            facts.append("关联日程  当前尚无由该记录派生的日程。")
        facts.append(f"检索方式：{engine_label}")
        return ctx.reply(
            "SOURCES",
            "同一时刻有多条记录" if same_time else f"检索命中 · {n.title}",
            "已结合离线词法检索与原始发布时间展示，请核对原文，日程保持不变。",
            *facts,
        )


class ChangeRule(Rule):
    def evaluate(self, ctx: Context) -> Proposal | None:
        q = ctx.req
        if q.intent == Intent.UNDO:
            last = ctx.state.latest
            if last is None:
                return ctx.reply(
                    "NOTHING", "暂时没有可撤销的操作", "通知入库与批量导入不在日程撤销范围内。"
                )
            if last.before:
                try:
                    CalendarPolicy(ctx.state.events).validate(last.before)
                except Problem as err:
                    return ctx.reply(
                        "BLOCKED",
                        "不能直接恢复",
                        f"{err} 请先调整或移除冲突事项后再撤销。",
                    )
            return ctx.reply(
                "UNDO",
                f"撤销上次{last.action.value}",
                f"「{last.label}」将恢复到操作前。",
                f"原操作 · {last.recorded:%m月%d日 %H:%M}",
                action=Action.RESTORE,
                before=last.after,
                event=last.before,
                focus=(last.before or last.after).begin.date(),
                undo_target=last.token,
            )
        if q.intent not in (Intent.DONE, Intent.REMOVE, Intent.MOVE):
            return None
        if not q.title:
            return ctx.reply(
                "CLARIFY", "要处理哪件事？", "请写出完整事项名，例如「已完成实验报告」。"
            )
        target_key = Event.canonical_title(q.title)
        filter_day = q.source_day if q.intent == Intent.MOVE else q.day
        filter_start = q.source_start if q.intent == Intent.MOVE else q.start
        hits = [
            e
            for e in ctx.state.events
            if e.title_key == target_key
            and not e.done
            and (not filter_day or filter_day == e.begin.date())
            and (not filter_start or filter_start == e.begin.time())
        ]
        if not hits:
            # 模糊匹配只提供只读候选，绝不因仅命中 1 条就直接执行取消、删除、完成或改期
            if len(target_key) >= 2:
                fuzzy = [
                    e
                    for e in ctx.state.events
                    if target_key in e.title_key
                    and not e.done
                    and (not filter_day or filter_day == e.begin.date())
                    and (not filter_start or filter_start == e.begin.time())
                ]
                if fuzzy:
                    return ctx.reply(
                        "CLARIFY",
                        "找到相近待办，请用全名确认",
                        "为防止误改或误删，模糊匹配不会直接生成变更提案。请使用完整名称重提：",
                        *(f"候选  「{e.title}」 · {e.when}" for e in fuzzy[:3]),
                    )
            return ctx.reply(
                "MISSING", "没有找到这件待办", f"请核对「{q.title}」的全名、日期和完成状态。"
            )
        if len(hits) > 1:
            return ctx.reply(
                "AMBIGUOUS",
                "有多件同名事项",
                "请补充原日期和钟点消歧（如「把明天下午2点的数据库实验改到…」），或从列表选择。",
                *(f"{e.title} · {e.when}" for e in hits[:3]),
            )
        old = hits[0]
        if q.intent == Intent.DONE:
            return ctx.reply(
                "COMPLETE",
                "标记为已完成",
                old.title,
                old.when,
                event=replace(old, done=True),
                before=old,
                action=Action.UPDATE,
            )
        if q.intent == Intent.REMOVE:
            return ctx.reply(
                "CANCEL",
                "取消这项安排",
                old.title,
                old.when,
                "撤销可恢复原记录。",
                focus=old.begin.date(),
                before=old,
                action=Action.REMOVE,
            )
        if q.shift_minutes is not None:
            shifted = old.begin + timedelta(minutes=q.shift_minutes)
            if shifted.date() != old.begin.date():
                return ctx.reply(
                    "INVALID",
                    "请核对平移范围",
                    "相对推迟或提前不能跨越午夜，请直接指定新日期和钟点。",
                )
            new = replace(old, begin=shifted)
            return ScheduleRule.plan(ctx, new, old)
        if not q.day or not q.start:
            return ctx.reply(
                "CLARIFY", "改到哪天、几点？", "请同时给出新日期和时间，原记录保持不变。"
            )
        new = replace(
            old,
            begin=datetime.combine(q.day, q.start),
            minutes=(q.length or old.minutes) if old.kind != Kind.DEADLINE else 0,
        )
        return ScheduleRule.plan(ctx, new, old)


class ScheduleRule(Rule):
    def evaluate(self, ctx: Context) -> Proposal | None:
        q = ctx.req
        if q.intent not in (Intent.CREATE, Intent.DEADLINE, Intent.AVAILABILITY):
            return None
        if not q.day or not q.start:
            return ctx.reply(
                "CLARIFY",
                "还差一个具体时间",
                "请写清日期和钟点，例如「明天下午两点安排小组讨论」。",
            )
        if q.intent != Intent.AVAILABILITY and (
            not q.title or q.title in ("会议吗", "个", "事情", "事")
        ):
            return ctx.reply("CLARIFY", "这项安排叫什么？", "请补充要做的事。")
        due = q.intent == Intent.DEADLINE
        event = Event(
            q.title or "检查空闲",
            datetime.combine(q.day, q.start),
            0 if due else q.length or 60,
            Kind.DEADLINE if due else Kind.MEETING,
            source=ctx.note.uid if ctx.note else None,
        )
        return self.plan(ctx, event, None)

    @staticmethod
    def _availability(
        ctx: Context,
        policy: CalendarPolicy,
        request: Event,
        slot: Event | None,
        earlier: Event | None,
        conflicts: tuple[str, ...],
        deadlines: tuple[str, ...],
    ) -> Proposal:
        if not conflicts:
            title = "空档内有截止事项" if deadlines else "这段时间没有冲突"
            return ctx.reply("FREE", title, f"{request.when} 没有占用。", *deadlines)
        suggestion = "当天 22:00 前没有足够的连续空档。"
        if slot:
            due = policy.deadlines(slot)
            if due:
                suggestion = f"备选时段 {slot.slot} 内有截止事项，请先核对。"
                deadlines += tuple(f"备选时段内  {e.begin:%H:%M}  {e.title}截止" for e in due)
            else:
                suggestion = f"接下来可用的时段是 {slot.slot}。"
        elif earlier:
            due = policy.deadlines(earlier)
            if due:
                suggestion = f"当天 22:00 前后续没有足够空档，同日较早时段 {earlier.slot} 内有截止事项。"
                deadlines += tuple(f"较早时段内  {e.begin:%H:%M}  {e.title}截止" for e in due)
            else:
                suggestion = f"当天 22:00 前后续没有足够空档，同日较早可用 {earlier.slot}。"
        return ctx.reply("BUSY", "这段时间已有安排", suggestion, *conflicts, *deadlines)

    @classmethod
    def plan(cls, ctx: Context, new: Event, old: Event | None) -> Proposal:
        policy = CalendarPolicy(ctx.state.on(new.begin.date()))
        check = ctx.req.intent == Intent.AVAILABILITY
        if new.begin < ctx.now:
            return ctx.reply("PAST", "这个时间已经过去", f"{new.when}。请给出新的日期和时间。")
        if not check and (policy.duplicate(new) or new == old):
            return ctx.reply("DUPLICATE", "已登记，无需重复添加", new.title, new.when)
        hits = policy.blocked(new)
        why = tuple(f"{e.slot}  {e.title}" + (f" · {e.place}" if e.place else "") for e in hits[:3])
        pressure = tuple(f"{e.begin:%H:%M}  {e.title}截止" for e in policy.deadlines(new))
        if check:
            slot = policy.first_fit(new) if hits else new
            earlier = policy.nearest_earlier(new, floor=ctx.now) if (hits and slot is None) else None
            return cls._availability(ctx, policy, new, slot, earlier, why, pressure)
        # 仅当目标时段确实发生占用冲突时，才由系统在推荐窗 [08:00, 22:00] 内寻找备选空档；
        # 用户明确指定或手动修订的合法空闲时段（如 07:00 晨跑、22:30 夜跑）不被擅自改写。
        used_earlier = False
        if hits:
            slot = policy.first_fit(new)
            if slot is None:
                slot = policy.nearest_earlier(new, floor=ctx.now)
                used_earlier = slot is not None
        else:
            slot = new
        if not slot:
            return ctx.reply(
                "FULL", "当日没有合适的空档", "冲突备选只在 08:00–22:00 寻找，不自动移到次日。", *why
            )
        action = Action.UPDATE if old else Action.INSERT
        if slot != new:
            if policy.duplicate(slot):
                return ctx.reply("DUPLICATE", "备选时段已有同名安排", slot.when, *why)
            if used_earlier:
                blockers = tuple(
                    e
                    for e in policy.events
                    if e.uid != new.uid and e.occupies and e.end > slot.begin and e.begin < new.end
                )
                detail = f"原定 {new.slot} 与已有安排重叠，且 22:00 前后续无空档。已提前至同日最近可放下 {new.minutes} 分钟的空档。"
            else:
                blockers = tuple(
                    e
                    for e in policy.events
                    if e.uid != new.uid and e.occupies and e.end > new.begin and e.begin < slot.begin
                )
                detail = f"原定 {new.slot} 与已有安排重叠。后移至首个能放下 {new.minutes} 分钟的空档。"
            return ctx.reply(
                "ALTERNATIVE",
                f"建议改到 {slot.slot}",
                detail,
                *(f"{e.slot}  {e.title}" for e in blockers[:3]),
                *(f"{e.begin:%H:%M}  {e.title}截止" for e in policy.deadlines(slot)),
                requested=new,
                conflicts=blockers,
                event=slot,
                before=old,
                action=action,
            )
        out_of_window = (
            ("该时段在常规推荐窗口 08:00–22:00 之外，已保留你指定的时间。",)
            if new.occupies and not CalendarPolicy.in_window(new)
            else ()
        )
        if new.kind == Kind.DEADLINE:
            if not old:
                same_deadlines = [
                    e
                    for e in ctx.state.events
                    if not e.done
                    and e.kind == Kind.DEADLINE
                    and (
                        e.title_key == new.title_key
                        or (ctx.note is not None and Note.normalize_topic(e.title) == ctx.note.topic)
                    )
                ]
                if ctx.note is not None and len(same_deadlines) == 1:
                    prev = same_deadlines[0]
                    prev_note = ctx.state.note(prev.source)
                    if prev_note is None or prev_note.posted < ctx.note.posted:
                        migrated = replace(prev, begin=new.begin, source=ctx.note.uid)
                        if migrated == prev:
                            return ctx.reply("DUPLICATE", "已登记，无需重复添加", prev.title, prev.when)
                        old_src = (
                            f"原来源《{prev_note.title}》 {prev_note.posted:%m月%d日 %H:%M}"
                            if prev_note
                            else "原无关联通知"
                        )
                        return ctx.reply(
                            "MOVE",
                            "按较新通知核对改期",
                            f"确认后将「{prev.title}」更新为新截止并迁移来源关联，撤销可恢复旧时间与旧来源。",
                            f"原截止  {prev.when}（{old_src}）",
                            f"新截止  {migrated.when}（确认后迁移至《{ctx.note.title}》 {ctx.note.posted:%m月%d日 %H:%M}）",
                            event=migrated,
                            before=prev,
                            action=Action.UPDATE,
                        )
                if same_deadlines:
                    return ctx.reply(
                        "AMBIGUOUS", "已有同名截止事项", "如需调整，请使用「把事项名改到日期和钟点」。"
                    )
            why = (
                "未注明钟点，暂用 23:59。可在确认前修改。"
                if ctx.req.default_due
                else "截止点只提醒，不占用连续时段。",
            )
        if old:
            return ctx.reply(
                "MOVE",
                "核对改期",
                f"保留「{new.title}」的原标识。",
                *out_of_window,
                *pressure,
                *why,
                event=new,
                before=old,
                action=action,
            )
        if pressure:
            return ctx.reply(
                "PRESSURE",
                "有空档，但临近截止",
                "该时段内有待交事项。请先核对再决定。",
                *out_of_window,
                *pressure,
                event=new,
                action=action,
            )
        if new.kind == Kind.DEADLINE:
            return ctx.reply(
                "DEADLINE",
                "发现一项截止要求",
                f"{new.title} · {new.when}",
                *why,
                event=new,
                action=action,
            )
        return ctx.reply(
            "CREATE",
            "可以安排",
            f"{new.when} 没有冲突。",
            *out_of_window,
            f"已核对当天 {len(policy.events)} 项记录。",
            event=new,
            action=action,
        )
