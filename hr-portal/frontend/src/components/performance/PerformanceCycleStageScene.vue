<template>
  <div class="stage-scene" role="img" :aria-label="descriptions[scene][configured ? 1 : 0]">
    <div class="stage-scene__screen" aria-hidden="true">
      <div class="stage-scene__header">
        <strong>绩效管理</strong>
        <span :class="{ 'stage-scene__active': scene === 'workbench' }">首页</span>
        <span :class="{ 'stage-scene__active': scene === 'review' }">绩效评估</span>
        <span v-if="scene === 'overview'" class="stage-scene__active">项目管理</span>
        <span class="stage-scene__search"><Search /> 搜索</span>
      </div>
      <div v-if="scene === 'workbench'" class="stage-scene__home">
        <span class="stage-scene__placeholder stage-scene__home-title" />
        <div class="stage-scene__workbench">
          <div class="stage-scene__workbench-main">
            <div class="stage-scene__panel stage-scene__steps">
              <span v-for="step in steps" :key="step" class="stage-scene__step"><i /><i /><b /></span>
            </div>
            <div class="stage-scene__panel stage-scene__tasks">
              <div class="stage-scene__tabs"><span class="stage-scene__active">待完成 {{ taskSources.length }}</span><span>已完成</span></div>
              <div v-for="source in taskSources" :key="source" class="stage-scene__task">
                <CircleCheck />
                <span>上级评估<small>{{ source }}</small></span>
                <span class="stage-scene__action">去完成</span>
              </div>
            </div>
          </div>
          <div class="stage-scene__panel stage-scene__profile"><i /><i /><i /></div>
        </div>
      </div>
      <div v-else class="stage-scene__details">
        <div class="stage-scene__panel stage-scene__menu">
          <strong>{{ scene === 'review' ? '我团队的绩效' : '项目管理' }}</strong>
          <span v-for="(item, index) in menuItems" :key="item" :class="{ 'stage-scene__selected': index === 0 }">{{ item }}</span>
        </div>
        <div class="stage-scene__panel stage-scene__results">
          <strong>{{ scene === 'review' ? '上级评估' : '周期概览' }}</strong>
          <div class="stage-scene__tabs">
            <span v-for="(tab, index) in resultTabs" :key="tab" :class="{ 'stage-scene__active': index === 0 }">{{ tab }}</span>
          </div>
          <div class="stage-scene__record stage-scene__record--heading">
            <span>{{ scene === 'review' ? '被评估人' : '项目' }}</span><span>{{ scene === 'review' ? '评估状态' : '环节进度' }}</span>
          </div>
          <div v-for="row in rows" :key="row" class="stage-scene__record">
            <span v-if="scene === 'overview'">{{ row }}</span><i v-else />
            <i />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script lang="ts">
export type StageHelpScene = 'workbench' | 'review' | 'overview'
</script>

<script setup lang="ts">
import { computed } from 'vue'
import { CircleCheck, Search } from '@element-plus/icons-vue'

const props = defineProps<{ scene: StageHelpScene; configured: boolean }>()
const projects = ['项目 A', '项目 B']
const steps = ['目标制定', '员工自评', '上级评估', '结果沟通', '结束']
const descriptions = {
  workbench: ['工作台示意：有两个独立的上级评估待办入口', '工作台示意：两个项目的上级评估合为一个待办入口'],
  review: ['绩效评估示意：左侧按项目分别显示上级评估', '绩效评估示意：左侧显示一个上级评估入口，右侧切换有权处理的项目'],
  overview: ['周期概览示意：按项目查看进度', '周期概览示意：按周期环节查看项目进度，本期未接入'],
}
const taskSources = computed(() => props.configured ? ['同周期有权处理的项目'] : projects)
const menuItems = computed(() => props.scene === 'overview'
  ? ['周期概览', ...projects]
  : props.configured ? ['上级评估'] : projects.map(project => `上级评估 · ${project}`))
const resultTabs = computed(() => props.scene === 'overview'
  ? (props.configured ? ['上级评估'] : projects)
  : (props.configured ? projects : projects.slice(0, 1)))
const rows = computed(() => props.scene === 'overview' ? (props.configured ? projects : projects.slice(0, 1)) : ['评估对象 A', '评估对象 B', '评估对象 C'])
</script>

<style scoped>
.stage-scene { width: min(100%, var(--performance-cycle-stage-figure-width)); container-type: inline-size; }
.stage-scene__screen {
  display: flex;
  flex-direction: column;
  aspect-ratio: var(--performance-cycle-stage-figure-ratio);
  background: var(--perf-n-200);
  color: var(--color-text-primary);
  font-size: var(--performance-cycle-stage-figure-font-size);
  line-height: var(--line-height-tight);
}
.stage-scene__header { display: flex; align-items: center; gap: var(--spacing-2); padding: var(--spacing-1) var(--spacing-2); background: var(--color-surface-card); }
.stage-scene__search { display: flex; flex: 0 1 22%; align-items: center; gap: var(--spacing-1); margin-inline-start: auto; color: var(--color-text-tertiary); }
.stage-scene__search svg { width: var(--performance-cycle-stage-figure-font-size); height: var(--performance-cycle-stage-figure-font-size); }
.stage-scene__home { display: flex; flex: 1; flex-direction: column; gap: var(--spacing-2); padding: var(--spacing-2) var(--spacing-3); }
.stage-scene__placeholder, .stage-scene__step i, .stage-scene__profile i, .stage-scene__record i { display: block; width: 65%; height: var(--radius-md); border-radius: var(--radius-sm); background: var(--perf-n-200); }
.stage-scene__home-title { width: 18%; background: var(--perf-n-300); }
.stage-scene__workbench, .stage-scene__details { display: grid; min-height: 0; flex: 1; gap: var(--spacing-2); }
.stage-scene__workbench { grid-template-columns: minmax(0, 5fr) minmax(0, 2fr); }
.stage-scene__workbench-main { display: grid; grid-template-rows: auto 1fr; gap: var(--spacing-2); }
.stage-scene__panel { min-width: 0; padding: var(--spacing-2); border-radius: var(--radius-xs); background: var(--color-surface-card); }
.stage-scene__steps { display: flex; }
.stage-scene__step { display: grid; flex: 1; justify-items: center; gap: var(--radius-xs); }
.stage-scene__step i + i { width: 45%; }
.stage-scene__step b { width: var(--spacing-1); height: var(--spacing-1); border-radius: var(--radius-pill); background: var(--color-success); }
.stage-scene__profile { display: grid; align-self: start; justify-items: center; gap: var(--spacing-1); }
.stage-scene__profile i:first-child { width: var(--spacing-5); height: var(--spacing-5); border-radius: var(--radius-pill); }
.stage-scene__profile i:last-child { width: 85%; }
.stage-scene__tabs { display: flex; flex-wrap: wrap; gap: var(--spacing-2); margin-bottom: var(--spacing-1); border-bottom: var(--ui-control-border-width) solid var(--perf-n-200); }
.stage-scene__tabs span { padding-block: var(--spacing-1); }
.stage-scene__active { color: var(--color-primary-hover); }
.stage-scene__tabs .stage-scene__active { border-bottom: var(--ui-control-border-width) solid currentColor; }
.stage-scene__task { display: flex; align-items: center; gap: var(--spacing-1); padding-block: var(--spacing-1); }
.stage-scene__task svg { flex: none; width: var(--spacing-3); height: var(--spacing-3); color: var(--color-primary); }
.stage-scene__task small { display: block; color: var(--color-text-tertiary); font-size: inherit; }
.stage-scene__action { margin-inline-start: auto; padding: var(--radius-xs) var(--spacing-1); border: var(--ui-control-border-width) solid var(--color-primary); border-radius: var(--radius-xs); color: var(--color-primary-hover); white-space: nowrap; }
.stage-scene__details { grid-template-columns: minmax(0, 1fr) minmax(0, 3fr); padding: var(--spacing-2); }
.stage-scene__menu, .stage-scene__results { display: flex; flex-direction: column; gap: var(--spacing-1); }
.stage-scene__menu span { padding: var(--spacing-1); border-radius: var(--radius-xs); }
.stage-scene__selected { background: var(--performance-prompt-info-background); color: var(--color-primary-hover); }
.stage-scene__record { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: center; padding: var(--spacing-1); border-bottom: var(--ui-control-border-width) solid var(--perf-n-200); }
.stage-scene__record--heading { background: var(--perf-n-50); }
</style>
