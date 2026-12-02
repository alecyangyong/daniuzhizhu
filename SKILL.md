---
name: daniuzhizhu
display_name: 大牛助手 · POI 抓取与验数闸门
description: "全国 POI 批量抓取 + 验数闸门。当需要从高德抓取全国/某省的地点数据（派出所、学校、医院、酒店、娱乐场所等），或需要给任何批量数据交付加一道「假绿防护」闸门时使用。核心不是抓得快，而是「任何静默错误都会变红」——把历史上的假绿事故做成 9 条 AST 闸门规则 + 10 维数据断言，每条都有反向自测证明能抓到原始错误。"
description_zh: "大牛助手：高德 POI 抓取 + 架构闸门（假绿防护）。产出结构化名录并自动验数，任何静默丢行/字段错位/判据漂移都会让闸门变红。"
description_en: "POI harvesting with architecture gates: 9 AST rules + 10 data dimensions, each with reverse self-tests proving it can catch the original bug."
category: data
version: 2.0.0
agent_created: true
---

# 大牛助手 · POI 抓取与验数闸门

**一句话**：上一次抓 190 万条数据，Excel 少了一条没人发现；这一次让闸门自己发现。

这个技能是 `daniuzhuashunengshou` v1.1 的重写版。业务链路照旧（6 步），
但把历史上所有「假绿」事故做成了**可执行断言**，而不是写在文档里的铁律。

```
① 区划清单 → ② 探测分类码 → ③ 抓取 → ④ 归类/出表
→ ⑤ 转标准 CSV + 注册档位 → ⑥ 建索引 + 上传 + 验收
        └──────── 全程：架构闸门 + 数据维度闸门 ────────┘
```

## ★ 和老版本的区别（先读这个）

| 维度 | v1.1（老） | v2.0（本版） |
|---|---|---|
| 铁律形态 | SKILL.md 里的文字，靠人记 | `guard/` 里的 AST 规则，`python -m guard.cli --all` 自动跑 |
| 判据 | 文档说"唯一真源"，代码各写各的 | `kinds/*_rules.py` 单一真源 + 闸门独立兜底基线 |
| 验数 | 按文件清单列断言 | 按**数据维度**列 10 维断言，缺维可检测 |
| 假绿自证 | 无 | 每条规则配 BAD/GOOD 样本，`pytest` 强制证明 BAD 必红 |
| 豁免 | 散落在注释 | 集中在 `WRITE_ONLY_EXEMPTIONS`，必须带理由且有下限断言 |
| 依赖 | 一锅端 | 分层：核心零依赖，`[excel]` / `[check]` 按需装 |

> ★ **最重要的使用纪律**：改了任何脚本，必须重跑 `python -m guard.cli --all`。
> 闸门红了不许"先上线再说"。文档写得再好，跑不通的闸门等于没有。

---

## 何时使用

- 「把全国/全省/全市的 XX 抓下来」「查某地所有 XX 的名单 + 地址 + 电话」
- 「做成 Excel，按省市县分类」「POI 批量采集」
- **「这批数据交付前帮我验一下有没有静默出错」** —— 这是本版新增的核心场景

三条路径：

| 需求 | 走到第几步 | 交付物 |
|---|---|---|
| 只要一份 Excel 名录 | ①→④ | `poi.jsonl` + `名录.xlsx` |
| 要按业态归类 + 多档案 | ①→④（加验数闸门） | 多份 Excel/CSV + README + 概览页 |
| 要上线到平台档案库 | ①→⑥ | 标准 CSV + `.idx` + 8 处注册 + 线上可查 |

---

## 闸门系统（本版核心）

### 架构闸门 —— 9 条 AST 规则

```bash
cd ~/.workbuddy/skills/daniuzhizhu

python -m guard.cli --list-rules   # 看全部规则
python -m guard.cli --self-test    # ★ 规则自身反向自测（BAD 必红 / GOOD 必绿）
python -m guard.cli --all          # 扫描 scripts/ kinds/ tests/
```

| 规则 | 防的事故 |
|---|---|
| G01_EXCEL_CHUNK_HEADER | 分片按 1,048,576 数据行切 → 每片末行被静默丢弃 |
| G02_FIELD_FALLBACK | 抓取器写 `poi_name`，脚本读 `name` → 整列为空 |
| G03_WHITELIST_REGEX | `[a-z]+\d{1,3}` 宽通配放行废弃口径 `keyword1` |
| G04_NO_HARDCODED_TOTAL | 断言写死业务数字，变价后假红或被人随手改 |
| G05_WRITE_ONLY | 百万行 `Workbook()` 不开 write_only → OOM |
| G06_SHARD_SEQ_OFFSET | 分片序号每片从 1 重排 → 跨片定位指错行 |
| G07_FORMULA_ESCAPE | `= + - @` 开头的名称被 Excel 当公式执行 |
| G08_SINGLE_SOURCE | 消费方自写判据 → 清洗层与闸门一起漏一起绿 |
| G09_REGEX_EMPTY | 正则末尾悬空 `|` → 匹配空串 → 全表误命中 |

★ **每条规则都必须自证能变红**。这不是摆设——开发时实测过两条规则因前置条件
把 BAD_SAMPLE 挡掉，`--self-test` 立刻报红。没有这一层，"9 条全绿"可能只是 9 条都没生效。

### 数据维度闸门 —— 10 维清单

```python
from guard.data_gate import DimensionGate, REQUIRED_DIMENSIONS

g = DimensionGate(expected_total=len(source))
g.check("条数", len(out) == len(source))
g.check_shard_sum("分片行数合计", shard_counts)   # ★ 最易漏的一维
missing = g.covers(REQUIRED_DIMENSIONS)           # 漏掉的维度
ok = g.finish()
```

维度清单：条数 / 层级分布 / 性质分布 / 索引行数 / **分片行数合计** /
名称一致性 / 空值数 / 字段完整度 / 文档数字绑定 / 注入自检。

`excel_row_budget(n)` 会按含表头算：1,048,576 → 每片 1,048,575 条、2 片。

### 注入自检（新增流程）

每次修完闸门，亲手做一次：

```bash
# 1. 注入违规（把 MAX_ROWS 改成含表头的上限）
cp scripts/build-xxx.py /tmp/bak.py
python - <<'PY'
p='scripts/build-xxx.py'
s=open(p,encoding='utf-8').read().replace('CHUNK = XLSX_MAX_ROWS - 1','CHUNK = XLSX_MAX_ROWS')
open(p,'w',encoding='utf-8').write(s)
PY
grep -n "CHUNK = XLSX_MAX_ROWS$" scripts/build-xxx.py   # ★ 先确认注入真的生效！
python -m guard.cli --all     # 必须变红
cp /tmp/bak.py scripts/build-xxx.py
python -m guard.cli --all     # 必须变绿
```

★ **先 grep 确认源码真的变了，再看闸门是否变红**。否则"闸门扛住了注入"是假的——
注入根本没生效。这是踩过两次的坑。

---

## 抓取铁律（业务部分，v1.1 沉淀）

### 定位与探码

1. **定位必须用 6 位 adcode**，不能用区县名（全国 34 组同名区县会串省）。
2. **必须加 `extensions=all`**，否则没有电话/官网。
3. **按细分码逐个拉 + 多城市交叉采样**。大类 `count` 会谎报，单城采样会漏业态。
   用 `discover-typecodes-multi.js` 跨城市取并集；探测必须传**县级** adcode。
4. **某业态全国只有几百条但遍地都是 → typecode 没探全，不是数据不存在**。
5. 缺失字段一律留空，绝不推测填充。
6. 归属一律取**请求的区县 adcode**，不是 POI 自带码（高德常返回邻近码）。

### 归类与判据

7. **判据唯一真源 + 独立兜底基线**。公安全称（交通警察/巡逻警察/警察局/民警）
   曾漏 1,850 条，因为清洗层与闸门共用缩写词表 → 一起漏一起绿。
   跑 `python scripts/verify-police-rules.py` 做正例必排 / 反例必留回归。
8. **穷举审计，不抽样**。把未归类名称全部按频次过一遍。
9. `check-regex.py` **必跑**——正则被改坏时语法仍合法，只会匹配空串。
10. 排除台账每条写**理由**，且有条目数下限断言。

### 出表与交付

11. 单 Sheet 上限 1,048,576 行**含表头** → 数据最多 1,048,575 条。
    切完必须读回校验实际行数 == 预期（见 `excel_row_budget` / `verify_shard_actual_counts`）。
12. `Workbook(write_only=True)`；百万行必须 `--fast`。
13. 防公式注入：`= + - @` 开头加前置单引号；**校验层要精确剥这一个转义符**，否则假红。
14. 字段兜底 `r.get('poi_name') or r.get('name')`。
15. 闸门按数据维度列清单，多个文件拼成全集必有合计断言。
16. 断言不写死业务数字，改自洽性判定。
17. 文档里带数字必须有断言把它和数据绑一起。
18. 先用 2 县演练数据端到端跑通（含闸门与注入自检），再跑全量。
19. 一键脚本串行、失败即停，半成品不许留在交付目录。

### 合规

20. 高德 POI 是**底稿源**，不是权威名录。对外发"官方名录"必须用主管部门数据覆盖。
21. 明细数据（含电话 + 坐标）不适合默认挂公网；高德对再分发有条款约束。
22. 坐标 **GCJ-02**，不是 WGS84；电话覆盖 20~50%；邮编拿不到。

---

## 目录地图

```
daniuzhizhu/
├── SKILL.md                    ← 本文件
├── guard/                      ★ 架构闸门 + 数据闸门（本版核心）
│   ├── checker.py               9 条 AST 规则 + 反向自测样本 + 豁免台账
│   ├── data_gate.py             10 维数据闸门 + 分片预算 + 读回校验
│   └── cli.py                   闸门入口
├── tests/                      ★ 闸门自测（BAD 必红 / GOOD 必绿）
├── kinds/                      档位配置 + 判据真源 gov_rules.py
├── scripts/                    抓取/归类/出表/验数/上线（39 个）
├── references/                 历史踩坑与上线手册
├── pyproject.toml              依赖分层
└── .github/workflows/ci.yml    汇总闸门（continue-on-error + always()）
```

## 档位配置说明

`kinds/` 下 `leisure` / `tobacco` 两份是 **2026-11-06 已下线的档**（`platform:false`），
当时拆分成 8 个细分档；保留配置仅作历史追溯，不要在平台重新注册。
其余 `gov` / `lottery` / `beauty` / `bath` / `jewel` / `antique` / `hardware` 为在用档。

## 脚本速查

| 类别 | 脚本 |
|---|---|
| 区划 | `fetch-national-districts.js` · `build-district-list.js` |
| 探码 | `discover-typecodes.js` · `discover-typecodes-multi.js` |
| 抓取 | `fetch-poi-by-type.js`（主力）· `amap-poi-fetch.js` · `baidu-poi-fetch.js` |
| 出表 | `build-poi-excel.py` · `build-national-*.py`（8 套） |
| 归类 | `classify-national-*.py`（8 套） |
| 验数 | `verify-national-*.py` · `verify-police-rules.py` · `check-regex.py` |
| 上线 | `to-archive-csv.py` · `register-archive-kind.py` |

## 通道原理

直连 `https://restapi.amap.com/v3/place/text`，参数照抄高德 JS SDK（**无签名**），
必需头 `Referer: https://www.amap.com/`。key 用环境变量 `AMAP_KEY` 覆盖。
完整 9 轮通道尝试见 `references/channel-history.md`。

## 排障速查

| 现象 | 解法 |
|---|---|
| `status=1` 但 pois 空 | 分类码不对 → 换细分码 |
| `types` 传多个码返回 0 | 不支持多值合并 → 逐码查 |
| 返回非 JSON | 风控 → 降并发、加 gap、换出口 IP |
| **闸门红了** | 看报错里的「修法」，改完重跑 `--all` |
| **清单行数 ≠ state 覆盖数** | 重复 adcode（实测 391 行）→ 按唯一 adcode 判覆盖 |
| 名称整列为空 | 字段名用错 → `poi_name or name` 兜底 |
| Excel 百万行 OOM | `write_only=True` + `--fast` |
| 平台报「未知档案类型」 | 第 8 处 `PROFILES` 没注册 → 跑注册器 `--apply` |
| 线上档案页空 | CSV/.idx 没成对上传或没重启 → 看上线手册 |

## 贡献

见 `AI_POLICY.md`：AI 辅助必须披露参与程度、本人理解、具体证据；
新增断言必须自证能变红（注入 → 红 → 恢复 → 绿）。

## 修订记录

- **v2.0.0（2026-12-02）**
  - ★ 新增 `guard/` 架构闸门：9 条 AST 规则，每条带 BAD/GOOD 反向自测
  - ★ 新增 `guard/data_gate.py`：10 维数据断言 + 分片行数合计 + 读回校验
  - ★ 新增豁免台账（带理由 + 下限断言）、CI 汇总闸门、AI 贡献政策
  - ★ 依赖分层：核心零依赖，`[excel]` / `[check]` / `[all]` 按需装
  - 迁移 v1.1 的 39 个业务脚本与全部 references
- v1.1.0（2026-11-16）：补第 6 步上线链路、7→8 处注册、12 维闸门文档
- v1.0.0（2026-11-12）：通道打通、配置驱动档位、公安判据回归自检
