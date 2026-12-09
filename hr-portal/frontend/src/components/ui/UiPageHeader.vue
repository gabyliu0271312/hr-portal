<script setup lang="ts">
import SpaceLeftOutlinedIcon from '../performance/SpaceLeftOutlinedIcon.vue'

defineProps<{ title: string; titleId?: string; embedded?: boolean }>()
const emit = defineEmits<{ back: [] }>()
</script>

<template>
  <header class="full-screen-modal-header" :class="{ 'ui-page-header--embedded': embedded }">
    <div class="full-screen-modal-header-left">
      <button class="full-screen-modal-header-back" type="button" aria-label="返回" @click="emit('back')">
        <SpaceLeftOutlinedIcon class="full-screen-modal-header-back-icon" />
        <span v-if="!embedded" class="full-screen-modal-header-back-text">返回</span>
      </button>
      <span v-if="!embedded" class="full-screen-modal-header-gap" aria-hidden="true"></span>
      <span :id="titleId" class="full-screen-modal-header-title">{{ title }}</span>
      <span class="full-screen-modal-header-subtitle"><slot name="subtitle" /></span>
    </div>
    <div class="full-screen-modal-header-right">
      <div class="full-screen-modal-header-actions"><slot name="actions" /></div>
    </div>
  </header>
</template>

<style scoped>
.full-screen-modal-header {
  position: absolute;
  inset: 0 0 auto;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-width: 0;
  height: var(--layout-topbar-height);
  padding: 0 var(--spacing-5) 0 var(--spacing-4);
  box-sizing: border-box;
  background: var(--color-surface-card);
  border-bottom: var(--ui-header-border-bottom);
}
.full-screen-modal-header-left {
  display: flex;
  align-items: center;
  min-width: 0;
  height: var(--performance-header-inner-height);
}
.full-screen-modal-header-back {
  width: var(--performance-header-back-width);
  height: var(--performance-header-inner-height);
  display: flex;
  flex: 0 0 var(--performance-header-back-width);
  align-items: center;
  padding: var(--ui-page-header-back-padding-y) var(--spacing-1);
  box-sizing: border-box;
  border: 0;
  border-radius: var(--performance-control-radius);
  background: transparent;
  color: var(--color-text-primary);
  font: var(--performance-header-title-weight) var(--performance-header-title-size)/var(--performance-header-title-line-height) var(--font-sans);
  cursor: pointer;
}
.full-screen-modal-header-back:hover {
  background: var(--color-line-divider);
}
.full-screen-modal-header-back:focus-visible {
  outline: var(--ui-page-header-focus-width) solid var(--color-primary);
  outline-offset: var(--ui-page-header-focus-width);
}
.full-screen-modal-header-back-icon {
  width: var(--performance-header-icon-size);
  height: var(--performance-header-icon-size);
  display: block;
  flex: 0 0 var(--performance-header-icon-size);
  color: var(--color-text-primary);
}
.full-screen-modal-header-back-text {
  display: block;
  margin-left: var(--spacing-2);
  line-height: var(--performance-header-title-line-height);
}
.full-screen-modal-header-gap {
  width: var(--ui-control-border-width);
  height: var(--performance-header-divider-height);
  flex: 0 0 var(--ui-control-border-width);
  margin: 0 var(--spacing-4) 0 var(--spacing-3);
  background: var(--color-line-divider);
}
.full-screen-modal-header-title {
  min-width: 0;
  overflow: hidden;
  color: var(--color-text-primary);
  font: var(--performance-header-title-weight) var(--performance-header-title-size)/var(--performance-header-title-line-height) var(--font-sans);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.full-screen-modal-header-subtitle {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  margin-left: var(--performance-header-title-desc-gap);
}
.full-screen-modal-header-subtitle:empty {
  display: none;
}
.full-screen-modal-header-right {
  height: var(--performance-control-height);
  display: flex;
  flex: 1;
  align-items: center;
}
.full-screen-modal-header-actions {
  height: var(--performance-control-height);
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: flex-end;
  gap: var(--performance-header-action-gap);
}
.ui-page-header--embedded { position: relative; inset: auto; z-index: auto; height: auto; padding: 0; border: 0; background: transparent; }
.ui-page-header--embedded .full-screen-modal-header-left { gap: var(--spacing-2); margin-inline-end: var(--spacing-6); }
.ui-page-header--embedded .full-screen-modal-header-back { width: var(--performance-button-height-small); height: var(--performance-button-height-small); flex-basis: var(--performance-button-height-small); padding: var(--spacing-1); justify-content: center; }
.ui-page-header--embedded .full-screen-modal-header-title { font: var(--font-weight-semibold) var(--ui-page-title-size)/var(--ui-page-title-line-height) var(--performance-ui-font-family); }
.ui-page-header--embedded .full-screen-modal-header-subtitle { margin-inline-start: 0; }
.ui-page-header--embedded .full-screen-modal-header-actions { gap: var(--spacing-2); }
</style>

