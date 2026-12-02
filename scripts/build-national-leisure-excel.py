#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国休闲娱乐场所数据 → Excel（按省 / 市 / 县三级）

产出：
  Sheet「总表」        —— 全部记录，省/市/县三级 + 业态 + 全称 + 地址 + 电话
  Sheet「省-XXX」       —— 每个省一个（省内的市汇总）
  Sheet「市-XXX-YYY」   —— 每个市一个
  Sheet「县-XXX-YYY-ZZZ」—— 每个县一个（数量大时按需开 --county-sheets）
  Sheet「统计」         —— 分省/分市/分业态的汇总
  Sheet「说明」         —— 来源、字段口径、合规提示

用法：
    python build-national-leisure-excel.py --input nat-leisure/leisure-classified.jsonl \
        --out 效果图/全国休闲娱乐场所名录.xlsx
"""
import argparse
import collections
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

LTYPE_ORDER = [
    '养生馆', '修脚店', '茶室', '棋牌室', '台球室', '木桶浴',
    '足疗店', '按摩店', '游戏厅', '网吧', '桑拿', '汗蒸', '推拿店',
    '美容/美发',
    '其他休闲娱乐',
]
LTYPE_COLOR = {
    '养生馆': 'E8F4EA', '修脚店': 'FFF4E5', '茶室': 'E0F7FA',
    '棋牌室': 'F3E5F5', '台球室': 'E3F2FD', '木桶浴': 'FFF8E1',
    '足疗店': 'E1F5FE', '按摩店': 'FFE8E8', '游戏厅': 'FCE4EC',
    '网吧': 'E8EAF6', '桑拿': 'FFD9CC', '汗蒸': 'FFE0D9',
    '推拿店': 'FDE9D9', '美容/美发': 'F3E5F5',
    '其他休闲娱乐': 'FFFFFF',
}

MAIN_COLS = [
    ('序号', 7), ('省', 14), ('市', 20), ('县', 20), ('业态', 18),
    ('场所全称', 48), ('详细地址', 48), ('联系电话', 28),
    ('高德分类', 32), ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]
SUB_COLS = [
    ('序号', 7), ('县', 20), ('业态', 18),
    ('场所全称', 48), ('详细地址', 48), ('联系电话', 28),
    ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]


def clean(v):
    """写入 Excel 前的单元格清洗

    ★ 防公式注入：Excel 会把「=」开头的字符串当公式执行。
      实测遇到过地址是「=文昌街道文昌南路玖和新城A2栋124号」——
      打开表会弹公式编辑器，甚至可能被当作 DDE 攻击载荷。
      → 以 = + - @ 开头的文本统一加前置单引号，Excel 里显示为纯文本。
    ★ 空数组归一：高德部分字段（address / tel）返回的是空数组 `[]`
      而不是空字符串，直接写入会让 Excel 里出现字面量 "[]"。
      → 统一归一成空字符串（与电话字段的 norm_tel 同一口径）。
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
    # 多号码分号分隔 → 统一
    if not t:
        return ''
    s = str(t).strip()
    if s in ('[]', '{}', 'null', 'None'):
        return ''
    return s


def safe_sheet_name(name, used, register=True):
    """生成合法的 Sheet 名（Excel 限 31 字符，且不能含 []:*?/\\）

    ★ register=False 时**不占用**这个名字。
      实测踩过：先 safe_sheet_name(nm) 占用，再 safe_sheet_name(nm) 注册
      → 因为 nm 已进 used，会被自动改名成「xxx_1」，
        Sheet 名多出无意义的后缀。
      → 拆表分支要用 register=False 拿「基础名」，再用 register=True 注册真名。
    """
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
    """把序列按 size 切成若干块"""
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _num(v):
    """经纬度归一成 float

    ★ 抓取器写出来的是**字符串**（'116.109284'）。
      直接写进 Excel 会变成文本 → 既没有 6 位小数格式，
      也无法在 Excel 里做任何空间计算。
      → 统一转 float；转不了就留空。
    """
    if v is None or v == '':
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float('inf'), float('-inf')):   # NaN / inf
        return None
    return f


def _sub_row(i, r, sheet=None):
    """分省/分市/分县 Sheet 的一行（SUB_COLS 列序）"""
    lng, lat = _num(r.get('lng')), _num(r.get('lat'))
    if sheet is not None and lng is not None:
        cl = WriteOnlyCell(ws=sheet, value=lng)
        cl.number_format = '0.000000'
        ct = WriteOnlyCell(ws=sheet, value=lat if lat is not None else None)
        ct.number_format = '0.000000'
        return [
            i, clean(r.get('county_name')), clean(r.get('leisure_type')),
            clean(r.get('poi_name') or r.get('name')), clean(r.get('address')), norm_tel(r.get('tel')),
            cl, ct, clean(r.get('poi_id')),
        ]
    return [
        i,
        clean(r.get('county_name')),
        clean(r.get('leisure_type')),
        clean(r.get('poi_name') or r.get('name')),
        clean(r.get('address')), norm_tel(r.get('tel')),
        lng, lat, clean(r.get('poi_id')),
    ]


def _write_main_sheet(wb, name, rows, cols, type_col, seq_start, fast=False):
    """写一张总表（拆表时复用）"""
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

    for i, r in enumerate(rows, start=seq_start):
        s.append([
            i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
            clean(r.get('leisure_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            clean(r.get('poi_type') or r.get('type')),
            r.get('lng'), r.get('lat'), clean(r.get('poi_id')),
        ])

    if s.max_column != len(cols):
        raise SystemExit('列数不匹配：表头 %d 列，实际写了 %d 列'
                         % (len(cols), s.max_column))
    for rr in range(2, s.max_row + 1):
        for cc in range(1, len(cols) + 1):
            cell = s.cell(row=rr, column=cc)
            if not fast:
                cell.border = BORDER
                cell.alignment = Alignment(vertical='center')
                if rr % 2 == 0:
                    cell.fill = ALT_FILL
        tv = s.cell(row=rr, column=type_col).value
        if tv in LTYPE_COLOR:
            s.cell(row=rr, column=type_col).fill = PatternFill('solid', fgColor=LTYPE_COLOR[tv])
    names = [c[0] for c in cols]
    for cn in ('经度', '纬度'):
        ci = names.index(cn) + 1
        for rr in range(2, s.max_row + 1):
            s.cell(row=rr, column=ci).number_format = '0.000000'
    s.freeze_panes = 'A2'
    s.auto_filter.ref = 'A1:' + get_column_letter(len(cols)) + str(s.max_row)
    return s


def write_sheet(wb, name, cols, rows, used, tier_idx=None, fast=False):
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
            elif h == '业态':
                vals.append(clean(r.get('leisure_type')))
            elif h == '场所全称':
                vals.append(clean(r.get('poi_name') or r.get('name')))
            elif h == '主体名称':
                vals.append(clean(r.get('subject')))
            elif h == '详细地址':
                vals.append(clean(r.get('address')))
            elif h == '联系电话':
                vals.append(norm_tel(r.get('tel')))
            elif h == '高德分类':
                vals.append(clean(r.get('poi_type') or r.get('type')))
            elif h in ('经度', '纬度'):
                vals.append(r.get('lng') if h == '经度' else r.get('lat'))
            elif h == 'POI_ID':
                vals.append(clean(r.get('poi_id')))
            else:
                vals.append('')
        s.append(vals)

    # 样式（--fast 时整段跳过：逐格 ws.cell() 在 118 万行上要 8 分钟以上）
    type_col = None
    for i, (h, _) in enumerate(cols, start=1):
        if h == '业态':
            type_col = i
            break
    if not fast:
        for rr in range(2, s.max_row + 1):
            for cc in range(1, len(cols) + 1):
                cell = s.cell(row=rr, column=cc)
                cell.border = BORDER
                cell.alignment = Alignment(vertical='center')
                if rr % 2 == 0:
                    cell.fill = ALT_FILL
            if type_col:
                tv = s.cell(row=rr, column=type_col).value
                if tv in LTYPE_COLOR:
                    s.cell(row=rr, column=type_col).fill = PatternFill('solid', fgColor=LTYPE_COLOR[tv])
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
    ap.add_argument('--input', required=True, help='leisure-classified.jsonl')
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', default='全国休闲娱乐场所名录')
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
    n_raw = 0
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                pass
            n_raw += 1
            # ★ 只保留 is_leisure=True 的记录
            #   classified.jsonl 里同时含「已剔除」的条目（未分类 / 洗浴 / KTV 等），
            #   全写进 Excel 会多出 48 万行无关数据，且**撑爆 Excel 单表 1048576 行上限**
            if not r.get('is_leisure'):
                continue
            rows.append(r)
    print('【读入】%d 条 → 保留休闲娱乐业态 %d 条（剔除 %d）'
          % (n_raw, len(rows), n_raw - len(rows)))
    if not rows:
        print('[FATAL] 无数据')
        sys.exit(1)

    # 排序：省 → 市 → 县 → 业态 → 名称
    rows.sort(key=lambda r: (r.get('province', ''), r.get('city_name', ''),
                             r.get('county_name', ''),
                             LTYPE_ORDER.index(r.get('leisure_type')) if r.get('leisure_type') in LTYPE_ORDER else 99,
                             r.get('poi_name') or r.get('name') or ''))

    n = len(rows)
    has_addr = sum(1 for r in rows if r.get('address'))
    has_tel = sum(1 for r in rows if r.get('tel'))
    has_pc = sum(1 for r in rows if r.get('postcode'))
    has_web = sum(1 for r in rows if r.get('website'))
    n_subj = len(set(r.get('subject', '') for r in rows if r.get('subject')))
    n_priv = sum(1 for r in rows if r.get('is_private'))

    # ★★ 用 openpyxl 的 write_only 模式 ★★
    #   普通模式每 append 一行都要维护一个 Cell 对象 + 样式字典，
    #   118 万行 × 12 列实测要 15 分钟以上还写不完；
    #   write_only 模式是流式写盘，同样数据 2-3 分钟，内存还低。
    #   代价：不能事后改单元格样式 → 表头样式改用 WriteOnlyCell 逐格给。
    wb = Workbook(write_only=True)
    used = set()

    # ★ Excel 单表硬上限 1048576 行（含表头）→ 超出必须拆表
    #   实测踩过：113 万条 + 48 万条剔除项 = 161 万行 → openpyxl 直接抛
    #   ValueError: Row numbers must be between 1 and 1048576
    XLSX_MAX_ROWS = 1048576
    CHUNK = XLSX_MAX_ROWS - 1        # 留一行给表头
    n_chunks = (len(rows) + CHUNK - 1) // CHUNK
    if n_chunks > 1:
        print('【提示】%d 条超过单表上限 %d 行，自动拆成 %d 个总表'
              % (len(rows), CHUNK, n_chunks))

    def _hdr_cells(sheet, cols):
        """表头行（带样式）—— write_only 模式必须用 WriteOnlyCell"""
        out = []
        for h, _w in cols:
            c = WriteOnlyCell(ws=sheet, value=h)
            c.fill = HDR_FILL
            c.font = HDR_FONT
            c.alignment = Alignment(vertical='center', horizontal='center')
            c.border = BORDER
            out.append(c)
        return out

    def _new_sheet(name, cols):
        s = wb.create_sheet(name)
        for i, (h, w) in enumerate(cols, start=1):
            s.column_dimensions[get_column_letter(i)].width = w
        # ★ 修：老版本误用 ws2（统计 Sheet，此时还没定义）→ NameError 或写到错误 Sheet
        s.append(_hdr_cells(s, cols))
        s.auto_filter.ref = 'A1:' + get_column_letter(len(cols))
        return s

    # ── 总表 ──────────────────────────────────────────────
    ws = wb.create_sheet('总表')
    for i, (h, w) in enumerate(MAIN_COLS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.append(_hdr_cells(ws, MAIN_COLS))

    def _main_row(i, r, sheet=None):
        lng, lat = _num(r.get('lng')), _num(r.get('lat'))
        # ★ 经纬度要 6 位小数格式。write_only 模式下只能**逐格**给 number_format
        #   （普通模式可以事后批量设）。经纬度已由 _num() 归一成 float。
        if sheet is not None and lng is not None:
            cl = WriteOnlyCell(ws=sheet, value=lng)
            cl.number_format = '0.000000'
            ct = WriteOnlyCell(ws=sheet, value=lat if lat is not None else None)
            ct.number_format = '0.000000'
            return [
                i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
                clean(r.get('leisure_type')),
                clean(r.get('poi_name') or r.get('name')),
                clean(r.get('address')), norm_tel(r.get('tel')),
                clean(r.get('poi_type') or r.get('type')),
                cl, ct, clean(r.get('poi_id')),
            ]
        return [
            i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
            clean(r.get('leisure_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            clean(r.get('poi_type') or r.get('type')),
            lng, lat, clean(r.get('poi_id')),
        ]

    written = 0
    for i, r in enumerate(rows, start=1):
        ws.append(_main_row(i, r, ws))
        written += 1
        # ★ 到达上限就换新表（序号继续跨表递增，不重复）
        if written >= CHUNK:
            rest = rows[i:]
            for k, part in enumerate(_split(rest, CHUNK)):
                nm = safe_sheet_name('总表%d' % (k + 2), used)
                s2 = wb.create_sheet(nm)
                for ci, (h, w) in enumerate(MAIN_COLS, start=1):
                    s2.column_dimensions[get_column_letter(ci)].width = w
                s2.append(_hdr_cells(s2, MAIN_COLS))
                for j, rr in enumerate(part, start=i + k * CHUNK + 1):
                    s2.append(_main_row(j, rr, s2))
                s2.auto_filter.ref = 'A1:' + get_column_letter(len(MAIN_COLS))
            print('【总表】%d 行（超出部分已拆表）' % written)
            break
    else:
        print('【总表】%d 行 × %d 列' % (written, len(MAIN_COLS)))

    # ── 分省 Sheet ────────────────────────────────────────
    by_prov = collections.OrderedDict()
    for r in rows:
        by_prov.setdefault(r.get('province', ''), []).append(r)
    if not args.no_province_sheets:
        n_p = 0
        for pv, lst in by_prov.items():
            nm0 = safe_sheet_name('省-' + (pv or '未分类'), used, register=False)
            # ★ 单个 Sheet 也不能超行数上限
            for k, part in enumerate(_split(lst, CHUNK)):
                nm2 = safe_sheet_name(nm0 + ('-%d' % (k + 2) if k else ''), used)
                s = wb.create_sheet(nm2)
                for ci, (h, w) in enumerate(SUB_COLS, start=1):
                    s.column_dimensions[get_column_letter(ci)].width = w
                s.append(_hdr_cells(s, SUB_COLS))
                for i, r in enumerate(part, start=1):
                    s.append(_sub_row(i, r, s))
                s.auto_filter.ref = 'A1:' + get_column_letter(len(SUB_COLS))
                n_p += 1
        print('【分省】%d 个 Sheet' % n_p)

    # ── 分市 Sheet ────────────────────────────────────────
    by_city = collections.OrderedDict()
    for r in rows:
        k = (r.get('province', ''), r.get('city_name', ''))
        by_city.setdefault(k, []).append(r)
    if not args.no_city_sheets:
        n_c = 0
        for (pv, cy), lst in by_city.items():
            nm0 = safe_sheet_name('市-%s-%s' % (pv or '', cy or ''), used, register=False)
            for k, part in enumerate(_split(lst, CHUNK)):
                nm2 = safe_sheet_name(nm0 + ('-%d' % (k + 2) if k else ''), used)
                s = wb.create_sheet(nm2)
                for ci, (h, w) in enumerate(SUB_COLS, start=1):
                    s.column_dimensions[get_column_letter(ci)].width = w
                s.append(_hdr_cells(s, SUB_COLS))
                for i, r in enumerate(part, start=1):
                    s.append(_sub_row(i, r, s))
                s.auto_filter.ref = 'A1:' + get_column_letter(len(SUB_COLS))
                n_c += 1
        print('【分市】%d 个 Sheet' % n_c)

    # ── 分县 Sheet ────────────────────────────────────────
    if args.county_sheets:
        by_cty = collections.OrderedDict()
        for r in rows:
            k = (r.get('province', ''), r.get('city_name', ''), r.get('county_name', ''))
            by_cty.setdefault(k, []).append(r)
        n_k = 0
        for (pv, cy, ky), lst in by_cty.items():
            nm0 = safe_sheet_name('县-%s-%s-%s' % (pv or '', cy or '', ky or ''), used, register=False)
            for k, part in enumerate(_split(lst, CHUNK)):
                nm2 = safe_sheet_name(nm0 + ('-%d' % (k + 2) if k else ''), used)
                s = wb.create_sheet(nm2)
                for ci, (h, w) in enumerate(SUB_COLS, start=1):
                    s.column_dimensions[get_column_letter(ci)].width = w
                s.append(_hdr_cells(s, SUB_COLS))
                for i, r in enumerate(part, start=1):
                    s.append(_sub_row(i, r, s))
                s.auto_filter.ref = 'A1:' + get_column_letter(len(SUB_COLS))
                n_k += 1
        print('【分县】%d 个 Sheet' % n_k)

    # ── 统计表 ────────────────────────────────────────────
    # ★ write_only 模式不支持 ws.cell(row=r, column=c) 定位写，
    #   只能纯 append。所以这里全部改成「顺序 append + 空行占位」。
    ws2 = wb.create_sheet('统计')
    for i, w in enumerate([26, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    def hdr(cols):
        """表头行（带样式）"""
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
                 ('有联系电话', has_tel), ('有邮编', has_pc), ('有官网', has_web),
                 ('民办标记', n_priv)]:
        ws2.append([k, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    ws2.append([])
    hdr(['按业态', '数量', '占比'])
    tier_cnt = collections.Counter(r.get('leisure_type', '') for r in rows)
    for t in LTYPE_ORDER:
        if tier_cnt.get(t):
            ws2.append([t, tier_cnt[t], '%.1f%%' % (tier_cnt[t] * 100.0 / max(n, 1))])
    for t, v in tier_cnt.most_common():
        if t not in LTYPE_ORDER:
            ws2.append([t, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    ws2.append([])
    hdr(['按省', '记录数', '主体名称数', '养生按摩', '茶棋台球', '游戏网吧',
         '美容美发', '修脚足疗', '桑拿汗蒸', '木桶浴', '其他'])
    for pv, lst in by_prov.items():
        tc = collections.Counter(x.get('leisure_type', '') for x in lst)
        ws2.append([pv or '未分类', len(lst),
                    len(set(x.get('subject', '') for x in lst if x.get('subject')))]
                   + [sum(tc.get(t, 0) for t in grp) for grp in
                      [['养生馆', '按摩店', '推拿店'],
                       ['茶室', '棋牌室', '台球室'],
                       ['游戏厅', '网吧'],
                       ['美容/美发'],
                       ['修脚店', '足疗店'],
                       ['桑拿', '汗蒸'],
                       ['木桶浴'],
                       ['其他休闲娱乐']]])

    ws2.append([])
    hdr(['按市', '记录数', '主体名称数', '养生按摩', '茶棋台球', '游戏网吧',
         '美容美发', '修脚足疗', '桑拿汗蒸', '木桶浴', '其他'])
    for (pv, cy), lst in by_city.items():
        tc = collections.Counter(x.get('leisure_type', '') for x in lst)
        ws2.append(['%s-%s' % (pv or '', cy or ''), len(lst),
                    len(set(x.get('subject', '') for x in lst if x.get('subject')))]
                   + [sum(tc.get(t, 0) for t in grp) for grp in
                      [['养生馆', '按摩店', '推拿店'],
                       ['茶室', '棋牌室', '台球室'],
                       ['游戏厅', '网吧'],
                       ['美容/美发'],
                       ['修脚店', '足疗店'],
                       ['桑拿', '汗蒸'],
                       ['木桶浴'],
                       ['其他休闲娱乐']]])
    print('【统计】已生成')

    # ── 说明表 ────────────────────────────────────────────
    ws3 = wb.create_sheet('说明')
    ws3.column_dimensions['A'].width = 22
    ws3.column_dimensions['B'].width = 100
    ws3.append(hdr(['字段', '说明']))
    notes = [
        ('标题', args.title),
        ('数据来源', '高德地图 POI 关键字搜索接口（restapi.amap.com/v3/place/text，extensions=all）'),
        ('采集方式', '按全国 4030 个县级行政区（6 位国标 adcode）逐个查询，'
                     '8 个 typecode 中类（071100 美容美发 / 071400 洗浴推拿 / 050600 茶艺馆 / '
                     '080300 娱乐场所 / 080305 游戏厅 / 080113 台球厅 / 080501 游乐场 / 080500 休闲场所）'
                     '+ 关键词补抓，各翻页至无数据；'
                     '内置归属校验（POI 归属取请求区县 adcode，且 POI.adcode 前 4 位须与目标区县一致）'),
        ('记录总数', '%d 条（机构主体 %d 个）' % (n, n_subj)),
        ('有详细地址', '%d（%.1f%%）' % (has_addr, has_addr * 100.0 / max(n, 1))),
        ('有联系电话', '%d（%.1f%%）' % (has_tel, has_tel * 100.0 / max(n, 1))),
        ('有邮编 / 官网', '%d / %d' % (has_pc, has_web)),
        ('业态口径', '高德这几类**粒度很粗**（实测）：\n'
                 '  ① 071100「生活服务;美容美发店;美容美发店」**没有细分码**，'
                 '且大量条目名字不含「美容/美发」（「ID发型工作室」「ONE HAIR」'
                 '「京佐造型」「小梨家专业脱毛机构」）→ **整类保留**，不按名字筛；\n'
                 '  ② 071400「生活服务;洗浴推拿场所;洗浴推拿场所」也是一整类 —— '
                 '足疗/按摩/桑拿/汗蒸/修脚全在里面，同时混着业主没要的'
                 '「洗浴中心」「汤泉」「社区浴室」→ **按名字细分并剔除洗浴类**；\n'
                 '  ③ **茶艺馆是独立码 050600（挂在餐饮服务大类下）**，'
                 '不单独抓这一类，茶室会漏掉九成以上（成都锦江区一区即 600+ 家）→ **已单列**；\n'
                 '  ④ 080305「娱乐场所;游戏厅」同样是独立码，'
                 '藏在 080300 里靠名字筛会大量漏判 → **已单列**；\n'
                 '  ⑤ 桑拿/汗蒸/木桶浴在 071400 里与「洗浴中心」同现，'
                 '**先判业态、再判排除**（否则「大众桑拿洗浴」这类会被误杀）；\n'
                 '  ⑥ 名字同时含「茶」和「棋牌」的（茶楼棋牌室）**优先归茶室**。'),
        ('主体名称', '剥掉「(XX店)」「(总店)」等分支后缀后的名称。'
              '同一品牌的多家分店**未合并**（各店地址电话不同，合并会丢信息），'
              '按「主体名称」列筛选即可归拢。'),
        ('三级分类', '省 / 市 / 县 三级来自高德行政区划（GB/T 2260 六位 adcode）。'
                     '直辖市按「市」= 省级（如北京市-北京市）呈现。'),
        ('坐标', 'GCJ-02 火星坐标，**不是 WGS84**，与 GPS 数据叠加需先转换。'),
        ('★ 缺失电话', '没有电话的一律留空，**不做任何推测填充**。'
                       '省份差异大：广东 63%、河南 37%，越偏远越少。'),
        ('★ 数据性质', '高德 POI 是**底稿源**，不是官方名录：名称多为简称、'
                       '无统一社会信用代码、无官方办学编号。'
                       '对外发布「官方场所名录」必须用文旅/公安部门备案名录覆盖。'),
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
