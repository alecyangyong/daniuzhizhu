#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国 KTV / 酒吧 / 夜总会 等娱乐场所 → Excel（按省 / 市 / 县三级）

业主要的字段：**全称 · 详细地址 · 联系电话**（没有电话就留空），加省/市/县三级。
业态：KTV · 酒吧 · 酒馆 · 夜总会 · 练歌房 · 清吧 · 舞台 · 会所 · 俱乐部 · 舞厅

产出：
  Sheet「总表」        —— 全部记录，省/市/县三级 + 业态 + 全称 + 地址 + 电话
  Sheet「省-XXX」       —— 每个省一个
  Sheet「市-XXX-YYY」   —— 每个市一个
  Sheet「统计」         —— 分业态 / 分省 / 分市
  Sheet「说明」         —— 来源、字段口径、合规提示

用法：
    python build-national-ktv-excel.py --input ktv-classified.jsonl \
        --out 效果图/全国KTV酒吧会所名录.xlsx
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

# 业主点名的 10 类（顺序 = 展示顺序）
LTYPE_ORDER = [
    'KTV', '酒吧', '酒馆', '夜总会', '练歌房',
    '清吧', '舞台', '会所', '俱乐部', '舞厅',
    '棋牌室', '麻将馆', '桌游', '网吧', '游戏室',
]
LTYPE_COLOR = {
    'KTV': 'FFE8E8', '酒吧': 'E0F7FA', '酒馆': 'FFF4E5',
    '夜总会': 'F3E5F5', '练歌房': 'E3F2FD', '清吧': 'E8F4EA',
    '舞台': 'FFF8E1', '会所': 'E1F5FE', '俱乐部': 'E8EAF6',
    '舞厅': 'FCE4EC', '棋牌室': 'FDE9D9', '麻将馆': 'D7EEF8',
    '桌游': 'E4DFEC', '网吧': 'DDEBF7', '游戏室': 'F2DCDB',
}

MAIN_COLS = [
    ('序号', 7), ('省', 14), ('市', 20), ('县', 20), ('业态', 12),
    ('场所全称', 42), ('详细地址', 48), ('联系电话', 30),
    ('高德分类', 30), ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]
SUB_COLS = [
    ('序号', 7), ('县', 20), ('业态', 12),
    ('场所全称', 42), ('详细地址', 48), ('联系电话', 30),
    ('经度', 12), ('纬度', 12), ('POI_ID', 14),
]


def clean(v):
    """写入 Excel 前的单元格清洗

    ★ 防公式注入：Excel 会把「=」开头的字符串当公式执行。
    ★ 空数组归一：高德部分字段返回 `[]` 而不是空字符串，
      直接写入会让 Excel 里出现字面量 "[]"。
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
    """生成合法的 Sheet 名（Excel 限 31 字符，不能含 []:*?/\\）"""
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
            clean(r.get('ktv_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            clean(r.get('poi_type') or r.get('type')),
            cl, ct, clean(r.get('poi_id')),
        ]
    return [
        i, clean(r.get('province')), clean(r.get('city_name')), clean(r.get('county_name')),
        clean(r.get('ktv_type')),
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
            i, clean(r.get('county_name')), clean(r.get('ktv_type')),
            clean(r.get('poi_name') or r.get('name')),
            clean(r.get('address')), norm_tel(r.get('tel')),
            cl, ct, clean(r.get('poi_id')),
        ]
    return [
        i, clean(r.get('county_name')), clean(r.get('ktv_type')),
        clean(r.get('poi_name') or r.get('name')),
        clean(r.get('address')), norm_tel(r.get('tel')),
        lng, lat, clean(r.get('poi_id')),
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='ktv-classified.jsonl')
    ap.add_argument('--out', required=True)
    ap.add_argument('--title', default='全国KTV酒吧会所名录')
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
            if not r.get('is_ktv'):
                continue
            rows.append(r)
    print('【读入】%d 条 → 保留娱乐场所 %d 条（剔除 %d）'
          % (n_raw, len(rows), n_raw - len(rows)))
    if not rows:
        print('[FATAL] 无数据')
        sys.exit(1)

    rows.sort(key=lambda r: (r.get('province', ''), r.get('city_name', ''),
                             r.get('county_name', ''),
                             LTYPE_ORDER.index(r.get('ktv_type')) if r.get('ktv_type') in LTYPE_ORDER else 99,
                             r.get('poi_name') or ''))

    n = len(rows)
    has_addr = sum(1 for r in rows if r.get('address'))
    has_tel = sum(1 for r in rows if r.get('tel'))
    has_pc = sum(1 for r in rows if r.get('postcode'))
    has_web = sum(1 for r in rows if r.get('website'))
    n_subj = len(set(r.get('subject', '') for r in rows if r.get('subject')))
    n_priv = sum(1 for r in rows if r.get('is_private'))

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
                 ('有联系电话', has_tel), ('有邮编', has_pc), ('有官网', has_web),
                 ('民办标记', n_priv)]:
        ws2.append([k, v, '%.1f%%' % (v * 100.0 / max(n, 1))])

    ws2.append([])
    hdr(['按业态', '数量', '占比'])
    tc = collections.Counter(r.get('ktv_type', '') for r in rows)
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
        ('业态范围', 'KTV · 酒吧 · 酒馆 · 夜总会 · 练歌房 · 清吧 · 舞台 · 会所 · 俱乐部 · 舞厅 · '
                 '棋牌室 · 麻将馆 · 桌游 · 网吧 · 游戏室（共 15 类）'),
        ('数据来源', '高德地图 POI 关键字搜索接口（restapi.amap.com/v3/place/text，extensions=all）'),
        ('采集方式', '按全国 4030 个县级行政区（6 位国标 adcode）逐个查询，'
                     '8 个 typecode 中类（080301 夜总会 / 080302 KTV / 080303 迪厅 / '
                     '080304 酒吧 / 080305 游戏厅 / 080306 棋牌室 / 080308 网吧 / '
                     '080300 娱乐场所 / 080500 休闲场所 / 080501 游乐场）'
                     '+ 21 个关键词（KTV / 酒吧 / 酒馆 / 清吧 / 夜总会 / 练歌房 / 会所 / '
                     '俱乐部 / 舞厅 / 舞台 / 量贩 / 迪厅 / 夜店 / 演艺 / LiveHouse / '
                     '麻将馆 / 麻将室 / 麻将 / 桌游 / 棋牌室 / 游戏室）；'
                     '内置归属校验（POI 归属取请求区县 adcode，POI.adcode 前 4 位须与目标区县一致）'),
        ('记录总数', '%d 条（机构主体 %d 个）' % (n, n_subj)),
        ('有详细地址', '%d（%.1f%%）' % (has_addr, has_addr * 100.0 / max(n, 1))),
        ('有联系电话', '%d（%.1f%%）' % (has_tel, has_tel * 100.0 / max(n, 1))),
        ('有邮编 / 官网', '%d / %d' % (has_pc, has_web)),
        ('业态口径', '高德对其中 7 类有**专属 typecode**（实测确认）：\n'
                 '  080301 夜总会 · 080302 KTV · 080303 迪厅 → 舞厅 · 080304 酒吧 ·\n'
                 '  080305 游戏厅 → 游戏室 · 080306 棋牌室 · 080308 网吧；\n'
                 '  ★ 但「练歌房 / 清吧 / 酒馆 / 舞台 / 会所 / 俱乐部 / 舞厅 / 麻将馆 / '
                 '桌游 / 游戏室」**没有专属码**，'
                 '散落在 080300（娱乐场所兜底）/ 080500（休闲场所）等大类里 → **靠名称规则识别**；\n'
                 '  ★ 判定顺序：**先过排除闸门 → 再看 typecode → 最后名称规则**。\n'
                 '     排除闸门必须在最前面 —— 否则「阿尔法棋牌俱乐部」会被俱乐部规则先命中，'
                 '排除规则永远轮不到（实测 2.1 万 → 3,101 条）。'),
        ('已排除的干扰项', '① 美容美发类会所（养生会所/美容会所/养发会馆）\n'
                     '② 棋牌/台球/麻将类俱乐部会所（属棋牌室业态）\n'
                     '③ 桌游/电竞/健身/密室类俱乐部（属桌游或别的业态）\n'
                     '④ Barbershop 理发店（英文 bar 是「理发店」后缀，不是酒吧）\n'
                     '⑤ 洗浴/足疗/度假类会所\n'
                     '⑥ 「吧台球厅」之类台球室误判\n'
                     '⑦ 麻将机销售/维修店（卖机器的，不是场所）'),
        ('电话口径', '没有电话的一律留空，**不做任何推测填充**。'
                 '省份差异大：广东最高、偏远省份明显偏低。'),
        ('三级分类', '省 / 市 / 县 三级来自高德行政区划（GB/T 2260 六位 adcode）。'
                     '直辖市按「市」= 省级（如北京市-北京市）呈现。'),
        ('坐标', 'GCJ-02 火星坐标，**不是 WGS84**，与 GPS 数据叠加需先转换。'),
        ('★ 数据性质', '高德 POI 是**底稿源**，不是官方名录：名称多为简称、'
                       '无统一社会信用代码、无官方经营许可编号。'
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
