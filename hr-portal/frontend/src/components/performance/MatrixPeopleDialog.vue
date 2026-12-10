<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { projectManagementApi, type ProjectMatrixPerson, type ProjectMember, type PerformancePeopleProvider } from '@/api/performance'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import ProjectMemberListPanel from './ProjectMemberListPanel.vue'
import type { MemberSearchPerson } from './PerformanceListToolbar.vue'
import { sortPerformanceRows } from './performanceTableSort'

const props = defineProps<{
  modelValue: boolean
  projectId: number
  cycleName: string
  level?: string
  ratingKey?: string
  ratingLabel?: string
  description?: string
  provider?: PerformancePeopleProvider
  people?: ProjectMatrixPerson[]
  candidatePeople?: ProjectMatrixPerson[]
  bu?: string | null
}>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; 'select-member': [member: ProjectMember] }>()
const columnKeys = defineModel<string[] | null>('columnKeys', { default: null })
const subtitle = computed(() => props.description || `符合「${props.cycleName}-终评状态：已完成，${props.cycleName}-职级：${props.level}，${props.cycleName}-绩效评级（终评）：${props.ratingLabel}」的员工`)

const loadPeople = computed<PerformancePeopleProvider>(() => {
  const { provider, people, projectId, level, ratingKey, ratingLabel, bu } = props
  if (provider) return provider
  if (!people && projectId) return ({ keyword, employeeNo, page, pageSize, sortBy, sortOrder }) => projectManagementApi.members(
    projectId, keyword, page, pageSize, sortBy, sortOrder, level, ratingKey,
    ...(employeeNo ? [bu ?? undefined, undefined, employeeNo] as const : bu != null ? [bu] as const : [] as const),
  )
  const members: ProjectMember[] = (people ?? []).map((person, index) => ({
    ...person, id: person.root_review_id ?? index, avatar_url: person.avatar_url ?? null,
    rating: ratingLabel ?? null, rating_tone: null, completion: null,
    job_family: null, job_category: null, job_sequence: null, position_level: level ?? null,
    hire_date: null, department: null, employee_type: null,
  }))
  return async ({ keyword, employeeNo, page, pageSize, sortBy, sortOrder }) => {
    const term = keyword?.trim().toLocaleLowerCase()
    const matches = employeeNo ? members.filter(member => member.employee_no === employeeNo)
      : term ? members.filter(member => matchesPerson(member, term)) : members
    const sorted = sortPerformanceRows(matches, sortBy ?? '', sortOrder ?? '', (member, key) => member[key === 'name' ? 'display_name' : key as keyof ProjectMember])
    return {
      items: sorted.slice((page - 1) * pageSize, page * pageSize), total: matches.length, page, page_size: pageSize,
      allowed_column_keys: ['name', ...(ratingLabel ? ['rating'] : []), ...(members.some(member => member.position_level) ? ['position_level'] : [])],
    }
  }
})
function matchesPerson(person: MemberSearchPerson, term: string) {
  return person.display_name.toLocaleLowerCase().includes(term) || person.employee_no.toLocaleLowerCase().includes(term)
}

async function searchPeople(keyword: string): Promise<MemberSearchPerson[]> {
  const term = keyword.trim().toLocaleLowerCase()
  if (!term) return []
  const people = props.candidatePeople ?? props.people
  if (!people) return (await loadPeople.value({ keyword, page: 1, pageSize: 50, candidatesOnly: true })).items
  const matches = new Map<string, MemberSearchPerson>()
  for (const person of people) {
    if (matchesPerson(person, term) && !matches.has(person.employee_no)) matches.set(person.employee_no, person)
    if (matches.size === 50) break
  }
  return [...matches.values()]
}

const listVersion = ref(0)
watch(loadPeople, () => { listVersion.value++ })
</script>

<template>
  <UiFullScreenModal v-if="modelValue" class="matrix-people-dialog" title="人员列表" :show-footer="false" content-scroll="inner" @back="emit('update:modelValue', false)">
    <template #subtitle><span class="matrix-people-subtitle">{{ subtitle }}</span></template>
    <div class="matrix-people-page">
      <UiSurface class="matrix-people-surface" radius="all" min-width="0" padding="var(--ui-surface-padding)" shadow>
        <ProjectMemberListPanel
          :key="listVersion"
          v-model:column-keys="columnKeys"
          class="matrix-people-table"
          variant="drilldown"
          :project-id="projectId"
          :provider="loadPeople"
          member-picker
          :member-search-provider="searchPeople"
          :show-export="false"
          readonly
          stable-loading
          @select-member="emit('select-member', $event)"
        />
      </UiSurface>
    </div>
  </UiFullScreenModal>
</template>

<style scoped>
.matrix-people-dialog { --ui-fullscreen-background: var(--ui-page-background); }
.matrix-people-subtitle { color: var(--color-text-secondary); font-size: var(--font-size-md); font-weight: 400; line-height: var(--performance-header-title-line-height); white-space: nowrap; }
.matrix-people-page { width: 100%; min-width: 0; min-height: 0; display: flex; flex: 1 1 0; padding: var(--ui-surface-padding); box-sizing: border-box; }
.matrix-people-surface { width: 100%; min-height: 0; overflow: auto; }
</style>
