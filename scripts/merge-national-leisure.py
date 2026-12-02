#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""休闲娱乐多来源合并 → 单份 jsonl

为什么要合并：
  主抓（typecode 6 类）213 万条 + 缺口补抓（050600 茶艺馆 / 080305 游戏厅）
  + 关键词补抓（桑拿/木桶浴/茶室等细分）三份数据是**互补**的：
    · 主抓量最大，但缺 050600（茶室漏九成）
    · 缺口补抓补上茶艺馆与游戏厅
    · 关键词补抓捞 typecode 标错的细分
  三份按 POI_ID 去重合并后再分类，才能既全又准。

★ 内存策略（实测：220 万条全量塞 dict 要 3-4 GB，有 OOM 风险）★
  用**两趟流式**：
    第一趟：只读 POI_ID + 完整度分数，记「该 ID 最佳分数来自哪个文件、文件内第几行」
    第二趟：再扫一遍，只把「胜出」的那些行原样写出
  → 常驻内存只有一个 {id: (score, file_idx, line_no)} 字典，
    220 万条约 300 MB，稳。

用法：
    python merge-national-leisure.py \
        --input 主抓.jsonl 缺口.jsonl 关键词.jsonl \
        --output 合并后.jsonl
"""
import argparse
import collections
import io
import json
import os
import sys


def _score(r):
    """完整度分数：电话/地址/坐标越全越好"""
    return ((1 if r.get('tel') else 0)
            + (1 if r.get('address') else 0)
            + (1 if r.get('lng') else 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', nargs='+', required=True, help='一个或多个 jsonl 文件')
    ap.add_argument('--output', required=True)
    ap.add_argument('--filter-typecode', default='',
                    help='只保留含这个 typecode 的行（如 071800 彩票）')
    ap.add_argument('--filter-keyword', default='',
                    help='只保留名字含这些关键词的行（逗号分隔）')
    args = ap.parse_args()

    files = []
    for p in args.input:
        if os.path.exists(p):
            files.append(p)
        else:
            print('[WARN] 跳过不存在的文件: ' + p)
    if not files:
        print('[FATAL] 没有可读的文件')
        return 1

    # ── 第一趟：扫一遍，记最佳归属 ──────────────────────
    best = {}          # id -> (score, file_idx, line_no)
    n_in = 0
    dup = 0
    for fi, path in enumerate(files):
        c = 0
        with io.open(path, encoding='utf-8') as f:
            for ln, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                # ★ 行级过滤（可选）——
                #   合并「主抓 213 万娱乐场所」和「专项抓 44 万彩票」时，
                #   主抓里 154 万条跟彩票毫无关系（台球/棋牌/酒吧…），
                #   全带进来会让下游分类器浪费大量算力做无谓的排除判断。
                #   → 用 --filter-typecode / --filter-keyword 在源头掐掉。
                if args.filter_typecode:
                    if args.filter_typecode not in str(r.get('typecode', '')).split('|'):
                        continue
                if args.filter_keyword:
                    nm0 = r.get('poi_name') or ''
                    if not any(k in nm0 for k in args.filter_keyword.split(',')):
                        continue
                c += 1
                n_in += 1
                pid = (r.get('poi_id') or '').strip()
                if not pid:
                    pid = (r.get('poi_name', '') + '|' + str(r.get('adcode', '')))
                sc = _score(r)
                old = best.get(pid)
                if old is None:
                    best[pid] = (sc, fi, ln)
                else:
                    dup += 1
                    # 分数高者胜；同分取靠前的文件（主抓优先，字段更规范）
                    if sc > old[0]:
                        best[pid] = (sc, fi, ln)
        print('  扫描 %-42s %d 条' % (os.path.basename(path), c))

    # 每个文件里哪些行号是胜出行
    winners = collections.defaultdict(set)
    for pid, (sc, fi, ln) in best.items():
        winners[fi].add(ln)

    print('【去重】读入 %d 条 → 唯一 %d 条（重复 %d）' % (n_in, len(best), dup))

    # ── 第二趟：只写胜出行 ──────────────────────────────
    n_out = 0
    with io.open(args.output, 'w', encoding='utf-8') as out:
        for fi, path in enumerate(files):
            keep = winners.get(fi)
            if not keep:
                continue
            with io.open(path, encoding='utf-8') as f:
                for ln, line in enumerate(f):
                    if ln not in keep:
                        continue
                    out.write(line if line.endswith('\n') else line + '\n')
                    n_out += 1
            del keep

    print('【输出】%d 条 → %s' % (n_out, os.path.abspath(args.output)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
