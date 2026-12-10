<script setup lang="ts">
/**
 * 按钮级权限封装：根据当前用户对某菜单的操作权限，自动隐藏或置灰
 *
 * <PermissionButton menu="system.users" op="C" type="primary" @click="...">
 *   新建用户
 * </PermissionButton>
 *
 * 无权限时：默认隐藏；mode="disable" 改为置灰
 */
import { computed } from 'vue'
import { ElButton } from 'element-plus'
import { useUserStore } from '@/stores/user'
import UiButton from './ui/UiButton.vue'

const props = defineProps<{
  menu: string
  op: 'V' | 'C' | 'U' | 'D' | 'E'
  mode?: 'hide' | 'disable'
  type?: 'primary' | 'success' | 'warning' | 'danger' | 'info' | 'default' | 'text'
  size?: 'large' | 'default' | 'small'
  variant?: 'link'
  link?: boolean
  plain?: boolean
  disabled?: boolean
}>()

const userStore = useUserStore()
const allowed = computed(() => {
  if (props.op === 'V') {
    return userStore.menus.some((m) => m.code === props.menu)
  }
  return userStore.hasOp(props.menu, props.op)
})
const visible = computed(() => allowed.value || props.mode === 'disable')
const internalDisabled = computed(
  () => props.disabled || (!allowed.value && props.mode === 'disable')
)
</script>

<template>
  <component
    :is="variant === 'link' ? UiButton : ElButton"
    v-if="visible"
    v-bind="variant === 'link' ? { variant, size: size === 'small' ? 'small' : 'default' } : { type, size, link, plain }"
    :disabled="internalDisabled"
    :title="!allowed ? '无权限' : undefined"
  >
    <slot />
  </component>
</template>