/* ============================================================
   星融通 · Material 交互动效
   全部由脚本驱动（Web Animations API），不依赖 CSS 动画：
   - 涟漪：全局事件委托，按下时从触点扩散，松开后淡出
   - 分段 / Tab 指示：选中指示块在选项之间滑移
   - 圆形揭示：下钻内容从触点展开
   - 平移 / 视差：路由与页内 Tab 的进出场
   ============================================================ */
import { reactive } from 'vue'

/* ---------- Material 3 缓动 ---------- */
const EASE_STD = 'cubic-bezier(0.2, 0, 0, 1)'
const EASE_EMPH = 'cubic-bezier(0.05, 0.7, 0.1, 1)'
const EASE_ACCEL = 'cubic-bezier(0.3, 0, 0.8, 0.15)'

const RIPPLE_HOSTS = [
  'button',
  'a[href]',
  'summary',
  '[role="button"]',
  '[role="tab"]',
  '.kpi',
  '.water-seg',
  '.regime-cell',
  '.zone-card',
  '.data-table tbody tr',
  '.event-item',
  '.suggest-list li',
  '.source-item',
  '.amv-stat',
  '.cmp',
  '.tk-metric',
  '.formula-card',
  '.flow-node',
  '.mini-metric',
  '.stat',
  '[data-ripple]',
].join(', ')

const layers = new WeakMap()
const pending = new Map() // pointerId -> release()

function canAnimate(el) {
  return typeof el?.animate === 'function'
}

function settle(animation, done) {
  if (!done) return
  animation.onfinish = () => done()
  animation.oncancel = () => done()
}

/* ============================================================
   涟漪
   ============================================================ */
function layerFor(el) {
  let layer = layers.get(el)
  if (layer && layer.isConnected) return layer
  layer = document.createElement('span')
  layer.className = 'ripple-layer'
  layer.setAttribute('aria-hidden', 'true')
  el.appendChild(layer)
  layers.set(el, layer)
  return layer
}

/**
 * 涟漪层是绝对定位的，宿主必须自己成为包含块。
 * 否则它会贴到最近定位祖先（如 .panel）的左上角，涟漪就跑到面板里去了。
 */
function anchorHost(host) {
  if (host.style.position) return
  if (window.getComputedStyle(host).position === 'static') host.style.position = 'relative'
}

function spawnRipple(host, clientX, clientY) {
  const rect = host.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  anchorHost(host)
  // 涟漪层铺在宿主的内容盒上，坐标要相对内容盒而不是边框盒
  const x = clientX - rect.left - host.clientLeft
  const y = clientY - rect.top - host.clientTop
  const radius = Math.max(
    Math.hypot(x, y),
    Math.hypot(host.clientWidth - x, y),
    Math.hypot(x, host.clientHeight - y),
    Math.hypot(host.clientWidth - x, host.clientHeight - y),
  )
  const dot = document.createElement('span')
  dot.className = 'ripple-dot'
  dot.style.setProperty('--ripple-size', `${Math.ceil(radius * 2)}px`)
  layerFor(host).appendChild(dot)
  if (!canAnimate(dot)) {
    dot.remove()
    return null
  }

  const at = `translate(${x}px, ${y}px)`
  const grow = dot.animate(
    [
      { transform: `${at} scale(0.2)`, opacity: 0.26 },
      { transform: `${at} scale(1)`, opacity: 0.2 },
    ],
    { duration: 450, easing: EASE_STD, fill: 'forwards' },
  )

  let grown = false
  let released = false
  let faded = false
  const fade = () => {
    if (faded) return
    faded = true
    grow.cancel()
    const out = dot.animate([{ opacity: 0.2 }, { opacity: 0 }], {
      duration: 320,
      easing: EASE_STD,
      fill: 'forwards',
    })
    out.onfinish = () => dot.remove()
    // 兜底：动画未触发时也移除
    window.setTimeout(() => dot.remove(), 500)
  }
  grow.onfinish = () => {
    grown = true
    if (released) fade()
  }
  window.setTimeout(() => {
    if (grown) return
    grown = true
    if (released) fade()
  }, 700)

  return () => {
    if (released) return
    released = true
    if (grown) fade()
  }
}

function isRippleHost(target) {
  const host = target?.closest?.(RIPPLE_HOSTS)
  if (!host || host.matches(':disabled, [aria-disabled="true"], [data-no-ripple]')) return null
  if (host.closest('[data-no-ripple]')) return null
  return host
}

/* ============================================================
   分段 / Tab 滑移指示
   ============================================================ */
const INDICATOR_GROUPS = '.segmented, .ls-case-tabs'

function syncIndicator(group, animate = true) {
  const active = group.querySelector(':scope > .active')
  let indicator = group.querySelector(':scope > .seg-indicator, :scope > .tab-indicator')
  if (!active) {
    if (indicator) indicator.style.width = '0px'
    return
  }
  if (!indicator) {
    indicator = document.createElement('span')
    indicator.setAttribute('aria-hidden', 'true')
    indicator.className = group.classList.contains('ls-case-tabs') ? 'tab-indicator' : 'seg-indicator'
    group.prepend(indicator)
  }
  // classList.add 即使类名已存在也会写入属性并产生变更记录，必须先判断，
  // 否则会与下面的 MutationObserver 形成回调死循环
  if (!group.classList.contains('has-indicator')) group.classList.add('has-indicator')

  const left = active.offsetLeft
  const width = active.offsetWidth
  const previous = indicator.__pos
  const moved = previous && (Math.abs(previous.left - left) > 0.5 || Math.abs(previous.width - width) > 0.5)
  if (animate && moved && canAnimate(indicator)) {
    indicator.animate(
      [
        { transform: `translateX(${previous.left}px)`, width: `${previous.width}px` },
        { transform: `translateX(${left}px)`, width: `${width}px` },
      ],
      { duration: 380, easing: EASE_EMPH },
    )
  }
  indicator.__pos = { left, width }
  indicator.style.width = `${width}px`
  indicator.style.transform = `translateX(${left}px)`
}

function syncAllIndicators(animate = true) {
  document.querySelectorAll(INDICATOR_GROUPS).forEach((group) => syncIndicator(group, animate))
}

/* ============================================================
   圆形揭示（Circle Reveal）
   ============================================================ */
export const revealOrigin = reactive({ clientX: null, clientY: null })

export function setRevealOrigin(clientX, clientY) {
  revealOrigin.clientX = clientX
  revealOrigin.clientY = clientY
}

/** 把揭示原点（视口坐标）换算到元素自身坐标 */
function revealGeometry(el, origin) {
  if (!el || !origin || origin.clientX == null) return null
  const rect = el.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  const x = Math.min(Math.max(origin.clientX - rect.left, 0), rect.width)
  const y = Math.min(Math.max(origin.clientY - rect.top, 0), rect.height)
  const radius = Math.max(
    Math.hypot(x, y),
    Math.hypot(rect.width - x, y),
    Math.hypot(x, rect.height - y),
    Math.hypot(rect.width - x, rect.height - y),
  )
  return { x, y, radius }
}

/** 播放圆形揭示；reverse=true 时收拢回原点。返回 Promise，可直接接在 Transition 的 done 上 */
export function circleReveal(el, origin, { reverse = false, duration = 520 } = {}) {
  if (!canAnimate(el)) return Promise.resolve()
  const geo = revealGeometry(el, origin)
  if (!geo) return Promise.resolve()
  const from = `circle(0px at ${geo.x}px ${geo.y}px)`
  const to = `circle(${Math.ceil(geo.radius)}px at ${geo.x}px ${geo.y}px)`
  const animation = el.animate(
    { clipPath: reverse ? [to, from] : [from, to] },
    { duration, easing: EASE_EMPH },
  )
  return animation.finished.catch(() => {})
}

/* ============================================================
   平移 / 视差（供 <SlideTransition> 使用）
   direction：1 向左推进（下一个），-1 向右推进（上一个）
   ============================================================ */
function pageShift(el) {
  // 视图根节点自带的 CSS 入场动画让位给脚本动画
  el.style.animation = 'none'
}

function pageRestore(el) {
  el.style.animation = ''
}

/** 页内 Tab：入场滑入 */
export function tabEnter(el, direction = 1, done) {
  if (!canAnimate(el)) return done?.()
  const animation = el.animate(
    [
      { opacity: 0, transform: `translate3d(${3 * direction}rem, 0, 0)` },
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
    ],
    { duration: 440, easing: EASE_EMPH },
  )
  settle(animation, done)
}

/** 页内 Tab：离场滑出 */
export function tabLeave(el, direction = 1, done) {
  if (!canAnimate(el)) return done?.()
  const animation = el.animate(
    [
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
      { opacity: 0, transform: `translate3d(${-1.25 * direction}rem, 0, 0)` },
    ],
    { duration: 200, easing: EASE_ACCEL, fill: 'forwards' },
  )
  settle(animation, done)
}

/** 路由：整页滑入，子块滞后并多走一段，形成前后景速度差 */
export function pageEnter(el, direction = 1, done) {
  if (!canAnimate(el)) return done?.()
  const vw = window.innerWidth / 100
  pageShift(el)
  const animation = el.animate(
    [
      { opacity: 0, transform: `translate3d(${8 * direction * vw}px, 0, 0)` },
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
    ],
    { duration: 500, easing: EASE_EMPH },
  )
  for (const child of el.children) {
    if (!canAnimate(child)) continue
    child.animate(
      [
        { transform: `translate3d(${3 * direction * vw}px, 0, 0)` },
        { transform: 'translate3d(0, 0, 0)' },
      ],
      { duration: 620, delay: 60, easing: EASE_EMPH, fill: 'backwards' },
    )
  }
  const finish = () => {
    pageRestore(el)
    done?.()
  }
  animation.onfinish = finish
  animation.oncancel = finish
}

/** 路由：离场页脱离文档流，只走 40% 距离并淡出 */
export function pageLeave(el, direction = 1, done) {
  if (!canAnimate(el)) return done?.()
  const vw = window.innerWidth / 100
  pageShift(el)
  el.style.position = 'absolute'
  el.style.inset = '0 0 auto 0'
  el.style.zIndex = '1'
  const animation = el.animate(
    [
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
      { opacity: 0, transform: `translate3d(${-3.2 * direction * vw}px, 0, 0)` },
    ],
    { duration: 320, easing: EASE_ACCEL, fill: 'forwards' },
  )
  settle(animation, done)
}

/** 非导航跳转：淡入 */
export function fadeEnter(el, done) {
  if (!canAnimate(el)) return done?.()
  pageShift(el)
  const animation = el.animate(
    [
      { opacity: 0, transform: 'translate3d(0, 0.75rem, 0)' },
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
    ],
    { duration: 320, easing: EASE_EMPH },
  )
  const finish = () => {
    pageRestore(el)
    done?.()
  }
  animation.onfinish = finish
  animation.oncancel = finish
}

export function fadeLeave(el, done) {
  if (!canAnimate(el)) return done?.()
  pageShift(el)
  el.style.position = 'absolute'
  el.style.inset = '0 0 auto 0'
  el.style.zIndex = '1'
  const animation = el.animate([{ opacity: 1 }, { opacity: 0 }], {
    duration: 160,
    easing: EASE_ACCEL,
    fill: 'forwards',
  })
  settle(animation, done)
}

/** 顶栏标题：随路由上下平移 */
export function titleEnter(el, done) {
  if (!canAnimate(el)) return done?.()
  const animation = el.animate(
    [
      { opacity: 0, transform: 'translate3d(0, 70%, 0)' },
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
    ],
    { duration: 420, easing: EASE_EMPH },
  )
  settle(animation, done)
}

export function titleLeave(el, done) {
  if (!canAnimate(el)) return done?.()
  const animation = el.animate(
    [
      { opacity: 1, transform: 'translate3d(0, 0, 0)' },
      { opacity: 0, transform: 'translate3d(0, -70%, 0)' },
    ],
    { duration: 160, easing: EASE_ACCEL, fill: 'forwards' },
  )
  settle(animation, done)
}

/* ============================================================
   全局安装：涟漪 + 指示块同步
   ============================================================ */
export function installMotion() {
  if (typeof document === 'undefined') return

  document.addEventListener(
    'pointerdown',
    (event) => {
      if (event.button !== 0) return
      const host = isRippleHost(event.target)
      if (!host) return
      const release = spawnRipple(host, event.clientX, event.clientY)
      if (release) pending.set(event.pointerId, release)
    },
    true,
  )

  const release = (event) => {
    const fn = pending.get(event.pointerId)
    if (!fn) return
    pending.delete(event.pointerId)
    fn()
  }
  document.addEventListener('pointerup', release, true)
  document.addEventListener('pointercancel', release, true)

  // 键盘激活：从元素中心起涟漪
  document.addEventListener('keydown', (event) => {
    if (event.repeat || (event.key !== 'Enter' && event.key !== ' ')) return
    const host = isRippleHost(event.target)
    if (!host) return
    const rect = host.getBoundingClientRect()
    spawnRipple(host, rect.left + rect.width / 2, rect.top + rect.height / 2)?.()
  })

  let scheduled = false
  const scheduleSync = () => {
    if (scheduled) return
    scheduled = true
    queueMicrotask(() => {
      scheduled = false
      syncAllIndicators()
    })
  }

  const observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === 'attributes') {
        const group = mutation.target.closest?.(INDICATOR_GROUPS)
        if (group) syncIndicator(group)
      } else {
        scheduleSync()
        return
      }
    }
  })
  observer.observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['class'],
  })

  // 窗口尺寸变化只重算位置，不播放滑移
  let resizeFrame = 0
  window.addEventListener('resize', () => {
    cancelAnimationFrame(resizeFrame)
    resizeFrame = requestAnimationFrame(() => syncAllIndicators(false))
  })
  document.fonts?.ready?.then(() => syncAllIndicators(false))
  scheduleSync()
}

export default { installMotion }
