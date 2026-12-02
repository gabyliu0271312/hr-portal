import { describe, expect, it } from 'vitest'
import { formatDateTime, formatDisplayDateTime, formatReviewDeadline, shanghaiLocalToUtcIso, utcToShanghaiLocal } from './datetime'

it('formats business timestamps without changing log precision', () => {
  const format = formatDisplayDateTime
  for (const value of [
    '2022-12-06T10:06:59.123456Z',
    '2022-12-06T18:06:59+08:00',
    '2022-12-06T10:06:59',
    '2022-12-06 18:06:59',
    '2022-12-06 18:06',
    new Date('2022-12-06T10:06:59Z'),
    Date.parse('2022-12-06T10:06:59Z'),
  ]) expect(format(value)).toBe('2022-12-06 18:06')
  expect(format('2022-12-31T16:01:59Z')).toBe('2023-01-01 00:01')
  expect(format('2022-12-06T10:06:59.999Z')).toBe('2022-12-06 18:06')
  for (const value of [null, undefined, '', 'invalid', new Date('invalid')]) expect(format(value)).toBe('—')
  expect(format(null, '--')).toBe('--')
  expect(formatDateTime('2022-12-06T10:06:59Z')).toContain('18:06:59')
})

it('shows a review countdown only in the last 36 hours before the deadline', () => {
  const now = Date.parse('2026-12-31T16:00:30Z')
  expect(formatReviewDeadline('2026-12-31T15:59:00Z', now)).toBe('2026-12-31 23:59（GMT+8）')
  expect(formatReviewDeadline('2026-12-31T16:00:30', now)).toBe('2027-01-01 00:00（GMT+8）')
  expect(formatReviewDeadline('2026-12-31T17:05:30Z', now)).toBe('1 小时 5 分钟后')
  expect(formatReviewDeadline('2027-01-02T04:00:30Z', now)).toBe('36 小时 0 分钟后')
  expect(formatReviewDeadline('2027-01-02T04:00:31Z', now)).toBe('2027-01-02 12:00（GMT+8）')
  expect(formatReviewDeadline(null, now)).toBeNull()
})

describe('performance cycle datetime helpers', () => {
  it('treats datetime-local input as Asia/Shanghai wall time', () => {
    expect(shanghaiLocalToUtcIso('2026-01-01T09:00')).toBe('2026-01-01T01:00:00.000Z')
  })

  it('returns Beijing wall time for UTC input', () => {
    expect(utcToShanghaiLocal('2026-01-01T01:00:00.000Z')).toBe('2026-01-01T09:00')
  })
})
