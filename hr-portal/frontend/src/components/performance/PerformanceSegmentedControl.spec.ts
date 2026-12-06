import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import PerformanceSegmentedControl from './PerformanceSegmentedControl.vue'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'
import segmentedSource from './PerformanceSegmentedControl.vue?raw'
import ViewVideoOutlinedIcon from './ViewVideoOutlinedIcon.vue'
import OrganizationOutlinedIcon from './OrganizationOutlinedIcon.vue'

const options = [
  { value: 'by-person', label: '按人查看', icon: ViewVideoOutlinedIcon },
  { value: 'by-org', label: '按组织查看', icon: OrganizationOutlinedIcon },
]

function mountControl(modelValue = 'by-person', props: Record<string, unknown> = {}) {
  return mount(PerformanceSegmentedControl, {
    props: { modelValue, options, ...props },
    attachTo: document.body,
  })
}

describe('PerformanceSegmentedControl', () => {
  it('renders connected segments with first/last radius and checked state', () => {
    const wrapper = mountControl()
    const segments = wrapper.findAll('.segment')
    expect(segments.map(item => item.text())).toEqual(['按人查看', '按组织查看'])
    expect(segments[0].classes()).toContain('checked')
    expect(segments[0].classes()).toContain('first')
    expect(segments[1].classes()).toContain('last')
    expect(segments[0].get<HTMLInputElement>('input[type="radio"]').element.checked).toBe(true)
  })

  it('renders the captured icon inside each segment', () => {
    const wrapper = mountControl()
    expect(wrapper.findAll('.segment-icon').length).toBe(2)
    expect(wrapper.find('[data-icon="ViewVideoOutlined"]').exists()).toBe(true)
    expect(wrapper.find('[data-icon="OrganizationOutlined"]').exists()).toBe(true)
  })

  it('uses shared interaction tokens and keeps a visible keyboard focus indicator', () => {
    expect(segmentedSource).toContain('background: var(--performance-tag-blue-background)')
    expect(segmentedSource).toContain('background: var(--performance-report-matrix-heat-medium)')
    expect(segmentedSource).toMatch(/\.segment:has\(input:focus-visible\)[^}]*outline: var\(--ui-radio-focus-width\) solid var\(--color-primary-hover\)/)
  })

  it('applies md and sm captured paddings per size prop', () => {
    expect(segmentedSource).toContain('padding: var(--spacing-1) var(--spacing-5)')
    expect(segmentedSource).toContain('padding: calc(var(--spacing-1) / 2) var(--spacing-2)')
    const md = mountControl()
    expect(md.find('.segmented-control').classes()).toContain('size-md')
    const sm = mountControl('opened', { options: [{ value: 'opened', label: '已开通' }, { value: 'reconsidered', label: '已复议' }], size: 'sm' })
    expect(sm.find('.segmented-control').classes()).toContain('size-sm')
    expect(sm.find('.segment-icon').exists()).toBe(false)
  })

  it('keeps calibration geometry opt-in and preserves default caller styles', async () => {
    const legacy = mountControl()
    expect(legacy.classes()).not.toContain('variant-calibration')
    const calibration = mountControl('by-person', { variant: 'calibration' })
    expect(calibration.classes()).toContain('variant-calibration')
    expect(calibration.attributes('role')).toBe('radiogroup')
    await calibration.get('input[value="by-org"]').setValue(true)
    expect(calibration.emitted('update:modelValue')).toEqual([['by-org']])
    expect(segmentedSource).toMatch(/\.segmented-control\.variant-calibration \.segment\s*\{[^}]*min-height:\s*var\(--performance-calibration-filter-height\);[^}]*padding:\s*0 var\(--performance-calibration-filter-padding-x\)/)
    legacy.unmount()
    calibration.unmount()
  })

  it('isolates native groups and prevents unavailable or readonly options from changing the value', async () => {
    const first = mountControl()
    const second = mountControl('by-person', { options: [options[0], { ...options[1], disabled: true }] })
    const preview = mountControl('by-person', { readonly: true })
    const left = first.get<HTMLInputElement>('input[value="by-person"]')
    const right = first.get<HTMLInputElement>('input[value="by-org"]')
    const other = second.get<HTMLInputElement>('input[value="by-person"]')
    expect(right.element.name).toBe(left.element.name)
    expect(other.element.name).not.toBe(left.element.name)
    expect(right.attributes('tabindex')).toBeUndefined()
    right.element.click()
    expect(left.element.checked).toBe(false)
    expect(other.element.checked).toBe(true)
    second.get<HTMLInputElement>('input[value="by-org"]').element.click()
    expect(second.emitted('update:modelValue')).toBeUndefined()
    expect(preview.findAll<HTMLInputElement>('input').every(input => input.element.disabled)).toBe(true)
    first.unmount()
    second.unmount()
    preview.unmount()
  })

  it('leaves native checked state on the controlled value until the parent accepts a change', async () => {
    const segmented = mountControl()
    const radioGroup = mount(PerformanceRadioGroup, { attachTo: document.body, props: { options, modelValue: 'by-person' } })
    for (const control of [segmented, radioGroup]) {
      const checked = () => control.findAll<HTMLInputElement>('input[type="radio"]').map(input => input.element.checked)
      await control.get('input[value="by-org"]').setValue(true)
      expect(control.emitted('update:modelValue')).toEqual([['by-org']])
      expect(checked()).toEqual([true, false])
      await control.setProps({ modelValue: 'by-org' })
      expect(checked()).toEqual([false, true])
      control.unmount()
    }
  })

  it('emits update:modelValue only when selecting a different segment', async () => {
    const wrapper = mountControl()
    await wrapper.findAll('.segment')[1].trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['by-org']])
    const again = mountControl('by-org')
    await again.findAll('.segment')[1].trigger('click')
    expect(again.emitted('update:modelValue')).toBeUndefined()
  })
})

vi.mock('./ViewVideoOutlinedIcon.vue', () => ({ default: { name: 'ViewVideoOutlinedIcon', template: '<svg data-icon="ViewVideoOutlined"></svg>' } }))
vi.mock('./OrganizationOutlinedIcon.vue', () => ({ default: { name: 'OrganizationOutlinedIcon', template: '<svg data-icon="OrganizationOutlined"></svg>' } }))
