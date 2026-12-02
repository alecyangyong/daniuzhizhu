#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国医院数据 → 医疗机构类型归一化

高德对医疗机构的分类**过细且不准**：
  · 090000 兜底类里塞着妇幼保健院、急救中心、采供血站、中医院、民营医院…
  · 组合码会把「药房」「宠物诊所」也带进来（090601 药店、090701 动物医疗）
  · 「门诊部」「卫生室」「卫生站」混在 090300 诊所里

本脚本按名称重新归类成「私人门诊 → 综合医院」的层级：
  综合医院（三级甲等/二级/一级/未定级）
  中医医院
  专科医院（按科目细分）
  妇幼保健院
  卫生院 / 社区卫生服务中心
  诊所 / 门诊部 / 卫生室（私人门诊）
  急救中心 / 采供血站 / 疾控等公卫机构
  药房 / 动物医疗 / 其他（非医疗机构，需剔除）

同时输出：
  · hosp_subject  —— 机构主体名（剥掉「(院区)」「(分院)」等分支）
  · is_public     —— 是否公立（名称带「人民/第X/县/区/市/附属」等特征，供参考）
  · is_branch     —— 是否院区/分支

用法：
    python classify-national-hospitals.py --input nat-hosp/poi.jsonl \
        --output nat-hosp/hospitals-classified.jsonl
"""
import argparse
import collections
import json
import re
import sys

# ── 高德 typecode → 兜底类型（名称特征没命中时用）─────────────
AMAP_FALLBACK = {
    '090100': '综合医院', '090101': '综合医院（三级甲等）',
    '090102': '卫生院/社区卫生服务中心',
    '090200': '专科医院', '090201': '专科医院（整形/美容）',
    '090202': '专科医院（口腔）', '090203': '专科医院（眼科）',
    '090204': '专科医院（耳鼻喉）', '090205': '专科医院（胸科）',
    '090206': '专科医院（骨科）', '090207': '专科医院（肿瘤）',
    '090208': '专科医院（脑科）', '090209': '专科医院（妇幼/生殖）',
    '090210': '专科医院（精神卫生）', '090211': '专科医院（传染病）',
    '090300': '诊所/门诊部/卫生室', '090400': '急救中心',
    '090500': '疾病预防控制机构',
    '090600': '药房/医药销售（非医疗机构）',
    '090700': '动物医疗（非医疗机构）',
    '090000': '其他医疗机构',
}

# ── 名称特征分类（按优先级从上到下）─────────────────────────
TYPE_RULES = [
    # ── 明确不是医疗机构的，先剔 ──
    ('药房/医药销售（非医疗机构）',
     r'药房|大药房|药店|医药商店|医药有限|药材|医药保健用品|药品|器械经营|'
     r'医疗器械|成人用品|自助售货|保健用品|养生堂|国医馆|中医馆|宗正堂|'
     r'明和堂|健身|保健品|'
     # ★ 老字号药房不写「药房」两个字，靠这些专名识别
     r'同仁堂|叮当快药|无限极|太阳神|康复之家|艾公馆|脊柱堂|妙手|'
     r'健康小栈|健康馆|商贸有限|康博|康一生|康之源|大参林|'
     r'老百姓大药房|益丰|一心堂|海王星辰|好药师|健民|济民'),
    ('动物医疗（非医疗机构）',
     r'动物医院|宠物医院|宠物诊所|兽医|动物诊疗|宠物服务|水族'),

    # ── 养生/理疗/助听器等「挂着医疗名号但不是医疗机构」的 ──
    # ── 院内建筑：医技楼/门诊楼/住院楼等，是医院的一部分不是独立机构 ──
    ('院内建筑/科室（非独立机构）',
     r'(医技楼|门诊楼|门诊部楼|住院楼|病房楼|急诊楼|行政楼|后勤楼|'
     r'体检中心楼|医技大楼|科研楼|教学楼|宿舍楼|职工楼|综合楼|'
     r'主楼|门诊急诊楼|感染楼|传染病楼|制剂楼|医技部|检验科|影像科|'
     # ★ 通用：以「楼」结尾、且前面是机构名 → 也是院内建筑
     #   「门头沟区中医医院南楼」「平谷区妇幼保健院办公楼」
     r'[\u4e00-\u9fa5]{2,20}楼)'),

    ('养生理疗/助听器等（非医疗机构）',
     r'助听器|养生馆|养生堂|养发|修脚|足道|推拿馆|按摩馆|经络|理疗|'
     r'正骨按摩|肩颈|健康管理中心|健康生活馆|康复中心|中医康复|理疗中心|'
     r'研究院|医学研究院|中医研究院|鼻炎馆|国医馆|经方|艾灸|足浴|'
     r'美容养发|科技养生|调理中心|汗蒸|水疗|康复工作室|睡眠医学中心|'
     r'脊柱堂|主动健康馆|健康管理中心|推拿|按摩|正骨'),

    # ── 公卫机构 ──
    ('疾病预防控制机构', r'疾病预防控制|疾控中心|疾控中心|卫生防疫|防病站|结核病防治|'
                        r'传染病防治|血吸虫病防治|地方病防治'),
    ('采供血站/中心', r'采供血|献血站|献血点|中心血站|血站'),
    ('急救中心', r'急救中心|急救站|院前急救|120急救|急救分中心'),

    # ── 妇幼 ──
    ('妇幼保健院', r'妇幼保健|妇女儿童医院|妇幼保健所'),

    # ── 中医 ──
    ('中医医院', r'中医医院|中医院|中医学院附属|中西医结合医院|中医门诊'),

    # ── 基层医疗（私人门诊这一层）──
    ('卫生院/社区卫生服务中心',
     r'卫生院|社区卫生服务中心|社区卫生服务站|街道卫生院|乡镇卫生院|'
     r'农场卫生院|林场卫生院|矿区卫生院'),
    ('诊所/门诊部/卫生室',
     r'诊所|门诊部|门诊所|卫生室|卫生站|个体诊所|卫生所|村卫生室|'
     r'医务室|医疗室|中医诊所|口腔诊所|口腔门诊|牙科诊所|镶牙|'
     r'妇女生殖诊所|小儿推拿|助听器验配'),

    # ── 专科医院（按科目细分）──
    ('专科医院（口腔）', r'口腔医院|牙科医院|口腔医院'),
    ('专科医院（眼科）', r'眼科医院|眼耳鼻喉|眼科中心'),
    ('专科医院（整形/美容）', r'整形医院|美容医院|整形美容'),
    ('专科医院（肿瘤）', r'肿瘤医院|肿瘤专科'),
    ('专科医院（骨科）', r'骨科医院|骨伤医院|脊柱医院'),
    ('专科医院（胸科/肺科）', r'胸科医院|肺科医院|结核病医院'),
    ('专科医院（脑科/神经）', r'脑科医院|脑病医院|神经外科'),
    ('专科医院（精神卫生）', r'精神卫生中心|精神病院|精神病医院|脑科'),
    ('专科医院（传染病）', r'传染病医院|传染病院'),
    ('专科医院（妇幼/生殖）', r'妇产医院|妇科医院|生殖医学|不孕不育|女子医院'),
    ('专科医院（心血管）', r'心血管病医院|心脏病医院|阜外'),
    ('专科医院（肿瘤/血液）', r'血液病医院|肿瘤医院'),
    ('专科医院（骨伤/疼痛）', r'疼痛医院|颈肩腰腿痛'),
    ('专科医院（烧伤/整形）', r'烧伤医院|烧伤整形'),
    ('专科医院（核医学/放射）', r'核医学|放射治疗'),
    ('专科医院（职业病）', r'职业病医院|职业病防治'),
    
    # ── 医技/辅助机构 ──
    ('体检中心', r'体检中心|健康体检|体检中心|慈铭|美年大健康|爱康国宾'),
    ('医学检验/影像中心', r'医学检验|影像中心|影像诊断|核磁|pet-ct|petct|'
                          r'超声诊断|病理科'),

    # ── 综合医院（放最后，前面细分优先）──
    ('综合医院（三级甲等）', r'三甲|三级甲等|第[一二三四五六七八九十]+医院|'
                           r'附属医院|人民医院|中心医院|中医院$'),
    ('综合医院', r'医院|卫生院|医疗中心|保健院|医疗中心'),
]

# ── 民营/私立标记 ──
PRIVATE_PAT = r'民营|私立|个体|股份|有限公司|投资人|博爱|仁爱|友好|华康'

# ── 院区分支（不合并，只标出主体）──────────────────────────
BRANCH_PAT = re.compile(r'[(（](院区|分院|门诊部|门诊|分部|院中院|新院|老院|东院|西院|南院|北院|本部|总院|一分院|二分院)[)）]')


# ── 公立特征（参考用，不严谨）──────────────────────────────
PUBLIC_PAT = r'人民|第[一二三四五六七八九十]+医院|附属|县|区|市|省|国家|中医学院|医学院|卫健委|妇幼保健|疾病预防|卫生健康'



def strip_branch(name):
    """剥掉院区分支后缀 → (主体名, 是否分支)"""
    nm = name or ''
    m = re.search(BRANCH_PAT, nm)
    if m:
        base = (nm[:m.start()] + nm[m.end():]).strip()
        base = re.sub(r'[（(]\s*[)）]', '', base).strip()
        if len(base) >= 4:
            return base, True
    return nm.strip(), False


def classify(name, typecode):
    """→ (机构类型, 是否民营, 非医疗标记)"""
    nm = re.sub(r'[（(].*?[)）]', '', name or '').strip()

    for t, pat in TYPE_RULES:
        if re.search(pat, nm):
            # 药房/动物医疗 算非医疗，其余都是医疗
            non_med = '非医疗机构' in t
            return (t, False, non_med)

    # 名称没特征 → 用 typecode 兜底
    # ★ 组合码要**逐段检查**（不是只看第一段）：
    #   '090601|090100' = 「既是药房又是综合医院」，
    #   只看第一段会当成药房漏判，但只看任一段又会误判。
    #   规则：**只要有任一段是非医疗机构，就判非医疗**（药房里挂的号不是医院）。
    tcs = [x for x in str(typecode or '').split('|') if x]
    # 先按名称特征找到「最具体的类型」，再看是否有非医疗段
    for tc in tcs:
        fb = AMAP_FALLBACK.get(tc)
        if fb and '非医疗机构' in fb:
            return (fb, False, True)
    # 没有非医疗段 → 取第一个有明确含义的
    for tc in tcs:
        fb = AMAP_FALLBACK.get(tc)
        if fb and fb != '其他医疗机构':
            if fb == '诊所/门诊部':
                fb = '诊所/门诊部/卫生室'
            return (fb, False, False)
    t = AMAP_FALLBACK.get(tcs[0] if tcs else '', '其他医疗机构')
    if t == '诊所/门诊部':
        t = '诊所/门诊部/卫生室'
    non_med = '非医疗机构' in t
    return (t, False, non_med)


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

    # 去重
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
        t, private, non_med = classify(r.get('name', ''), r.get('typecode', ''))
        # ★ 民营判断：名称特征 或 高德 type 里含民营标记
        raw = r.get('name', '') or ''
        private = bool(re.search(PRIVATE_PAT, raw)) or private
        subject, is_branch = strip_branch(raw)
        r['hosp_type'] = t
        r['is_private'] = private
        r['is_non_medical'] = non_med
        r['hosp_subject'] = subject
        r['is_branch'] = is_branch
        r['is_public_guess'] = bool(re.search(PUBLIC_PAT, raw))
        types[t] += 1

    with open(args.output, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    print('\n【机构类型分布】')
    for k, v in types.most_common():
        print('   %-34s %d' % (k, v))

    n_med = sum(1 for r in rows if not r['is_non_medical'])
    n_priv = sum(1 for r in rows if r['is_private'])
    n_branch = sum(1 for r in rows if r['is_branch'])
    print('\n【汇总】医疗机构 %d ｜ 非医疗 %d ｜ 民营标记 %d ｜ 院区分支 %d'
          % (n_med, n_med and len(rows) - n_med or 0, n_priv, n_branch))
    print('【输出】%s' % args.output)


if __name__ == '__main__':
    main()
