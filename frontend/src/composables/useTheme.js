// 日 / 夜间模式：跟随系统或手动指定，切换时以圆形揭示过渡
import { nextTick, ref } from 'vue'

const STORAGE_KEY = 'xrt-theme'

export const theme = ref('light') // 当前生效：light | dark
export const preference = ref('system') // 用户偏好：light | dark | system

function systemDark() {
  return typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: dark)').matches
    : false
}

function apply(next) {
  theme.value = next
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = next
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', next === 'dark' ? '#131416' : '#f8f9fb')
}

/** 最近一次揭示的序号：快速连点时，旧动画不应拆掉新动画的标记 */
let revealToken = 0

/**
 * 以 (x, y) 为圆心做圆形揭示，把主题切到 next
 * 切到夜间：圆从触点展开铺满；切回日间：圆收敛回触点
 * （对应「个股与信号」的「聚焦放大」：展开进入，收敛退出）
 */
function switchWithReveal(next, origin) {
  const root = document.documentElement
  const x = origin?.x ?? window.innerWidth - 64
  const y = origin?.y ?? 40
  const commit = () => apply(next)
  const expanding = next === 'dark'
  const token = (revealToken += 1)

  const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))

  // 首选：View Transitions
  // 展开 = 新主题从触点铺开；收敛 = 旧主题收拢回触点，露出新主题
  if (typeof document.startViewTransition === 'function') {
    root.classList.toggle('theme-converge', !expanding)
    const transition = document.startViewTransition(() => {
      commit()
      return nextTick()
    })
    transition.ready
      .then(() => {
        root.animate(
          expanding
            ? { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] }
            : { clipPath: [`circle(${radius}px at ${x}px ${y}px)`, `circle(0px at ${x}px ${y}px)`] },
          {
            duration: 560,
            easing: 'cubic-bezier(0.05, 0.7, 0.1, 1)',
            pseudoElement: expanding ? '::view-transition-new(root)' : '::view-transition-old(root)',
          },
        )
      })
      .catch(() => {})
    transition.finished
      .catch(() => {})
      .finally(() => {
        if (token === revealToken) root.classList.remove('theme-converge')
      })
    return
  }

  // 兜底：用底色圆罩模拟（切夜间铺开，切日间收敛）
  const wipe = document.createElement('div')
  wipe.className = 'theme-wipe'
  wipe.style.setProperty('--wipe-color', '#131416')
  document.body.appendChild(wipe)
  if (expanding) {
    // 新主题底色圆从触点铺开，盖满后切换内容再淡出
    const animation = wipe.animate(
      {
        clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`],
      },
      { duration: 480, easing: 'cubic-bezier(0.05, 0.7, 0.1, 1)', fill: 'forwards' },
    )
    window.setTimeout(commit, 400)
    animation.onfinish = () => {
      const fade = wipe.animate({ opacity: [1, 0] }, { duration: 220, easing: 'ease-out' })
      fade.onfinish = () => wipe.remove()
    }
  } else {
    // 切回日间：先换上日间底色，旧主题圆收敛回触点
    commit()
    const animation = wipe.animate(
      {
        clipPath: [`circle(${radius}px at ${x}px ${y}px)`, `circle(0px at ${x}px ${y}px)`],
      },
      { duration: 480, easing: 'cubic-bezier(0.05, 0.7, 0.1, 1)', fill: 'forwards' },
    )
    animation.onfinish = () => wipe.remove()
  }
}

export function initTheme() {
  let saved = null
  try {
    saved = localStorage.getItem(STORAGE_KEY)
  } catch {
    saved = null
  }
  preference.value = saved === 'light' || saved === 'dark' ? saved : 'system'
  apply(preference.value === 'system' ? (systemDark() ? 'dark' : 'light') : preference.value)

  const media = window.matchMedia?.('(prefers-color-scheme: dark)')
  media?.addEventListener?.('change', (event) => {
    if (preference.value === 'system') apply(event.matches ? 'dark' : 'light')
  })
}

export function useTheme() {
  function setPreference(next, origin) {
    preference.value = next
    try {
      if (next === 'system') localStorage.removeItem(STORAGE_KEY)
      else localStorage.setItem(STORAGE_KEY, next)
    } catch {
      /* 无痕模式下忽略存储失败 */
    }
    const resolved = next === 'system' ? (systemDark() ? 'dark' : 'light') : next
    if (resolved !== theme.value) switchWithReveal(resolved, origin)
  }

  function toggle(origin) {
    setPreference(theme.value === 'dark' ? 'light' : 'dark', origin)
  }

  return { theme, preference, toggle, setPreference }
}
