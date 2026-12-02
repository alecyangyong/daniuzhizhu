#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修复抓取数据里的 U+FFFD 乱码行（抓取器跨块解码 bug 的产物）

★ 现象：抓取器写 jsonl 时按字节切块，块边界落在多字节字符中间
  → 该字符变成 U+FFFD（乱码）。比例约 0.1-0.35%。
  实测：「生活服务;美容美发店」→「���活服务;美容美发店」。

★ 修复原理：**同一个 POI_ID 通常有多条记录**（不同查询方式/不同页），
  其中大部分是正常的。→ 用同 POI_ID 的正常记录补全坏字段。
  补不了的（该 POI_ID 只有一条且坏了）→ 该字段留空，不猜。

用法：
    python fix-mojibake.py --input poi.jsonl --output fixed.jsonl
"""
import argparse
import collections
import io
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True)
    ap.add_argument('--output', required=True)
    args = ap.parse_args()

    BAD = '\ufffd'

    # ── 第一趟：收集每个 POI_ID 的正常字段值 ──
    #   只存「该字段至少有一个正常值」的样本，节省内存
    good = {}          # poi_id → {field: value}
    n = 0
    with io.open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            n += 1
            pid = (r.get('poi_id') or '').strip()
            if not pid:
                continue
            g = good.get(pid)
            if g is None:
                g = good[pid] = {}
            for k, v in r.items():
                if isinstance(v, str) and BAD not in v and v and k not in g:
                    g[k] = v

    # ── 第二趟：修好并写出 ──
    fixed_rows = 0
    unfixable = 0
    fields_fixed = collections.Counter()
    out_n = 0
    with io.open(args.input, encoding='utf-8') as f, \
            io.open(args.output, 'w', encoding='utf-8') as out:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            out_n += 1
            pid = (r.get('poi_id') or '').strip()
            g = good.get(pid) or {}
            changed = False
            for k, v in list(r.items()):
                if not isinstance(v, str) or BAD not in v:
                    continue
                gv = g.get(k)
                if gv and BAD not in gv:
                    r[k] = gv
                    changed = True
                    fields_fixed[k] += 1
                else:
                    # ★ 补不了 → 该字段留空，不猜内容
                    r[k] = ''
                    changed = True
                    fields_fixed[k + '(留空)'] += 1
                    unfixable += 1
            if changed:
                fixed_rows += 1
            out.write(json.dumps(r, ensure_ascii=False) + '\n')

    print('【修乱码】读入 %d 行 → 写出 %d 行' % (n, out_n))
    print('  修复行数: %d' % fixed_rows)
    print('  按字段: %s' % dict(fields_fixed.most_common(10)))
    if unfixable:
        print('  ⚠ 无同 ID 正常样本可参照、只能留空的字段数: %d' % unfixable)


if __name__ == '__main__':
    main()
