#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国体彩店 / 福彩店 / 彩票店 / 刮刮乐 → 业态归一化（2026-11-06）

业主要 4 类：
    体彩店 · 福彩店 · 彩票店 · 刮刮乐
输出字段：全称 / 详细地址 / 联系电话 / 省 / 市 / 县 / 业态

★★ 分类策略：排除闸门 → typecode 优先 → 名称规则兜底 ★★
  高德有**一个**专属 typecode（实测确认）：
      071800 → 生活服务;彩票彩券销售点;彩票彩券销售点
  ★ 但 071800 **没有子类**，无法区分体彩/福彩 → 必须靠名称规则细分。
  ★ 「刮刮乐」是**即开型彩票**的销售点，多数没有独立店名，
    挂在「XX便利店/超市/烟酒店」名下 → 只能靠名称里带「刮刮乐」识别。

★ 关键取舍：业主要「所有数据」
  → 命中即留；但要剔除明显不是彩票销售点的：
    彩票发行中心/管理中心（机关，不是销售点）、
    彩票网站/APP（线上）、彩票预测/技巧（网站/自媒体）。
"""
import io
import json
import os
import re
import sys
import collections

# ── typecode → 业态（彩票只有这一个码） ──────────────────────
TYPE_MAP = {
    '071800': '彩票店',
}

# ── 名称规则（按优先级从高到低）──────────────────────────────
NAME_RULES = [
    # ★ 刮刮乐优先 —— 很多便利店/超市名里带「刮刮乐」，
    #   但那些店本身不是彩票店，业主单独要这一类。
    ('刮刮乐', r'刮刮乐|刮刮乐彩票|即开型彩票|即开票|'
              r'刮刮乐兑奖|刮刮乐销售点'),
    # ★ 体彩：先判「体彩」再判「福彩」——
    #   「中国体育彩票(XX店)」名字里同时有「中国」「体育彩票」，不能只查「彩票」
    #   ★ 不写裸「竞彩」——「好球竞彩台球厅」是台球厅不是彩票，
    #     只有「竞彩足球/竞彩篮球/竞彩店」才是彩票玩法。
    ('体彩店', r'体育彩票|体彩|体彩销售点|体彩投注站|'
              r'中国体彩|竞彩足球|竞彩篮球|竞彩店|'
              r'中国体育彩票'),
    # ★ 福彩
    ('福彩店', r'福利彩票|福彩|福彩销售点|福彩投注站|'
              r'中国福彩|双色球|中福在线'),
]

# ── 名称规则（第二档：只认明确的彩票词）────────────────────────
#   ★ 「彩票店」这档要**收紧** ——
#   名字里带「彩」字但不是彩票的很多：
#   「静语潮玩社」「安妮彩吧」「头道天使」「黑8台球俱乐部(时集店)」
#   实测这几个被「彩」字命中判成彩票店 → 要排除。
SECOND_RULES = [
    ('彩票店', r'彩票店|彩票站|彩票超市|彩票销售店|彩票点|彩票销售点|'
              r'彩票代销|销售点|兑奖|彩票厅|彩票室'),
]


# ── 明确排除：命中了但不是彩票销售点 ─────────────────────────
EXCLUDE_PATTERNS = [
    # ★ 名字带「彩」但**不是**彩票的（台球/桌游/潮玩/茶室/彩吧…）
    #   实测踩过：「黑8台球俱乐部(时集店)」「静语潮玩社(金义宝龙店)」
    #   「安妮彩吧」「头道天使(华山环宇城店)」—— 只靠「彩」字或 071800 码命中。
    #   ★ 不能带 `$` 结尾锚 —— 「黑8台球俱乐部(时集店)」后面还有括号，
    #     所以用「关键词 + 任意尾随」的写法。
    (r'(台球|桌球|桌游|潮玩|盲盒|扭蛋|'
     r'茶室|茶楼|茶庄|茶馆|棋牌|麻将|酒吧|清吧|'
     r'彩吧|彩咖|彩妆|彩印|化妆品)', '非彩票彩字类'),
    # ★ 发行中心/管理中心/公证处等**机关**，不是销售点
    (r'(彩票|体彩|福彩)(发行中心|发行管理中心|管理中心|管理站|'
     r'公证处|公证服务中心|资金中心|结算中心|鉴定中心|技术中心|'
     r'培训中心|科研所|研究院|设计院|印刷厂|印刷公司|'
     r'协会|基金会)', '彩票机关单位'),
    # 彩票网站/APP/软件（线上，不是实体店）
    # ★ 只匹配「平台/网站/APP/程序」等真正的线上形态词，
    #   **不能**匹配「网点」——「XX体彩福彩网点」是**实体销售点**的正常叫法！
    #   实测踩过：「北养马福利彩票体育彩票销售网点」被误杀。
    (r'(彩票|体彩|福彩).{0,4}(网站|APP|App|app|软件|小程序|'
     r'平台|系统|程序|助手|预测|走势图|论坛|博客|直播间)', '线上平台'),
    # 彩票相关但不是销售点（培训/讲座/新闻报道）
    # ★ 「新闻里社区店」「新闻路店」是**地名**（北京有「新闻里社区」），
    #   不是「新闻报道」→ 所以只匹配完整说法。
    (r'(彩票|体彩|福彩).{0,6}(培训班|培训讲座|新闻报道|新闻发布|'
     r'专访|新闻视频|开奖直播|百科|资料)', '非销售点'),
]


def _has(name, pat):
    return bool(re.search(pat, name or ''))


def classify(name, typecode, address=''):
    """→ (业态, 是否保留)"""
    nm = (name or '').strip()
    if not nm:
        return '未分类', False

    tcs = [x for x in str(typecode or '').split('|') if x]

    # ── ① 机关单位优先剔除 ──
    #   「北京市体育彩票管理中心」「XX彩票发行中心」「XX福彩公证处」
    #   —— 名字里有「体彩/福彩」，第一档会命中，但它们是**机关**不是销售点。
    #   → 所以机关规则要在第一档**之前**。
    for ex_pat, cat in EXCLUDE_PATTERNS:
        if '机关单位' in cat and _has(nm, ex_pat):
            return cat, False

    # ── ② 第一档：明确的体彩/福彩/刮刮乐 ──
    #   ★ 这一档**不受其它排除规则约束** ——
    #   名字里明写了「体彩/福彩」就是彩票，哪怕同时含「台球/棋牌/茶室」：
    #   「大海乔氏台球俱乐部(八里庄店)福彩体彩店」「中国福利彩票棋牌室」
    #   「胖仔彩咖(体彩+福彩)」—— 这些都是**真彩票销售点**（换了个门头）。
    for t, pat in NAME_RULES:
        if _has(nm, pat):
            return t, True

    # ── ③ 排除闸门（第一档没命中才走这里） ──
    #   071800 里混着大量高德标错的非彩票店：
    #   「黑8台球俱乐部(时集店)」「静语潮玩社」「安妮彩吧」——
    #   名字里没有任何彩票特征，靠 typecode 混进来的 → 剔掉。
    for ex_pat, cat in EXCLUDE_PATTERNS:
        if '机关单位' in cat:
            continue
        if _has(nm, ex_pat):
            return cat, False

    # ── ③ 第二档：明确的彩票店词（收紧版） ──
    for t, pat in SECOND_RULES:
        if _has(nm, pat):
            return t, True

    # ── ④ typecode（071800 彩票彩券销售点） ──
    #   到这一步还没被排除的，认定为彩票销售点。
    for tc in tcs:
        if tc in TYPE_MAP:
            return TYPE_MAP[tc], True

    return '未分类', False


def main():
    if len(sys.argv) < 3:
        print('用法: python classify-national-lottery.py --input poi.jsonl --output classified.jsonl')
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
            r['lottery_type'] = t
            r['is_lottery'] = keep
            fout.write(json.dumps(r, ensure_ascii=False) + '\n')
            if keep:
                types[t] += 1
            else:
                excluded[t] += 1
    fout.close()

    print('【归一化】%d 条（去重 %d）' % (n, dup))
    print('【保留】%d 条' % sum(types.values()))
    for k, v in types.most_common():
        print('   %-12s %d' % (k, v))
    print('【剔除】%d 条' % sum(excluded.values()))
    for k, v in excluded.most_common(8):
        print('   %-14s %d' % (k, v))
    return 0


if __name__ == '__main__':
    sys.exit(main())
