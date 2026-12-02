# -*- coding: utf-8 -*-
"""全国休闲娱乐场所 POI → 业态归一化（2026-11-05，v2 精修版）

业主要 15 类：养生馆 修脚店 茶室 棋牌室 台球室 木桶浴 足疗店 按摩店
              游戏厅 网吧 桑拿 汗蒸 推拿店 美容 美发

★★ v2 修的三处硬伤（都是实测数据打出来的）★★
  ① **桑拿/汗蒸/木桶浴被洗浴排除规则误杀**
     「北京舒适家园汗蒸洗浴」「大众桑拿洗浴」「盛世汤泉汗蒸时代」
     → 旧规则先判「洗浴」直接剔除，业主点名要的桑拿/汗蒸被误杀 309 条（实测）
     → 修法：**排除规则只在名字里没有目标业态词时才生效**（先判业态再判排除）

  ② **茶艺馆是独立 typecode `050600`（餐饮服务大类下），主抓漏了整个大类**
     主抓只查了 071100/071400/080300/080113/080501/080500
     → 茶室全国只拿到 523 条，实际成都锦江区一个区就有 600+ 家茶艺馆
     → 修法：WHOLE_TYPES 加 050600

  ③ **名字含茶字却全被判成棋牌室**（实测 5481 条）
     「茗和弈茶楼棋牌室」「携客赢棋牌茶室」「棋遇茶楼」
     → 名字同时含茶和棋牌，棋牌规则排在茶室规则前面 → 全归了棋牌室
     → 修法：茶室规则提到棋牌规则**之前**（茶楼茶馆茶室茶艺都归茶室）

  另外 071400 未分类里有 4.3 万条本该要的：
     「蕲艾·艾灸馆」「古法艾灸馆」「东方之昕肩颈放松」「富侨」「盲人于先生」
     「易足堂」「柔足小舍」「足悦天下」「匠心足技」→ 艾灸/肩颈/富侨/盲人/足字号
     → 补进养生馆/按摩店/足疗店的规则里
"""
import io
import json
import os
import re
import sys
import collections

# ── 整类保留的 typecode（业主点名要的业态，高德分类明确） ─────
#   这些整类都要，不按名字筛
WHOLE_TYPES = {
    '071100': '美容/美发',       # 生活服务;美容美发店（大量名字不含"美容美发"）
    '050600': '茶室',             # 餐饮服务;茶艺馆 —— ★v2 新增（主抓漏掉整个大类）
    '080113': '台球室',           # 体育休闲;运动场馆;台球厅
    '080305': '游戏厅',           # 体育休闲;娱乐场所;游戏厅 —— ★v2 新增（原先混在 080300 里）
    '080306': '棋牌室',           # 体育休闲;娱乐场所;棋牌室
    '080308': '网吧',             # 体育休闲;娱乐场所;网吧
}

# ── 按名字判定的业态规则（顺序敏感：先具体后泛） ──────────
#   ★v2 调整：茶室提到棋牌/台球之前；新增艾灸/肩颈/富侨/盲人/足字号
NAME_RULES = [
    ('木桶浴',      r'木桶浴|木桶池|木桶'),
    ('汗蒸',        r'汗蒸|汗蒸房|汗蒸馆|熏蒸|茶熏|瑶浴|韩蒸|采耳'),
    ('桑拿',        r'桑拿'),
    ('游戏厅',      r'游戏厅|电玩城|电玩|游戏城|动漫城|游乐室|游艺|'
                   r'主机游戏|游戏士多|游戏机室|VR体验|vr体验'),
    ('茶室',        r'茶室|茶楼|茶坊|茶艺|茶馆|茶社|茶空间|茶舍|茶庄|茶轩|'
                   r'茶吧|茶府|茶座|品茶|茗茶|茶会'),
    ('修脚店',      r'修脚|足疗修脚|灰指甲|鸡眼|老茧|甲沟炎'),
    ('养生馆',      r'养生馆|养生会馆|养生会所|养生堂|养生中心|养生|'
                   r'汗蒸养生|艾灸养生|足浴养生|养生SPA|养生spa|'
                   r'SPA(?!CE)|spa(?!ce)|Spa(?!ce)|'   # ★排除 GAME SPACE（游戏厅）
                   r'疗愈|疗养|'
                   r'艾灸|艾草|艾道|国医|御医| wellness|理疗养生|'
                   r'富侨|良子|喜来健|康姿百德|康泰|康乐富足|'
                   r'放松|舒压|身养|养身|颐养|静养|康养|养心|'
                   r'国雅堂|磐康|沐心|健乐苑'),
    ('足疗店',      r'足疗|足浴|沐足|足道|洗脚|足艺|足尚|足享|足缘|'
                   r'足之韵|足印|足下|足生|足+|足加|足行'),
    ('推拿店',      r'推拿|小儿推拿|中医推拿|正骨推拿'),
    ('按摩店',      r'按摩|正骨|盲人按摩|盲人|足底按摩|经络|理疗|'
                   r'肩颈|颈肩|腰背|腰颈|颈椎|松骨|正脊|脊骨|按摩院|按摩会所|'
                   r'筋骨堂|筋骨|关节|椎间盘|腰腿|刮痧|拔罐'),
    ('美容/美发',    r'美容|美发|美甲|美睫|脱毛|护肤|造型|理发|发型|发艺|'
                   r'Hair|hair|SPA|spa|Spa|丽人|女人馆|男士理容|纹绣|'
                   r'美容养生|皮肤管理|半永久|化妆|'
                   r'造梦者|造型师|发廊|发舍|发屋|发轩|沙龙'),
    ('台球室',      r'台球|桌球|斯诺克'),
    ('棋牌室',      r'棋牌|麻将|牌室|棋牌娱乐|机麻|掼蛋|雀神|'
                   r'棋牌茶室|茶楼棋牌|棋遇'),
    ('网吧',        r'网吧|网咖|电竞馆|电竞|网鱼|网际|网城|电竞酒店|网维|网苑'),
]

# ── 明确排除（业主本轮没要的，或同属那些泛类） ────────────
#   ★v2 关键改动：排除规则**必须在所有目标业态词都没命中之后**才生效，
#     否则「大众桑拿洗浴」「汗蒸洗浴中心」会被误杀（实测 309 条）
#   ① 洗浴/温泉：071400 里这些是「洗澡」不是「足疗按摩」—— 混在一起会虚高
#   ② KTV / 酒吧 / 迪厅 / 夜总会：业主**本轮没要**（第一轮要过，本轮清单里没有）
EXCLUDE_NAMES = [
    ('KTV/酒吧/迪厅（本轮未要求）',
     r'KTV|量贩|酒吧|清吧|酒馆|迪厅|迪斯科|夜总会|俱乐部|舞厅|练歌房|舞台|'
     r'LiveHouse|livehouse|演艺|酒肆|夜店'),
    ('洗浴/温泉（非足疗按摩）',
     r'^(温泉|洗浴|浴池|浴场|浴都|浴园|洗浴中心|温泉浴场|温泉酒店|'
     r'海泉湾|汤泉|御汤|大众洗浴|大众浴池|社区浴室|浴室|'
     r'清水湾|水立方|水疗中心|浴园|温泉馆|洗浴馆)(馆|城|会|所|店|中心|府|园|$)|'
     r'洗浴中心|温泉浴场|大众洗浴|大众浴池|社区浴室|浴室|汤泉|浴都|浴园|'
     r'洗浴城|水疗会所'),
]


def _has_target_word(nm):
    """名字里是否命中任一目标业态词（用于给排除规则让路）"""
    for _t, pat in NAME_RULES:
        if re.search(pat, nm):
            return True
    return False


def classify(name, typecode, poi_type):
    """→ (业态, 是否保留)"""
    raw = (name or '').strip()
    # ★ 两个名字都要用：
    #   nm_core —— 剥掉括号（分支名）的名字，用于判「主体是什么」
    #   nm_full —— 原名，**括号里的服务项目也要看**
    #   实测踩过：「尚云轩会馆(足浴.按摩.采耳.木桶浴)」剥掉括号后
    #   只剩「尚云轩会馆」→ 全部业态词丢失 → 被判成未分类
    #   同理「紫艺康(紫阳修脚)」「家和堂健康管理(小儿推拿)」
    nm_core = re.sub(r'[（(].*?[)）]', '', raw).strip()
    nm_full = raw

    # 组合 typecode 逐段看
    tcs = [x for x in str(typecode or '').split('|') if x]

    # ① 整类保留（业主点名 + 高德分类明确，整类都要，不按名字筛）
    for tc in tcs:
        if tc in WHOLE_TYPES:
            return WHOLE_TYPES[tc], True

    # ② 名称规则 —— ★v2 放在排除规则**之前**
    #    （先认业态，再谈排除；否则「大众桑拿洗浴」这类会被误杀）
    #    先看剥括号的核心名，再看全名（括号里可能有业态词）
    for t, pat in NAME_RULES:
        if re.search(pat, nm_core):
            return t, True
    for t, pat in NAME_RULES:
        if re.search(pat, nm_full):
            return t, True

    # ③ 明确排除（名称里没有目标业态词才轮到排除）
    for cat, pat in EXCLUDE_NAMES:
        if re.search(pat, nm_core):
            return cat, False

    # ④ 名称里带泛化词但判不出具体业态（如「XX休闲会所」）→ 归「其他休闲娱乐」
    if re.search(r'休闲会所|俱乐部|娱乐城|会所|俱乐部', nm_core):
        return '其他休闲娱乐', True

    return '未分类', False


def main():
    if len(sys.argv) < 3:
        print('用法: python classify-national-leisure.py --input poi.jsonl --output classified.jsonl')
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

    n = 0
    seen = set()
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
            pid = r.get('poi_id') or ''
            key = pid if pid else (r.get('poi_name', '') + '|' + r.get('adcode', ''))
            if key in seen:
                dup += 1
                continue
            seen.add(key)
            n += 1
            t, keep = classify(r.get('poi_name'), r.get('typecode'), r.get('poi_type'))
            r['leisure_type'] = t
            r['is_leisure'] = keep
            r['subject'] = re.sub(r'[（(].*?[)）]', '', r.get('poi_name') or '').strip()
            fout.write(json.dumps(r, ensure_ascii=False) + '\n')
            if keep:
                types[t] += 1
            else:
                excluded[t] += 1
    fout.close()

    print('【归一化】%d 条（去重 %d）' % (n, dup))
    print('【保留】%d 条' % sum(types.values()))
    for k, v in types.most_common():
        print('   %-26s %d' % (k, v))
    print('【剔除】%d 条' % sum(excluded.values()))
    for k, v in excluded.most_common(8):
        print('   %-26s %d' % (k, v))
    return 0


if __name__ == '__main__':
    sys.exit(main())
