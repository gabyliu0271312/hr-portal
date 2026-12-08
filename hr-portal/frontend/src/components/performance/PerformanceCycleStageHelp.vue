<template>
  <PerformanceDialogShell v-model="open" fullscreen title="周期环节在绩效评估的使用场景" :show-close="false" dialog-class="cycle-stage-help-dialog">
    <template #header-start>
      <UiButton variant="text" class="stage-help__close" aria-label="关闭" @click="open = false"><template #icon><Close /></template></UiButton>
    </template>
    <div class="stage-help-scroll" tabindex="0" aria-label="使用场景内容">
      <div class="stage-help">
        <PerformancePromptNotice type="info" multiline>未配置时，各项目的环节独立展示；配置后，兼容环节可在工作台待办和绩效评估入口聚合，不改变原项目的评估任务。</PerformancePromptNotice>
        <section v-for="scene in scenes" :key="scene.title" class="stage-help__scene">
          <h3>{{ scene.title }}</h3>
          <div class="stage-help__pair">
            <section v-for="(example, index) in scene.examples" :key="example.text" class="stage-help__example">
              <h4>{{ index === 0 ? '未配置周期环节' : '已配置周期环节' }}</h4>
              <p>{{ example.text }}</p>
              <div class="stage-help__sample" aria-label="示意">
                <strong>{{ scene.sampleTitle }}</strong>
                <div v-for="row in example.rows" :key="row[0]" class="stage-help__sample-row">
                  <span>{{ row[0] }}</span><small>{{ row[1] }}</small>
                </div>
              </div>
            </section>
          </div>
        </section>
      </div>
    </div>
  </PerformanceDialogShell>
</template>

<script setup lang="ts">
import { Close } from '@element-plus/icons-vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

const open = defineModel<boolean>({ required: true })
const scenes = [
  {
    title: '绩效工作台 · 待办', sampleTitle: '待办任务', examples: [
      { text: '两个项目分别展示待办，需从各自的入口进入。', rows: [['项目 A · 上级评估', '去完成'], ['项目 B · 上级评估', '去完成']] },
      { text: '同周期的上级评估聚合为一条待办，仅包含你有权处理的任务。', rows: [['上级评估', '2 个项目 · 去完成']] },
    ],
  },
  {
    title: '绩效评估 · 左侧环节', sampleTitle: '我团队的绩效', examples: [
      { text: '各项目的上级评估在左侧分别展示。', rows: [['项目 A · 上级评估', '待评估'], ['项目 B · 上级评估', '待评估']] },
      { text: '从一个上级评估入口进入，在内容区切换有权限的项目，进入其原任务列表。', rows: [['上级评估', '统一环节入口'], ['项目 A / 项目 B', '切换项目']] },
    ],
  },
  {
    title: '周期概览 · 仅示意，本期未接入', sampleTitle: '周期概览示意', examples: [
      { text: '示意：按项目分别查看各环节进度。', rows: [['项目 A · 上级评估', '进度示例'], ['项目 B · 上级评估', '进度示例']] },
      { text: '示意：按周期环节查看项目进度。本期周期概览和催办均保持不变。', rows: [['上级评估', '跨项目概览示意']] },
    ],
  },
]
</script>

<style scoped>
.stage-help__close { width: var(--performance-icon-button-size); height: var(--performance-icon-button-size); }
.stage-help__close svg { display: block; width: var(--performance-info-icon-size); height: var(--performance-info-icon-size); }
.stage-help-scroll { overflow: auto; background: var(--color-surface-card); }
.stage-help { box-sizing: content-box; max-width: var(--ui-surface-min-width); margin: 0 auto; padding: var(--spacing-6) var(--spacing-4); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.stage-help h3, .stage-help h4, .stage-help p { margin: 0; }
.stage-help h3 { display: flex; align-items: center; gap: var(--spacing-2); margin-bottom: var(--spacing-3); font-size: var(--font-size-lg); }
.stage-help h3::before { content: ''; inline-size: calc(var(--ui-control-border-width) * 2); block-size: var(--spacing-4); background: var(--color-primary); }
.stage-help h4 { font-size: inherit; }
.stage-help p, .stage-help small { color: var(--color-text-secondary); }
.stage-help__scene { margin-block-start: var(--spacing-6); }
.stage-help__pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--performance-cycle-stage-help-column-min)), 1fr)); gap: var(--spacing-4); }
.stage-help__example { display: flex; min-width: 0; flex-direction: column; gap: var(--spacing-2); padding: var(--spacing-4); border: var(--ui-control-border-width) solid var(--color-line-divider); border-radius: var(--radius-lg); }
.stage-help__sample { display: grid; gap: var(--spacing-2); margin-top: auto; padding: var(--spacing-3); border-radius: var(--radius-lg); background: var(--ui-page-background); }
.stage-help__sample-row { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; column-gap: var(--spacing-3); border-top: var(--ui-control-border-width) solid var(--color-line-divider); padding-top: var(--spacing-2); }
</style>
