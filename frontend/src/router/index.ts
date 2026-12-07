import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import AnimalDiseaseDashboard from '@/views/AnimalDiseaseDashboard.vue'
import CountersignView from '@/views/CountersignView.vue'
import ReportingDetailView from '@/views/ReportingDetailView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/dashboard', name: 'dashboard', component: AnimalDiseaseDashboard },
    // 跨境联防会签页（指定会议/单位的凭据、授权、签领请求与回执）
    { path: '/cross_border/countersign', name: 'countersign-board', component: CountersignView },
    // 信息报送收件详情页（会签回执关联本轮代理权限）
    { path: '/data_reporting/:id', name: 'reporting-detail', component: ReportingDetailView, props: true },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
