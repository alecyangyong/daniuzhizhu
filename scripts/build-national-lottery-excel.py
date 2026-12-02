#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国体彩店 / 福彩店 / 彩票店 / 刮刮乐 → Excel（按省 / 市 / 县三级）

业主要 4 类：体彩店 · 福彩店 · 彩票店 · 刮刮乐
字段：全称 · 详细地址 · 联系电话（没有电话就留空），加省/市/县三级。

产出：
  Sheet「总表」        —— 全部记录，省/市/县三级 + 业态 + 全称 + 地址 + 电话
  Sheet「省-XXX」       —— 每个省一个
  Sheet「市-XXX-YYY」   —— 每个市一个
  Sheet「统计」         —— 分业态 / 分省 / 分市（含电话率）
  Sheet「说明」         —— 来源、字段口径、合规提示

用法：
    python build-national-lottery-excel.py --input lottery-classified.jsonl \
        --out 效果图/全国彩票网点名录.xlsx
"""
import argparse
import collections
import io
import json
import os
import sys
from datetime import datetime

try:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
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

LTYPE_ORDER = ['体彩店', '福彩店', '彩票店', '刮刮乐']
LTYPE_COLOR = {
    '体彩店': 'FFF4E5',
    '福彩店': 'E8F4EA',
    '彩票店': 'E0F7FA',
    '刮刮乐': 'F3E5F5',
}

MAIN_COLS = [
    ('序号', 7), ('省', 14), ('市', 20), ('县', 20), ('业态', 14),
    ('场所全称', 42), ('详细地址', 50), ('联系电话', 30),
    ('高德分类', 32), ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]
SUB_COLS = [
    ('序号', 7), ('县', 20), ('业态', 14),
    ('场所全称', 42), ('详细地址', 50), ('联系电话', 30),
    ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]


def clean(v):
    """写入 Excel 前的单元格清洗

    ★ 防公式注入：Excel 会把「=」开头的字符串当公式执行。
    ★ 空数组归一：高德部分字段返回 `[]` 而不是空字符串。
    """
    if v is None:
        return ''
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, (list, dict)):
        if isinstance(v, (list, tuple)) and len(v) == 0:
            return ''
        return json.dumps(v, ensure_ascii=False)
    s = str(v).strip()
    if s in ('[]', '{}', 'null', 'None'):
        return ''
    if s[:1] in ('=', '+', '-', '@') and len(s) > 1:
        return "'" + s
    return s


def norm_tel(t):
    if not t:
        return ''
    s = str(t).strip()
    if s in ('[]', '{}', 'null', 'None'):
        return ''
    return s


def _num(v):
    """经纬度归一成 float（抓取器写的是字符串）"""
    if v is None or v == '':
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float('inf'), float('-inf')):
        return None
    return f


def safe_sheet_name(name, used, register=True):
    base = ''.join(ch for ch in (name or '未分类') if ch not in '[]:*?/\\').strip() or '未分类'
    base = base[:31]
    n = base
    k = 1
    while n in used:
        suf = '_%d' % k
        n = base[:31 - len(suf)] + suf
        k += 1
    if register:
        used.add(n)
    return n


def _split(seq, size):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _main_row(i, r, sheet=None):
    lng, lat = _num(r.get('lng')), _num(r.get('lat'))
    if sheet is not None and lng is not None:
        cl = WriteOnlyCell(ws=sheet, value=lng)
        cl.number_format = '0.000000'
        ct = WriteOnlyCell(ws=sheet, value=lat if lat is not None else None)
        ct.number_format = '0.000000'
        return [
            i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
            clean(r.get('lottery_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            clean(r.get('poi_type') or r.get('type')),
            cl, ct, clean(r.get('poi_id')),
        ]
    return [
        i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
        clean(r.get('lottery_type')),
        clean(r.get('poi_name') or r.get('name')),
        clean(r.get('address')), norm_tel(r.get('tel')),
        clean(r.get('poi_type') or r.get('type')),
        lng, lat, clean(r.get('poi_id')),
    ]


def _sub_row(i, r, sheet=None):
    lng, lat = _num(r.get('lng')), _num(r.get('lat'))
    if sheet is not None and lng is not None:
        cl = WriteOnlyCell(ws=sheet, value=lng)
        cl.number_format = '0.000000'
        ct = WriteOnlyCell(ws=sheet, value=lat if lat is not None else None)
        ct.number_format = '0.000000'
        return [
            i, clean(r.get('county_name')), clean(r.get('lottery_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            cl, ct, clean(r.get('poi_id')),
        ]
    return [
        i, clean(r.get('county_name')), clean(r.get('lottery_type')),
        clean(r.get('poi_name') or r.get('name')),
        clean(r.get('address')), norm_tel(r.get('tel')),
        lng, lat, clean(r.get('poi_id')),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='lottery-classified.jsonl')
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', default='全国彩票网点名录')
    args = ap.parse_args()

    if not os.path.exists(args.input):
        print('[FATAL] 找不到输入: ' + args.input)
        sys.exit(1)

    rows = []
    n_raw = 0
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            n_raw += 1
            if not r.get('is_lottery'):
                continue
            rows.append(r)
    print('【读入】%d 条 → 保留彩票网点 %d 条（剔除 %d）'
          % (n_raw, len(rows), n_raw - len(rows)))
    if not rows:
        print('[FATAL] 无数据')
        sys.exit(1)

    rows.sort(key=lambda r: (r.get('province', ''), r.get('city_name', ''),
                             r.get('county_name', ''),
                             LTYPE_ORDER.index(r.get('lottery_type')) if r.get('lottery_type') in LTYPE_ORDER else 99,
                             r.get('poi_name') or ''))

    n = len(rows)
    has_addr = sum(1 for r in rows if r.get('address'))
    has_tel = sum(1 for r in rows if r.get('tel'))
    has_pc = sum(1 for r in rows if r.get('postcode'))
    has_web = sum(1 for r in rows if r.get('website'))
    n_subj = len(set(r.get('subject', '') for r in rows if r.get('subject')))

    wb = Workbook(write_only=True)
    used = set()

    XLSX_MAX_ROWS = 1048576
    CHUNK = XLSX_MAX_ROWS - 1
    if len(rows) > CHUNK:
        print('【提示】%d 条超过单表上限，自动拆表' % len(rows))

    def _hdr(sheet, cols):
        out = []
        for h, _w in cols:
            c = WriteOnlyCell(ws=sheet, value=h)
            c.fill = HDR_FILL
            c.font = HDR_FONT
            c.alignment = Alignment(vertical='center', horizontal='center')
            c.border = BORDER
            out.append(c)
        return out

    # ── 总表 ──
    ws = wb.create_sheet('总表')
    for i, (h, w) in enumerate(MAIN_COLS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.append(_hdr(ws, MAIN_COLS))
    written = 0
    for i, r in enumerate(rows, start=1):
        ws.append(_main_row(i, r, ws))
        written += 1
        if written >= CHUNK:
            for k, part in enumerate(_split(rows[i:], CHUNK)):
                nm = safe_sheet_name('总表%d' % (k + 2), used)
                s2 = wb.create_sheet(nm)
                for ci, (h, w) in enumerate(MAIN_COLS, start=1):
                    s2.column_dimensions[get_column_letter(ci)].width = w
                s2.append(_hdr(s2, MAIN_COLS))
                for j, rr in enumerate(part, start=i + k * CHUNK + 1):
                    s2.append(_main_row(j, rr, s2))
                s2.auto_filter.ref = 'A1:' + get_column_letter(len(MAIN_COLS))
            break
    else:
        print('【总表】%d 行 × %d 列' % (written, len(MAIN_COLS)))

    # ── 分省 / 分市 Sheet ──
    by_prov = collections.OrderedDict()
    for r in rows:
        by_prov.setdefault(r.get('province', ''), []).append(r)
    n_p = 0
    for pv, lst in by_prov.items():
        nm0 = safe_sheet_name('省-' + (pv or '未分类'), used, register=False)
        for k, part in enumerate(_split(lst, CHUNK)):
            nm = safe_sheet_name(nm0 + ('-%d' % (k + 2) if k else ''), used)
            s = wb.create_sheet(nm)
            for ci, (h, w) in enumerate(SUB_COLS, start=1):
                s.column_dimensions[get_column_letter(ci)].width = w
            s.append(_hdr(s, SUB_COLS))
            for i, r in enumerate(part, start=1):
                s.append(_sub_row(i, r, s))
            s.auto_filter.ref = 'A1:' + get_column_letter(len(SUB_COLS))
            n_p += 1
    print('【分省】%d 个 Sheet' % n_p)

    by_city = collections.OrderedDict()
    for r in rows:
        k = (r.get('province', ''), r.get('city_name', ''))
        by_city.setdefault(k, []).append(r)
    n_c = 0
    for (pv, cy), lst in by_city.items():
        nm0 = safe_sheet_name('市-%s-%s' % (pv or '', cy or ''), used, register=False)
        for k, part in enumerate(_split(lst, CHUNK)):
            nm = safe_sheet_name(nm0 + ('-%d' % (k + 2) if k else ''), used)
            s = wb.create_sheet(nm)
            for ci, (h, w) in enumerate(SUB_COLS, start=1):
                s.column_dimensions[get_column_letter(ci)].width = w
            s.append(_hdr(s, SUB_COLS))
            for i, r in enumerate(part, start=1):
                s.append(_sub_row(i, r, s))
            s.auto_filter.ref = 'A1:' + get_column_letter(len(SUB_COLS))
            n_c += 1
    print('【分市】%d 个 Sheet' % n_c)

    # ── 统计表 ──
    ws2 = wb.create_sheet('统计')
    for i, w in enumerate([26, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    def hdr(cols):
        out = []
        for v in cols:
            c = WriteOnlyCell(ws=ws2, value=v)
            c.fill = HDR_FILL
            c.font = HDR_FONT
            c.border = BORDER
            c.alignment = Alignment(horizontal='center', vertical='center')
            out.append(c)
        return out

    hdr(['总体', '数量', '占比'])
    for k, v in [('总记录数', n), ('主体名称数', n_subj), ('有详细地址', has_addr),
                 ('有联系电话', has_tel), ('有邮编', has_pc), ('有官网', has_web)]:
        ws2.append([k, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    ws2.append([])
    hdr(['按业态', '数量', '占比'])
    tc = collections.Counter(r.get('tobacco_type', '') for r in rows)
    for t in LTYPE_ORDER:
        if tc.get(t):
            ws2.append([t, tc[t], '%.1f%%' % (tc[t] * 100.0 / max(n, 1))])
    for t, v in tc.most_common():
        if t not in LTYPE_ORDER:
            ws2.append([t, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    ws2.append([])
    hdr(['按省', '记录数', '主体名称数', '有电话', '有地址', '电话率'])
    for pv, lst in by_prov.items():
        ws2.append([pv or '未分类', len(lst),
                    len(set(x.get('subject', '') for x in lst if x.get('subject'))),
                    sum(1 for x in lst if x.get('tel')),
                    sum(1 for x in lst if x.get('address')),
                    '%.1f%%' % (100.0 * sum(1 for x in lst if x.get('tel')) / max(len(lst), 1))])

    ws2.append([])
    hdr(['按市', '记录数', '主体名称数', '有电话', '有地址', '电话率'])
    for (pv, cy), lst in by_city.items():
        ws2.append(['%s-%s' % (pv or '', cy or ''), len(lst),
                    len(set(x.get('subject', '') for x in lst if x.get('subject'))),
                    sum(1 for x in lst if x.get('tel')),
                    sum(1 for x in lst if x.get('address')),
                    '%.1f%%' % (100.0 * sum(1 for x in lst if x.get('tel')) / max(len(lst), 1))])
    print('【统计】已生成')

    # ── 说明表 ──
    ws3 = wb.create_sheet('说明')
    ws3.column_dimensions['A'].width = 22
    ws3.column_dimensions['B'].width = 100
    ws3.append(hdr(['字段', '说明']))
    notes = [
        ('标题', args.title),
        ('业态范围', '体彩店 · 福彩店 · 彩票店 · 刮刮乐（共 4 类）'),
        ('数据来源', '高德地图 POI 关键字搜索接口（restapi.amap.com/v3/place/text，extensions=all）'),
        ('采集方式', '按全国 4030 个县级行政区（6 位国标 adcode）逐个查询，'
                     '1 个 typecode（071800 彩票彩券销售点）+ 10 个关键词'
                     '（彩票 / 彩票销售点 / 体彩 / 福彩 / 中国体育彩票 / 中国福利彩票 / '
                     '彩票投注站 / 福利彩票 / 体育彩票 / 刮刮乐）；'
                     '内置归属校验（POI 归属取请求区县 adcode，POI.adcode 前 4 位须与目标区县一致）'),
        ('记录总数', '%d 条（机构主体 %d 个）' % (n, n_subj)),
        ('有详细地址', '%d（%.1f%%）' % (has_addr, has_addr * 100.0 / max(n, 1))),
        ('有联系电话', '%d（%.1f%%）' % (has_tel, has_tel * 100.0 / max(n, 1))),
        ('有邮编 / 官网', '%d / %d' % (has_pc, has_web)),
        ('业态口径', '高德对彩票有**一个专属 typecode**（实测确认）：\n'
                 '  071800 → 生活服务;彩票彩券销售点;彩票彩券销售点（**没有子类**）；\n'
                 '  ★ 所以体彩/福彩/刮刮乐**全靠名称规则细分**：\n'
                 '    「中国体育彩票…」→ 体彩店；「中国福利彩票…」→ 福彩店；\n'
                 '    「彩票站/彩票店/彩票超市」→ 彩票店；\n'
                 '    名字里带「刮刮乐」的 → 刮刮乐（即开型彩票，多数挂在便利店/超市名下）。\n'
                 '  ★ 判定顺序：**先判名称 → 再看 typecode**（体彩规则要排在福彩前面，'
                 '「中国体育彩票」里也含「中国」两个字）。'),
        ('已排除的干扰项', '① 彩票发行中心/管理中心/公证处等**机关单位**（不是销售点）\n'
                     '② 彩票网站/APP/线上平台\n'
                     '③ 培训班/新闻报道等非销售点内容\n'
                     '  ★ 注意：「XX体彩福彩销售**网点**」是**实体销售点**的正常叫法，不能剔除；'
                     '「XX新闻里社区店」是**地名**不是新闻报道，也不能剔除。'),
        ('电话口径', '没有电话的一律留空，**不做任何推测填充**。'),
        ('三级分类', '省 / 市 / 县 三级来自高德行政区划（GB/T 2260 六位 adcode）。'
                     '直辖市按「市」= 省级（如北京市-北京市）呈现。'),
        ('坐标', 'GCJ-02 火星坐标，**不是 WGS84**，与 GPS 数据叠加需先转换。'),
        ('★ 数据性质', '高德 POI 是**底稿源**，不是官方名录：名称多为简称、'
                       '无统一社会信用代码、无彩票销售许可证编号。'
                       '对外发布「官方名录」必须用福彩中心/体彩中心备案名录覆盖。'),
        ('★ 合规', '高德服务条款不允许把 POI 数据批量落库后再对外分发。'
                   '内部使用需遵守高德开放平台服务条款。'),
        ('生成时间', datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
    ]
    for k, v in notes:
        ck1 = WriteOnlyCell(ws=ws3, value=k)
        ck1.font = Font(bold=True, size=10)
        ck1.alignment = Alignment(vertical='top')
        ck1.border = BORDER
        cv1 = WriteOnlyCell(ws=ws3, value=v)
        cv1.alignment = Alignment(vertical='top', wrap_text=True)
        cv1.border = BORDER
        ws3.append([ck1, cv1])
    print('【说明】已生成')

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
