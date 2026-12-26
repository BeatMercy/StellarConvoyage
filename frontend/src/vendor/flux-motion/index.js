/**
 * Flux Prism 动效适配层
 * ------------------------------------------------------------------
 * 上游：flux-prisma-style-skill（assets/flux-motion.css + assets/flux-motion.js）
 * 本地副本放在 vendor/flux-motion/ 下，随前端一起分发，不请求任何外部资源。
 *
 * 对外只暴露三件事：
 *   - 注册 <flux-motion> 自定义元素（等待 / 生成 / 编辑 / 呼吸聚焦 四种效果）
 *   - resetFlux()  把光场复位到「等待」态
 *   - revealFlux() 数据就绪后播放完整的「生成」揭示
 */

import './flux-motion.css'
import './flux-motion.js'

const reduceQuery =
  typeof window !== 'undefined' ? window.matchMedia('(prefers-reduced-motion: reduce)') : null

/** 系统是否要求减弱动态效果 */
export function prefersReducedMotion() {
  return !!reduceQuery && reduceQuery.matches
}

/** <flux-motion> 是否已注册 */
export function fluxReady() {
  return typeof customElements !== 'undefined' && !!customElements.get('flux-motion')
}

/**
 * 复位到「等待」态：先切 effect 再清掉上一张结果图，
 * 顺序反了会让组件按「生成」态去数图片数量而报错。
 */
export function resetFlux(el) {
  if (!el) return
  if (el.getAttribute('effect') !== 'wait') el.setAttribute('effect', 'wait')
  el.querySelectorAll(':scope > img').forEach((img) => img.remove())
}

/**
 * 数据就绪后播放完整的「生成」揭示：光场从暗处显影，金属闪光后落定为结果图。
 * 系统要求减弱动态效果时，组件会直接呈现结果图。
 */
export async function revealFlux(el, url, alt = '') {
  if (!el || !url) return
  try {
    await el.finish(url, alt)
  } catch (error) {
    console.warn('[flux] 揭示失败，回落到直接显示', error)
  }
}
