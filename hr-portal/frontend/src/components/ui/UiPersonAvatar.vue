<template>
  <span class="ui-person-avatar" :style="size ? { '--ui-person-avatar-size': size } : undefined" aria-hidden="true">
    <img v-if="avatarUrl && !imageFailed" :key="avatarUrl" :src="avatarUrl" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" @error="imageFailed = true" />
    <span v-else-if="fallbackText">{{ fallbackText }}</span>
    <UserFilled v-else class="ui-person-avatar__icon" />
  </span>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { UserFilled } from '@element-plus/icons-vue'

const props = defineProps<{ avatarUrl?: string | null; fallbackText?: string | null; size?: string }>()
const imageFailed = ref(false)
watch(() => props.avatarUrl, () => { imageFailed.value = false })
</script>

<style scoped>
.ui-person-avatar {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: var(--ui-person-avatar-size, var(--spacing-7));
  height: var(--ui-person-avatar-size, var(--spacing-7));
  border-radius: 50%;
  overflow: hidden;
  background: var(--performance-member-avatar-background);
  color: var(--performance-member-avatar-color);
  font-size: var(--font-size-sm);
  vertical-align: middle;
}
.ui-person-avatar > img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.ui-person-avatar__icon { width: 60%; height: 60%; }
</style>
