<template>
  <span v-if="notice" class="member-identity__notice" :title="displayName">{{ displayName }}</span>
  <div v-else class="member-identity" :class="[{ 'is-dimission': dimission && !identityStatus, 'is-tag': tag, 'is-record': record, 'has-identity-status': identityStatus, 'has-group-tags': groups.length, 'without-avatar': !showAvatar, 'member-identity--table': tableCell }, `member-identity--${size}`]">
    <UiPersonAvatar v-if="showAvatar" class="member-avatar" :class="`member-avatar--${size}`" :avatar-url="avatarUrl" :fallback-text="fallbackText" />
    <span class="member-name" :class="`member-name--${size}`" :title="displayName">{{ displayName }}<span v-if="dimission && !identityStatus" class="member-dimission-mark">（已离职）</span></span>
    <span v-if="identityStatus" class="member-status-tags">
      <PerformanceMemberDelegationTag type="AUTHORIZE" :records="identityStatus.delegations" />
      <PerformanceMemberDelegationTag type="TRANSFER" :records="identityStatus.delegations" />
      <span v-if="departed" class="member-status-tag member-status-tag--departed">已离职</span>
      <span v-if="groups.length" ref="groupList" class="member-group-tags">
        <span v-for="(group, index) in groups" :key="group.group_id" class="member-status-tag member-status-tag--group" :class="{ 'is-overflowed': tableCell && index >= visibleCount }" :aria-hidden="tableCell && index >= visibleCount ? true : undefined" :style="groupColors(group)" :title="group.name"><span class="member-group-name">{{ group.name }}</span></span>
        <template v-if="tableCell">
          <span ref="overflowProbe" class="member-status-tag member-group-count member-group-count--probe" aria-hidden="true">+{{ String(groups.length).replace(/\d/g, '9') }}</span>
          <UiButton v-if="hiddenGroups.length" ref="overflowButton" variant="text" class="member-status-tag member-group-count" :aria-label="`查看其余 ${hiddenGroups.length} 个人员组`" :aria-expanded="overflowOpen" @click.stop="overflowOpen = !overflowOpen" @keydown.esc.stop="overflowOpen = false">+{{ hiddenGroups.length }}</UiButton>
          <PerformancePopover v-if="hiddenGroups.length && overflowOpen" :visible="overflowOpen" :anchor="overflowAnchor" width="auto" max-width="var(--performance-popover-width)" max-height="var(--performance-popover-max-height)" role="dialog" aria-label="其余人员组" name="member-group-overflow" close-on-outside @close="overflowOpen = false">
            <ul class="member-group-overflow-list"><li v-for="group in hiddenGroups" :key="group.group_id">{{ group.name }}</li></ul>
          </PerformancePopover>
        </template>
      </span>
    </span>
  </div>
</template>

<script setup lang="ts">
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { computed, ref, watch } from 'vue'
import type { PerformanceMemberGroupTag, PerformanceMemberIdentityStatus } from '@/api/performance'
import PerformanceMemberDelegationTag from './PerformanceMemberDelegationTag.vue'
import PerformancePopover from './PerformancePopover.vue'

const props = withDefaults(defineProps<{
  displayName: string
  avatarUrl?: string | null
  fallbackText?: string | null
  size?: 'md' | 'sm'
  dimission?: boolean
  tag?: boolean
  record?: boolean
  notice?: boolean
  showAvatar?: boolean
  identityStatus?: PerformanceMemberIdentityStatus | null
  tableCell?: boolean
}>(), { size: 'md', dimission: false, tag: false, identityStatus: null, showAvatar: true })
const departed = computed(() => ['离职', '已离职', 'dimissed', 'dismissed', 'departed'].includes(props.identityStatus?.live_employment_status || ''))
const groups = computed(() => props.identityStatus?.group_tags ?? [])
const groupList = ref<HTMLElement>()
const overflowProbe = ref<HTMLElement>()
const overflowButton = ref<InstanceType<typeof UiButton> | null>(null)
const overflowAnchor = computed<HTMLElement | null>(() => overflowButton.value?.$el ?? null)
const overflowOpen = ref(false)
const visibleCount = ref(Infinity)
const hiddenGroups = computed(() => groups.value.slice(visibleCount.value))

watch(() => [groupList.value, overflowProbe.value, groups.value] as const, ([list, probe], _, cleanup) => {
  overflowOpen.value = false
  visibleCount.value = Infinity
  if (!list || !probe) return
  const tags = Array.from(list.querySelectorAll<HTMLElement>('.member-status-tag--group'))
  const measure = () => {
    const available = list.getBoundingClientRect().width
    if (!available) return
    const gap = parseFloat(getComputedStyle(list).columnGap) || 0
    let used = 0
    const ends = tags.map((tag, index) => (used += tag.getBoundingClientRect().width + (index ? gap : 0)))
    const reserve = gap + probe.getBoundingClientRect().width
    visibleCount.value = used <= available ? tags.length : ends.filter(end => end + reserve <= available).length
    if (!hiddenGroups.value.length) overflowOpen.value = false
  }
  measure()
  if (typeof ResizeObserver === 'undefined') return
  const observer = new ResizeObserver(measure)
  for (const element of [list, probe, ...tags]) observer.observe(element)
  cleanup(() => observer.disconnect())
}, { flush: 'post' })

function groupColors(group: PerformanceMemberGroupTag) {
  const literalColor = /^(?:#[\da-f]{3,8}|rgba?\([\d\s.,%]+\))$/i
  return {
    color: literalColor.test(group.text_color) ? group.text_color : undefined,
    backgroundColor: literalColor.test(group.bg_color) ? group.bg_color : undefined,
  }
}
</script>

<style scoped>
.member-identity__notice{display:inline-block;box-sizing:border-box;max-width:100%;padding-inline:calc(var(--spacing-1) / 2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:bottom;color:var(--perf-b-500);font-size:var(--font-size-md);line-height:var(--performance-input-line-height);font-weight:var(--font-weight-normal)}
.member-identity{display:flex;align-items:center;min-width:0}
.member-avatar{display:inline-flex;align-items:center;justify-content:center;flex:0 0 var(--performance-member-avatar-size);width:var(--performance-member-avatar-size);height:var(--performance-member-avatar-size);border-radius:var(--performance-member-avatar-radius);background:var(--performance-member-avatar-background);color:var(--performance-member-avatar-color);font-size:var(--performance-member-avatar-font-size)}
.member-avatar--sm{flex-basis:var(--performance-member-avatar-size-sm);width:var(--performance-member-avatar-size-sm);height:var(--performance-member-avatar-size-sm);font-size:var(--performance-member-avatar-font-size-sm)}
.member-name{min-width:0;margin-left:var(--performance-member-name-gap);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.member-name--sm{margin-left:var(--performance-member-name-gap-sm)}
.has-identity-status.member-identity--md .member-avatar{flex-basis:var(--performance-member-avatar-size-list);width:var(--performance-member-avatar-size-list);height:var(--performance-member-avatar-size-list)}
.has-identity-status.member-identity--md .member-name{margin-left:var(--performance-member-name-gap-list)}
.is-tag{padding:0 var(--performance-member-pill-padding-right) 0 var(--performance-member-pill-padding-left);border-radius:var(--radius-pill);background:var(--performance-member-pill-background);color:var(--performance-member-pill-color)}
.is-tag .member-avatar{flex-basis:var(--performance-member-avatar-size-sm);width:var(--performance-member-avatar-size-sm);height:var(--performance-member-avatar-size-sm);font-size:var(--performance-member-avatar-font-size-sm)}
.is-tag .member-name{color:var(--performance-member-pill-color);font-size:var(--font-size-md);line-height:var(--input-line-height)}
.member-identity.is-record{display:inline-flex;max-width:100%;vertical-align:middle;color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--input-line-height)}
.is-record:not(.is-tag) .member-avatar{flex-basis:var(--performance-member-avatar-size-list);width:var(--performance-member-avatar-size-list);height:var(--performance-member-avatar-size-list)}
.is-record .member-name{max-width:var(--performance-authorization-person-name-max-width);margin-left:var(--spacing-2)}
.is-record.is-tag{height:var(--ui-tag-height)}
.is-record.is-tag .member-name{margin-left:var(--spacing-1);color:inherit}
.is-dimission .member-avatar{background:var(--performance-member-avatar-dimission-background);color:var(--performance-member-avatar-dimission-color)}
.is-dimission .member-name{color:var(--color-text-disabled)}
.member-dimission-mark{color:inherit;font-size:inherit}
.member-identity.without-avatar .member-name{margin-left:0}
.member-status-tags{display:inline-flex;align-items:center;flex:none;gap:var(--performance-member-status-gap);margin-left:var(--performance-member-status-gap)}
.member-status-tags:empty{display:none}
.member-status-tag{display:inline-flex;align-items:center;justify-content:center;flex:none;height:var(--performance-member-status-height);padding:0 var(--performance-member-status-padding-x);border-radius:var(--performance-member-status-radius);font:var(--font-weight-normal) var(--performance-member-status-font-size)/var(--performance-member-status-line-height) var(--font-sans);white-space:nowrap}
.member-status-tag--departed{background:var(--performance-member-status-departed-background);color:var(--color-text-primary)}
.has-group-tags{flex-wrap:wrap;row-gap:var(--performance-member-status-gap)}
.has-group-tags .member-name{flex-shrink:0;margin-right:var(--performance-member-status-gap);max-width:min(var(--performance-member-group-name-max-width),calc(100% - var(--performance-member-avatar-size-list) - var(--performance-member-name-gap-list) - var(--performance-member-status-gap)))}
.has-group-tags.without-avatar .member-name{max-width:min(var(--performance-member-group-name-max-width),100%)}
.has-group-tags .member-status-tags{flex-wrap:wrap;max-width:100%;margin-left:0}
.member-status-tag--group{box-sizing:border-box;min-width:0;max-width:var(--performance-member-group-tag-max-width);background:var(--performance-member-status-departed-background);color:var(--color-text-primary);cursor:text}
.member-group-name{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.member-group-tags{display:contents}
.member-identity--table{inline-size:max-content;max-inline-size:var(--performance-member-list-content-max-width);flex-wrap:nowrap;overflow:hidden}
.member-identity--table .member-name{flex:none;max-width:var(--performance-member-group-name-max-width);margin-right:0}
.member-identity--table .member-status-tags{flex:0 1 auto;flex-wrap:nowrap;min-width:0;margin-left:var(--performance-member-status-gap)}
.member-identity--table .member-group-tags{position:relative;display:inline-flex;align-items:center;min-width:0;gap:var(--performance-member-status-gap);overflow:hidden}
.member-group-tags .is-overflowed{visibility:hidden}
.member-group-count.member-status-tag{position:absolute;inset-inline-end:0;min-width:0;height:var(--performance-member-status-height);padding:0 var(--performance-member-status-padding-x);border:0;border-radius:var(--performance-member-status-radius);background:var(--performance-member-status-departed-background);color:var(--color-text-primary);font:var(--font-weight-normal) var(--performance-member-status-font-size)/var(--performance-member-status-line-height) var(--font-sans)}
button.member-group-count:hover{background:var(--performance-authorization-count-hover-background)}
button.member-group-count:focus-visible{outline:var(--ui-control-border-width) solid var(--color-primary);outline-offset:calc(-1 * var(--ui-control-border-width))}
.member-group-count--probe{visibility:hidden}
.member-group-overflow-list{margin:0;padding:0;list-style:none;white-space:normal;overflow-wrap:anywhere}
</style>
