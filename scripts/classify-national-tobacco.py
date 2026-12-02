#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国烟酒店 / 香烟专卖店 / 电子烟店 → 业态归一化（2026-11-06）

业主要 3 类：
    烟酒店 · 香烟专卖店 · 电子烟店
输出字段：全称 / 详细地址 / 联系电话 / 省 / 市 / 县 / 业态

★★ 分类策略：排除闸门 → typecode 优先 → 名称规则兜底 ★★
  高德有**一个**专属 typecode（实测确认）：
      061210 → 购物服务;专卖店;烟酒专卖店
  ★ 但「电子烟」**没有专属码** —— 全国电子烟店基本都被标成
    061210（烟酒专卖店）或 060200（超市）或 060000（兜底），
    只能靠名称规则识别。
  → 所以必须跑**关键词补抓**（电子烟 / vape / 烟酒店 …），
    再用名称规则把电子烟店从烟酒店里分出来。

★ 关键取舍：业主要「所有数据」
  → 命中即留，宁可多留不可漏留；但明显不是烟酒/电子烟的要剔掉
    （如「名酒回收」「烟酒批发」「茶庄」等）。
"""
import io
import json
import os
import re
import sys
import collections

# ── typecode → 业态 ────────────────────────────────────────
TYPE_MAP = {
    '061210': '烟酒店',      # 购物服务;专卖店;烟酒专卖店
}

# ── 名称规则（按优先级从高到低，先具体后泛）──────────────────
#   ★ 电子烟优先于烟酒店 —— 「XX电子烟体验馆」通常也被标 061210，
#     不先判电子烟就会被并进烟酒店。
NAME_RULES = [
    # ★ 电子烟优先于烟酒店 —— 「XX电子烟体验馆」通常也被标 061210，
    #   不先判电子烟就会被并进烟酒店。
    #   ★ 主流品牌名也要认：实测「RELX悦刻专卖店」「悦刻国标电子烟」
    #     名字里未必写「电子烟」三字（有的只写「悦刻」），
    #     但它们确实是电子烟店。
    ('电子烟店', r'电子烟|电子雾化|电子香烟| vape| vape|VAPE|'
                 r'雾化器|烟具店|电子烟体验馆|电子烟专卖|'
                 r'悦刻|RELX|relx|雾芯|思摩尔|'
                 r'电子烟具'),
    ('香烟专卖店', r'烟草专卖|烟草专营|烟草公司|烟草局|'
                   r'香烟专卖|卷烟专卖|卷烟零售|烟叶|'
                   r'中国烟草|烟草店|'
                   r'京烟|沪烟|苏烟|浙烟|粤烟|川烟|'
                   r'烟草连锁|烟草直营|烟草零售'),    ('烟酒店', r'烟酒|烟酒店|烟酒行|烟酒商行|烟酒茶|名烟名酒|'
               r'烟酒副食|烟酒百货|烟酒专卖|烟酒商超|烟酒总汇|'
               r'烟酒城|名烟|名酒|烟酒坊|烟酒业'),
]


# ── 明确排除：命中了但实际不是销售场所 ──────────────────────
EXCLUDE_PATTERNS = [
    # ★ 回收/批发/仓储 —— 不是零售门店
    (r'(回收|批发|仓储|物流|配送中心|仓库|总仓|直销处|供应).{0,6}'
     r'(烟酒|香烟|烟草|名酒|烟)', '批发回收类'),
    # ★ 茶庄/茶馆/咖啡 —— 名字里有「烟」但是茶
    (r'(茶庄|茶馆|茶室|茶楼|茶艺|咖啡|酒庄|酒窖|餐厅|饭店).{0,4}(烟酒|香烟|烟草)', '茶咖类'),
    # 烟酒 + 餐饮混合（火锅店卖烟）—— 保留但归烟酒店（业主要全量）
    # 烟草公司的办公楼/单位（不是门店）
    (r'烟草(公司|局|专卖局)(办公楼|办公楼)?$', '烟草公司办公区'),
    # ★ 名字里的「烟草局家属院/活动中心/老干部活动中心/稽查分队/分公司」
    #   —— 这些是**机关附属场所**，不是零售门店
    (r'(烟草局家属院|烟草局背后|烟草局南|烟草局北|烟草局东|烟草局西|'
     r'烟草局对面|烟草局旁边|烟草局隔壁|'
     r'老干部活动中心|活动中心|稽查分队|稽查大队|'
     r'烟草分公司|分公司老干部)', '烟草机关附属场所'),
]


def _has(name, pat):
    return bool(re.search(pat, name or ''))


def classify(name, typecode, address=''):
    """→ (业态, 是否保留)"""
    nm = (name or '').strip()
    if not nm:
        return '未分类', False

    tcs = [x for x in str(typecode or '').split('|') if x]

    # ★★ 机关关键词出现在**名字或地址**里 → 不是门店
    #   实测踩过两类：
    #   ① 名字里带机关：「天籁之音KTV(开鲁县烟草专卖局南)」
    #      「发源地美容美发(旺苍县烟草专卖局店)」「五贝子发艺(甘肃省烟草专卖局渭源县局…西)」
    #      —— 这些是**在机关旁边/家属院**，本身不是烟酒店。
    #   ② 地址里带机关：「雀家•自助棋牌麻将【烟草局背后】」
    #      —— 名字里根本没烟酒字，是关键词匹配到**地址**才被抓进来的。
    #   → 两者都剔除。
    ad = (address or '').strip()
    if re.search(r'烟草局|烟草专卖局|烟草公司|稽查分队|烟草分公司|烟草零售局', ad):
        return '地址含烟草机关', False
    if re.search(r'烟草局|烟草专卖局|烟草公司', nm) and not re.search(
            r'中国烟草|烟草连锁|烟草直营|烟草零售|烟草专卖店', nm):
        # 名字里带机关但不是「XX烟草连锁店」这类真门店
        if re.search(r'(烟草局|烟草专卖局|烟草公司).{0,4}(南|北|东|西|背后|对面|旁|隔壁|家属院|院内)', nm):
            return '名称含烟草机关方位', False
        if re.search(r'(烟草局|烟草专卖局|烟草公司)(店|所|队|中心|会川卖管理所|管理所)', nm) and not re.search(
                r'中国烟草|连锁|直营', nm):
            return '名称含烟草机关', False
        # ★ 机关名夹在中间的：「五贝子发艺(甘肃省烟草专卖局渭源县局会川卖管理所西)」
        #   → 机关名后面跟的是方位/机构内部描述，且整名不是「XX烟草（连锁|直营|专卖店）」
        if re.search(r'(烟草局|烟草专卖局|烟草公司|管理所|稽查队)[^)）]*[)）]', nm):
            return '名称含烟草机关', False

    # ── ① 名称里的明确表述优先（电子烟没有专属码） ──
    for t, pat in NAME_RULES:
        if _has(nm, pat):
            # 排除闸门
            for ex_pat, cat in EXCLUDE_PATTERNS:
                if _has(nm, ex_pat):
                    return cat, False
            return t, True

    # ── ② typecode（061210 烟酒专卖店） ──
    for tc in tcs:
        if tc in TYPE_MAP:
            return TYPE_MAP[tc], True

    # ── ③ 只被排除规则命中 ──
    for ex_pat, cat in EXCLUDE_PATTERNS:
        if _has(nm, ex_pat):
            return cat, False

    return '未分类', False


def main():
    if len(sys.argv) < 3:
        print('用法: python classify-national-tobacco.py --input poi.jsonl --output classified.jsonl')
        return 1
    inp = outp = None
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == '--input':
            inp = args[i + 1]; i += 2
        elif args[i] == '--output':
            outp = args[i + 1]; i += 2
        else:
            i += 1
    if not inp or not outp:
        print('缺参数'); return 1

    seen = set()
    n = 0
    dup = 0
    types = collections.Counter()
    excluded = collections.Counter()
    fout = io.open(outp, 'w', encoding='utf-8')

    with io.open(inp, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            pid = (r.get('poi_id') or '').strip()
            if not pid:
                pid = (r.get('poi_name', '') + '|' + str(r.get('adcode', '')))
            if pid in seen:
                dup += 1
                continue
            seen.add(pid)
            n += 1
            t, keep = classify(r.get('poi_name'), r.get('typecode'), r.get('address'))
            r['tobacco_type'] = t
            r['is_tobacco'] = keep
            fout.write(json.dumps(r, ensure_ascii=False) + '\n')
            if keep:
                types[t] += 1
            else:
                excluded[t] += 1
    fout.close()

    print('【归一化】%d 条（去重 %d）' % (n, dup))
    print('【保留】%d 条' % sum(types.values()))
    for k, v in types.most_common():
        print('   %-14s %d' % (k, v))
    print('【剔除】%d 条' % sum(excluded.values()))
    for k, v in excluded.most_common(8):
        print('   %-14s %d' % (k, v))
    return 0


if __name__ == '__main__':
    sys.exit(main())
