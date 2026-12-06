# daniuzhizhu · 大牛助手

> 全国 POI 批量抓取 + **验数闸门**。核心不是抓得快，而是「任何静默错误都会变红」。

这是 `daniuzhuashunengshou` v1.1 的重写版（v2.0）。业务链路不变，
但把历史上所有「假绿」事故做成了**可执行断言**——写在文档里的铁律靠人记，
写成闸门才能自动防。

## 为什么重写

真实踩过的坑（都不是理论风险）：

| 事故 | 后果 |
|---|---|
| Excel 单 Sheet 上限 1,048,576 行**含表头**，按数据行切分 | 每片末行被 `xlsxwriter` 静默丢弃，交付少 1 条，36/36 断言全绿 |
| 清洗层与闸门共用「交警/巡警」缩写词表 | 全称「交通警察」漏了 1,850 条，两边盲区一致 → 一起绿 |
| 字段名校验用 `[a-z]+\d{1,3}` | 废弃口径 `keyword1` 被放行，旧字段调新接口必被拒 |
| 正则末尾悬空 `\|` | 匹配空串，76,029 条医院全被标「民营」 |
| 抓取全失败仍 `exit(0)` | 调度器以为成功，静默交付空表 |
| 注册器在原始文本上扫配置 | 注释掉的档位被当成「已注册」，线上报未知档案类型 |

## 工程纪律（参照 Scrapling）

- **依赖分层**：核心零依赖，`[excel]` / `[check]` / `[all]` 按需装。
- **架构闸门**：11 条 AST 规则，每条配 BAD/GOOD 样本，`pytest` 强制证明能变红。
- **汇总闸门**：各检查 `continue-on-error`，最后 `if: always()` 统一判定（CI）。
- **豁免台账**：集中登记 + 必须带理由 + 下限断言，不许散落在注释里。
- **AI 贡献披露**：见 `AI_POLICY.md`，要求「本人理解 + 具体证据 + 自证变红」。

## 快速开始

```bash
git clone https://github.com/alecyangyong/daniuzhizhu.git
cd daniuzhizhu
pip install -e ".[all]"

# 闸门自检：11 条规则必须 BAD 红 / GOOD 绿
python -m guard.cli --self-test
python -m pytest tests/

# 扫描全部脚本
python -m guard.cli --all

# 文档一致性闸门（A~J 10 维 + 29 类注入自检）
python scripts/verify-skill-doc.py
python scripts/verify-skill-doc.py --selftest
```

## 抓取流程

```bash
S=scripts

# ① 区划清单（全国 3223 个唯一县级 adcode）
node $S/fetch-national-districts.js --out national-districts.csv --concurrency 6

# ② 探码（多城市交叉取并集；必须传县级 adcode）
node $S/discover-typecodes-multi.js --type 070000 \
  --city 110101,310101,440103,510107,530103 --pages 8

# ③ 抓取（typecode 抓主体 + 关键词补标错）
node $S/fetch-poi-by-type.js --counties national-districts.csv \
  --types 071100,071400 --keywords "桑拿,洗浴,足浴,按摩" \
  --out var/beauty --concurrency 12 --gap 30

# ④ 归类 + 出表
python $S/classify-national-schools.py --input var/poi/poi.jsonl --output var/schools/classified.jsonl
python $S/build-national-schools-excel.py --input var/schools/classified.jsonl \
  --out 全国学校名录.xlsx --title "全国学校名录" --fast

# ⑤⑥ 转标准 CSV + 注册 + 建索引 + 上线（见 references/档案库上线手册.md）
```

## 闸门体系

### 架构闸门（11 条 AST 规则）

```bash
python -m guard.cli --list-rules
```

| 规则 | 防的事故 |
|---|---|
| G01_EXCEL_CHUNK_HEADER | 分片按含表头上限切 → 每片末行静默丢弃 |
| G02_FIELD_FALLBACK | `poi_name` / `name` 字段错位 → 整列为空 |
| G03_WHITELIST_REGEX | 宽通配放行废弃口径 |
| G04_NO_HARDCODED_TOTAL | 断言写死业务数字 → 假红或被篡改 |
| G05_WRITE_ONLY | 百万行不开 write_only → OOM |
| G06_SHARD_SEQ_OFFSET | 分片序号重排 → 跨片定位错行 |
| G07_FORMULA_ESCAPE | `= + - @` 开头被 Excel 当公式 |
| G08_SINGLE_SOURCE | 判据多份实现 → 一起漏一起绿 |
| G09_REGEX_EMPTY | 正则匹配空串 → 全表误命中 |
| G10_STRIP_COMMENTS | 注释掉的档位被当成已注册 |
| G11_NO_SILENT_FAIL | 抓取全失败但 exit(0) |

### 数据维度闸门（10 维）

条数 / 层级分布 / 性质分布 / 索引行数 / **分片行数合计** / 名称一致性 /
空值数 / 字段完整度 / 文档数字绑定 / 注入自检。

```python
from guard.data_gate import DimensionGate, excel_row_budget
g = DimensionGate(expected_total=len(source))
g.check_shard_sum("分片行数合计", shard_counts)  # 最易漏的一维
assert g.finish()
```

## 修复对照表

| # | 原漏洞 | 修复 | 证据 |
|---|---|---|---|
| 1 | `check-regex.py` 只扫赋值常量，漏检 `re.compile()` | 补 AST Call 分支 | 注入 `re.compile('民营\|')` → 变红，exit 1 |
| 2 | `register-archive-kind.py` 把注释当真代码 | 加 `strip_js_comments()`，4 处扫描全改 | 注入注释档位 → 被剔除 |
| 3 | `verify-skill-doc.py` 硬编码旧 skill 名，迁移后红灯 | name 改与目录名自洽；A5/B3 兼容变体 | 10 维全绿 + 28/28 注入通过 |
| 4 | 抓取器写 `name`，下游读 `poi_name` | normPoi 同时写两套字段 | G02 规则 + 扫描 |
| 5 | 归属校验用全码严格比较，误删邻码 | 改前 4 位（市级）比较 | 代码注释 + 闸门 |
| 6 | 抓取全失败仍 exit(0) | 全失败 exit(2)、错误率>50% exit(3) | G11 规则自测 |
| 7 | `build-national-leisure-excel.py` 的 `_new_sheet` 用未定义的 `ws2` | 改为参数 `s` | py_compile 通过 |
| 8 | 文档 A5/B3 因排版变体假红 | 兼容「步骤 6 / 第 6 步 / ⑥」；glob 搜技能根 | 10 维全绿 |
| 9 | CI 装浮动版本 ruff/mypy → ruff 0.17.6 默认 select 变宽，凭空 41 条错误，CI 三次全红而本地全绿 | pyproject 显式锁 `[tool.ruff.lint] select`；CI 钉 `pytest==9.2.0 ruff==0.17.6 mypy==2.4.1`；I4 加 pip 钉版本断言 | 注入「pip 退回浮动版本」→ I4 变红 |
| 10 | `RULES` 往函数对象挂 `BAD_SAMPLE/WHY` → mypy 2.x 报 34 条 attr-defined | 改 `Rule` dataclass 显式字段 | mypy 归零，11/11 自测仍通过 |
| 11 | SKILL.md 写 2.2.0、pyproject 与 `guard/__init__` 仍 2.1.0，A~I 无一维管版本号 | 新增 J 维「版本号三处自洽」 | 注入 pyproject 版本 → J2 变红 |
| 12 | `ci-ok` 汇总步用 bash heredoc，Windows runner 默认 shell 是 pwsh → 解析失败 → 3 个 Windows job 全红，而 5 个 gate 的 `conclusion` 因 `continue-on-error` 全是 success | 判据挪进 `scripts/ci-ok.py`，与 shell 解耦；I4 加「禁 heredoc + 必须调 ci-ok.py」断言 | 注入 heredoc → I4 变红；`ci-ok.py` 三场景本地验过 |

## 合规边界

- 高德 POI 是**底稿源**，不是权威名录；对外发「官方名录」必须用主管部门数据覆盖。
- 明细数据（含电话 + GCJ-02 坐标）不适合默认挂公网；高德对再分发有条款约束。
- 坐标是 GCJ-02 火星坐标，与 GPS/北斗叠加必须先转换。

## License

MIT · 见 [AI_POLICY.md](AI_POLICY.md)
