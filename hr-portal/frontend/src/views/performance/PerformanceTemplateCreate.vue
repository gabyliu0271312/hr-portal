<template>
  <div class="full-screen-modal">
    <UiPageHeader :title="isEditing ? '编辑绩效模板' : '新建绩效模板'" @back="goBackToList">
      <template #actions>
        <UiStepFlow class="step-flow" :steps="steps" :current-step="currentStep" aria-label="创建步骤" />
        <UiButton v-if="currentStep > 0" class="previous-button" variant="secondary" @click="goBack">上一步</UiButton>
        <UiButton class="next-button" variant="primary" :disabled="loadingTemplate || saving" @click="handleNext">{{ currentStep === steps.length - 1 ? '保存' : '下一步' }}</UiButton>
      </template>
    </UiPageHeader>
    <div v-if="usageBannerVisible && usageSummary.cycle_count > 0" class="usage-banner">
      <span class="banner-icon" aria-hidden="true">i</span>
      <div class="banner-copy">已有 <a href="javascript:void(0)" @click="usageDialogOpen = true">{{ usageSummary.cycle_count }} 个周期的项目</a> 使用此模板，新修改将在保存后同步至用户，仅支持编辑所有的参考、提示内容，但无法修改评估流程、数据写入相关的设置。</div>
      <button class="banner-close" type="button" aria-label="关闭提示" @click="usageBannerVisible = false">×</button>
    </div>
    <main class="full-screen-modal-content">
      <section v-if="currentStep === 0" class="basic-info-panel" aria-labelledby="basic-info-title">
        <h1 id="basic-info-title">基本信息</h1><p class="panel-description">请填写绩效模板基本信息</p>
        <form class="basic-info-form" @submit.prevent="goNext">
          <fieldset class="form-item language-field">
            <legend class="field-label">模板语言</legend>
            <p class="field-hint">请确认是否配置双语，进入下一步后，将无法调整</p>
            <div class="language-options">
              <UiCheckbox :model-value="true" disabled compact>中文</UiCheckbox>
              <UiCheckbox v-model="englishEnabled" compact>英文</UiCheckbox>
            </div>
          </fieldset>
          <label class="form-item" :class="{ invalid: nameError }"><span class="field-label">名称<span class="required-mark">*</span></span><input v-model="templateName" class="native-input ui-field-state" maxlength="100" placeholder="请输入模板名称" aria-label="模板名称" :aria-invalid="Boolean(nameError) || undefined" :aria-describedby="nameError ? 'template-name-error' : undefined" /><span v-if="nameError" id="template-name-error" class="field-error">{{ nameError }}</span></label>
          <label class="form-item"><span class="field-label">描述</span><PerformanceTextField v-model="description" type="textarea" aria-label="模板描述" :maxlength="2000" show-count placeholder="请输入模板描述" input-id="template-description" :auto-resize="false" /></label>
          <fieldset class="form-item calculation-field" :class="{ invalid: calculationError }">
            <div class="calculation-heading"><span>配置「计算规则」</span><UiSwitch :model-value="calculationEnabled" aria-label="配置计算规则" @update:model-value="toggleCalculation" /></div>
            <div class="calculation-hint">开启后，可为评估项配置计算规则</div>
            <div v-if="calculationEnabled" class="calculation-options">
              <UiCheckbox v-for="option in calculationOptions" :key="option.key" class="option-row" :model-value="selectedRules.includes(option.key)" :value="option.key" compact @update:model-value="toggleRule(option.key, $event)">
                <span class="option-copy"><strong>{{ option.label }}</strong><small>{{ option.description }}</small></span>
              </UiCheckbox>
            </div>
            <span v-if="calculationError" class="field-error">如果开启计算规则配置，则至少配置一个计算规则</span>
          </fieldset>
        </form>
      </section>
      <PerformanceTemplateWorkflowSettings v-if="currentStep === 1" ref="workflowRef" :template-id="activeTemplateId" @back="goBack" @next="goNext" />
      <PerformanceTemplateContentSettings v-if="currentStep === 2 || contentPreviewNodes !== null" v-show="currentStep === 2" ref="contentSettingsRef" :template-id="activeTemplateId" />
      <PerformanceTemplatePreviewStep v-if="isPreviewStep" :template-id="activeTemplateId" :draft-nodes="contentPreviewNodes ?? undefined" />
      <section v-else-if="currentStep >= 3" class="placeholder-panel" aria-live="polite"><h1>{{ steps[currentStep].label }}</h1><p>当前为前端原型，后续配置功能开放。</p></section>
    </main><div v-if="notice" class="notice" role="alert">{{ notice }}</div>
    <PerformanceTemplateUsageDialog v-model="usageDialogOpen" :semesters="refSemesterActivity" :summary="usageSummary" />
    <PerformanceConfirmDialog v-if="discardContentDraftOpen" v-model="discardContentDraftOpen" message="内容设置有未保存的修改，确定放弃并返回流程设置吗？" cancel-text="继续编辑" confirm-text="放弃修改" @confirm="discardContentDraft" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import UiButton from '@/components/ui/UiButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiPageHeader from '@/components/ui/UiPageHeader.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import UiStepFlow from '@/components/ui/UiStepFlow.vue'
import PerformanceTextField from '@/components/performance/PerformanceTextField.vue'
import { performanceTemplateApi } from '@/api/performance'
import PerformanceTemplateWorkflowSettings from './PerformanceTemplateWorkflowSettings.vue'
import PerformanceTemplateContentSettings from './PerformanceTemplateContentSettings.vue'
import PerformanceTemplatePreviewStep from '@/components/performance/PerformanceTemplatePreviewStep.vue'
import PerformanceTemplateUsageDialog from '@/components/performance/PerformanceTemplateUsageDialog.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import type { PerformanceRefSemesterActivity, PerformanceWorkflowNode } from '@/api/performance'

const router = useRouter()
const workflowRef = ref<InstanceType<typeof PerformanceTemplateWorkflowSettings> | null>(null)
const contentSettingsRef = ref<InstanceType<typeof PerformanceTemplateContentSettings> | null>(null)
const contentPreviewNodes = ref<PerformanceWorkflowNode[] | null>(null)
const discardContentDraftOpen = ref(false)
const templateId = Number(router.currentRoute.value.query.template_id || 0) || null
const activeTemplateId = ref<number | null>(templateId)
const isEditing = computed(() => activeTemplateId.value !== null)
const templateName = ref('')
const description = ref('')
const englishEnabled = ref(false)
const calculationEnabled = ref(false)
const selectedRules = ref<string[]>([])
const currentStep = ref(0)
const nameError = ref('')
const calculationError = ref(false)
const notice = ref('')
const saving = ref(false)
const loadingTemplate = ref(false)
const usageBannerVisible = ref(true)
const usageDialogOpen = ref(false)
const usageSummary = ref({ cycle_count: 0, project_count: 0 })
const refSemesterActivity = ref<PerformanceRefSemesterActivity[]>([])
const calculationOptions = [{ key: 'content', label: '按评估内容计算', description: '可配置环节内的各个评估项评分计算得到环节内的总分' }, { key: 'role', label: '按评估角色计算', description: '可配置不同环节的评估项评分计算得到最终结果' }]
const steps = computed(() => { const result = [{ key: 'basic', label: '基本信息' }, { key: 'flow', label: '流程设置' }, { key: 'content', label: '内容设置' }]; if (calculationEnabled.value) result.push({ key: 'calculation', label: '计算规则' }); result.push({ key: 'preview', label: '模板预览' }); return result })
const isPreviewStep = computed(() => currentStep.value === steps.value.length - 1 && steps.value[currentStep.value]?.key === 'preview')
function toggleCalculation(value: boolean) { calculationEnabled.value = value; calculationError.value = false; selectedRules.value = [] }
function toggleRule(key: string, checked: boolean) {
  selectedRules.value = checked ? [...selectedRules.value, key] : selectedRules.value.filter(rule => rule !== key)
}
function validate() { const name = templateName.value.trim(); if (!name) { nameError.value = '名称为必填'; return false }; nameError.value = ''; if (calculationEnabled.value && selectedRules.value.length === 0) { calculationError.value = true; return false }; calculationError.value = false; return true }
function templatePayload() {
  return {
    name: templateName.value.trim(),
    description: description.value,
    language: 'zh-CN' as const,
    english_enabled: englishEnabled.value,
    audience_settings_enabled: false,
    calculation_enabled: calculationEnabled.value,
    selected_rules: selectedRules.value,
  }
}
async function loadTemplate(id: number) {
  loadingTemplate.value = true
  try {
    const template = await performanceTemplateApi.get(id)
    templateName.value = template.name
    description.value = template.description
    englishEnabled.value = template.english_enabled
    calculationEnabled.value = template.calculation_enabled
    selectedRules.value = [...template.selected_rules]
  } catch (error: any) {
    notice.value = error?.response?.data?.detail?.message || '模板加载失败，请返回列表后重试'
  } finally {
    loadingTemplate.value = false
  }
}
async function loadUsage(id: number) {
  try {
    const data = await performanceTemplateApi.getWorkflow(id)
    usageSummary.value = data.usage_summary || { cycle_count: 0, project_count: 0 }
    refSemesterActivity.value = data.ref_semester_activity || []
  } catch { /* API error is surfaced by the shared client interceptor. */ }
}
async function handleNext() {
  if (currentStep.value === steps.value.length - 1) {
    await saveTemplate()
    return
  }
  if (currentStep.value === 1) {
    await workflowRef.value?.save()
    return
  }
  await goNext()
}
function saveErrorMessage(error: any, fallback: string) {
  const detail = error?.response?.data?.detail
  return (typeof detail === 'string' ? detail : detail?.message) ||
    (!error?.isAxiosError && error instanceof Error ? error.message : '') || fallback
}
async function saveTemplate() {
  if (!activeTemplateId.value || saving.value) return
  saving.value = true
  try {
    if (contentSettingsRef.value?.hasPendingDeletion()) await contentSettingsRef.value.save()
    await performanceTemplateApi.update(activeTemplateId.value, { ...templatePayload(), configuration_completed: true })
    localStorage.setItem('performance-template-draft', JSON.stringify({ name: templateName.value.trim(), description: description.value, englishEnabled: englishEnabled.value, calculationEnabled: calculationEnabled.value, selectedRules: selectedRules.value, templateId: activeTemplateId.value }))
    notice.value = '保存成功'
    await router.push({ name: 'PerformanceTemplates' })
  } catch (error: any) {
    notice.value = saveErrorMessage(error, '模板保存失败，请稍后重试')
  } finally {
    saving.value = false
  }
}
async function goNext() {
  if (currentStep.value === 0) {
    if (!validate() || saving.value) return
    notice.value = ''
    saving.value = true
    try {
      const payload = templatePayload()
      if (activeTemplateId.value) {
        await performanceTemplateApi.update(activeTemplateId.value, payload)
      } else {
        const created = await performanceTemplateApi.create(payload)
        activeTemplateId.value = created.template_id
      }
      localStorage.setItem('performance-template-draft', JSON.stringify({ name: templateName.value.trim(), description: description.value, englishEnabled: englishEnabled.value, calculationEnabled: calculationEnabled.value, selectedRules: selectedRules.value, templateId: activeTemplateId.value }))
      currentStep.value = Math.min(currentStep.value + 1, steps.value.length - 1)
    } catch (error: any) {
      const detail = error?.response?.data?.detail
      const message = (typeof detail === 'string' ? detail : detail?.message) || '模板保存失败，请稍后重试'
      notice.value = message
      if (error?.response?.status === 409) nameError.value = message
    } finally {
      saving.value = false
    }
    return
  }
  if (currentStep.value === 2) {
    if (!activeTemplateId.value || saving.value) return
    saving.value = true
    try {
      if (contentSettingsRef.value?.hasPendingDeletion()) {
        contentPreviewNodes.value = await contentSettingsRef.value.preparePreview()
      } else {
        await contentSettingsRef.value?.save()
        contentPreviewNodes.value = null
      }
      notice.value = ''
      currentStep.value = Math.min(currentStep.value + 1, steps.value.length - 1)
    } catch (error: any) {
      notice.value = saveErrorMessage(error, '内容设置保存失败，请稍后重试')
    } finally {
      saving.value = false
    }
    return
  }
  currentStep.value = Math.min(currentStep.value + 1, steps.value.length - 1)
}
function goBackToList() { void router.push({ name: 'PerformanceTemplates' }) }
function discardContentDraft() {
  discardContentDraftOpen.value = false
  contentPreviewNodes.value = null
  currentStep.value = 1
}
async function goBack() {
  if (saving.value) return
  if (currentStep.value === 2 && contentSettingsRef.value) {
    if (contentSettingsRef.value.hasPendingDeletion()) {
      discardContentDraftOpen.value = true
      return
    }
    try {
      await contentSettingsRef.value.save()
      contentPreviewNodes.value = null
      notice.value = ''
    } catch (error: any) {
      notice.value = saveErrorMessage(error, '内容设置保存失败，请稍后重试')
      return
    }
  }
  if (currentStep.value === 0) goBackToList(); else currentStep.value -= 1
}

onMounted(async () => {
  document.body.style.overflow = 'hidden'
  const step = router.currentRoute.value.query.step
  if (step === 'workflow') currentStep.value = 1
  if (step === 'content') currentStep.value = 2
  if (activeTemplateId.value) {
    await loadTemplate(activeTemplateId.value)
    loadUsage(activeTemplateId.value)
  }
})
onBeforeUnmount(() => { document.body.style.overflow = '' })
</script>

<style scoped>
.template-create-page{min-height:calc(100vh - 56px);background:var(--ui-page-background);color:var(--color-text-primary);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}.create-header{position:relative;display:flex;align-items:center;height:64px;padding:0 24px;background:var(--color-bg-card);border-bottom:1px solid var(--performance-template-header-border)}.back-button{display:flex;align-items:center;gap:8px;border:0;padding:0;background:transparent;color:var(--color-text-primary);font-size:16px;font-weight:600;cursor:pointer}.create-title{margin-left:24px}.step-flow{position:absolute;left:50%;display:flex;align-items:center;transform:translateX(-50%);white-space:nowrap;font-size:14px}.step-item{color:var(--color-text-placeholder)}.step-item.current{color:var(--perf-b-500);font-weight:600}.step-separator{margin:0 16px;color:var(--color-border)}.next-button{min-width:80px;height:32px;margin-left:auto;border:0;border-radius:6px;background:var(--perf-b-500);color:var(--color-bg-card);cursor:pointer}.create-body{display:flex;justify-content:center;padding:32px 24px}.basic-info-panel,.placeholder-panel{width:min(100%,720px);padding:24px 40px 40px;background:var(--color-bg-card);border-radius:8px}h1{margin:0;font-size:20px}.panel-description,.placeholder-panel p{margin:8px 0 28px;color:var(--color-text-tertiary);font-size:14px}.basic-info-form{width:640px;max-width:100%}.form-item{display:block;margin:0 0 24px;border:0;padding:0}.field-label{display:block;margin-bottom:8px;font-size:14px;font-weight:600}.required-mark{margin-left:4px;color:var(--color-text-danger-strong)}.native-input,.native-textarea{width:100%;box-sizing:border-box;border-radius:var(--control-radius);font:inherit;font-size:var(--font-size-md)}.native-input{height:var(--performance-control-height);padding:var(--performance-input-padding-y) var(--input-padding-x)}.native-textarea{min-height:72px;padding:8px 11px 24px;field-sizing:content;resize:none;overflow-y:hidden}.calculation-field.invalid{border-color:var(--color-text-danger-strong)}.field-error{display:block;margin-top:2px;color:var(--color-text-danger-strong);font-size:14px;line-height:21px}.textarea-wrap{position:relative;display:block}.character-count{position:absolute;right:10px;bottom:6px;color:var(--color-text-placeholder);font-size:12px}.field-hint{margin:-2px 0 10px;color:var(--color-text-tertiary);font-size:14px}.option-copy{display:flex;flex-direction:column;gap:var(--radius-xs)}.option-copy strong{font-weight:var(--font-weight-normal)}.option-copy small{color:var(--color-text-tertiary);font-size:var(--font-size-md)}.switch-row{display:flex;align-items:center;gap:10px;color:var(--color-text-tertiary);font-size:14px}.switch{width:36px;height:20px;padding:2px;border:0;border-radius:10px;background:var(--color-border);cursor:pointer}.switch.on{background:var(--perf-b-500)}.switch-thumb{display:block;width:16px;height:16px;border-radius:50%;background:var(--color-bg-card)}.switch.on .switch-thumb{transform:translateX(16px)}.calculation-options{margin-top:12px}.notice{position:fixed;right:24px;bottom:24px;padding:12px 16px;border:1px solid var(--performance-template-error-border);border-radius:6px;background:var(--performance-template-error-background);color:var(--color-text-danger-strong);font-size:14px}@media(max-width:640px){.create-header{height:auto;min-height:112px;flex-wrap:wrap;padding:16px;gap:16px}.step-flow{position:static;order:3;width:100%;transform:none;justify-content:center}.next-button{order:2}.create-body{padding:16px}.basic-info-panel,.placeholder-panel{padding:20px 16px}}
.full-screen-modal {
  position: fixed;
  inset: 0;
  /* 全局 html 有 scrollbar-gutter: stable 会永久预留滚动条槽，inset:0 会少算 10px，
     导致三栏从 679 被压到 674、中线偏移。这里显式取视口宽，对齐 REA 的 1680 满宽。 */
  width: 100vw;
  z-index: 100;
  display: flex;
  flex-direction: column;
  padding-top: 56px;
  overflow: auto;
  background: var(--ui-page-background);
  color: var(--color-text-primary);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
}
.full-screen-modal-header {
  position: absolute;
  inset: 0 0 auto;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 20px 0 16px;
  box-sizing: border-box;
  background: var(--color-bg-card);
  border-bottom: 0.666667px solid rgba(31, 35, 41, 0.15);
}
.full-screen-modal-header-left {
  display: flex;
  align-items: center;
  flex: 0 0 209px;
  width: 209px;
  height: 28px;
}
.full-screen-modal-header-back {
  display: flex;
  align-items: center;
  width: 68px;
  height: 28px;
  flex: 0 0 68px;
  padding: 2px 4px;
  box-sizing: border-box;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text-primary);
  font: 600 16px/24px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  cursor: pointer;
}
.full-screen-modal-header-back:hover { background: rgba(31, 35, 41, 0.15); }
.full-screen-modal-header-back-icon { display: block; width: 20px; height: 20px; flex: 0 0 20px; color: var(--color-text-primary); line-height: 20px; }
.full-screen-modal-header-back-icon svg { display: block; width: 20px; height: 20px; }
.full-screen-modal-header-back-text { display: block; margin-left: 8px; line-height: 24px; }
.full-screen-modal-header-gap { width: 1px; height: 16px; margin: 0 16px 0 12px; background: rgba(31, 35, 41, 0.15); }
.full-screen-modal-header-title { overflow: hidden; min-width: 0; color: var(--color-text-primary); font: 600 16px/24px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; white-space: nowrap; }
.full-screen-modal-header-subtitle { display: none; }
.full-screen-modal-header-right { display: flex; align-items: center; flex: 1; height: 32px; }
.full-screen-modal-header-actions { display: flex; align-items: center; justify-content: flex-end; gap: 12px; flex: 1; height: 32px; }
.full-screen-modal-header .step-flow { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; transform: none; white-space: nowrap; font-size: 14px; line-height: 24px; pointer-events: none; }
.full-screen-modal-header .step-item { color: var(--color-text-tertiary); }
.full-screen-modal-header .step-item.current { color: var(--perf-b-500); font-weight: 600; }
.full-screen-modal-header .step-separator { display: inline-flex; align-items: center; justify-content: center; width: 14px; height: 14px; margin: 0 8px; color: var(--color-border); font-size: 0; line-height: 14px; }
.full-screen-modal-header .step-separator::before { width: 8px; height: 8px; border-top: 2px solid currentColor; border-right: 2px solid currentColor; content: ''; transform: rotate(45deg); }
.full-screen-modal-header .previous-button, .full-screen-modal-header .next-button { position: relative; z-index: 1; display: inline-flex; flex: 0 0 80px; align-items: center; justify-content: center; width: 80px; min-width: 80px; height: 32px; padding: 4px 11px; box-sizing: border-box; border-radius: 6px; font: 400 14px/22px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Microsoft YaHei", sans-serif; white-space: nowrap; cursor: pointer; }
.full-screen-modal-header .previous-button { border: .666667px solid var(--performance-control-border); background: var(--color-bg-card); color: var(--color-text-primary); }
.full-screen-modal-header .next-button { margin-left: 0; border: .666667px solid var(--performance-button-primary, var(--color-primary-hover)); background: var(--performance-button-primary, var(--color-primary-hover)); color: var(--color-bg-card); }
.full-screen-modal-content { display: flex; flex: 1 1 auto; min-height: 0; min-width: 1200px; overflow: auto; background: var(--color-bg-card); }
.usage-banner { display: flex; align-items: center; flex: 0 0 40px; width: 100%; height: 40px; padding: 0 16px; box-sizing: border-box; background: var(--performance-tag-blue-background); font: 400 14px/22px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Microsoft YaHei", sans-serif; }
.banner-icon { width: 16px; height: 16px; margin-right: 8px; border-radius: 50%; background: var(--perf-b-500); color: var(--color-bg-card); text-align: center; font-size: 12px; line-height: 16px; flex: 0 0 16px; }
.banner-copy { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; }
.banner-copy a { color: var(--color-link); }
.banner-close { margin-left: 8px; border: 0; background: transparent; color: var(--color-text-tertiary); font-size: 20px; line-height: 16px; cursor: pointer; }
.full-screen-modal-content .basic-info-panel, .full-screen-modal-content .placeholder-panel { width: auto; min-width: 640px; margin: 20px auto 0; padding: 0; border-radius: 0; background: transparent; }
.full-screen-modal-content .basic-info-panel h1, .full-screen-modal-content .panel-description { display: none; }
.full-screen-modal-content .basic-info-form { width: 640px; }
.language-options { display: inline-flex; flex-wrap: wrap; column-gap: 24px; }
.calculation-options .option-row { display: grid; margin-block: var(--spacing-2); }
.full-screen-modal-content .form-item { margin-bottom: 20px; }
.full-screen-modal-content .form-item.language-field, .full-screen-modal-content .form-item.calculation-field { padding: 0; margin-inline: 0; }
.full-screen-modal-content .field-label { display: flex; align-items: center; min-height: 32px; margin-bottom: 0; padding: 5px 0; box-sizing: border-box; line-height: 22px; }
.full-screen-modal-content .native-input { height: 32px; }
.full-screen-modal-content .form-item .native-input { width: 100%; margin-left: 0; }
/* REA 描述框固定 50 高（不随内容 auto-resize），覆盖 token min-height 49.3333 */
.full-screen-modal-content .performance-text-field.is-textarea .native-textarea { height: 50px; min-height: 50px; resize: none; overflow: hidden; }
.full-screen-modal-content .switch { width: 28px; height: 16px; padding: 2px; }
.full-screen-modal-content .switch-thumb { width: 12px; height: 12px; }
.full-screen-modal-content .switch.on .switch-thumb { transform: translateX(12px); }
.calculation-heading { display: flex; align-items: center; min-height: 22px; }
.calculation-heading > span { margin-right: 8px; color: var(--color-text-primary); font-size: 14px; font-weight: 600; line-height: 22px; }
.calculation-field .switch { position: relative; min-width: 28px; width: 28px; height: 16px; padding: 1px 6px; border: 0; border-radius: 999999px; background: var(--performance-control-border); }
.calculation-field .switch-thumb { position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 999999px; background: var(--color-bg-card); transition: left .12s cubic-bezier(.4, .8, .74, 1); }
.calculation-field .switch.on { background: var(--perf-b-500); }
.calculation-field .switch.on .switch-thumb { transform: none; left: 14px; }
.calculation-hint { margin-top: 4px; color: var(--color-text-tertiary); font-size: 14px; font-weight: 400; line-height: 22px; }
.notice { z-index: var(--z-index-toast); }
</style>





