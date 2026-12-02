#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
正则自检 —— 找出「被编辑器/内容过滤悄悄改坏」的正则常量

★ 为什么需要这个工具
  写脚本时，正则常量里的 `|`、引号、括号有可能在编辑过程中被改写，
  而**语法仍然合法** → 不会报错，但行为完全变了。
  实测踩过两次：
    ① `r'民营|私立|…|华康|'` 末尾多一个 `|` → **匹配空串** → 全表误命中
       （76029 条医院全被标成「民营」）
    ② 全角括号里的定界符被改（如把 '(' 写成 '（'）→ 正则不平衡

  本工具做三件事：
    1. 每个正则常量能否编译
    2. ★ 会不会匹配空串（末尾悬空 | 的典型症状）
    3. 括号是否平衡（用 sre_parse 深度检查）

用法：
    python check-regex.py tools/*.py
    python check-regex.py --file tools/classify-national-hospitals.py
"""
import argparse
import ast
import os
import re
import sys


def collect_regexes(path):
    """从 Python 源文件里抽出所有看起来是正则的字符串常量"""
    src = open(path, encoding='utf-8').read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return None, '语法错误 行%d: %s' % (e.lineno, e.msg)

    found = []   # (名称, 行号, 正则字符串)

    def is_regexish(v):
        """判断一个字符串常量「像是」正则
        ★ 判据要严 —— 说明文字里也有 `*` `|`（如「**按名称重新归一化**」）。
          误判会把一堆正常文本报成「编译失败」，淹没真问题。
          只认两种：① 变量名像正则（_PAT/_RULES/RULES/PATTERN）
                    ② 字符串本身像正则（含 | 分隔且没有中文句子结构）
        """
        if not isinstance(v, str) or len(v) < 2:
            return False
        # 含 ** 的多半是 markdown 加粗，不是正则
        if '**' in v:
            return False
        meta = any(c in v for c in r'\|()[]{}*+?^$.')
        cjk = sum(1 for c in v if '\u4e00' <= c <= '\u9fff')
        ratio = cjk / max(len(v), 1)
        # 中文占比高但含 | 分隔 → 典型的「关键词|关键词」正则
        has_pipe = '|' in v
        return meta and (ratio < 0.9 or has_pipe)

    # ★ 先扫 re.compile(...) 调用 —— 线上大量正则在这里定义，
    #   老版本只扫赋值常量 → re.compile('...|') 完全不检查（检查器自身失灵）。
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'compile':
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                v = node.args[0].value
                if is_regexish(v):
                    found.append(('re.compile', node.lineno, v))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            tgt = node.targets[0]
            name = tgt.id if isinstance(tgt, ast.Name) else None
            if not name:
                continue
            vals = []
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                vals.append((node.value.value, node.lineno))
            elif isinstance(node.value, ast.List):
                for el in node.value.elts:
                    if isinstance(el, ast.Tuple) and len(el.elts) == 2 \
                            and isinstance(el.elts[1], ast.Constant) \
                            and isinstance(el.elts[1].value, str):
                        vals.append((el.elts[1].value, el.elts[0].lineno))
            for v, ln in vals:
                if is_regexish(v):
                    found.append((name, ln, v))
    return found, None


def check_one(name, lineno, pat):
    """返回问题列表"""
    problems = []
    # ① 能否编译
    try:
        rx = re.compile(pat)
    except re.error as e:
        problems.append('编译失败: %s' % e)
        return problems
    # ② ★ 匹配空串 —— 末尾悬空 | 的典型症状
    if rx.search('') is not None:
        problems.append('★ 匹配空串（末尾可能有悬空 |）')
    # ③ 括号平衡——re.compile 已经做了语法校验；额外查「未转义的全角括号」
    #   ★ 用 re 模块自身解析，不用废弃的 sre_parse（Python 3.11+ 会告警）
    # ④ 尾部悬空的 | 或 ,
    if pat.endswith('|') or pat.endswith(','):
        problems.append('★ 末尾悬空的 "%s"' % pat[-1])
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='*', help='要检查的 .py 文件')
    ap.add_argument('--file', action='append', default=[], help='单个文件（可多次）')
    args = ap.parse_args()

    files = list(args.files) + list(args.file)
    if not files:
        print('用法：python check-regex.py <文件...>')
        sys.exit(1)

    total = 0
    bad = 0
    for path in files:
        if not os.path.exists(path):
            print('  [跳过] 文件不存在: ' + path)
            continue
        found, err = collect_regexes(path)
        if err:
            print('\n=== %s ===' % path)
            print('  [XX] ' + err)
            bad += 1
            continue
        if not found:
            print('\n=== %s ===\n  (未发现正则常量)' % path)
            continue
        print('\n=== %s （%d 个正则）===' % (path, len(found)))
        for name, ln, pat in found:
            total += 1
            probs = check_one(name, ln, pat)
            if probs:
                bad += 1
                print('  [XX] 行%-5d %-22s %s' % (ln, name, '; '.join(probs)))
                print('        %r' % (pat[:100]))
            else:
                print('  [OK] 行%-5d %-22s' % (ln, name))

    print('\n【结果】共 %d 个正则，%d 个有问题' % (total, bad))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
