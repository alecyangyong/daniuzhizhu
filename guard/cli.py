"""guard CLI —— 架构闸门入口。

用法：
    python -m guard.cli <文件...>          # 检查指定文件
    python -m guard.cli --dir <目录>       # 检查目录下所有 .py
    python -m guard.cli --self-test        # 规则自身的反向自测
    python -m guard.cli --all              # 自测 + 扫描 scripts/kinds/tests
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checker import RULES, run_all, self_check

ROOT = Path(__file__).resolve().parent.parent


def _collect(dirs: list[str]) -> list[str]:
    files: list[str] = []
    for d in dirs:
        p = Path(d)
        if not p.is_absolute():
            p = ROOT / p
        if p.exists():
            for x in p.rglob("*"):
                if x.suffix in {".py", ".js"} and "__pycache__" not in str(x):
                    files.append(str(x))
    return sorted(set(files))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="daniuzhizhu 架构闸门")
    ap.add_argument("files", nargs="*", help="要检查的 .py 文件")
    ap.add_argument("--dir", action="append", default=[], help="检查目录（可多次）")
    ap.add_argument("--self-test", action="store_true", help="只跑规则反向自测")
    ap.add_argument("--all", action="store_true", help="自测 + 扫描 scripts/kinds/tests")
    ap.add_argument("--list-rules", action="store_true", help="列出所有规则")
    args = ap.parse_args(argv)

    if args.list_rules:
        print("架构闸门规则（%d 条）：" % len(RULES))
        for name, rule in RULES:
            print("  %-28s %s" % (name, getattr(rule, "WHY", "")))
        return 0

    if args.self_test or args.all:
        print("=== 规则反向自测（BAD 必须红 / GOOD 必须绿）===")
        fails = self_check()
        for name, rule in RULES:
            print("  [OK] %s" % name)
        if fails:
            print("\n[XX] 自测失败 %d 项：" % len(fails))
            for f in fails:
                print("  - " + f)
            return 1
        print("  全部 %d 条规则自测通过" % len(RULES))

    if args.self_test and not args.all:
        return 0

    dirs = list(args.dir)
    if args.all:
        dirs = ["scripts", "kinds", "tests"]
    files = list(args.files) + _collect(dirs)

    if not files:
        print("用法：python -m guard.cli <文件...> | --all | --self-test")
        return 2

    print("\n=== 扫描 %d 个文件 ===" % len(files))
    findings = run_all(files)
    if findings:
        print("\n[XX] 发现 %d 处违规：" % len(findings))
        for finding in findings:
            print("  " + str(finding))
        return 1
    print("  [OK] 无违规")
    return 0


if __name__ == "__main__":
    sys.exit(main())
