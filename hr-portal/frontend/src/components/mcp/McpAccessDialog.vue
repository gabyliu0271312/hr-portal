<script setup lang="ts">
import { onMounted, ref } from 'vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { mcpApi, type McpGrant } from '@/api/mcp'

const props = defineProps<{ requestId?: string }>()
const emit = defineEmits<{ close: [] }>()
const list = ref<Awaited<ReturnType<typeof mcpApi.grants>>>()
const consent = ref<Awaited<ReturnType<typeof mcpApi.request>>>()
const revoking = ref<McpGrant>()
const busy = ref(false)
const error = ref('')
const labels: Record<string, string> = { active: '有效', expired: '已到期', revoked: '已撤销', disabled: '已停用' }
const columns = [
  { key: 'client_name', label: '客户端', minWidth: 140, fill: true }, { key: 'scope', label: '范围', width: 100 },
  { key: 'status', label: '状态', width: 90 }, { key: 'confirmed_at', label: '确认时间', width: 164 },
  { key: 'expires_at', label: '到期时间', width: 164 }, { key: 'last_used_at', label: '最近使用', width: 164 },
  { key: 'action', label: '操作', width: 96, fixed: 'right' as const },
]
const formatter = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short', hourCycle: 'h23' })

async function load() {
  busy.value = true
  error.value = ''
  try {
    if (props.requestId) {
      if (!/^[a-zA-Z0-9_-]{1,128}$/.test(props.requestId)) throw Error()
      consent.value = await mcpApi.request(props.requestId)
    } else {
      list.value = await mcpApi.grants()
    }
  } catch {
    error.value = props.requestId ? '请求已失效或不可用。请从客户端重新发起连接。' : '无法加载本人授权，请重试。'
  } finally {
    busy.value = false
  }
}

async function decide(approve: boolean) {
  if (!props.requestId || !consent.value || busy.value) return
  busy.value = true
  try {
    const { redirect_uri } = await mcpApi.decide(props.requestId, approve, consent.value.csrf)
    const target = new URL(redirect_uri)
    const local = target.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(target.hostname)
    if ((!local && target.protocol !== 'https:') || target.username || target.password || target.hash) throw Error()
    window.location.replace(target.href)
  } catch {
    consent.value = undefined
    error.value = '无法返回客户端，请在个人设置核对授权状态。'
  } finally {
    busy.value = false
  }
}

async function revoke() {
  if (!revoking.value || busy.value) return
  busy.value = true
  try {
    await mcpApi.revoke(revoking.value.grant_id)
    revoking.value = undefined
    list.value = undefined
    await load()
  } catch {
    error.value = '撤销失败，授权状态未更新，请重试。'
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>

<template>
  <UiDialogShell :model-value="true" :title="requestId ? '确认 MCP 授权' : '个人设置 · MCP 接入'"
    :loading="busy" :dismissible="!consent" :show-close="!consent" :close-on-outside="false"
    :width="requestId || revoking ? 'var(--ui-dialog-width)' : 'min(94vw, 70rem)'" @close="emit('close')">
    <div class="access">
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-else-if="busy && !list && !consent" role="status">正在核对本人授权…</p>
      <template v-if="consent">
        <p><strong>{{ consent.display_name }}</strong>，是否允许「<bdi>{{ consent.client_name }}</bdi>」以你的身份只读查询 HR 数据？</p>
        <p>目标服务：{{ consent.resource }}<br>授权范围：{{ consent.scope }}，不超出你当前的查看权限。</p>
      </template>
      <template v-else-if="revoking">
        <p>撤销「<bdi>{{ revoking.client_name }}</bdi>」的本次授权？该连接将无法继续读取，其他授权不受影响。</p>
      </template>
      <template v-else-if="list">
        <template v-if="list.eligible && list.address">
          <strong>服务地址：{{ list.address }}</strong>
          <p>在本地客户端添加 Streamable HTTP 服务，填入上方地址，发起连接后在浏览器核对身份并确认授权。</p>
        </template>
        <p v-else>当前不可新增连接，仍可撤销本人已有授权。</p>
      </template>
      <p v-if="consent || list" class="risk">仅限合成数据。结果可能保存在客户端或模型供应商处，平台无法控制后续留存、训练、复制或转发。撤销不能收回已发出的数据。</p>
      <template v-if="list && !revoking">
        <strong>本人授权（上海时间）</strong>
        <UiTable :columns="columns" :rows="list.grants" row-key="grant_id" aria-label="本人授权" empty-text="暂无授权，连接并确认后可在此查看。" max-height="40vh" sticky-header-top="0">
          <template #cell="{ column, value, row }">
            <template v-if="column.key === 'status'">{{ labels[String(value)] ?? '未知' }}</template>
            <template v-else-if="column.key.endsWith('_at')">{{ value ? formatter.format(new Date(String(value))) : '尚未使用' }}</template>
            <template v-else-if="column.key === 'action'">
              <UiButton v-if="['active', 'disabled'].includes(row.status)" size="small" variant="link" @click="revoking = row">撤销</UiButton>
            </template>
            <template v-else>{{ value }}</template>
          </template>
        </UiTable>
      </template>
    </div>
    <template #footer>
      <template v-if="consent">
        <UiButton :disabled="busy" @click="decide(false)">取消</UiButton>
        <UiButton variant="primary" :disabled="busy" @click="decide(true)">同意授权</UiButton>
      </template>
      <template v-else-if="revoking">
        <UiButton :disabled="busy" @click="revoking = undefined; error = ''">取消</UiButton>
        <UiButton variant="danger" :loading="busy" @click="revoke">确认撤销</UiButton>
      </template>
      <template v-else>
        <UiButton v-if="!requestId && error" :disabled="busy" @click="load">重试</UiButton>
        <UiButton :disabled="busy" @click="emit('close')">关闭</UiButton>
      </template>
    </template>
  </UiDialogShell>
</template>

<style scoped>
.access { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--spacing-3); overflow-wrap: anywhere; line-height: var(--line-height-base); }
p { margin: 0; }
.risk { padding: var(--spacing-3); background: var(--color-bg-hover); color: var(--color-text-secondary); border-radius: var(--control-radius); }
[role=alert] { color: var(--color-danger); }
</style>
