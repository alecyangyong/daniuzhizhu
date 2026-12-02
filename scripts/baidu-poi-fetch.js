'use strict';
/* =============================================================================
 * 百度地图 POI 抓取（浏览器驱动版）
 * -----------------------------------------------------------------------------
 * ★★ 为什么百度必须走浏览器，而高德可以裸调 ★★
 *   百度 web 端接口（qt=s 搜索 / qt=bd 行政区）都要求 **auth 签名**：
 *     · 签名由页面 JS 从会话 cookie 算出，**没有 Web 服务 key 的裸调路径**
 *     · 实测：裸调 qt=s → 返回 200 但 POI 数 0；裸调 qt=bd → count=0
 *     · 页面首个带签名的请求形如
 *         https://map.baidu.com/?qt=ssn&...&auth=af%3D...
 *   → 所以：百度通道 = **puppeteer 驱动浏览器**，在页面上下文里发请求（自动带签名）。
 *
 * ★ 与高德的差异（务必先读）：
 *   | 维度 | 高德 | 百度 |
 *   |---|---|---|
 *   | 通道 | 直连 fetch，无签名 | 必须浏览器会话 |
 *   | 坐标系 | GCJ-02 | **BD-09 墨卡托**（geo 字段）+ BD-09 经纬度 |
 *   | 邮编 | POI.postcode（**数组**且常为空） | **无邮编字段** |
 *   | 类型体系 | 完整 typecode 树 | std_tag 文本标签（"政府机构;公检法机构"） |
 *   | 地址完整度 | 常缺省市（"凤岗镇雁田路83号"） | **带完整省市区**（"广东省东莞市振兴路233号"） |
 *   | 批量速度 | 并发 6~16，百万级 | 单浏览器串行，**千级以内**适用 |
 *
 * ★ 什么时候用百度：
 *   ① 要**完整省市区地址链**（高德常缺）→ 用于按地址反查区县、拼完整地址
 *   ② 要**POI 详情**（uid / std_tag / 电话）
 *   ③ 交叉验证高德数据
 *   ★ 不要用百度做全国百万级抓取 —— 用高德。
 *
 * 用法：
 *   node baidu-poi-fetch.js --city 东莞 --keyword 派出所 --out var/baidu
 *   node baidu-poi-fetch.js --city 东莞 --keyword 派出所 --limit 50 --out var/baidu
 *   node baidu-poi-fetch.js --city 东莞 --keyword 派出所 --detail   # 带详情（慢）
 *
 * 依赖：puppeteer-core（用 NODE_PATH 或在本目录 npm i puppeteer-core）
 * ========================================================================== */
const path = require('path');
const fs = require('fs');

/* ── 找 puppeteer-core ── */
function loadPuppeteer() {
  const cands = [
    'puppeteer-core',
    process.env.PUPPETEER_CORE_PATH,
    'E:/workbuddyfile/天河水甲级管理平台/admin-server/node_modules/puppeteer-core',
  ].filter(Boolean);
  for (const c of cands) {
    try { return require(c); } catch (e) { /* next */ }
  }
  console.error('✗ 找不到 puppeteer-core。请先安装，或设环境变量 PUPPETEER_CORE_PATH 指向它。');
  process.exit(1);
}

const argv = process.argv.slice(2);
function arg(name, def) {
  const i = argv.indexOf('--' + name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : def;
}
const has = (name) => argv.includes('--' + name);

const CITY = arg('city', '');
const KEYWORD = arg('keyword', '');
const OUT = arg('out', 'var/baidu');
const LIMIT = parseInt(arg('limit', '30'), 10);
const DETAIL = has('detail');
const CHROME = process.env.CHROME_PATH
  || 'C:/Program Files/Google/Chrome/Application/chrome.exe';

/* 百度城市码（常用城市；其余用 --citycode 直接给）
 * ★ 百度城市码与高德 adcode **不是一回事**，别混用。
 *   获取办法：在 map.baidu.com 搜索框输入城市名 → 看 URL 里的 c= 参数。 */
const CITY_CODES = {
  北京: 131, 上海: 289, 天津: 332, 重庆: 132,
  广州: 257, 深圳: 340, 东莞: 119, 佛山: 158, 珠海: 140,
  杭州: 180, 南京: 315, 苏州: 224, 成都: 75, 武汉: 63,
  西安: 170, 郑州: 272, 长沙: 158, 昆明: 104, 合肥: 61,
  福州: 300, 南宁: 149, 海口: 125, 兰州: 100, 太原: 149,
  石家庄: 150, 济南: 153, 南昌: 163, 贵阳: 260, 沈阳: 167,
  长春: 218, 哈尔滨: 62, 大连: 167, 宁波: 180, 无锡: 224,
  温州: 180, 佛山: 158, 保定: 150, 唐山: 150, 烟台: 153,
  泉州: 300, 徐州: 315, 常州: 224, 潍坊: 153, 洛阳: 272,
  南通: 315, 扬州: 315, 盐城: 315, 桂林: 149, 三亚: 125,
  乌鲁木齐: 344, 拉萨: 366, 西宁: 127, 银川: 322, 呼和浩特: 32,
  哈尔滨2: 62, 秦皇岛: 150, 株洲: 158, 岳阳: 158, 赣州: 163,
};

/** 城市名归一（去掉「市/省/自治区」后缀，便于「东莞」匹配「东莞市」） */
function cityKey(name) {
  return String(name || '').trim().replace(/(特别行政区|自治区|省|市)$/, '');
}
function lookupCityCode(name) {
  const k = cityKey(name);
  if (CITY_CODES[k] !== undefined) return CITY_CODES[k];
  /* 模糊：包含匹配 */
  for (const c of Object.keys(CITY_CODES)) {
    if (cityKey(c) === k) return CITY_CODES[c];
  }
  return null;
}

/* ★★★ 坐标：百度 POI 搜索结果**只给墨卡托（BD09MC）**，本脚本**不输出经纬度** ★★★
 *
 *   为什么不做（2026-11-11 实测，两次都错）：
 *   · 百度 geo 形如 "1|12668272.46,2620558.27;..."，是 **BD09MC**（百度自定义投影），
 *     **不是**标准 Web 墨卡托 —— 用标准墨卡托反算，纬度会差 **0.14°（约 15 公里）**
 *   · 页面里的 `BMap.Project.convertMC2LL` 是**空壳**（返回 {lat:0,lng:0}）
 *   · `BMap.Project.MCBAND/MC2LL` 常量能取到，但**分带选取的算法手搓两次都不对**
 *     → 投影公式**不手抄**，抄错就是差 15 公里且看不出来
 *
 *   → 结论：**坐标一律用高德**（GCJ-02 直接可用）。
 *     本脚本的价值是百度独有的**信息字段**，不是坐标。
 *
 *   参考：百度官方常量（BMap.Project.MCBAND/MC2LL）已被实测取到并留存，
 *   若要接 BD09MC 反算，**必须用百度自己的算法实现**，不要套标准墨卡托公式。
 */

/** 从百度的 geo 字段解出墨卡托坐标（BD09MC，仅供后续研究/自行换算用） */
function parseMc(geo) {
  if (!geo) return null;
  const m = String(geo).match(/1\|(-?[\d.]+),(-?[\d.]+)/);
  if (!m) return null;
  return { x: parseFloat(m[1]), y: parseFloat(m[2]) };
}

/** BD-09 → GCJ-02（若你手上有 BD09 经纬度，用这个对齐高德） */
function bd09ToGcj02(bdLng, bdLat) {
  const x = bdLng - 0.0065, y = bdLat - 0.006;
  const z = Math.sqrt(x * x + y * y) - 0.00002 * Math.sin(y * Math.PI * 3000 / 180);
  const theta = Math.atan2(y, x) - 0.000003 * Math.cos(x * Math.PI * 3000 / 180);
  return { lng: z * Math.cos(theta), lat: z * Math.sin(theta) };
}

async function main() {
  if (!CITY || !KEYWORD) {
    console.error('用法：node baidu-poi-fetch.js --city 东莞 --keyword 派出所 [--out var/baidu] [--limit 30] [--detail]');
    process.exit(1);
  }
  const cityCode = parseInt(arg('citycode', '0'), 10) || lookupCityCode(CITY);
  if (!cityCode) {
    console.error('✗ 未知城市「' + CITY + '」。已知：' + Object.keys(CITY_CODES).slice(0, 15).join('、') + ' …');
    console.error('  → 或用 --citycode <百度城市码> 直接指定（城市码：map.baidu.com 搜索框输城市名后看 URL 的 c= 参数）');
    process.exit(1);
  }

  const puppeteer = loadPuppeteer();
  const outDir = path.resolve(OUT);
  fs.mkdirSync(outDir, { recursive: true });
  const jsonlPath = path.join(outDir, 'poi.jsonl');
  const csvPath = path.join(outDir, 'poi.csv');

  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
    defaultViewport: { width: 1400, height: 900 },
  });
  const page = await (await browser.createBrowserContext()).newPage();
  await page.setViewport({ width: 1400, height: 900 });

  /* 在页面上下文里发请求（自动带签名）—— 不用等地图渲染完 */
  await page.goto('https://map.baidu.com/', { waitUntil: 'domcontentloaded', timeout: 60000 });
  await new Promise((r) => setTimeout(r, 3000));

  console.log('百度地图抓取：' + CITY + ' · 「' + KEYWORD + '」· 上限 ' + LIMIT + (DETAIL ? ' · 带详情' : ''));

  const rows = await page.evaluate(async (cityCode, keyword, limit, withDetail) => {
    const wd = encodeURIComponent(keyword);
    /* 视口：给一个大范围（全国），靠 city 码限定城市 */
    const b = '(10000000,3000000;13000000,6000000)';
    const u = 'https://map.baidu.com/?newmap=1&reqflag=pcmap&biz=1&from=webmap&da_par=direct'
      + '&qt=s&da_src=searchBox.button&wd=' + wd + '&c=' + cityCode
      + '&src=0&wd2=&pn=0&sug=0&l=12&b=' + encodeURIComponent(b) + '&from=webmap';
    const r = await fetch(u, { headers: { 'Referer': 'https://map.baidu.com/' } });
    const j = await r.json();
    const content = j.content || [];
    const out = [];
    for (const item of content) {
      let o = item;
      if (typeof item === 'string') { try { o = JSON.parse(item); } catch (e) { continue; } }
      const pi = o.place_info || o;
      if (!pi || !pi.uid) continue;
      const rec = {
        uid: pi.uid,
        name: pi.name || '',
        address: pi.addr || '',
        tel: pi.tel || '',
        city_name: pi.city_name || '',
        city_code: pi.city_code || '',
        province_name: pi.province_name || '',
        district_name: pi.district_name || '',
        std_tag: pi.std_tag || '',
        /* ★ 细分类标签（高德没有）："派出所" / "交警大队" / "街道办事处" */
        tag: (pi.ext && pi.ext.detail_info && pi.ext.detail_info.tag) || '',
        /* ★ 行政区 id（百度 areaid，可用于反查边界/所属区） */
        areaid: (pi.ext && pi.ext.detail_info && pi.ext.detail_info.areaid) || '',
        /* ★ 分时段营业时间（高德只有 open_time 一句，这里是结构化的）
         *   例："周一至周五 户籍办理：08:30-12:00,14:30-17:30" */
        business_time: (function () {
          var d = pi.ext && pi.ext.detail_info && pi.ext.detail_info.vs_content;
          var g = d && d.gray_line && d.gray_line.realtime_computation;
          if (!g || !g.business_time || !g.business_time.data) return '';
          return g.business_time.data.map(function (x) { return x.text || ''; }).join(' / ');
        })(),
        /* ★ 业务标签（高德没有）：如 "居住证办理" */
        poi_tags: (function () {
          var d = pi.ext && pi.ext.detail_info && pi.ext.detail_info.poi_tags;
          return (d && d.content_tag && d.content_tag.length) ? d.content_tag.join(',') : '';
        })(),
        geo: pi.geo || '',
        x: pi.x, y: pi.y,
        area_name: pi.area_name || '',
        detail_url: pi.detail_url || '',
        ext: pi.ext || null,
      };
      out.push(rec);
      if (out.length >= limit) break;
    }
    return out;
  }, cityCode, KEYWORD, LIMIT, DETAIL);

  /* 坐标：只保留**墨卡托原值**（BD09MC），不转经纬度（原因见上方说明） */
  const records = rows.map((r) => {
    const mc = parseMc(r.geo);
    return Object.assign({}, r, {
      mercator_x: mc ? mc.x : '',
      mercator_y: mc ? mc.y : '',
      /* ★ 高德那边同名 POI 的 GCJ-02 坐标，请自己 join（见 references/baidu-channel.md） */
    });
  });

  /* 写文件 */
  fs.writeFileSync(jsonlPath, records.map((r) => JSON.stringify(r)).join('\n') + (records.length ? '\n' : ''), 'utf8');
  const cols = ['name', 'address', 'tel', 'city_name', 'district_name', 'province_name',
    'std_tag', 'tag', 'uid', 'areaid', 'business_time', 'poi_tags', 'mercator_x', 'mercator_y'];
  const esc = (v) => {
    const s = String(v === undefined || v === null ? '' : v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  fs.writeFileSync(csvPath, '﻿' + cols.join(',') + '\r\n'
    + records.map((r) => cols.map((c) => esc(r[c])).join(',')).join('\r\n'), 'utf8');

  console.log('  抓到 ' + records.length + ' 条');
  if (records.length) {
    const s = records[0];
    console.log('  样例: ' + s.name + ' | ' + s.address + ' | ' + (s.tel || '无电话'));
    console.log('        类型: ' + (s.std_tag || '—') + ' / ' + (s.tag || '—') +
      ' | 营业时间: ' + (s.business_time || '—'));
    console.log('        ★ 坐标只有墨卡托(BD09MC)，经纬度请用高德 join（同址差 0.14° 已实测）');
  }
  console.log('  → ' + jsonlPath);
  console.log('  → ' + csvPath);
  await browser.close();
}

main().catch((e) => { console.error('ERR', e && e.message ? e.message : e); process.exit(1); });
