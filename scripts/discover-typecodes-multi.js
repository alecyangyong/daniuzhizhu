'use strict';
/* =============================================================================
 * 大类 → 细分码全树探测器（多城市交叉采样版）
 * -----------------------------------------------------------------------------
 * 为什么不能只用 discover-typecodes.js：
 *   ① 高德 types 查询**必须用县级 adcode**（city=110100 市级 → count=0）
 *   ② 单一城市的样本会漏掉「该城市没有的业态」
 *      例：060000 餐饮 → 茶艺馆 050600 在北京城区密，但在多数城市
 *          茶艺馆量小 → 单一城市采样会漏掉
 *   → 本脚本用**多个不同量级的城市**交叉采样，把细分码取并集
 *
 * 用法：
 *   node discover-typecodes-multi.js --type 050000 --city 110101,310101,440103,510107,530103
 *   node discover-typecodes-multi.js --type 080000 --city ... --pages 10 --json
 * ============================================================================= */
const https = require('https');

const argv = process.argv.slice(2);
function arg(k, d) {
  const hit = argv.find((a) => a === `--${k}` || a.startsWith(`--${k}=`));
  if (!hit) return d;
  const i = argv.indexOf(hit);
  return hit.includes('=') ? hit.split('=').slice(1).join('=') : (argv[i + 1] ?? d);
}
const KEY = process.env.AMAP_KEY || arg('key', '911f324142b11603572a1251d16f0c71');
const TYPE = arg('type', '');
const CITIES = String(arg('city', '110101,310101,440103,510107,530103')).split(',').map(s => s.trim()).filter(Boolean);
const PAGES = Math.max(1, Number(arg('pages', '8')));
const OFFSET = Math.min(50, Number(arg('offset', '50')));
const AS_JSON = argv.includes('--json');

function httpGet(urlStr) {
  return new Promise((resolve) => {
    const req = https.get(urlStr, {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120',
        'Referer': 'https://www.amap.com/',
      },
    }, (res) => {
      let b = '';
      res.on('data', (d) => { b += d; });
      res.on('end', () => { try { resolve(JSON.parse(b)); } catch (e) { resolve(null); } });
    });
    req.on('error', () => resolve(null));
    req.setTimeout(25000, () => { req.destroy(); resolve(null); });
  });
}

function buildUrl(city, type, page) {
  return 'https://restapi.amap.com/v3/place/text'
    + '?platform=JS&s=rsv3&logversion=2.0&key=' + KEY + '&sdkversion=2.3.5.13'
    + '&city=' + encodeURIComponent(city)
    + (type ? '&types=' + encodeURIComponent(type) : '')
    + '&page=' + page + '&offset=' + OFFSET
    + '&extensions=all&citylimit=true&children=&language=zh_cn'
    + '&type_=KEYWORD&antiCrab=true&keywords=';
}

(async () => {
  const seen = new Map();   // typecode -> {type, n, sample}
  let claims = 0;
  for (const city of CITIES) {
    for (let pi = 1; pi <= PAGES; pi++) {
      const d = await httpGet(buildUrl(city, TYPE, pi));
      if (!d || d.status !== '1') break;
      const pois = d.pois || [];
      if (!pois.length) break;
      for (const p of pois) {
        const raw = String(p.typecode || '');
        if (!raw) continue;
        /* typecode 可能是**多值组合**（"050600|080300"）→ 逐个登记 */
        for (const tc of raw.split('|')) {
          const code = tc.trim();
          if (!code) continue;
          if (!seen.has(code)) seen.set(code, { typecode: code, type: p.type || '', n: 0, sample: p.name || '' });
          seen.get(code).n++;
        }
      }
      claims = Math.max(claims, Number(d.count) || 0);
      if (pois.length < OFFSET) break;
      await new Promise((r) => setTimeout(r, 250));
    }
    process.stdout.write('  ' + city + ' 采完，累计细分码 ' + seen.size + ' 个\r');
  }
  console.log('');

  const list = [...seen.values()].sort((a, b) => a.typecode.localeCompare(b.typecode));
  if (AS_JSON) {
    console.log(JSON.stringify({ big_type: TYPE, cities: CITIES, sub_types: list }, null, 1));
  } else {
    console.log('=== ' + (TYPE || '全部') + ' 的细分码（' + list.length + ' 个）===');
    for (const v of list) {
      console.log('  ' + v.typecode.padEnd(9) + ' ' + String(v.n).padStart(5) + '  ' + (v.type || '').slice(0, 44).padEnd(46) + ' 例:' + (v.sample || '').slice(0, 16));
    }
    console.log('\ntype 列表：\n' + list.map((v) => v.typecode).join(','));
  }
})().catch((e) => { console.error('FATAL', e); process.exit(1); });
