import { performanceTemplateApi } from '@/api/performance'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import type { PersonAvatarFields } from '@/components/ui/personAvatar'

export async function loadReviewCreatorOptions(query: string): Promise<PerformanceSearchSelectOption[]> {
  const options = new Map<string, PerformanceSearchSelectOption>()
  for (const person of await performanceTemplateApi.peopleOptions(query)) {
    const no = person.employee_no
    const label = person.display_name?.trim()
    if (!no || !label || options.has(no)) continue
    options.set(no, { value: no, label, subLabel: no, searchText: `${label} ${no}`,
      showAvatar: true, avatar_url: person.avatar_url, avatar_fallback_text: person.avatar_fallback_text })
  }
  return [...options.values()]
}

export type ReviewRuleMethod = 'rating' | 'score' | 'score_mapping'

export const REVIEW_RULE_METHOD_LABELS: Record<ReviewRuleMethod, string> = {
  rating: '评级',
  score: '评分',
  score_mapping: '评分映射等级型',
}

export interface ReviewRule extends PersonAvatarFields {
  id: string
  name: string
  method: ReviewRuleMethod
  creator: string
  createdAt: string
  remark: string
  deletable?: boolean
  isUsed?: boolean
}
