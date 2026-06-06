import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'dashboard',
      component: () => import('@/views/DashboardView.vue'),
    },
    {
      path: '/subscriptions',
      name: 'subscriptions',
      component: () => import('@/views/PlaceholderView.vue'),
    },
    {
      path: '/hotspots',
      name: 'hotspots',
      component: () => import('@/views/PlaceholderView.vue'),
    },
    {
      path: '/reports',
      name: 'reports',
      component: () => import('@/views/PlaceholderView.vue'),
    },
    {
      path: '/sources',
      name: 'sources',
      component: () => import('@/views/PlaceholderView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/PlaceholderView.vue'),
    },
  ],
})

export default router
