<template>
  <div ref="root" class="app-switcher">
    <button
      ref="trigger"
      type="button"
      class="app-switcher__trigger"
      :aria-label="`切换应用，当前 ${current?.name ?? ''}`"
      :aria-haspopup="'dialog'"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
    >
      <i v-for="index in 9" :key="index"></i>
    </button>

    <Teleport to="body">
      <transition name="app-switcher">
        <div
          v-if="open && availableApps.length > 1"
          ref="panel"
          class="app-switcher__panel"
          role="dialog"
          :aria-label="'选择应用'"
          @keydown.esc="close"
        >
          <div class="app-switcher__title">应用</div>
          <div class="app-switcher__grid">
            <button
              v-for="app in availableApps"
              :key="app.key"
              type="button"
              class="app-switcher__item"
              :class="{ 'app-switcher__item--active': app.key === current?.key }"
              :aria-current="app.key === current?.key ? 'page' : undefined"
              @click="openApp(app)"
            >
              <AppIcon :app-key="app.key" class="app-switcher__item-icon" />
              <span class="app-switcher__item-name">{{ app.name }}</span>
            </button>
          </div>
        </div>
      </transition>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { APP_CATALOG, type AppMeta } from '@/constants/appCatalog'
import { performanceEntry } from '@/utils/performanceFeishu'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ current: string }>()

const router = useRouter()
const userStore = useUserStore()
const root = ref<HTMLElement | null>(null)
const trigger = ref<HTMLElement | null>(null)
const panel = ref<HTMLElement | null>(null)
const open = ref(false)

const canExchange = ref(false)
let generation = 0

const availableApps = computed<AppMeta[]>(() => {
  if (userStore.standalone) return APP_CATALOG.filter(app => app.key === 'performance' || (app.key === 'portal' && canExchange.value && userStore.performanceContext?.can_switch_to_portal === true))
  const codes = new Set(userStore.menus.map((m) => m.code))
  return APP_CATALOG.filter((app) => {
    if (app.key === 'performance' && userStore.canEnterPerformanceIndependently) return true
    if (app.key === 'portal') return true
    if (app.menuCode && codes.has(app.menuCode)) return true
    if (app.adminCode && codes.has(app.adminCode)) return true
    return false
  })
})

const current = computed<AppMeta | null>(() => APP_CATALOG.find((a) => a.key === props.current) ?? null)

async function toggle() {
  if (open.value) { close(); return }
  const attempt = ++generation
  canExchange.value = false
  try {
    const allowed = await userStore.refreshAppAccess(props.current === 'performance')
    if (generation !== attempt || !allowed) return
    canExchange.value = props.current === 'performance'
  } catch { return }
  // 单应用时点击无反应：不打开弹窗、不跳转
  if (availableApps.value.length <= 1) return
  open.value = true
  void nextTick(positionPanel)
}

function positionPanel() {
  if (!panel.value || !trigger.value) return
  const rect = trigger.value.getBoundingClientRect()
  panel.value.style.left = `${Math.max(8, rect.left)}px`
  panel.value.style.top = `${rect.bottom + 6}px`
}

function close() {
  open.value = false
  void trigger.value?.focus?.()
}

async function openApp(app: AppMeta) {
  open.value = false
  if (app.key === current.value?.key) return
  if (props.current === 'performance' && app.key === 'portal') {
    if (!canExchange.value) return
    canExchange.value = false
    try { if (!await userStore.switchToPortal()) return } catch { return }
  }
  if (app.key === 'performance' && userStore.canEnterPerformanceIndependently && !userStore.menus.some(m => m.code === app.menuCode)) {
    await router.push(performanceEntry)
    return
  }
  await router.push(app.entryPath)
}

function onOutsideClick(event: MouseEvent) {
  if (!open.value) return
  const target = event.target as Node
  if (panel.value?.contains(target) || trigger.value?.contains(target)) return
  close()
}

onMounted(() => document.addEventListener('mousedown', onOutsideClick))
onBeforeUnmount(() => document.removeEventListener('mousedown', onOutsideClick))
</script>

<style scoped>
.app-switcher { display: inline-flex; }
.app-switcher__trigger { display: grid; width: var(--control-height); height: var(--control-height); grid-template-columns: repeat(3, var(--spacing-1)); grid-template-rows: repeat(3, var(--spacing-1)); place-content: center; gap: var(--spacing-1); padding: 0; border: 0; border-radius: var(--radius-md); background: transparent; color: var(--perf-n-600); cursor: pointer; }
.app-switcher__trigger i { display: block; width: var(--spacing-1); height: var(--spacing-1); border-radius: var(--ui-control-border-width); background: currentColor; }
.app-switcher__trigger:hover { background: var(--ui-app-switcher-hover); color: var(--color-primary); }
.app-switcher__trigger:focus-visible { outline: var(--radius-xs) solid var(--color-primary); outline-offset: var(--radius-xs); }

.app-switcher__panel { position: fixed; top: calc(2 * var(--spacing-6)); left: var(--spacing-4); z-index: 3000; width: var(--ui-app-switcher-width); max-width: calc(100vw - var(--spacing-6)); padding: var(--spacing-3); border: var(--ui-control-border-width) solid var(--color-border); border-radius: var(--radius-lg); background: var(--color-bg-card); box-shadow: var(--shadow-popover); }
.app-switcher__title { padding: 0 var(--spacing-1) var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-xs); }
.app-switcher__grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: calc(var(--spacing-1) / 2); }
.app-switcher__item { display: flex; flex-direction: column; align-items: center; gap: calc(var(--spacing-3) / 2); padding: var(--spacing-25) calc(var(--spacing-3) / 2) var(--spacing-2); border: 0; border-radius: var(--radius-md); background: transparent; color: var(--color-text-primary); cursor: pointer; font-size: var(--font-size-xs); text-align: center; }
.app-switcher__item:hover { background: var(--color-bg-hover); color: var(--color-primary); }
.app-switcher__item--active { background: var(--color-primary-light); color: var(--color-primary); }
.app-switcher__item-icon { width: var(--ui-app-switcher-icon-size); height: var(--ui-app-switcher-icon-size); }

.app-switcher-enter-active, .app-switcher-leave-active { transition: opacity 140ms ease, transform 140ms ease; }
.app-switcher-enter-from, .app-switcher-leave-to { opacity: 0; transform: translateY(calc(-1 * var(--spacing-1))); }
</style>
