// 做 T V2.5 分时指标：通达信公式的 JS 移植。
// 输入一分钟分时序列（close / volume / avg=分时均价 ZSTJJ），输出逐点信号与目标价。
// 公式全部只依赖当前及历史点，因此「整日算完再按重播进度切片」与逐点推进结果一致。

export const DEFAULT_PARAMS = Object.freeze({
  sigMode: 0, // SIGMODE：0 灰区首点，1 V2.4 反转确认点
  buyPrice: 0, // BPRICE：>0 时启用手工买价
  buyTime: 1005, // BTIME：手工买点时间，如 10:05 填 1005
  qHold: 1, // QHOLD：1 首次触及锁价，0 继续动态估价
  qStep: 0.01, // QSTEP：挂价取整步长
  ptk: 0.001, // PTK：内部运算精度
  fbp: 12, // FBP：预估双边费用及滑点（万分之一）
  gbp: 8, // GBP：扣费后希望保留的最小空间（万分之一）
  vmul: 3, // VMUL：偏离均价至少达到几倍的分钟平均绝对变动
  elim: 0.5, // ELIM：单边过滤阈值
  sidek: 0.9, // SIDEK：近 30 点同侧占比上限
  stepx: 1.5, // STEPX：趋势线最小转向点数
  wb: 6, // WB：向前查找观察区的点数
  // 激进极值口径：估计「下一次卖价 / 吸价」可能到的极值位置
  aggrQuantile: 0.8, // 上冲 / 下探距离取的高分位
  aggrGapBase: 1.0, // 回归空间基础系数（保守口径是 0.70）
  aggrGapK: 0.5, // 动能对回归空间的加成（保守口径是 0.35）
  aggrP80Base: 0.45, // 高分位波幅基础系数（保守口径是 0.20）
  aggrP80K: 0.35, // 动能对高分位波幅的加成（保守口径是 0.30）
  aggrMaxBase: 0.85, // 最大波幅系数
  aggrMaxK: 0.45, // 动能对最大波幅的加成
  aggrPeakBase: 0.3, // 已实现极值外推系数
  aggrPeakK: 0.3, // 动能对已实现极值外推的加成
})

const num = (value) => {
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

// 通达信 ROUND：四舍五入（远离零）
const tdxRound = (value) => (value >= 0 ? Math.floor(value + 0.5) : -Math.floor(-value + 0.5))

const ref = (arr, index, offset = 1) => {
  const target = index - offset
  return target >= 0 ? arr[target] : null
}

function hhv(arr, index, period) {
  let best = null
  const start = Math.max(0, index - period + 1)
  for (let i = start; i <= index; i += 1) {
    const value = arr[i]
    if (value === null || value === undefined) return null
    if (best === null || value > best) best = value
  }
  return best
}

function llv(arr, index, period) {
  let best = null
  const start = Math.max(0, index - period + 1)
  for (let i = start; i <= index; i += 1) {
    const value = arr[i]
    if (value === null || value === undefined) return null
    if (best === null || value < best) best = value
  }
  return best
}

function sumLast(arr, index, period) {
  let total = 0
  const start = Math.max(0, index - period + 1)
  for (let i = start; i <= index; i += 1) {
    const value = arr[i]
    if (value === null || value === undefined) return null
    total += value
  }
  return total
}

// COUNT(X,N)：最近 N 点为真的次数；N<=0 表示从头累计
function countLast(arr, index, period) {
  let total = 0
  const start = period <= 0 ? 0 : Math.max(0, index - period + 1)
  for (let i = start; i <= index; i += 1) if (arr[i] === true) total += 1
  return total
}

// MA(X,N)：不足 N 点时按已有点数平均
function maLast(arr, index, period) {
  const length = Math.max(1, Math.min(period, index + 1))
  const start = index - length + 1
  let total = 0
  for (let i = start; i <= index; i += 1) {
    const value = arr[i]
    if (value === null || value === undefined) return null
    total += value
  }
  return total / length
}

// EMA(X,N)：首点以 X 播种，Y = (2X + (N-1)Y') / (N+1)
function ema(src, periodAt) {
  const out = new Array(src.length).fill(null)
  let prev = null
  for (let i = 0; i < src.length; i += 1) {
    const value = src[i]
    if (value === null || value === undefined) {
      prev = null
      continue
    }
    if (prev === null) {
      out[i] = value
      prev = value
      continue
    }
    const period = periodAt(i)
    out[i] = (2 * value + (period - 1) * prev) / (period + 1)
    prev = out[i]
  }
  return out
}

function valueWhen(cond, src) {
  const out = new Array(cond.length).fill(null)
  let last = null
  for (let i = 0; i < cond.length; i += 1) {
    if (cond[i]) last = src[i]
    out[i] = last
  }
  return out
}

function barsLast(cond) {
  const out = new Array(cond.length).fill(null)
  let last = null
  for (let i = 0; i < cond.length; i += 1) {
    if (cond[i]) last = i
    out[i] = last === null ? null : i - last
  }
  return out
}

// FILTER(X,N)：X 为真后，接下来 N 点内的 X 不再为真
function filterSeries(src, hold) {
  const out = new Array(src.length).fill(false)
  let block = 0
  for (let i = 0; i < src.length; i += 1) {
    if (block > 0) {
      block -= 1
      continue
    }
    if (src[i]) {
      out[i] = true
      block = hold
    }
  }
  return out
}

// 取以 index 结尾、长度 period 的窗口内的有效值
function windowValues(arr, index, period) {
  const start = Math.max(0, index - Math.max(1, period) + 1)
  const out = []
  for (let i = start; i <= index; i += 1) {
    const value = arr[i]
    if (value !== null && value !== undefined) out.push(value)
  }
  return out
}

// 分位数（q 取 0~1，按最近样本排序取值）
function quantile(values, q) {
  if (!values.length) return null
  const sorted = values.slice().sort((a, b) => a - b)
  const position = Math.min(sorted.length - 1, Math.max(0, Math.ceil(q * sorted.length) - 1))
  return sorted[position]
}

function cumulativeCount(src) {
  const out = new Array(src.length).fill(0)
  let total = 0
  for (let i = 0; i < src.length; i += 1) {
    if (src[i]) total += 1
    out[i] = total
  }
  return out
}

/**
 * @param {Array<{time:string, close:number, volume:number, avg:number}>} bars
 * @param {Partial<typeof DEFAULT_PARAMS>} params
 */
export function computeTIndicator(bars, params = {}) {
  const p = { ...DEFAULT_PARAMS, ...params }
  const n = Array.isArray(bars) ? bars.length : 0
  if (!n) {
    return { n: 0, params: p, series: {}, signals: [], touches: [] }
  }

  const C = new Array(n)
  const VOL = new Array(n)
  const AVPX = new Array(n)
  const QMIN = new Array(n)
  const QTIME = new Array(n)
  for (let i = 0; i < n; i += 1) {
    const bar = bars[i] || {}
    C[i] = num(bar.close)
    VOL[i] = num(bar.volume) ?? 0
    AVPX[i] = num(bar.avg)
    const [hour, minute] = String(bar.time || '').split(':').map(Number)
    const valid = Number.isFinite(hour) && Number.isFinite(minute)
    QMIN[i] = valid ? hour * 60 + minute : null
    QTIME[i] = valid ? hour * 100 + minute : null
  }

  const NBAR = C.map((_, i) => i + 1)
  const DAY0 = NBAR.map((v) => v === 1)
  const PCL = C.map((c) => (c === null ? null : tdxRound(c / p.ptk)))

  // 只用分时价格计算区间；两层 EMA 等价于原来的两层 SMA
  const WINX = NBAR.map((v) => Math.min(55, v))
  const HIX = C.map((_, i) => hhv(C, i, WINX[i]))
  const LOX = C.map((_, i) => llv(C, i, WINX[i]))
  const RSX = C.map((c, i) => {
    if (c === null || HIX[i] === null || LOX[i] === null) return null
    return HIX[i] > LOX[i] ? (100 * (c - LOX[i])) / Math.max(HIX[i] - LOX[i], 0.000001) : 50
  })
  const KX = ema(RSX, (i) => (DAY0[i] ? 1 : 9))
  const KDX = ema(KX, (i) => (DAY0[i] ? 1 : 5))
  const TXSRC = KX.map((k, i) => (k === null || KDX[i] === null ? null : 3 * k - 2 * KDX[i]))
  const TX = ema(TXSRC, (i) => (DAY0[i] ? 1 : 3))
  const DTX = TX.map((t, i) => {
    const prev = ref(TX, i, 1)
    return t === null || prev === null ? null : t - prev
  })

  // 波动、方向效率和剩余空间
  const CHGX = C.map((c, i) => {
    const prev = ref(C, i, 1)
    return i === 0 || c === null || prev === null ? 0 : c - prev
  })
  const ABSCHG = CHGX.map((v) => Math.abs(v))
  const PATHX = ABSCHG.map((_, i) => sumLast(ABSCHG, i, 20))
  const EFFX = C.map((c, i) => {
    if (NBAR[i] <= 20) return 0
    const prev = ref(C, i, 20)
    if (c === null || prev === null || PATHX[i] === null) return null
    return (c - prev) / Math.max(PATHX[i], 0.000001)
  })
  const ROOMX = C.map((c) => (c === null ? null : Math.max((c * (p.fbp + p.gbp)) / 10000, 2 * p.ptk)))
  const BANDX = PATHX.map((v, i) =>
    v === null || ROOMX[i] === null ? null : Math.max(ROOMX[i], (p.vmul * v) / 20),
  )
  const DEVX = C.map((c, i) => (c === null || AVPX[i] === null ? null : AVPX[i] - c))

  // 单边过滤：兼顾急跌急涨和沿均价一侧缓慢漂移
  const NSID = NBAR.map((v) => Math.min(v, 30))
  const BELO = C.map((c, i) => c !== null && AVPX[i] !== null && c < AVPX[i])
  const ABOVE = C.map((c, i) => c !== null && AVPX[i] !== null && c > AVPX[i])
  const BELOX = BELO.map((_, i) => countLast(BELO, i, NSID[i]) / NSID[i])
  const ABOVX = ABOVE.map((_, i) => countLast(ABOVE, i, NSID[i]) / NSID[i])

  // 灰色观察柱允许变化，延续行情可持续出现观察柱
  const OKX = C.map(
    (c, i) =>
      NBAR[i] >= 21 &&
      AVPX[i] !== null &&
      AVPX[i] > 0 &&
      c !== null &&
      c > 0 &&
      VOL[i] > 0 &&
      PATHX[i] !== null &&
      PATHX[i] > 0,
  )
  const LW = OKX.map(
    (ok, i) =>
      ok &&
      TX[i] !== null &&
      TX[i] <= 13 &&
      DEVX[i] !== null &&
      BANDX[i] !== null &&
      DEVX[i] >= BANDX[i],
  )
  const HW = OKX.map(
    (ok, i) =>
      ok &&
      TX[i] !== null &&
      TX[i] >= 90 &&
      DEVX[i] !== null &&
      BANDX[i] !== null &&
      -DEVX[i] >= BANDX[i],
  )

  // 只查前 WB 点，允许确认时已经离开极值区
  const REFLW = LW.map((_, i) => (i > 0 ? LW[i - 1] : false))
  const REFHW = HW.map((_, i) => (i > 0 ? HW[i - 1] : false))
  const LSET = REFLW.map((_, i) => countLast(REFLW, i, p.wb) > 0)
  const HSET = REFHW.map((_, i) => countLast(REFHW, i, p.wb) > 0)
  const PREH = C.map((_, i) => hhv(C, i, 2))
  const PREL = C.map((_, i) => llv(C, i, 2))
  const LTURN = C.map((c, i) => {
    const prevHigh = ref(PREH, i, 1)
    return (
      DTX[i] !== null && prevHigh !== null && c !== null && DTX[i] >= p.stepx && c > prevHigh
    )
  })
  const HTURN = C.map((c, i) => {
    const prevLow = ref(PREL, i, 1)
    return (
      DTX[i] !== null && prevLow !== null && c !== null && DTX[i] <= -p.stepx && c < prevLow
    )
  })
  const LCF = OKX.map(
    (ok, i) =>
      ok &&
      LSET[i] &&
      LTURN[i] &&
      EFFX[i] !== null &&
      EFFX[i] >= -p.elim &&
      BELOX[i] < p.sidek &&
      DEVX[i] !== null &&
      ROOMX[i] !== null &&
      DEVX[i] >= ROOMX[i],
  )
  const HCF = OKX.map(
    (ok, i) =>
      ok &&
      HSET[i] &&
      HTURN[i] &&
      EFFX[i] !== null &&
      EFFX[i] <= p.elim &&
      ABOVX[i] < p.sidek &&
      DEVX[i] !== null &&
      ROOMX[i] !== null &&
      -DEVX[i] >= ROOMX[i],
  )

  // 同向确认后屏蔽 10 点
  const LXOK = filterSeries(LCF, 10)
  const HXOK = filterSeries(HCF, 10)

  // 连续一分钟（含 23:59 → 00:00），只影响信号，不限制估价
  const QDEL = QMIN.map((q, i) => {
    const prev = ref(QMIN, i, 1)
    return q === null || prev === null ? null : q - prev
  })
  const SAMEP = QDEL.map((d) => d === 1 || d === -1439)
  const LP = SAMEP.map((s, i) => s && i > 0 && LXOK[i - 1])
  const HP = SAMEP.map((s, i) => s && i > 0 && HXOK[i - 1])

  // 每段灰色区间只标一次；原版的确认柱独立保留
  const BSTART = LW.map((v, i) => v && i > 0 && !LW[i - 1])
  const SSTART = HW.map((v, i) => v && i > 0 && !HW[i - 1])
  const BAUTO = BSTART.map((v, i) => (p.sigMode === 1 ? LP[i] : v))
  const SAUTO = SSTART.map((v, i) => (p.sigMode === 1 ? HP[i] : v))

  // 自定买价时用手工买点替代自动买点，逃点不受影响
  const QMAN = Number(p.buyPrice) > 0
  const QMARK = QTIME.map((t) => QMAN && t !== null && t === Number(p.buyTime))
  const QNEW = QMAN ? QMARK.map((_, i) => NBAR[i] > 1 && i > 0 && QMARK[i - 1]) : BAUTO
  const SNEW = SAUTO
  const BOLD = QMAN || p.sigMode === 1
  const QBUY = C.map((c, i) => (QMAN ? Number(p.buyPrice) : BOLD ? ref(C, i, 1) : c))
  const SSELL = C.map((c, i) => (p.sigMode === 1 ? ref(C, i, 1) : c))

  const QEV = QNEW.map((v, i) => DAY0[i] || v)
  const SEV = SNEW.map((v, i) => DAY0[i] || v)
  const QENT = valueWhen(QEV, QBUY)
  const SENT = valueWhen(SEV, SSELL)
  const BCNT = cumulativeCount(QNEW)
  const SCNT = cumulativeCount(SNEW)
  const QHAS = BCNT.map((v) => v > 0)
  const SHAS = SCNT.map((v) => v > 0)
  const QBL = barsLast(QEV)
  const SBL = barsLast(SEV)
  const QAGE = QBL.map((v) => Math.max(1, (v ?? 0) + 1))
  const SAGE = SBL.map((v) => Math.max(1, (v ?? 0) + 1))

  // 两组目标各自更新，当前分钟内信号和价格可能变化
  const QAVG = C.map((c, i) =>
    AVPX[i] !== null && AVPX[i] > 0 ? AVPX[i] : maLast(C, i, Math.min(NBAR[i], 20)),
  )
  const QAV0 = valueWhen(
    QEV,
    QAVG.map((v, i) => (BOLD ? ref(QAVG, i, 1) : v)),
  )
  const SAV0 = valueWhen(
    SEV,
    QAVG.map((v, i) => (p.sigMode === 1 ? ref(QAVG, i, 1) : v)),
  )
  const QNUM = NBAR.map((v) => Math.max(1, Math.min(30, v - 15)))
  const QUP = PCL.map((_, i) => {
    const high = hhv(PCL, i, 15)
    const base = ref(PCL, i, 15)
    return high === null || base === null ? null : Math.max(0, high - base)
  })
  const SDN = PCL.map((_, i) => {
    const low = llv(PCL, i, 15)
    const base = ref(PCL, i, 15)
    return low === null || base === null ? null : Math.max(0, base - low)
  })
  // QUP / SDN 以 PCL（价格 / PTK）计量，取均值后要乘回 PTK 才是价格单位
  const QMEAN = QUP.map((_, i) => {
    const mean = maLast(QUP, i, QNUM[i])
    return mean === null ? null : mean * p.ptk
  })
  const SMEAN = SDN.map((_, i) => {
    const mean = maLast(SDN, i, QNUM[i])
    return mean === null ? null : mean * p.ptk
  })
  const QSHORT = ABSCHG.map((_, i) => {
    const mean = maLast(ABSCHG, i, Math.min(NBAR[i], 15))
    return mean === null ? null : mean * 3
  })
  const QAMP = QMEAN.map((m, i) => (NBAR[i] >= 21 ? m : QSHORT[i]))
  const SAMP = SMEAN.map((m, i) => (NBAR[i] >= 21 ? m : QSHORT[i]))
  const QSLO = TX.map((t, i) => {
    const prev = ref(TX, i, 2)
    return t === null || prev === null ? null : t - prev
  })
  const BSTR = TX.map((t, i) => {
    if (t === null || QSLO[i] === null) return null
    return Math.max(0, Math.min(1, t / 100 + QSLO[i] / 60))
  })

  // 入区首点采用该点价格，此后按上一完整点更新；确认模式始终用上一点
  const BNOW = QNEW.map((v) => v && !BOLD)
  const SNOW = SNEW.map((v) => v && p.sigMode === 0)
  const QAV = QAVG.map((v, i) => (BNOW[i] ? v : ref(QAVG, i, 1)))
  const SAV = QAVG.map((v, i) => (SNOW[i] ? v : ref(QAVG, i, 1)))
  const QRNG = QAMP.map((v, i) => (BNOW[i] ? v : ref(QAMP, i, 1)))
  const SRNG = SAMP.map((v, i) => (SNOW[i] ? v : ref(SAMP, i, 1)))
  const QBASE = C.map((c, i) => (BNOW[i] ? c : ref(C, i, 1)))
  const SBASE = C.map((c, i) => (SNOW[i] ? c : ref(C, i, 1)))
  const QSTR = BSTR.map((v, i) => (BNOW[i] ? v : ref(BSTR, i, 1)))
  const SSTR = BSTR.map((v, i) => {
    const value = SNOW[i] ? v : ref(BSTR, i, 1)
    return value === null ? null : 1 - value
  })

  // 买后估卖
  const QGAP = QENT.map((entry, i) => {
    const a0 = QAV0[i]
    const a = QAV[i]
    return entry === null || a0 === null || a === null ? null : Math.max(0, (a0 + a) / 2 - entry)
  })
  const QREBOUND = QENT.map((entry, i) => {
    const gap = QGAP[i]
    const rng = QRNG[i]
    const str = QSTR[i]
    if (entry === null || gap === null || rng === null || str === null) return null
    return entry + gap * (0.7 + 0.35 * str) + rng * (0.2 + 0.3 * str)
  })
  const QCAP = QBASE.map((base, i) => {
    const rng = QRNG[i]
    const str = QSTR[i]
    if (base === null || rng === null || str === null) return null
    return base + rng * (0.7 + 0.3 * str)
  })
  const QTGT_CONS = QREBOUND.map((rebound, i) => {
    const cap = QCAP[i]
    if (rebound === null || cap === null) return null
    return Math.max(p.qStep, tdxRound(Math.min(rebound, cap) / p.qStep) * p.qStep)
  })

  // 逃后估吸，按回落幅度独立计算
  const SGAP = SENT.map((entry, i) => {
    const a0 = SAV0[i]
    const a = SAV[i]
    return entry === null || a0 === null || a === null ? null : Math.max(0, entry - (a0 + a) / 2)
  })
  const SFALL = SENT.map((entry, i) => {
    const gap = SGAP[i]
    const rng = SRNG[i]
    const str = SSTR[i]
    if (entry === null || gap === null || rng === null || str === null) return null
    return entry - gap * (0.7 + 0.35 * str) - rng * (0.2 + 0.3 * str)
  })
  const SFLOOR = SBASE.map((base, i) => {
    const rng = SRNG[i]
    const str = SSTR[i]
    if (base === null || rng === null || str === null) return null
    return base - rng * (0.7 + 0.3 * str)
  })
  const STGT_CONS = SFALL.map((fall, i) => {
    const floor = SFLOOR[i]
    if (fall === null || floor === null) return null
    return Math.max(p.qStep, tdxRound(Math.max(fall, floor) / p.qStep) * p.qStep)
  })

  // ------------------------------------------------------------------ //
  // 激进极值口径：估计下一次卖价 / 吸价可能到的极值位置
  //   ① 历史分位：上冲 / 下探距离取高分位与最大值，不取均值
  //   ② 当日极值锚：信号之后已实现的最高 / 最低价，再外推一段
  //   ③ 动能放大：趋势线越强，允许越大的预测距离
  // 三个来源取更激进的一侧（买后取高、逃后取低），最后按 QSTEP 取整
  // ------------------------------------------------------------------ //
  const QRNG_P80 = QUP.map((_, i) => {
    const value = quantile(windowValues(QUP, i, QNUM[i]), p.aggrQuantile)
    return value === null ? null : value * p.ptk
  })
  const QRNG_MAX = QUP.map((_, i) => {
    const values = windowValues(QUP, i, QNUM[i])
    return values.length ? Math.max(...values) * p.ptk : null
  })
  const SRNG_P80 = SDN.map((_, i) => {
    const value = quantile(windowValues(SDN, i, QNUM[i]), p.aggrQuantile)
    return value === null ? null : value * p.ptk
  })
  const SRNG_MAX = SDN.map((_, i) => {
    const values = windowValues(SDN, i, QNUM[i])
    return values.length ? Math.max(...values) * p.ptk : null
  })

  // 信号之后已实现的极值（用最近一次信号点做窗口起点）
  const IDX_SEQ = C.map((_, i) => i)
  const QSIGIDX = valueWhen(QEV, IDX_SEQ)
  const SSIGIDX = valueWhen(SEV, IDX_SEQ)
  const QPEAK = C.map((_, i) => {
    const start = QSIGIDX[i]
    return start === null || start === undefined ? null : hhv(C, i, i - start + 1)
  })
  const PBAR = C.map((_, i) => {
    const start = SSIGIDX[i]
    return start === null || start === undefined ? null : llv(C, i, i - start + 1)
  })

  // 买后估卖（激进）：理论极值 / 极值上沿 / 已实现极值外推
  const QTGT1 = QENT.map((entry, i) => {
    const gap = QGAP[i]
    const rng = QRNG_P80[i]
    const str = QSTR[i]
    if (entry === null || gap === null || rng === null || str === null) return null
    return entry + gap * (p.aggrGapBase + p.aggrGapK * str) + rng * (p.aggrP80Base + p.aggrP80K * str)
  })
  const QTGT2 = QBASE.map((base, i) => {
    const rng = QRNG_MAX[i]
    const str = QSTR[i]
    if (base === null || rng === null || str === null) return null
    return base + rng * (p.aggrMaxBase + p.aggrMaxK * str)
  })
  const QTGT3 = QPEAK.map((peak, i) => {
    const rng = QRNG_MAX[i]
    const str = QSTR[i]
    if (peak === null || rng === null || str === null) return null
    return peak + rng * (p.aggrPeakBase + p.aggrPeakK * str)
  })
  const QTGT = QTGT1.map((first, i) => {
    const candidates = [first, QTGT2[i], QTGT3[i]].filter((value) => value !== null && value !== undefined)
    if (!candidates.length) return null
    return Math.max(p.qStep, tdxRound(Math.max(...candidates) / p.qStep) * p.qStep)
  })

  // 逃后估吸（激进）：方向相反，取更低的一侧
  const STGT1 = SENT.map((entry, i) => {
    const gap = SGAP[i]
    const rng = SRNG_P80[i]
    const str = SSTR[i]
    if (entry === null || gap === null || rng === null || str === null) return null
    return entry - gap * (p.aggrGapBase + p.aggrGapK * str) - rng * (p.aggrP80Base + p.aggrP80K * str)
  })
  const STGT2 = SBASE.map((base, i) => {
    const rng = SRNG_MAX[i]
    const str = SSTR[i]
    if (base === null || rng === null || str === null) return null
    return base - rng * (p.aggrMaxBase + p.aggrMaxK * str)
  })
  const STGT3 = PBAR.map((bar, i) => {
    const rng = SRNG_MAX[i]
    const str = SSTR[i]
    if (bar === null || rng === null || str === null) return null
    return bar - rng * (p.aggrPeakBase + p.aggrPeakK * str)
  })
  const STGT = STGT1.map((first, i) => {
    const candidates = [first, STGT2[i], STGT3[i]].filter((value) => value !== null && value !== undefined)
    if (!candidates.length) return null
    return Math.max(p.qStep, tdxRound(Math.min(...candidates) / p.qStep) * p.qStep)
  })

  // 各自首次触及后可锁价，下一同向标记重置
  const QTOUCH = C.map(
    (c, i) =>
      QHAS[i] &&
      QTGT[i] !== null &&
      QENT[i] !== null &&
      QTGT[i] > QENT[i] &&
      c !== null &&
      c >= QTGT[i] &&
      VOL[i] > 0,
  )
  const STOUCH = C.map(
    (c, i) =>
      SHAS[i] &&
      STGT[i] !== null &&
      SENT[i] !== null &&
      STGT[i] < SENT[i] &&
      c !== null &&
      c <= STGT[i] &&
      VOL[i] > 0,
  )
  const QNUMH = QTOUCH.map((_, i) => countLast(QTOUCH, i, QAGE[i]))
  const SNUMH = STOUCH.map((_, i) => countLast(STOUCH, i, SAGE[i]))
  const QFIRST = QTOUCH.map((v, i) => v && QNUMH[i] === 1)
  const SFIRST = STOUCH.map((v, i) => v && SNUMH[i] === 1)
  const QLOCK = valueWhen(
    QEV.map((v, i) => v || QFIRST[i]),
    QTGT,
  )
  const SLOCK = valueWhen(
    SEV.map((v, i) => v || SFIRST[i]),
    STGT,
  )
  const QDONE = QNUMH.map((v) => p.qHold === 1 && v > 0)
  const SDONE = SNUMH.map((v) => p.qHold === 1 && v > 0)
  const QSHOW = QTGT.map((t, i) => (QDONE[i] ? QLOCK[i] : t))
  const SSHOW = STGT.map((t, i) => (SDONE[i] ? SLOCK[i] : t))

  const signals = []
  const touches = []
  for (let i = 0; i < n; i += 1) {
    if (QNEW[i]) {
      signals.push({
        index: i,
        type: 'buy',
        time: bars[i].time,
        price: QBUY[i] ?? C[i],
        close: C[i],
      })
    }
    if (SNEW[i]) {
      signals.push({
        index: i,
        type: 'sell',
        time: bars[i].time,
        price: SSELL[i] ?? C[i],
        close: C[i],
      })
    }
    if (QFIRST[i]) {
      touches.push({ index: i, type: 'sellTouch', time: bars[i].time, price: C[i], target: QTGT[i] })
    }
    if (SFIRST[i]) {
      touches.push({ index: i, type: 'buyTouch', time: bars[i].time, price: C[i], target: STGT[i] })
    }
  }

  return {
    n,
    params: p,
    series: {
      close: C,
      avg: AVPX,
      volume: VOL,
      tx: TX,
      lw: LW,
      hw: HW,
      lp: LP,
      hp: HP,
      qnew: QNEW,
      snew: SNEW,
      qhas: QHAS,
      shas: SHAS,
      qent: QENT,
      sent: SENT,
      qav0: QAV0,
      sav0: SAV0,
      qav: QAV,
      sav: SAV,
      qrng: QRNG,
      srng: SRNG,
      qstr: QSTR,
      sstr: SSTR,
      qbase: QBASE,
      sbase: SBASE,
      qgap: QGAP,
      sgap: SGAP,
      qrebound: QREBOUND,
      qcap: QCAP,
      sfall: SFALL,
      sfloor: SFLOOR,
      qtgt: QTGT,
      stgt: STGT,
      qtgtCons: QTGT_CONS,
      stgtCons: STGT_CONS,
      rngP80: QRNG_P80,
      rngMax: QRNG_MAX,
      srngP80: SRNG_P80,
      srngMax: SRNG_MAX,
      peak: QPEAK,
      trough: PBAR,
      qtgt1: QTGT1,
      qtgt2: QTGT2,
      qtgt3: QTGT3,
      stgt1: STGT1,
      stgt2: STGT2,
      stgt3: STGT3,
      qshow: QSHOW,
      sshow: SSHOW,
      qdone: QDONE,
      sdone: SDONE,
      bandx: BANDX,
      roomx: ROOMX,
      devx: DEVX,
      bstr: BSTR,
    },
    signals,
    touches,
  }
}

// 原理说明与代入面板共用的参数说明
export const PARAM_NOTES = [
  { key: 'sigMode', label: 'SIGMODE', text: '0 灰区首点标买 / 逃；1 用 V2.4 反转确认点' },
  { key: 'qHold', label: 'QHOLD', text: '1 首次触及锁价；0 触及后继续动态估价' },
  { key: 'qStep', label: 'QSTEP', text: '挂价取整步长，按券商报价要求改' },
  { key: 'fbp', label: 'FBP', text: '预估双边费用及滑点合计（万分之一）' },
  { key: 'gbp', label: 'GBP', text: '扣费后希望保留的最小空间（万分之一）' },
  { key: 'vmul', label: 'VMUL', text: '偏离均价至少达到几倍的分钟平均绝对变动' },
  { key: 'elim', label: 'ELIM', text: '单边过滤阈值，调小更严' },
  { key: 'sidek', label: 'SIDEK', text: '近 30 点有九成落在均价同侧时不逆势提示' },
  { key: 'stepx', label: 'STEPX', text: '趋势线最小转向点数' },
  { key: 'wb', label: 'WB', text: '向前查找观察区的点数' },
  { key: 'aggrQuantile', label: '分位', text: '激进极值口径：上冲 / 下探距离取的高分位' },
  { key: 'aggrGapBase', label: '回归系数', text: '激进口径下回归空间的基础系数' },
  { key: 'aggrMaxBase', label: '极值系数', text: '激进口径下最大波幅的基础系数' },
]
