"""数据维度闸门 —— 按「数据维度」列清单，不按「文件清单」列。

★ 事故来源：闸门 36/36 全绿但交付 Excel 比源 CSV 少 1 条。
  原因：分片行数合计这一维没人管。
  → 凡是多个文件/分片拼起来等于全集的，必须有一条合计断言。

用法：
    from guard.data_gate import DimensionGate
    g = DimensionGate(source_count=1000)
    g.check("分片行数合计", sum(shard_counts) == 1000, "%d vs 1000" % sum(shard_counts))
    ok = g.finish()
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass
class DimensionGate:
    """按维度累积断言，finish() 统一判定。

    与 assertTrue 的差别：这里强制登记「维度名」，漏一维在清单里一眼可见。
    """
    expected_total: int | None = None
    results: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, dimension: str, condition: bool, detail: str = "") -> bool:
        self.results.append((dimension, bool(condition), detail))
        return bool(condition)

    def check_shard_sum(self, dimension: str, shard_counts: Iterable[int]) -> bool:
        """分片行数合计 == 源行数（最易漏的一维）"""
        counts = list(shard_counts)
        total = sum(counts)
        if self.expected_total is None:
            raise ValueError("check_shard_sum 需要先声明 expected_total")
        return self.check(
            dimension,
            total == self.expected_total,
            "分片 %d 段合计 %d，源 %d" % (len(counts), total, self.expected_total),
        )

    def covers(self, required: Iterable[str]) -> list[str]:
        """返回漏掉的维度——用于「闸门维度覆盖」自检"""
        have = {d for d, _ok, _detail in self.results}
        return [d for d in required if d not in have]

    def finish(self, verbose: bool = True) -> bool:
        failed = [(d, detail) for d, ok, detail in self.results if not ok]
        if verbose:
            for d, ok, detail in self.results:
                print("  %s %-24s %s" % ("OK" if ok else "XX", d, detail))
        if failed:
            print("  [XX] %d 维未通过：" % len(failed))
            for d, detail in failed:
                print("    - %s %s" % (d, detail))
            return False
        print("  [OK] %d 维全部通过" % len(self.results))
        return True


# ---------------------------------------------------------------------------
# 标准维度清单（每个交付至少要覆盖这些）
# ---------------------------------------------------------------------------
REQUIRED_DIMENSIONS = (
    "条数",
    "层级分布",
    "性质分布",
    "索引行数",
    "分片行数合计",
    "名称一致性",
    "空值数",
    "字段完整度",
    "文档数字绑定",
    "注入自检",
)


def excel_row_budget(total_rows: int, max_rows: int = 1048576) -> tuple[int, int]:
    """返回 (每片数据行数, 分片数)。上限含表头 → 数据只能放 max_rows-1。"""
    chunk = max_rows - 1
    if chunk <= 0:
        raise ValueError("max_rows 必须 > 1")
    n = (total_rows + chunk - 1) // chunk
    return chunk, n


def verify_shard_actual_counts(paths: Iterable[str], expect_each: int | None = None) -> list[int]:
    """读回校验实际行数 —— 不信任「写完就是对的」。

    openpyxl 的 write_only 模式静默丢弃超界行，不抛异常、不报警告。
    """
    from openpyxl import load_workbook

    counts: list[int] = []
    for p in paths:
        wb = load_workbook(p, read_only=True, data_only=True)
        try:
            n = 0
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    if row and any(v is not None for v in row):
                        n += 1
            counts.append(n)
        finally:
            wb.close()
    if expect_each is not None:
        for i, n in enumerate(counts):
            if n != expect_each:
                raise RuntimeError("分片 %d 实际 %d 行 != 预期 %d 行（可能被静默丢弃）" % (i, n, expect_each))
    return counts
