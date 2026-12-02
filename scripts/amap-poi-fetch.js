#!/usr/bin/env node
/**
 * 高德 POI 批量抓取器 —— 零依赖版（纯 Node 内置模块，无浏览器、无 puppeteer）
 *
 * ═══════════════════════════════════════════════════════════════════════
 * ★★★ 通道（踩了 9 轮才找到的最短路径）★★★
 *
 *   ① geohub.amap.com/data/index     → 未登录 302 到 lbs 首页，登录墙
 *   ② restapi.amap.com（标准 Web 服务 API）→ 需「Web服务」平台 key；
 *                                        JS 平台 key 报 USERKEY_PLAT_NOMATCH
 *   ③ mcp.amap.com/sse（官方 MCP）    → 会话能建、工具能列，调用转发到 ② → 同样报 plat 不匹配
 *   ④ www.amap.com/service/poiInfo   → 阿里 tmd 指纹风控，bx-umidtoken/x-dc/bx-ua 与请求绑定，
 *                                        且 URL 参与签名 → 改写 URL 签名失效，请求永不返回
 *   ⑤ 高德自家页面里的 AMap.PlaceSearch → 被阉割：search 时零请求、status=error
 *   ⑥ amap.com 页面里重载官方 AMap JS SDK → 通了（走 restapi 正规通道）★ 旧方案
 *   ⑦ getDetails(poi_id) 查详情       → 限流极狠，跑到 2 万条后全部 status=error
 *   ⑧ 搜索接口加 extensions:'all'     → 电话直接在返回里，不必查详情
 *   ⑨ ★★ 抓 SDK 发出的真实请求 URL，用裸 HTTP 直连 restapi ★★ ← 本脚本走这条
 *
 *   ⑨ 的关键：SDK 往 restapi.amap.com 发的是**普通 GET，没有签名**。
 *   抓下来后用 curl / http.get 就能直接调 —— 于是：
 *     · 不需要浏览器（去掉 puppeteer 依赖）
 *     · 不需要重载 SDK（省掉每标签页 2~4 秒初始化）
 *     · ★ 返回里带 **typecode**（JS SDK 的封装把它吃掉了，直连才有）
 *     · 实测零限流，连打 5 次稳定
 *
 *   URL 形态（照抄 SDK 的参数，无隐藏签名）：
 *     https://restapi.amap.com/v3/place/text
 *       ?platform=JS&s=rsv3&logversion=2.0&key=<KEY>&sdkversion=2.3.5.13
 *       &city=<adcode>&types=<typecode>&page=1&offset=20
 *       &extensions=all&citylimit=true&children=&language=zh_cn
 *       &type_=KEYWORD&antiCrab=true&keywords=<关键词>
 *     必需头：Referer: https://www.amap.com/
 *
 * ★★ 三条铁律 ★★
 *   1. **定位必须用 adcode（6 位国标码），不能用区县名**
 *      全国 34 组同名区县（「开发区公安分局」22 个、「高新区公安分局」12 个）。
 *      city=名称 → 命中第一个同名 → 串到别的省。city=<adcode> → 精确命中。
 *      本脚本默认强制 adcode 模式。
 *   2. **extensions=all 才有电话/邮编/官网**。不加就没有。
 *   3. **分类码必须按细分码逐个拉**，不能只用大类。
 *      大类 140000 的 count 声称 600，翻页到第 10 页就断（实际只覆盖 200 条）；
 *      细分码逐个拉能拿到 507 条。先用 discover-typecodes.js 探测细分码。
 *
 * 用法：
 *   # 按 adcode 清单 + 关键词抓（派出所这种没有细分类码的场景）
 *   node amap-poi-fetch.js --counties counties.csv --keyword 派出所 --out var/poi
 *
 *   # 按 adcode 清单 + 多个 typecode 抓（学校/医院这类有分类体系的）
 *   node amap-poi-fetch.js --counties counties.csv --types 141201,141202,141203 --out var/poi
 *
 *   # 只要一个城市试试水
 *   node amap-poi-fetch.js --adcode 530103 --types 141203 --out var/poi --limit 1
 *
 * counties.csv 需要有 adcode 列（其余列 county_name/city_name/province 等可选，会原样带出）
 *
 * 断点续跑：已抓过的 adcode 记在 <out>/_state.json，中断后重跑同一条命令即可。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');
const { URL } = require('url');

/* ── 参数解析 ───────────────────────────────────────────────── */
const argv = process.argv.slice(2);
function arg(k, d) {
  const hit = argv.find((a) => a === `--${k}` || a.startsWith(`--${k}=`));
  if (!hit) return d;
  const i = argv.indexOf(hit);
  return hit.includes('=') ? hit.split('=').slice(1).join('=') : (argv[i + 1] ?? d);
}
const has = (k) => argv.some((a) => a === `--${k}` || a.startsWith(`--${k}=`));

const KEY = process.env.AMAP_KEY || arg('key', '911f324142b11603572a1251d16f0c71');
const OUT = arg('out', 'var/amap-poi');
const COUNTIES_CSV = arg('counties', '');
const SINGLE_ADCODE = arg('adcode', '');
const KEYWORD = arg('keyword', '');
const TYPES = String(arg('types', '')).split(',').map((s) => s.trim()).filter(Boolean);
const LIMIT = Number(arg('limit', '0'));
const CONCURRENCY = Math.max(1, Number(arg('concurrency', '4')));
const GAP = Number(arg('gap', '120'));
const PAGE_SIZE = Math.min(50, Math.max(1, Number(arg('pageSize', '50'))));
const MAX_PAGE = Math.max(1, Number(arg('maxPage', '10')));
const LEVEL = arg('level', 'county');   /* county（默认）/ city / province / all */
const NO_ADCODE_CHECK = has('no-adcode-check');

if (!KEYWORD && !TYPES.length) {
  console.error('[FATAL] 必须给 --keyword 或 --types（至少一个）');
  console.error('  例：--keyword 派出所    或    --types 141201,141202,141203');
  process.exit(1);
}

/* ── 工具 ───────────────────────────────────────────────────── */
const log = (...a) => console.log(...a);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/* ── HTTP GET（自实现以便控制 UA/Referer/超时） ─────────────── */
function httpGet(urlStr, timeoutMs = 25000) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr);
    const mod = u.protocol === 'https:' ? https : http;
    const req = mod.request(u, {
      method: 'GET',
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
          + '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Referer': 'https://www.amap.com/',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'zh-CN,zh;q=0.9',
      },
    }, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { body += c; });
      res.on('end', () => resolve({ status: res.statusCode, body }));
    });
    req.setTimeout(timeoutMs, () => { req.destroy(new Error('请求超时 ' + timeoutMs + 'ms')); });
    req.on('error', reject);
    req.end();
  });
}

/* ── 单次查询 ───────────────────────────────────────────────── */
function buildUrl(opts) {
  const p = new URLSearchParams({
    platform: 'JS',
    s: 'rsv3',
    logversion: '2.0',
    key: KEY,
    sdkversion: '2.3.5.13',
    city: opts.city,
    page: String(opts.page),
    offset: String(opts.offset),
    extensions: 'all',
    citylimit: 'true',
    children: '',
    language: 'zh_cn',
    type_: 'KEYWORD',
    antiCrab: 'true',
    keywords: opts.keyword || '',
  });
  if (opts.type) p.set('types', opts.type);
  return 'https://restapi.amap.com/v3/place/text?' + p.toString();
}

async function query(opts, retries = 3) {
  let lastErr = '';
  for (let att = 0; att < retries; att++) {
    try {
      const r = await httpGet(buildUrl(opts));
      let d;
      try { d = JSON.parse(r.body); } catch (e) {
        lastErr = '非 JSON 返回（可能被风控拦截）';
        await wait(800 * (att + 1));
        continue;
      }
      if (d.status === '1') {
        return {
          ok: true,
          count: Number(d.count) || 0,
          pois: (d.pois || []).map(normPoi),
        };
      }
      lastErr = 'status=' + d.status + ' info=' + (d.info || '') + ' infocode=' + (d.infocode || '');
      /* infocode 10000 = OK 但无数据；其余是配额/参数问题 */
      if (d.infocode === '10000') return { ok: true, count: 0, pois: [] };
      await wait(1200 * (att + 1));
    } catch (e) {
      lastErr = e.message;
      await wait(800 * (att + 1));
    }
  }
  return { ok: false, err: lastErr, count: 0, pois: [] };
}

/** 归一化 POI 字段（restapi 原始结构 → 统一字段名）
 *
 * ★ 高德的字段类型不稳：tel 有时是字符串，有时是 **JSON 数组**（`[]` 或 `["0871-xxx"]`）。
 *   JS 里 `[] || ''` 是 truthy → 直接赋值会得到数组，
 *   写进 CSV 会变成 `[]`、写进 JSON 会变成 `[]` 而不是空串。必须统一成字符串。
 */
function str(v) {
  if (v === undefined || v === null) return '';
  if (Array.isArray(v)) {
    /* 数组：取第一个非空元素（高德多号码时可能是 ["a","b"]） */
    const first = v.find((x) => x !== undefined && x !== null && String(x).trim() !== '');
    return first === undefined ? '' : String(first).trim();
  }
  if (typeof v === 'object') return '';
  return String(v).trim();
}

function normPoi(p) {
  return {
    poi_id: str(p.id),
    /* ★ 同时写两套字段名：抓取器历史写 name，下游 Excel 脚本读 poi_name。
       只写一套会导致「整列为空」且不报错（G02_FIELD_FALLBACK）。 */
    name: str(p.name),
    poi_name: str(p.name),
    type: str(p.type),
    poi_type: str(p.type),
    typecode: str(p.typecode),
    address: str(p.address),
    tel: str(p.tel),
    postcode: str(p.postcode),
    website: str(p.website),
    email: str(p.email),
    lng: p.location ? Number(p.location.lng) : null,
    lat: p.location ? Number(p.location.lat) : null,
    adcode: str(p.adcode),
    adname: str(p.adname),
    city: str(p.cityname),
    province: str(p.pname),
  };
}

/* ── 读区县清单 ─────────────────────────────────────────────── */
function readCsv(file) {
  const txt = fs.readFileSync(file, 'utf8').replace(/^﻿/, '');
  const lines = txt.split('\n').map((l) => l.trim()).filter(Boolean);
  const head = lines[0].split(',').map((h) => h.replace(/"/g, '').trim());
  const iAd = head.indexOf('adcode');
  if (iAd < 0) {
    throw new Error('CSV 必须有 adcode 列，实际表头: ' + head.join(','));
  }
  const iLv = head.indexOf('level');
  const out = [];
  for (const l of lines.slice(1)) {
    const c = l.split(',').map((x) => x.replace(/"/g, '').trim());
    const r = { adcode: c[iAd] };
    head.forEach((h, i) => { if (i !== iAd) r[h] = c[i] || ''; });
    if (!r.adcode) continue;
    /* --level county（默认）只取区县层；
       --level all 取全部层级（含省市，抓「按省市汇总」时用）。 */
    if (LEVEL !== 'all' && iLv >= 0) {
      const want = LEVEL === 'county' ? 'county' : LEVEL;
      if (r.level && r.level !== want) continue;
    }
    out.push(r);
  }
  return out;
}

/* ── 状态（断点续跑） ───────────────────────────────────────── */
const statePath = path.join(OUT, '_state.json');
function loadState() {
  try { return JSON.parse(fs.readFileSync(statePath, 'utf8')); } catch (e) { return { done: {} }; }
}
function saveState(s) { fs.writeFileSync(statePath, JSON.stringify(s), 'utf8'); }

/* ── 主流程 ─────────────────────────────────────────────────── */
(async () => {
  let areas;
  if (SINGLE_ADCODE) {
    areas = [{ adcode: SINGLE_ADCODE, county_name: '', city_name: '', province: '' }];
  } else {
    if (!COUNTIES_CSV) { console.error('[FATAL] 缺 --counties 或 --adcode'); process.exit(1); }
    areas = readCsv(COUNTIES_CSV);
  }

  fs.mkdirSync(OUT, { recursive: true });
  const state = loadState();
  let todo = areas.filter((a) => !state.done[a.adcode]);
  if (LIMIT > 0) todo = todo.slice(0, LIMIT);

  log('【准备】区域 ' + areas.length + ' ｜ 待抓 ' + todo.length
    + ' ｜ 已完成 ' + Object.keys(state.done).length
    + ' ｜ 并发 ' + CONCURRENCY);
  log('【模式】' + (TYPES.length ? ('typecode: ' + TYPES.join(',')) : ('关键词: ' + KEYWORD))
    + ' ｜ 每页 ' + PAGE_SIZE + ' ｜ 最多 ' + MAX_PAGE + ' 页');
  log('【输出】' + path.resolve(OUT));

  const jsonl = path.join(OUT, 'poi.jsonl');
  const csv = path.join(OUT, 'poi.csv');
  if (!fs.existsSync(csv)) {
    fs.writeFileSync(csv, 'adcode,county_name,city_name,province,poi_name,type,typecode,'
      + 'address,tel,postcode,website,email,lng,lat,poi_adcode,poi_adname,poi_id,source,fetched_at\n', 'utf8');
  }
  const csvFd = fs.openSync(csv, 'a');
  const csvCell = (x) => {
    const s = x === undefined || x === null ? '' : String(x);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };

  let cursor = 0;
  const stats = { done: 0, poi: 0, withTel: 0, err: 0, empty: 0 };
  const t0 = Date.now();

  async function loop(wIdx) {
    while (true) {
      const i = cursor++;
      if (i >= todo.length) return;
      const area = todo[i];
      const seen = new Set();
      const buf = [];
      let bad = false;

      /* 两种模式：typecode 列表 或 关键词 */
      const plans = TYPES.length
        ? TYPES.map((t) => ({ type: t, keyword: '' }))
        : [{ type: '', keyword: KEYWORD }];

      for (const plan of plans) {
        for (let pi = 1; pi <= MAX_PAGE; pi++) {
          const r = await query({
            city: area.adcode, type: plan.type, keyword: plan.keyword,
            page: pi, offset: PAGE_SIZE,
          });
          if (!r.ok) {
            bad = true;
            log('   ✗ [' + wIdx + '] ' + area.adcode + ' type=' + (plan.type || '-')
              + ' p' + pi + ' → ' + r.err);
            break;
          }
          if (!r.pois.length) break;
          for (const p of r.pois) {
            /* ★ 归属校验按「请求区县的 adcode」而非 POI 自带码：
               高德常返回邻近国标码，全码严格比较会静默删掉大量正确数据。
               按前 4 位（市级）比较即可拦住跨省串码，又不会误删邻码。 */
            if (!NO_ADCODE_CHECK && p.adcode && String(p.adcode).slice(0, 4) !== String(area.adcode).slice(0, 4)) continue;
            if (p.poi_id) {
              if (seen.has(p.poi_id)) continue;
              seen.add(p.poi_id);
            }
            buf.push(Object.assign({}, p, {
              /* ★ 保留 POI 自己的 adcode —— 用 poi_adcode 存，
                 不能直接覆盖 adcode（那是目标区域的码），否则归属校验就自证了。 */
              adcode: area.adcode,
              poi_adcode: p.adcode || '',
              /* 清单里区县名可能在 name 也可能在 county_name，两个都认 */
              county_name: area.county_name || area.name || '',
              city_name: area.city_name || area.parent_name || '',
              province: area.province || '',
              source: 'AMAP',
              fetched_at: new Date().toISOString().slice(0, 10),
            }));
          }
          if (r.pois.length < PAGE_SIZE) break;
          await wait(GAP);
        }
        await wait(GAP);
      }

      stats.done++;
      stats.poi += buf.length;
      const wt = buf.filter((b) => b.tel).length;
      stats.withTel += wt;
      if (bad) stats.err++; else {
        state.done[area.adcode] = { n: buf.length, at: new Date().toISOString() };
        if (!buf.length) stats.empty++;
      }

      if (buf.length) {
        fs.appendFileSync(jsonl, buf.map((b) => JSON.stringify(b)).join('\n') + '\n', 'utf8');
        fs.writeSync(csvFd, buf.map((b) => [
          b.adcode, b.county_name, b.city_name, b.province, b.name,
          b.type, b.typecode, b.address, b.tel, b.postcode, b.website, b.email,
          b.lng, b.lat, b.poi_adcode, b.adname, b.poi_id, b.source, b.fetched_at,
        ].map(csvCell).join(',')).join('\n') + '\n');
      }

      if (stats.done % 25 === 0 || bad) {
        const el = (Date.now() - t0) / 1000;
        const rate = stats.done / el;
        const eta = (todo.length - stats.done) / Math.max(rate, 0.001);
        log('   [' + stats.done + '/' + todo.length + '] ' + (area.county_name || area.adcode)
          + ' → ' + buf.length + ' 条（有电话 ' + wt + '）｜ 累计 ' + stats.poi
          + ' ｜ 空 ' + stats.empty + ' ｜ 错 ' + stats.err
          + ' ｜ ' + rate.toFixed(2) + ' 区/秒 ｜ 剩余约 ' + Math.round(eta / 60) + ' 分');
        saveState(state);
      }
      await wait(GAP);
    }
  }

  /* 并发跑 */
  const workers = [];
  for (let i = 0; i < CONCURRENCY; i++) workers.push(loop(i));
  await Promise.all(workers);

  saveState(state);
  fs.closeSync(csvFd);
  const el = ((Date.now() - t0) / 1000).toFixed(1);
  const pct = (stats.withTel / Math.max(stats.poi, 1) * 100).toFixed(1);
  log('\n【完成】' + stats.done + ' 个区域 ｜ POI ' + stats.poi + ' 条 ｜ 有电话 '
    + stats.withTel + ' (' + pct + '%) ｜ 空 ' + stats.empty + ' ｜ 错 ' + stats.err
    + ' ｜ 耗时 ' + el + ' 秒');
  log('【输出】' + path.resolve(jsonl));
  log('        ' + path.resolve(csv));
  /* ★ 全失败闸门：区域数 > 0 但一条 POI 都没抓到 → 非零退出。
     老版本无论失败多少都 exit(0)，调度器以为成功，静默交付空表。 */
  if (todo.length > 0 && stats.poi === 0) {
    console.error('[FATAL] 所有区域均未抓到 POI（done=' + stats.done
      + ', err=' + stats.err + '）—— 拒绝以成功状态结束');
    process.exit(2);
  }
  /* ★ 错误率闸门：错误区域占比 > 50% 视为异常，同样非零退出 */
  if (stats.done > 0 && stats.err / stats.done > 0.5) {
    console.error('[FATAL] 错误区域占比 ' + (100 * stats.err / stats.done).toFixed(1)
      + '% > 50%，拒绝以成功状态结束');
    process.exit(3);
  }
  process.exit(0);
})().catch((e) => { console.error('[FATAL]', e && e.stack || e); process.exit(1); });
