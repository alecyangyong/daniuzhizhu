"""数据维度闸门测试 —— 每维一条断言，缺维必红。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from guard.data_gate import (  # noqa: E402
    DimensionGate,
    REQUIRED_DIMENSIONS,
    excel_row_budget,
)


def test_excel_budget_reserves_header():
    """★ 1,048,576 含表头 —— 数据只能放 1,048,575"""
    chunk, n = excel_row_budget(1048576)
    assert chunk == 1048575
    assert n == 2
    # 少一条正好一片
    chunk2, n2 = excel_row_budget(1048575)
    assert n2 == 1


def test_shard_sum_detects_missing_row():
    """★ 注入自检：分片少一行 → 必须变红"""
    g = DimensionGate(1000)
    assert not g.check_shard_sum("分片行数合计", [600, 399])
    assert not g.finish(verbose=False)


def test_shard_sum_full():
    g = DimensionGate(1000)
    assert g.check_shard_sum("分片行数合计", [600, 400])
    assert g.finish(verbose=False)


def test_dimension_coverage_detects_gap():
    """闸门维度覆盖：漏维必须被点名"""
    g = DimensionGate(10)
    g.check("条数", True)
    g.check("分片行数合计", True)
    missing = g.covers(REQUIRED_DIMENSIONS)
    assert "层级分布" in missing
    assert "注入自检" in missing
    assert "条数" not in missing


def test_required_dimensions_floor():
    """防止有人删掉维度清单让闸门变绿"""
    assert len(REQUIRED_DIMENSIONS) >= 10
