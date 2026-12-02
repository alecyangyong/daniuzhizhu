'use strict';
/* =============================================================================
 * 高德 POI 分类抓取器（通用）
 * -----------------------------------------------------------------------------
 * 支持两种抓取方式，可组合：
 *   A. **按 typecode 抓**（--types）：高德中类/细分码，逐码逐区县查
 *   B. **按关键词抓**（--keywords）：逐关键词逐区县查（兜底 typecode 漏掉的）
 *
 * 两者都要，因为高德的分类粒度常常不够：
 *   · 071400「生活服务;洗浴推拿场所;洗浴推拿场所」—— 足疗/按摩/桑拿/汗蒸/修脚全在这一类，没有细分码
 *   · 071100「生活服务;美容美发店;美容美发店」—— 美容/美发也没有细分码
 *   · 080300 娱乐场所 —— 茶室也没有细分码（只在兜底里）
 *   · 「养生馆」「修脚店」很多**根本没被标成 071400**，靠 typecode 会漏 → 必须关键词补
 *
 * ★ 归属与校验（沿用抓派出所时验证过的三条，实测串市 0 条）：
 *   ① 归属 = **请求的区县 adcode**（不是 POI 的 adcode）—— 挂到正确的区县节点
 *   ② 校验 = **市码一致**：POI.adcode 前 4 位 == 目标区县前 4 位
 *   ③ 校验 = **citylimit 未失效**：返回的 POI 跨多个 cityname → 整批丢弃
 *      （高德不认的码会返回全国结果）
 *
 * 用法：
 *   node fetch-poi-by-type.js --counties c.csv --types 071100,071400 \
 *        --keywords 养生馆,修脚 --out var/xxx [--concurrency 12] [--limit N]
 *
 *   --counties  CSV 需含 adcode 列（可选 name / city_name / province）
 *   --types     高德分类码，逗号分隔
 *   --keywords  关键词，逗号分隔（每个关键词单独查一次）
 *   --maxPage   每个组合最多翻几页（默认 10，即最多 500 条）
 * ============================================================================= */
const fs = require('fs');
const path = require('path');
const https = require('https');

const argv = process.argv.slice(2);
const arg = (k, d) => {
  const hit = argv.find((a) => a === `--${k}` || a.startsWith(`--${k}=`));
  if (!hit) return d;
  const i = argv.indexOf(hit);
  return hit.includes('=') ? hit.split('=').slice(1).join('=') : (argv[i + 1] ?? d);
};

const AMAP_KEY = process.env.AMAP_KEY || arg('key', '911f324142b11603572a1251d16f0c71');
const OUT = arg('out', path.join(__dirname, '..', 'var', 'poi-out'));
const COUNTIES = arg('counties', '');
const TYPES = String(arg('types', '')).split(',').map((x) => x.trim()).filter(Boolean);
const KEYWORDS = String(arg('keywords', '')).split(',').map((x) => x.trim()).filter(Boolean);
const CONCURRENCY = Math.max(1, Number(arg('concurrency', '12')));
const GAP = Math.max(0, Number(arg('gap', '40')));
const PAGE_SIZE = 50;
const MAX_PAGE = Math.max(1, Number(arg('maxPage', '10')));
const LIMIT = Number(arg('limit', '0'));

/* ---------------------------------------------------------------- 清单 */
function readCounties(file) {
  const txt = fs.readFileSync(file, 'utf8').replace(/^﻿/, '');
  const lines = txt.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const head = lines[0].split(',').map((h) => h.replace(/"/g, '').trim());
  const iAd = head.indexOf('adcode');
  const iName = head.indexOf('name');
  const iCity = head.indexOf('city_name');
  const iProv = head.indexOf('province');
  if (iAd < 0) throw new Error('CSV 必须有 adcode 列，实际表头: ' + head.join(','));
  return lines.slice(1).map((l) => {
    const c = l.split(',').map((x) => x.replace(/"/g, '').trim());
    return {
      adcode: c[iAd],
      name: iName >= 0 ? (c[iName] || '') : '',
      city_name: iCity >= 0 ? (c[iCity] || '') : '',
      province: iProv >= 0 ? (c[iProv] || '') : '',
    };
  }).filter((r) => r.adcode);
}

/* ---------------------------------------------------------------- HTTP */
function httpGet(url) {
  return new Promise((resolve) => {
    const mod = String(url).indexOf('https:') === 0 ? https : require('http');
    const req = mod.get(url, {
      headers: {
        'Referer': 'https://www.amap.com/',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120',
      },
    }, (res) => {
      let b = '';
      res.on('data', (d) => { b += d; });
      res.on('end', () => {
        try { resolve(JSON.parse(b)); } catch (e) { resolve(null); }
      });
    });
    req.on('error', () => resolve(null));
    req.setTimeout(25000, () => { req.destroy(); resolve(null); });
  });
}

/** 查一个区县的一种组合（typecode 或 keyword），翻页 */
async function query(cityAdcode, types, keyword) {
  const all = [];
  let count = 0;
  for (let page = 1; page <= MAX_PAGE; page++) {
    const u = 'https://restapi.amap.com/v3/place/text'
      + '?platform=JS&s=rsv3&logversion=2.0&key=' + AMAP_KEY + '&sdkversion=2.3.5.13'
      + '&city=' + encodeURIComponent(cityAdcode)
      + (types ? '&types=' + encodeURIComponent(types) : '')
      + '&page=' + page + '&offset=' + PAGE_SIZE
      + '&extensions=all&citylimit=true&children=&language=zh_cn'
      + '&type_=KEYWORD&antiCrab=true&keywords=' + encodeURIComponent(keyword || '');
    const d = await httpGet(u);
    if (!d || d.status !== '1') break;
    count = d.count || count;
    const pois = d.pois || [];
    if (!pois.length) break;
    all.push(...pois);
    if (pois.length < PAGE_SIZE) break;
    if (all.length >= 600) break;
  }
  return { pois: all, count: count };
}

/** 抓一个区县的全部组合 */
async function fetchCounty(c) {
  const out = [];
  const seen = new Set();
  const jobs = [];
  for (const t of TYPES) jobs.push({ types: t, keyword: '' });
  for (const k of KEYWORDS) jobs.push({ types: '', keyword: k });

  for (const job of jobs) {
    const r = await query(c.adcode, job.types, job.keyword);
    if (!r.pois.length) continue;
    /* ③ citylimit 失效检测：**按 typecode 查时**跨多个城市 → 整批丢弃
     *   （高德不认的码会返回全国结果，如 110120 → 1000 条跨 40 市）
     *   但**按关键词查时不能整批丢** —— 关键词宽了（如「按摩」）本来就会跨市，
     *   整批丢等于白抓。关键词查询统一靠下面的市码逐条过滤。
     */
    if (job.types) {
      const cityNames = new Set(r.pois.map((p) => p.cityname || '').filter(Boolean));
      if (cityNames.size > 1) continue;
    }
    /* ② 市码一致校验（逐条） */
    const wantCity = String(c.adcode).slice(0, 4);
    for (const p of r.pois) {
      const pad = String(p.adcode || '');
      if (pad && pad.slice(0, 4) !== wantCity) continue;
      const id = p.id || (p.name + '|' + pad);
      if (seen.has(id)) continue;
      seen.add(id);
      let lng = '', lat = '';
      const loc = String(p.location || '');
      if (loc.indexOf(',') > 0) { lng = loc.split(',')[0]; lat = loc.split(',')[1]; }
      out.push([
        c.adcode, c.name, c.city_name, c.province,
        p.name || '', p.address || '', lng, lat,
        pad, p.cityname || '', p.typecode || '', p.type || '',
        p.tel || '', p.id || '', 'AMAP',
        job.types ? ('type:' + job.types) : ('kw:' + job.keyword),
        new Date().toISOString().slice(0, 10),
      ]);
    }
  }
  return out;
}

/* ---------------------------------------------------------------- main */
(async () => {
  if (!COUNTIES) { console.error('[FATAL] 缺 --counties'); process.exit(1); }
  if (!TYPES.length && !KEYWORDS.length) { console.error('[FATAL] 缺 --types 或 --keywords'); process.exit(1); }
  let counties = readCounties(COUNTIES);
  if (LIMIT) counties = counties.slice(0, LIMIT);

  fs.mkdirSync(OUT, { recursive: true });
  const jsonl = path.join(OUT, 'poi.jsonl');
  const csv = path.join(OUT, 'poi.csv');
  const stateFile = path.join(OUT, '_state.json');
  let state = { done: {} };
  try { state = JSON.parse(fs.readFileSync(stateFile, 'utf8')); } catch (e) { /* 新目录 */ }
  if (!state.done) state.done = {};
  if (!fs.existsSync(jsonl)) {
    fs.writeFileSync(jsonl, '', 'utf8');
    fs.writeFileSync(csv, 'adcode,county_name,city_name,province,poi_name,address,lng,lat,poi_adcode,city,typecode,poi_type,tel,poi_id,source,query_by,fetched_at\n', 'utf8');
  }

  let todo = counties.filter((c) => !state.done[c.adcode]);
  console.log('【清单】' + counties.length + ' 个区县，待抓 ' + todo.length);
  console.log('【方式】typecode: ' + (TYPES.join(',') || '无') + ' ｜ keyword: ' + (KEYWORDS.join(',') || '无'));
  if (!todo.length) { console.log('【完成】全部已抓'); return; }

  const t0 = Date.now();
  let idx = 0, total = 0;
  const empty = [];

  async function worker() {
    while (true) {
      const i = idx++;
      if (i >= todo.length) break;
      const c = todo[i];
      const rows = await fetchCounty(c);
      if (rows.length) {
        fs.appendFileSync(jsonl, rows.map((b) => JSON.stringify({
          adcode: b[0], county_name: b[1], city_name: b[2], province: b[3],
          poi_name: b[4], address: b[5], lng: b[6], lat: b[7],
          poi_adcode: b[8], city: b[9], typecode: b[10], poi_type: b[11],
          tel: b[12], poi_id: b[13], source: b[14], query_by: b[15], fetched_at: b[16],
        })).join('\n') + '\n');
        fs.appendFileSync(csv, rows.map((b) => b.map((x) => {
          const s = String(x == null ? '' : x);
          return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
        }).join(',')).join('\n') + '\n');
        total += rows.length;
      } else empty.push(c.adcode);
      state.done[c.adcode] = rows.length;
      const n = Object.keys(state.done).length;
      if (n % 100 === 0) {
        fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');
        const el = (Date.now() - t0) / 1000;
        const rate = n / el;
        console.log('  [' + n + '/' + counties.length + '] ' + c.adcode + ' → ' + rows.length +
          ' 条 ｜ 累计 ' + total + ' ｜ ' + rate.toFixed(1) + ' 区/秒 ｜ 剩余约 ' +
          Math.ceil((todo.length - n) / Math.max(rate, 0.01)) + ' 秒');
      }
      if (GAP) await new Promise((r) => setTimeout(r, GAP));
    }
  }

  const ws = [];
  for (let i = 0; i < CONCURRENCY; i++) ws.push(worker());
  await Promise.all(ws);
  fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8');

  console.log('\n【完成】' + Object.keys(state.done).length + ' 个区县，' + total + ' 条，耗时 ' +
    ((Date.now() - t0) / 1000).toFixed(1) + ' 秒');
  console.log('  空结果区县: ' + empty.length + ' 个');
  console.log('  输出: ' + jsonl + ' / ' + csv);
  /* ★ 全失败闸门：与 amap-poi-fetch.js 同口径 */
  const doneCount = Object.keys(state.done).length;
  if (doneCount > 0 && total === 0) {
    console.error('FATAL 所有区县均未抓到 POI——拒绝以成功状态结束');
    process.exit(2);
  }
  if (doneCount > 0 && empty.length / doneCount > 0.5) {
    console.error('FATAL 空结果区县占比 ' + (100 * empty.length / doneCount).toFixed(1)
      + '% > 50%，拒绝以成功状态结束');
    process.exit(3);
  }
})().catch((e) => { console.error('FATAL', e); process.exit(1); });
