// 入口：默认加载新版界面；?ui=v1 时加载改动前的界面（frontend/legacy-ui 快照）
// 两个动态导入分别放在各自的加载模块里，避免构建工具合并它们的样式依赖
import { loadLegacy } from './load-legacy.js'
import { loadModern } from './load-modern.js'

const legacy = new URLSearchParams(window.location.search).get('ui') === 'v1'

;(legacy ? loadLegacy : loadModern)()
