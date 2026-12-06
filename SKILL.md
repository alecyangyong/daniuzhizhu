---
name: daniuzhizhu
display_name: 大牛助手 · POI 抓取与验数闸门
description: "全国 POI 批量抓取 + 验数闸门。当需要从高德抓取全国/某省的地点数据（派出所、学校、医院、酒店、娱乐场所等），或需要给任何批量数据交付加一道「假绿防护」闸门时使用。核心不是抓得快，而是「任何静默错误都会变红」——把历史上的假绿事故做成 11 条 AST 闸门规则 + 10 维数据断言，每条都有反向自测证明能抓到原始错误。"
description_zh: "大牛助手：高德 POI 抓取 + 架构闸门（假绿防护）。产出结构化名录并自动验数，任何静默丢行/字段错位/判据漂移都会让闸门变红。"
description_en: "POI harvesting with architecture gates: 11 AST rules + 10 data dimensions, each with reverse self-tests proving it can catch the original bug."
category: data
version: 2.2.3
agent_created: true
---

# 大牛助手 · POI 抓取与验数闸门

**一句话**：上一次抓 190 万条数据，Excel 少了一条没人发现；这一次让闸门自己发现。

这个技能是 `daniuzhuashunengshou` v1.1 的完整重写版。**业务链路原样保留（六步全在）**，
并把历史上所有「假绿」事故做成了**可执行断言**，而不是只写在文档里的铁律。

```
① 区划清单 → ② 探测分类码 → ③ 抓取 → ④ 归类/出表
→ ⑤ 转标准 CSV + 注册档位 → ⑥ 建索引 + 上传 + 验收
        └──────── 全程：架构闸门 + 数据维度闸门 ────────┘
```

## ★ 和老版本的区别（先读这个）

| 维度 | v1.1（老） | v2.x（本版） |
|---|---|---|
| 铁律形态 | SKILL.md 里的文字，靠人记 | `guard/` 里的 AST 规则，`python -m guard.cli --all` 自动跑 |
| 判据 | 文档说"唯一真源"，代码各写各的 | `kinds/gov_rules.py` 单一真源 + 闸门独立兜底基线 |
| 验数 | 按文件清单列断言 | 按**数据维度**列 10 维断言，缺维可检测 |
| 假绿自证 | 无 | 每条规则配 BAD/GOOD 样本，`pytest` 强制证明 BAD 必红 |
| 豁免 | 散落在注释 | 集中在 `WRITE_ONLY_EXEMPTIONS`，必须带理由且有下限断言 |
| 依赖 | 一锅端 | 分层：核心零依赖，`[excel]` / `[check]` 按需装 |
| 六步实操 | SKILL.md 详述 | **原样保留在本文"六步实操"一节**，另加闸门 |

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

### 架构闸门 —— 11 条 AST 规则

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
| G09_REGEX_EMPTY | 正则末尾悬空 `\|` → 匹配空串 → 全表误命中 |
| G10_STRIP_COMMENTS | 注释掉的档位被当成已注册 → 闸门全绿但线上报未知档案类型 |
| G11_NO_SILENT_FAIL | 抓取全挂但退出码 0，日志还写「完成」→ 静默交付空表 |

★ **每条规则都必须自证能变红**。这不是摆设——开发时实测过两条规则因前置条件
把 BAD_SAMPLE 挡掉，`--self-test` 立刻报红。没有这一层，"11 条全绿"可能只是 11 条都没生效。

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

### 证据纪律闸门 —— I 维度（7 条，2026-12-05 新增）

> 来源：评估 headroomlabs-ai/headroom 提炼。AST 闸门管代码，I 维度管**报告怎么写、数字从哪来、CI 真不真跑、数据落在哪**。详见 [`references/证据纪律-统计与可复现.md`](references/证据纪律-统计与可复现.md)。

```bash
python scripts/verify-skill-doc.py            # A~J 共 10 维全量
python scripts/verify-skill-doc.py --selftest # 31 类注入自检（原 25 + I4 4 类 + J 维 3）
```

| 维度 | 管什么 | 抓什么假绿 |
|---|---|---|
| I1 | 统计显著性 | N=100 时 ±0.03 被说成「提升」 |
| I2 | estimated / measured | 反事实估算被标成实测 |
| I3 | 可复现 | 文档数字没绑 seed 脚本 |
| I4 | CI | 第一个失败处中断、action 用可变 tag、**pip 工具没钉版本** |
| I5 | 测试 | 只有 happy path、规则没反向自测 |
| I6 | 执行报告 | 报告检测策略而非**实际执行的策略** |
| I7 | 安全策略 | 不写数据落点、私报通道 |
| J1/J2 | 版本号自洽 | SKILL.md / pyproject / `guard/__init__` 三处版本号漂移 |

★ **落地时 I4 当场抓到本 skill 自己的 CI 用 `actions/checkout@v4` 可变标签**，已改成 40 位 commit hash pin。这是闸门抓到自身问题的实证。

★ **2026-12-06 I4 二次抓到：action 钉了 hash，`pip install pytest ruff mypy` 却装浮动版本**
→ ruff 0.17.6 默认 select 变宽，凭空多 41 条错误，CI 三次全红而本地闸门全绿。
同一条供应链纪律，action 钉了 pip 没钉 = 漏了一维。已钉 `pytest==9.2.0 ruff==0.17.6 mypy==2.4.1`，
并把 `[tool.ruff.lint] select = ["E4","E7","E9","F"]` 显式写进 pyproject —— 工具升级不许改判据。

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

## 六步实操（v1.1 业务链路，原样保留）

以下命令中的 `S` 一律指向本 skill 的脚本目录：

```bash
S=~/.workbuddy/skills/daniuzhizhu/scripts
```

### 步骤 1 · 拿到 adcode 清单

```bash
# A. 全国三级区划（34 省级 / 416 市级 / 3614 县级）★ 全量任务用这个
node $S/fetch-national-districts.js --out national-districts.csv --concurrency 6

# B. 在线拉某省区划
node $S/build-district-list.js --province 530000 --out yn.csv

# C. 从官方区划 Excel / 已有 CSV 转
node $S/build-district-list.js --from 全国分区.xlsx --out districts.csv
```

★ **清单行数 ≠ 唯一 adcode 数**：实测 3,614 行里有 **391 行重复**
（东莞、中山、仙桃、济源这类不设区地级市被重复列举），唯一 3,223 个。
重复行会被多抓一轮，而 `_state.json` 每个 adcode 只记最后一次
→ **`sum(done.values())` 与 `poi.jsonl` 行数不相等是正常的**，别拿它当完整性判据。
正确判据是「唯一 adcode 全覆盖 + 每行归属可追溯」。

### 步骤 2 · 探测分类码

```bash
node $S/discover-typecodes.js --type 140000 --city 530100
node $S/discover-typecodes.js --type 090000 --city 530100 --json --out codes.json

# ★ 正式跑全国前必用多城市交叉采样版
node $S/discover-typecodes-multi.js --type 070000 \
  --city 110101,310101,440103,510107,530103 --pages 8
```

常用大类码：`140000` 科教文化 · `190000` 政府机构 · `090000` 医疗保健 ·
`050000` 餐饮 · `060000` 购物 · `100000` 住宿 · `010000` 汽车服务 ·
`120000` 商务住宅 · `170000` 公司企业 · `150000` 交通设施 ·
`070000` 生活服务 · `110000` 风景名胜 · `160000` 金融保险 ·
`080000` 体育休闲 · `020000` 汽车销售 · `030000` 汽车维修 ·
`180000` 道路附属 · `200000` 公共设施

**各行业的实测细分码、前缀匹配陷阱、噪声形态** →
[`references/行业细分码与硬坑.md`](references/行业细分码与硬坑.md)。

### 步骤 3 · 抓取

```bash
# 按分类码
node $S/amap-poi-fetch.js --counties yn.csv --types 141201,141202 --out var/poi --concurrency 6

# 按关键词（没有专属分类码的行业）
node $S/amap-poi-fetch.js --counties yn.csv --keyword 加油站 --out var/gas

# ★ 分类码 + 关键词组合抓（推荐：typecode 抓主体，关键词补标错的细分）
node $S/fetch-poi-by-type.js --counties national-districts.csv \
  --types 071100,071400 \
  --keywords "桑拿,洗浴,足浴,泡脚,捏脚,修脚,按摩,推拿,盲人按摩,美容,美发,汗蒸,汤泉,足疗,采耳,木桶浴,养生馆" \
  --out var/beauty --concurrency 12 --gap 30 --maxPage 10

# 单点试水（正式跑全国前必做）
node $S/amap-poi-fetch.js --adcode 530103 --types 141203 --out var/test
```

常用参数：`--concurrency`（并发区县数，默认 4）· `--limit N` · `--pageSize 50` ·
`--maxPage 10` · `--level county|city|province|all` · `--no-adcode-check`（慎用）

输出：`poi.jsonl`（每行一条）+ `poi.csv` + `_state.json`（断点续跑：中断后重跑同一条命令即可继续）。

★ **`fetch-poi-by-type.js` 两条重要行为**：
① 按 typecode 查时，若返回的 POI 跨多个 `cityname` → **整批丢弃**（高德不认的码会返回全国结果）；
② 按关键词查时**不能整批丢**（查「按摩」必然跨市）→ 改为逐条用
   「POI.adcode 前 4 位 == 目标区县前 4 位」过滤。

★ `--maxPage 10` × `--pageSize 50` = 单次查询上限 500 条；
  县级查询另有 200~250 条硬上限（换 offset 无效）→ 大县必须靠多组关键词交叉补抓。

★ v2.0 起抓取脚本已加**全失败/高错误率闸门**：一条都没抓到 → `exit(2)`；
错误区域占比 > 50% → `exit(3)`。看到非零退出别当"网络抖动"忽略。

### 步骤 4 · 归类与出表

```bash
# 通用出表（4 类 Sheet：总表 / 分组表 / 统计 / 说明）
python $S/build-poi-excel.py --input var/poi/poi.jsonl --out 名录.xlsx \
  --group-by city_name --sheet-prefix 州市 --title "某某名录"

# 行业专用归类 + 出表（学校/医院/酒店/景区/休闲娱乐/彩票/烟酒/KTV）
python $S/classify-national-schools.py --input var/poi/poi.jsonl --output var/schools/classified.jsonl
python $S/build-national-schools-excel.py --input var/schools/classified.jsonl \
  --out 全国学校名录.xlsx --title "全国学校名录（小学至大学）" --fast
python $S/verify-national-schools-excel.py --input var/schools/classified.jsonl --xlsx 全国学校名录.xlsx
```

- `--dedupe-by poi_id`（默认）／ `--dedupe-by name,adcode`（名称+区县合并）
- 大表用 `--fast`；百万级用 `write_only` + 自动分片
- 其它工具：`merge-national-leisure.py`（多来源两趟流式合并）、
  `fix-mojibake.py`（修复跨块解码产生的 U+FFFD 乱码行）、`check-regex.py`（正则健康检查）

**要做多档案 + 完整验数闸门** → 照
[`references/全国抓取与验数闸门.md`](references/全国抓取与验数闸门.md) 第六节的工程骨架搭：
判据唯一真源 → 流式归类 → 分档出表 → 文档自动生成 → 12 维闸门 → 注入自检。

### 步骤 5 · 转标准 CSV + 注册档位（要上线才做）

平台档案索引要求 CSV 表头固定为：

```
province, city_name, county_name, <typeCol>, name, <idCol>, address, tel, type, lng, lat, poi_id
```

```bash
R=$S
python $R/to-archive-csv.py --list-kinds     # 看已注册档位

python $R/to-archive-csv.py --kind gov \
  --input var/gov/poi.jsonl --output data/source/national-gov/gov.csv

python $R/register-archive-kind.py --project <admin-server 路径> --check --all   # 纯读校验
python $R/register-archive-kind.py --project <admin-server 路径> --apply --kind gov
```

★ **档位配置驱动**：`kinds/<kind>.json` 声明 `typeCol` / `idCol` / 字段映射 / 过滤标记 /
  可选规则模块；`kinds/<kind>_rules.py` 实现 `clean_one(row)`（流式，推荐）或 `clean(rows)`。
  **加新档 = 加一份 json（+ 可选 rules），不改转换器。**

★ **`beauty` / `bath` 是 2026-11-16 按「商贸零售档案」方式新增的两个档**：
  源数据 1,577,530 条按主业态零交集分档（893,742 / 683,788），
  分档映射唯一真源在源工程的归类规则脚本（不在本 skill 内）的 `ARCHIVES`。

★ **`jewel` / `antique` 是 2026-11-17 从「全国黄金珠宝古玩奢侈品名录」新增的两个档**：
  286,298 条按主业态零交集分档（黄金珠宝 175,841 / 古玩奢侈品 110,457）。
  ★ 与足浴项目的差异：该项目是 7 业态明细与 2 档案**并存**，
    7 业态供本地明细交付、2 档案供平台上线，两条链路各有一条合计断言（D12 / D15）；
    分档映射唯一真源在源工程的归类规则脚本的 `PLATFORM_ARCHIVES`，
    **不要**为了"简化"删掉 7 业态明细 —— 那是下钻证据，删了闸门 D12 会变红。
    「回收寄售」归 `antique` 是业主拍板口径，已写成 D15 的独立基线。

★ **是 8 处注册，不是 7 处**：除后端 `KINDS` / 索引 `KINDS` / 前端 `PAGES` /
  `ARCHIVE_COLS` / `MENU.items` / `dashboard.ARCHIVE_ORDER` / `cockpit.ARCHIVE_ORDER` 外，
  还有 **`src/routes-archive.js` 的 `PROFILES` 接口白名单**（最易漏，漏了直接报「未知档案类型」）。

★ 两条硬约束：行终止符必须 `\n`（平台按字节扫 `0x0a`，CRLF 会产生乱码）；
  转换器全流式（180 万行进内存实测 RSS 6.4 GB → OOM）。

### 步骤 6 · ★ 建索引 + 上传 + 重启 + 验收（别漏）

```bash
cd <工程根>/admin-server
node tools/build-archive-index.js <kind>          # 产出 var/archive/<kind>.idx

cd <工程根>
bash deploy/upload.sh                              # 同步代码+数据+重启+验收
bash deploy/upload.sh --no-restart                 # 只传不重启
```

- **CSV 与 `.idx` 必须成对上传**：索引里存的是 CSV 的**字节偏移**，
  缺一个线上分页会读到错位数据**且不报错**。
- 服务器路径：CSV → `/opt/data/source/<子目录>/`；`.idx` → `/opt/tianhe-jiaji/var/archive/`；
  部署入口 `/opt/tianhe-jiaji/deploy.sh`。
- 上传脚本已处理 `MSYS_NO_PATHCONV=1`、CRLF→LF（`.sh` + `.sql`）、
  `cygpath -w`、大文件分块（`tools/put-chunked.js`）—— **照抄脚本，别手写 scp**。
- 上线后把新 CSV 登记进 `data/source/MANIFEST.csv`（bytes/lines/sha256），
  打开档案页核对首屏条数与分页，并复跑平台验收闸门。

**完整 SOP + 商贸零售档案（`shop`）原版流程 + 自检清单** →
[`references/档案库上线手册.md`](references/档案库上线手册.md)。

---

## 抓取铁律（22 条，v1.1 沉淀）

### 定位与探码

1. **定位必须用 6 位 adcode**，不能用区县名（全国 34 组同名区县会串省）。
2. **必须加 `extensions=all`**，否则没有电话/官网。
3. **按细分码逐个拉 + 多城市交叉采样**。大类 `count` 会谎报，单城采样会漏业态。
   用 `discover-typecodes-multi.js` 跨城市取并集；探测必须传**县级** adcode。
4. **某业态全国只有几百条但遍地都是 → typecode 没探全，不是数据不存在**。
5. 缺失字段一律留空，绝不推测填充。
6. 归属一律取**请求的区县 adcode**，不是 POI 自带码（高德常返回邻近码）。
   抓取器内部按前 4 位市码比较，拦跨省串码又不误删邻码。

### 归类与判据

7. **判据唯一真源 + 独立兜底基线**。公安全称（交通警察/巡逻警察/警察局/民警）
   曾漏 1,850 条，因为清洗层与闸门共用缩写词表 → 一起漏一起绿。
   跑 `python scripts/verify-police-rules.py` 做正例必排 / 反例必留回归。
8. **穷举审计，不抽样**。把未归类名称全部按频次过一遍。
9. `check-regex.py` **必跑**——正则被改坏时语法仍合法，只会匹配空串。
   v2.0 起它会检查 `re.compile(...)` 调用，不再只扫赋值常量。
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
20. **CI 里的工具必须钉版本，lint 规则集必须显式写进配置。** 工具升级会改判据 —— 不钉版本就等于判据漂移，且漂移方向是「本地全绿、CI 全红」。

### 合规

21. 高德 POI 是**底稿源**，不是权威名录。对外发"官方名录"必须用主管部门数据覆盖。
22. 明细数据（含电话 + 坐标）不适合默认挂公网；高德对再分发有条款约束。
23. 坐标 **GCJ-02**，不是 WGS84；电话覆盖 20~50%；邮编拿不到。

---

## 产出字段

| 字段 | 说明 |
|---|---|
| `poi_name` / `poi_type` / `poi_id` | 名称 / 中文分类全路径 / 高德唯一 ID（**抓取器实际字段名**，v2.0 起 `amap-poi-fetch.js` 也写这套） |
| `type` / `typecode` | 分类全路径；6 位码，**可能是组合**（`141203\|141202`） |
| `address` | 详细地址（可能含「距地铁站290米」这类导航描述） |
| `tel` | 电话，多号码分号分隔，**约 20~50% 缺失**；类型可能是 str 或 list |
| `postcode` / `website` / `email` | 部分 POI 有 |
| `lng` / `lat` | **GCJ-02** 火星坐标（不是 WGS84） |
| `adcode` / `poi_adcode` | 目标区县码 / POI 自带码（归属校验依据） |
| `province` / `city_name` / `county_name` | 来自区划清单 |

## 性能实测

| 场景 | 速度 |
|---|---|
| 单区县 + 1 个分类码 | 约 1 秒 |
| 129 区县 × 4 码 | 15,479 条 / 49.6 秒（并发 6） |
| 3614 区县 × 6 码（学校） | 605,415 条 / 20 分钟（并发 12） |
| 3614 区县 × 19 码（医院） | 1,151,876 条 / 32 分钟（并发 16） |
| 3614 区县 × 2 码 + 17 关键词（本业态） | 约 190 万行 / 68 分钟（并发 12） |

---

## 通道原理（供排障）

直连 `https://restapi.amap.com/v3/place/text`，参数照抄高德 JS SDK 发出的请求（**无签名**）：

```
platform=JS&s=rsv3&logversion=2.0&key=<KEY>&sdkversion=2.3.5.13
&city=<adcode>&types=<typecode>&page=1&offset=50
&extensions=all&citylimit=true&children=&language=zh_cn
&type_=KEYWORD&antiCrab=true&keywords=<关键词>
```
必需头：`Referer: https://www.amap.com/`

**为什么不用其它方式**：高德官方 Web 服务 API 需「Web服务」平台 key（JS key 报
`USERKEY_PLAT_NOMATCH`）；官方 MCP Server 转发到 Web 服务，同样 plat 不匹配；
网页版内部接口 `poiInfo` 有阿里 tmd 指纹风控；`getDetails(poi_id)` 2 万条后限流全 error。
完整 9 轮记录见 `references/channel-history.md`。

**key**：高德官网 JS 平台 key（原版内置），可用环境变量 `AMAP_KEY` 覆盖。

## 排障速查

| 现象 | 原因与解法 |
|---|---|
| `status=1` 但 `pois` 为空 | 该区县确实没有，或分类码不对 → 换细分码 |
| `types` 传多个逗号分隔码返回 0 | `types` 不支持多值合并 → 逐码各查一次 |
| `infocode` 非 `10000` | 配额/key 权限 → 降 `--concurrency`、加 `--gap` |
| 返回非 JSON | 被风控拦截 → 等几分钟或换出口 IP |
| 抓到别省的 POI | 归属校验应已丢弃；用了 `--no-adcode-check` 就是这个原因 |
| 名称整列为空 | 字段名用错 → `r.get('poi_name') or r.get('name')` |
| 电话变成 `'["010-xxx"]'` | `tel` 是数组 → 归一为 `; ` 连接，空数组转空串 |
| Excel 写百万行极慢 / OOM | 用 `write_only=True` + `--fast`；转 CSV 必须流式 |
| 名称里有 U+FFFD 乱码 | 跨块解码 bug → `fix-mojibake.py` 按 POI_ID 补全 |
| 抓取中断 | 重跑同一条命令，`_state.json` 会跳过已完成的 |
| **清单行数 ≠ state 覆盖数** | 清单有重复 adcode（实测 391 行）→ 按唯一 adcode 判覆盖，别用合计 |
| **闸门报名称不一致** | 防公式注入的前置单引号 → 校验层精确剥这一个转义符 |
| **平台报「未知档案类型」** | 第 8 处 `PROFILES` 没注册 → 跑注册器 `--apply`；或档位被注释掉（G10） |
| **线上档案页空的** | 没建 `.idx` / 没成对上传 / 没重启 → 走上线手册自检清单 |
| **闸门红了** | 看报错里的「修法」，改完重跑 `--all` |
| **抓取脚本 exit(2/3)** | 全失败或错误率过高（G11）→ 查 key / 代理 / 风控，别忽略 |

## 已知限制

- 坐标系 GCJ-02，与 GPS/北斗叠加必须先转换。
- 电话覆盖 20~50%，越偏远越少；缺失一律留空。
- `typecode` 可能是组合值，分类统计时按 `|` 拆开，否则组合型 POI 会被漏掉。
- POI 名称多为简称，且高德会把院系/校区/招生办也标成同一类 → 机构名录必须做名称归一化。
- 同省不同市可能有同名 POI；「同名不同实体」（一个县两个「城关派出所」）无法自动区分。
- **★ 邮编两个通道都拿不到**（高德 `postcode` 是空数组；百度详情无此字段）
  → 要邮编只能查公开区划邮编表（adcode→zipcode）。
  注意空数组 `[]` 在 JS 里是 truthy，统计非空率必须按类型/长度判断。
- **★ 百度坐标是 BD09MC**，用标准 Web 墨卡托公式反算会差约 15 公里且不报错
  → 坐标一律用高德；详见 `references/baidu-channel.md`。
- **★ G05 的 5 个历史脚本**用 `ws.cell()` 事后着色、靠 `--fast` 兜底，
  已在闸门豁免台账登记为「已知取舍」，长期仍应迁到 `WriteOnlyCell`。

---

## 目录地图

```
daniuzhizhu/
├── SKILL.md                    ← 本文件（六步实操 + 23 条铁律 + 闸门说明）
├── guard/                      ★ 架构闸门 + 数据闸门（本版核心）
│   ├── checker.py               11 条 AST 规则（Rule dataclass）+ 反向自测样本 + 豁免台账
│   ├── data_gate.py             10 维数据闸门 + 分片预算 + 读回校验
│   └── cli.py                   闸门入口
├── tests/                      ★ 闸门自测（BAD 必红 / GOOD 必绿）
├── kinds/                      档位配置 + 判据真源 gov_rules.py
├── scripts/                    抓取/归类/出表/验数/上线（39 个）
├── references/                 历史踩坑与上线手册（8 份，含证据纪律篇）
├── pyproject.toml              依赖分层
└── .github/workflows/ci.yml    汇总闸门（continue-on-error + always()）
```

## 档位配置说明

`kinds/` 下 `leisure` / `tobacco` 两份是 **2026-11-06 已下线的档**（`platform:false`），
当时拆分成 8 个细分档；保留配置仅作历史追溯，不要在平台重新注册。
其余 `gov` / `lottery` / `beauty` / `bath` / `jewel` / `antique` / `hardware` 为在用档。
多数平台档位（含 `shop` 商贸零售）是早期用平台内专用脚本手工注册的，没有对应的
`kinds/*.json`；新档优先用注册器，别照抄手工做法。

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
| 闸门 | `guard/cli.py` · `scripts/verify-skill-doc.py` |

## 贡献

见 `AI_POLICY.md`：AI 辅助必须披露参与程度、本人理解、具体证据；
新增断言必须自证能变红（注入 → 红 → 恢复 → 绿）。

## 修订记录

- **v2.2.3（2026-12-06）** —— 修 J2 盲区：两类错不得互相短路
  - ★ **J2 判据去掉 `all()` 短路**：原来写 `all(versions.values()) and len(set(...)) > 1`，
    只要有一处版本号缺失就短路 → **另两处的漂移不报**。
    实测 SKILL.md=2.2.2 / pyproject=2.1.0 / `__init__`=None 只报 J1，
    pyproject 落后完全没提。改成对「读到的子集」判不相等 → J1 与 J2 各自独立报出。
    **闸门本来不会假绿（J1 仍红），但错误信息误导**：有人只补缺失那处，漂移留在线上。
  - ★ **`selftest` 支持元组 `expect`，语义为 AND**：新用例「缺失一处时漂移仍须报出」
    期望 `('J1','J2')` 同时命中 —— 单标签或 OR 判定等于没验证「互不掩盖」。
    **已证伪**：把判据临时回退成旧版，该用例失败（未命中 J2，30/31，exit 1）。
  - 注入自检 30 → **31 类**；铁律：「读取失败」与「值冲突」是两类错，
    断言必须各自独立报出，不得互相短路。

- **v2.2.2（2026-12-06）** —— 推 4 轮才挖到底的 Windows-only CI 红
  - ★ **汇总闸门与 shell 解耦**：`ci-ok` 步原来内联 bash heredoc（`python - <<'PY'`），
    而 Windows runner 默认 shell 是 `pwsh`，heredoc 解析失败 → exit 1。
    5 个 gate 的 `conclusion` 因 `continue-on-error` 全是 success，
    看着像「全绿但 CI 红」→ 判据挪进 `scripts/ci-ok.py`
  - ★ **打印中文的脚本强制 UTF-8 stdout**：Windows CI 的 stdout 是 cp1252，
    `guard/cli.py` 打中文 → `UnicodeEncodeError` → 只有 `guard`/`scan` 两 gate 红，
    而本地 Windows（GBK 控制台）是绿的 —— 只有 CI 红。三个脚本各加 `_force_utf8_stdout()`
  - ★ **汇总闸门失败时打 `::error::` annotation**：API 对失败 step 只给
    「Process completed with exit code 1」，看不出 5 个 gate 里谁红。
    只报「我红了」等于没汇总
  - ★ **注入自检必须从内存副本注入**：I4d 第一版直接 `read(p)` 读磁盘，
    注入 `checker_src` 根本改不到 = 假自检；改成 `d['utf8_scripts']` 后才真能变红
  - I4 扩到 4 类断言：action pin hash / pip 钉版本 / 禁 heredoc + 必须调 ci-ok.py /
    打印中文的脚本必须调 `_force_utf8_stdout()`；注入自检 29 → **31 类**
  - 验收：GitHub Actions **9/9 全绿**（macOS/Ubuntu/Windows × 3.10/3.12/3.13）

- **v2.2.1（2026-12-06）**
  - ★ **修 CI 三次全红**：ruff 0.17.6 内置默认 select 变宽（UP/SIM/RUF/I 全进默认），
    未锁规则集时凭空多 41 条错误 → `pyproject.toml` 显式写 `[tool.ruff.lint] select = ["E4","E7","E9","F"]`
  - ★ **CI 工具钉版本**：`pip install pytest==9.2.0 ruff==0.17.6 mypy==2.4.1`（原来浮动版本）
  - ★ **`RULES` 改 `Rule` dataclass**：原来往函数对象挂 `BAD_SAMPLE/GOOD_SAMPLE/WHY/SAMPLE_PATH`，
    mypy 2.x 报 34 条 attr-defined → 改成显式字段后 mypy 归零
  - ★ **I4 扩 pip 钉版本断言**：action 钉 hash、pip 没钉 = 漏一维；已加断言 + 注入自检
  - ★ **新增 J 维「版本号自洽」**：SKILL.md / pyproject.toml / `guard/__init__.py` 三处必须相等
    （实测三处漂移成 2.2.0 / 2.1.0 / 2.1.0，而 A~I 没有任何一维管版本号）
  - 文档闸门 A~I 9 维 → **A~J 10 维**，注入自检 25 类 → **31 类**
  - ★ **修 Windows job 全红**：`ci-ok` 汇总步原用 bash heredoc，Windows runner
    默认 shell 是 pwsh → 解析失败 → 3 个 Windows job 全红，而 5 个 gate 的
    `conclusion` 因 `continue-on-error` 全是 success，看着像「全绿但 CI 红」。
    判据挪进 `scripts/ci-ok.py`，与 shell 解耦；I4 加「禁 heredoc + 必须调 ci-ok.py」断言
  - 新增铁律 #20：CI 工具必须钉版本，lint 规则集必须显式写进配置
- **v2.2.0（2026-12-05）**
  - ★ 新增 I 维度「证据纪律」（7 条）：统计显著性 / estimated·measured / 可复现 seed /
    CI 真跑+action pin hash / 对抗测试 / 报告实际执行策略 / 数据落点；
    来自 headroomlabs-ai/headroom 评估中值得抄的三处工程纪律
  - ★ 文档闸门 A~H 8 维 → **A~I 9 维**，注入自检 16 类 → **25 类**（I1~I7 + I8 自洽 + I9 行尾归一化）
  - ★ I4 当场抓到本 skill CI 用 `actions/checkout@v4` 可变标签，已改 40 位 hash pin
  - ★ I8/I9 固化落地时自己踩到的两个坑：references 份数漂移、CRLF 导致 frontmatter 假红
  - ★ 新增 `references/证据纪律-统计与可复现.md`
- **v2.1.0（2026-12-02）**
  - ★ 恢复 v1.1 六步实操全文（命令/参数/大类码/产出字段/性能实测/完整排障/已知限制），
    此前 v2.0 误压缩为铁律摘要，agent 只读 SKILL.md 时找不到操作细节
  - ★ 修正文档漂移：规则数 9 → 11（G10_STRIP_COMMENTS / G11_NO_SILENT_FAIL）
  - ★ 文档闸门新增 H 维：SKILL.md 声明的规则数必须等于 `len(RULES)`（自洽绑定）
- **v2.0.0（2026-12-02）**
  - ★ 新增 `guard/` 架构闸门：初版 9 条，后补至 11 条；每条带 BAD/GOOD 反向自测
  - ★ 新增 `guard/data_gate.py`：10 维数据断言 + 分片行数合计 + 读回校验
  - ★ 新增豁免台账（带理由 + 下限断言）、CI 汇总闸门、AI 贡献政策
  - ★ 依赖分层：核心零依赖，`[excel]` / `[check]` / `[all]` 按需装
  - 迁移 v1.1 的 39 个业务脚本与全部 references
- v1.1.0（2026-11-16）：补第 6 步上线链路、7→8 处注册、12 维闸门文档
- v1.0.0（2026-11-12）：通道打通、配置驱动档位、公安判据回归自检
