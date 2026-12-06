#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill 文档自洽闸门（2026-11-16 重新梳理后新增）。

★ 为什么需要：SKILL.md 是「说明文档」，它自己不会报错。
   实测踩过的两类假绿：
     ① 文档写「注册 7 处」，脚本实际检查 8 处 → 照文档做会漏 PROFILES，
        线上直接报「未知档案类型」，而文档一声不吭。
     ② 文档写「已注册 4 档」，其中 2 档其实已 platform:false 下线。
   → 凡是文档里带数字 / 带名单，就必须有一条断言把它和真源绑一起。

判据原则（跨项目通用）：
  · **不写死业务数字**，全部改成自洽性判定（「文档说的 == 脚本/配置实际的」）。
  · 判据只此一份；本闸门直接读 SKILL.md 与脚本源码，不另维护名单。
  · 带注入自检：违规必须变红，恢复必须变绿。

用法：
    python scripts/verify-skill-doc.py                  # 全量校验
    python scripts/verify-skill-doc.py --selftest      # 注入自检（不改磁盘）
    python scripts/verify-skill-doc.py --json          # 机器可读输出

只读：本脚本绝不修改任何文件；--selftest 的注入只作用于内存副本。
"""
import argparse
import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SKILL_MD = os.path.join(SKILL_DIR, 'SKILL.md')
REFS_DIR = os.path.join(SKILL_DIR, 'references')
SCRIPTS_DIR = HERE
KINDS_DIR = os.path.join(SKILL_DIR, 'kinds')

# 平台工程路径（可选维度：存在才校验，不存在要明确打印 SKIP，不许静默略过）
PLATFORM_PROJECT = os.environ.get(
    'ARCHIVE_PROJECT',
    r'E:/workbuddyfile/天河水甲级管理平台/admin-server')


def read(p):
    with io.open(p, encoding='utf-8', newline='') as f:
        s = f.read()
    # ★ 行尾归一化：Windows 下 Python 写文件会产生 CRLF，
    #   而本脚本所有正则都按 \n 写。不归一化会导致 frontmatter 匹配失败 →
    #   A1/A2/A3 全红，却看不出文件其实没问题（2026-12-05 实测踩到）。
    return s.replace('\r\n', '\n').replace('\r', '\n')


def _force_utf8_stdout():
    """★ Windows CI 的 stdout 是 cp1252，本脚本满屏中文 →
    UnicodeEncodeError → 进程 exit 1（2026-12-06 实测：guard/scan 两 gate 红，
    pytest/ruff/mypy 输出纯 ASCII 所以没事，极具迷惑性）。
    errors="backslashreplace" 兜底：编不出也绝不因打印而崩。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding='utf-8', errors='backslashreplace')
        except (ValueError, OSError):
            pass


def load_module(name, path):
    """按文件路径加载 .py（文件名带连字符时 import 语句不可用）。"""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    # ★ 必须先注册到 sys.modules 再 exec_module：
    #   Python 3.13 的 @dataclass 解析字符串注解时要反查 cls.__module__，
    #   不注册会报 AttributeError: 'NoneType' object has no attribute '__dict__'。
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return mod


_PLATFORM_INDEX = None


def platform_file_index():
    """平台工程里的文件名索引（用于解析「平台侧脚本引用」）。

    ★ 只索引文件名，不建例外名单 —— 平台工程新增脚本自动生效。
    ★ 限定 .js/.py，且跳过 node_modules / .bak / __pycache__ 之类噪声。
    """
    global _PLATFORM_INDEX
    if _PLATFORM_INDEX is not None:
        return _PLATFORM_INDEX
    idx = {}
    if os.path.isdir(PLATFORM_PROJECT):
        for root, dirs, files in os.walk(PLATFORM_PROJECT):
            dirs[:] = [x for x in dirs
                       if x not in ('node_modules', '__pycache__', '.git', '_备份')]
            for fn in files:
                if fn.endswith(('.js', '.py')):
                    idx.setdefault(fn, os.path.join(root, fn))
    _PLATFORM_INDEX = idx
    return idx


def collect():
    d = {}
    d['skill_md'] = read(SKILL_MD)

    # frontmatter
    m = re.search(r'^---\n([\s\S]*?)\n---', d['skill_md'], re.M)
    d['frontmatter'] = m.group(1) if m else ''
    d['version'] = re.search(r'^version:\s*(\S+)', d['frontmatter'], re.M)
    d['version'] = d['version'].group(1) if d['version'] else None
    d['name'] = re.search(r'^name:\s*(\S+)', d['frontmatter'], re.M)
    d['name'] = d['name'].group(1) if d['name'] else None

    # markdown 链接指向的 references 文件
    d['ref_links'] = re.findall(r'\]\((references/[^)]+\.md)\)', d['skill_md'])
    d['ref_files'] = sorted(
        fn for fn in os.listdir(REFS_DIR) if fn.endswith('.md')) if os.path.isdir(REFS_DIR) else []

    # 反引号里提到的脚本名（.py / .js）
    quoted = re.findall(r'`([^`\n]+\.(?:py|js))`', d['skill_md'])
    d['quoted_scripts'] = sorted(set(quoted))

    # kinds 配置
    d['kind_files'] = sorted(
        fn[:-5] for fn in os.listdir(KINDS_DIR) if fn.endswith('.json')
    ) if os.path.isdir(KINDS_DIR) else []
    d['kind_platform'] = {}
    for k in d['kind_files']:
        cfg = json.loads(read(os.path.join(KINDS_DIR, k + '.json')))
        d['kind_platform'][k] = bool(cfg.get('platform', True))

    # ★ 两个脚本文件名带连字符，不能当模块 import → 按路径显式加载。
    #   判据直接调用脚本自己的函数，不在这里另写一份档位清单。
    conv = load_module('conv', os.path.join(SCRIPTS_DIR, 'to-archive-csv.py'))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        d['conv_kinds'] = sorted(conv.list_kinds())

    reg = load_module('reg', os.path.join(SCRIPTS_DIR, 'register-archive-kind.py'))
    # checks_for 返回的是「(相对路径, 正则, 说明)」三元组列表 → 长度即注册处数
    d['reg_entries'] = len(reg.checks_for('gov', {}))
    d['reg_files'] = [x[0] for x in reg.checks_for('gov', {})]

    # ★ F 维度：上线手册「发版之后」那一章（A5 只保证有第 6 步，不保证收口）
    d['handbook'] = read(os.path.join(REFS_DIR, '档案库上线手册.md'))

    # 文档里声明的「N 处注册」（主文档 + 上线手册都要对）
    d['doc_reg_counts'] = []
    for p in [SKILL_MD, os.path.join(REFS_DIR, '档案库上线手册.md')]:
        if os.path.exists(p):
            d['doc_reg_counts'] += [
                int(x) for x in re.findall(r'[★\s](\d+)\s*处注册', read(p))]

    # ★ H 维度：SKILL.md 声明的闸门规则数 == guard/checker.py 实际规则数。
    #   踩过的坑：v2.0 先写 9 条，后补 G10/G11 到 11 条，文档 5 处仍写 9。
    #   文档里带数字就必须绑真源，否则「文档全绿」只是没人核对。
    checker_path = os.path.join(SKILL_DIR, 'guard', 'checker.py')
    if os.path.exists(checker_path):
        d['actual_rule_count'] = len(
            load_module('guard_checker', checker_path).RULES)
    else:
        d['actual_rule_count'] = None
    d['doc_rule_counts'] = [
        int(x) for x in re.findall(r'(\d+)\s*条\s*AST', d['skill_md'])]

    # 平台侧 8 处档位集合一致性（可选）
    d['platform_sets'] = None
    if os.path.isdir(PLATFORM_PROJECT):
        reg = load_module('reg_platform',
                          os.path.join(SCRIPTS_DIR, 'register-archive-kind.py'))
        d['platform_sets'] = reg._collect_kinds(PLATFORM_PROJECT)

    # ★ I 维度：证据纪律（统计显著性 / estimated-measured / 可复现 / CI /
    #   对抗测试 / 执行报告 / 数据落点）—— 来自 2026-12-05 headroom 评估。
    ev_path = os.path.join(REFS_DIR, '证据纪律-统计与可复现.md')
    d['evidence_md'] = read(ev_path) if os.path.exists(ev_path) else ''
    ci_path = os.path.join(SKILL_DIR, '.github', 'workflows', 'ci.yml')
    d['ci_yml'] = read(ci_path) if os.path.exists(ci_path) else ''
    pol_path = os.path.join(SKILL_DIR, 'AI_POLICY.md')
    d['ai_policy'] = read(pol_path) if os.path.exists(pol_path) else ''
    checker_path = os.path.join(SKILL_DIR, 'guard', 'checker.py')
    d['checker_src'] = read(checker_path) if os.path.exists(checker_path) else ''
    # I9 自证：临时样本走同一个 read()，CRLF 必须被吃掉
    import tempfile
    with tempfile.NamedTemporaryFile('wb', delete=False) as tf:
        tf.write(b'---\r\nname: eol-test\r\nversion: 0\r\n---\r\n')
        tmp = tf.name
    try:
        d['_eol_ok'] = '\r' not in read(tmp) and 'name: eol-test' in read(tmp)
    finally:
        os.unlink(tmp)
    d['test_files'] = []
    tests_dir = os.path.join(SKILL_DIR, 'tests')
    if os.path.isdir(tests_dir):
        d['test_files'] = [x for x in os.listdir(tests_dir)
                           if x.startswith('test_') and x.endswith('.py')]

    # ★ I4d 用：打印中文的脚本源码（注入自检要能改它，所以必须走 d 而不是直接读盘）
    d['utf8_scripts'] = {}
    for rel in ('guard/cli.py', 'scripts/ci-ok.py', 'scripts/verify-skill-doc.py'):
        p = os.path.join(SKILL_DIR, rel.replace('/', os.sep))
        d['utf8_scripts'][rel] = read(p) if os.path.exists(p) else None

    # ★ J 维度：版本号三处必须相等（SKILL.md / pyproject.toml / guard/__init__.py）
    #   2026-12-06 实测：SKILL.md 写 2.2.0，pyproject 与 __init__ 仍是 2.1.0，
    #   而 A~I 没有任何一维管版本号 → 漂移无人发现。
    pyproject_path = os.path.join(SKILL_DIR, 'pyproject.toml')
    d['pyproject_version'] = None
    if os.path.exists(pyproject_path):
        m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']',
                      read(pyproject_path), re.M)
        d['pyproject_version'] = m.group(1) if m else None
    init_path = os.path.join(SKILL_DIR, 'guard', '__init__.py')
    d['init_version'] = None
    if os.path.exists(init_path):
        m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']',
                      read(init_path), re.M)
        d['init_version'] = m.group(1) if m else None
    return d


def check(d):
    """返回失败项列表。每项以维度标签开头。"""
    f = []

    # A 结构维度
    if not d['frontmatter']:
        f.append('A1 结构：SKILL.md 缺 frontmatter')
    # ★ 自洽判定：frontmatter name 必须等于 skill 目录名（不写死具体名字，
    #   否则改名就假红；目录名变了而文档没跟上才该红）。
    expect_name = os.path.basename(SKILL_DIR)
    if d['name'] != expect_name:
        f.append('A2 结构：frontmatter name (%r) != 目录名 (%r)' % (d['name'], expect_name))
    if not d['version']:
        f.append('A3 结构：缺 version')
    if '修订记录' not in d['skill_md']:
        f.append('A4 结构：缺修订记录章节')
    # ★ 兼容「步骤 6」「第 6 步」「⑥」三种写法——别因为排版变体假红
    has_step6 = any(x in d['skill_md'] for x in ('步骤 6', '第 6 步', '⑥', '建索引'))
    if not has_step6 or '建索引' not in d['skill_md']:
        f.append('A5 ★结构：缺第 6 步上线链路（历史最大缺口）')

    # B 引用维度
    for rel in d['ref_links']:
        p = os.path.join(SKILL_DIR, rel.replace('/', os.sep))
        if not os.path.exists(p):
            f.append('B1 引用：%s 不存在' % rel)
    if len(d['ref_files']) < 3:
        f.append('B2 引用：references 少于 3 份文档（专题未下沉）')

    # B3 ★ 脚本引用按「意图」判：引用必须能在**任一侧**解析到。
    #   · skill/scripts/ 下 → 本技能脚本
    #   · 平台工程下（按路径或按文件名）→ 平台侧脚本，属正常引用
    #   · 两侧都找不到 → 才是真缺失
    #   不写「例外名单」：以后新增平台脚本引用也不会假红。
    #   带 < > 的是模板占位，跳过；带 {a,b} 的展开；带 * 的当 glob。
    import glob
    pf = platform_file_index()
    missing = []
    resolved_platform = []
    for s in d['quoted_scripts']:
        if '<' in s or '>' in s:
            continue
        candidates = [s]
        mm = re.search(r'\{([^}]*)\}', s)
        if mm:
            candidates = [s[:mm.start()] + x + s[mm.end():]
                          for x in mm.group(1).split(',')]
        for c in candidates:
            if '*' in c:
                # ★ 同时搜 scripts/ 与技能根（kinds/*_rules.py 在根下）
                hits = glob.glob(os.path.join(SCRIPTS_DIR, c))
                hits += glob.glob(os.path.join(SKILL_DIR, c))
                if not hits:
                    missing.append(c)
                continue
            if os.path.exists(os.path.join(SCRIPTS_DIR, c)):
                continue
            # ★ v2.0：guard/ 下的闸门脚本也算本技能脚本
            if os.path.exists(os.path.join(SKILL_DIR, c)):
                continue
            # 平台工程：先按给定相对路径，再按文件名（修订记录里常只写文件名）
            rel = c.replace('/', os.sep)
            if os.path.exists(os.path.join(PLATFORM_PROJECT, rel)):
                resolved_platform.append(c)
                continue
            if os.path.basename(c) in pf:
                resolved_platform.append(c)
                continue
            missing.append(c)
    if missing:
        f.append('B3 脚本引用：以下引用两侧都解析不到 → %s'
                 % ', '.join(sorted(set(missing))))
    d['_skipped_platform'] = sorted(set(resolved_platform))

    # C 档位维度（自洽，不写死数字）
    if sorted(d['kind_files']) != d['conv_kinds']:
        f.append('C1 ★档位：kinds/*.json 与 to-archive-csv --list-kinds 不一致 '
                 '(%s vs %s)' % (d['kind_files'], d['conv_kinds']))
    # 文档里点名的 kinds 集合必须等于实际集合
    doc_kinds = set()
    for k in d['kind_files']:
        if re.search(r'`%s`' % re.escape(k), d['skill_md']):
            doc_kinds.add(k)
    if doc_kinds and doc_kinds != set(d['kind_files']):
        f.append('C2 ★档位：SKILL.md 点名的档位 %s != 实际 %s'
                 % (sorted(doc_kinds), d['kind_files']))
    if not any(v is False for v in d['kind_platform'].values()):
        # 不是硬性错误：允许全部在线；但文档若宣称「已下线」就必须真有下线的
        if 'platform:false' in d['skill_md'] or '已下线' in d['skill_md']:
            f.append('C3 ★档位：文档说有下线档，实际没有 platform:false')
    else:
        offline = sorted(k for k, v in d['kind_platform'].items() if not v)
        for k in offline:
            if k not in d['skill_md']:
                f.append('C4 档位：已下线档 %s 未在文档说明' % k)

    # D 注册处数维度（★ 文档数字 == 脚本实际）
    if d['reg_entries'] < 1:
        f.append('D1 注册：没能从 register-archive-kind.py 解析出检查项')
    if not d['doc_reg_counts']:
        f.append('D2 注册：文档里没有「N 处注册」声明，无法绑定')
    for n in d['doc_reg_counts']:
        if n != d['reg_entries']:
            f.append('D3 ★注册：文档写 %d 处，脚本实际 %d 处（会漏注册点）'
                     % (n, d['reg_entries']))
    # 第 8 处 PROFILES 必须被文档点名（历史漏项）
    if 'PROFILES' not in d['skill_md']:
        f.append('D4 ★注册：主文档未点名 PROFILES 接口白名单')
    if 'routes-archive.js' not in read(os.path.join(REFS_DIR, '档案库上线手册.md')):
        f.append('D5 注册：上线手册未列出 routes-archive.js')

    # E 平台侧集合一致性（可选维度，必须显式打印 SKIP，不许静默）
    if d['platform_sets'] is None:
        d['_platform_note'] = 'SKIP（平台工程不在本机：%s）' % PLATFORM_PROJECT
    else:
        base = d['platform_sets'].get('后端档位 KINDS') or set()
        bad = [name for name, ks in d['platform_sets'].items()
               if name != '后端档位 KINDS' and (base - ks)]
        if not base:
            f.append('E1 平台：读不到后端 KINDS 集合')
        if bad:
            f.append('E2 ★平台：档位集合不一致，缺项在 → %s' % ', '.join(sorted(bad)))
        d['_platform_note'] = 'OK（后端 %d 档，%d 处集合一致）' % (
            len(base), len(d['platform_sets']))

    # F 上线手册「发版后收口」维度
    #   ★ 2026-11-16 实测：10 个文件 md5 全对、两档线上可查，deploy.sh 仍只
    #     部分通过 —— 因为「代码清单」与「三地备份」是发版后状态，不是文件正确性。
    #     还有 idx 的 csvMtimeMs 与上传脚本各自算一遍导致 1ms 漂移 → stale=true。
    #     这两坑不写进手册，下次照样踩。
    hb = d.get('handbook', '')
    for name, tok in [
        ('代码清单 code-manifest.json', 'code-manifest.json'),
        ('三地备份 backup.sh', 'backup.sh'),
        ('数据源台账 MANIFEST.csv', 'MANIFEST.csv'),
        ('mtime 唯一真源 csvMtimeMs', 'csvMtimeMs'),
        ('B6 判据 stale', 'stale=true'),
        ('生产自检必须全项通过', '全项通过'),
        ('不要全量生成清单', '--emit-manifest'),
    ]:
        if tok not in hb:
            f.append('F1 ★上线手册缺「%s」→ 找不到 %s' % (name, tok))
    for phrase in ('仍在本机', '仍处于「待上线」状态', '没有上传任何文件'):
        if phrase in hb:
            f.append('F2 ★上线手册有过时表述「%s」（与实际上线状态自相矛盾）' % phrase)

    # G 上线手册「已有档案补数据（补省）」维度
    #   ★ 2026-11-17 实测：截图里一批省显示 (0)，定因发现底稿 34 省全有、
    #     交付 CSV 只有 13 省 —— 是管线截断不是没抓；且补数据比新增档
    #     多了「省份下拉 / 坐标覆盖 / 交付物重出 / 历史快照文档」四条维度。
    #     不写进手册，下次照样只会「重抓一遍」。
    for name, tok in [
        ('已有档案补数据章节', '已有档案补数据'),
        ('options 省份下拉判据', 'options('),
        ('纯追加不重转既有数据', '纯追加'),
        ('范围清单判据唯一真源', '判据唯一真源'),
        ('坐标覆盖维度', '坐标覆盖'),
        ('交付物重出 + xlsxwriter', 'xlsxwriter'),
        ('交接基线是历史快照', '历史快照'),
    ]:
        if tok not in hb:
            f.append('G1 ★上线手册缺「%s」→ 找不到 %s' % (name, tok))
    # G2 补省二次实测：判据补全 / 自检假绿 / 重放必须重出全部带数字产物
    #   ★ 2026-11-17 实测：闸门报「18/18 全绿」其实是深拷贝抛异常被当成变红，
    #     以及「含警字兜底」抓到新形态后靠单独放行修（假绿）。
    #     这两条不固化成可重跑断言，下次照样踩。
    # ---- H 维度：闸门规则数（文档声明 == 代码真源） ----
    actual = d.get('actual_rule_count')
    if actual is not None:
        for n in d.get('doc_rule_counts', []):
            if n != actual:
                f.append('H1 ★规则数：文档写 %d 条 AST 规则，guard/checker.py 实际 %d 条'
                         '（文档漂移——本 skill 自己的铁律 #17）' % (n, actual))
        if not d.get('doc_rule_counts'):
            f.append('H2 规则数：SKILL.md 没有声明 AST 规则条数，无法绑定真源')

    for name, tok in [
        ('判据补全到唯一真源 POLICE_WORD', 'POLICE_WORD'),
        ('漏网形态回归正例 MUST_EXCLUDE', 'MUST_EXCLUDE'),
        ('不放宽豁免台账 POLICE_EXEMPT', 'POLICE_EXEMPT'),
        ('注入自检用深拷贝', 'copy.deepcopy'),
        ('注入自检对照组', '对照组'),
        ('重放前恢复补省前基线', '恢复到补省前基线'),
        ('分片行数合计断言', '分片行数之和'),
    ]:
        if tok not in hb:
            f.append('G2 ★上线手册缺「%s」→ 找不到 %s' % (name, tok))

    # ---- I 维度：证据纪律（7 条，来自 headroom 评估） ----
    ev = d.get('evidence_md', '')
    ci = d.get('ci_yml', '')

    # I1 统计显著性三件套
    for tok in ('置信区间', 'N=100', '无显著差异'):
        if tok not in ev:
            f.append('I1 ★证据：统计显著性缺「%s」（噪声会被说成提升）' % tok)

    # I2 estimated / measured 分开
    for tok in ('estimated', 'measured', 'holdout', '反事实'):
        if tok not in ev:
            f.append('I2 ★证据：estimated/measured 缺「%s」（估算会被标成实测）' % tok)

    # I3 可复现（seed + 脚本引用真实存在）
    if '--seed' not in ev or '可复现' not in ev:
        f.append('I3 ★证据：缺 seed 或「可复现」声明（文档数字没绑脚本）')
    for script in re.findall(r'--seed[^\n`]*?\b([\w.-]+\.(?:py|js))', ev):
        if not os.path.exists(os.path.join(SCRIPTS_DIR, script)) and \
           not os.path.exists(os.path.join(SKILL_DIR, script)):
            f.append('I3 ★证据：seed 引用的脚本 %s 不存在' % script)

    # I4 CI 真跑 + action pin hash + pip 工具钉版本
    if ci.count('continue-on-error: true') < 3:
        f.append('I4 ★CI：continue-on-error 少于 3 处（会在第一个失败处中断）')
    if 'if: always()' not in ci:
        f.append('I4 ★CI：缺汇总闸门 if: always()')
    uses_lines = [ln.strip() for ln in ci.splitlines() if re.search(r'\buses:', ln)]
    for ln in uses_lines:
        m = re.search(r'uses:\s*(\S+)@(\S+)', ln)
        if not m:
            continue
        ref = m.group(2).split('#')[0].strip()
        if not re.fullmatch(r'[0-9a-f]{40}', ref):
            f.append('I4 ★CI：action 未钉 commit hash（供应链风险）→ %s' % ln)
    # ★ I4b pip 工具也必须钉版本（2026-12-06 实测踩到）：
    #   action 钉了 hash，pip 却装浮动版本 → ruff 0.17.6 默认 select 变宽，
    #   凭空多 41 条错误，CI 三次全红而本地闸门全绿。
    #   同一条供应链纪律，action 钉了 pip 没钉 = 漏了一维。
    for ln in ci.splitlines():
        s = ln.strip()
        if s.startswith('#') or 'pip install' not in s:
            continue
        for tool in ('pytest', 'ruff', 'mypy'):
            # 匹配裸工具名（后面没有 ==），即未钉版本
            if re.search(r'(?<![\w.-])%s(?![\w.-])(?!\s*==)' % tool, s):
                f.append('I4 ★CI：pip install 未钉 %s 版本（工具升级会改判据）→ %s'
                         % (tool, s))
    # ★ I4c 判据不许依赖 shell（2026-12-06 实测）：
    #   ci-ok 汇总步原用 bash heredoc（python - <<'PY'），Windows runner
    #   默认 shell 是 pwsh → 解析失败 → 3 个 Windows job 全红，
    #   而 5 个 gate 的 conclusion 因 continue-on-error 全是 success。
    #   判据必须放 .py 文件，任何 shell 都能跑。
    if re.search(r"<<\s*['\"]?\w+", ci):
        f.append('I4 ★CI：ci.yml 出现 shell heredoc（Windows runner 用 pwsh 会解析失败）'
                 '→ 判据挪进 scripts/ci-ok.py')
    if 'scripts/ci-ok.py' not in ci:
        f.append('I4 ★CI：汇总闸门未调用 scripts/ci-ok.py（判据须与 shell 解耦）')
    # ★ I4d 打印中文的脚本必须显式把 stdout 重配成 UTF-8（2026-12-06 实测）：
    #   Windows CI runner 的 stdout 是 cp1252 → UnicodeEncodeError → exit 1。
    #   现象：guard/scan 两 gate 红，pytest/ruff/mypy 输出纯 ASCII 所以没事，
    #   而本地 Windows（GBK 控制台）跑是绿的 —— 只有 CI 红，极难定位。
    for rel, src_py in (d.get('utf8_scripts') or {}).items():
        if src_py is None:
            continue
        if '_force_utf8_stdout' not in src_py:
            f.append('I4 ★CI：%s 打印中文但未调 _force_utf8_stdout()'
                     '（Windows CI 的 cp1252 stdout 会 UnicodeEncodeError）' % rel)

    # I5 测试规模 + 对抗样本
    if len(d.get('test_files', [])) < 2:
        f.append('I5 ★测试：test_*.py 少于 2 个')
    for tok in ('对抗测试', '最坏情况'):
        if tok not in ev:
            f.append('I5 ★测试：证据纪律缺「%s」（只有 happy path）' % tok)
    src = d.get('checker_src', '')
    if src and 'BAD_SAMPLE' not in src:
        f.append('I5 ★测试：checker.py 缺 BAD_SAMPLE 反向自测')

    # I6 报告实际执行的策略
    for tok in ('实际执行的策略', 'fallback'):
        if tok not in ev:
            f.append('I6 ★证据：缺「%s」（报告的是检测策略而非实际策略）' % tok)

    # I7 数据落点
    for tok in ('数据落点', '私报通道', '敏感目录'):
        if tok not in ev:
            f.append('I7 ★证据：安全策略缺「%s」' % tok)
    if '假绿' not in d.get('ai_policy', ''):
        f.append('I7 ★证据：AI_POLICY.md 未声明假绿边界')

    # I8 自洽：SKILL.md 里写死的 references 份数必须等于实际份数
    #   ★ 这次落地时自己踩到：新增证据纪律篇后文档仍写「6 份」，全绿放过。
    #   文档数字必须绑真源 —— 这也是当初 H 维度存在的原因。
    # 用「（N 份」宽松匹配，兼容后面带「，含XX篇」的说明文字
    m_ref = re.search(r'references/\s*历史踩坑与上线手册（(\d+)\s*份', d['skill_md'])
    if m_ref and int(m_ref.group(1)) != len(d['ref_files']):
        f.append('I8 ★自洽：SKILL.md 写 references %s 份，实际 %d 份'
                 % (m_ref.group(1), len(d['ref_files'])))

    # I9 行尾归一化自证：read() 必须把 CRLF 变成 LF，否则 frontmatter 正则失效。
    #   ★ 2026-12-05 实测：Python 写文件产生 CRLF → A1/A2/A3 全红但文件本身没问题。
    #   这条断言直接喂 CRLF 样本，证明归一化真生效（不是靠"应该没问题"）。
    if not d.get('_eol_ok', False):
        f.append('I9 ★自洽：read() 未归一化 CRLF（Windows 写入会假红）')

    # ---- J 维度：版本号三处自洽 ----
    #   SKILL.md frontmatter / pyproject.toml / guard/__init__.py 必须同一个版本。
    #   判据写「三处相等」，不写死具体版本号 —— 发版只改一处就红，改齐就绿。
    versions = {
        'SKILL.md': d.get('version'),
        'pyproject.toml': d.get('pyproject_version'),
        'guard/__init__.py': d.get('init_version'),
    }
    # J1 · 读取失败：任一处读不到版本号就点名（这一维无法绑定自洽）
    for src_name, v in versions.items():
        if not v:
            f.append('J1 ★版本：%s 里读不到版本号（无法绑定自洽）' % src_name)
    # J2 · 值冲突：只对「读到的子集」判不相等。
    #   ★ 2026-12-06 实测盲区：原来写成 all(versions.values()) and ...，
    #     一处缺失就短路 → 另两处的漂移不报（实测 SKILL.md=2.2.2 /
    #     pyproject=2.1.0 / __init__=None 只报 J1，pyproject 落后完全没提）。
    #     闸门仍会红，不是假绿，但错误信息误导：有人只补缺失那处，漂移留在线上。
    #   ⇒ 「读取失败」与「值冲突」是两类错，必须各自独立报出，不得互相短路。
    present = {k: v for k, v in versions.items() if v}
    if len(set(present.values())) > 1:
        f.append('J2 ★版本：版本号漂移 → %s'
                 % ', '.join('%s=%s' % (k, v) for k, v in sorted(present.items())))
    return f


INJECTIONS = [
    ('删掉一个 references 链接',
     lambda x: x['ref_links'].append('references/不存在的文件.md'), 'B1'),
    ('脚本引用被改坏',
     lambda x: x['quoted_scripts'].append('not-exist-script.py'), 'B3'),
    ('frontmatter name 被改',
     lambda x: x.__setitem__('name', 'other-skill'), 'A2'),
    ('version 被删',
     lambda x: x.__setitem__('version', None), 'A3'),
    ('第 6 步上线章节被删',
     lambda x: x.__setitem__('skill_md', x['skill_md'].replace('步骤 6', '步骤 X')
                            .replace('建索引', '')), 'A5'),
    ('文档注册处数被改成旧值',
     lambda x: x.__setitem__('doc_reg_counts', [7]), 'D3'),
    ('注册器检查项被删一条',
     lambda x: x.__setitem__('reg_entries', x['reg_entries'] - 1), 'D3'),
    ('PROFILES 说明被删',
     lambda x: x.__setitem__('skill_md', x['skill_md'].replace('PROFILES', '')), 'D4'),
    ('档位配置与转换器漂移',
     lambda x: x.__setitem__('conv_kinds', x['conv_kinds'] + ['phantom']), 'C1'),
    ('平台档位集合少一处',
     lambda x: x['platform_sets'] and x['platform_sets'].__setitem__(
         '驾驶舱 ARCHIVE_ORDER', set()), 'E2'),
    ('上线手册删掉 mtime 口径',
     lambda x: x.__setitem__('handbook', x['handbook'].replace('csvMtimeMs', 'csvTime')), 'F1'),
    ('上线手册写回过时状态',
     lambda x: x.__setitem__('handbook', x['handbook'] + '\n仍在本机，待上线。'), 'F2'),
    ('上线手册删掉补省 SOP',
     lambda x: x.__setitem__('handbook',
                             x['handbook'].replace('已有档案补数据', '旧章节')), 'G1'),
    ('上线手册删掉补省二次实测坑',
     lambda x: x.__setitem__('handbook',
                             x['handbook'].replace('copy.deepcopy', 'json 往返')), 'G2'),
    ('文档规则数被改成旧值 9',
     lambda x: x.__setitem__('doc_rule_counts', [9]), 'H1'),
    ('文档规则数声明被删',
     lambda x: x.__setitem__('doc_rule_counts', []), 'H2'),
    # ---- I 维度：证据纪律 7 类注入 ----
    ('删掉统计显著性置信区间',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('置信区间', '误差范围')), 'I1'),
    ('删掉 holdout 对照',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('holdout', '对照组缺省')), 'I2'),
    ('seed 声明被改成随机',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('--seed', '--random')), 'I3'),
    ('CI action 回退到可变 tag',
     lambda x: x.__setitem__('ci_yml', x['ci_yml'].replace(
         'actions/checkout@f548e57e544e1ff5a4c46bf1e1b8685f8e4a348a', 'actions/checkout@v4')), 'I4'),
    ('pip 工具退回浮动版本',
     lambda x: x.__setitem__('ci_yml', x['ci_yml'].replace(
         'ruff==0.17.6', 'ruff').replace('mypy==2.4.1', 'mypy')), 'I4'),
    ('汇总闸门退回 heredoc',
     lambda x: x.__setitem__('ci_yml', x['ci_yml'].replace(
         'run: python scripts/ci-ok.py',
         "run: |\n          python - <<'PY'\n          print('x')\n          PY")), 'I4'),
    ('cli.py 去掉 UTF-8 重配',
     lambda x: x['utf8_scripts'].__setitem__(
         'guard/cli.py', x['utf8_scripts']['guard/cli.py'].replace(
             '_force_utf8_stdout', '_removed')), 'I4'),
    ('删掉对抗测试声明',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('对抗测试', '常规校验')), 'I5'),
    ('删掉实际执行策略声明',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('实际执行的策略', '检测策略')), 'I6'),
    ('删掉数据落点声明',
     lambda x: x.__setitem__('evidence_md', x['evidence_md'].replace('数据落点', '数据处理')), 'I7'),
    ('references 份数写回旧值',
     lambda x: x.__setitem__('skill_md', re.sub(
         r'(references/\s*历史踩坑与上线手册（)\d+(\s*份)', r'\g<1>6\g<2>', x['skill_md'])), 'I8'),
    ('行尾归一化失效',
     lambda x: x.__setitem__('_eol_ok', False), 'I9'),
    # ---- J 维度：版本号自洽 ----
    ('pyproject 版本号没跟上',
     lambda x: x.__setitem__('pyproject_version', '0.0.1'), 'J2'),
    ('guard/__init__ 版本号被删',
     lambda x: x.__setitem__('init_version', None), 'J1'),
    # ★ 盲区回归（2026-12-06）：一处缺失 + 另两处不等，J1 与 J2 必须同时报。
    #   旧判据 all() and ... 会短路 → 只报 J1，pyproject 落后完全不提。
    #   用元组 expect 强制 AND 判定：少报任何一个都算失败。
    ('缺失一处时漂移仍须报出',
     lambda x: (x.__setitem__('init_version', None),
                x.__setitem__('pyproject_version', '2.1.0')), ('J1', 'J2')),
]


def selftest():
    d = collect()
    base = check(d)
    if base:
        print('[FATAL] 基线本身不绿，先修基线：')
        for x in base:
            print('   ', x)
        return 1
    print('基线：全绿（A~J 维度无失败项）')
    print('注入自检：违规必须变红，恢复必须变绿\n')
    bad = 0
    tested = 0
    for name, mutate, expect in INJECTIONS:
        # 平台工程不在本机时，E 维度标 SKIP，不静默略过也不算通过
        if expect == 'E2' and d['platform_sets'] is None:
            print('  - %-26s SKIP（平台工程不在本机，E 维度本轮未测）' % name)
            continue
        tested += 1
        d2 = copy.deepcopy(d)
        mutate(d2)
        f = check(d2)
        # expect 可以是单标签 'J2'，也可以是元组 ('J1', 'J2')。
        # ★ 元组语义 = 全部命中才算通过（AND，不是 OR）。
        #   2026-12-06 实测：J1/J2 曾因 all() 短路互相掩盖，只有 AND 判定
        #   才能证明「两类错各自独立报出」；用 OR 或单标签等于没验证。
        expects = (expect,) if isinstance(expect, str) else tuple(expect)
        missed = [e for e in expects if not any(x.startswith(e) for x in f)]
        hit = not missed
        if not hit:
            bad += 1
            print('  ✗ %-26s 期望 %s 全部变红，未命中 %s，实际 %s'
                  % (name, '/'.join(expects), '/'.join(missed),
                     f if f else '仍全绿（假绿！）'))
        else:
            print('  ✓ %-26s → %s 变红' % (name, '/'.join(expects)))
        # 恢复：原始 d 再跑一次必须全绿（注入只改内存副本）
        if check(d):
            bad += 1
            print('    ✗ 恢复后未变绿')
    print('\n【结论】%d/%d 类注入通过%s'
          % (tested - bad, tested,
             '，全绿' if not bad else '，★ 有假绿'))
    return 1 if bad else 0


def main():
    _force_utf8_stdout()
    ap = argparse.ArgumentParser()
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    d = collect()
    f = check(d)
    if args.json:
        print(json.dumps({
            'ok': not f, 'failures': f,
            'kinds': d['kind_files'],
            'conv_kinds': d['conv_kinds'],
            'reg_entries': d['reg_entries'],
            'doc_reg_counts': d['doc_reg_counts'],
            'ref_files': d['ref_files'],
            'platform': d.get('_platform_note', ''),
        }, ensure_ascii=False, indent=2))
        return 1 if f else 0

    print('=== skill 文档自洽闸门 ===')
    print('  SKILL.md      : %s' % SKILL_MD)
    print('  version       : %s' % d['version'])
    print('  references    : %d 份，主文档链接 %d 条'
          % (len(d['ref_files']), len(d['ref_links'])))
    print('  kinds         : %d 份 %s'
          % (len(d['kind_files']), ', '.join(d['kind_files'])))
    print('  转换器可列出  : %d 个' % len(d['conv_kinds']))
    print('  注册检查项    : %d 处；文档声明 %s'
          % (d['reg_entries'], d['doc_reg_counts'] or '（无）'))
    print('  平台工程      : %s' % d.get('_platform_note', ''))
    print('  平台侧路径引用: %d 个（按文档说明属于平台工程，不在 skill 内校验）'
          % len(d.get('_skipped_platform', [])))
    print('')
    print('【维度】A 结构 / B 引用 / C 档位 / D 注册 / E 平台集合 / '
          'F 上线手册收口 / G 已有档案补数据 / H 规则数绑定 / '
          'I 证据纪律（统计/可复现/CI/测试/安全） / J 版本号自洽')
    if f:
        print('【结论】★ 不通过（%d 项）' % len(f))
        for x in f:
            print('   -', x)
        return 1
    print('【结论】全绿（A~J 共 10 个维度全部通过）')
    print('提示：python scripts/verify-skill-doc.py --selftest 跑注入自检')
    return 0


if __name__ == '__main__':
    sys.exit(main())
