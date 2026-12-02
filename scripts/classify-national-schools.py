#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国学校数据 → 学段归一化

高德的 typecode 分类**不准**，实测：
  · 「中学」(141202) 里混着小学和职业技术学校
  · 「高等院校」(141201) 里混着院系、校区、招生办
  · 技工学校、中等专业学校、职业高中 全部归在「职业技术学校」(141206)
  · 特殊教育学校散落在 141200 / 141202 / 141206

所以必须**按名称二次归一化**，输出统一的学段：
  幼儿园 / 小学 / 初中 / 高中 / 完全中学 / 中职中专技校 / 大专 / 本科院校 /
  特殊学校 / 成人教育 / 附属机构 / 其他

同时输出：
  · school_subject —— 学校主体名（剥掉院系/校区后缀），同名多校区不合并
  · is_private    —— 是否民办
  · is_dept       —— 是否院系/职能部门

用法：
    python classify-national-schools.py --input nat-schools/poi.jsonl \
        --output nat-schools/schools-classified.jsonl
"""
import argparse
import collections
import json
import re
import sys

# ── 学段判定顺序（先匹配到的先赢）────────────────────────────
TIER_RULES = [
    # 特殊教育优先 —— 名称特征最明确
    ('特殊学校', r'特殊教育|特教学校|培智学校|聋哑|盲校|哑校|盲人学校|听障|智障'),
    # 幼儿园
    ('幼儿园', r'幼儿园|幼教|托儿所|学前班|幼儿保育'),
    # 小学
    ('小学', r'小学|小学校|小学部'),
    # 初中
    ('初中', r'初级中学|初中|初中部|九年一贯'),
    # 高中
    ('高中', r'高级中学|高中|高中部|普通中学|完全中学'),
    # 中职 / 中专 / 技校
    ('中职中专技校',
     r'中等职业|职业技术学校|中等专业学校|中专|技工学校|技校|技工所|'
     r'职业高中|职高|职业中专|农业学校|卫生学校|畜牧兽医学校|'
     r'旅游职业|财经职业|商务职业|工业职业|商贸职业|经贸职业|'
     r'艺术职业|体育职业|交通职业|建设职业|农业职业|邮电职业|'
     r'民族职业|燃气学校|电力学校|铁路学校|航空学校|'
     r'幼儿师范高等专科|综合高中|职业中专|乡镇职业'),
    # 大专（专科层次）
    ('大专', r'大学专科|高等专科|大专|专科学校|职业技术学院|职业学院|'
           r'高等专科学校|技术学院|技师学院'),
    # 本科院校
    ('本科院校', r'大学|学院|本科'),
]

# 高德 typecode → 学段（名称特征没命中时的兜底）
AMAP_FALLBACK = {
    '141201': '本科院校',
    '141202': '中学',
    '141203': '小学',
    '141204': '幼儿园',
    '141205': '成人教育',
    '141206': '中职中专技校',
    '141207': '非学校实体（校舍/建筑等）',
    '141200': '其他',
}

# 附属机构 / 职能部门（不是独立学校）
NON_SCHOOL = [
    ('招生就业', r'招生|就业|就业处|招生办|招生就业处|就业指导'),
    ('培训/函授', r'函授|培训部|培训中心|进修|继续教育|成人教育学院'),
    ('科研院所', r'研究院|研究所|实验中心|重点实验室'),
    ('校区/分园', r'校区|分园|分校|新校区|教学点|校区办'),
    ('农场基地', r'农场|基地|实训基地|实习基地|产业园'),
    ('幼儿园分园', r'分园'),
]

# ★★ 非学校实体：教学楼、宿舍、厂房、教室等建筑物 —— 不是一所学校 ★★
#   「北京市高井中学教工宿舍」「中共天津市委党校13号楼」
#   → 这些是学校/机构的**附属建筑**，混进名录会严重虚高。
NON_SCHOOL_BUILDING = [
    ('校舍建筑',
     r'教学楼|宿舍|公寓|教工宿舍|学生公寓|实验楼|综合楼|办公楼|行政楼|'
     r'实训楼|博艺楼|礼堂|体育馆(?!.*学校)|食堂|餐厅|浴室|卫生间|'
     r'门卫室|车库|厂房|仓库|\d+号楼|\d+栋|楼$|馆$|中心楼|报告厅|阶梯教室'),
    ('党校/干部学院', r'党校|干部学院|行政学院|社会主义学院'),
    ('非教育场所',
     r'画室|书院|展示中心|记忆中心|图文设计|法律服务平台|'
     r'活动中心|培训中心(?!.*学校)|服务中心'),
]


# 序号中学 = 高中（「一中」「二中」「红叶二中」），其余「XX中学」= 完全中学
NUMBERED_SENIOR = r'(^|[^第])[一二三四五六七八九十]中($|学|实验|附中|代数|职业|艺术|外语)'

# 院系后缀（学校内部的学院/系/中心/研究院）
DEPT_TAIL_WORDS = ['系', '部', '中心', '教学部', '教研部', '实验部', '实训部',
                    '科研部', '就业部', '招生部', '研究生院', '成人教育学院']
# 这些词剥掉就错了 —— 它们是校名的一部分
DEPT_KEEP = ['园', '校区', '分校', '学院', '大学', '学校', '中心小学', '完中']


def strip_dept(name):
    """剥掉院系后缀 → (学校主体名, 是否剥离成功)

    ★ 独立学院不能剥 ——「昆明理工大学城市学院」本身是独立法人。
      ★ 剥「学院」时以**最靠前的**「大学/学院」为校名分界，
        否则「西南林业大学林学院」会剥成「西南林业大学林」。
    """
    nm = re.sub(r'[（(].*?[)）]', '', name or '').strip()

    # ── 情形 A：含「大学」的，剥「大学」之后的院系名 ──
    mi = None
    for kw in ('大学', '学院'):
        i = nm.find(kw)
        if i >= 0 and (mi is None or i < mi[0]):
            mi = (i, kw)
    if mi:
        i, kw = mi
        head = nm[:i + len(kw)]
        tail = nm[i + len(kw):]
        if tail and re.search(r'(学院|系|部|中心|园|分校|校区|教学部|实验部|'
                              r'实训部|科研部|研究所|研究院)', tail):
            # 「城市学院」这类：head 是「昆明理工大学城市」，tail 是「学院」
            # → 独立学院，不剥
            if tail == '学院' and re.search(
                    r'(城市|工商|经济|科技|师范|医学|民族|艺术|财经|商务|经贸)', head):
                return nm, False
            if len(head) >= 4:
                return head, True

    # ── 情形 B：末尾的独立院系词 ──
    for w in DEPT_TAIL_WORDS:
        if not nm.endswith(w):
            continue
        base = nm[:len(nm) - len(w)]
        if len(base) < 4:
            continue
        if not re.search(r'(校|学|院|大学|中等|职业技术|师范)', base):
            continue
        if w in DEPT_KEEP and w != '学院':
            continue
        if re.search(r'(市|县|区|州)$', base):
            continue
        return base, True
    return nm, False


def school_subject(name):
    """学校主体名 —— 去掉校区/分园等分支后缀

    ★ **不合并记录** —— 各校区地址/电话不同，合并会丢信息。
      只标出主体，用户按主体筛选即可看到一所学校的所有校区。
    ★ 「园」不能无条件剥 ——「七彩幼儿园」→「七彩幼儿」是错的。
    """
    x = re.sub(r'[（(].*?[)）]', '', name or '').strip()
    # 先剥括号里的说明，再剥末尾后缀
    x = re.sub(r'(校区|分校|分园)$', '', x)
    x = re.sub(r'(一部|二部|三部)$', '', x)
    return x.strip()


def classify(name, typecode, amap_type):
    """→ (学段, 是否民办, 是否附属机构, 非学校类别)"""
    nm = re.sub(r'[（(].*?[)）]', '', name or '').strip()

    # ① 附属机构 / 职能部门
    for cat, pat in NON_SCHOOL:
        if re.search(pat, nm):
            return ('附属机构/职能部门', False, True, cat)

    # ①' ★ 校舍建筑 / 党校等非学校实体
    #    「XX中学教学楼」是一栋楼，不是一所学校 —— 必须剔出名录主体。
    for cat, pat in NON_SCHOOL_BUILDING:
        if re.search(pat, nm):
            return ('非学校实体（校舍/建筑等）', False, True, cat)

    # ①'' ★ 彻底不像学校的（高德 141200 兜底类里混了大量噪音）
    #     「中共XX市委党校」「三年七班」「红黄蓝亲子园」「读书郎AI学习机」
    #     「学而思」「一本自习」「梧桐花香儿童成长中心」—— 培训机构不是学历学校
    if re.search(r'^(中共|中国共产党)|党校|亲子园|亲子|读书郎|学习机|'
                 r'三年七班|托管|托班|早教中心|'
                 r'学而思|新东方|学大教育|一对一|自习室|自习(?!习室)|'
                 r'教育咨询|教育中心|成长中心|儿童成长|教育(?!学院|大学|学校|系)',
                 nm):
        return ('非学校实体（校舍/建筑等）', False, True, '非教育实体')

    # ①''' ★ 高德 141207「学校内部设施」—— 门卫室、C座、警务室等
    if str(typecode or '').split('|')[0] == '141207':
        return ('非学校实体（校舍/建筑等）', False, True, '学校内部设施')

    # ② 名称特征定学段
    tier = None
    for t, pat in TIER_RULES:
        if re.search(pat, nm):
            tier = t
            break

    # ★ 「职业/技术/高等专科」→ 专科层次，不是本科
    if tier == '本科院校':
        if re.search(r'高等专科|专科', nm):
            tier = '大专'
        elif re.search(r'职业学院|职业技术学院|职业专科', nm):
            tier = '大专'
        elif re.search(r'大学', nm):
            tier = '本科院校'
        else:
            tier = '本科院校'

    # ③ 高德原始分类兜底
    if tier is None:
        tier = AMAP_FALLBACK.get(str(typecode or ''), '其他')

    # ③' ★ 高德「学校」(141200) 兜底类里其实大量是**真学校**，
    #     只是名字不带标准学段词（民办学校、特色学校、外国语学校、附中等）。
    #     用「名字里含学校类关键词」判定是否是真学校：
    if tier == '其他' or tier == '中学':
        if re.search(r'学校|书院|学堂', nm):
            # 含「中学」但没匹配到初中/高中 → 完中
            if '中学' in nm:
                tier = '完全中学（初中+高中）'
            elif re.search(r'职业|技术|技工|中专', nm):
                tier = '中职中专技校'
            elif re.search(r'小学', nm):
                tier = '小学'
            elif re.search(r'幼儿园', nm):
                tier = '幼儿园'
            elif re.search(r'大学|学院', nm):
                tier = '本科院校'
            else:
                # 民办/特色学校（益诚学校、坨里学校、正泽学校…）
                tier = '其他民办/特色学校'

    # ④ 「中学」再细分
    if tier == '中学':
        if re.search(r'初级中学|初中|初中部|九年一贯', nm):
            tier = '初中'
        elif re.search(NUMBERED_SENIOR, nm):
            tier = '高中'
        elif re.search(r'高级中学|高中|高中部|普通中学|完全中学', nm):
            tier = '高中'
        else:
            tier = '完全中学（初中+高中）'

    # ⑤ 民办标记
    private = bool(re.search(r'民办|私立|实验学校|外国语学校(?!实验)', nm)) \
        or '民办' in (name or '')

    return (tier, private, False, '')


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

    # 去重（按 POI_ID）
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

    tiers = collections.Counter()
    for r in rows:
        tier, private, is_dept, cat = classify(r.get('name', ''),
                                               r.get('typecode', ''),
                                               r.get('type', ''))
        subject, stripped = strip_dept(r.get('name', ''))
        r['tier'] = tier
        r['is_private'] = private
        r['is_dept'] = is_dept
        r['non_school_cat'] = cat
        r['subject_name'] = subject
        r['is_stripped'] = stripped
        r['school_subject'] = school_subject(r.get('name', ''))
        tiers[tier] += 1

    with open(args.output, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    print('\n【学段分布】')
    for k, v in tiers.most_common():
        print('   %-22s %d' % (k, v))
    print('\n【附属机构类别】')
    c = collections.Counter(r['non_school_cat'] for r in rows if r['non_school_cat'])
    for k, v in c.most_common():
        print('   %-22s %d' % (k, v))
    print('\n【输出】%s' % args.output)


if __name__ == '__main__':
    main()
