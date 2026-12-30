// 生成聊天内卡片用的精简数据：比亚迪最近 130 根日线 + 窗口内信号与被过滤候选
// 算法源码直接取自 build.js 的 CORE_SRC，保证与 dcbp.js 口径一致
'use strict';
const fs = require('fs');
const path = require('path');

const buildSrc = fs.readFileSync(path.join(__dirname, 'build.js'), 'utf8');
const m = /const CORE_SRC = `([\s\S]*?)`;/.exec(buildSrc);
if (!m) { console.error('未能从 build.js 提取 CORE_SRC'); process.exit(1); }
const core = new Function(m[1] + '\nreturn { computeDC: computeDC, statsOf: statsOf, baselineOf: baselineOf };')();

function normDate(s) {
  s = s.trim().replace(/\//g, '-');
  let mm = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s);
  if (!mm) { const c = /^(\d{4})(\d{2})(\d{2})$/.exec(s); if (c) mm = c; }
  return mm ? `${mm[1]}-${String(mm[2]).padStart(2, '0')}-${String(mm[3]).padStart(2, '0')}` : null;
}
const text = fs.readFileSync(path.join(__dirname, '..', 'data', 'byd.csv'), 'utf8');
const bars = [];
text.split(/\r?\n/).forEach(line => {
  if (!line.trim()) return;
  const p = line.split(',').map(x => x.trim());
  const d = normDate(p[0]);
  if (!d || p.length < 5) return;
  const c = Number(p[4]);
  if (!isFinite(c) || c <= 0) return;
  bars.push({ d, o: +p[1], h: +p[2], l: +p[3], c });
});
bars.sort((a, b) => (a.d < b.d ? -1 : 1));

const P = { n: 5, m: 3, turn: 0, look: 20, div: true };
const R = core.computeDC(bars, P);
const N = 130;
const s0 = bars.length - N;
const loc = i => i - s0;

const sig = R.sigs.filter(s => s.i >= s0 + 2 && s.p !== null && s.p >= s0)
  .map(s => ({
    i: loc(s.i), j: loc(s.j), p: loc(s.p),
    dc: +s.dc.toFixed(3), dcLow: +s.dcLow.toFixed(3), dcPrev: +s.dcPrevLow.toFixed(3),
    plJ: +s.plJ.toFixed(2), plP: +s.plP.toFixed(2),
    f5: s.f5 === null ? null : +s.f5.toFixed(2), f20: s.f20 === null ? null : +s.f20.toFixed(2)
  }));

const rej = R.cands.filter(s => !s.divOk && s.i >= s0 + 2 && s.p !== null && s.p >= s0)
  .slice(-3)
  .map(s => ({
    i: loc(s.i), j: loc(s.j), p: loc(s.p),
    dc: +s.dc.toFixed(3), dcLow: +s.dcLow.toFixed(3), dcPrev: +s.dcPrevLow.toFixed(3),
    plJ: +s.plJ.toFixed(2), plP: +s.plP.toFixed(2),
    f5: s.f5 === null ? null : +s.f5.toFixed(2), f20: s.f20 === null ? null : +s.f20.toFixed(2)
  }));

const out = {
  code: 'sz002594', name: '比亚迪', range: [bars[s0].d, bars[bars.length - 1].d],
  total: { bars: bars.length, sigs: R.sigs.length, cands: R.cands.length },
  d: bars.slice(s0).map(b => b.d),
  c: bars.slice(s0).map(b => b.c),
  dc: Array.from(R.dc.slice(s0)).map(v => +v.toFixed(3)),
  sig, rej
};
if (process.argv.includes('--js')) {
  const q = s => "'" + String(s).replace(/'/g, "\\'") + "'";
  const ser = v => Array.isArray(v) ? '[' + v.map(ser).join(',') + ']'
    : (v && typeof v === 'object') ? '{' + Object.keys(v).map(k => k + ':' + ser(v[k])).join(',') + '}'
    : (typeof v === 'string' ? q(v) : String(v));
  process.stdout.write(ser(out));
} else {
  process.stdout.write(JSON.stringify(out));
}
