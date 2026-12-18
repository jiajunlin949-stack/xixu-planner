import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QLocale, QSettings, QStandardPaths, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from .demo import SampleWeek
from .domain import Clock, Problem
from .store import SQLiteStore
from .ui.kit import Ink
from .ui.theme import Themes
from .ui.workbench import Workbench


class XixuApplication:
    def __init__(self):
        parser = argparse.ArgumentParser(description="汐序 · 日程工作台")
        parser.add_argument("--demo", action="store_true", help="独立演示空间，每次从样例重新开始")
        parser.add_argument(
            "--self-test", type=Path, metavar="RESULT_JSON", help="在临时库验证关键流程"
        )
        parser.add_argument("--data-dir", type=Path, help="自定义个人数据位置")
        self.args = parser.parse_args()
        self.app = QApplication.instance() or QApplication([sys.argv[0]])
        self.app.setApplicationName("XixuDesk")
        self.app.setStyle("Fusion")
        QLocale.setDefault(QLocale(QLocale.Chinese, QLocale.China))
        self.folder = self.args.data_dir or Path(
            QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
        )
        self.settings = QSettings(str(self.folder / "appearance.ini"), QSettings.IniFormat)
        Ink.theme = (
            Themes.PRISM
            if self.args.self_test
            else Themes.find(self.settings.value("palette", Themes.PRISM.key))
        )
        self.app.setStyleSheet(Ink.styles())
        self.demo_root = None
        self.frame = None

    def set_palette(self, palette):
        if palette == Ink.theme:
            return
        old_theme = Ink.theme
        Ink.theme = palette
        self.app.setStyleSheet(Ink.styles())
        if self.open_space(self.frame.demo, restore=True):
            if not self.args.self_test:
                self.settings.setValue("palette", palette.key)
                self.settings.sync()
        else:
            Ink.theme = old_theme
            self.app.setStyleSheet(Ink.styles())

    def open_space(self, demo: bool, restore=False):
        try:
            if demo and not self.demo_root:
                self.demo_root = TemporaryDirectory(prefix="xixu-demo-")
            clock = SampleWeek.clock() if demo else Clock()
            path = (
                Path(self.demo_root.name) / "sample.sqlite3"
                if demo
                else self.folder / "xixu.sqlite3"
            )
            store = SQLiteStore(path, clock)
            if demo:
                SampleWeek.load(store)
            new = Workbench(store, clock, demo, self.open_space)
            new.appearance.connect(self.set_palette)
        except (OSError, Problem) as exc:
            if self.args.self_test:
                raise
            QMessageBox.critical(self.frame, "无法打开资料", str(exc))
            return False
        if self.frame:
            new.setGeometry(self.frame.geometry())
            if restore:
                new.resume(self.frame)
            if self.frame.isMaximized():
                new.setWindowState(Qt.WindowMaximized)
        else:
            available = self.app.primaryScreen().availableGeometry()
            new.resize(min(1370, available.width() - 32), min(842, available.height() - 64))
            new.move(available.center() - new.rect().center())
        if self.args.self_test:
            new.setAttribute(Qt.WA_DontShowOnScreen)
        new.show()
        old, self.frame = self.frame, new
        if old:
            old.close()
            old.deleteLater()
        return True

    @staticmethod
    def _emit_stderr(message: str) -> None:
        if sys.stderr is not None:
            try:
                sys.stderr.write(message + "\n")
                sys.stderr.flush()
            except OSError:
                pass

    def self_test(self, target: Path) -> int:
        # 严格保护已有目标文件与异常路径：不覆盖、不弹出阻塞框、立即返回非零状态码
        try:
            if target.exists():
                self._emit_stderr(f"self-test target already exists: {target}")
                return 3
            if not target.parent.exists() or not target.parent.is_dir():
                self._emit_stderr(f"self-test parent directory invalid: {target.parent}")
                return 4
        except OSError as exc:
            self._emit_stderr(f"self-test path error: {exc}")
            return 4

        result = {}
        try:
            self.open_space(True)
            f = self.frame
            self.app.processEvents()
            # 1) 只读问句校验（不得写库或出确认按钮）
            f.assistant.entry.setText("明天14点开会行不行？")
            f.assistant.submit()
            self.app.processEvents()
            readonly_plan = f.assistant.plan
            result["readonly_ok"] = (
                readonly_plan is not None
                and readonly_plan.code == "BUSY"
                and not readonly_plan.writable
                and f.store.snapshot().version == 1
            )
            # 2) 冲突排程、时段校验、确认与回读
            f.assistant.entry.setText("明天下午两点安排小组讨论")
            f.assistant.submit()
            self.app.processEvents()
            plan = f.assistant.plan
            result["choice"] = plan.code
            result["slot"] = plan.event.slot if plan.event else ""
            f.assistant.confirm.click()
            self.app.processEvents()
            after_save = f.store.snapshot()
            saved_event = next((e for e in after_save.events if e.title == "小组讨论"), None)
            result["saved"] = len(after_save.events) == 12 and saved_event is not None
            result["readback"] = (
                saved_event is not None
                and saved_event.slot == "15:30–16:30"
                and after_save.version == 2
                and len(f.store.changes()) == 1
            )
            # 3) 新旧通知拦截与离线检索能力校验
            old_note = min(
                (n for n in after_save.notes if n.title == "开题材料"), key=lambda n: n.posted
            )
            notice_plan = f.agent.advise(source=old_note.uid)
            hits = f.store.search_notes("开题材料", limit=3)
            result["notice_ok"] = notice_plan.code == "SUPERSEDED" and not notice_plan.writable
            result["fts5_ready"] = bool(f.store.fts_enabled)
            result["search_hits"] = len(hits)
            # 4) 撤销与日志校验
            f.undo()
            self.app.processEvents()
            f.assistant.confirm.click()
            self.app.processEvents()
            after_undo = f.store.snapshot()
            result["restored"] = len(after_undo.events) == 11 and after_undo.version == 3
            result["journal"] = len(f.store.changes())
            result["ok"] = (
                result["readonly_ok"]
                and result["choice"] == "ALTERNATIVE"
                and result["slot"] == "15:30–16:30"
                and result["saved"]
                and result["readback"]
                and result["notice_ok"]
                and result["search_hits"] >= 1
                and result["restored"]
                and result["journal"] == 2
            )
        except Exception as e:
            result.update(ok=False, error=type(e).__name__, reason=str(e))
        try:
            with target.open("x", encoding="utf-8") as out:
                json.dump(result, out, ensure_ascii=False, indent=2)
        except FileExistsError:
            self._emit_stderr(f"self-test target already exists: {target}")
            return 3
        except OSError as exc:
            self._emit_stderr(f"self-test output failed: {exc}")
            return 4
        return 0 if result["ok"] else 2

    def run(self):
        try:
            if self.args.self_test:
                return self.self_test(self.args.self_test)
            if not self.open_space(self.args.demo):
                return 1
            return self.app.exec()
        finally:
            if self.demo_root:
                self.demo_root.cleanup()
