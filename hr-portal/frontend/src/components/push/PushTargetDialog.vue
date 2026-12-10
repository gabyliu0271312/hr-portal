<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Hide, Refresh, View } from '@element-plus/icons-vue'
import type { PushTargetIn, PushTargetOut, QueryParameterInput } from '@/api/push_targets'
import type { MappingDocument } from '@/api/mapping'
import { pushTargetsApi } from '@/api/push_targets'
import { dataApi, type ColumnInfo } from '@/api/data'
import { SCHEDULE_OPTIONS } from '@/config/dataSources'
import { PASSWORD_POLICY_HINT, generateStrongPassword } from '@/utils/passwordPolicy'
import PushFieldMapper from './PushFieldMapper.vue'
import ApiExposeQueryParameters from './ApiExposeQueryParameters.vue'
import ServiceSourcePicker from '@/components/warehouse/ServiceSourcePicker.vue'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'

const props = withDefaults(defineProps<{ sourceTable: string; sourceColumns?: ColumnInfo[]; permissionMenu?: string }>(), {
  permissionMenu: 'warehouse.service',
})
const isMultiSource = !props.sourceTable
const emit = defineEmits<{ 'done': [target: PushTargetOut] }>()

const visible = ref(false)
const saving = ref(false)
const currentTarget = ref<PushTargetOut | null>(null)
const sourceColumns = ref<ColumnInfo[]>([])
const revealedSecrets = ref<Record<string, string>>({})
const revealing = ref(false)
const fieldMapper = ref<InstanceType<typeof PushFieldMapper> | null>(null)

function notify(type: 'success' | 'warning' | 'error', message: string) {
  ElMessage[type]({ message, customClass: 'push-target-dialog-message' })
}

async function revealSecret(key: string) {
  if (!currentTarget.value) return
  if (revealedSecrets.value[key] !== undefined) {
    // 再次点击隐藏
    delete revealedSecrets.value[key]
    return
  }
  revealing.value = true
  try {
    const secrets = await pushTargetsApi.reveal(currentTarget.value.id)
    revealedSecrets.value[key] = secrets[key] ?? '（未设置）'
  } catch {
    notify('error','获取失败')
  } finally {
    revealing.value = false
  }
}

const sourceCapabilities = ref<Record<string, { supported: boolean; reason?: string }>>({})
const availablePushTypes = computed(() => PUSH_TYPES.filter((type) => sourceCapabilities.value[type.value]?.supported !== false))

async function loadSourceCapabilities() {
  const sourceType = isMultiSource ? sourceRef.value.source_type : props.sourceTable.startsWith('report:') ? 'report' : 'table'
  const sourceId = isMultiSource ? sourceRef.value.source_id : sourceType === 'report' ? props.sourceTable.split(':', 2)[1] : props.sourceTable
  if (!sourceId) { sourceCapabilities.value = {}; return }
  try {
    sourceCapabilities.value = (await pushTargetsApi.sourceCapabilities(sourceType, sourceId)).capabilities
  } catch {
    sourceCapabilities.value = {}
  }
}

const PUSH_TYPES = [
  { value: 'external_db', label: '写入外部数据库（MySQL/PostgreSQL）' },
  { value: 'http_push', label: 'POST JSON 到接口' },
  { value: 'api_expose', label: '暴露只读 API（对方主动拉取）' },
  { value: 'db_realtime', label: '实时只读数据库访问（对方直连 PostgreSQL）' },
  { value: 'db_snapshot', label: '同步快照数据库访问（支持定时刷新）' },
  { value: 'feishu_sheet', label: '写入飞书在线表格' },
]

const DIALECTS = [
  { value: 'mysql', label: 'MySQL' },
  { value: 'postgresql', label: 'PostgreSQL' },
]

const isExposeType = (t: string) => t === 'api_expose' || t === 'db_realtime'
const isIpWhitelistType = (t: string) => t === 'api_expose' || t === 'db_realtime' || t === 'db_snapshot'

const form = reactive<{
  name: string
  description: string
  push_type: string
  is_active: boolean
  schedule: string
  field_mappings: { source: string; target: string }[]
  mapping_component: MappingDocument | null
  period_ym: string
  dialect: string
  host: string
  port: string
  database: string
  db_user: string
  password: string
  target_table: string
  url: string
  method: string
  bearer_token: string
  batch_size: string
  app_id: string
  app_secret: string
  readonly_password: string
  ip_whitelist_enabled: boolean
  ip_whitelist: string
  query_parameters: QueryParameterInput[]
  feishu_app_id: string
  feishu_app_secret: string
  feishu_wiki_url_or_token: string
  feishu_spreadsheet_token: string
  feishu_sheet_id: string
  feishu_start_cell: string
  feishu_include_header: boolean
  feishu_batch_size: string
}>({
  name: '', description: '', push_type: 'external_db',
  is_active: true, schedule: '手动触发', field_mappings: [], mapping_component: null, period_ym: '',
  dialect: 'mysql', host: '', port: '3306', database: '', db_user: '', password: '', target_table: '',
  url: '', method: 'POST', bearer_token: '', batch_size: '500',
  app_id: '', app_secret: '', readonly_password: '', ip_whitelist_enabled: true, ip_whitelist: '', query_parameters: [],
  feishu_app_id: '', feishu_app_secret: '', feishu_wiki_url_or_token: '',
  feishu_spreadsheet_token: '', feishu_sheet_id: '', feishu_start_cell: 'A1',
  feishu_include_header: true, feishu_batch_size: '1000',
})

async function open(target?: PushTargetOut | null) {
  await loadSourceCapabilities()
  currentTarget.value = target ?? null
  revealedSecrets.value = {}
  Object.assign(form, {
    feishu_app_id: '', feishu_app_secret: '', feishu_wiki_url_or_token: '',
    feishu_spreadsheet_token: '', feishu_sheet_id: '', feishu_start_cell: 'A1',
    feishu_include_header: true, feishu_batch_size: '1000',
  })
  sourceColumns.value = props.sourceColumns?.length
    ? [...props.sourceColumns]
    : props.sourceTable
      ? await dataApi.columns(props.sourceTable).catch(() => [])
      : []

  if (target) {
    // 编辑时回填来源资产
    if (isMultiSource) {
      sourceRef.value = normalizeSourceRef(target)
    }
    const s = target.settings || {}
    form.name = target.name
    form.description = target.description ?? ''
    form.push_type = target.push_type
    form.is_active = target.is_active
    form.field_mappings = (target.field_mappings || []).map((m: any) => ({ ...m }))
    form.mapping_component = target.mapping_component ? JSON.parse(JSON.stringify(target.mapping_component)) : null
    form.schedule = s.schedule ?? '手动触发'
    form.period_ym = s.period_ym ?? ''
    form.ip_whitelist_enabled = s.ip_whitelist_enabled !== false
    form.ip_whitelist = (s.ip_whitelist || []).join(', ')
    form.query_parameters = (s.query_parameters || []).map((item: QueryParameterInput) => ({
      column: item.column,
      required: Boolean(item.required),
    }))
    if (target.push_type === 'external_db') {
      form.dialect = s.dialect ?? 'mysql'
      form.host = s.host ?? ''
      form.port = String(s.port ?? 3306)
      form.database = s.database ?? ''
      form.db_user = s.user ?? ''
      form.target_table = s.target_table ?? ''
    } else if (target.push_type === 'http_push') {
      form.url = s.url ?? ''
      form.method = s.method ?? 'POST'
      form.batch_size = String(s.batch_size ?? 500)
    } else if (target.push_type === 'api_expose') {
      form.app_id = s.app_id ?? ''
    } else if (target.push_type === 'feishu_sheet') {
      form.feishu_wiki_url_or_token = String(s.wiki_url_or_token ?? '').trim() || String(s.FEISHU_WIKI_URL_OR_TOKEN ?? '')
      form.feishu_spreadsheet_token = String(s.spreadsheet_token ?? '').trim() || String(s.FEISHU_SPREADSHEET_TOKEN ?? '')
      form.feishu_sheet_id = s.sheet_id ?? s.FEISHU_SHEET_ID ?? ''
      form.feishu_start_cell = s.start_cell ?? s.FEISHU_START_CELL ?? 'A1'
      const includeHeader = String(s.include_header ?? '').trim() || String(s.FEISHU_INCLUDE_HEADER ?? '').trim()
      form.feishu_include_header = !includeHeader || ['true', '1', 'yes', 'y', '是'].includes(includeHeader.toLowerCase())
      form.feishu_batch_size = String(s.batch_size ?? s.FEISHU_BATCH_SIZE ?? 1000)
    }
  } else {
    if (isMultiSource) {
      sourceRef.value = { source_type: 'table', source_id: '', source_label: '' }
    }
    Object.assign(form, {
      name: '', description: '', push_type: 'external_db', is_active: true,
      schedule: '手动触发', field_mappings: [], mapping_component: null, period_ym: '', ip_whitelist_enabled: true, ip_whitelist: '', query_parameters: [],
      dialect: 'mysql', host: '', port: '3306', database: '', db_user: '', password: '', target_table: '',
      url: '', method: 'POST', bearer_token: '', batch_size: '500',
      app_id: '', app_secret: '', readonly_password: '',
    })
  }
  visible.value = true
}

function parseIpWhitelist(): string[] {
  return form.ip_whitelist.split(/[,\n]/).map((s) => s.trim()).filter(Boolean)
}

function resetPassword(field: 'password' | 'readonly_password' | 'app_secret' | 'feishu_app_secret') {
  form[field] = generateStrongPassword(20)
  if (field === 'readonly_password') delete revealedSecrets.value.readonly_password
  notify('success','已生成随机强密码')
}

const sourceRef = ref({ source_type: 'table', source_id: props.sourceTable, source_label: '' })

function normalizeSourceRef(target: PushTargetOut) {
  const sourceTable = target.source_table || ''
  if (sourceTable.startsWith('report:')) {
    return {
      source_type: 'report',
      source_id: sourceTable.split(':', 2)[1] || target.source_id || '',
      source_label: target.source_label || '',
    }
  }
  return {
    source_type: target.source_type || 'table',
    source_id: target.source_id || sourceTable || '',
    source_label: target.source_label || '',
  }
}

function legacySourceTable(ref: { source_type: string; source_id: string }) {
  if (ref.source_type === 'report') return `report:${ref.source_id}`
  return ref.source_id
}

function buildPayload(): PushTargetIn {
  const st = isMultiSource ? legacySourceTable(sourceRef.value) : props.sourceTable
  const mapping = fieldMapper.value?.serialize()
  if (mapping && !mapping.ok) throw new Error(mapping.reason)
  const base: PushTargetIn = {
    source_table: st,
    source_type: isMultiSource ? sourceRef.value.source_type : 'table',
    source_id: isMultiSource ? sourceRef.value.source_id : st,
    source_label: isMultiSource ? sourceRef.value.source_label : '',
    name: form.name.trim(),
    description: form.description.trim() || null,
    push_type: form.push_type as any,
    settings: {},
    secrets: {},
    field_mappings: isExposeType(form.push_type)
      ? []
      : mapping?.ok && mapping.storageMode === 'legacy_v1'
        ? mapping.mappings
        : form.field_mappings.filter((m) => m.source && m.target),
    mapping_storage_mode: mapping?.ok ? mapping.storageMode : 'legacy_v1',
    mapping_component: mapping?.ok && mapping.storageMode === 'component_v1'
      ? mapping.document
      : null,
    is_active: form.is_active,
    schedule: isExposeType(form.push_type) ? '手动触发' : form.schedule,
  }
  if (form.push_type === 'external_db') {
    base.settings = {
      period_ym: form.period_ym,
      dialect: form.dialect, host: form.host, port: Number(form.port),
      database: form.database, user: form.db_user, target_table: form.target_table,
    }
    if (form.password) base.secrets = { password: form.password }
  } else if (form.push_type === 'http_push') {
    base.settings = { period_ym: form.period_ym, url: form.url, method: form.method, batch_size: Number(form.batch_size) }
    if (form.bearer_token) base.secrets = { bearer_token: form.bearer_token }
  } else if (form.push_type === 'api_expose') {
    base.settings = {
      app_id: form.app_id,
      ip_whitelist_enabled: form.ip_whitelist_enabled,
      ip_whitelist: parseIpWhitelist(),
      query_parameters: form.query_parameters.filter((item) => item.column),
    }
    if (form.app_secret) base.secrets = { app_secret: form.app_secret }
  } else if (form.push_type === 'db_realtime' || form.push_type === 'db_snapshot') {
    base.settings = { period_ym: form.period_ym, ip_whitelist_enabled: form.ip_whitelist_enabled, ip_whitelist: parseIpWhitelist() }
    if (form.readonly_password) base.secrets = { readonly_password: form.readonly_password }
  } else if (form.push_type === 'feishu_sheet') {
    base.settings = {
      period_ym: form.period_ym,
      wiki_url_or_token: form.feishu_wiki_url_or_token.trim(),
      spreadsheet_token: form.feishu_spreadsheet_token.trim(),
      sheet_id: form.feishu_sheet_id,
      start_cell: form.feishu_start_cell || 'A1',
      include_header: form.feishu_include_header,
      batch_size: Number(form.feishu_batch_size || 1000),
    }
    const appId = form.feishu_app_id.trim()
    const appSecret = form.feishu_app_secret.trim()
    base.secrets = { ...(appId && { app_id: appId }), ...(appSecret && { app_secret: appSecret }) }
  }
  return base
}

async function confirm() {
  if (!form.name.trim()) { notify('warning','请填写推送目标名称'); return }
  if (form.push_type === 'feishu_sheet' && !form.feishu_wiki_url_or_token.trim() && !form.feishu_spreadsheet_token.trim()) {
    notify('warning','请填写 Spreadsheet Token 或 Wiki 链接/节点 Token')
    return
  }
  if (isIpWhitelistType(form.push_type) && form.ip_whitelist_enabled && !parseIpWhitelist().length) {
    notify('warning','已开启 IP 白名单限制，请至少配置一个 IP 或 CIDR')
    return
  }
  saving.value = true
  try {
    const payload = buildPayload()
    const result = currentTarget.value
      ? await pushTargetsApi.update(currentTarget.value.id, payload)
      : await pushTargetsApi.create(payload)
    notify('success',currentTarget.value ? '已更新' : '已创建')
    visible.value = false
    emit('done', result)
  } catch (e: any) {
    notify('error',e?.response?.data?.detail || e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function downloadDocumentation() {
  if (!currentTarget.value) return
  try {
    const blob = await pushTargetsApi.integrationDocumentation(currentTarget.value.id)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `push-target-${currentTarget.value.id}-integration.txt`
    link.click()
    URL.revokeObjectURL(url)
  } catch {
    notify('error','下载对接文档失败')
  }
}

function copyUrl(id: number) {
  const url = `${window.location.origin}/api/v1/push-targets/${id}/data`
  navigator.clipboard.writeText(url).then(() => notify('success','已复制')).catch(() => notify('error','复制失败'))
}

const apiBaseUrl = window.location.origin

watch(sourceRef, loadSourceCapabilities, { deep: true })

defineExpose({ open })
</script>

<template>
  <UiDialogShell
    v-model="visible"
    :title="currentTarget ? '编辑推送目标' : '新建推送目标'"
    width="var(--performance-notification-dialog-width)"
    :close-on-outside="false"
    :loading="saving"
  >
    <el-form :model="form" label-position="top">
      <!-- 多来源模式：选择来源资产 -->
      <div v-if="isMultiSource" class="section-title">来源资产</div>
      <el-form-item v-if="isMultiSource" label="选择来源" required>
        <ServiceSourcePicker v-model="sourceRef" :allowed-types="['table', 'report']" />
      </el-form-item>

      <div class="section-title">基本信息</div>
      <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 16px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="如 推送到IT系统" />
        </el-form-item>
        <el-form-item label="状态">
          <UiSwitch v-model="form.is_active" aria-label="启用推送" />
        </el-form-item>
      </div>
      <el-form-item label="推送方式" required>
        <el-select popper-class="ui-dialog-tree-popper" v-model="form.push_type" style="width: 100%">
          <el-option v-for="t in availablePushTypes" :key="t.value" :label="t.label" :value="t.value" />
        </el-select>
      </el-form-item>

      <!-- 调度 + 月份：仅主动推送类型显示 -->
      <template v-if="!isExposeType(form.push_type)">
        <el-form-item label="调度计划">
          <el-select popper-class="ui-dialog-tree-popper" v-model="form.schedule" style="width: 240px">
            <el-option v-for="s in SCHEDULE_OPTIONS" :key="s.value" :label="s.label" :value="s.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="月份（月度表专用，YYYYMM，空则推全量）">
          <el-input v-model="form.period_ym" placeholder="如 202504" style="width: 160px" />
        </el-form-item>
      </template>

      <!-- external_db -->
      <template v-if="form.push_type === 'external_db'">
        <div class="section-title">数据库连接</div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
          <el-form-item label="数据库类型">
            <el-select popper-class="ui-dialog-tree-popper" v-model="form.dialect" style="width: 100%">
              <el-option v-for="d in DIALECTS" :key="d.value" :label="d.label" :value="d.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="目标表名" required>
            <el-input v-model="form.target_table" placeholder="如 beisen_salary_report" />
          </el-form-item>
        </div>
        <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 16px">
          <el-form-item label="Host" required>
            <el-input v-model="form.host" placeholder="192.168.1.100" />
          </el-form-item>
          <el-form-item label="Port">
            <el-input v-model="form.port" placeholder="3306" />
          </el-form-item>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px">
          <el-form-item label="数据库名" required>
            <el-input v-model="form.database" />
          </el-form-item>
          <el-form-item label="用户名" required>
            <el-input v-model="form.db_user" />
          </el-form-item>
          <el-form-item label="密码">
            <div class="password-row">
              <el-input v-model="form.password" type="password" placeholder="不修改留空" show-password />
              <el-button plain @click="resetPassword('password')">随机重置</el-button>
            </div>
            <div class="password-hint">{{ PASSWORD_POLICY_HINT }}</div>
          </el-form-item>
        </div>
      </template>

      <!-- http_push -->
      <template v-else-if="form.push_type === 'http_push'">
        <div class="section-title">接口配置</div>
        <div style="display: grid; grid-template-columns: 3fr 1fr; gap: 16px">
          <el-form-item label="接口 URL" required>
            <el-input v-model="form.url" placeholder="https://..." />
          </el-form-item>
          <el-form-item label="方法">
            <el-select popper-class="ui-dialog-tree-popper" v-model="form.method" style="width: 100%">
              <el-option value="POST" label="POST" />
              <el-option value="PUT" label="PUT" />
            </el-select>
          </el-form-item>
        </div>
        <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 16px">
          <el-form-item label="Bearer Token（可选）">
            <el-input v-model="form.bearer_token" type="password" show-password />
          </el-form-item>
          <el-form-item label="批次大小">
            <el-input v-model="form.batch_size" placeholder="500" />
          </el-form-item>
        </div>
      </template>

      <!-- api_expose -->
      <template v-else-if="form.push_type === 'api_expose'">
        <div class="section-title">鉴权配置</div>
        <template v-if="currentTarget">
          <!-- 编辑已有记录：显示已保存值 + 眼睛 -->
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
            <el-form-item label="AppID">
              <div style="display: flex; align-items: center; gap: var(--spacing-2); width: 100%">
                <el-input
                  :model-value="revealedSecrets['app_id'] !== undefined ? revealedSecrets['app_id'] : '******'"
                  readonly style="flex: 1"
                />
                <el-button link :loading="revealing" @click="revealSecret('app_id')">
                  <el-icon>{{ revealedSecrets['app_id'] !== undefined ? '🙈' : '👁' }}</el-icon>
                </el-button>
              </div>
            </el-form-item>
            <el-form-item label="AppSecret">
              <div style="display: flex; align-items: center; gap: var(--spacing-2); width: 100%">
                <el-input
                  :model-value="revealedSecrets['app_secret'] !== undefined ? revealedSecrets['app_secret'] : '******'"
                  readonly style="flex: 1"
                />
                <el-button link :loading="revealing" @click="revealSecret('app_secret')">
                  <el-icon>{{ revealedSecrets['app_secret'] !== undefined ? '🙈' : '👁' }}</el-icon>
                </el-button>
              </div>
            </el-form-item>
          </div>
          <div style="font-size: 12px; color: var(--color-text-placeholder); margin-bottom: 8px">
            AppID 和 AppSecret 由系统自动生成，点击眼睛图标查看。
          </div>
        </template>
        <template v-else>
          <!-- 新建：提示将自动生成 -->
          <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
            保存后系统将自动生成 AppID 和 AppSecret，在编辑页查看。
          </el-alert>
        </template>
        <el-form-item label="IP 白名单限制">
          <UiSwitch v-model="form.ip_whitelist_enabled" aria-label="IP 白名单限制" />
        </el-form-item>
        <el-form-item v-if="form.ip_whitelist_enabled" label="IP 白名单（必填，支持 IP 或 CIDR）" required>
          <el-input v-model="form.ip_whitelist" type="textarea" :rows="3" placeholder="192.168.1.100, 10.0.0.0/24" />
        </el-form-item>
        <ApiExposeQueryParameters
          v-if="isMultiSource ? Boolean(sourceRef.source_id) : Boolean(props.sourceTable)"
          v-model="form.query_parameters"
          :source-table="isMultiSource ? legacySourceTable(sourceRef) : props.sourceTable"
        />
        <div style="font-size: 12px; color: var(--color-text-placeholder); line-height: 1.6; margin-bottom: 8px">
          对方拉取时需在请求头携带：<code>X-App-Id: {AppID}</code>
          <code style="margin-left: 8px">X-App-Secret: {AppSecret}</code>
        </div>
        <el-form-item v-if="currentTarget" label="拉取 URL">
          <el-input
            :model-value="`${apiBaseUrl}/api/v1/push-targets/${currentTarget.id}/data`"
            readonly
          >
            <template #append>
              <el-button @click="copyUrl(currentTarget.id)">复制</el-button>
            </template>
          </el-input>
        </el-form-item>
      </template>

      <!-- feishu_sheet -->
      <template v-else-if="form.push_type === 'feishu_sheet'">
        <div class="section-title">飞书表格配置</div>
        <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
          将当前业务表数据写入飞书在线表格。请确保飞书应用已开通 sheets 读写权限，并已获得目标表格编辑权限。
        </el-alert>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
          <el-form-item label="App ID" :required="currentTarget?.push_type !== 'feishu_sheet'">
            <el-input v-model="form.feishu_app_id" :placeholder="currentTarget?.push_type === 'feishu_sheet' ? '不修改可留空' : '飞书开放平台应用 App ID'" />
          </el-form-item>
          <el-form-item label="App Secret" :required="currentTarget?.push_type !== 'feishu_sheet'">
            <el-input v-model="form.feishu_app_secret" type="password" show-password :placeholder="currentTarget?.push_type === 'feishu_sheet' ? '不修改可留空' : '飞书开放平台应用 App Secret'" />
          </el-form-item>
        </div>
        <el-form-item label="Wiki 链接或节点 Token">
          <el-input v-model="form.feishu_wiki_url_or_token" placeholder="https://xxx.feishu.cn/wiki/xxxx 或 wiki node token" />
        </el-form-item>
        <el-form-item label="Spreadsheet Token">
          <el-input v-model="form.feishu_spreadsheet_token" placeholder="与 Wiki 链接二选一；两者都填时优先使用 Spreadsheet Token" />
        </el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px">
          <el-form-item label="Sheet ID">
            <el-input v-model="form.feishu_sheet_id" placeholder="可留空，默认第一个工作表" />
          </el-form-item>
          <el-form-item label="起始单元格">
            <el-input v-model="form.feishu_start_cell" placeholder="A1" />
          </el-form-item>
          <el-form-item label="批次行数">
            <el-input v-model="form.feishu_batch_size" placeholder="1000" />
          </el-form-item>
        </div>
        <el-form-item label="写入表头">
          <UiSwitch v-model="form.feishu_include_header" aria-label="写入表头" />
        </el-form-item>
      </template>

      <!-- db_realtime / db_snapshot -->
      <template v-else-if="form.push_type === 'db_realtime' || form.push_type === 'db_snapshot'">
        <div class="section-title">访问控制</div>
        <el-form-item label="IP 白名单限制">
          <UiSwitch v-model="form.ip_whitelist_enabled" aria-label="IP 白名单限制" />
        </el-form-item>
        <el-form-item v-if="form.ip_whitelist_enabled" label="IP 白名单（必填，支持 IP 或 CIDR）" required>
          <el-input v-model="form.ip_whitelist" type="textarea" :rows="3" placeholder="192.168.1.100, 10.0.0.0/24" />
        </el-form-item>
        <div class="section-title">连接信息（保存后自动生成）</div>
        <template v-if="currentTarget?.settings?.conn_url">
          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item label="数据库名">{{ currentTarget.settings.database }}</el-descriptions-item>
            <el-descriptions-item label="主机">{{ currentTarget.settings.host }}</el-descriptions-item>
            <el-descriptions-item label="端口">{{ currentTarget.settings.port }}</el-descriptions-item>
            <el-descriptions-item label="用户名">{{ currentTarget.settings.readonly_user }}</el-descriptions-item>
            <el-descriptions-item label="密码">
              <div class="secret-actions">
                <span class="secret-value">
                  {{ form.readonly_password || (revealedSecrets['readonly_password'] !== undefined ? revealedSecrets['readonly_password'] : '••••••••••••') }}
                </span>
                <el-button link size="small" :loading="revealing" :title="revealedSecrets['readonly_password'] !== undefined ? '隐藏密码' : '显示密码'" @click="revealSecret('readonly_password')">
                  <el-icon><Hide v-if="revealedSecrets['readonly_password'] !== undefined" /><View v-else /></el-icon>
                </el-button>
                <el-button size="small" plain @click="resetPassword('readonly_password')">
                  <el-icon><Refresh /></el-icon>随机重置
                </el-button>
              </div>
            </el-descriptions-item>
            <el-descriptions-item label="Schema">
              <el-text copyable>{{ currentTarget.settings.schema }}</el-text>
            </el-descriptions-item>
            <el-descriptions-item label="表名">
              <el-text copyable>{{ currentTarget.settings.view || currentTarget.settings.table }}</el-text>
            </el-descriptions-item>
            <el-descriptions-item label="JDBC URL">
              <el-text copyable>{{ currentTarget.settings.jdbc_url || currentTarget.settings.conn_url }}</el-text>
            </el-descriptions-item>
            <el-descriptions-item label="连接 URL">
              <el-text copyable>{{ currentTarget.settings.conn_url }}</el-text>
            </el-descriptions-item>
          </el-descriptions>
        </template>
        <el-alert v-else type="info" :closable="false" show-icon>
          保存后系统将自动创建只读账号，连接信息将在此处显示。
        </el-alert>
      </template>

      <!-- 字段映射：仅主动推送类型显示 -->
      <template v-if="!isExposeType(form.push_type)">
        <div class="section-title">字段映射（源字段 → 目标字段）</div>
        <PushFieldMapper
          ref="fieldMapper"
          :mappings="form.field_mappings"
          :mapping-component="form.mapping_component"
          :source-columns="sourceColumns"
          :source-asset="isMultiSource ? sourceRef.source_id : props.sourceTable"
          @update:mappings="form.field_mappings = $event"
        />
      </template>
    </el-form>

    <template #footer>
      <div class="dialog-actions">
        <PermissionButton v-if="currentTarget" :menu="props.permissionMenu" op="E" @click="downloadDocumentation">下载对接文档</PermissionButton>
        <UiButton :disabled="saving" @click="visible = false">取消</UiButton>
        <UiButton variant="primary" :loading="saving" @click="confirm">保存</UiButton>
      </div>
    </template>
  </UiDialogShell>
</template>

<style scoped>
:global(.push-target-dialog-message) { z-index: var(--ui-dialog-popper-z-index) !important; }
.dialog-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: var(--spacing-2); }
.section-title {
  font-size: var(--font-size-xs); font-weight: var(--font-weight-semibold); color: var(--color-text-secondary);
  text-transform: uppercase;
  margin: var(--spacing-4) 0 var(--spacing-3); padding-bottom: var(--spacing-2);
  border-bottom: var(--ui-control-border-width) solid var(--color-border-light);
}
.password-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--spacing-2);
  width: 100%;
}
.password-hint {
  margin-top: var(--spacing-1);
  color: var(--color-text-placeholder);
  font-size: var(--font-size-xs);
  line-height: 1.5;
}
.secret-actions {
  display: flex;
  align-items: center;
  gap: var(--spacing-2);
  min-width: 0;
}
.secret-value {
  min-width: 0;
  max-width: 60%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
