"""从仓库根目录运行 python -m tools.build。仅在 dist 下生成一个可独立复制的目录。"""

import os
import shutil
import sys
from pathlib import Path

import PyInstaller.__main__


class Distribution:
    ROOT = Path(__file__).resolve().parents[1]
    KEEP_TRANSLATIONS = ("zh_CN", "zh_TW", "en")

    @classmethod
    def _prune_translations(cls, target: Path) -> None:
        """精简非中英文 Qt 翻译文件（保留中文与英文语言包），降低分发体积。"""
        trans = target / "_runtime" / "PySide6" / "translations"
        if not trans.is_dir():
            return
        for qm in trans.glob("*.qm"):
            if not any(tag in qm.name for tag in cls.KEEP_TRANSLATIONS):
                qm.unlink(missing_ok=True)

    @classmethod
    def build(cls):
        os.chdir(cls.ROOT)
        PyInstaller.__main__.run(
            [
                "--noconfirm",
                "--clean",
                "--windowed",
                "--onedir",
                "--noupx",
                "--name",
                "Xixu",
                "--contents-directory",
                "_runtime",
                "--icon",
                "xixu/assets/mark.ico",
                "--add-data",
                "xixu/assets;xixu/assets",
                "--exclude-module",
                "PySide6.QtNetwork",
                "--exclude-module",
                "PySide6.QtQml",
                "--exclude-module",
                "PySide6.QtQuick",
                "--exclude-module",
                "PySide6.QtWebEngineCore",
                "--exclude-module",
                "tkinter",
                "--exclude-module",
                "pytest",
                "xixu/__main__.py",
            ]
        )
        target = cls.ROOT / "dist" / "Xixu"
        cls._prune_translations(target)
        shutil.copytree("licenses", target / "licenses", dirs_exist_ok=True)
        shutil.copy2("LICENSE", target / "licenses" / "GPL-3.0.txt")
        shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", target / "licenses" / "Python.txt")
        shutil.copy2("xixu/assets/LUCIDE-LICENSE.txt", target / "licenses")
        shutil.copy2("docs/first-run.txt", target / "使用说明.txt")
        shutil.copy2("tools/offline-check.cmd", target / "离线自检.cmd")
        (target / "一键演示.cmd").write_bytes(
            b'@echo off\r\nstart "" "%~dp0Xixu.exe" --demo\r\n'
        )


if __name__ == "__main__":
    Distribution.build()
