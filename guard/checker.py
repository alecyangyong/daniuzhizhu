"""架构闸门检查器 —— 纯标准库，AST 驱动。

每条规则实现为 check_xxx(path, tree, src) -> list[Finding]。
每条规则自带 BAD_SAMPLE / GOOD_SAMPLE 供反向自测（test_guard.py 自动收集）。

★ v2.2.1：规则元数据从「往函数对象挂属性」改为 Rule dataclass 承载。
  原因：mypy 2.x 不认 `check_xxx.BAD_SAMPLE = ...` 这种动态属性，
  一次报 34 条 attr-defined，闸门 CI 直接红。改成显式字段后类型可查。
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

RuleFn = Callable[[str, ast.AST, str], list["Finding"]]


@dataclass(frozen=True)
class Finding:
    rule: str
    file: str
    line: int
    message: str
    fix: str

    def __str__(self) -> str:
        return "[%s] %s:%d %s\n      修法: %s" % (
            self.rule, self.file, self.line, self.message, self.fix
        )


@dataclass(frozen=True)
class Rule:
    """一条闸门规则 = 检查函数 + 反向自测样本 + 存在理由。

    字段名保持大写（与历史 `rule.BAD_SAMPLE` 访问口径一致，
    也让 verify-skill-doc.py 的 I5 断言能继续在源码里找到 BAD_SAMPLE）。
    """
    name: str
    fn: RuleFn
    BAD_SAMPLE: str
    GOOD_SAMPLE: str
    WHY: str
    SAMPLE_PATH: str = ""

    def __call__(self, path: str, tree: ast.AST, src: str) -> list[Finding]:
        return self.fn(path, tree, src)

    @property
    def is_js(self) -> bool:
        return self.SAMPLE_PATH.endswith((".js", ".jsx", ".ts"))


# ---------------------------------------------------------------------------
# G01 · Excel 分片必须给表头留一行
# ---------------------------------------------------------------------------
G01_FIX = "CHUNK = XLSX_MAX_ROWS - 1；上限常量按含表头算，切完读回校验实际行数"


def check_excel_chunk_header(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    consts: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
                consts[node.targets[0].id] = node.value.value
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        tgt = node.targets[0]
        if not isinstance(tgt, ast.Name):
            continue
        name = tgt.id.upper()
        val = node.value
        # CHUNK = 1048576  → 数据行吃掉表头那行，末条被静默丢弃
        if "CHUNK" in name and isinstance(val, ast.Constant) and val.value == 1048576:
            out.append(Finding("G01_EXCEL_CHUNK_HEADER", path, node.lineno,
                               "分片大小写成 1048576（含表头的硬上限），每片末行会被静默丢弃", G01_FIX))
        # CHUNK = XLSX_MAX_ROWS（没有 -1）
        if "CHUNK" in name and isinstance(val, ast.Name):
            base = val.id
            if consts.get(base) == 1048576:
                out.append(Finding("G01_EXCEL_CHUNK_HEADER", path, node.lineno,
                                   "CHUNK 直接引用含表头的上限常量，没有减 1", G01_FIX))
    return out



# ---------------------------------------------------------------------------
# G02 · 字段名兜底（抓取器写 poi_name，Excel 脚本习惯读 name）
# ---------------------------------------------------------------------------
G02_FIX = "用 r.get('poi_name') or r.get('name')；并让校验脚本断言「名称与源一致 + 空值数」"


def check_field_fallback(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Subscript):
            continue
        base = node.value
        slc = node.slice
        if not (isinstance(base, ast.Name) and base.id in {"r", "row", "poi"}):
            continue
        if isinstance(slc, ast.Constant) and slc.value in {"poi_name", "poi_type", "poi_id"}:
            out.append(Finding("G02_FIELD_FALLBACK", path, node.lineno,
                               "直接下标取 %r；抓取器字段是 poi_*，旧数据是 name/type，会整列为空" % slc.value,
                               G02_FIX))
    return out



# ---------------------------------------------------------------------------
# G03 · 校验正则必须白名单枚举，不许宽通配 + 后缀
# ---------------------------------------------------------------------------
G03_FIX = "先列白名单前缀再匹配后缀（如 FIELD_PREFIX = ('thing','thing_INSTANCE')），并加「旧口径必须被拒」用例"


def check_whitelist_regex(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    wide = re.compile(r"\[a-z\]\+\\d\{1,\d+\}")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if wide.search(node.value):
            out.append(Finding("G03_WHITELIST_REGEX", path, node.lineno,
                               "字段名校验用了 [a-z]+\\d{N} 宽通配，废弃口径（keyword1 等）会被放行", G03_FIX))
    return out



# ---------------------------------------------------------------------------
# G04 · 断言不许写死业务数字
# ---------------------------------------------------------------------------
G04_FIX = "改成自洽性判定：sum == PACK_VALUE_CENTS/100、A == B；业务变价不用改测试"


def check_no_hardcoded_total(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    # 查 assert / ck / check / eq 里的字面量大数（≥1000）
    # ★ 不按文件名过滤——闸门规则必须对所有脚本一视同仁，否则换个文件名就绕过。
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fname = ""
        if isinstance(node.func, ast.Name):
            fname = node.func.id
        elif isinstance(node.func, ast.Attribute):
            fname = node.func.attr
        if fname not in {"assert", "ck", "check", "eq"}:
            continue
        for arg in node.args:
            if isinstance(arg, ast.Compare) and isinstance(arg.comparators[0], ast.Constant):
                v = arg.comparators[0].value
                if isinstance(v, int) and v >= 1000:
                    out.append(Finding("G04_NO_HARDCODED_TOTAL", path, node.lineno,
                                       "断言写死业务数字 %d；业务一变就假红，或被人随手改成新数字" % v, G04_FIX))
    return out



# ---------------------------------------------------------------------------
# G05 · 大表必须 write_only
# ---------------------------------------------------------------------------
G05_FIX = "Workbook(write_only=True)；--fast 整段跳过样式循环；切完读回校验行数"

# ★ 豁免台账（抄 zlib）：集中、带理由、有下限断言。不许散落在代码注释里。
#   这里的 5 个脚本是历史实现：用 ws.cell() 事后改样式，与 write_only 不兼容；
#   它们已提供 --fast 参数，由调用方在百万行场景显式开启。
#   ★ 注意：这是「已知取舍」不是「已修好」——长期应迁到 WriteOnlyCell。
WRITE_ONLY_EXEMPTIONS: dict[str, str] = {
    "build-national-hospitals-excel.py": "ws.cell() 事后着色，需 --fast 跳样式循环；百万行必须传 --fast",
    "build-national-hotels-excel.py": "同上：分省 Sheet 事后着色，需 --fast",
    "build-national-scenic-excel.py": "同上：分省 Sheet 事后着色，需 --fast",
    "build-national-schools-excel.py": "同上：分省 Sheet 事后着色，需 --fast",
    "build-poi-excel.py": "通用小表工具，定位是千行级；百万行请用 build-national-*.py",
}


def check_workbook_write_only(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    name = Path(path).name
    if name in WRITE_ONLY_EXEMPTIONS:
        # 有豁免也必须确认脚本真的提供了 --fast 快速路径（除通用小表工具）
        if name != "build-poi-excel.py" and "--fast" not in src:
            out.append(Finding("G05_WRITE_ONLY", path, 1,
                               "豁免台账登记了 %s，但脚本未提供 --fast 快速路径" % name,
                               "加 --fast 参数并在百万行场景强制使用"))
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Workbook":
            has_wo = any(kw.arg == "write_only" for kw in node.keywords)
            if not has_wo:
                out.append(Finding("G05_WRITE_ONLY", path, node.lineno,
                                   "Workbook() 未开 write_only，百万行会 OOM/极慢", G05_FIX))
    return out



# ---------------------------------------------------------------------------
# G06 · 分片视图序号必须全局连续
# ---------------------------------------------------------------------------
G06_FIX = "序号用 lo + n 偏移，不许每片从 1 重排（否则同一序号在两片各出现一次，定位指错行）"


def check_shard_seq_offset(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id == "enumerate":
            # enumerate(x) 没传 start，且函数名/上下文暗示是分片 → 只提示可能风险
            if len(node.args) >= 1 and len(node.keywords) == 0 and "shard" in src.lower():
                # 检查是否有 enumerate(..., start=...)：无 start 且出现 lo 变量 = 可疑
                if re.search(r"\bseq\s*=\s*i\s*\+\s*1\b", src):
                    out.append(Finding("G06_SHARD_SEQ_OFFSET", path, node.lineno,
                                       "分片序号用 i+1 每片从 1 重排；跨片唯一标识会重复", G06_FIX))
                break
    return out



# ---------------------------------------------------------------------------
# G07 · 写单元格文本要防公式注入
# ---------------------------------------------------------------------------
G07_FIX = "以 = + - @ 开头的文本加前置单引号；校验层精确剥这一个转义符，避免假红"


def check_formula_escape(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    # 找 ws.append / cell(value=...) 直接写原始字段且没有 _safe 包装
    has_escape = bool(re.search(r"def\s+_?safe|lstrip\(['\"][=+\-@]|startswith\(.*=.*\+.*-.*@", src))
    if has_escape:
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "append" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.List) and arg.elts:
                    # 出现直接写 r.get('...name') 且无安全包装
                    for el in arg.elts:
                        if isinstance(el, ast.Call) and isinstance(el.func, ast.Attribute) and el.func.attr == "get":
                            out.append(Finding("G07_FORMULA_ESCAPE", path, node.lineno,
                                               "单元格直接写原始字段，= + - @ 开头的名称会被 Excel 当公式", G07_FIX))
                            break
    return out



# ---------------------------------------------------------------------------
# G08 · 判据不许在消费方另写一份（必须 import 唯一真源）
# ---------------------------------------------------------------------------
G08_FIX = "判据下沉到 kinds/*_rules.py 或 guard/rules.py；消费方只 import，闸门再加独立兜底基线"


def check_single_source_of_truth(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    if Path(path).name.endswith("_rules.py"):
        return out  # 真源本身可以定义
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        tgt = node.targets[0]
        if not isinstance(tgt, ast.Name):
            continue
        name = tgt.id
        if name in {"POLICE_WORD", "POLICE_EXEMPT", "SUSPICIOUS"} and isinstance(node.value, ast.Call):
            out.append(Finding("G08_SINGLE_SOURCE", path, node.lineno,
                               "消费方自己定义判据 %s；清洗层与闸门各写一份 → 一起漏一起绿" % name, G08_FIX))
    return out



# ---------------------------------------------------------------------------
# G09 · 正则不许匹配空串（末尾悬空 |）
# ---------------------------------------------------------------------------
G09_FIX = "删掉末尾悬空 |；check-regex 已能抓，必须接进 CI 汇总闸门"


def check_regex_empty_match(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        v = node.value
        if len(v) < 2 or "**" in v:
            continue
        if not any(c in v for c in r"|()[]{}*+?^$."):
            continue
        try:
            rx = re.compile(v)
            if rx.search("") is not None:
                out.append(Finding("G09_REGEX_EMPTY", path, node.lineno,
                                   "正则匹配空串（末尾悬空 | 的典型症状）→ 全表误命中", G09_FIX))
        except re.error:
            pass
    return out



# ---------------------------------------------------------------------------
# G10 · 配置扫描必须在剥注释后的文本上做
# ---------------------------------------------------------------------------
G10_FIX = "扫描 JS/JSON 配置前先 strip_js_comments()；注释掉的档位不算已注册"


def check_strip_comments(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    # 找 re.findall / re.search 且第二个参数来自 f.read() 的原始变量
    # ★ 不按文件名过滤——否则换个文件名就绕过闸门
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"findall", "search", "finditer"}:
            continue
        if len(node.args) < 2:
            continue
        arg = node.args[1]
        if isinstance(arg, ast.Name) and arg.id in {"src", "src_web", "content", "text"}:
            # 检查同函数作用域有没有 strip_js_comments 赋值
            if "strip_js_comments" not in src:
                out.append(Finding("G10_STRIP_COMMENTS", path, node.lineno,
                                   "在原始文本上扫配置；被 // 注释掉的档位也会被当成已注册", G10_FIX))
                break
    return out



# ---------------------------------------------------------------------------
# G11 · 抓取/批处理脚本全失败不能 exit(0)
# ---------------------------------------------------------------------------
G11_FIX = "全失败（done>0 但 poi==0）或错误率>50% 时 process.exit(2/3)，不许以成功状态结束"


def check_no_silent_all_fail(path: str, tree: ast.AST, src: str) -> list[Finding]:
    out: list[Finding] = []
    if not path.endswith(".js") or "fetch" not in Path(path).name:
        return out
    if "process.exit(0)" not in src:
        return out
    # ★ 必须有「非零退出」分支。抓取脚本任何情况下都不该只以 0 结束。
    has_nonzero = bool(re.search(r"process\.exit\([1-9]\d*\)", src))
    if not has_nonzero:
        out.append(Finding("G11_NO_SILENT_FAIL", path, 1,
                           "抓取脚本只有 process.exit(0) 结束，全失败时调度器以为成功",
                           G11_FIX))
    return out


# ---------------------------------------------------------------------------
# 规则注册与汇总闸门
# ---------------------------------------------------------------------------
RULES: list[Rule] = [
    Rule(
        "G01_EXCEL_CHUNK_HEADER", check_excel_chunk_header,
        BAD_SAMPLE="XLSX_MAX_ROWS = 1048576\nCHUNK = 1048576\n",
        GOOD_SAMPLE="XLSX_MAX_ROWS = 1048576\nCHUNK = XLSX_MAX_ROWS - 1\n",
        WHY="Excel 单 Sheet 上限 1,048,576 行含表头，按数据行切会吞末条且不报错",
    ),
    Rule(
        "G02_FIELD_FALLBACK", check_field_fallback,
        BAD_SAMPLE="def f(r):\n    return r['poi_name']\n",
        GOOD_SAMPLE="def f(r):\n    return r.get('poi_name') or r.get('name')\n",
        WHY="字段名不匹配不报错，只是整列空——典型假绿",
    ),
    Rule(
        "G03_WHITELIST_REGEX", check_whitelist_regex,
        BAD_SAMPLE="FIELD_RE = re.compile(r'^[a-z]+\\d{1,3}$')\n",
        GOOD_SAMPLE="FIELD_PREFIX = ('thing', 'thing_INSTANCE')\n",
        WHY="keyword1 老模板口径被宽通配放行，闸门全绿但接口必拒",
    ),
    Rule(
        "G04_NO_HARDCODED_TOTAL", check_no_hardcoded_total,
        BAD_SAMPLE="def ck(name, cond):\n    pass\nck('total', len(data) == 2677)\n",
        GOOD_SAMPLE="def ck(name, cond):\n    pass\nck('total', len(data) == INTENDED_N)\n",
        WHY="写死数字只有假红或被篡改两种结局",
    ),
    Rule(
        "G05_WRITE_ONLY", check_workbook_write_only,
        BAD_SAMPLE="from openpyxl import Workbook\nwb = Workbook()\n",
        GOOD_SAMPLE="from openpyxl import Workbook\nwb = Workbook(write_only=True)\n",
        WHY="普通模式百万行 15 分钟写不完，write_only 2-3 分钟",
    ),
    Rule(
        "G06_SHARD_SEQ_OFFSET", check_shard_seq_offset,
        BAD_SAMPLE="for i, row in enumerate(shard):\n    seq = i + 1\n",
        GOOD_SAMPLE="for i, row in enumerate(shard, start=lo):\n    seq = i + 1\n",
        WHY="跨文件序号不连续，按序号定位行会指错",
    ),
    Rule(
        "G07_FORMULA_ESCAPE", check_formula_escape,
        BAD_SAMPLE="ws.append([r.get('name')])\n",
        GOOD_SAMPLE=(
            "def _safe(v):\n"
            "    return \"'\" + v if v[:1] in ('=', '+', '-', '@') else v\n"
            "ws.append([_safe(r.get('name'))])\n"
        ),
        WHY="公式注入会让 Excel 执行单元格内容",
    ),
    Rule(
        "G08_SINGLE_SOURCE", check_single_source_of_truth,
        BAD_SAMPLE="POLICE_WORD = re.compile('交警|巡警')\n",
        GOOD_SAMPLE="from kinds.gov_rules import is_police\n",
        WHY="缩写词表两边各一份，全称形态一起漏 → 假绿 1850 条",
    ),
    Rule(
        "G09_REGEX_EMPTY", check_regex_empty_match,
        BAD_SAMPLE="PAT = r'民营|私立|华康|'\n",
        GOOD_SAMPLE="PAT = r'民营|私立|华康'\n",
        WHY="末尾多一个 | 会匹配空串，76029 条医院全被标民营",
    ),
    Rule(
        "G10_STRIP_COMMENTS", check_strip_comments,
        BAD_SAMPLE="import re\ndef f(src):\n    return re.findall(r'(\\w+):', src)\n",
        GOOD_SAMPLE=(
            "import re\n"
            "def strip_js_comments(src):\n"
            "    return src\n"
            "def f(src):\n"
            "    return re.findall(r'(\\w+):', strip_js_comments(src))\n"
        ),
        WHY="注释掉的档位被当成已注册，闸门全绿但线上接口报未知档案类型",
    ),
    Rule(
        "G11_NO_SILENT_FAIL", check_no_silent_all_fail,
        BAD_SAMPLE="const total = 0;\nconsole.log('done');\nprocess.exit(0);\n",
        GOOD_SAMPLE=(
            "const total = 0;\nconsole.log('done');\n"
            "if (total === 0) process.exit(2);\nprocess.exit(0);\n"
        ),
        WHY="抓取全挂但退出码 0，日志还写「完成」——静默交付空表",
        SAMPLE_PATH="fetch-test.js",  # JS 规则，不走 ast.parse
    ),
]


def run_all(files: Iterable[str | Path]) -> list[Finding]:
    """汇总闸门：跑完所有规则再统一返回，不在第一个失败处中断。"""
    findings: list[Finding] = []
    for f in files:
        p = Path(f)
        try:
            src = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        is_js = p.suffix in {".js", ".jsx", ".ts"}
        tree: ast.AST
        if is_js:
            tree = ast.Module(body=[], type_ignores=[])
        else:
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
        for rule in RULES:
            if is_js and not rule.is_js:
                continue  # Python 规则不扫 JS 文件
            if not is_js and rule.is_js:
                continue  # JS 规则不扫 Python 文件
            findings.extend(rule(str(p), tree, src))
    return findings


def self_check() -> list[str]:
    """每条规则喂 BAD_SAMPLE 必须红、GOOD_SAMPLE 必须绿。返回失败说明。"""
    fails: list[str] = []
    for rule in RULES:
        bad = rule.BAD_SAMPLE
        good = rule.GOOD_SAMPLE
        if not bad or not good:
            fails.append("%s 缺少反向自测样本" % rule.name)
            continue
        sample_path = rule.SAMPLE_PATH or "<self-test>"
        if rule.is_js:
            btree = gtree = ast.Module(body=[], type_ignores=[])
        else:
            btree, gtree = ast.parse(bad), ast.parse(good)
        if not rule(sample_path, btree, bad):
            fails.append("%s 反向自测失效：BAD_SAMPLE 没变红" % rule.name)
        if rule(sample_path, gtree, good):
            fails.append("%s 反向自测失效：GOOD_SAMPLE 误报" % rule.name)
    return fails
