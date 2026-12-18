import hashlib
import json
import os
import struct
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QFileDialog, QMessageBox

from xixu.app import XixuApplication

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from tools.app_icon import AppIcon
from xixu.demo import SampleWeek
from xixu.domain import Batch
from xixu.store import SQLiteStore
from xixu.ui.brand import Emblem
from xixu.ui.dialogs import ChooseDay, EditEvent, InspectBatch, ReadNote, WriteNote
from xixu.ui.kit import Ink
from xixu.ui.theme import Themes
from xixu.ui.workbench import Workbench


class InteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle("Fusion")
        cls.qt.setStyleSheet(Ink.styles())

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clock = SampleWeek.clock()
        self.db = SQLiteStore(Path(temp.name) / "data.db", self.clock)
        SampleWeek.load(self.db)
        w = Workbench(self.db, self.clock, True)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        self.qt.processEvents()
        self.addCleanup(w.close)
        self.w = w

    def click(self, name):
        btn = next(b for b in self.w.findChildren(QPushButton, name) if b.isVisible())
        QTest.mouseClick(btn, Qt.LeftButton)
        self.qt.processEvents()

    def test_advice_confirm_undo(self):
        self.click("example0")
        self.assertEqual(self.w.assistant.plan.code, "ALTERNATIVE")
        self.click("confirm")
        self.assertEqual(len(self.w.state.events), 12)
        self.click("undo")
        self.click("confirm")
        self.assertEqual(len(self.db.snapshot().events), 11)
        self.assertEqual(len(self.db.changes()), 2)

    def test_preview_cancel_and_focus(self):
        self.click("day1")
        self.assertEqual(self.w.current.day, 15)
        self.w.assistant.entry.setText("明天下午两点安排补课")
        QTest.keyClick(self.w.assistant.entry, Qt.Key_Return)
        self.qt.processEvents()
        self.assertEqual(self.w.assistant.plan.code, "ALTERNATIVE")
        self.click("dismiss")
        self.assertEqual(self.db.snapshot().version, 1)
        self.assertIsNone(self.w.assistant.plan)

    def test_old_notice_does_not_navigate_away(self):
        self.click("nav1")
        self.w.notes.search.setText("开题")
        self.qt.processEvents()
        self.click("extract2")
        self.assertEqual(self.w.pages.currentIndex(), 1)
        self.assertEqual(self.w.assistant.plan.code, "SUPERSEDED")
        self.assertEqual(self.w.state.version, 1)
        self.click("extract1")
        self.assertEqual(self.w.assistant.plan.event.begin.day, 18)

    def test_new_notice_then_extract(self):
        self.click("nav1")
        self.w.notes.search.setText("开题")
        self.qt.processEvents()
        self.click("extract1")
        self.assertEqual(self.w.assistant.plan.code, "DEADLINE")
        self.click("confirm")
        linked = self.db.snapshot().latest.after
        self.assertEqual(self.w.state.note(linked.source).title, "开题材料")
        self.assertEqual((linked.begin.day, linked.title), (18, "开题材料"))

    def test_rollover_and_long_titles(self):
        for wide, high in ((1370, 820), (1024, 650), (945, 600)):
            self.w.resize(wide, high)
            self.qt.processEvents()
            self.assertLessEqual(self.w.width(), wide)
            self.click("example0")
            self.assertTrue(self.w.assistant.confirm.isVisible())
            self.assertGreater(self.w.assistant.confirm.width(), 72)
            self.click("dismiss")
            self.click("examples")

    def test_cli_in_process_self_test(self):
        result = self.db.path.with_name("verification.json")
        with patch.object(sys, "argv", ["xixu", "--self-test", str(result)]):
            app = XixuApplication()
            self.assertEqual(app.run(), 0)
            payload = json.loads(result.read_text(encoding="utf-8"))
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["slot"], "15:30–16:30")
            self.assertTrue(payload["readonly_ok"])
            self.assertTrue(payload["readback"])
            self.assertTrue(payload["notice_ok"])
            self.assertGreaterEqual(payload["search_hits"], 1)
            app.frame.close()

    def test_cli_self_test_preserves_existing_file_and_handles_bad_parent(self):
        import contextlib
        import io

        existing = self.db.path.with_name("existing.json")
        existing.write_text("KEEP-ORIGINAL", encoding="utf-8")
        err1 = io.StringIO()
        with (
            patch.object(sys, "argv", ["xixu", "--self-test", str(existing)]),
            contextlib.redirect_stderr(err1),
        ):
            app = XixuApplication()
            self.assertEqual(app.run(), 3)
        self.assertIn("already exists", err1.getvalue())
        self.assertEqual(existing.read_text(encoding="utf-8"), "KEEP-ORIGINAL")
        missing_parent = self.db.path.parent / "nonexistent_dir" / "out.json"
        err2 = io.StringIO()
        with (
            patch.object(sys, "argv", ["xixu", "--self-test", str(missing_parent)]),
            contextlib.redirect_stderr(err2),
        ):
            app = XixuApplication()
            self.assertEqual(app.run(), 4)
        self.assertIn("parent directory invalid", err2.getvalue())
        self.assertFalse(missing_parent.exists())

    def test_new_edit_delete_and_history(self):
        with patch.object(
            EditEvent, "exec", lambda d: (d.title.setText("路演"), d.save(), d.result())[-1]
        ):
            self.w.select_day(self.clock.now().date() + timedelta(days=6))
            self.w.edit()
        self.assertEqual(self.w.assistant.plan.event.title, "路演")
        self.w.accept(self.w.assistant.plan)
        row = self.w.state.latest.after
        with patch.object(
            EditEvent,
            "exec",
            lambda d: (
                d.title.setText("路演彩排"),
                d.place.setText("会议室"),
                d.save(),
                d.result(),
            )[-1],
        ):
            self.w.edit(row)
        self.w.accept(self.w.assistant.plan)
        updated = self.w.state.latest.after
        self.assertEqual((updated.title, updated.place), ("路演彩排", "会议室"))
        with patch.object(EditEvent, "exec", lambda d: (d.remove(), d.result())[-1]):
            self.w.edit(updated)
        self.w.accept(self.w.assistant.plan)
        self.w.navigate(2)
        self.qt.processEvents()
        self.assertEqual(len(self.db.changes()), 3)
        self.assertNotIn(updated, self.w.state.events)
        self.w.undo()
        self.w.accept(self.w.assistant.plan)
        self.assertIn(updated, self.w.state.events)

    def test_dialog_corrections(self):
        e = EditEvent(self.w, self.clock.now().date())
        e.save()
        self.assertTrue(e.error.text())
        note = WriteNote(self.w, self.clock.now())
        note.save()
        self.assertTrue(note.error.text())
        self.w.ask("明天14点安排读书会")
        with patch.object(
            EditEvent, "exec", lambda d: (d.title.setText("第二次读书会"), d.save(), d.result())[-1]
        ):
            self.w.revise(self.w.assistant.plan)
        self.assertEqual(self.w.assistant.plan.event.title, "第二次读书会")
        self.w.agenda.shift(7)
        with patch.object(ChooseDay, "exec", return_value=1):
            self.w.jump()
        self.assertEqual(self.w.current.day, 22)

    def test_collect_and_open_note(self):
        self.w.navigate(1)
        with patch.object(
            WriteNote,
            "exec",
            lambda d: (
                d.title.setText("分工"),
                d.body.setPlainText("明天下午5点交文案"),
                d.save(),
                d.result(),
            )[-1],
        ):
            self.w.add_note()
        with patch.object(ReadNote, "exec", return_value=1):
            self.w.inspect(self.w.state.notes[0])
        self.assertEqual(self.w.assistant.plan.event.title, "文案")
        self.w.accept(self.w.assistant.plan)
        self.assertTrue(self.w.state.latest.after.source)

    def test_file_picker_and_no_overwrite(self):
        directory = self.db.path.parent
        with (
            patch.object(QMessageBox, "information"),
            patch.object(QMessageBox, "warning") as warnings,
        ):
            for action, filename in [(self.w.backup, "clone.db"), (self.w.export, "copy.json")]:
                path = directory / filename
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                    action()
                    original = path.read_bytes()
                    action()
                    self.assertEqual(path.read_bytes(), original)
            self.assertEqual(warnings.call_count, 2)
            raw = json.loads(path.read_text(encoding="utf8"))
            raw["notes"].append(dict(raw["notes"][0], id="copy", title="测试新记录"))
            path.write_text(json.dumps(raw), encoding="utf8")
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
                patch.object(InspectBatch, "exec", return_value=1),
            ):
                self.w.load()
                self.assertEqual(len(self.w.state.notes), 5)

    def test_space_switch_preserves_separation(self):
        target = self.db.path.with_name("private")
        with patch.object(
            sys, "argv", ["xixu", "--self-test", "unused", "--data-dir", str(target)]
        ):
            app = XixuApplication()
        self.assertTrue(app.open_space(True))
        self.addCleanup(app.demo_root.cleanup)
        app.frame.switch_space()
        self.assertFalse(app.frame.demo)
        self.assertFalse(app.frame.state.events)
        app.frame.assistant.entry.setText("未发送")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            app.frame.switch_space()
        self.assertFalse(app.frame.demo)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            app.frame.switch_space()
        self.assertTrue(app.frame.demo)
        self.assertEqual(len(app.frame.state.events), 11)
        app.frame.close()

    def test_resubmit_question_keeps_state(self):
        for text in ("明天14点能开会不", "明天15:30开会行不行", "查一查明天14点安排"):
            with self.subTest(text=text):
                self.w.ask(text)
                self.qt.processEvents()
                self.assertFalse(self.w.assistant.plan.writable)
                self.assertIn(
                    "只读",
                    [
                        label.text()
                        for label in self.w.assistant.findChildren(QLabel)
                        if label.isVisible()
                    ],
                )
                self.assertFalse(
                    any(b.isVisible() for b in self.w.findChildren(QPushButton, "confirm"))
                )
                self.assertEqual(self.db.changes(), ())
        self.w.ask("明天还有哪些作业没交")
        self.qt.processEvents()
        self.click("refill")
        self.assertEqual(self.w.assistant.entry.text(), "明天还有哪些作业没交")
        self.assertEqual(self.w.state.version, 1)

    def test_midnight_advances_selected_today_only(self):
        d = self.w.current
        self.clock._instant += timedelta(days=1)
        self.w.midnight()
        self.assertEqual(self.w.current, d + timedelta(days=1))
        self.w.select_day(d)
        self.clock._instant += timedelta(days=1)
        self.w.midnight()
        self.assertEqual(self.w.current, d)

    def test_palette_change_preserves_draft_plan_and_receipt(self):
        with patch.object(sys, "argv", ["xixu", "--self-test", "unused"]):
            app = XixuApplication()
        self.assertTrue(app.open_space(True))
        self.addCleanup(app.demo_root.cleanup)
        app.frame.ask("明天14点安排读书会")
        plan = app.frame.assistant.plan
        app.frame.assistant.entry.setText("另一条未发送草稿")
        app.set_palette(Themes.AMBER)
        self.assertIs(app.frame.assistant.plan, plan)
        self.assertEqual(app.frame.assistant.entry.text(), "另一条未发送草稿")
        app.frame.accept(plan)
        app.set_palette(Themes.MARINE)
        self.assertEqual(app.frame.assistant.result[0], plan)
        self.assertEqual(len(app.frame.store.changes()), 1)
        app.set_palette(Themes.PRISM)
        app.frame.close()

    def test_appearance_keys_and_previous_default(self):
        for key in ("iris", "", "tide", "unknown"):
            self.assertIs(Themes.find(key), Themes.PRISM)
        for theme in Themes.ALL:
            self.assertIs(Themes.find(theme.key), theme)

    def test_headers_use_the_original_harmony_icon(self):
        digest = hashlib.sha256(Emblem.ORIGINAL.read_bytes()).hexdigest()
        self.assertEqual(digest, "9e81639ca50c4f51ec1d7a22a036da9a341a22ed3a4c62dc561a4542b1d6b8e7")
        brand = self.w.sidebar.mark
        helper = self.w.assistant.findChild(Emblem, "assistantEmblem")
        self.assertNotEqual(brand.objectName(), helper.objectName())
        self.assertEqual(brand.logo.width(), 512)
        self.assertEqual(brand.logo.toImage(), helper.logo.toImage())
        self.assertIn("Sparkles", Ink.paths)

    def _icon_frames(self, data):
        self.assertEqual(struct.unpack_from("<HHH", data), (0, 1, len(AppIcon.SIZES)))
        offset = 6 + 16 * len(AppIcon.SIZES)
        for i, size in enumerate(AppIcon.SIZES):
            w, h, colors, reserved, planes, depth, length, pos = struct.unpack_from(
                "<4B2H2I", data, 6 + 16 * i
            )
            self.assertEqual((w or 256, h or 256), (size, size))
            self.assertEqual((colors, reserved, planes, depth, pos), (0, 0, 1, 32, offset))
            offset += length
            frame = QImage.fromData(data[pos:offset], "PNG")
            self.assertEqual((frame.width(), frame.height()), (size, size))
            self.assertTrue(frame.hasAlphaChannel())
            rgba = frame.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
            yield bytes(rgba.constBits())
        self.assertEqual(offset, len(data))

    def test_desktop_icon_supplies_each_native_size(self):
        icon = self.w.windowIcon()
        self.assertFalse(icon.isNull())
        self.assertEqual({s.width() for s in icon.availableSizes()}, set(AppIcon.SIZES))
        shipped = AppIcon.PATH.read_bytes()
        self.assertEqual(
            hashlib.sha256(shipped).hexdigest(),
            "97981bf1ec213003c1aa1caa376191729634c9f8ddc15883d348add869a0d3a1",
        )
        # Qt 的缩放舍入和 PNG 压缩可能随平台变化。固定发布图标，逐帧比较重建结果。
        compiled = AppIcon.compile()
        frames = zip(self._icon_frames(shipped), self._icon_frames(compiled), strict=True)
        for size, (original, rebuilt) in zip(AppIcon.SIZES, frames, strict=True):
            with self.subTest(size=size):
                delta = [abs(x - y) for x, y in zip(original, rebuilt, strict=True)]
                if compiled != shipped:
                    print(f"ICO {size}px: max delta {max(delta)}, mean {sum(delta)/len(delta):.4f}")
                self.assertLessEqual(max(delta), 3)
                self.assertLessEqual(sum(delta) / len(delta), 0.5)
        for size in AppIcon.SIZES:
            image = icon.pixmap(size, size).toImage()
            self.assertTrue(image.hasAlphaChannel())
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertGreater(image.pixelColor(size // 2, size // 2).alpha(), 175)

    def test_compact_mode_keeps_both_symbols(self):
        for width in (1344, 945, 1120):
            self.w.resize(width, 610)
            self.qt.processEvents()
            self.assertEqual(self.w.sidebar.name.isVisible(), width >= 1120)
            for name in ("appEmblem", "assistantEmblem"):
                glyph = self.w.findChild(Emblem, name)
                self.assertTrue(glyph.isVisible())
                self.assertEqual(glyph.visibleRegion().boundingRect(), glyph.rect())

    def test_primary_text_contrast(self):
        def lum(color):
            s = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
            return sum(
                (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) * w
                for c, w in zip(s, (0.2126, 0.7152, 0.0722), strict=True)
            )

        for theme in Themes.ALL:
            for dark, light in (
                (theme.primary, "#FFFFFF"),
                (theme.primary, theme.tint),
                (theme.night, theme.horizon),
                (Ink.SUB, theme.wave),
                (theme.accent, "#FFFFFF"),
                (theme.primary, theme.active),
                (Ink.SUB, theme.active),
                (theme.cool, "#FFFFFF"),
                (theme.night, theme.wave),
                (theme.night, theme.active),
                (Ink.TEXT, theme.paper),
                (Ink.QUIET, theme.paper),
                (Ink.QUIET, theme.active),
                (theme.fire, "#FFFFFF"),
            ):
                self.assertGreaterEqual(
                    (lum(light) + 0.05) / (lum(dark) + 0.05), 4.5, (dark, light)
                )

    def test_editor_values(self):
        day = self.clock.now().date()
        edit = EditEvent(self.w, day)
        edit.title.setText("校内讨论")
        edit.save()
        self.assertEqual(edit.value.begin.date(), day)
        note = WriteNote(self.w, self.clock.now())
        note.title.setText("新通知")
        note.body.setPlainText("周五提交材料")
        note.save()
        self.assertEqual(note.value.posted, self.clock.now())
        for d in (
            ReadNote(self.w, note.value),
            ChooseDay(self.w, day),
            InspectBatch(self.w, Batch(1, (), (note.value,))),
        ):
            self.assertGreater(d.width(), 300)

    def test_done_and_open(self):
        self.click("markDone")
        self.click("confirm")
        self.assertFalse(self.db.snapshot().events[0].done)
        self.click("markDone")
        self.click("confirm")
        self.assertTrue(self.db.snapshot().events[0].done)

    def test_empty_database_does_not_seed(self):
        empty = SQLiteStore(self.db.path.with_name("empty.db"), self.clock)
        w = Workbench(empty, self.clock)
        self.addCleanup(w.close)
        for i in (0, 1, 2, 3):
            w.navigate(i)
        self.assertEqual(w.state.version, 0)

    def test_competing_change_requests_a_refresh(self):
        self.click("example0")
        self.db.apply(self.w.agent.advise("今天晚上7点安排散步"))
        self.click("confirm")
        self.assertIsNone(self.w.assistant.plan)
        self.assertEqual(self.w.state.version, 2)
        self.assertFalse(any(e.title == "小组讨论" for e in self.w.state.events))

    def test_toggle_hides_edit_pencil_and_non_dialog_hides_refill(self):
        self.click("markDone")
        self.assertEqual(self.w.assistant.plan.code, "MANUAL_TOGGLE")
        self.assertFalse(
            any(b.isVisible() for b in self.w.assistant.findChildren(QPushButton, "editPlan"))
        )
        self.click("dismiss")
        # 旧通知提取只读视图不得出现会把系统描述填回输入框的“重新编辑”按钮
        self.click("nav1")
        self.w.notes.search.setText("开题")
        self.qt.processEvents()
        self.click("extract2")
        self.assertEqual(self.w.assistant.plan.code, "SUPERSEDED")
        self.assertFalse(
            any(b.isVisible() for b in self.w.assistant.findChildren(QPushButton, "refill"))
        )

    def test_compact_viewport_places_change_card_above_interval_view(self):
        self.w.resize(945, 600)
        self.qt.processEvents()
        self.click("example0")
        card = self.w.assistant.findChild(QWidget, "changeCard")
        self.assertIsNotNone(card)
        self.assertTrue(card.isVisible())
        from xixu.ui.intervals import IntervalView

        iv = self.w.assistant.findChild(IntervalView)
        self.assertIsNotNone(iv)
        self.assertLess(card.y(), iv.y())
        # 确认视图区域首屏即可看清目标变更卡片
        self.assertLess(card.y() + card.height(), self.w.assistant.area.viewport().height() + 24)

    def test_agenda_global_search_and_note_delete_guard(self):
        self.w.agenda.search.setText("摄影")
        self.qt.processEvents()
        self.assertEqual(len(self.w.agenda.active_rows), 1)
        self.assertEqual(self.w.agenda.active_rows[0].item.title, "校园摄影散步")
        self.w.agenda.search.clear()
        self.qt.processEvents()
        # 从新通知创建带来源的日程，随后删除该通知应被引用约束拦截，无关联通知可删除
        self.click("nav1")
        self.w.notes.search.setText("开题")
        self.qt.processEvents()
        self.click("extract1")
        self.click("confirm")
        linked = self.db.snapshot().latest.after
        ref_note = self.db.snapshot().note(linked.source)
        free_note = next(n for n in self.db.snapshot().notes if n.title == "读书会")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.w.delete_note(ref_note)
            self.assertIn("关联", self.w.assistant.message)
            self.assertEqual(len(self.db.snapshot().notes), 4)
            self.w.delete_note(free_note)
            self.assertEqual(len(self.db.snapshot().notes), 3)

    def test_resume_preserves_agenda_search_and_turn_memory(self):
        self.w.agenda.search.setText("摄影")
        self.w.ask("明天14点开会行不行？")
        self.assertIsNotNone(self.w.agent.memory)
        rebuilt = Workbench(self.db, self.clock, True)
        self.addCleanup(rebuilt.close)
        rebuilt.resume(self.w)
        self.assertEqual(rebuilt.agenda.search.text(), "摄影")
        self.assertEqual(rebuilt.agent.memory, self.w.agent.memory)
        follow = rebuilt.agent.advise("那就按建议时间安排小组讨论")
        self.assertEqual((follow.code, follow.event.slot), ("CREATE", "15:30–16:30"))
