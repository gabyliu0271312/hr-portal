import { computed, ref, shallowRef } from 'vue'
import { projectManagementApi } from '@/api/performance'
import { randomId } from '@/api/client'

type Options = NonNullable<Parameters<typeof projectManagementApi.authorizeTask>[5]>
export type DelegationRequest = { project_id: number; task_id: number; action: 'AUTHORIZE' | 'TRANSFER'; recipient: string; options: Options; taskLabel?: string; recipientLabel?: string }
type Result = Awaited<ReturnType<typeof projectManagementApi.authorizeTask>>
type Entry = { request: DelegationRequest; operation: symbol; operationId?: string; result?: Result }

function requestKey() {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function useTaskDelegationRequests(completed: (count: number, notification: string, id?: number | string, skippedCount?: number) => void, refresh: () => void, groupRequests = true) {
  const entries = new Map<string, Entry>()
  const pending = shallowRef<Entry[]>([])
  const saving = ref(false), message = ref('')
  const retrySummary = computed(() => [...new Set(pending.value.map(entry => entry.request.recipient))].join('、'))
  function fingerprint(request: DelegationRequest) { return JSON.stringify([request.project_id, request.task_id, request.action, request.recipient, request.options]) }
  function originalKey(entry: Entry) {
    return fingerprint({ ...entry.request, options: { ...entry.request.options, idempotency_key: undefined, batch_key: undefined } })
  }
  function isUncertain(requests: DelegationRequest[]) {
    return requests.some(request => pending.value.some(entry => fingerprint(request) === originalKey(entry)))
  }
  let stopped = false
  async function execute(batch: Entry[], retry = false) {
    if (saving.value || stopped) return
    saving.value = true
    try {
      for (const [index, entry] of batch.entries()) {
        if (entry.result) continue
        const request = entry.request
        const args = [request.project_id, request.task_id, request.action, request.recipient, '', request.options] as const
        const result = entry.operationId ? await projectManagementApi.authorizeTask(...args, {
          'X-Operation-ID': entry.operationId, 'X-Request-Attempt': retry ? 'retry' : 'first',
          'X-Operation-Size': String(batch.length), 'X-Operation-Index': String(index + 1),
        }) : await projectManagementApi.authorizeTask(...args)
        if (stopped) return
        if (!groupRequests && (!result?.id || result.task_id !== request.task_id || result.skipped)) throw new Error('校准授权结果未确认')
        entry.result = result
      }
      const successful = batch.filter(entry => !entry.result?.skipped), skipped = batch.length - successful.length
      pending.value = pending.value.filter(entry => !batch.includes(entry))
      for (const entry of batch) entries.delete(originalKey(entry))
      if (groupRequests) message.value = `已处理 ${successful.length} 项，跳过 ${skipped} 项`
      else if (!pending.value.length) message.value = ''
      const first = successful[0]?.result
      completed(successful.length, successful.at(-1)?.result?.notification_status || '', first?.batch_id ?? first?.id, skipped)
    } catch {
      if (stopped) return
      pending.value = [...new Map([...pending.value, ...batch].map(entry => [fingerprint(entry.request), entry])).values()]
      const done = batch.filter(entry => entry.result && !entry.result.skipped).length, skipped = batch.filter(entry => entry.result?.skipped).length
      message.value = `已处理 ${done} 项，跳过 ${skipped} 项，其余结果未确认。可显式重试未确认项（接收人工号：${retrySummary.value}），将沿用原请求与请求键；关闭或刷新名单不会自动提交。刷新浏览器后无法恢复。`
      refresh()
    } finally { saving.value = false }
  }
  function submit(requests: DelegationRequest[]) {
    if (stopped || saving.value || !requests.length) return
    if (isUncertain(requests)) {
      if (!groupRequests) return
      const batch = requests.map(request => entries.get(fingerprint(request)))
      const first = batch[0]
      if (first && batch.every(entry => entry && entry.request.options.batch_key === first.request.options.batch_key)) {
        const original = pendingGroup(first)
        if (batch.length === original.length && original.every(entry => batch.includes(entry))) return execute(original)
      }
      return
    }
    const operation = Symbol(), operationId = groupRequests ? undefined : randomId()
    const batchKey = groupRequests && requests.length > 1 ? requestKey() : undefined
    const batch = requests.map(request => {
      const fingerprintKey = fingerprint(request)
      let entry = entries.get(fingerprintKey)
      if (!entry) {
        const options = { ...request.options, idempotency_key: requestKey(), ...(batchKey ? { batch_key: batchKey } : {}) }
        entry = { operation, operationId, request: { ...request, options: JSON.parse(JSON.stringify(options)) } }
        entries.set(fingerprintKey, entry)
      }
      return entry
    })
    return execute(groupRequests ? batch : [...new Set(batch)])
  }
  function pendingGroup(first: Entry) {
    return pending.value.filter(entry => entry.operation === first.operation)
  }
  return { saving, message, pending, isUncertain, submit, stop: () => { stopped = true }, retry: () => {
    const first = pending.value[0]
    if (first) return execute(pendingGroup(first), true)
  } }
}
