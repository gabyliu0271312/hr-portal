import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import InfoFilledIcon from './InfoFilledIcon.vue'

function mountDialog(props: Record<string, unknown> = {}) {
  return mount(PerformanceConfirmDialog, {
    attachTo: document.body,
    props: { modelValue: true, ...props },
  })
}

afterEach(() => {
  document.body.innerHTML = ''
  document.body.style.overflow = ''
})

describe('PerformanceConfirmDialog', () => {
  it('reuses the shared warning dialog with the project-start appearance and three actual detail rows', async () => {
    const wrapper = mountDialog({ appearance: 'project-start', message: '确定要启动这个项目吗？', details: ['真实环节说明', '项目启动后，将无法修改绩效模板。', '环节开始后，将无法修改对应环节的设置和开始时间。'], cancelText: '取消', confirmText: '确定', confirmVariant: 'primary' })
    await flushPromises()
    const dialog = document.querySelector('.performance-confirm-dialog--project-start')!
    expect(dialog.querySelectorAll('li')).toHaveLength(3)
    expect(dialog.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(dialog.querySelector('.performance-confirm-dialog__button--cancel')?.textContent).toBe('取消')
    expect(dialog.querySelector('.performance-confirm-dialog__button--danger')?.textContent).toBe('确定')
    wrapper.unmount()
  })

  it('renders the captured warning composition and exact actions', async () => {
    const wrapper = mountDialog()
    await flushPromises()

    const dialog = document.querySelector('.performance-confirm-dialog')
    expect(dialog?.getAttribute('role')).toBe('alertdialog')
    expect(document.querySelector('.performance-confirm-dialog__header')?.textContent).toContain('后续配置项目将无法使用该模板，确定删除吗？')
    expect(document.querySelector('[data-icon="WarningFilled"] path')?.getAttribute('fill')).toBe('currentColor')
    expect(Array.from(document.querySelectorAll('.performance-confirm-dialog__button')).map(button => button.textContent)).toEqual(['保留', '删除'])
    expect(document.querySelector('[data-source-state-id="user-snapspec-20260831-template-delete-confirm"]')).not.toBeNull()
    wrapper.unmount()
  })

  it('renders the leave confirmation copy with shared warning icon and actions', async () => {
    const wrapper = mountDialog({
      message: '离开后，已填写的信息将会丢失。确定离开此页面吗？',
      cancelText: '取消',
      confirmText: '确定',
    })
    await flushPromises()

    expect(document.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(document.querySelector('.performance-confirm-dialog__header')?.textContent).toContain('离开后，已填写的信息将会丢失。确定离开此页面吗？')
    expect(Array.from(document.querySelectorAll('.performance-confirm-dialog__button')).map(button => button.textContent)).toEqual(['取消', '确定'])
    wrapper.unmount()
  })
  it('uses the same shell for the cycle delete title and description', async () => {
    const wrapper = mountDialog({
      message: '确定要删除周期吗？',
      description: '删除后，周期内的所有项目将同步删除，请谨慎操作。',
    })
    await flushPromises()

    const dialog = document.querySelector('.performance-confirm-dialog')!
    expect(dialog.querySelector('.performance-confirm-dialog__header')?.textContent).toContain('确定要删除周期吗？')
    expect(dialog.querySelector('.performance-confirm-dialog__body')?.textContent).toBe('删除后，周期内的所有项目将同步删除，请谨慎操作。')
    expect(dialog.getAttribute('aria-describedby')).toBe('performance-confirm-description')
    expect(dialog.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(Array.from(dialog.querySelectorAll('.performance-confirm-dialog__button')).map(button => button.textContent)).toEqual(['保留', '删除'])
    wrapper.unmount()
  })
  it('requires typed confirmation, resets on reopen and preserves input on failure', async () => {
    const wrapper = mountDialog({ requireConfirm: true, message: '确定删除此对比的环节？', confirmLabel: '请输入「确认删除」以确认当前操作' })
    await flushPromises()
    const confirm = () => document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!
    const input = () => document.querySelector<HTMLInputElement>('.performance-confirm-dialog__confirm-input')!
    expect(document.querySelector('.performance-confirm-dialog__confirm-label')?.textContent).toContain('请输入「确认删除」以确认当前操作')
    expect(confirm().disabled).toBe(true)
    for (const value of ['确认', '确认删', '确认删除x']) {
      input().value = value
      input().dispatchEvent(new Event('input', { bubbles: true }))
      await flushPromises()
      expect(confirm().disabled).toBe(true)
      confirm().click()
    }
    expect(wrapper.emitted('confirm')).toBeUndefined()
    input().value = '确认删除'
    input().dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(confirm().disabled).toBe(false)
    confirm().click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    await wrapper.setProps({ loading: true })
    expect(confirm().disabled).toBe(true)
    await wrapper.setProps({ loading: false, errorMessage: '版本冲突，请重试' })
    expect(input().value).toBe('确认删除')
    expect(confirm().disabled).toBe(false)
    await wrapper.setProps({ modelValue: false })
    await wrapper.setProps({ modelValue: true })
    expect(input().value).toBe('')
    expect(confirm().disabled).toBe(true)
    wrapper.unmount()
  })

  it('renders the HRBP delete subject using the captured warning dialog', async () => {
    const wrapper = mountDialog({ message: '确定删除吗？', subject: 'alice.xiao肖惠方' })
    await flushPromises()

    expect(document.querySelector('.performance-confirm-dialog__subject')?.textContent).toBe('alice.xiao肖惠方')
    expect(document.querySelector('.performance-confirm-dialog__body')?.textContent).toContain('删除后，alice.xiao肖惠方将失去本周期「被授权」范围的管理权限，但 Ta 仍拥有自己「当前负责」范围的管理权限。')
    wrapper.unmount()
  })
  it('cancels without confirming and supports Escape', async () => {
    const wrapper = mountDialog()
    await flushPromises()

    ;(document.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement).click()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    expect(wrapper.emitted('confirm')).toBeUndefined()

    await wrapper.setProps({ modelValue: true })
    await document.querySelector('.performance-confirm-dialog')?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(wrapper.emitted('update:modelValue')).toEqual([[false], [false]])
    wrapper.unmount()
  })

  it('keeps a required acknowledgement open on Escape and overlay clicks', async () => {
    const wrapper = mountDialog({ dismissible: false, showCancel: false, confirmText: '我知道了' })
    await flushPromises()
    document.querySelector('.performance-confirm-dialog')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    document.querySelector('.performance-confirm-overlay')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.emitted('confirm')).toBeUndefined()
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    wrapper.unmount()
  })

  it('emits confirm once and disables both actions while deleting', async () => {
    const wrapper = mountDialog({ loading: true })
    await flushPromises()

    const buttons = Array.from(document.querySelectorAll<HTMLButtonElement>('.performance-confirm-dialog__button'))
    expect(buttons.every(button => button.disabled)).toBe(true)

    await wrapper.setProps({ loading: false })
    ;(document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement).click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    wrapper.unmount()
  })

  it('shows a server conflict and disables confirmation without trapping the user', async () => {
    const wrapper = mountDialog({ message: '确定删除字段吗？', errorMessage: '该字段已被引用', confirmDisabled: true })
    await flushPromises()
    expect(document.querySelector('[role="alert"]')?.textContent).toBe('该字段已被引用')
    const confirm = document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement
    const cancel = document.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    expect(cancel.disabled).toBe(false)
    confirm.click()
    expect(wrapper.emitted('confirm')).toBeUndefined()
    cancel.click()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount()
  })

  it('traps keyboard focus and restores it after closing', async () => {
    const opener = document.createElement('button')
    document.body.appendChild(opener)
    opener.focus()
    const wrapper = mountDialog()
    await flushPromises()

    const dialog = document.querySelector('.performance-confirm-dialog') as HTMLElement
    const cancel = document.querySelector('.performance-confirm-dialog__button--cancel') as HTMLButtonElement
    const confirm = document.querySelector('.performance-confirm-dialog__button--danger') as HTMLButtonElement
    expect(document.activeElement).toBe(cancel)

    confirm.focus()
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(document.activeElement).toBe(cancel)

    cancel.focus()
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
    expect(document.activeElement).toBe(confirm)

    await wrapper.setProps({ modelValue: false })
    await flushPromises()
    expect(document.activeElement).toBe(opener)
    wrapper.unmount()
  })
  it('reuses the warning shell with primary submit actions and does not dismiss by mask', async () => {
    const wrapper = mountDialog({ appearance: 'submit', confirmVariant: 'primary', message: '确定提交吗？', description: '当前环节已过截止时间，提交后将无法修改内容。', cancelText: '取消', confirmText: '确定' })
    await flushPromises()
    expect(document.querySelector('[data-source-state-id="rea-overdue-submit-confirm"]')).not.toBeNull()
    expect(document.querySelector('.performance-confirm-dialog--submit')).not.toBeNull()
    expect(document.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(document.activeElement).toBe(document.querySelector('.performance-confirm-dialog__button--danger'))
    document.querySelector('.performance-confirm-overlay')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--cancel')!.click()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    wrapper.unmount()
  })

  it('reuses the global result-opening shell with InfoFilled and cancel-first primary actions', async () => {
    const wrapper = mount(PerformanceConfirmDialog, {
      attachTo: document.body,
      props: { modelValue: true, appearance: 'result-opening', confirmVariant: 'primary', message: '确定开通所选成员的绩效结果吗？', description: '有2名被评估人会立即收到结果开通的通知，并且可以在系统中查看自己的绩效结果。', cancelText: '取消', confirmText: '确定' },
      slots: { icon: InfoFilledIcon },
    })
    await flushPromises()
    const dialog = document.querySelector('.performance-confirm-dialog--result-opening')!
    expect(dialog.classList.contains('performance-confirm-dialog--primary')).toBe(true)
    expect(dialog.classList.contains('performance-confirm-dialog--submit')).toBe(false)
    expect(dialog.querySelector('[data-icon="InfoFilled"]')).not.toBeNull()
    expect(dialog.querySelector('[data-icon="WarningFilled"]')).toBeNull()
    expect(dialog.querySelector('.performance-confirm-dialog__body')?.textContent).toContain('有2名被评估人')
    expect(Array.from(dialog.querySelectorAll('button')).map(button => button.textContent)).toEqual(['取消', '确定'])
    expect(document.activeElement).toBe(dialog.querySelector('.performance-confirm-dialog__button--cancel'))
    dialog.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--cancel')!.click()
    expect(wrapper.emitted('update:modelValue')).toEqual([[false]])
    expect(wrapper.emitted('confirm')).toBeUndefined()
    wrapper.unmount()
  })

  it('supports one primary acknowledgement with focus trapping and overflow restoration', async () => {
    document.body.style.overflow = 'auto'
    const wrapper = mountDialog({ showCancel: false, confirmVariant: 'primary', message: '催办成功', confirmText: '确定' })
    await flushPromises()
    const dialog = document.querySelector<HTMLElement>('[role="alertdialog"]')!
    const confirm = dialog.querySelector<HTMLButtonElement>('button')!
    expect(dialog.classList.contains('performance-confirm-dialog--primary')).toBe(true)
    expect(dialog.querySelectorAll('button')).toHaveLength(1)
    expect(confirm.textContent).toBe('确定')
    expect(document.activeElement).toBe(confirm)
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(document.activeElement).toBe(confirm)
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
    expect(document.activeElement).toBe(confirm)
    confirm.click()
    expect(wrapper.emitted('confirm')).toEqual([[]])
    await wrapper.setProps({ modelValue: false })
    await flushPromises()
    expect(document.body.style.overflow).toBe('auto')
    wrapper.unmount()
  })

  it('does not change an existing body lock when mounted closed', async () => {
    document.body.style.overflow = 'hidden'
    const wrapper = mountDialog({ modelValue: false })
    await flushPromises()
    expect(document.body.style.overflow).toBe('hidden')
    wrapper.unmount()
    expect(document.body.style.overflow).toBe('hidden')
  })

  it('supports the shared wide delegation warning without deletion input', async () => {
    const wrapper = mountDialog({ appearance: 'delegation', confirmVariant: 'primary', message: '确定转交吗?', description: '请确保转交对象有所选环节的操作资格，避免泄露敏感数据。', cancelText: '取消', confirmText: '确定' })
    await flushPromises()
    expect(document.querySelector('.performance-confirm-dialog--delegation')).not.toBeNull()
    expect(document.querySelector('[data-icon="WarningFilled"]')).not.toBeNull()
    expect(document.querySelector('.performance-confirm-dialog__confirm-input')).toBeNull()
    expect(document.querySelector('.performance-confirm-dialog__title-content')?.textContent).toBe('确定转交吗?')
    document.querySelector<HTMLButtonElement>('.performance-confirm-dialog__button--danger')!.click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    wrapper.unmount()
  })
})
