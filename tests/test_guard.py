"""架构闸门反向自测 —— 每条规则必须证明「BAD 变红 / GOOD 变绿」。

★ 这不是形式主义：实测过两条规则因前置条件把 BAD_SAMPLE 挡掉，
  自测立刻报红。没有这一层，「11 条规则全绿」可能只是 11 条都没真正生效。
"""
import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from guard.checker import RULES  # noqa: E402


def _apply(rule, sample, path):
    """跑单条规则；JS 规则（带 SAMPLE_PATH）跳过 ast.parse，直接传文本"""
    sample_path = getattr(rule, "SAMPLE_PATH", None)
    if sample_path:
        return rule(sample_path, None, sample)
    return rule(path, ast.parse(sample), sample)


@pytest.mark.parametrize("name,rule", RULES, ids=[n for n, _ in RULES])
def test_rule_catches_original_mistake(name, rule):
    """注入原始错误代码 → 闸门必须变红"""
    bad = getattr(rule, "BAD_SAMPLE", None)
    assert bad is not None, "%s 没有 BAD_SAMPLE，无法自证能抓错" % name
    findings = _apply(rule, bad, "<injected>")
    assert findings, (
        "%s 反向自测失败：注入原始错误代码后闸门仍是绿的（= 假绿）。\n"
        "原始错误：%s\n原因：%s" % (name, bad, getattr(rule, "WHY", ""))
    )


@pytest.mark.parametrize("name,rule", RULES, ids=[n for n, _ in RULES])
def test_rule_does_not_flag_correct_code(name, rule):
    """正确写法不能误报（否则闸门会被当噪音关掉）"""
    good = getattr(rule, "GOOD_SAMPLE", None)
    assert good is not None, "%s 没有 GOOD_SAMPLE" % name
    findings = _apply(rule, good, "<correct>")
    assert not findings, "%s 误报正确代码：%s" % (name, findings)


def test_rule_count_floor():
    """规则数下限断言——防止有人清空 RULES 让闸门变绿"""
    assert len(RULES) >= 9, "架构闸门规则数 %d < 9，可能被裁剪" % len(RULES)


def test_every_rule_has_why():
    """每条规则必须写清楚为什么存在，便于审核"""
    for name, rule in RULES:
        assert getattr(rule, "WHY", ""), "%s 没写 WHY" % name


def test_exemption_ledger_has_reasons():
    """★ 豁免台账必须带理由且有下限——防止有人清空台账让闸门变绿"""
    from guard.checker import WRITE_ONLY_EXEMPTIONS
    assert len(WRITE_ONLY_EXEMPTIONS) >= 3, "豁免台账过少，可能被清空"
    for filename, reason in WRITE_ONLY_EXEMPTIONS.items():
        assert len(reason) >= 12, "%s 的理由太短，无法复核" % filename
