import { spawn } from 'node:child_process'
import { setTimeout as sleep } from 'node:timers/promises'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const URL = process.argv[2] || 'http://127.0.0.1:6880/amv'
const PORT = 9359
const PROFILE = 'C:\\BeatMercy\\codes\\github-code\\StellarConvoyage\\.edge-candle'

const edge = spawn(EDGE, [
  '--headless=new', '--no-sandbox', '--disable-gpu',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
  '--window-size=1600,1000', 'about:blank',
], { stdio: 'ignore' })

async function findTarget() {
  for (let i = 0; i < 40; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()
      const p = list.find((t) => t.type === 'page')
      if (p) return p
    } catch {}
    await sleep(250)
  }
  throw new Error('no target')
}

const target = await findTarget()
const ws = new WebSocket(target.webSocketDebuggerUrl)
let seq = 0
const pending = new Map()
const errors = []
ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data)
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id) }
  if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text)
})
await new Promise((r) => ws.addEventListener('open', r, { once: true }))
const send = (method, params = {}) => new Promise((res) => {
  const id = ++seq
  pending.set(id, res)
  ws.send(JSON.stringify({ id, method, params }))
})
const evaluate = async (expression) => {
  const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
  if (r.result?.exceptionDetails) return { __err: r.result.exceptionDetails.exception?.description }
  return r.result?.result?.value
}

await send('Runtime.enable')
await send('Page.enable')
await send('Page.navigate', { url: URL })
await sleep(6000)

const report = await evaluate(`(() => {
  const root = getComputedStyle(document.documentElement);
  const out = {
    tokens: {
      candleUp: root.getPropertyValue('--candle-up').trim(),
      candleDown: root.getPropertyValue('--candle-down').trim(),
    },
    kpiDeltas: [...document.querySelectorAll('.kpi')].map(k => {
      const d = k.querySelector('.kpi-delta');
      return {
        label: k.querySelector('.kpi-label')?.textContent.trim(),
        text: d?.textContent.trim(),
        color: d ? getComputedStyle(d).color : null,
      };
    }),
    tableCells: [...document.querySelectorAll('.data-table td.tk-up, .data-table td.tk-down')].slice(0, 6).map(td => ({
      cls: td.className,
      text: td.textContent.trim(),
      color: getComputedStyle(td).color,
    })),
  };
  return out;
})()`)

// ECharts option: confirm candlestick itemStyle colors
const chart = await evaluate(`(() => {
  const canvas = document.querySelector('.chart-canvas canvas');
  return { hasCanvas: !!canvas, w: canvas?.width, h: canvas?.height };
})()`)

console.log(JSON.stringify({ report, chart, errors }, null, 2))
ws.close(); edge.kill(); process.exit(0)
