#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国娱乐场所（KTV / 酒吧 / 棋牌 / 网吧 / 游戏室 …）→ 业态归一化（2026-11-05）

业主要 15 类（10 + 5）：
    ① KTV ② 酒吧 ③ 酒馆 ④ 夜总会 ⑤ 练歌房
    ⑥ 清吧 ⑦ 舞台 ⑧ 会所 ⑨ 俱乐部 ⑩ 舞厅
    ⑪ 棋牌室 ⑫ 麻将馆 ⑬ 桌游 ⑭ 网吧 ⑮ 游戏室
输出字段：全称 / 详细地址 / 联系电话 / 省 / 市 / 县 / 业态

★★ 分类策略：排除闸门 → typecode 优先 → 名称规则兜底 ★★
  高德对其中 7 类有**专属 typecode**（实测确认）：
      080301 夜总会 · 080302 KTV · 080303 迪厅 · 080304 酒吧
      080305 游戏厅 · 080306 棋牌室 · 080308 网吧
  ★ 但「练歌房 / 清吧 / 酒馆 / 舞台 / 会所 / 俱乐部 / 舞厅 /
      麻将馆 / 桌游 / 游戏室」**没有专属码** ——
    它们散落在 080300（娱乐场所兜底）/ 080500（休闲场所）等大类里，
    只能靠名称规则识别。

★ 关键：排除闸门必须放在**最前面**
  实测踩过：排除规则写在业态规则之后 → 「阿尔法棋牌俱乐部」先被俱乐部规则命中，
  排除规则永远轮不到 → 棋牌类俱乐部全部混进来（2.1 万 → 应为 3 千）。
"""
import io
import json
import os
import re
import sys
import collections

# ── typecode → 业态 ────────────────────────────────────────
#   迪厅没有对应项 → 归到「舞厅」（业主口径：迪厅≈舞厅）
#   游戏厅 → 归到「游戏室」（业主口径）
TYPE_MAP = {
    '080301': '夜总会',
    '080302': 'KTV',
    '080303': '舞厅',      # 迪厅 → 舞厅
    '080304': '酒吧',
    '080305': '游戏室',    # 游戏厅 → 游戏室
    '080306': '棋牌室',
    '080308': '网吧',
}

# ── 名称规则（按优先级从高到低，先具体后泛）──────────────────
NAME_RULES = [
    ('KTV', r'KTV|ktv|KTV|量贩|量贩式|'
            r'卡拉OK|卡拉ok|PartyK|派对K|K歌王|歌城|欢唱|欢歌|'
            r'练歌|练歌房|练歌室|练歌台|K歌会所|K歌城'),
    ('夜总会', r'夜总会|夜店|Disco|disco|迪斯科'),
    ('舞厅', r'舞厅|舞池|迪厅|舞吧|'
             r'歌舞厅|舞会|舞蹈俱乐部'),
    # ★ 麻将馆：只认**明确**的麻将馆表述。
    #   实测踩过：「雀友记棋牌台球厅」名字里有「雀友」→ 被判麻将馆，
    #   但它其实是棋牌室（雀友是品牌名）。
    #   → 负向前瞻挡不住（「雀友」前面是「记」不是「棋牌」），
    #     所以在 classify 里做**整名互斥检查**（见下）。
    ('麻将馆', r'麻将馆|麻将室|麻将社|'
               r'麻将俱乐部|全自动麻将|雀神|'
               r'麻将房|麻将包房'),
    ('棋牌室', r'棋牌室|棋牌|麻将店|牌室|棋牌房|棋牌娱乐|'
               r'机麻|掼蛋|棋牌会所|棋牌社|雀园|'
               r'八角|四喜|发财棋牌|棋牌俱乐部'),
    ('桌游', r'桌游|桌游吧|桌游社|board ?game|BOARD ?GAME|'
             r'剧本杀|狼人杀|密室|实景|演绎|推理|'
             r'桌游俱乐部|棋牌桌游|游艺室'),
    ('清吧', r'清吧|清吧式|静吧|Lounge|lounge|'
             r'音乐清吧|餐吧'),
    ('酒馆', r'酒馆|小酒馆|酒肆|酒屋|'
             r'居酒屋|威士忌吧|精酿|啤酒店|酒铺|酒摊'),
    ('酒吧', r'酒吧|吧台|Bar|bar|BAR|酒吧式|'
             r'音乐酒吧|演艺酒吧|轻吧'),
    ('舞台', r'舞台|演艺中心|演剧场|剧场|LiveHouse|livehouse|Live House|'
             r'音乐现场|现场音乐|Live Pub'),
    ('网吧', r'网吧|网咖|电竞馆|电竞|网鱼|网际|网城|电竞酒店|网维|网苑'),
    ('游戏室', r'游戏厅|游戏室|电玩城|电玩|游戏城|动漫城|游乐室|游艺|'
               r'主机游戏|游戏士多|游戏机室|VR体验|vr体验|'
               r'台球厅|桌球|斯诺克|台球俱乐部'),
    ('俱乐部', r'俱乐部|Club|club|CLUB|'
               r'赛车俱乐部|马术俱乐部'),
    ('会所', r'会所|会馆|Club House|clubhouse|'
             r'私人会所|商务会所'),
]


# ── 明确排除：这些词虽然命中了，但实际是别的业态 ────────────────
EXCLUDE_PATTERNS = [
    # 美容美发/护肤/养发类会所 → 属于美容美发业态
    (r'(美容|美发|养发|护肤|理发|形象设计|女子养生|养生|spa|SPA|Spa|'
     r'专业女子|瘦身|减肥|美甲|美睫|祛斑|医美).{0,8}(会所|会馆|俱乐部)', '美容美发类会所'),
    # ★ 桌游规则会把「棋牌俱乐部」误吞 → 棋牌类先排除
    (r'(台球|棋牌|麻将|掼蛋|机麻).{0,6}(俱乐部|会所|会馆)', '棋牌台球类'),
    # 台球/棋牌/桌游/电竞/健身类俱乐部 → 属别的业态
    (r'(电玩|游戏厅|真人cs|真人CS|水弹|赛车|马术|高尔夫|'
     r'健身|游泳|瑜伽|篮球|羽毛球|网球|钓鱼|密室|剧本杀|狼人杀|'
     r'台球|棋牌|麻将|桌游).{0,8}俱乐部', '非娱乐俱乐部'),
    # ★ 英文 Barbershop = 理发店（不是酒吧）
    (r'(?i)barbershop|barber ?shop|理发馆|男士理发|发型工作室', '理发店'),
    # 「吧台球厅」之类
    (r'吧台球|吧台.{0,3}台球', '台球室'),
    # 洗浴里的「酒馆」「酒吧会所」
    (r'(洗浴|浴池|浴场|浴室|温泉|桑拿|汗蒸).{0,6}(酒馆|酒吧|会所|会馆)', '洗浴类'),
    # 度假/足疗/茶楼类会所
    (r'(度假|洗浴|足疗|按摩|养生|茶楼|农家乐|民宿|休闲度假).{0,6}(会所|会馆)', '非娱乐会所'),
    # ★ 麻将机售卖/维修类（卖机器的，不是场所）
    (r'(麻将机|全自动麻将机).{0,6}(专卖|销售|维修|回收|出售|配件|批发)', '麻将机销售'),
    # 麻将机相关的「体验中心」？保留，但纯销售店剔除
    (r'麻将机.{0,4}(厂家|直销|工厂)', '麻将机销售'),
    # ★ 足疗/修脚/采耳类会所（属足疗按摩业态，不是娱乐场所）
    (r'(修脚|足疗|足浴|沐足|采耳|按摩|推拿|肩颈|修脚店).{0,6}(会所|会馆|俱乐部)', '足疗按摩类会所'),
]


def _has(name, pat):
    return bool(re.search(pat, name or ''))


def classify(name, typecode):
    """→ (业态, 是否保留)"""
    nm = (name or '').strip()
    if not nm:
        return '未分类', False

    tcs = [x for x in str(typecode or '').split('|') if x]

    # ★★ 排除闸门先过一遍 ——
    #   否则「MR Barbershop」会被酒吧规则命中、「阿尔法棋牌俱乐部」会被俱乐部规则命中，
    #   排除规则写在后面就永远轮不到。
    for ex_pat, cat in EXCLUDE_PATTERNS:
        if _has(nm, ex_pat):
            return cat, False

    # ── ① typecode 优先（高德标注最准） ──
    for tc in tcs:
        if tc in TYPE_MAP:
            return TYPE_MAP[tc], True

    # ── ② 名称规则兜底（无专属码的那几类靠这个） ──
    for t, pat in NAME_RULES:
        if not _has(nm, pat):
            continue
        # ★★ 整名互斥：名字里同时出现「棋牌/台球」时归棋牌室，不归麻将馆。
        #   实测踩过：「雀友记棋牌台球厅」—— 「雀友」是棋牌品牌，
        #   但名字里也有「棋牌台球」→ 应归棋牌室。
        if t == '麻将馆' and re.search(r'棋牌|台球', nm):
            return '棋牌室', True
        return t, True

    return '未分类', False


def main():
    if len(sys.argv) < 3:
        print('用法: python classify-national-ktv.py --input poi.jsonl --output classified.jsonl')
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
            t, keep = classify(r.get('poi_name'), r.get('typecode'))
            r['ktv_type'] = t
            r['is_ktv'] = keep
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
    return 0


if __name__ == '__main__':
    sys.exit(main())
