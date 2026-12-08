<template>
  <PerformanceDialogShell v-model="open" fullscreen title="查看周期环节在绩效评估的使用场景" :show-close="false" dialog-class="cycle-stage-help-dialog">
    <template #header-start>
      <span class="stage-help__header-start">
        <UiButton variant="text" class="stage-help__close" @click="open = false">
          <template #icon><Close /></template>
          关闭
        </UiButton>
      </span>
    </template>
    <div class="stage-help-scroll" tabindex="0" aria-label="使用场景内容">
      <div class="stage-help">
        <PerformancePromptNotice type="info" multiline>若未配置周期环节，不同模板里相同的环节将独立展示；配置周期环节后，不同模板中可归并的环节将自动聚合。</PerformancePromptNotice>
        <section class="stage-help__main">
          <h3>周期环节配置前后对比</h3>
          <p>比如，在一个考核周期内，你作为评估人参与了 2 个使用不同绩效模板的评估项目，且模板 A 和模板 B 都有上级评估环节。</p>
          <PerformanceCycleStageComparison
            scene="workbench"
            before-description="工作台「待办」将出现 2 个上级评估入口，需进入不同入口分别处理 2 个项目的上级评估。"
            after-description="工作台「待办」只出现 1 个上级评估入口，汇总你有权处理的项目。"
          />
        </section>
        <section class="stage-help__related">
          <h3>其他受影响页面</h3>
          <PerformanceCycleStageComparison scene="review" title-prefix="绩效评估（左侧列表）" />
          <p class="stage-help__note">周期概览仅作示意，本期未接入；周期概览和催办功能保持不变。</p>
          <PerformanceCycleStageComparison scene="overview" title-prefix="绩效项目管理（周期概览）" />
        </section>
      </div>
    </div>
  </PerformanceDialogShell>
</template>

<script setup lang="ts">
import { Close } from '@element-plus/icons-vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceCycleStageComparison from './PerformanceCycleStageComparison.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

const open = defineModel<boolean>({ required: true })
</script>

<style scoped>
:global(.cycle-stage-help-dialog .performance-dialog__header) { gap: var(--spacing-4); padding-inline: var(--spacing-5); border-color: var(--perf-n-300); }
:global(.cycle-stage-help-dialog .performance-dialog__header h2) { line-height: var(--performance-rich-text-line-height); }
.stage-help__header-start { display: flex; flex: none; align-items: center; gap: var(--spacing-4); }
.stage-help__header-start::after { content: ''; width: var(--ui-control-border-width); height: var(--spacing-4); background: var(--perf-n-300); }
.stage-help__close { padding-inline: 0; color: var(--color-text-primary); font-size: var(--font-size-lg); font-weight: var(--font-weight-semibold); }
.stage-help__close :deep(.performance-button__content) { gap: var(--spacing-2); }
.stage-help__close svg { display: block; width: var(--font-size-xl); height: var(--font-size-xl); color: var(--color-text-tertiary); }
.stage-help-scroll { overflow: auto; scrollbar-gutter: stable both-edges; background: var(--color-surface-card); }
.stage-help { box-sizing: content-box; max-width: var(--ui-surface-min-width); margin-inline: auto; padding: var(--spacing-5) var(--spacing-4); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.stage-help h3 { display: flex; align-items: center; gap: var(--spacing-2); margin: 0 0 var(--spacing-2); font-size: var(--font-size-lg); font-weight: var(--font-weight-semibold); line-height: var(--performance-rich-text-line-height); }
.stage-help h3::before { content: ''; flex: none; width: calc(var(--ui-control-border-width) * 2); height: var(--spacing-4); background: var(--color-primary); }
.stage-help p { margin: 0 0 var(--spacing-3); }
.stage-help__main { margin-block-start: var(--spacing-4); }
.stage-help__related { margin-block-start: var(--spacing-7); }
.stage-help .stage-help__note { margin-block: var(--spacing-4) var(--spacing-2); color: var(--color-text-tertiary); }
</style>
