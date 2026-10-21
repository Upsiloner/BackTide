<template>
  <div class="portfolio-panel">
    <div class="scan-toolbar">
      <div class="scan-meta">
        <span class="scan-time">自选组合回测</span>
        <el-tag v-if="result?.data_date" type="info" effect="plain" size="small">数据截至 {{ result.data_date }}</el-tag>
        <el-tag v-if="result?.generated_at" type="info" effect="plain" size="small">生成于 {{ formatTime(result.generated_at) }}</el-tag>
      </div>
      <el-button type="primary" :loading="loading" @click="calculate">运行组合回测</el-button>
    </div>
    <el-alert
      class="error-alert"
      type="info"
      :closable="false"
      title="模型：共享现金、每只自选标的等额预算；同日先卖后买，同日买入按配置顺序撮合；不再平衡。基准为等权价格收益，未计费用。涨跌停排队和盘中回撤未模拟。"
    />
    <p v-if="result?.execution" class="stats-note">
      当前撮合假设：佣金 {{ (result.execution.commission_rate * 10000).toFixed(2) }}‱，最低 {{ result.execution.minimum_commission }} 元，
      滑点 {{ (result.execution.slippage * 100).toFixed(2) }}%，单标的预算上限 {{ (result.execution.max_position * 100).toFixed(0) }}%。
    </p>
    <el-alert v-if="error" class="error-alert" type="error" :closable="false" :title="error" />
    <el-alert
      v-if="result && !matchesConfig"
      class="error-alert"
      type="warning"
      :closable="false"
      title="当前组合结果对应的自选标的、策略或参数已变化，请重新运行组合回测。"
    />
    <el-alert
      v-if="result && hasStaleData"
      class="error-alert"
      type="warning"
      :closable="false"
      title="至少一个标的行情落后于最新已收盘交易日；组合回测使用了缓存数据，请检查下方数据日期。"
    />
    <template v-if="result && matchesConfig">
      <div class="stat-grid portfolio-stats">
        <div v-for="card in cards" :key="card.label" class="stat-card">
          <div class="stat-value" :class="card.color">{{ card.value }}</div>
          <div class="stat-label">{{ card.label }}</div>
        </div>
      </div>
      <div class="portfolio-data-quality">
        <el-tag v-for="(item, code) in result.data_quality" :key="code" effect="plain" size="small">
          {{ code }}：{{ item.source }} / {{ item.adjustment }} / {{ item.date }}{{ item.stale ? '（过期）' : '' }} / 抓取 {{ item.fetched_at || '未知' }}
        </el-tag>
      </div>
      <div ref="chartRef" class="chart portfolio-chart"></div>
      <div class="panel">
        <h3 class="panel-title">标的收益贡献</h3>
        <el-table :data="result.stats?.contributions || []" border>
          <el-table-column prop="code" label="代码" width="100" />
          <el-table-column prop="name" label="名称" min-width="140" />
          <el-table-column prop="realized_profit" label="已实现盈亏" width="130" />
          <el-table-column prop="unrealized_profit" label="未实现盈亏" width="130" />
          <el-table-column prop="total_profit" label="总贡献(元)" width="130" />
          <el-table-column label="相对等额预算" width="130">
            <template #default="{ row }">{{ pct(row.return_on_equal_budget) }}</template>
          </el-table-column>
        </el-table>
      </div>
      <div class="panel">
        <h3 class="panel-title">未平仓标的</h3>
        <el-table :data="result.stats?.open_positions || []" border>
          <el-table-column prop="code" label="代码" width="100" />
          <el-table-column prop="name" label="名称" min-width="140" />
          <el-table-column prop="shares" label="持有数量" width="110" />
          <el-table-column prop="buy_date" label="买入日期" width="120" />
          <el-table-column prop="market_value" label="市值" width="120" />
          <el-table-column prop="unrealized_profit" label="浮动盈亏" width="120" />
        </el-table>
        <el-empty v-if="!result.stats?.open_positions?.length" description="当前没有未平仓标的" :image-size="60" />
      </div>
      <div class="panel">
        <h3 class="panel-title">组合交易记录</h3>
        <el-table :data="result.trades || []" border max-height="420">
          <el-table-column prop="code" label="代码" width="100" />
          <el-table-column prop="name" label="名称" min-width="130" />
          <el-table-column prop="buy_date" label="买入日期" width="115" />
          <el-table-column prop="sell_date" label="卖出日期" width="115" />
          <el-table-column prop="shares" label="数量" width="90" />
          <el-table-column prop="profit" label="盈亏(元)" width="110" />
          <el-table-column label="收益率" width="100">
            <template #default="{ row }">{{ (row.return * 100).toFixed(2) }}%</template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!result.trades?.length" description="样本内没有完成的交易" :image-size="60" />
      </div>
    </template>
    <el-empty v-else-if="!loading && !result" description="尚无组合回测结果，选择自选后运行" :image-size="80" />
  </div>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts'
import { getPortfolio, runPortfolio } from '../api/dataApi'
import { chartPalette, isDark } from '../theme'

const result = ref(null)
const loading = ref(false)
const error = ref('')
const chartRef = ref(null)
let chart = null

const props = defineProps({ config: { type: Object, default: null } })
const matchesConfig = computed(() => {
  if (!props.config || !result.value) return false
  const targets = (props.config.targets || []).filter((t) => t.favorite).slice().sort((a, b) => a.code.localeCompare(b.code))
  if (!targets.length) return false
  const codes = (result.value.codes || []).slice().sort()
  if (JSON.stringify(codes) !== JSON.stringify(targets.map((t) => t.code))) return false
  if (Number(result.value.initial_capital) !== Number(props.config.backtest?.initial_capital ?? 40000)) return false
  const canonical = (x) => JSON.stringify(Object.fromEntries(Object.entries(x || {}).sort(([a], [b]) => a.localeCompare(b))))
  const bt = props.config.backtest || {}
  const expectedExecution = {
    commission_rate: Number(bt.commission_rate),
    minimum_commission: Number(bt.min_commission),
    slippage: Number(bt.slippage),
    max_position: Number(bt.max_position),
    risk_free_rate: Number(bt.risk_free_rate),
    stamp_tax_by_code: Object.fromEntries(targets.map((t) => [t.code, Number(props.config.type_config?.[t.type || 'etf']?.stamp_tax ?? 0)])),
    buy_lot_size_by_code: Object.fromEntries(targets.map((t) => [t.code, t.code.startsWith('688') || t.code.startsWith('689') ? 200 : 100])),
  }
  return canonical(result.value.execution) === canonical(expectedExecution) && targets.every((t) => {
    const saved = result.value.target_configs?.[t.code]
    const def = props.config.strategies?.find((s) => s.name === t.strategy)
    const params = { ...(def?.default_params || {}) }
    for (const [key, value] of Object.entries(t.params || {})) if (Object.hasOwn(params, key)) params[key] = value
    return saved?.strategy === t.strategy && canonical(saved?.params) === canonical(params)
  })
})

const money = (v) => v == null ? '-' : `¥${Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`
const pct = (v) => v == null ? '-' : `${(Number(v) * 100).toFixed(2)}%`
const sign = (v) => Number(v) >= 0 ? 'up' : 'down'
const cards = computed(() => {
  const s = result.value?.stats || {}
  return [
    { label: '期末资产', value: money(s.final_equity), color: sign((s.final_equity ?? 0) - (s.initial_capital ?? 0)) },
    { label: '组合年化', value: pct(s.annual_return), color: sign(s.annual_return) },
    { label: '最大回撤', value: pct(s.max_drawdown), color: 'down' },
    { label: '相对基准超额', value: pct(s.excess_return), color: sign(s.excess_return) },
    { label: '完成交易', value: s.trade_count ?? 0, color: 'neutral' },
    { label: '胜率', value: pct(s.win_rate), color: 'neutral' },
    { label: '累计佣金', value: money(s.total_commission), color: 'neutral' },
    { label: '累计印花税', value: money(s.total_stamp_tax), color: 'neutral' },
    { label: '未投入现金', value: money(s.uninvested_cash), color: 'neutral' },
  ]
})
const hasStaleData = computed(() => Object.values(result.value?.data_quality || {}).some((x) => x.stale))

function formatTime(value) {
  try { return new Date(value).toLocaleString() } catch { return value }
}

function render() {
  if (!chart || !result.value) return
  const c = chartPalette()
  const rows = result.value.data || []
  chart.setOption({
    animation: false,
    legend: { data: ['组合资产', '等权买入持有基准（未计费用）'], textStyle: { color: c.text } },
    tooltip: { trigger: 'axis' },
    grid: { left: 80, right: 35, top: 40, bottom: 50 },
    xAxis: { type: 'category', data: rows.map((x) => x.date), axisLabel: { color: c.text } },
    yAxis: { type: 'value', scale: true, axisLabel: { color: c.text }, splitLine: { lineStyle: { color: c.split } } },
    dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 0 }],
    series: [
      { name: '组合资产', type: 'line', data: rows.map((x) => x.equity), showSymbol: false, lineStyle: { color: c.primary, width: 2 } },
      { name: '等权买入持有基准（未计费用）', type: 'line', data: rows.map((x) => x.benchmark), showSymbol: false, lineStyle: { color: '#909399', type: 'dashed' } },
    ],
  }, true)
}

async function calculate() {
  loading.value = true
  error.value = ''
  try {
    result.value = await runPortfolio()
    render()
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || String(e)
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  chart = echarts.init(chartRef.value)
  try { result.value = await getPortfolio(); render() } catch { /* 尚无组合结果 */ }
  window.addEventListener('resize', resize)
})
onUnmounted(() => {
  window.removeEventListener('resize', resize)
  chart?.dispose()
  chart = null
})
watch(result, render, { deep: true })
watch(isDark, render)
function resize() { chart?.resize() }
</script>
