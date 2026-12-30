// 主导航：导航轨与模态抽屉共用，App 用它判断路由切换的平移方向
export const NAV_ITEMS = [
  { key: 'dashboard', to: '/', label: '估值大盘', hint: 'Market' },
  { key: 'playground', to: '/playground', label: '估值观测场', hint: 'Playground' },
  { key: 'amv', to: '/amv', label: '活跃市值', hint: '0AMV' },
  { key: 'track', to: '/track', label: '长期跟踪', hint: 'Track' },
  { key: 'tasks', to: '/tasks', label: '任务管理', hint: 'Tasks' },
  { key: 'lessons', to: '/lessons', label: '交易前必看', hint: 'Lessons' },
  { key: 'data', to: '/data', label: '利率数据中心', hint: 'Data' },
  { key: 'archive', to: '/archive', label: 'K线归档', hint: 'Archive' },
  { key: 'theory', to: '/theory', label: '方法论', hint: 'Theory' },
]

export const NAV_ORDER = NAV_ITEMS.map((item) => item.key)
