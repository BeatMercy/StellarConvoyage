#!/usr/bin/env node
// 构建「动量指标通俗讲解」单文件 HTML：
//   1) 读 CSV 日线，用与 scripts/dcbp.js 完全一致的定义计算 DC 与信号
//   2) 与 dcbp.js --json 的输出逐条比对，任何不一致直接报错退出
//   3) 把核心算法 + 真实数据注入 explain/template.html，输出单文件离线页面
// 用法: node explain/build.js
'use strict';
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'data');
const SCRIPT = path.join(ROOT, 'scripts', 'dcbp.js');
const TEMPLATE = path.join(__dirname, 'template.html');
const OUT = path.join(ROOT, '动量指标通俗讲解.html');

// ---- 核心算法：页面与校验共用同一份源码 ----
const CORE_SRC = `
function computeDC(bars, P) {
  var n = bars.length, C = bars.map(function (b) { return b.c; });
  var diff = new Float64Array(n);
  for (var i = 1; i < n; i++) diff[i] = C[i] - C[i - 1];
  var raw = new Float64Array(n), dc = new Float64Array(n);
  for (var q = 0; q < n; q++) {
    var u = 0, d = 0;
    for (var k = 0; k < P.n; k++) {
      var j = q - k; if (j < 1) break;
      var v = diff[j]; if (v > 0) u += v; else if (v < 0) d -= v;
    }
    var s = u + d;
    raw[q] = s === 0 ? 0 : (u - d) / s;
  }
  var a = 2 / (P.m + 1);
  dc[0] = raw[0];
  for (var t = 1; t < n; t++) dc[t] = a * raw[t] + (1 - a) * dc[t - 1];
  var isLow = new Uint8Array(n);
  for (var z = 1; z < n - 1; z++) if (dc[z] <= dc[z - 1] && dc[z] < dc[z + 1]) isLow[z] = 1;
  function lowOf(x) {
    var m = Infinity;
    for (var k2 = Math.max(0, x - 2); k2 <= Math.min(n - 1, x + 2); k2++) m = Math.min(m, bars[k2].l);
    return m;
  }
  var cands = [], sigs = [];
  for (var i2 = 2; i2 < n; i2++) {
    var jj = i2 - 1;
    var c1 = dc[i2] < 0;
    var c2 = isLow[jj] === 1;
    var c3 = dc[i2] > dc[jj] + P.turn;
    if (!c1 || !c2 || !c3) continue;
    var p = null;
    for (var k3 = jj - 1; k3 >= Math.max(1, jj - P.look); k3--) { if (isLow[k3] && dc[k3] < 0) { p = k3; break; } }
    var divOk = false, plP = null;
    var plJ = lowOf(jj);
    if (p !== null) { plP = lowOf(p); divOk = dc[jj] > dc[p] && plJ < plP; }
    var rec = {
      i: i2, j: jj, p: p, divOk: divOk, plJ: plJ, plP: plP,
      dc: dc[i2], dcLow: dc[jj], dcPrevLow: p === null ? null : dc[p],
      f5: i2 + 5 < n ? (C[i2 + 5] / C[i2] - 1) * 100 : null,
      f20: i2 + 20 < n ? (C[i2 + 20] / C[i2] - 1) * 100 : null
    };
    cands.push(rec);
    if (P.div && !divOk) continue;
    sigs.push(rec);
  }
  return { n: n, C: C, diff: diff, raw: raw, dc: dc, isLow: isLow, cands: cands, sigs: sigs };
}
function statsOf(arr) {
  var v = arr.filter(function (x) { return x !== null && x !== undefined; });
  if (!v.length) return { mean: null, win: null, count: 0 };
  var sum = 0, w = 0;
  for (var i = 0; i < v.length; i++) { sum += v[i]; if (v[i] > 0) w++; }
  return { mean: sum / v.length, win: 100 * w / v.length, count: v.length };
}
function baselineOf(C, k) {
  var out = [];
  for (var i = 0; i + k < C.length; i++) out.push((C[i + k] / C[i] - 1) * 100);
  return out;
}
`;
const core = new Function(CORE_SRC + '\nreturn { computeDC: computeDC, statsOf: statsOf, baselineOf: baselineOf };')();
const { computeDC, statsOf, baselineOf } = core;

const DEFAULTS = { n: 5, m: 3, turn: 0, look: 20, div: true };

function normDate(s) {
  s = s.trim().replace(/\//g, '-');
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s);
  if (!m) { const c = /^(\d{4})(\d{2})(\d{2})$/.exec(s); if (c) m = c; }
  if (!m) return null;
  return `${m[1]}-${String(m[2]).padStart(2, '0')}-${String(m[3]).padStart(2, '0')}`;
}

function parseCSV(text) {
  const rows = [];
  text.replace(/^\uFEFF/, '').split(/\r?\n/).forEach(line => {
    if (!line.trim()) return;
    const p = line.split(/[,\t;]/).map(x => x.trim());
    if (p.length < 2) return;
    const d = normDate(p[0]);
    if (!d) return;
    const c = Number(p[p.length >= 5 ? 4 : 1]);
    if (!isFinite(c) || c <= 0) return;
    const o = p.length >= 5 && isFinite(+p[1]) ? +p[1] : c;
    const h = p.length >= 5 && isFinite(+p[2]) ? +p[2] : Math.max(o, c);
    const l = p.length >= 5 && isFinite(+p[3]) ? +p[3] : Math.min(o, c);
    rows.push({ d, o, h, l, c });
  });
  rows.sort((a, b) => (a.d < b.d ? -1 : a.d > b.d ? 1 : 0));
  const out = [], seen = new Set();
  for (const r of rows) { if (seen.has(r.d)) continue; seen.add(r.d); out.push(r); }
  return out;
}

const SYMBOLS = [
  { code: 'sz002594', name: '比亚迪', file: 'byd.csv' },
  { code: 'sh688126', name: '沪硅产业', file: 'hgy.csv' }
];

const payload = { generated: new Date().toISOString().slice(0, 10), source: '腾讯行情 web.ifzq.gtimg.cn 前复权日线(qfqday)', defaults: DEFAULTS, symbols: [] };
let allOk = true;

for (const sym of SYMBOLS) {
  const file = path.join(DATA_DIR, sym.file);
  const bars = parseCSV(fs.readFileSync(file, 'utf8'));
  const R = computeDC(bars, DEFAULTS);
  const s5 = statsOf(R.sigs.map(s => s.f5)), s20 = statsOf(R.sigs.map(s => s.f20));
  const b5 = statsOf(baselineOf(R.C, 5)), b20 = statsOf(baselineOf(R.C, 20));

  // 与 dcbp.js --json 逐条比对
  const ref = JSON.parse(execFileSync(process.execPath, [SCRIPT, file, '--json'], { encoding: 'utf8', maxBuffer: 1 << 26 }));
  const mine = R.sigs.map(s => ({
    date: bars[s.i].d, close: bars[s.i].c, dc: +s.dc.toFixed(4), divergence: s.divOk,
    lowDate: bars[s.j].d, lowDc: +s.dcLow.toFixed(4),
    prevLowDate: s.p === null ? null : bars[s.p].d,
    prevLowDc: s.dcPrevLow === null ? null : +s.dcPrevLow.toFixed(4),
    priceLow: +s.plJ.toFixed(3), prevPriceLow: s.plP === null ? null : +s.plP.toFixed(3),
    fwd5: s.f5 === null ? null : +s.f5.toFixed(2), fwd20: s.f20 === null ? null : +s.f20.toFixed(2)
  }));
  const same = JSON.stringify(mine) === JSON.stringify(ref.signals);
  const sameSummary = ref.summary.count === R.sigs.length;
  if (!same || !sameSummary) allOk = false;
  console.log(`${sym.name} ${sym.code}: ${bars.length} 根, ${bars[0].d}~${bars[bars.length - 1].d}`);
  console.log(`  信号 ${R.sigs.length} 个 (候选 ${R.cands.length} 个), 与 dcbp.js 逐条一致: ${same ? '是' : '否'}`);
  console.log(`  后5日 均值 ${s5.mean.toFixed(2)}% 胜率 ${s5.win.toFixed(1)}% (n=${s5.count}) | 基准 ${b5.mean.toFixed(2)}% / ${b5.win.toFixed(1)}%`);
  console.log(`  后20日 均值 ${s20.mean.toFixed(2)}% 胜率 ${s20.win.toFixed(1)}% (n=${s20.count}) | 基准 ${b20.mean.toFixed(2)}% / ${b20.win.toFixed(1)}%`);
  if (!same) {
    console.log('  首个差异:');
    for (let i = 0; i < Math.max(mine.length, ref.signals.length); i++) {
      if (JSON.stringify(mine[i]) !== JSON.stringify(ref.signals[i])) {
        console.log('   mine:', JSON.stringify(mine[i]));
        console.log('   ref :', JSON.stringify(ref.signals[i]));
        break;
      }
    }
  }

  payload.symbols.push({
    code: sym.code, name: sym.name, file: sym.file,
    bars: bars.length, range: [bars[0].d, bars[bars.length - 1].d],
    dates: bars.map(b => b.d), o: bars.map(b => b.o), h: bars.map(b => b.h), l: bars.map(b => b.l), c: bars.map(b => b.c),
    refCheck: { same, count: ref.summary.count, candidates: R.cands.length }
  });
}

if (!allOk) { console.error('校验失败：与 dcbp.js 输出不一致，终止生成。'); process.exit(1); }

if (fs.existsSync(TEMPLATE)) {
  const tpl = fs.readFileSync(TEMPLATE, 'utf8');
  if (!tpl.includes('/*__CORE__*/') || !tpl.includes('/*__DATA__*/')) {
    console.error('模板缺少 /*__CORE__*/ 或 /*__DATA__*/ 占位符'); process.exit(1);
  }
  const html = tpl
    .replace('/*__CORE__*/', () => CORE_SRC)
    .replace('/*__DATA__*/', () => 'window.DCBP_DATA = ' + JSON.stringify(payload) + ';');
  fs.writeFileSync(OUT, html, 'utf8');
  console.log(`已生成: ${OUT}  (${(Buffer.byteLength(html) / 1024).toFixed(1)} KB)`);
} else {
  console.log('未找到 template.html，仅完成校验。');
}
