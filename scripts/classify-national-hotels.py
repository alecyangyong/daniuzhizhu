#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国酒店数据 → 住宿业态归一化

高德对住宿的分类**过粗**：
  · 100000 兜底类里塞着民宿、客栈、公寓式酒店、山庄、度假村…
  · 组合码会把**餐饮**（0501xx）、**地产**（1202xx）等带进来
  · 「五星级宾馆」只标了一部分，很多星级酒店落在 100100 兜底里

本脚本按名称重新归类成用户视角的业态：
  五星级酒店 / 四星级酒店 / 三星级酒店 / 经济型连锁酒店 /
  度假酒店 / 商务酒店 / 民宿 / 客栈 / 青年旅舍 / 招待所 /
  旅馆旅店 / 公寓式酒店 / 别墅山庄 / 其他住宿

同时剔除非住宿类（餐饮/地产/景区等）。

用法：
    python classify-national-hotels.py --input nat-hotel/poi.jsonl \
        --output nat-hotel/hotels-classified.jsonl
"""
import argparse
import collections
import json
import re
import sys

# ── 高德 typecode → 兜底类型（名称特征没命中时用）─────────────
AMAP_FALLBACK = {
    '100102': '五星级酒店', '100103': '四星级酒店',
    '100104': '三星级宾馆', '100105': '经济型连锁酒店',
    '100100': '宾馆酒店', '100200': '旅馆招待所',
    '100201': '青年旅舍', '100000': '其他住宿',
}

# ── 非住宿类（组合码带进来的）──────────────────────────────
NON_HOTEL = [
    ('餐饮类（非住宿）',
     r'餐厅|饭店|食府|酒楼|餐饮|小吃|面馆|米线|火锅|烧烤|快餐|'
     r'咖啡|茶楼|茶室|酒吧|食堂|美食|菜馆|酒馆|西餐|料理|'
     r'自助餐|早餐店|夜宵|大排档|烧烤城'),
    ('地产/住宅（非住宿）',
     r'售楼|房产|地产|住宅小区|公寓楼|写字楼|厂房|仓库|商铺|'
     r'门市|店铺|商场|购物中心|超市|便利店'),
    ('景点/场所（非住宿）',
     r'景区|风景区|公园|博物馆|展览馆|体育馆|图书馆|文化馆|'
     r'活动中心|会所|俱乐部|培训中心|疗养院'),
    ('交通/其他服务',
     r'火车站|高铁站|机场|客运站|码头|机场酒店候机|停车场|'
     r'加油站|充电站|售票处|服务中心'),
]

# ── 名称特征分类（按优先级从上到下）─────────────────────────
TYPE_RULES = [
    # ── 明确不是住宿的，先剔 ──
    ('餐饮类（非住宿）',
     r'餐厅|饭店|食府|酒楼|餐饮|小吃|面馆|米线|火锅|烧烤|快餐|'
     r'咖啡|茶楼|茶室|酒吧|食堂|美食|菜馆|酒馆|西餐|料理|'
     r'自助餐|早餐店|夜宵|大排档|烧烤城'),
    ('地产/住宅（非住宿）',
     r'售楼|房产|地产|住宅小区|公寓楼|写字楼|厂房|仓库|商铺|'
     r'门市|店铺|商场|购物中心|超市|便利店'),
    ('景点/场所（非住宿）',
     r'景区|风景区|公园|博物馆|展览馆|体育馆|图书馆|文化馆|'
     r'活动中心|俱乐部|培训中心|疗养院|洗浴中心'),
    ('交通/其他服务',
     r'火车站|高铁站|机场|客运站|码头|停车场|加油站|充电站|售票处'),

    # ── 明确的民宿/客栈/青年旅舍 ──
    ('青年旅舍', r'青年旅舍|青旅|YHA|国际青年旅舍'),
    ('民宿', r'民宿|农家乐|渔家乐|乡村民宿|精品民宿|客栈式|'
            r'度假民宿|主题民宿|'
            # ★ 民宿的变体名（实测 4.5 万条「其他住宿」里大半是这些）：
            #   自如寓、共享驿居、农家院、山居、别院、小栈、营地、花涧里…
            r'农家院|农家园|山居|别院|小栈|营地|露营|花涧|花间|'
            r'云舍|隐居|栖居|民宿style|院子|小院|院落|竹篱|篱笆'),
    ('客栈', r'客栈|古栈道客栈|老客栈'),

    # ── 星级 ──
    ('五星级酒店', r'五星|五星级|5星|奢华酒店|豪华酒店|国际五星'),
    ('四星级酒店', r'四星|4星|高档酒店|商务度假酒店'),
    ('三星级宾馆', r'三星|3星'),

    # ── 连锁/品牌 ──
    ('经济型连锁酒店',
     r'如家|汉庭|7天|七天|速8|锦江之星|格林豪泰|都市118|银座佳驿|'
     r'布丁|桔子|莫泰|美宜家|尚客优|99旅馆|海友|尚客优快捷|'
     r'骏怡|城市便捷|维也纳|丽枫|全季|亚朵|桔子水晶|和颐|'
     r'易佰|派柏·云|悦柏|禧玥|宜必思|格兰云天'),

    # ── 业态 ──
    ('度假酒店', r'度假村|度假酒店|温泉酒店|温泉|海景|山庄度假|康养|'
               r'养生度假|滑雪度假|高尔夫|假日酒店|假曰酒店'),
    ('商务酒店', r'商务酒店|商务大厦|商务宾馆|写字楼酒店|行政酒店'),
    ('公寓式酒店', r'公寓式|公寓酒店|长租公寓|服务公寓|酒店式公寓|'
                 r'loft公寓|公馆|青年社区|人才公寓'),
    ('别墅山庄', r'别墅|山庄|农庄|庄园|度假山庄'),
    ('招待所', r'招待所|政府招待所|职工招待所|部队招待所|接待中心|'
             r'联络处|办事机构|驻京办|驻XX办'),
    ('旅馆旅店', r'旅店|旅馆|旅社|休息旅舍|钟点房|住宿服务|旅舍'),
]

# ── 院区分支（不合并，只标出主体）──────────────────────────
BRANCH_PAT = (r'[(（](院区|分院|分店|旗舰店|总店|店|新店|二店|三分店|'
              r'连��店|加盟店|客房|公寓|楼|座)[)）]')

# ★ 星级关键词（用于给「XX酒店」补星级）
STAR5 = r'五星|五星级|豪华酒店|奢华酒店|国际大酒店'
STAR4 = r'四星|四星级|高档酒店|精品酒店'


def strip_branch(name):
    """剥掉分店/院区后缀 → (主体名, 是否分支)"""
    nm = name or ''
    m = re.search(BRANCH_PAT, nm)
    if m:
        base = (nm[:m.start()] + nm[m.end():]).strip()
        base = re.sub(r'[（(]\s*[)）]', '', base).strip()
        if len(base) >= 3:
            return base, True
    return nm.strip(), False


def classify(name, typecode):
    """→ (业态, 是否非住宿, 非住宿类别)

    ★ 星级判定：**typecode 优先于名称**。
      实测高德的星级标注本身不准 —— 100102（五星级）里混着
      「北京首钢园香格里拉酒店大堂」，100104（三星级）里有「晨光饭店」（是餐馆）。
      但它是**唯一**的星级来源（POI 名字多数不写星级），
      所以：typecode 是星级码 → 直接采信；否则才看名称里的星级词。
    """
    nm = re.sub(r'[（(].*?[)）]', '', name or '').strip()
    tcs = [x for x in str(typecode or '').split('|') if x]

    for t, pat in NON_HOTEL:
        if re.search(pat, nm):
            return (t, True, t)

    # ★ 星级：typecode 优先（高德唯一系统来源），名称作为补充
    for tc in tcs:
        fb = AMAP_FALLBACK.get(tc)
        if fb in ('五星级酒店', '四星级酒店', '三星级宾馆'):
            return (fb, False, '')
    if re.search(STAR5, nm):
        return ('五星级酒店', False, '')
    if re.search(STAR4, nm):
        return ('四星级酒店', False, '')
    if re.search(r'三星|3星', nm):
        return ('三星级宾馆', False, '')

    for t, pat in TYPE_RULES:
        if re.search(pat, nm):
            return (t, False, '')

    # 名称没特征 → typecode 兜底
    # ★ 兜底前再判一次「泛化住宿字样」：
    #   「华庭酒店」「鑫麦穗酒店」「轻奢·曼居」这类没有标准业态词的，
    #   只要带酒店/宾馆/旅舍/客栈/公寓等住宿字样 → 归「宾馆酒店」，
    #   不要落到「其他住宿」（那 9.9 万条里大半是真住宿）。
    if re.search(r'酒店|宾馆|旅舍|旅社|招待所|客栈|公寓|青旅|旅店|山庄|度假村', nm):
        return ('宾馆酒店', False, '')
    tcs = [x for x in str(typecode or '').split('|') if x]
    for tc in tcs:
        fb = AMAP_FALLBACK.get(tc)
        if fb and '非住宿' in fb:
            return (fb, True, fb)
    for tc in tcs:
        fb = AMAP_FALLBACK.get(tc)
        if fb and fb != '其他住宿':
            return (fb, False, '')
    return ('其他住宿', False, '')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True)
    ap.add_argument('--output', required=True)
    args = ap.parse_args()

    rows = []
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    print('【读入】%d 条' % len(rows))
    if not rows:
        print('[FATAL] 无数据')
        sys.exit(1)

    seen = set()
    uniq = []
    dup = 0
    for r in rows:
        pid = r.get('poi_id', '')
        if pid and pid in seen:
            dup += 1
            continue
        if pid:
            seen.add(pid)
        uniq.append(r)
    rows = uniq
    print('【去重】%d 条（去掉 %d 条重复）' % (len(rows), dup))

    types = collections.Counter()
    for r in rows:
        raw = r.get('name', '') or ''
        t, non_hotel, cat = classify(raw, r.get('typecode', ''))
        # ★ 名称里有星级但归到了泛类型 → 补星级
        if not non_hotel and t in ('宾馆酒店', '其他住宿'):
            if re.search(STAR5, raw):
                t = '五星级酒店'
            elif re.search(STAR4, raw):
                t = '四星级酒店'
        subject, is_branch = strip_branch(raw)
        r['hotel_type'] = t
        r['is_non_hotel'] = non_hotel
        r['non_hotel_cat'] = cat
        r['hotel_subject'] = subject
        r['is_branch'] = is_branch
        types[t] += 1

    with open(args.output, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    print('\n【业态分布】')
    for k, v in types.most_common():
        print('   %-26s %d' % (k, v))

    n_hotel = sum(1 for r in rows if not r['is_non_hotel'])
    n_branch = sum(1 for r in rows if r['is_branch'])
    print('\n【汇总】住宿类 %d ｜ 非住宿 %d ｜ 分店/院区 %d'
          % (n_hotel, len(rows) - n_hotel, n_branch))
    print('【输出】%s' % args.output)


if __name__ == '__main__':
    main()
