<template>
  <Teleport to="body">
    <div
      v-if="modelValue"
      class="performance-confirm-overlay"
      :class="{ 'performance-confirm-overlay--role-delete': appearance === 'role-delete' }"
      :data-source-state-id="appearance === 'role-delete' ? 'role-detail-delete-confirm' : appearance === 'project-start' ? 'rea-project-start-confirm' : appearance === 'submit' ? 'rea-overdue-submit-confirm' : appearance === 'workflow-template' ? 'rea-workflow-template-replace-confirm' : 'user-snapspec-20260831-template-delete-confirm'"
      @mousedown.self="appearance !== 'submit' && cancel()"
    >
      <section
        class="performance-confirm-dialog"
        :class="{ 'performance-confirm-dialog--calibration-completion': appearance === 'calibration-completion', 'performance-confirm-dialog--wide': requireConfirm, 'performance-confirm-dialog--primary': confirmVariant === 'primary', 'performance-confirm-dialog--submit': appearance === 'submit', 'performance-confirm-dialog--project-start': appearance === 'project-start', 'performance-confirm-dialog--delegation': appearance === 'delegation', 'performance-confirm-dialog--result-opening': appearance === 'result-opening', 'performance-confirm-dialog--workflow-template': appearance === 'workflow-template' }"
        :role="appearance === 'calibration-completion' ? 'dialog' : 'alertdialog'"
        aria-modal="true"
        aria-labelledby="performance-confirm-title"
        :aria-describedby="subject || description || details.length ? 'performance-confirm-description' : appearance === 'calibration-completion' && $slots.check ? 'performance-confirm-check' : undefined"
        @keydown="onKeydown"
      >
        <header class="performance-confirm-dialog__header">
          <div id="performance-confirm-title" class="performance-confirm-dialog__title">
            <span class="performance-confirm-dialog__icon">
              <slot name="icon"><PerformanceWarningFilledIcon /></slot>
            </span>
            <span class="performance-confirm-dialog__title-content">{{ message }}</span>
          </div>
          <ul v-if="details.length" id="performance-confirm-description" class="performance-confirm-dialog__body performance-confirm-dialog__details"><li v-for="detail in details" :key="detail">{{ detail }}</li></ul>
          <p v-else-if="subject || description" id="performance-confirm-description" class="performance-confirm-dialog__body">
            <template v-if="subject">
              删除后，<span class="performance-confirm-dialog__subject">{{ subject }}</span>将失去本周期「被授权」范围的管理权限，但 Ta 仍拥有自己「当前负责」范围的管理权限。
            </template>
            <span v-else :class="{ 'performance-confirm-dialog__des': requireConfirm }">{{ description }}</span>
          </p>
          <p v-if="errorMessage" class="performance-confirm-dialog__body performance-confirm-dialog__error" role="alert">{{ errorMessage }}</p>
          <div v-if="requireConfirm" class="performance-confirm-dialog__confirm-field">
            <label class="performance-confirm-dialog__confirm-label" :for="confirmInputId">{{ confirmLabel }}<span class="performance-confirm-dialog__required-mark" aria-hidden="true">*</span></label>
            <input :id="confirmInputId" v-model="confirmInput" class="performance-confirm-dialog__confirm-input ui-field-state" type="text" autocomplete="off" :disabled="loading" />
          </div>
          <div v-if="$slots.check" id="performance-confirm-check" class="performance-confirm-dialog__check-field"><slot name="check" /></div>
        </header>
        <footer class="performance-confirm-dialog__footer">
          <div v-if="$slots['footer-left']" class="performance-confirm-dialog__footer-left"><slot name="footer-left" /></div>
          <div class="performance-confirm-dialog__footer-actions">
            <button v-if="showCancel" ref="cancelRef" class="performance-confirm-dialog__button performance-confirm-dialog__button--cancel" type="button" :disabled="loading" @click="cancel">{{ cancelText }}</button>
            <UiButton
              v-if="appearance === 'workflow-template'" ref="confirmRef" variant="primary" :loading="loading"
              :aria-disabled="!canConfirm || undefined" :title="!canConfirm ? '预设流程未配置，暂不可替换' : undefined"
              @click="canConfirm && !loading && $emit('confirm')"
            >{{ confirmText }}</UiButton>
            <UiButton v-else-if="appearance === 'calibration-completion'" ref="confirmRef" class="performance-confirm-dialog__button--danger" :variant="confirmVariant === 'primary' ? 'primary' : 'danger'" :disabled="!canConfirm" :loading="loading" @click="$emit('confirm')">{{ confirmText }}</UiButton>
            <button v-else ref="confirmRef" class="performance-confirm-dialog__button performance-confirm-dialog__button--danger" type="button" :disabled="loading || !canConfirm" :aria-busy="loading" @click="$emit('confirm')">{{ confirmText }}</button>
          </div>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceWarningFilledIcon from './PerformanceWarningFilledIcon.vue'

const props = withDefaults(defineProps<{
  modelValue: boolean
  message?: string
  subject?: string
  description?: string
  details?: string[]
  cancelText?: string
  showCancel?: boolean
  dismissible?: boolean
  confirmText?: string
  loading?: boolean
  requireConfirm?: boolean
  confirmLabel?: string
  confirmDisabled?: boolean
  confirmVariant?: 'danger' | 'primary'
  errorMessage?: string
  appearance?: 'default' | 'submit' | 'project-start' | 'delegation' | 'result-opening' | 'calibration-completion' | 'workflow-template' | 'role-delete'
}>(), {
  message: '后续配置项目将无法使用该模板，确定删除吗？',
  subject: '',
  description: '',
  details: () => [],
  cancelText: '保留',
  showCancel: true,
  dismissible: true,
  confirmText: '删除',
  loading: false,
  requireConfirm: false,
  confirmLabel: '输入「确认删除」以确认当前操作',
  confirmDisabled: false,
  confirmVariant: 'danger',
  errorMessage: '',
  appearance: 'default',
})

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  confirm: []
}>()

const cancelRef = ref<HTMLButtonElement | null>(null)
const confirmRef = ref<HTMLButtonElement | { $el: HTMLButtonElement } | null>(null)
const confirmInput = ref('')
const confirmInputId = 'performance-confirm-delete-input'
let returnFocus: HTMLElement | null = null
let previousOverflow = ''
let pageLocked = false

const canConfirm = computed(() => !props.confirmDisabled && (!props.requireConfirm || confirmInput.value.trim() === '确认删除'))

function restorePage() {
  if (!pageLocked) return
  pageLocked = false
  document.body.style.overflow = previousOverflow
  const target = returnFocus
  void nextTick(() => { if (!pageLocked) target?.focus() })
}

function cancel() {
  if (props.loading || !props.dismissible) return
  emit('update:modelValue', false)
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (props.appearance === 'calibration-completion') event.stopPropagation()
    event.preventDefault()
    cancel()
    return
  }
  if (event.key !== 'Tab') return
  const controls = Array.from((event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), [tabindex="0"]'))
  const first = controls[0]
  const last = controls.at(-1)
  if (!first || !last) { event.preventDefault(); return }
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

watch(() => props.modelValue, (visible) => {
  if (visible) {
    returnFocus = document.activeElement as HTMLElement | null
    previousOverflow = document.body.style.overflow
    pageLocked = true
    document.body.style.overflow = 'hidden'
    confirmInput.value = ''
    void nextTick(() => { if (pageLocked) { const target = props.appearance === 'submit' || !props.showCancel ? confirmRef.value : cancelRef.value; (target && '$el' in target ? target.$el : target)?.focus() } })
  } else {
    restorePage()
  }
}, { immediate: true })

onBeforeUnmount(() => {
  if (props.modelValue) restorePage()
})
</script>

<style scoped>
.performance-confirm-dialog--primary .performance-confirm-dialog__button--danger{border-color:var(--color-action-primary);background:var(--color-action-primary);color:var(--color-surface-card)}
.performance-confirm-dialog--primary .performance-confirm-dialog__button--danger:hover:not(:disabled){border-color:var(--color-action-primary-hover);background:var(--color-action-primary-hover);color:var(--color-surface-card)}
.performance-confirm-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--performance-confirm-z-index);
  display: grid;
  place-items: center;
  padding: var(--spacing-4);
  box-sizing: border-box;
  background: var(--performance-overlay);
}

.performance-confirm-dialog {
  --performance-confirm-width: var(--performance-dialog-width);
  width: min(var(--performance-confirm-width), calc(100vw - var(--performance-dialog-viewport-inset)));
  max-height: calc(100vh - var(--performance-dialog-viewport-inset));
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: var(--performance-dialog-radius);
  background: var(--color-surface-card);
  box-shadow: var(--performance-dialog-shadow);
  color: var(--color-text-primary);
  font-family: var(--font-sans);
}

.performance-confirm-dialog__details { padding:0; list-style:none; }
.performance-confirm-dialog__details li { display:flex; align-items:flex-start; gap:var(--spacing-2); margin-bottom:var(--spacing-2); }
.performance-confirm-dialog__details li::before { content:''; flex:0 0 var(--performance-confirm-bullet-size); width:var(--performance-confirm-bullet-size); height:var(--performance-confirm-bullet-size); margin-top:var(--spacing-2); border-radius:var(--radius-pill); background:var(--color-primary); }
.performance-confirm-dialog--wide {
  --performance-confirm-width: var(--performance-dialog-wide-width);
}

.performance-confirm-dialog__header {
  display: flex;
  flex-direction: column;
  min-height: var(--performance-dialog-header-min-height);
  max-height: calc(100vh - var(--performance-dialog-footer-height) - var(--performance-dialog-viewport-inset));
  overflow: auto;
  padding: var(--performance-dialog-padding);
  box-sizing: border-box;
}

.performance-confirm-dialog__title {
  display: flex;
  align-items: baseline;
  width: 100%;
  font-size: var(--font-size-lg);
  font-weight: 600;
  line-height: var(--performance-dialog-header-title-line-height);
}

.performance-confirm-dialog__icon {
  display: flex;
  align-items: baseline;
  margin-right: var(--spacing-4);
  box-sizing: border-box;
  color: var(--color-text-warning-strong);
  font-size: var(--font-size-lg);
  font-weight: 600;
  line-height: var(--performance-dialog-header-title-line-height);
}

.performance-confirm-dialog__icon svg {
  display: inline-block;
  overflow: hidden;
  width: var(--performance-dialog-icon-size);
  height: var(--performance-dialog-icon-size);
  min-width: 0;
  min-height: 0;
  box-sizing: border-box;
  line-height: var(--performance-dialog-header-title-line-height);
}

.performance-confirm-dialog__title-content {
  overflow: hidden auto;
  color: var(--color-text-primary);
}

.performance-confirm-dialog__body {
  margin: var(--performance-dialog-body-gap) 0 0 var(--performance-dialog-body-indent);
  font-size: var(--font-size-md);
  font-weight: 400;
  line-height: var(--performance-button-line-height);
  color: var(--color-text-primary);
}

.performance-confirm-dialog__subject { display: inline; white-space: nowrap; color: var(--color-action-primary); }
.performance-confirm-dialog__des { display: block; margin-top: var(--spacing-1); color: var(--color-text-secondary); }

.performance-confirm-dialog__error { color: var(--performance-field-error-color); }
.performance-confirm-dialog__check-field { display: flex; margin-top: var(--spacing-2); }
.performance-confirm-dialog--submit .performance-confirm-dialog__check-field { margin: var(--spacing-2) 0 0 var(--performance-dialog-body-indent); }
.performance-confirm-dialog__confirm-field {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-2);
  margin-top: var(--performance-confirm-field-gap);
}

.performance-confirm-dialog__confirm-label {
  font-size: var(--font-size-md);
  font-weight: 400;
  line-height: var(--performance-button-line-height);
  color: var(--color-text-primary);
}

.performance-confirm-dialog__required-mark {
  margin-left: var(--ui-radio-focus-width);
  font-family: SimSun, sans-serif;
  color: var(--color-text-danger-strong);
}

.performance-confirm-dialog__confirm-input {
  width: 100%;
  height: var(--performance-dialog-viewport-inset);
  padding: var(--spacing-1) var(--spacing-2) var(--spacing-1) var(--performance-button-padding-x);
  box-sizing: border-box;
  border-radius: var(--performance-control-radius);
  font: 400 var(--font-size-md)/var(--performance-button-line-height) var(--font-sans);
}

.performance-confirm-dialog__confirm-input:not(:disabled) {
  color: var(--color-text-primary);
  background: var(--color-surface-card);
}

.performance-confirm-dialog__footer {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-end;
  justify-content: flex-end;
  gap: var(--performance-dialog-footer-gap);
  min-height: var(--performance-dialog-footer-height);
  padding: 0 var(--performance-dialog-padding) var(--spacing-3);
  box-sizing: border-box;
}

.performance-confirm-dialog__footer-left {
  display: flex;
  align-items: center;
  margin-right: auto;
  font-size: var(--font-size-md);
  line-height: var(--performance-button-line-height);
}

.performance-confirm-dialog__footer-actions {
  display: flex;
  align-items: flex-end;
  gap: var(--performance-dialog-footer-gap);
}

.performance-confirm-dialog__button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--performance-button-min-width);
  min-width: var(--performance-button-min-width);
  height: var(--performance-button-height);
  padding: var(--spacing-1) var(--performance-button-padding-x);
  box-sizing: border-box;
  border: var(--ui-control-border-width) solid;
  border-radius: var(--performance-button-radius);
  font: var(--performance-button-font-weight) var(--performance-button-font-size)/var(--performance-button-line-height) var(--font-sans);
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.1s ease-in, background-color 0.1s ease-in, border-color 0.1s ease-in;
}

.performance-confirm-dialog__button--cancel {
  border-color: var(--performance-button-secondary-border);
  background: var(--color-surface-card);
  color: var(--performance-button-secondary-text);
}

.performance-confirm-dialog__button--danger {
  border-color: var(--color-text-danger-strong);
  background: var(--color-surface-card);
  color: var(--color-text-danger-strong);
}

.performance-confirm-dialog__button:focus-visible {
  outline: var(--ui-radio-focus-width) solid var(--performance-dialog-focus-ring);
  outline-offset: var(--ui-radio-focus-width);
}

.performance-confirm-dialog__button--cancel:hover:not(:disabled) {
  background: var(--performance-dialog-cancel-hover);
}

.performance-confirm-dialog__button--danger:hover:not(:disabled) {
  background: var(--performance-button-danger-outline-hover-background);
  color: var(--color-text-danger-strong);
}

.performance-confirm-dialog__button:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.performance-confirm-dialog--delegation { --performance-confirm-width:var(--performance-dialog-wide-width); }
.performance-confirm-overlay:has(.performance-confirm-dialog--delegation) { background:var(--performance-overlay-dark); z-index:calc(var(--performance-confirm-z-index) + 2); }
.performance-confirm-dialog--delegation .performance-confirm-dialog__header { min-height:0; }
.performance-confirm-dialog--delegation .performance-confirm-dialog__body { margin:var(--spacing-2) 0 var(--spacing-5) var(--performance-dialog-body-indent); color:var(--color-text-secondary); }
.performance-confirm-dialog--delegation .performance-confirm-dialog__footer { padding:0 var(--performance-dialog-header-title-line-height) var(--performance-dialog-header-title-line-height); }
.performance-confirm-dialog--delegation .performance-confirm-dialog__button { font-weight:400; }
.performance-confirm-dialog--submit{--performance-confirm-width:var(--performance-dialog-width);width:min(var(--performance-dialog-width),calc(100vw - var(--performance-dialog-viewport-inset) * 2));max-height:calc(100vh - var(--performance-dialog-viewport-inset) * 2);border-radius:var(--spacing-2);box-shadow:none}
.performance-confirm-overlay:has(.performance-confirm-dialog--submit){padding:var(--performance-dialog-viewport-inset);background:var(--performance-overlay-dark)}
.performance-confirm-dialog--submit .performance-confirm-dialog__header{flex:1 1 auto;min-height:0;max-height:calc(100vh - var(--performance-confirm-submit-viewport-height));padding:var(--performance-dialog-header-title-line-height)}
.performance-confirm-dialog--submit .performance-confirm-dialog__title{align-items:flex-start;min-height:var(--performance-dialog-header-title-line-height)}
.performance-confirm-dialog--submit .performance-confirm-dialog__icon{height:var(--performance-dialog-header-title-line-height);align-items:center;line-height:0}
.performance-confirm-dialog--submit .performance-confirm-dialog__body{margin:var(--spacing-2) 0 0 var(--performance-dialog-body-indent);font-size:var(--font-size-md);line-height:var(--performance-button-line-height)}
.performance-confirm-dialog--submit .performance-confirm-dialog__icon{color:var(--color-action-primary)}
.performance-confirm-dialog--submit .performance-confirm-dialog__body{color:var(--performance-text-secondary)}
.performance-confirm-dialog--submit .performance-confirm-dialog__footer{min-height:var(--performance-dialog-footer-height);padding:0 var(--performance-dialog-header-title-line-height) var(--performance-dialog-header-title-line-height);gap:var(--spacing-3)}
.performance-confirm-dialog--submit .performance-confirm-dialog__footer-left{margin-right:auto;padding-right:var(--spacing-3)}
.performance-confirm-dialog--submit .performance-confirm-dialog__footer-actions{display:flex;align-items:flex-end;gap:var(--spacing-3);margin-left:auto}
.performance-confirm-dialog--submit .performance-confirm-dialog__button{height:var(--performance-dialog-viewport-inset);min-width:var(--performance-dialog-button-width);padding:var(--spacing-1) var(--performance-button-padding-x);font-weight:400;font-size:var(--font-size-md);line-height:var(--performance-button-line-height);border-radius:var(--performance-button-radius)}
.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger{background:var(--color-primary-hover);border-color:var(--color-primary-hover);color:var(--color-surface-card)}
.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger:hover:not(:disabled){background:var(--performance-button-primary-hover-background);border-color:var(--performance-button-primary-hover-background);color:var(--color-surface-card)}
.performance-confirm-dialog--submit .performance-confirm-dialog__button--danger:active:not(:disabled){background:var(--performance-confirm-submit-active);border-color:var(--performance-confirm-submit-active);color:var(--color-surface-card)}
.performance-confirm-dialog--submit .performance-confirm-dialog__button--cancel:active:not(:disabled){background:var(--color-surface-disabled)}
.performance-confirm-dialog--calibration-completion{--performance-confirm-width:var(--performance-dialog-wide-width)}
.performance-confirm-dialog--calibration-completion .performance-confirm-dialog__check-field{display:block;margin-inline-start:var(--performance-dialog-body-indent)}
.performance-confirm-dialog--calibration-completion .performance-confirm-dialog__header{min-height:0}
.performance-confirm-dialog--calibration-completion .performance-confirm-dialog__title{align-items:flex-start;font-size:var(--performance-dialog-header-title-size);line-height:var(--performance-dialog-header-title-line-height);font-weight:var(--performance-dialog-header-title-weight)}
.performance-confirm-dialog--calibration-completion .performance-confirm-dialog__icon{align-items:center;color:var(--performance-dialog-warning-icon)}
.performance-confirm-dialog--calibration-completion .performance-confirm-dialog__footer{padding-bottom:var(--performance-dialog-padding)}
.performance-confirm-dialog--project-start { --performance-confirm-width: var(--performance-project-start-dialog-width); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__header { min-height: 0; }
.performance-confirm-dialog--project-start .performance-confirm-dialog__title { align-items: flex-start; font-size: var(--performance-dialog-header-title-size); line-height: var(--performance-dialog-header-title-line-height); font-weight: var(--performance-dialog-header-title-weight); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__icon { align-items: center; color: var(--color-text-warning-strong); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__details { padding-left: var(--performance-project-start-bullet-indent); list-style: disc; }
.performance-confirm-dialog--project-start .performance-confirm-dialog__details li { display: list-item; margin: 0; }
.performance-confirm-dialog--project-start .performance-confirm-dialog__details li + li { margin-top: var(--spacing-2); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__details li::before { content: none; }
.performance-confirm-dialog--project-start .performance-confirm-dialog__details li::marker { color: var(--color-text-placeholder); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__footer { padding: 0 var(--performance-dialog-padding) var(--performance-dialog-padding); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__button--danger { background: var(--color-primary-hover); border-color: var(--color-primary-hover); color: var(--color-surface-card); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__button--danger:hover:not(:disabled) { background: var(--performance-button-primary-hover-background); border-color: var(--performance-button-primary-hover-background); color: var(--color-surface-card); }
.performance-confirm-dialog--project-start .performance-confirm-dialog__button--danger:active:not(:disabled) { background: var(--performance-confirm-submit-active); border-color: var(--performance-confirm-submit-active); }
.performance-confirm-dialog--result-opening{--color-action-primary:var(--color-primary-hover)}
.performance-confirm-dialog--result-opening .performance-confirm-dialog__title{align-items:flex-start}
.performance-confirm-dialog--result-opening .performance-confirm-dialog__icon{align-items:center;color:var(--color-action-primary)}
.performance-confirm-dialog--result-opening .performance-confirm-dialog__footer{padding-bottom:var(--performance-dialog-padding)}
.performance-confirm-overlay:has(.performance-confirm-dialog--workflow-template) { background: var(--performance-overlay-dark); }
.performance-confirm-dialog--workflow-template { box-shadow: none; }
.performance-confirm-dialog--workflow-template .performance-confirm-dialog__header { min-height: 0; }
.performance-confirm-dialog--workflow-template .performance-confirm-dialog__title { align-items: flex-start; }
.performance-confirm-dialog--workflow-template .performance-confirm-dialog__icon { flex: none; }
.performance-confirm-dialog--workflow-template .performance-confirm-dialog__footer { padding-bottom: var(--performance-dialog-padding); }
.performance-confirm-dialog--workflow-template .performance-button--primary[aria-disabled='true'] { cursor: not-allowed; }
.performance-confirm-overlay--role-delete { background: var(--performance-overlay-dark); }
.performance-confirm-overlay--role-delete .performance-confirm-dialog__title { align-items: flex-start; }
.performance-confirm-overlay--role-delete .performance-confirm-dialog__icon { flex: none; }
.performance-confirm-overlay--role-delete .performance-confirm-dialog__footer { padding-bottom: var(--performance-dialog-padding); }
</style>
