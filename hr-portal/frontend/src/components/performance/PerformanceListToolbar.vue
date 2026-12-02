<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import PerformanceFilterButton from './PerformanceFilterButton.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import PerformanceSearchInput from './PerformanceSearchInput.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'

export type MemberSearchPerson = {
  employee_no: string
  display_name: string
  department?: string | null
  avatar_url?: string | null
  avatar_fallback_text?: string | null
}

const props = withDefaults(defineProps<{
  keyword: string
  searchPlaceholder?: string
  searchAriaLabel?: string
  searchWidth?: string
  searchVariant?: 'default' | 'compact'
  showFilter?: boolean
  filterVariant?: 'default' | 'icon-only'
  filterLabel?: string
  filterDisabled?: boolean
  filterActive?: boolean
  filterCount?: number
  searchFill?: boolean
  gap?: number | string
  employeeNo?: string | null
  memberSearch?: (keyword: string) => Promise<MemberSearchPerson[]> | MemberSearchPerson[]
  memberSearchKey?: string
  memberSearchDisabled?: boolean
}>(), {
  searchPlaceholder: '通过名称、备注搜索',
  searchAriaLabel: '搜索',
  searchWidth: 'var(--search-input-width)',
  searchVariant: 'default',
  showFilter: true,
  filterVariant: 'default',
  filterLabel: '筛选',
  filterDisabled: false,
  filterActive: false,
  filterCount: 0,
  searchFill: false,
  gap: 'var(--page-gap-toolbar-items)',
})

const emit = defineEmits<{
  'update:keyword': [value: string]
  'update:employeeNo': [value: string | null]
  filter: [anchor?: HTMLElement]
  search: []
  clear: []
}>()

const filterButton = ref<InstanceType<typeof PerformanceFilterButton> | null>(null)
const memberOptions = ref<PerformanceSearchSelectOption[]>([])
const selectedMember = ref<PerformanceSearchSelectOption>()
const memberOptionsWithSelection = computed(() => selectedMember.value?.value === props.employeeNo && selectedMember.value && !memberOptions.value.some(option => option.value === props.employeeNo)
  ? [...memberOptions.value, selectedMember.value] : memberOptions.value)
const memberLoading = ref(false)
const memberError = ref(false)
let memberRequest = 0
let memberTimer: ReturnType<typeof setTimeout> | undefined

function cancelMemberSearch() {
  ++memberRequest
  clearTimeout(memberTimer)
  memberLoading.value = false
}

function searchMembers(input: string) {
  cancelMemberSearch()
  const keyword = input.trim()
  const provider = props.memberSearch
  if (!provider || !keyword) return
  const request = memberRequest
  memberOptions.value = []
  memberLoading.value = true
  memberError.value = false
  memberTimer = setTimeout(async () => {
    try {
      const people = await provider(keyword)
      if (request !== memberRequest) return
      const options = new Map<string, PerformanceSearchSelectOption>()
      for (const person of people) {
        if (!person.employee_no || !person.display_name || options.has(person.employee_no)) continue
        options.set(person.employee_no, {
          value: person.employee_no,
          label: person.display_name,
          searchText: keyword,
          subLabel: person.department || undefined,
          showAvatar: true,
          avatar_url: person.avatar_url,
          avatar_fallback_text: person.avatar_fallback_text,
        })
        if (options.size >= 50) break
      }
      memberOptions.value = [...options.values()]
    } catch {
      if (request === memberRequest) memberError.value = true
    } finally {
      if (request === memberRequest) memberLoading.value = false
    }
  }, 200)
}

function selectMember(value: string | string[] | null) {
  const employeeNo = typeof value === 'string' ? value : null
  const option = memberOptions.value.find(item => item.value === employeeNo)
  selectedMember.value = option ? { ...option, searchText: ' ' } : undefined
  emit('update:employeeNo', employeeNo)
}

watch([() => props.memberSearchKey, () => props.memberSearch], () => {
  cancelMemberSearch()
  memberOptions.value = []
  memberError.value = false
}, { flush: 'sync' })
watch(() => props.employeeNo, value => { if (value !== selectedMember.value?.value) selectedMember.value = undefined })
onBeforeUnmount(cancelMemberSearch)

function onFilterClick() {
  const target = filterButton.value?.$el
  emit('filter', target instanceof HTMLElement ? target : undefined)
}
</script>

<template>
  <UiListToolbar
    :keyword="keyword"
    :search-placeholder="searchPlaceholder"
    :search-aria-label="searchAriaLabel"
    :search-width="searchWidth"
    :search-variant="searchVariant"
    :search-fill="searchFill"
    :gap="gap"
    @update:keyword="emit('update:keyword', $event)"
    @search="emit('search')"
    @clear="emit('clear')"
  >
    <template v-if="$slots.left" #left><slot name="left" /></template>
    <template #search>
      <slot v-if="$slots.search" name="search" />
      <div v-else-if="memberSearch" class="search-input" :class="{ 'search-input--fill': searchFill }" :style="{ width: searchFill ? undefined : searchWidth }">
        <PerformancePersonSelect
          :key="memberSearchKey"
          :model-value="employeeNo ?? null"
          :options="memberOptionsWithSelection"
          :placeholder="searchPlaceholder"
          :aria-label="searchAriaLabel"
          :loading="memberLoading"
          :empty-text="memberError ? '成员搜索失败，请重试' : '暂无可选项'"
          :disabled="memberSearchDisabled"
          option-style="none"
          option-layout="detailed"
          tag-shape="round"
          search-prefix
          :tag-closable="false"
          hide-arrow
          @search="searchMembers"
          @close="cancelMemberSearch"
          @update:model-value="selectMember"
        />
      </div>
      <PerformanceSearchInput v-else :model-value="keyword" class="search-input" :class="{ 'search-input--fill': searchFill }" :width="searchFill ? 'auto' : searchWidth" :placeholder="searchPlaceholder" :aria-label="searchAriaLabel" :variant="searchVariant" @update:model-value="emit('update:keyword', $event)" @search="emit('search')" @clear="emit('clear')" />
    </template>
    <template #filters>
      <slot v-if="$slots.filters" name="filters" />
      <PerformanceFilterButton v-else-if="showFilter" ref="filterButton" class="filter-button" :label="filterLabel" :variant="filterVariant" :disabled="filterDisabled" :active="filterActive" :count="filterCount" @click="onFilterClick" />
    </template>
    <template v-if="$slots.actions" #actions><slot name="actions" /></template>
  </UiListToolbar>
</template>
