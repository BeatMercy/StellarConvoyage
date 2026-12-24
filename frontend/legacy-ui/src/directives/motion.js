/* ============================================================ */
/* Material 交互动效指令                                        */
/*  - ripple    涟漪（圆形遮罩由触点扩散）                       */
/*  - spotlight 指针圆形聚光（跟随鼠标的圆形遮罩）               */
/* ============================================================ */

const RIPPLE_HOSTS = '.btn, .nav-item, .chip, .badge, .segmented button, .tk-group-chip'

const layers = new WeakMap()

function prefersReduced() {
  return (
    typeof window !== 'undefined' &&
    window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
}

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

/** 涟漪层是绝对定位的：宿主必须自己成为包含块，
 *  否则它会贴到最近定位祖先（如面板）的左上角，涟漪就跑到面板里去了。 */
function anchorHost(el) {
  if (el.style.position) return
  if (window.getComputedStyle(el).position === 'static') el.style.position = 'relative'
}

function spawnRipple(el, event) {
  const rect = el.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  anchorHost(el)
  const size = Math.max(rect.width, rect.height) * 2.2
  const dot = document.createElement('span')
  dot.className = 'ripple-dot'
  dot.style.setProperty('--ripple-size', `${size}px`)
  dot.style.setProperty('--ripple-x', `${event.clientX - rect.left - el.clientLeft}px`)
  dot.style.setProperty('--ripple-y', `${event.clientY - rect.top - el.clientTop}px`)
  layerFor(el).appendChild(dot)
  const cleanup = () => {
    dot.remove()
    dot.removeEventListener('animationend', cleanup)
  }
  dot.addEventListener('animationend', cleanup)
  // 兜底：动画未触发时 800ms 后移除
  window.setTimeout(cleanup, 900)
}

/** 全局事件委托：所有匹配元素自动获得涟漪 */
export function installMotion() {
  if (typeof document === 'undefined') return

  document.addEventListener(
    'pointerdown',
    (event) => {
      if (event.button !== 0 || prefersReduced()) return
      const host = event.target?.closest?.(RIPPLE_HOSTS)
      if (!host) return
      spawnRipple(host, event)
    },
    true,
  )
}

/* ============================================================ */
/* 圆形揭示原点：记录最近一次导航点击位置                        */
/* ============================================================ */
import { reactive } from 'vue'

export const revealOrigin = reactive({ clientX: null, clientY: null })

export function setRevealOrigin(clientX, clientY) {
  revealOrigin.clientX = clientX
  revealOrigin.clientY = clientY
}

export default { installMotion }
