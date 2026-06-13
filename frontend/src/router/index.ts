import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, hideForAuth: true },
    },
    {
      path: '/',
      name: 'dashboard',
      component: () => import('@/views/DashboardView.vue'),
    },
    {
      path: '/subscriptions',
      name: 'subscriptions',
      component: () => import('@/views/SubscriptionsView.vue'),
    },
    {
      path: '/hotspots',
      name: 'hotspots',
      component: () => import('@/views/HotspotsView.vue'),
    },
    {
      path: '/reports',
      name: 'reports',
      component: () => import('@/views/ReportsView.vue'),
    },
    {
      path: '/sources',
      name: 'sources',
      component: () => import('@/views/SourcesView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
    },
  ],
})

// --- Auth Guard ---

import { useAuthStore, rememberLoginRedirect } from '@/stores/auth'

router.beforeEach(async (to) => {
  const authStore = useAuthStore()
  // 首次进入任意路由时绑定 401 监听器
  authStore._bindUnauthorizedListener()

  // 公开路由：/login（meta.public）
  const isPublic = to.meta?.public === true

  // 如果状态未知且不在公开页，触发会话恢复
  if (authStore.status === 'idle' && !isPublic) {
    await authStore.restoreSession()
  }

  if (isPublic) {
    // 已登录用户访问 /login 时直接跳走（避免重复登录）
    if (to.name === 'login' && authStore.isAuthenticated) {
      const redirect = typeof to.query.redirect === 'string' ? to.query.redirect : '/'
      return redirect.startsWith('/') ? redirect : '/'
    }
    return true
  }

  // 受保护路由：未登录跳转到 /login（带 redirect 参数）
  if (!authStore.isAuthenticated) {
    const target = to.fullPath || '/'
    if (to.name !== 'login') {
      rememberLoginRedirect(target)
    }
    return {
      name: 'login',
      query: { redirect: target },
    }
  }

  return true
})

export default router
