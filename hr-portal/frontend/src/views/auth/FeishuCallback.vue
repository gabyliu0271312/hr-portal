<script setup lang="ts">
import { ref, watch } from 'vue'
import { authApi } from '@/api/auth'
import { clearPerformanceOAuth, consumePerformanceOAuth, performanceEntry, performanceReturnPath, rememberPerformanceOAuth } from '@/utils/performanceFeishu'
import { useRouter, useRoute } from 'vue-router'
import type { AxiosError } from 'axios'
import { useUserStore } from '@/stores/user'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()

const errorMsg = ref<string | null>(null)

const retryPath = ref(performanceReturnPath(null))

async function authorize() {
  errorMsg.value = null
  const path = route.fullPath
  const { code, state } = route.query
  if (route.name === 'PerformanceFeishuEntry') {
    clearPerformanceOAuth()
    retryPath.value = performanceReturnPath(route.query.redirect)
    try {
      const fromPortal = route.query.from === 'portal'
      const result = await authApi.performanceFeishuUrl(fromPortal)
      if (path !== route.fullPath) return
      if (fromPortal) userStore.reset('performance')
      rememberPerformanceOAuth(result.state, retryPath.value)
      window.location.replace(result.url)
    } catch (e) {
      errorMsg.value = (e as AxiosError<{ detail: string }>).response?.data?.detail || '绩效飞书登录暂不可用'
    }
    return
  }
  const performance = route.name === 'PerformanceFeishuCallback'
  let redirect: string | null
  if (performance) {
    redirect = consumePerformanceOAuth(state)
    if (redirect) retryPath.value = redirect
  } else {
    const savedState = sessionStorage.getItem('feishu_oauth_state')
    redirect = state && state === savedState ? sessionStorage.getItem('feishu_oauth_redirect') || '/home' : null
    sessionStorage.removeItem('feishu_oauth_state')
    sessionStorage.removeItem('feishu_oauth_redirect')
  }
  if (typeof code !== 'string' || !code) {
    errorMsg.value = '飞书未返回授权码'
    return
  }
  if (!redirect || typeof state !== 'string') {
    errorMsg.value = '登录校验失败，请重新登录'
    return
  }

  try {
    if (performance) {
      await userStore.loginPerformance(code, state, () => route.fullPath === path)
      if (!router.resolve(redirect).name) redirect = performanceReturnPath(null)
    } else await userStore.loginByFeishu(code)
    if (route.fullPath === path) await router.replace(redirect)
  } catch (e) {
    const err = e as AxiosError<{ detail: string }>
    errorMsg.value = err.response?.data?.detail || '飞书登录失败'
  }
}
watch(() => route.fullPath, () => {
  if (['PerformanceFeishuEntry', 'PerformanceFeishuCallback', 'FeishuCallback'].includes(String(route.name))) void authorize()
}, { immediate: true })

function backToLogin() {
  if (route.name === 'PerformanceFeishuEntry') return void authorize()
  if (route.name === 'PerformanceFeishuCallback' && String(route.query.state).startsWith('p.')) return void router.replace({ name: 'Login' })
  if (route.name === 'PerformanceFeishuCallback') return void router.replace({ path: performanceEntry, query: { redirect: retryPath.value } })
  router.replace({ name: 'Login' })
}
</script>

<template>
  <div class="callback">
    <div v-if="!errorMsg" class="callback__loading">
      <span class="callback__spinner"></span>
      正在通过飞书登录…
    </div>
    <div v-else class="callback__error">
      <p class="callback__error-text">{{ errorMsg }}</p>
      <el-button type="primary" @click="backToLogin">返回登录</el-button>
    </div>
  </div>
</template>

<style scoped>
.callback {
  min-height: 100vh;
  display: grid;
  place-items: center;
  background: var(--color-bg-page);
}
.callback__loading {
  display: flex;
  align-items: center;
  gap: var(--spacing-3);
  color: var(--color-text-regular);
  font-size: var(--font-size-sm);
}
.callback__spinner {
  width: var(--spacing-4);
  height: var(--spacing-4);
  border: calc(2 * var(--ui-control-border-width)) solid var(--color-border);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}
.callback__error {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--spacing-4);
}
.callback__error-text {
  color: var(--color-danger);
  font-size: var(--font-size-sm);
  margin: 0;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
