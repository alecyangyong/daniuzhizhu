#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 汇总闸门 —— 读各步骤 outcome，统一判定。

★ 为什么单独成脚本（2026-12-06 实测）：
  原来这段逻辑写成 bash heredoc 内联在 ci.yml 里（`python - <<'PY'`），
  而 Windows runner 的默认 shell 是 pwsh —— heredoc 直接解析失败，
  ci-ok 步 exit 1 → 3 个 Windows job 全红，
  而 5 个 gate 的 conclusion 因 continue-on-error 全是 success，
  看上去「全绿但 CI 红」，极难定位。
  → 判据不该依赖 shell。挪进 .py 文件，任何 shell 都能跑，本地也能验。

用法（CI 里由 env 传入各步 outcome）：
    STEP_GUARD=success STEP_SCAN=success ... python scripts/ci-ok.py

退出码：0 = 全绿；1 = 有 gate 失败。
"""
import os
import sys

GATES = ("guard", "scan", "pytest", "ruff", "mypy")


def main() -> int:
    results = {k: os.environ.get("STEP_" + k.upper(), "") for k in GATES}
    # 空值表示该步被跳过（未执行）——不算通过，也不算失败，单独点名
    skipped = [k for k, v in results.items() if not v]
    failed = [k for k, v in results.items() if v and v != "success"]

    for k in GATES:
        v = results[k] or "skipped"
        print("  %-8s %s" % (k, v))

    # ★ 诊断盲区（2026-12-06 实测）：ci-ok 失败时 GitHub API 只给
    #   「Process completed with exit code 1」，看不出哪个 gate 红。
    #   用 workflow command 打成 annotation，API 侧可读。
    #   ★ 汇总闸门不能只报「我红了」，必须点名是谁红 —— 否则等于没汇总。
    def _annotate(level: str, msg: str) -> None:
        print("::%s::%s" % (level, msg))

    if skipped:
        _annotate("error", "ci-ok: 以下 gate 未执行（outcome 为空）→ %s"
                  % ", ".join(skipped))
    for k in failed:
        _annotate("error", "ci-ok: gate '%s' outcome=%s" % (k, results[k]))
    if not skipped and not failed:
        _annotate("notice", "ci-ok: all %d gates green" % len(GATES))

    if skipped:
        print("ci-ok FAILED: 以下 gate 未执行（outcome 为空）→ %s"
              % ", ".join(skipped))
        return 1
    if failed:
        print("ci-ok FAILED: %s" % ", ".join(failed))
        return 1
    print("ci-ok PASSED: all %d gates green" % len(GATES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
