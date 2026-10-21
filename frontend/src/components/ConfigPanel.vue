<template>
  <div class="config-panel">
    <div class="config-toolbar">
      <el-input
        v-model="keyword"
        placeholder="按名称或代码搜索"
        clearable
        :prefix-icon="Search"
        style="width: 260px"
      />
      <el-checkbox v-model="onlyFavorite">只看自选</el-checkbox>
      <el-button type="primary" @click="openAdd">添加标的</el-button>
      <el-button type="success" :disabled="!dirty" @click="save">保存更改</el-button>
      <el-button @click="resetDefaults">恢复默认</el-button>
      <el-tag v-if="dirty" type="warning" effect="plain">有未保存的更改</el-tag>
      <span class="config-count">共 {{ targets.length }} 个标的</span>
    </div>

    <el-table :data="filtered" border>
      <el-table-column label="自选" width="70" align="center">
        <template #default="{ row }">
          <el-icon class="fav-star" :class="{ on: row.favorite }" @click="toggleFavorite(row)">
            <StarFilled v-if="row.favorite" />
            <Star v-else />
          </el-icon>
        </template>
      </el-table-column>
      <el-table-column prop="code" label="代码" width="110" sortable />
      <el-table-column prop="name" label="名称" min-width="140" />
      <el-table-column label="类型" width="80" align="center">
        <template #default="{ row }">
          <el-tag size="small" :type="row.type === 'stock' ? 'warning' : 'success'" effect="plain">
            {{ row.type === 'stock' ? '股票' : 'ETF' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="策略" width="150">
        <template #default="{ row }">{{ strategyLabel(row.strategy) }}</template>
      </el-table-column>
      <el-table-column label="持仓依据" width="110">
        <template #default="{ row }">{{ row.position_mode === 'actual' ? '实际持仓' : '策略模拟' }}</template>
      </el-table-column>
      <el-table-column label="参数" min-width="220">
        <template #default="{ row }">
          <span class="param-summary">{{ paramsSummary(row) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="初始资金" width="110" align="right">
        <template #default="{ row }">
          {{ (row.initial_capital ?? backtest.initial_capital ?? 40000).toLocaleString() }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="140" fixed="right" align="center">
        <template #default="{ row }">
          <el-button size="small" @click="openEdit(row)">编辑</el-button>
          <el-button size="small" type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-empty v-if="!filtered.length" description="无匹配标的" />

    <!-- 添加 / 编辑对话框 -->
    <el-dialog
      v-model="dialogVisible"
      :title="editing ? '编辑标的' : '添加标的'"
      width="560px"
      :close-on-click-modal="false"
    >
      <el-form label-width="92px">
        <el-form-item label="代码" required>
          <div style="display: flex; gap: 8px; width: 100%">
            <el-input
              v-model="form.code"
              placeholder="如 600519 / 510880"
              :disabled="!!editing"
              @input="onCodeInput"
              @blur="onCodeBlur"
              @keyup.enter="onCodeBlur"
            />
            <el-button
              v-if="!editing"
              type="primary"
              :loading="searching"
              :disabled="!form.code.trim()"
              @click="searchCode"
            >搜索</el-button>
          </div>
        </el-form-item>

        <template v-if="codeResolved">
          <el-form-item label="名称" required>
            <el-input v-model="form.name" placeholder="如 贵州茅台" />
          </el-form-item>
          <el-form-item label="类型">
            <el-radio-group v-model="form.type">
              <el-radio-button value="etf">ETF</el-radio-button>
              <el-radio-button value="stock">股票</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="策略">
            <el-select v-model="form.strategy" style="width: 100%" @change="onFormStrategyChange">
              <el-option v-for="s in strategies" :key="s.name" :label="s.label" :value="s.name" />
            </el-select>
            <div class="form-hint">{{ currentFormStrategyDesc }}</div>
          </el-form-item>
          <el-form-item label="持仓依据">
            <el-radio-group v-model="form.position_mode">
              <el-radio-button value="strategy">策略模拟</el-radio-button>
              <el-radio-button value="actual">实际持仓</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <template v-if="form.position_mode === 'actual'">
            <el-form-item label="持有数量">
              <el-input-number v-model="form.position_shares" :min="0" :step="100" :precision="0" :controls="false" style="width: 100%" />
            </el-form-item>
            <el-form-item label="持仓均价">
              <el-input-number v-model="form.position_cost" :min="0" :step="0.01" :precision="3" :controls="false" style="width: 100%" />
            </el-form-item>
          </template>
          <el-form-item v-for="p in formSchema" :key="p.key" :label="p.label">
            <el-input-number
              v-model="form.params[p.key]"
              :min="p.min"
              :max="p.max"
              :step="p.step"
              :precision="p.precision"
              :controls="false"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="初始资金">
            <el-input-number
              v-model="form.initial_capital"
              :min="10000"
              :step="10000"
              :precision="0"
              :controls="false"
              style="width: 100%"
            />
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!editing && !codeResolved" @click="confirmDialog">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { reactive, ref, computed } from 'vue'
import { Search, Star, StarFilled } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { saveTargets, lookupCode } from '../api/dataApi'

const props = defineProps({ config: { type: Object, required: true } })
const emit = defineEmits(['saved'])

const strategies = computed(() => props.config.strategies || [])
const backtest = computed(() => props.config.backtest || {})

// 本地可编辑副本（深拷贝，避免直接改动 props）
const targets = ref(JSON.parse(JSON.stringify(props.config.targets || [])))
const keyword = ref('')
const onlyFavorite = ref(false)
const dirty = ref(false)

const dialogVisible = ref(false)
const editing = ref(null)
const codeResolved = ref(false)
const searching = ref(false)
const form = reactive({
  code: '', name: '', type: 'stock', strategy: 'dual_ma',
  params: {}, initial_capital: 40000, position_mode: 'strategy', position_shares: 0, position_cost: 0,
})

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  let list = onlyFavorite.value ? targets.value.filter((t) => t.favorite) : targets.value
  if (kw) {
    list = list.filter(
      (t) => (t.code || '').toLowerCase().includes(kw) || (t.name || '').toLowerCase().includes(kw),
    )
  }
  return list
})

const formSchema = computed(() => findStrategy(form.strategy)?.param_schema || [])
const currentFormStrategyDesc = computed(() => findStrategy(form.strategy)?.desc || '')

function findStrategy(name) {
  return strategies.value.find((s) => s.name === name)
}

function strategyLabel(name) {
  return findStrategy(name)?.label || name
}

function paramsSummary(row) {
  const s = findStrategy(row.strategy)
  if (!s) return '-'
  const p = row.params || s.default_params || {}
  return (s.param_schema || []).map((x) => `${x.label} ${p[x.key] ?? '-'}`).join('　')
}

function setFormParams(strategy, extra) {
  const s = findStrategy(strategy)
  Object.keys(form.params).forEach((k) => delete form.params[k])
  Object.assign(form.params, s?.default_params || {}, extra || {})
}

function openAdd() {
  editing.value = null
  form.code = ''
  form.name = ''
  form.type = 'stock'
  form.strategy = strategies.value[0]?.name || 'dual_ma'
  form.initial_capital = backtest.value.initial_capital ?? 40000
  form.position_mode = 'strategy'
  form.position_shares = 0
  form.position_cost = 0
  setFormParams(form.strategy)
  codeResolved.value = false
  searching.value = false
  dialogVisible.value = true
}

function openEdit(row) {
  editing.value = row
  form.code = row.code
  form.name = row.name
  form.type = row.type || 'stock'
  form.strategy = row.strategy || 'dual_ma'
  form.initial_capital = row.initial_capital ?? backtest.value.initial_capital ?? 40000
  form.position_mode = row.position_mode === 'actual' ? 'actual' : 'strategy'
  form.position_shares = Number(row.position_shares ?? 0)
  form.position_cost = Number(row.position_cost ?? 0)
  setFormParams(form.strategy, row.params)
  codeResolved.value = true
  searching.value = false
  dialogVisible.value = true
}

async function searchCode() {
  if (editing.value) return
  const code = form.code.trim()
  if (!code) return
  if (!/^\d{6}$/.test(code)) {
    ElMessage.warning('请输入 6 位数字代码')
    return
  }
  // 已在列表中：直接提示，不发请求
  if (targets.value.some((t) => t.code === code)) {
    codeResolved.value = false
    form.name = ''
    ElMessage.warning(`代码 ${code} 已在列表中，请勿重复添加`)
    return
  }
  searching.value = true
  try {
    const data = await lookupCode(code)
    if (!data || !data.name) {
      throw new Error('未找到对应证券')
    }
    form.name = data.name
    if (data.type === 'etf' || data.type === 'stock') form.type = data.type
    codeResolved.value = true
    ElMessage.success(`已找到：${data.name}`)
  } catch (err) {
    form.name = ''
    codeResolved.value = false
    ElMessage.warning(err?.response?.data?.error || err?.message || '未找到对应证券')
  } finally {
    searching.value = false
  }
}

function onCodeInput() {
  if (editing.value) return
  codeResolved.value = false
  form.name = ''
}

function onCodeBlur() {
  if (editing.value) return
  if (form.code.trim() && !codeResolved.value) searchCode()
}

function onFormStrategyChange(name) {
  setFormParams(name)
}

function confirmDialog() {
  if (!form.code.trim() || !form.name.trim()) {
    ElMessage.warning('请填写代码和名称')
    return
  }
  const entry = {
    code: form.code.trim(),
    name: form.name.trim(),
    type: form.type,
    strategy: form.strategy,
    params: { ...form.params },
    initial_capital: form.initial_capital,
    position_mode: form.position_mode,
    position_shares: Number(form.position_shares || 0),
    position_cost: Number(form.position_cost || 0),
    favorite: editing.value ? !!editing.value.favorite : false,
  }
  if (editing.value) {
    const idx = targets.value.indexOf(editing.value)
    if (idx >= 0) targets.value[idx] = entry
  } else {
    if (targets.value.some((t) => t.code === entry.code)) {
      ElMessage.warning(`代码 ${entry.code} 已存在`)
      return
    }
    targets.value.push(entry)
  }
  dirty.value = true
  dialogVisible.value = false
}

function toggleFavorite(row) {
  row.favorite = !row.favorite
  dirty.value = true
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(`确定删除「${row.name} (${row.code})」？`, '提示', { type: 'warning' })
  } catch {
    return
  }
  targets.value.splice(targets.value.indexOf(row), 1)
  dirty.value = true
}

async function save() {
  try {
    await saveTargets(JSON.parse(JSON.stringify(targets.value)))
    dirty.value = false
    ElMessage.success('已保存')
    emit('saved')
  } catch (err) {
    ElMessage.error('保存失败：' + (err?.response?.data?.error || err.message || String(err)))
  }
}

async function resetDefaults() {
  try {
    await ElMessageBox.confirm('将恢复为内置默认标列表，未保存的更改会丢失。', '提示', { type: 'warning' })
  } catch {
    return
  }
  targets.value = JSON.parse(JSON.stringify(props.config.default_targets || []))
  dirty.value = true
}
</script>
