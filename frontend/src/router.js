import { createRouter, createWebHistory } from 'vue-router'

import DashboardView from './views/DashboardView.vue'
import PlaygroundView from './views/PlaygroundView.vue'
import AmvView from './views/AmvView.vue'
import TrackView from './views/TrackView.vue'
import TasksView from './views/TasksView.vue'
import LessonsView from './views/LessonsView.vue'
import DataCenterView from './views/DataCenterView.vue'
import ArchiveView from './views/ArchiveView.vue'
import TheoryView from './views/TheoryView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'dashboard',
      component: DashboardView,
      meta: {
        title: '估值大盘',
        subtitle: '利率水位 × 25bp 冲击 × 戴维斯联动',
        nav: 'dashboard',
      },
    },
    {
      path: '/playground',
      name: 'playground',
      component: PlaygroundView,
      meta: {
        title: '估值观测场',
        subtitle: '现金流折现 · 利率路径 · 敏感度实验',
        nav: 'playground',
      },
    },
    {
      path: '/amv',
      name: 'amv',
      component: AmvView,
      meta: {
        title: '活跃市值',
        subtitle: '0AMV 日 K · 涨跌幅 · 日内振幅',
        nav: 'amv',
      },
    },
    {
      path: '/track',
      name: 'track',
      component: TrackView,
      meta: {
        title: '长期跟踪',
        subtitle: '个股买卖计划 · BBI / KDJ 信号执行',
        nav: 'track',
      },
    },
    {
      path: '/tasks',
      name: 'tasks',
      component: TasksView,
      meta: {
        title: '任务管理',
        subtitle: '行情同步与选股任务 · 排期 / 状态 / 手动触发',
        nav: 'tasks',
      },
    },
    {
      path: '/lessons',
      name: 'lessons',
      component: LessonsView,
      meta: {
        title: '交易前必看',
        subtitle: '经验总结 · 相同买点原则的不同后续走势',
        nav: 'lessons',
      },
    },
    {
      path: '/data',
      name: 'data',
      component: DataCenterView,
      meta: {
        title: '利率数据中心',
        subtitle: 'FRED / 财政部 / 纽约联储 多源同步与覆盖度',
        nav: 'data',
      },
    },
    {
      path: '/archive',
      name: 'archive',
      component: ArchiveView,
      meta: {
        title: 'K线归档',
        subtitle: '按标的按年份的长期档案 · 无限累计 · 统计回测',
        nav: 'archive',
      },
    },
    {
      path: '/theory',
      name: 'theory',
      component: TheoryView,
      meta: {
        title: '方法论',
        subtitle: '水位分级 · MWI · 戴维斯双击/双杀',
        nav: 'theory',
      },
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior() {
    return { top: 0 }
  },
})

export default router
