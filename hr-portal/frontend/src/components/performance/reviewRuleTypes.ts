import type { PersonAvatarFields } from '@/components/ui/personAvatar'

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
