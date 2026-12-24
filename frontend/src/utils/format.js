export function isNum(value) {
  return typeof value === 'number' && Number.isFinite(value)
}

export function fmtNumber(value, digits = 2) {
  if (!isNum(value)) return '—'
  return value.toLocaleString('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

export function fmtInt(value) {
  if (!isNum(value)) return '—'
  return Math.round(value).toLocaleString('zh-CN')
}

/** 0.0493 -> 4.93% */
export function fmtPct(value, digits = 2) {
  if (!isNum(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

/** 4.93 -> 4.93 */
export function fmtPoints(value, digits = 2) {
  if (!isNum(value)) return '—'
  return value.toFixed(digits)
}

export function fmtSigned(value, digits = 2, suffix = '') {
  if (!isNum(value)) return '—'
  const sign = value > 0 ? '+' : ''
  return `${sign}${value.toFixed(digits)}${suffix}`
}

export function fmtBp(value, digits = 1) {
  if (!isNum(value)) return '—'
  const sign = value > 0 ? '+' : ''
  return `${sign}${value.toFixed(digits)}bp`
}

export function fmtCompact(value) {
  if (!isNum(value)) return '—'
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${(value / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${(value / 1e4).toFixed(2)}万`
  if (abs >= 1e3) return `${(value / 1e3).toFixed(2)}k`
  return value.toFixed(1)
}

export function fmtValue(value) {
  if (!isNum(value)) return '—'
  if (Math.abs(value) >= 1000) return fmtNumber(value, 0)
  return fmtNumber(value, 2)
}

export function fmtDate(iso, withYear = false) {
  if (!iso) return '—'
  const text = String(iso).slice(0, 10)
  if (withYear) return text
  return text.slice(5)
}

export function fmtDateTime(iso) {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return String(iso).slice(0, 16).replace('T', ' ')
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function timeAgo(iso) {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  const diff = Date.now() - date.getTime()
  if (diff < 45 * 1000) return '刚刚'
  if (diff < 3600 * 1000) return `${Math.max(1, Math.round(diff / 60000))} 分钟前`
  if (diff < 86400 * 1000) return `${Math.round(diff / 3600000)} 小时前`
  return `${Math.round(diff / 86400000)} 天前`
}

/** 利率上行对估值不利，invert=true 时正数显示为红色 */
export function signClass(value, invert = false) {
  if (!isNum(value) || value === 0) return 'muted'
  const good = invert ? value < 0 : value > 0
  return good ? 'positive' : 'negative'
}

export function toneClass(tone) {
  const allowed = ['danger', 'warning', 'opportunity', 'neutral']
  return allowed.includes(tone) ? `tone-${tone}` : 'tone-neutral'
}

/** 水位级别（1-4）→ 主题水位色 CSS 变量 */
export function zoneVar(level) {
  return `var(--zone-${Math.min(4, Math.max(1, Number(level) || 1))})`
}

/** 水位色的浅色容器 */
export function zoneTint(level) {
  return `color-mix(in srgb, ${zoneVar(level)} 14%, var(--panel))`
}

/** 水位色的描边 */
export function zoneBorder(level) {
  return `color-mix(in srgb, ${zoneVar(level)} 42%, transparent)`
}
