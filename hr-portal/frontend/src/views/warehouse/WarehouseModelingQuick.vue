<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import { datasetsApi, type DatasetItem } from '@/api/datasets'
import { createModel, getModel, modelRejection, publishModel, saveOutputFields, previewModel, type ModelCreatePayload, type PreviewResult, type OutputFieldPayload } from '@/api/warehouse'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import WarehouseModelReadinessPanel from '@/components/warehouse/WarehouseModelReadinessPanel.vue'
import { useUserStore } from '@/stores/user'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const step = ref(1)
const modelId = ref<number | null>(null)
const modelVersion = ref<number | null>(null)
const hasModel = computed(() => modelId.value !== null)
const singleTable = ref(false)
const loading = ref(false)
const loadError = ref('')
const publishing = ref(false)
const readinessRef = ref<InstanceType<typeof WarehouseModelReadinessPanel> | null>(null)
const rejection = ref<ReturnType<typeof modelRejection> | null>(null)

// Step 1 — 基础信息
const form1 = ref({ name: '', main_table: '', main_alias: '', join_table: '', join_alias: '', warehouse_layer: 'DWD', subject_area: '' })
const datasetOptions = ref<DatasetItem[]>([])
const modelStatus = ref('')
const tablesLoading = ref(false)
async function loadTables() {
  tablesLoading.value = true
  try {
    datasetOptions.value = (await datasetsApi.list()).filter(ds => ds.is_active && ds.warehouse_layer === 'DWD'
      && ds.tables.length === 1 && ds.tables[0].alias === 'current' && !ds.relations.length)
  } catch (e) { loadError.value = modelRejection(e, '加载建模来源失败').message }
  finally { tablesLoading.value = false }
}
function canNext1() { return form1.value.name && form1.value.main_table && form1.value.join_table }

// 可用别名列表
const aliases = computed(() => [
  form1.value.main_alias || form1.value.main_table,
  form1.value.join_alias || form1.value.join_table,
].filter(Boolean))

// Step 2 — 关联条件
const form2 = ref({ join_type: 'left', left_key: '', right_key: '', cardinality: '1:N' })
const keyPairs = ref<{ left: string; right: string }[]>([])
function addKeyPair() { if (!form2.value.left_key || !form2.value.right_key) return; keyPairs.value.push({ left: form2.value.left_key, right: form2.value.right_key }); form2.value.left_key = ''; form2.value.right_key = '' }
function removeKey(i: number) { keyPairs.value.splice(i, 1) }
function canNext2() { return keyPairs.value.length > 0 }

// Step 3 — 输出字段 + 预览
const outputFields = ref<OutputFieldPayload[]>([])
const previewData = ref<PreviewResult | null>(null)
const previewLoading = ref(false)
const saving = ref(false)

function addOutputField() {
  outputFields.value.push({
    source_alias: aliases.value[0] || '',
    source_column: '', output_code: '', output_label: '',
    data_type: 'string', agg_role: 'dimension',
    is_sensitive: false,
    display_order: outputFields.value.length,
  })
}
function removeOutputField(i: number) { outputFields.value.splice(i, 1) }

function buildPayload(): ModelCreatePayload {
  const mainAlias = form1.value.main_alias || form1.value.main_table
  const joinAlias = form1.value.join_alias || form1.value.join_table
  return {
    name: form1.value.name, warehouse_layer: form1.value.warehouse_layer, subject_area: form1.value.subject_area || undefined,
    tables: [
      { table_name: form1.value.main_table, alias: mainAlias },
      { table_name: form1.value.join_table, alias: joinAlias },
    ],
    relations: [{ left_alias: mainAlias, right_alias: joinAlias, join_type: form2.value.join_type, left_keys: keyPairs.value.map(k => k.left), right_keys: keyPairs.value.map(k => k.right), cardinality: form2.value.cardinality }],
  }
}

const savedOutputs = ref('[]')
const dirty = computed(() => !hasModel.value || JSON.stringify(outputFields.value) !== savedOutputs.value)
const busy = computed(() => saving.value || publishing.value || previewLoading.value)
const canEdit = computed(() => !singleTable.value && userStore.hasOp('warehouse.assets', hasModel.value ? 'U' : 'C'))
let loadRequest = 0

async function openModel(id: number) {
  const request = ++loadRequest
  loading.value = true
  loadError.value = ''
  rejection.value = null
  previewData.value = null
  modelVersion.value = null
  try {
    const model = await getModel(id)
    if (request !== loadRequest) return
    const [relation] = model.relations
    singleTable.value = model.tables.length === 1 && !relation
    const main = singleTable.value ? model.tables[0] : model.tables.find(t => t.alias === relation?.left_alias)
    const join = model.tables.find(t => t.alias === relation?.right_alias)
    if (!main || (!singleTable.value && (model.tables.length !== 2 || model.relations.length !== 1 || !join || main === join))) {
      loadError.value = '此模型的表或关联不适用于快捷建模，请返回列表使用可视建模。'
      return
    }
    modelId.value = id
    modelVersion.value = model.version
    modelStatus.value = model.status
    form1.value = { name: model.name, main_table: main.table_name, main_alias: main.alias, join_table: join?.table_name || '', join_alias: join?.alias || '', warehouse_layer: model.warehouse_layer, subject_area: model.subject_area || '' }
    if (relation) Object.assign(form2.value, { join_type: relation.join_type, cardinality: relation.cardinality })
    keyPairs.value = relation?.keys || []
    outputFields.value = model.output_fields.map(({ id, dataset_id, ...field }) => field)
    savedOutputs.value = JSON.stringify(outputFields.value)
    step.value = 3
  } catch (e) {
    if (request === loadRequest) loadError.value = modelRejection(e, '模型加载失败，请重新打开').message
  } finally { if (request === loadRequest) loading.value = false }
}

watch(() => route.params.id || route.query?.id, id => {
  if (!id) { loadTables(); return }
  if (Number(id) !== modelId.value) void openModel(Number(id))
}, { immediate: true })

watch([step, dirty], () => {
  previewData.value = null
  rejection.value = null
}, { flush: 'sync' })

const fieldsRef = ref<HTMLElement | null>(null)
function navigate(target: 'model' | 'fields') {
  if (singleTable.value) router.push(`/warehouse/modeling/visual/${modelId.value}`)
  else if (target === 'fields') fieldsRef.value?.scrollIntoView()
  else step.value = 2
}

async function doPreview() {
  if (!modelId.value || busy.value || dirty.value) return
  const request = loadRequest
  previewLoading.value = true
  previewData.value = null
  rejection.value = null
  try {
    const data = await previewModel(modelId.value)
    if (request !== loadRequest) return
    if (data.error) { rejection.value = { message: data.error, issues: [] }; return }
    if (canEdit.value && !outputFields.value.length) {
      outputFields.value = data.columns.map((c, i) => ({
        source_alias: aliases.value[0] || '', source_column: c, output_code: c, output_label: c,
        data_type: 'string', agg_role: 'dimension', is_sensitive: false, display_order: i,
      }))
    }
    previewData.value = data
  } catch (e) {
    if (request === loadRequest) rejection.value = modelRejection(e, '预览失败，请检查当前数据权限')
  } finally { previewLoading.value = false }
}

async function saveDraft() {
  if (!canEdit.value || busy.value || !dirty.value) return
  if (outputFields.value.some(f => !aliases.value.includes(f.source_alias) || !f.source_column.trim() || !f.output_code.trim() || !f.output_label.trim())) {
    ElMessage.warning('请补齐输出字段并核对来源表别名')
    return
  }
  saving.value = true
  rejection.value = null
  try {
    if (!modelId.value) {
      const created = await createModel(buildPayload())
      modelId.value = created.id
      modelVersion.value = created.version
      router.replace(`/warehouse/modeling/quick/${created.id}`)
    }
    if (dirty.value) {
      await saveOutputFields(modelId.value, outputFields.value)
      await openModel(modelId.value)
      if (loadError.value) return
    }
    ElMessage.success('草稿已保存')
  } catch (e) { rejection.value = modelRejection(e, '保存失败') }
  finally { saving.value = false }
}

async function doPublish() {
  if (!modelId.value || !modelVersion.value || busy.value || dirty.value || !userStore.hasOp('warehouse.assets', 'U')) return
  publishing.value = true
  rejection.value = null
  previewData.value = null
  try {
    await publishModel(modelId.value, modelVersion.value)
    ElMessage.success('模型已发布')
    goModelList()
  } catch (e) {
    rejection.value = modelRejection(e, '发布失败，请重新检查当前模型')
    await readinessRef.value?.refresh()
  } finally { publishing.value = false }
}

function goModelList() { router.push('/warehouse/modeling') }
</script>

<template>
  <div style="padding: 24px; max-width: 900px; margin: 0 auto">
    <div style="margin-bottom: 20px; display: flex; align-items: center; gap: 12px">
      <el-button text :icon="ArrowLeft" @click="goModelList">返回</el-button>
      <h2 style="margin: 0; font-size: 20px">快速关联建模</h2>
      <el-tag v-if="hasModel && !loading && !loadError" size="small" type="info">{{ form1.name }} · v{{ modelVersion }} · {{ modelStatus === 'published' ? '已发布' : '未发布' }} · {{ singleTable ? '单表模型，配置只读' : '表和关系已锁定' }}</el-tag>
    </div>
    <el-alert v-if="loadError" :title="loadError" type="error" :closable="false" />
    <template v-else-if="!loading">

    <el-steps v-if="!singleTable" :active="step" finish-status="success" align-center style="margin-bottom: var(--spacing-6)">
      <el-step title="基础信息" /><el-step title="关联配置" /><el-step title="输出字段 & 预览" />
    </el-steps>

    <!-- Step 1 — 已有模型后锁定 -->
    <el-card v-show="step===1">
      <el-alert v-if="hasModel" type="info" title="V1: 模型已创建，表/关系不可修改。如需调整请新建模型" show-icon :closable="false" style="margin-bottom: 12px" />
      <el-form label-width="100px" size="small">
        <el-form-item label="模型名称" required><el-input v-model="form1.name" placeholder="如：员工薪资汇总" maxlength="64" :disabled="hasModel" /></el-form-item>
        <el-form-item label="主表" required>
          <el-select v-model="form1.main_table" filterable placeholder="选择 DWD 数据集" style="width: 100%" :loading="tablesLoading" :disabled="hasModel">
            <el-option v-for="ds in datasetOptions" :key="ds.name" :label="`${ds.label || ds.name} (${ds.name})`" :value="ds.tables[0].table_name" />
          </el-select>
        </el-form-item>
        <el-form-item label="主表别名"><el-input v-model="form1.main_alias" placeholder="默认同表名" :disabled="hasModel" /></el-form-item>
        <el-form-item label="关联表" required>
          <el-select v-model="form1.join_table" filterable placeholder="选择 DWD 数据集" style="width: 100%" :loading="tablesLoading" :disabled="hasModel">
            <el-option v-for="ds in datasetOptions" :key="ds.name" :label="`${ds.label || ds.name} (${ds.name})`" :value="ds.tables[0].table_name" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联表别名"><el-input v-model="form1.join_alias" placeholder="默认同表名" :disabled="hasModel" /></el-form-item>
        <el-form-item label="分层">
          <el-select v-model="form1.warehouse_layer" :disabled="hasModel">
            <el-option label="ODS 原始数据" value="ODS" /><el-option label="DWD 明细数据" value="DWD" /><el-option label="DWS 汇总数据" value="DWS" /><el-option label="ADS 应用数据" value="ADS" />
          </el-select>
        </el-form-item>
        <el-form-item label="主题域"><el-input v-model="form1.subject_area" placeholder="如：薪酬" :disabled="hasModel" /></el-form-item>
      </el-form>
      <div style="text-align: right; margin-top: 16px">
        <el-button type="primary" :icon="ArrowRight" :disabled="!canNext1()" @click="step=2">下一步</el-button>
      </div>
    </el-card>

    <!-- Step 2 — 已有模型后锁定 -->
    <el-card v-show="step===2">
      <el-alert v-if="hasModel" type="info" title="V1: 模型已创建，关联关系不可修改" show-icon :closable="false" style="margin-bottom: 12px" />
      <el-form label-width="100px" size="small">
        <el-form-item label="关联类型"><el-select v-model="form2.join_type" style="width: 160px" :disabled="hasModel"><el-option label="LEFT JOIN" value="left" /><el-option label="INNER JOIN" value="inner" /><el-option label="RIGHT JOIN" value="right" /></el-select></el-form-item>
        <el-form-item label="基数"><el-select v-model="form2.cardinality" style="width: 160px" :disabled="hasModel"><el-option label="1:1" value="1:1" /><el-option label="1:N" value="1:N" /><el-option label="N:1" value="N:1" /><el-option label="N:M" value="N:M" /></el-select></el-form-item>
        <el-divider>关联字段</el-divider>
        <el-form-item label="左表字段"><el-input v-model="form2.left_key" placeholder="主表字段编码" @keyup.enter="addKeyPair" :disabled="hasModel" /></el-form-item>
        <el-form-item label="右表字段"><el-input v-model="form2.right_key" placeholder="关联表字段编码" @keyup.enter="addKeyPair" :disabled="hasModel" /></el-form-item>
        <el-form-item><el-button size="small" @click="addKeyPair" :disabled="hasModel">添加关联字段对</el-button></el-form-item>
      </el-form>
      <div v-if="keyPairs.length" style="margin-top: 8px">
        <el-tag v-for="(p,i) in keyPairs" :key="i" :closable="!hasModel" size="small" style="margin: 4px" @close="!hasModel && removeKey(i)">{{ p.left }} = {{ p.right }}</el-tag>
      </div>
      <div style="text-align: right; margin-top: 16px">
        <el-button :icon="ArrowLeft" @click="step=1">上一步</el-button>
        <el-button type="primary" :icon="ArrowRight" :disabled="!canNext2()" @click="step=3">下一步</el-button>
      </div>
    </el-card>

    <!-- Step 3: 输出字段 + 预览 -->
    <el-card v-show="step===3">
      <div style="margin-bottom: 12px; display: flex; gap: 8px">
        <PermissionButton v-if="!singleTable" menu="warehouse.assets" :op="hasModel ? 'U' : 'C'" :loading="saving" :disabled="busy || !dirty" @click="saveDraft">保存草稿</PermissionButton>
        <PermissionButton menu="warehouse.assets" op="V" :loading="previewLoading" :disabled="busy || dirty" @click="doPreview">预览数据</PermissionButton>
        <PermissionButton menu="warehouse.assets" op="U" type="primary" :loading="publishing" :disabled="busy || dirty || !modelVersion" @click="doPublish">发布模型</PermissionButton>
      </div>
      <el-alert v-if="dirty" title="请先保存草稿再检查或发布。预览按当前数据权限执行，可跳过。" type="info" :closable="false" />
      <el-alert v-if="rejection" :title="rejection.message" type="error" show-icon :closable="false" />
      <ul v-if="rejection?.issues.length" aria-label="发布检查问题"><li v-for="(issue, index) in rejection.issues" :key="`${issue.code}-${index}`"><strong v-if="issue.target_code">{{ issue.target_code }}：</strong>{{ issue.message }}</li></ul>

      <!-- 输出字段编辑 -->
      <div ref="fieldsRef" :inert="!canEdit || busy" style="margin-bottom: var(--spacing-3)">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px">
          <span style="font-weight: 600; font-size: 13px">输出字段配置</span>
          <UiButton v-if="canEdit" size="small" @click="addOutputField">添加字段</UiButton>
        </div>
        <el-table v-if="outputFields.length" :data="outputFields" border size="small" max-height="240">
          <el-table-column label="来源表别名" width="110">
            <template #default="{ row, $index }">
              <el-select v-model="outputFields[$index].source_alias" size="small" style="width: 100%">
                <el-option v-for="a in aliases" :key="a" :label="a" :value="a" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="来源字段" min-width="110">
            <template #default="{ row, $index }">
              <el-input v-model="outputFields[$index].source_column" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="输出编码" min-width="100">
            <template #default="{ row, $index }">
              <el-input v-model="outputFields[$index].output_code" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="输出名称" min-width="100">
            <template #default="{ row, $index }">
              <el-input v-model="outputFields[$index].output_label" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="描述" min-width="80">
            <template #default="{ row, $index }">
              <el-input v-model="outputFields[$index].description" size="small" placeholder="可选" />
            </template>
          </el-table-column>
          <el-table-column v-if="canEdit" label="操作" width="50">
            <template #default="{ row, $index }">
              <UiButton v-if="canEdit" variant="text" size="small" aria-label="删除字段" @click="removeOutputField($index)">×</UiButton>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else :description="canEdit ? '点击「添加字段」手动配置输出' : '暂无输出字段'" :image-size="60" />
      </div>

      <!-- 预览结果 -->
      <el-table v-if="previewData" :data="previewData.items" border size="small" max-height="240" style="margin-bottom: 12px">
        <el-table-column v-for="c in previewData.columns" :key="c" :prop="c" :label="c" min-width="100" show-overflow-tooltip />
      </el-table>
      <el-descriptions v-if="previewData?.summary" :column="3" size="small" border style="margin-top: 12px">
        <el-descriptions-item label="总数">{{ previewData.summary.main_count ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="返回行数">{{ previewData.summary.result_count ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="未匹配">{{ previewData.summary.unmatched_count ?? '—' }}</el-descriptions-item>
      </el-descriptions>
      <template v-if="modelId && modelVersion && !dirty && !saving">
        <h3>建模校验</h3>
        <WarehouseModelReadinessPanel ref="readinessRef" :model-id="modelId" :model-version="modelVersion" :model-name="form1.name" @navigate="navigate" @ready="ready => { if (ready === null) previewData = null }" />
      </template>
      <div v-if="!singleTable" style="text-align: right; margin-top: var(--spacing-4)">
        <UiButton :disabled="busy" @click="step=2">上一步</UiButton>
      </div>
    </el-card>
    </template>
  </div>
</template>
