#!/usr/bin/env node
// DCBP 重建版计算：CSV 日线 -> 动量曲线 DC + 底部反转信号 + 历史统计
// 定义见 references/principle.md。零依赖，仅用 Node 内置模块。
// 用法: node dcbp.js data.csv [--n 5] [--m 3] [--turn 0] [--look 20] [--no-div] [--json] [--last K]

const fs = require('fs');

function usage(msg) {
  if (msg) console.error('错误: ' + msg + '\n');
  console.error('用法: node dcbp.js <csv> [--n 5] [--m 3] [--turn 0] [--look 20] [--no-div] [--json] [--last K]');
  console.error('CSV 列: 日期,开,高,低,收[,成交量]（前复权优先；日期支持 YYYY-MM-DD / YYYY/MM/DD / YYYYMMDD）');
  process.exit(msg ? 1 : 0);
}

const args = process.argv.slice(2);
if (!args.length || args.includes('--help') || args.includes('-h')) usage();
const file = args[0];
const P = { n: 5, m: 3, turn: 0, look: 20, div: true, json: false, last: 0 };
for (let i = 1; i < args.length; i++) {
  const a = args[i], next = () => args[++i];
  if (a === '--n') P.n = +next();
  else if (a === '--m') P.m = +next();
  else if (a === '--turn') P.turn = +next();
  else if (a === '--look') P.look = +next();
  else if (a === '--no-div') P.div = false;
  else if (a === '--json') P.json = true;
  else if (a === '--last') P.last = +next();
  else usage('未知参数 ' + a);
}
if (!(P.n >= 1) || !(P.m >= 1) || !(P.look >= 1) || !(P.turn >= 0)) usage('参数取值不合法');

function normDate(s) {
  s = s.trim().replace(/\//g, '-');
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s);
  if (!m) { const c = /^(\d{4})(\d{2})(\d{2})$/.exec(s); if (c) m = c; }
  if (!m) return null;
  return `${m[1]}-${String(m[2]).padStart(2, '0')}-${String(m[3]).padStart(2, '0')}`;
}

function parseCSV(text) {
  const rows = [];
  text.replace(/^\uFEFF/, '').split(/\r?\n/).forEach((line, ln) => {
    if (!line.trim()) return;
    const p = line.split(/[,\t;]/).map(x => x.trim());
    if (p.length < 2) return;
    const d = normDate(p[0]);
    if (!d) return;                                   // 表头或脏行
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

function compute(bars) {
  const n = bars.length, C = bars.map(b => b.c);
  const diff = new Float64Array(n);
  for (let i = 1; i < n; i++) diff[i] = C[i] - C[i - 1];
  const raw = new Float64Array(n), dc = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    let u = 0, d = 0;
    for (let k = 0; k < P.n; k++) { const j = i - k; if (j < 1) break; const v = diff[j]; if (v > 0) u += v; else if (v < 0) d -= v; }
    const s = u + d;
    raw[i] = s === 0 ? 0 : (u - d) / s;
  }
  const a = 2 / (P.m + 1);
  dc[0] = raw[0];
  for (let i = 1; i < n; i++) dc[i] = a * raw[i] + (1 - a) * dc[i - 1];

  const isLow = new Uint8Array(n);
  for (let i = 1; i < n - 1; i++) if (dc[i] <= dc[i - 1] && dc[i] < dc[i + 1]) isLow[i] = 1;
  const lowOf = x => { let m = Infinity; for (let k = Math.max(0, x - 2); k <= Math.min(n - 1, x + 2); k++) m = Math.min(m, bars[k].l); return m; };

  const sigs = [];
  for (let i = 2; i < n; i++) {
    const j = i - 1;
    if (!isLow[j]) continue;
    if (!(dc[i] < 0)) continue;
    if (!(dc[i] > dc[j] + P.turn)) continue;
    let p = null;
    for (let k = j - 1; k >= Math.max(1, j - P.look); k--) { if (isLow[k] && dc[k] < 0) { p = k; break; } }
    let divOk = false, plP = null;
    const plJ = lowOf(j);
    if (p !== null) { plP = lowOf(p); divOk = dc[j] > dc[p] && plJ < plP; }
    if (P.div && !divOk) continue;
    const f5 = i + 5 < n ? (C[i + 5] / C[i] - 1) * 100 : null;
    const f20 = i + 20 < n ? (C[i + 20] / C[i] - 1) * 100 : null;
    sigs.push({ i, j, p, divOk, plJ, plP, dc: dc[i], dcLow: dc[j], dcPrevLow: p === null ? null : dc[p], f5, f20 });
  }
  return { n, C, dc, sigs };
}

function stats(arr) {
  const v = arr.filter(x => x !== null);
  if (!v.length) return { mean: null, win: null, count: 0 };
  return { mean: v.reduce((a, b) => a + b, 0) / v.length, win: 100 * v.filter(x => x > 0).length / v.length, count: v.length };
}
const pct = v => (v === null || v === undefined ? '   —  ' : (v > 0 ? '+' : '') + v.toFixed(2) + '%');

let bars;
try { bars = parseCSV(fs.readFileSync(file, 'utf8')); }
catch (e) { usage('无法读取文件: ' + e.message); }
if (bars.length < 30) usage(`有效数据只有 ${bars.length} 根，不足以计算（至少 30 根，统计建议 60 根以上）`);

const R = compute(bars);
const s5 = stats(R.sigs.map(s => s.f5)), s20 = stats(R.sigs.map(s => s.f20));
const base5 = stats(Array.from({ length: Math.max(0, R.n - 5) }, (_, i) => (R.C[i + 5] / R.C[i] - 1) * 100));
const base20 = stats(Array.from({ length: Math.max(0, R.n - 20) }, (_, i) => (R.C[i + 20] / R.C[i] - 1) * 100));
const enough = bars.length >= 60;

if (P.json) {
  console.log(JSON.stringify({
    file, range: [bars[0].d, bars[R.n - 1].d], bars: R.n, params: P,
    signals: R.sigs.map(s => ({
      date: bars[s.i].d, close: bars[s.i].c, dc: +s.dc.toFixed(4), divergence: s.divOk,
      lowDate: bars[s.j].d, lowDc: +s.dcLow.toFixed(4), prevLowDate: s.p === null ? null : bars[s.p].d,
      prevLowDc: s.dcPrevLow === null ? null : +s.dcPrevLow.toFixed(4),
      priceLow: +s.plJ.toFixed(3), prevPriceLow: s.plP === null ? null : +s.plP.toFixed(3),
      fwd5: s.f5 === null ? null : +s.f5.toFixed(2), fwd20: s.f20 === null ? null : +s.f20.toFixed(2)
    })),
    summary: { count: R.sigs.length, fwd5: s5, fwd20: s20, baseline5: base5, baseline20: base20, statsMeaningful: enough }
  }, null, 1));
  process.exit(0);
}

const show = P.last > 0 ? R.sigs.slice(-P.last) : R.sigs;
console.log(`文件: ${file}`);
console.log(`区间: ${bars[0].d} ~ ${bars[R.n - 1].d}　共 ${R.n} 根日线`);
console.log(`参数: N=${P.n} M=${P.m} θ=${P.turn} L=${P.look} 底背离=${P.div ? '开' : '关'}`);
console.log('');
console.log('信号日        收盘     DC      背离  拐头前低点    后5日     后20日');
show.forEach(s => {
  console.log(`${bars[s.i].d}  ${bars[s.i].c.toFixed(2).padStart(6)}  ${s.dc.toFixed(3).padStart(6)}  ${s.divOk ? '是' : '否'}    ${bars[s.j].d}  ${pct(s.f5).padStart(8)}  ${pct(s.f20).padStart(8)}`);
});
console.log('');
console.log(`信号合计: ${R.sigs.length} 个${P.last > 0 ? `（上表只显示最近 ${show.length} 个）` : ''}`);
if (enough) {
  console.log(`后5日:  均值 ${pct(s5.mean)}  胜率 ${s5.win.toFixed(0)}%   （全样本基准 ${pct(base5.mean)} / ${base5.win.toFixed(0)}%）`);
  console.log(`后20日: 均值 ${pct(s20.mean)}  胜率 ${s20.win.toFixed(0)}%   （全样本基准 ${pct(base20.mean)} / ${base20.win.toFixed(0)}%）`);
} else {
  console.log('数据不足 60 根，只列信号，不给胜率统计。');
}
console.log('');
console.log('声明: DCBP 为依据截图反推的重建版，非官方公式，未与原版逐根验证；');
console.log('      后续涨跌为历史统计，不代表未来走势，不构成投资建议。');
