#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国学校数据 → Excel（按省 / 市 / 县三级）

产出：
  Sheet「总表」        —— 全部记录，省/市/县三级 + 学段 + 全称 + 地址 + 电话
  Sheet「省-XXX」       —— 每个省一个（省内的市汇总）
  Sheet「市-XXX-YYY」   —— 每个市一个
  Sheet「县-XXX-YYY-ZZZ」—— 每个县一个（数量大时按需开 --county-sheets）
  Sheet「统计」         —— 分省/分市/分学段的汇总
  Sheet「说明」         —— 来源、字段口径、合规提示

用法：
    python build-national-schools-excel.py --input nat-schools/schools-classified.jsonl \
        --out 效果图/全国学校名录.xlsx
"""
import argparse
import collections
import json
import os
import sys
from datetime import datetime

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    print('[FATAL] 缺 openpyxl：pip install openpyxl')
    sys.exit(1)

THIN = Side(style='thin', color='D9D9D9')
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HDR_FILL = PatternFill('solid', fgColor='1F4E79')
HDR_FONT = Font(color='FFFFFF', bold=True, size=10)
ALT_FILL = PatternFill('solid', fgColor='F2F7FB')

TIER_ORDER = [
    '幼儿园', '小学', '初中', '高中', '完全中学（初中+高中）',
    '中职中专技校', '大专', '本科院校', '特殊学校',
    '成人教育', '附属机构/职能部门', '其他',
]
TIER_COLOR = {
    '幼儿园': 'FFF4E5', '小学': 'E8F4EA', '初中': 'E3F2FD', '高中': 'E1F5FE',
    '完全中学（初中+高中）': 'FCE4EC', '中职中专技校': 'FFF8E1',
    '大专': 'F3E5F5', '本科院校': 'E8EAF6', '特殊学校': 'FFEBEE',
    '成人教育': 'F5F5F5', '附属机构/职能部门': 'FAFAFA', '其他': 'FFFFFF',
}

MAIN_COLS = [
    ('序号', 7), ('省', 14), ('市', 20), ('县', 20), ('学段', 18),
    ('学校全称', 46), ('学校主体', 34), ('办学地址', 48), ('联系电话', 28),
    ('是否民办', 9), ('高德分类', 28), ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]
SUB_COLS = [
    ('序号', 7), ('县', 20), ('学段', 18),
    ('学校全称', 46), ('学校主体', 34), ('办学地址', 48), ('联系电话', 28),
    ('是否民办', 9), ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]


def clean(v):
    """写入 Excel 前的单元格清洗

    ★ 防公式注入：Excel 会把「=」开头的字符串当公式执行。
      实测遇到过地址是「=文昌街道文昌南路玖和新城A2栋124号」——
      打开表会弹公式编辑器，甚至可能被当作 DDE 攻击载荷。
      → 以 = + - @ 开头的文本统一加前置单引号，Excel 里显示为纯文本。
    """
    if v is None:
        return ''
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    s = str(v).strip()
    if s[:1] in ('=', '+', '-', '@') and len(s) > 1:
        return "'" + s
    return s


def norm_tel(t):
    # 多号码分号分隔 → 统一
    if not t:
        return ''
    s = str(t).strip()
    if s in ('[]', '{}', 'null', 'None'):
        return ''
    return s


def safe_sheet_name(name, used):
    base = ''.join(ch for ch in (name or '未分类') if ch not in '[]:*?/\\').strip() or '未分类'
    base = base[:31]
    n = base
    k = 1
    while n in used:
        suf = '_%d' % k
        n = base[:31 - len(suf)] + suf
        k += 1
    used.add(n)
    return n


def write_sheet(wb, name, cols, rows, used, tier_idx=None):
    s = wb.create_sheet(name)
    s.append([c[0] for c in cols])
    for i, (h, w) in enumerate(cols, start=1):
        s.column_dimensions[get_column_letter(i)].width = w
        c = s.cell(row=1, column=i)
        c.fill = HDR_FILL
        c.font = HDR_FONT
        c.alignment = Alignment(vertical='center', horizontal='center')
        c.border = BORDER
    s.row_dimensions[1].height = 22

    for i, r in enumerate(rows, start=1):
        vals = []
        for h, _ in cols:
            if h == '序号':
                vals.append(i)
            elif h == '省':
                vals.append(clean(r.get('province')))
            elif h == '市':
                vals.append(clean(r.get('city_name')))
            elif h == '县':
                vals.append(clean(r.get('county_name')))
            elif h == '学段':
                vals.append(clean(r.get('tier')))
            elif h == '学校全称':
                vals.append(clean(r.get('name')))
            elif h == '学校主体':
                vals.append(clean(r.get('school_subject')))
            elif h == '办学地址':
                vals.append(clean(r.get('address')))
            elif h == '联系电话':
                vals.append(norm_tel(r.get('tel')))
            elif h == '是否民办':
                vals.append('民办' if r.get('is_private') else '')
            elif h == '高德分类':
                vals.append(clean(r.get('type')))
            elif h in ('经度', '纬度'):
                vals.append(r.get('lng') if h == '经度' else r.get('lat'))
            elif h == 'POI_ID':
                vals.append(clean(r.get('poi_id')))
            else:
                vals.append('')
        s.append(vals)

    # 样式
    tier_col = None
    for i, (h, _) in enumerate(cols, start=1):
        if h == '学段':
            tier_col = i
            break
    for rr in range(2, s.max_row + 1):
        for cc in range(1, len(cols) + 1):
            cell = s.cell(row=rr, column=cc)
            cell.border = BORDER
            cell.alignment = Alignment(vertical='center')
            if rr % 2 == 0:
                cell.fill = ALT_FILL
        if tier_col:
            tv = s.cell(row=rr, column=tier_col).value
            if tv in TIER_COLOR:
                s.cell(row=rr, column=tier_col).fill = PatternFill('solid', fgColor=TIER_COLOR[tv])
    # 坐标格式
    names = [c[0] for c in cols]
    for cn in ('经度', '纬度'):
        if cn in names:
            ci = names.index(cn) + 1
            for rr in range(2, s.max_row + 1):
                s.cell(row=rr, column=ci).number_format = '0.000000'
    s.freeze_panes = 'A2'
    s.auto_filter.ref = 'A1:' + get_column_letter(len(cols)) + str(s.max_row)
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='schools-classified.jsonl')
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', default='全国学校名录')
    ap.add_argument('--fast', action='store_true',
                    help='跳过逐格边框与隔行底色（大表提速 5-10 倍）')
    ap.add_argument('--county-sheets', action='store_true', help='每个县也开一个 Sheet')
    ap.add_argument('--no-province-sheets', action='store_true')
    ap.add_argument('--no-city-sheets', action='store_true')
    args = ap.parse_args()

    if not os.path.exists(args.input):
        print('[FATAL] 找不到输入: ' + args.input)
        sys.exit(1)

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

    # 排序：省 → 市 → 县 → 学段 → 名称
    rows.sort(key=lambda r: (r.get('province', ''), r.get('city_name', ''),
                             r.get('county_name', ''),
                             TIER_ORDER.index(r.get('tier')) if r.get('tier') in TIER_ORDER else 99,
                             r.get('name', '')))

    n = len(rows)
    has_addr = sum(1 for r in rows if r.get('address'))
    has_tel = sum(1 for r in rows if r.get('tel'))
    has_pc = sum(1 for r in rows if r.get('postcode'))
    has_web = sum(1 for r in rows if r.get('website'))
    n_subj = len(set(r.get('school_subject', '') for r in rows if r.get('school_subject')))
    n_priv = sum(1 for r in rows if r.get('is_private'))

    wb = Workbook()
    used = set()

    # ── 总表 ──────────────────────────────────────────────
    ws = wb.active
    ws.title = '总表'
    ws.append([c[0] for c in MAIN_COLS])
    for i, (h, w) in enumerate(MAIN_COLS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
        c = ws.cell(row=1, column=i)
        c.fill = HDR_FILL
        c.font = HDR_FONT
        c.alignment = Alignment(vertical='center', horizontal='center')
        c.border = BORDER
    ws.row_dimensions[1].height = 22

    tier_col = [c[0] for c in MAIN_COLS].index('学段') + 1
    for i, r in enumerate(rows, start=1):
        ws.append([
            i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
            clean(r.get('tier')), clean(r.get('name')), clean(r.get('school_subject')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            '民办' if r.get('is_private') else '', clean(r.get('type')),
            r.get('lng'), r.get('lat'), clean(r.get('poi_id')),
        ])
        # ★ 断言：写入的列数必须与表头一致
        #   （改列定义时漏改 append 会让所有列右移，且不报错 —— 实测踩过）
        if ws.max_column != len(MAIN_COLS):
            raise SystemExit('列数不匹配：表头 %d 列，第 %d 行写了 %d 列'
                             % (len(MAIN_COLS), ws.max_row, ws.max_column))
    for rr in range(2, ws.max_row + 1):
        for cc in range(1, len(MAIN_COLS) + 1):
            cell = ws.cell(row=rr, column=cc)
            if not args.fast:
                cell.border = BORDER
                cell.alignment = Alignment(vertical='center')
                if rr % 2 == 0:
                    cell.fill = ALT_FILL
        tv = ws.cell(row=rr, column=tier_col).value
        if tv in TIER_COLOR:
            ws.cell(row=rr, column=tier_col).fill = PatternFill('solid', fgColor=TIER_COLOR[tv])
    names = [c[0] for c in MAIN_COLS]
    for cn in ('经度', '纬度'):
        ci = names.index(cn) + 1
        for rr in range(2, ws.max_row + 1):
            ws.cell(row=rr, column=ci).number_format = '0.000000'
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = 'A1:' + get_column_letter(len(MAIN_COLS)) + str(ws.max_row)
    print('【总表】%d 行 × %d 列' % (ws.max_row - 1, len(MAIN_COLS)))

    # ── 分省 Sheet ────────────────────────────────────────
    by_prov = collections.OrderedDict()
    for r in rows:
        by_prov.setdefault(r.get('province', ''), []).append(r)
    if not args.no_province_sheets:
        for pv, lst in by_prov.items():
            nm = safe_sheet_name('省-' + (pv or '未分类'), used)
            write_sheet(wb, nm, SUB_COLS, lst, used)
        print('【分省】%d 个 Sheet' % len(by_prov))

    # ── 分市 Sheet ────────────────────────────────────────
    by_city = collections.OrderedDict()
    for r in rows:
        k = (r.get('province', ''), r.get('city_name', ''))
        by_city.setdefault(k, []).append(r)
    if not args.no_city_sheets:
        for (pv, cy), lst in by_city.items():
            nm = safe_sheet_name('市-%s-%s' % (pv or '', cy or ''), used)
            write_sheet(wb, nm, SUB_COLS, lst, used)
        print('【分市】%d 个 Sheet' % len(by_city))

    # ── 分县 Sheet ────────────────────────────────────────
    if args.county_sheets:
        by_cty = collections.OrderedDict()
        for r in rows:
            k = (r.get('province', ''), r.get('city_name', ''), r.get('county_name', ''))
            by_cty.setdefault(k, []).append(r)
        for (pv, cy, ky), lst in by_cty.items():
            nm = safe_sheet_name('县-%s-%s-%s' % (pv or '', cy or '', ky or ''), used)
            write_sheet(wb, nm, SUB_COLS, lst, used)
        print('【分县】%d 个 Sheet' % len(by_cty))

    # ── 统计表 ────────────────────────────────────────────
    ws2 = wb.create_sheet('统计')
    for i, w in enumerate([26, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    def hdr(r, cols):
        for i, v in enumerate(cols, start=1):
            c = ws2.cell(row=r, column=i, value=v)
            c.fill = HDR_FILL
            c.font = HDR_FONT
            c.border = BORDER
            c.alignment = Alignment(horizontal='center', vertical='center')

    hdr(1, ['总体', '数量', '占比'])
    for k, v in [('总记录数', n), ('学校主体数', n_subj), ('有办学地址', has_addr),
                 ('有联系电话', has_tel), ('有邮编', has_pc), ('有官网', has_web),
                 ('民办标记', n_priv)]:
        ws2.append([k, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    r0 = ws2.max_row + 2
    hdr(r0, ['按学段', '数量', '占比'])
    tier_cnt = collections.Counter(r.get('tier', '') for r in rows)
    for t in TIER_ORDER:
        if tier_cnt.get(t):
            ws2.append([t, tier_cnt[t], '%.1f%%' % (tier_cnt[t] * 100.0 / max(n, 1))])

    r1 = ws2.max_row + 2
    hdr(r1, ['按省', '记录数', '学校主体数', '幼儿园', '小学', '初中', '高中',
             '中职中专技校', '大专', '本科院校', '特殊学校'])
    for pv, lst in by_prov.items():
        tc = collections.Counter(x.get('tier', '') for x in lst)
        ws2.append([pv or '未分类', len(lst),
                    len(set(x.get('school_subject', '') for x in lst if x.get('school_subject')))]
                   + [tc.get(t, 0) for t in
                      ['幼儿园', '小学', '初中', '高中', '中职中专技校',
                       '大专', '本科院校', '特殊学校']])

    r2 = ws2.max_row + 2
    hdr(r2, ['按市', '记录数', '学校主体数', '幼儿园', '小学', '初中', '高中',
             '中职中专技校', '大专', '本科院校', '特殊学校'])
    for (pv, cy), lst in by_city.items():
        tc = collections.Counter(x.get('tier', '') for x in lst)
        ws2.append(['%s-%s' % (pv or '', cy or ''), len(lst),
                    len(set(x.get('school_subject', '') for x in lst if x.get('school_subject')))]
                   + [tc.get(t, 0) for t in
                      ['幼儿园', '小学', '初中', '高中', '中职中专技校',
                       '大专', '本科院校', '特殊学校']])

    for rr in range(1, ws2.max_row + 1):
        for cc in range(1, 12):
            cell = ws2.cell(row=rr, column=cc)
            if cell.value is not None and cell.border.left.style is None:
                cell.border = BORDER
    print('【统计】已生成')

    # ── 说明表 ────────────────────────────────────────────
    ws3 = wb.create_sheet('说明')
    ws3.column_dimensions['A'].width = 22
    ws3.column_dimensions['B'].width = 100
    ws3.append(['字段', '说明'])
    for c in ('A1', 'B1'):
        ws3[c].fill = HDR_FILL
        ws3[c].font = HDR_FONT
        ws3[c].border = BORDER
    notes = [
        ('标题', args.title),
        ('数据来源', '高德地图 POI 关键字搜索接口（restapi.amap.com/v3/place/text，extensions=all）'),
        ('采集方式', '按全国 3614 个县级行政区（6 位国标 adcode）逐个查询，'
                     '6 个学校细分分类码（141200/141201/141202/141203/141204/141206）'
                     '各翻页至无数据；内置归属校验（POI.adcode 必须等于目标区县）'),
        ('记录总数', '%d 条（学校主体 %d 个）' % (n, n_subj)),
        ('有办学地址', '%d（%.1f%%）' % (has_addr, has_addr * 100.0 / max(n, 1))),
        ('有联系电话', '%d（%.1f%%）' % (has_tel, has_tel * 100.0 / max(n, 1))),
        ('有邮编 / 官网', '%d / %d' % (has_pc, has_web)),
        ('学段口径', '高德原始分类不准（中学里混着小学、技工学校混在职业技术学校里、'
                     '高等院校里混着院系和校区），本表学段是**按学校名称重新归一化**的结果：\n'
                     '  · 幼儿园 / 小学 / 初中 / 高中 / 完全中学（初中+高中）\n'
                     '  · 中职中专技校（含技工学校、中等专业学校、职业高中）\n'
                     '  · 大专（高等专科、职业技术学院）/ 本科院校\n'
                     '  · 特殊学校（特教、盲聋哑、培智）\n'
                     '  · 附属机构/职能部门（招生办、院系、校区、函授等，已单列）'),
        ('学校主体', '剥掉院系/校区后缀后的学校名。同一所学校的多个校区**未合并**'
                     '（各校区地址电话不同，合并会丢信息），按「学校主体」列筛选即可归拢。'),
        ('三级分类', '省 / 市 / 县 三级来自高德行政区划（GB/T 2260 六位 adcode）。'
                     '直辖市按「市」= 省级（如北京市-北京市）呈现。'),
        ('坐标', 'GCJ-02 火星坐标，**不是 WGS84**，与 GPS 数据叠加需先转换。'),
        ('★ 缺失电话', '没有电话的一律留空，**不做任何推测填充**。'
                       '省份差异大：广东 63%、河南 37%，越偏远越少。'),
        ('★ 数据性质', '高德 POI 是**底稿源**，不是官方名录：名称多为简称、'
                       '无统一社会信用代码、无官方办学编号。'
                       '对外发布「官方学校名录」必须用教育部/省教育厅名录覆盖。'),
        ('★ 合规', '高德服务条款不允许把 POI 数据批量落库后再对外分发。'
                   '内部使用需遵守高德开放平台服务条款。'),
        ('生成时间', datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
    ]
    for k, v in notes:
        ws3.append([k, v])
    for rr in range(2, ws3.max_row + 1):
        ws3.cell(row=rr, column=1).font = Font(bold=True, size=10)
        ws3.cell(row=rr, column=1).alignment = Alignment(vertical='top')
        ws3.cell(row=rr, column=2).alignment = Alignment(vertical='top', wrap_text=True)
        for cc in (1, 2):
            ws3.cell(row=rr, column=cc).border = BORDER
    print('【说明】已生成')

    # ── 保存 ──────────────────────────────────────────────
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    wb.save(out)
    print('\n【完成】' + out)
    print('  大小 %.1f MB ｜ Sheet %d 个'
          % (os.path.getsize(out) / 1024.0 / 1024.0, len(wb.sheetnames)))
    print('  Sheet: ' + ' | '.join(wb.sheetnames[:8])
          + (' ...' if len(wb.sheetnames) > 8 else ''))


if __name__ == '__main__':
    main()
