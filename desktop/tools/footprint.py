"""统计生产 Python 源码中有实际语法记号的行，注释、文档串和空行除外。"""

import ast
import csv
from pathlib import Path
from tokenize import COMMENT, DEDENT, ENDMARKER, INDENT, NEWLINE, NL, generate_tokens


class Footprint:
    ROOT = Path(__file__).resolve().parents[1]
    IGNORED = {COMMENT, ENDMARKER, DEDENT, NEWLINE, INDENT, NL}
    MODULES = {
        "智能体模块": ("agent/", "policy.py", "ui/assistant.py", "ui/intervals.py"),
        "领域与持久化": ("domain.py", "ports.py", "store.py"),
        "资料交换": ("bridge.py",),
        "桌面交互": ("ui/",),
        "启动与示例": ("",),
    }

    @classmethod
    def count(cls, path):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        strings = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module, ast.ClassDef))
                and ast.get_docstring(node, clean=False) is not None
            ):
                strings.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
        active = set()
        for t in generate_tokens(iter(text.splitlines(keepends=True)).__next__):
            if t.type not in cls.IGNORED:
                active.update(range(t.start[0], t.end[0] + 1))
        counted = active - strings
        return sum(
            1 for i, line in enumerate(text.splitlines(), 1) if line.strip() and i in counted
        )

    @classmethod
    def run(cls):
        groups = dict.fromkeys(cls.MODULES, 0)
        rows = []
        root = cls.ROOT / "xixu"
        for f in sorted(root.rglob("*.py")):
            name = f.relative_to(root).as_posix()
            module = next(k for k, v in cls.MODULES.items() if name.startswith(v))
            count = cls.count(f)
            groups[module] += count
            rows.append((module, "xixu/" + name, count))
        out = cls.ROOT / "build"
        out.mkdir(exist_ok=True)
        with (out / "footprint.csv").open("w", encoding="utf-8-sig", newline="") as dest:
            writer = csv.writer(dest)
            writer.writerow(["module", "file", "ncloc"])
            writer.writerows(rows)
        total = sum(groups.values())
        for k, v in groups.items():
            print(k, v, f"{v / total:.2%}")
        print("Total", total)


if __name__ == "__main__":
    Footprint.run()
