import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { performanceCycleApi, performanceProjectApi, type PerformanceCycle, type PerformanceCycleProjectShell, type PerformanceProject, type PerformanceWorkflowNode } from '@/api/performance'

export function projectStartDetails(project: PerformanceProject, nodes: PerformanceWorkflowNode[], now = Date.now()) {
  const overdue = [...nodes].sort((a, b) => a.order - b.order).filter(node => {
    if (node.node_type === 'project_start' || node.node_type === 'project_end') return false
    const key = node.node_id || `${node.node_type}-${node.order}`
    if (node.node_type === 'result_view' && !project.flow_settings.node_settings[key]?.result_view?.automatic_enabled) return false
    const start = project.flow_settings.node_times[key]?.start_at
    return Boolean(start && new Date(start).getTime() < now)
  }).map(node => node.name)
  return [
    `各环节将按照设定的时间自动开始，并在开始时向环节执行人发送通知。${overdue.length ? `「${overdue.join('，')}」的启动时间早于当前时间，将在项目启动后立即开始。` : ''}`,
    '项目启动后，将无法修改绩效模板。',
    '环节开始后，将无法修改对应环节的设置和开始时间。',
  ]
}

export function usePerformanceProjectStart(selected: Ref<PerformanceCycle | null>, cycles: Ref<PerformanceCycle[]>, active: Ref<boolean>, canManage: (project: PerformanceCycleProjectShell) => boolean) {
  const open = ref(false)
  const previewLoading = ref(false)
  const previewError = ref('')
  const submitting = ref(false)
  const preview = ref<{ project: PerformanceProject; nodes: PerformanceWorkflowNode[] } | null>(null)
  const details = computed(() => preview.value ? projectStartDetails(preview.value.project, preview.value.nodes) : [])
  const pending = new Set<number>()
  let previewVersion = 0
  let pollVersion = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let disposed = false

  function updateProject(cycleId: number, project: PerformanceProject) {
    if (!active.value || selected.value?.id !== cycleId || disposed) return
    const update = (cycle: PerformanceCycle) => ({ ...cycle, projects: cycle.projects.map(item => item.id === project.id ? { ...item, ...project } : item) })
    selected.value = update(selected.value)
    cycles.value = cycles.value.map(cycle => cycle.id === cycleId ? update(cycle) : cycle)
  }

  function stopPolling() {
    ++pollVersion
    if (timer) clearTimeout(timer)
    timer = undefined
  }

  watch([() => active.value, () => selected.value?.id, () => selected.value?.projects.filter(project => project.status === 'STARTING').map(project => project.id).join(',')], () => {
    stopPolling()
    if (!active.value || !selected.value?.projects.some(project => project.status === 'STARTING')) return
    const cycleId = selected.value.id
    const version = pollVersion
    const poll = async () => {
      try {
        const cycle = await performanceCycleApi.get(cycleId)
        if (disposed || version !== pollVersion || selected.value?.id !== cycleId || !active.value) return
        selected.value = cycle
        cycles.value = cycles.value.map(item => item.id === cycleId ? cycle : item)
      } catch {
      } finally {
        if (!disposed && version === pollVersion && active.value && selected.value?.id === cycleId && selected.value.projects.some(project => project.status === 'STARTING')) timer = setTimeout(poll, 2000)
      }
    }
    timer = setTimeout(poll, 2000)
  }, { immediate: true })

  async function startProject(project: PerformanceCycleProjectShell) {
    if (!selected.value || !active.value || !canManage(project) || project.status !== 'DRAFT' || !project.configuration_completed || project.start_blocked_reason || pending.has(project.id) || submitting.value) return
    const cycleId = selected.value.id
    const version = ++previewVersion
    preview.value = null
    previewError.value = ''
    previewLoading.value = true
    open.value = true
    try {
      const current = await performanceProjectApi.get(project.id)
      if (version !== previewVersion || !open.value || selected.value?.id !== cycleId || disposed) return
      if (current.status !== 'DRAFT') {
        updateProject(cycleId, current)
        open.value = false
        return
      }
      if (!current.template_id) { previewError.value = '项目尚未配置绩效模板'; return }
      const workflow = await performanceProjectApi.getTemplateWorkflow(cycleId, current.template_id)
      if (version !== previewVersion || !open.value || selected.value?.id !== cycleId || disposed) return
      preview.value = { project: current, nodes: workflow.nodes }
    } catch (error: any) {
      if (version === previewVersion && !disposed) previewError.value = error?.response?.data?.detail || '项目启动信息加载失败'
    } finally {
      if (version === previewVersion && !disposed) previewLoading.value = false
    }
  }

  async function confirmStart() {
    const project = preview.value?.project
    const cycleId = selected.value?.id
    if (!open.value || !project || !cycleId || submitting.value || previewLoading.value || previewError.value || pending.has(project.id) || !active.value || !canManage(project)) return
    pending.add(project.id)
    submitting.value = true
    try {
      const result = await performanceProjectApi.start(project.id)
      updateProject(cycleId, result)
    } catch {
    } finally {
      pending.delete(project.id)
      submitting.value = false
      open.value = false
      preview.value = null
    }
  }

  watch([() => active.value, () => selected.value?.id], () => {
    ++previewVersion
    open.value = false
    preview.value = null
    previewLoading.value = false
  })
  watch(open, visible => { if (!visible) { ++previewVersion; preview.value = null; previewLoading.value = false } })
  onBeforeUnmount(() => { disposed = true; ++previewVersion; stopPolling() })
  return { open, previewLoading, previewError, submitting, details, startProject, confirmStart }
}
