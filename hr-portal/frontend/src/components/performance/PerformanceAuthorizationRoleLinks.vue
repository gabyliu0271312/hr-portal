<script setup lang="ts">
import { RouterLink } from 'vue-router'
import UiButton from '@/components/ui/UiButton.vue'

defineProps<{ roles: Array<{ id: number; name: string }> }>()
</script>

<template>
  <div class="authorization-role-links">
    <RouterLink v-for="role in roles" :key="role.id" :to="{ name: 'PerformancePermissionRoleDetail', params: { roleId: role.id } }" custom v-slot="{ href, navigate }">
      <UiButton class="authorization-role-link" variant="text" :href="href" @click="navigate">{{ role.name }}</UiButton>
    </RouterLink>
  </div>
</template>

<style scoped>
.authorization-role-links { display: flex; flex-wrap: wrap; }
.authorization-role-link.performance-button { max-width: 100%; min-height: var(--performance-authorization-role-link-height); height: auto; padding-block: 0; border-width: 0; white-space: normal; overflow-wrap: anywhere; }
</style>
