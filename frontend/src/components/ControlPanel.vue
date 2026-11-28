<template>
  <div class="control-panel">
    <div class="control-row">
      <div class="control-item">
        <span class="label">标的</span>
        <div class="target-select">
          <el-select v-model="code" style="width: 250px" @change="onTargetChange">
            <el-option
              v-for="t in selectableTargets"
              :key="t.code"
              :label="`${t.name} (${t.code})`"
              :value="t.code"
            />
          </el-select>
          <el-tag
            size="small"
            :type="currentTarget?.type === 'stock' ? 'warning' : 'success'"
            effect="plain"
          >
            {{ currentTarget?.type === 'stock' ? '股票' : 'ETF' }}
          </el-tag>
        </div>
      </div>

      <div class="control-item">
        <span class="label">策略</span>
        <el-select v-model="strategyName" style="width: 220px" @change="onStrategyChange">
          <el-option v-for="s in strategies" :key="s.name" :label="s.label" :value="s.name" />
        </el-select>
      </div>

      <template v-for="p in schema" :key="p.key">
        <div class="control-item">
          <span class="label">{{ p.label }}</span>
          <el-input-number
            v-model="params[p.key]"
            :min="p.min"
            :max="p.max"
            :step="p.step"
            :precision="p.precision"
            :controls="false"
            style="width: 96px"
            @change="markDirty"
          />
        </div>
      </template>

      <el-button type="primary" :loading="loading || status.running" @click="run">
        {{ loading || status.running ? '计算中…' : '重新计算' }}
      </el-button>
    </div>

    <div class="control-meta">
      <el-tag v-if="dirty" type="warning" effect="plain">参数已修改，点击「重新计算」生效</el-tag>
      <el-tag v-else-if="status.ready && resultMatches" type="success" effect="plain">当前结果匹配</el-tag>
      <el-tag v-else-if="status.ready" type="warning" effect="plain">配置已变化，需重新计算</el-tag>
      <el-tag v-else-if="status.running" type="info" effect="plain">正在计算…</el-tag>
      <el-tag v-else type="danger" effect="plain">后端未就绪</el-tag>
      <el-tag type="info" effect="plain">初始资金 ¥{{ capital.toLocaleString() }}</el-tag>
      <el-tag v-if="!hasFavorites" type="info" effect="plain">尚未标记自选，当前显示全部标的（可在「标的配置」标记）</el-tag>
      <span v-if="currentStrategy" class="strategy-hint">
        {{ currentStrategy.label }}：{{ currentStrategy.desc }}
      </span>
      <span v-if="status.lastRun" class="last-run">上次运行：{{ formatTime(status.lastRun) }}</span>
      <span v-if="resultMatches && dataMeta" class="last-run">
        行情：{{ dataMeta.source }} / {{ dataMeta.adjustment }}，截至 {{ dataMeta.date }}，抓取于 {{ dataMeta.fetchedAt || '未知' }}
      </span>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, computed, watch, onMounted } from 'vue'

const props = defineProps({
  status: { type: Object, required: true },
  loading: { type: Boolean, default: false },
  config: { type: Object, required: true },
  resultMatches: { type: Boolean, default: false },
  resultIdentity: { type: Object, default: null },
  dataMeta: { type: Object, default: null },
})
const emit = defineEmits(['rerun', 'selection-change'])

const targets = computed(() => props.config.targets || [])
const strategies = computed(() => props.config.strategies || [])
const defaultTarget = computed(() => props.config.default_target || '')
const defaultStrategy = computed(() => props.config.default_strategy || 'dual_ma')

// 自选过滤：仅展示标记为「自选」的标的；尚未标记任何自选时退回显示全部
const favoriteTargets = computed(() => targets.value.filter((t) => t.favorite))
const hasFavorites = computed(() => favoriteTargets.value.length > 0)
const selectableTargets = computed(() => (hasFavorites.value ? favoriteTargets.value : targets.value))

const code = ref(selectableTargets.value[0]?.code || '')
const strategyName = ref(defaultStrategy.value)
const params = reactive({})
const dirty = ref(false)

const currentTarget = computed(() => targets.value.find((t) => t.code === code.value))
const capital = computed(() => Number(currentTarget.value?.initial_capital ?? props.config.backtest?.initial_capital ?? 40000))
const currentStrategy = computed(() => strategies.value.find((s) => s.name === strategyName.value))
const schema = computed(() => currentStrategy.value?.param_schema || [])

function findStrategy(name) {
  return strategies.value.find((s) => s.name === name)
}

/** 载入某策略的默认参数，并叠加标的级 params 覆盖。 */
function applyStrategy(name, target) {
  const s = findStrategy(name)
  Object.keys(params).forEach((k) => delete params[k])
  const merged = { ...(s?.default_params || {}) }
  const allowed = new Set(Object.keys(merged))
  if (target?.strategy === name && target?.params) {
    for (const [key, value] of Object.entries(target.params)) if (allowed.has(key)) merged[key] = value
  }
  Object.assign(params, merged)
}

function initFromTarget(codeStr) {
  const t = targets.value.find((x) => x.code === codeStr)
  const sName = t?.strategy || defaultStrategy.value
  strategyName.value = sName
  applyStrategy(sName, t)
}

function onTargetChange(c) {
  code.value = c
  initFromTarget(c)
  dirty.value = true
  emitSelection()
}

function onStrategyChange(name) {
  strategyName.value = name
  applyStrategy(name, null) // 切策略时用该策略默认参数（不含标的具体覆盖）
  dirty.value = true
  emitSelection()
}

function markDirty() {
  dirty.value = true
  emitSelection()
}

function emitSelection() {
  emit('selection-change', {
    code: code.value,
    strategy: strategyName.value,
    params: { ...params },
    initial_capital: capital.value,
  })
}

function formatTime(iso) {
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

function run() {
  emit('rerun', {
    code: code.value,
    strategy: strategyName.value,
    params: { ...params },
  })
  dirty.value = false
  emitSelection()
}

// 首次初始化（config 已由父组件在挂载前加载完成）
initFromTarget(code.value)
onMounted(emitSelection)

// 自选集合变化后，若当前选中标的已不在可选列表，自动切换到第一个可选标的
watch(selectableTargets, (list) => {
  if (!list.length) return
  if (!list.some((t) => t.code === code.value)) {
    code.value = list[0].code
    initFromTarget(list[0].code)
  }
})

watch(() => props.config.targets, () => {
  initFromTarget(code.value)
  emitSelection()
}, { deep: true })

watch(() => props.resultIdentity, (identity) => {
  if (!identity || identity.code !== code.value || dirty.value) return
  strategyName.value = identity.strategy
  Object.keys(params).forEach((key) => delete params[key])
  Object.assign(params, identity.params || {})
  emitSelection()
}, { deep: true })
</script>
