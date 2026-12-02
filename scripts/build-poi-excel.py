#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
POI 数据 → Excel 表格（通用版）

把抓取器产出的 poi.jsonl 转成多 Sheet 的 Excel：
  - 主表：全部记录，带筛选、冻结首行、隔行底色
  - 分组表：按某个字段（如州市/区县/类型）分 Sheet
  - 统计表：各分组的数量、字段完整度
  - 说明表：数据来源、字段口径、合规提示

用法：
    python build-poi-excel.py --input var/poi/poi.jsonl --out 目录/xxx.xlsx \
        [--group-by city_name] [--sheet-prefix 州市] [--title 标题]

可选：
    --dedupe-by poi_id      按 POI_ID 去重（默认就去重）
    --dedupe-by name,adcode 按「名称+区县」去重（同一所多个 POI 合并成一条）
    --no-color              不给分类列上色
"""
import argparse
import collections
import json
import os
import sys

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    print('[FATAL] 缺 openpyxl：pip install openpyxl')
    sys.exit(1)


# ── 默认列定义（可按需改）────────────────────────────────────
DEFAULT_COLS = [
    ('序号', 7),
    ('名称', 42),
    ('类型', 30),
    ('分类码', 14),
    ('地址', 50),
    ('电话', 26),
    ('邮编', 10),
    ('官网', 24),
    ('经度', 12),
    ('纬度', 12),
    ('区县码', 12),
    ('POI_ID', 14),
]

THIN = Side(style='thin', color='D9D9D9')
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HDR_FILL = PatternFill('solid', fgColor='1F4E79')
HDR_FONT = Font(color='FFFFFF', bold=True, size=10)
ALT_FILL = PatternFill('solid', fgColor='F2F7FB')


def load_jsonl(path):
    rows = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def pick(r, *names, default=''):
    """按顺序取第一个存在且非空的字段"""
    for n in names:
        v = r.get(n)
        if v not in (None, '', [], {}):
            return v
    return default


def clean(v):
    # ★ 防公式注入：Excel 会把「=」开头的字符串当公式执行。
    #   实测遇到过地址以「=」开头 → 统一加前置单引号，Excel 里显示为纯文本。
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='poi.jsonl 路径')
    ap.add_argument('--out', required=True, help='输出 xlsx 路径')
    ap.add_argument('--group-by', default='', help='分组字段（如 city_name / county_name / typecode）')
    ap.add_argument('--sheet-prefix', default='分组', help='分组 Sheet 的名前缀（后面跟分组值）')
    ap.add_argument('--title', default='', help='说明表里写的标题')
    ap.add_argument('--dedupe-by', default='poi_id', help='去重依据，逗号分隔；空串表示不去重')
    ap.add_argument('--no-color', action='store_true')
    args = ap.parse_args()

    if not os.path.exists(args.input):
        print('[FATAL] 找不到输入文件: ' + args.input)
        sys.exit(1)

    rows = load_jsonl(args.input)
    print('【读入】%d 条' % len(rows))
    if not rows:
        print('[FATAL] 无数据')
        sys.exit(1)

    # ── 去重 ────────────────────────────────────────────────
    keys = [k.strip() for k in args.dedupe_by.split(',') if k.strip()]
    if keys:
        seen = set()
        uniq = []
        dup = 0
        for r in rows:
            k = tuple(clean(r.get(x)) for x in keys)
            if all(v == '' for v in k):
                k = (id(r),)
            if k in seen:
                dup += 1
                continue
            seen.add(k)
            uniq.append(r)
        rows = uniq
        print('【去重】按 %s → %d 条（去掉 %d 条重复）' % ('+'.join(keys), len(rows), dup))

    # ── 列名与取值 ──────────────────────────────────────────
    cols = list(DEFAULT_COLS)

    def get_name(r):   return pick(r, 'name', 'poi_name')
    def get_type(r):   return pick(r, 'type', 'poi_type')
    def get_tc(r):     return pick(r, 'typecode')
    def get_addr(r):   return pick(r, 'address', 'addr')
    def get_tel(r):    return pick(r, 'tel', 'telephone')
    def get_pc(r):     return pick(r, 'postcode')
    def get_web(r):    return pick(r, 'website')
    def get_lng(r):    return pick(r, 'lng')
    def get_lat(r):    return pick(r, 'lat')
    def get_ad(r):     return pick(r, 'adcode')
    def get_pid(r):    return pick(r, 'poi_id', 'id')

    getters = {
        '名称': get_name, '类型': get_type, '分类码': get_tc, '地址': get_addr,
        '电话': get_tel, '邮编': get_pc, '官网': get_web, '经度': get_lng,
        '纬度': get_lat, '区县码': get_ad, 'POI_ID': get_pid,
    }

    # 分组列插到最前（名称之前）
    if args.group_by:
        cols = ([('序号', 7), (args.group_by, 16)] + cols[1:])

    wb = Workbook()

    # ══ Sheet 1：主表 ══════════════════════════════════════
    ws = wb.active
    ws.title = '总表'
    ws.append([c[0] for c in cols])
    for i, (h, w) in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
        cell = ws.cell(row=1, column=i)
        cell.fill = HDR_FILL
        cell.font = HDR_FONT
        cell.alignment = Alignment(vertical='center', horizontal='center')
        cell.border = BORDER
    ws.freeze_panes = 'A2'
    ws.row_dimensions[1].height = 22

    group_vals = []
    for idx, r in enumerate(rows, start=1):
        vals = [idx]
        if args.group_by:
            gv = clean(r.get(args.group_by))
            group_vals.append(gv)
            vals.append(gv)
        for h, _ in cols:
            if h in ('序号', args.group_by):
                continue
            vals.append(getters.get(h, lambda x: x.get(h, ''))(r))
        ws.append(vals)

    # 样式：边框 + 隔行底色 + 坐标格式
    for r in range(2, ws.max_row + 1):
        for c in range(1, len(cols) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.alignment = Alignment(vertical='center')
            if r % 2 == 0:
                cell.fill = ALT_FILL
    for name in ('经度', '纬度'):
        if name in [c[0] for c in cols]:
            ci = [c[0] for c in cols].index(name) + 1
            for r in range(2, ws.max_row + 1):
                ws.cell(row=r, column=ci).number_format = '0.000000'
    ws.auto_filter.ref = 'A1:' + get_column_letter(len(cols)) + str(ws.max_row)
    print('【主表】%s → %d 行 × %d 列' % (ws.title, ws.max_row - 1, len(cols)))

    # ══ Sheet 2..N：分组表 ══════════════════════════════════
    if args.group_by and group_vals:
        groups = collections.OrderedDict()
        for gv, r in zip(group_vals, rows):
            groups.setdefault(gv, []).append(r)
        # Sheet 名去重 + 合法化
        used = set()
        for gv, lst in groups.items():
            base = (args.sheet_prefix + '-' + (gv or '未分类'))
            base = ''.join(ch for ch in base if ch not in '[]:*?/\\')[:31]
            name = base
            k = 1
            while name in used or name == '总表':
                suffix = '_%d' % k
                name = base[:31 - len(suffix)] + suffix
                k += 1
            used.add(name)

            s = wb.create_sheet(name)
            sub_cols = [c for c in cols if c[0] != args.group_by]
            s.append([c[0] for c in sub_cols])
            for i, (h, w) in enumerate(sub_cols, start=1):
                s.column_dimensions[get_column_letter(i)].width = w
                cell = s.cell(row=1, column=i)
                cell.fill = HDR_FILL
                cell.font = HDR_FONT
                cell.alignment = Alignment(vertical='center', horizontal='center')
                cell.border = BORDER
            for i, r in enumerate(lst, start=1):
                vals = [i]
                for h, _ in sub_cols:
                    if h == '序号':
                        continue
                    vals.append(getters.get(h, lambda x: x.get(h, ''))(r))
                s.append(vals)
            for rr in range(2, s.max_row + 1):
                for cc in range(1, len(sub_cols) + 1):
                    cell = s.cell(row=rr, column=cc)
                    cell.border = BORDER
                    cell.alignment = Alignment(vertical='center')
                    if rr % 2 == 0:
                        cell.fill = ALT_FILL
            s.freeze_panes = 'A2'
            s.auto_filter.ref = 'A1:' + get_column_letter(len(sub_cols)) + str(s.max_row)
        print('【分组】%d 个 Sheet（按 %s）' % (len(groups), args.group_by))

    # ══ 统计表 ═════════════════════════════════════════════
    ws2 = wb.create_sheet('统计')
    n = len(rows)
    has_tel = sum(1 for r in rows if get_tel(r))
    has_addr = sum(1 for r in rows if get_addr(r))
    has_pc = sum(1 for r in rows if get_pc(r))
    has_web = sum(1 for r in rows if get_web(r))
    ws2.append(['指标', '数量', '占比'])
    for i, w in enumerate([24, 12, 12], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
        cell = ws2.cell(row=1, column=i)
        cell.fill = HDR_FILL
        cell.font = HDR_FONT
        cell.border = BORDER
    ws2.append(['总记录数', n, '100.0%'])
    ws2.append(['有地址', has_addr, '%.1f%%' % (has_addr * 100.0 / max(n, 1))])
    ws2.append(['有电话', has_tel, '%.1f%%' % (has_tel * 100.0 / max(n, 1))])
    ws2.append(['有邮编', has_pc, '%.1f%%' % (has_pc * 100.0 / max(n, 1))])
    ws2.append(['有官网', has_web, '%.1f%%' % (has_web * 100.0 / max(n, 1))])
    ws2.append([])
    if args.group_by:
        ws2.append(['按' + args.group_by, '数量', '有电话'])
        for gv, lst in groups.items():
            ws2.append([gv or '未分类', len(lst),
                        sum(1 for r in lst if get_tel(r))])
    for rr in range(2, ws2.max_row + 1):
        for cc in range(1, 4):
            cell = ws2.cell(row=rr, column=cc)
            cell.border = BORDER
            if rr == 1:
                cell.fill = HDR_FILL
                cell.font = HDR_FONT
    print('【统计】已生成')

    # ══ 说明表 ═════════════════════════════════════════════
    ws3 = wb.create_sheet('说明')
    ws3.column_dimensions['A'].width = 20
    ws3.column_dimensions['B'].width = 96
    ws3.append(['字段', '说明'])
    for c in ('A1', 'B1'):
        ws3[c].fill = HDR_FILL
        ws3[c].font = HDR_FONT
        ws3[c].border = BORDER
    notes = [
        ('标题', args.title or 'POI 名录'),
        ('数据来源', '高德地图 POI 关键字搜索接口（restapi.amap.com/v3/place/text，extensions=all）'),
        ('采集方式', '按 6 位国标 adcode 逐个区县查询，每页 50 条，翻页至无数据；'
                     '内置归属校验（POI.adcode 必须等于目标区县，否则丢弃）'),
        ('记录总数', str(n)),
        ('有地址', '%d（%.1f%%）' % (has_addr, has_addr * 100.0 / max(n, 1))),
        ('有电话', '%d（%.1f%%）' % (has_tel, has_tel * 100.0 / max(n, 1))),
        ('去重方式', ('按 %s 去重' % '+'.join(keys)) if keys else '未去重'),
        ('★ 缺失字段', '没有电话/地址的一律留空，**不做任何推测填充**。'),
        ('★ 数据性质', '高德 POI 是**底稿源**，不是权威名录：'
                       '名称多为简称、无上下级隶属、无官方机构编码。'
                       '对外发布「官方名录」必须用甲方/主管部门名录覆盖。'),
        ('★ 合规', '高德服务条款不允许把 POI 数据批量落库后再对外分发。'
                   '内部使用需遵守高德开放平台服务条款。'),
        ('生成时间', __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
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

    # ── 保存 ────────────────────────────────────────────────
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    wb.save(out)
    print('\n【完成】' + out)
    print('  大小 %.1f MB ｜ Sheet %d 个'
          % (os.path.getsize(out) / 1024.0 / 1024.0, len(wb.sheetnames)))
    print('  Sheet 列表: ' + ' | '.join(wb.sheetnames[:12])
          + (' ...' if len(wb.sheetnames) > 12 else ''))


if __name__ == '__main__':
    main()
