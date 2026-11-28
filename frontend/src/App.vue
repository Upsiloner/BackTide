<template>
  <div class="app-container">
    <header class="app-header">
      <div class="app-header-text">
        <h1>股票 / ETF 日线策略回测</h1>
        <p class="subtitle">多策略库（趋势 · 突破 · 均值回归）· T 日收盘信号，T+1 开盘成交</p>
      </div>
      <div class="theme-switch" title="白天 / 夜间模式">
        <el-switch
          v-model="isDark"
          :active-icon="Moon"
          :inactive-icon="Sunny"
          inline-prompt
          @change="setTheme"
        />
      </div>
    </header>

    <el-alert
      v-if="!appConfig"
      class="error-alert"
      type="warning"
      :closable="false"
      show-icon
      title="无法加载标的 / 策略配置，请检查 Python 运行环境"
      :description="configError || '尚未收到配置接口的错误详情。请确认 Python 服务已启动后重试。'"
    />
    <el-button v-if="!appConfig" class="config-retry" :loading="configLoading" @click="loadAppConfig">
      重试加载配置
    </el-button>

    <el-tabs v-model="mainTab" class="main-tabs" @tab-change="onTabChange">
      <!-- 回测分析 -->
      <el-tab-pane label="回测分析" name="analyze">
        <ControlPanel
          v-if="appConfig"
          :status="status"
          :loading="loading"
          :config="appConfig"
          :result-matches="resultMatchesSelection"
          :result-identity="kline ? { code: kline.code, strategy: kline.strategy, params: kline.params, initial_capital: kline.initial_capital } : null"
          :data-meta="kline ? { source: kline.data_source, adjustment: kline.adjustment, date: kline.data_date, fetchedAt: kline.data_fetched_at } : null"
          @rerun="handleRerun"
          @selection-change="selection = $event"
        />

        <!-- 错误提示 -->
        <el-alert
          v-if="status.error"
          class="error-alert"
          type="error"
          :closable="false"
          show-icon
          title="数据生成失败，请检查下方错误信息"
          :description="status.error"
        />

        <!-- 数据非最新提示 -->
        <el-alert
          v-if="kline && kline.data_stale"
          class="error-alert"
          type="warning"
          :closable="false"
          show-icon
          :title="`数据截至 ${kline.data_date}，并非最新交易日（当日行情可能尚未发布）。回测结果未包含最新行情。`"
        />
        <el-alert
          v-if="kline && kline.adjustment !== '前复权'"
          class="error-alert"
          type="warning"
          :closable="false"
          show-icon
          :title="`当前数据源为 ${kline.data_source || '未知'}，复权口径为 ${kline.adjustment || '未知'}；历史收益可能受分红、拆分影响。`"
        />

        <el-alert
          v-if="kline && !resultMatchesSelection"
          class="error-alert"
          type="warning"
          :closable="false"
          show-icon
          title="当前图表结果与所选标的、策略或参数不一致。请重新计算后查看。"
        />

        <!-- 高价股资金不足提示 -->
        <el-alert
          v-if="equity && equity.stats && equity.stats.skipped_buys"
          class="error-alert"
          type="warning"
          :closable="false"
          show-icon
          :title="`${equity.stats.skipped_buys} 次买入因资金不足一手被跳过（高价股买不起整手）。可在「标的配置」中调大该标的的初始资金后重新计算。`"
        />

        <!-- 生成中 -->
        <div v-if="status.running" class="loading-box">
          <el-icon class="is-loading" :size="22"><Loading /></el-icon>
          <span>数据生成中，请稍候…（首次运行需拉取数据并回测，可能耗时数十秒）</span>
        </div>

        <template v-else-if="kline && equity && resultMatchesSelection">
          <el-tabs v-model="activeTab" class="result-tabs">
            <el-tab-pane label="K线图" name="kline" lazy>
              <SignalPanel :signals="signals" :pending-signal="pendingSignal" />
              <KLineChart :kline="kline" :signals="signals" />
            </el-tab-pane>
            <el-tab-pane label="资金曲线" name="equity" lazy>
              <EquityChart :equity="equity" />
            </el-tab-pane>
            <el-tab-pane label="回撤曲线" name="drawdown" lazy>
              <DrawdownChart :equity="equity" />
            </el-tab-pane>
            <el-tab-pane label="交易记录" name="trades" lazy>
              <TradeTable :trades="trades" />
            </el-tab-pane>
            <el-tab-pane label="绩效指标" name="stats" lazy>
              <StatsPanel :stats="equity.stats" />
            </el-tab-pane>
          </el-tabs>
        </template>

        <el-empty
          v-else-if="!status.running"
          description="暂无数据，请点击上方「重新计算」生成"
        />
      </el-tab-pane>

      <!-- 自选扫描 -->
      <el-tab-pane label="自选扫描" name="scan">
        <ScanPanel :key="scanKey" :config="appConfig" />
      </el-tab-pane>

      <el-tab-pane label="组合回测" name="portfolio">
        <PortfolioPanel :config="appConfig" />
      </el-tab-pane>

      <!-- 标的配置 -->
      <el-tab-pane label="标的配置" name="config" lazy>
        <ConfigPanel v-if="appConfig" :config="appConfig" @saved="onConfigSaved" />
        <div v-else class="config-unavailable">
          <el-alert
            type="error"
            :closable="false"
            show-icon
            title="标的配置尚未加载"
            :description="configError || 'Python 配置接口没有返回数据。请检查页面顶部的错误详情。'"
          />
          <el-button type="primary" :loading="configLoading" @click="loadAppConfig">
            重试加载配置
          </el-button>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { reactive, ref, computed, onMounted, onUnmounted } from 'vue'
import { Loading, Sunny, Moon } from '@element-plus/icons-vue'
import { isDark, setTheme } from './theme'
import {
  getStatus, getConfig, getKline, getSignals, getEquity, getTrades, rerun,
} from './api/dataApi'
import ControlPanel from './components/ControlPanel.vue'
import ConfigPanel from './components/ConfigPanel.vue'
import ScanPanel from './components/ScanPanel.vue'
import PortfolioPanel from './components/PortfolioPanel.vue'
import SignalPanel from './components/SignalPanel.vue'
import KLineChart from './components/KLineChart.vue'
import EquityChart from './components/EquityChart.vue'
import DrawdownChart from './components/DrawdownChart.vue'
import TradeTable from './components/TradeTable.vue'
import StatsPanel from './components/StatsPanel.vue'

const status = reactive({ ready: false, running: false, error: null, lastRun: null })
const loading = ref(false)
const appConfig = ref(null)
const configError = ref('')
const configLoading = ref(false)
const mainTab = ref('analyze')
const activeTab = ref('kline')
const scanKey = ref(0)

const kline = ref(null)
const signals = ref([])
const pendingSignal = ref(null)
const equity = ref(null)
const trades = ref([])
const selection = ref(null)

const resultMatchesSelection = computed(() => {
  if (!selection.value || !kline.value || !equity.value || !appConfig.value) return false
  const canonical = (x) => JSON.stringify(Object.fromEntries(Object.entries(x || {}).sort(([a], [b]) => a.localeCompare(b))))
  const target = (appConfig.value.targets || []).find((t) => t.code === selection.value.code)
  const backtest = appConfig.value.backtest || {}
  const expectedExecution = {
    commission_rate: Number(backtest.commission_rate),
    minimum_commission: Number(backtest.min_commission),
    slippage: Number(backtest.slippage),
    stamp_tax: Number(appConfig.value.type_config?.[target?.type || 'etf']?.stamp_tax ?? 0),
    buy_lot_size: selection.value.code.startsWith('688') || selection.value.code.startsWith('689') ? 200 : 100,
    max_position: Number(backtest.max_position),
    risk_free_rate: Number(backtest.risk_free_rate),
    fill_rule: '收盘信号次日开盘，固定比例滑点；未模拟涨跌停排队和成交量冲击',
  }
  return kline.value.code === selection.value.code &&
    kline.value.strategy === selection.value.strategy &&
    canonical(kline.value.params) === canonical(selection.value.params) &&
    Number(kline.value.initial_capital) === Number(selection.value.initial_capital) &&
    canonical(kline.value.execution_assumptions) === canonical(expectedExecution)
})

let pollTimer = null

async function loadAllData() {
  const [k, s, e, t] = await Promise.all([
    getKline(), getSignals(), getEquity(), getTrades(),
  ])
  const ids = [k.run_id, s.run_id, e.run_id, t.run_id]
  if (ids.some((id) => !id) || new Set(ids).size !== 1) {
    kline.value = null
    signals.value = []
    pendingSignal.value = null
    equity.value = null
    trades.value = []
    status.ready = false
    status.error = '回测结果文件来自不同计算批次或缺少版本标识，请重新计算。'
    return
  }
  kline.value = k
  signals.value = s.signals || []
  pendingSignal.value = s.pending_signal || null
  equity.value = e
  trades.value = t.trades || []
}

async function refreshStatus() {
  const st = await getStatus()
  Object.assign(status, st)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    try {
      await refreshStatus()
    } catch (error) {
      status.error = error?.response?.data?.error || error?.message || String(error)
      stopPolling()
      loading.value = false
      return
    }
    if (!status.running) {
      stopPolling()
      loading.value = false
      if (status.ready) await loadAllData()
    }
  }, 2000)
}

async function handleRerun({ code, strategy, params }) {
  loading.value = true
  status.running = true
  status.error = null
  try {
    await rerun({ code, strategy, params, force: true })
    await refreshStatus()
    if (status.running) {
      startPolling()
    } else if (status.ready) {
      await loadAllData()
    }
  } catch (err) {
    status.error = err?.response?.data?.error || err.message || String(err)
    status.running = false
  } finally {
    loading.value = false
  }
}

async function onConfigSaved() {
  await loadAppConfig()
}

async function loadAppConfig() {
  configLoading.value = true
  configError.value = ''
  try {
    appConfig.value = await getConfig()
  } catch (error) {
    appConfig.value = null
    configError.value = error?.response?.data?.error || error?.message || String(error)
  } finally {
    configLoading.value = false
  }
}

function onTabChange(name) {
  // 每次切入自选扫描页时重新挂载，拉取最新扫描结果
  if (name === 'scan') scanKey.value++
}

onMounted(async () => {
  await loadAppConfig()

  await refreshStatus()
  if (status.ready) {
    await loadAllData()
  } else if (status.running) {
    startPolling()
  }
  // 既没 ready 也没 running（例如 Python 失败且无缓存）时，页面会显示错误/空态
})

onUnmounted(stopPolling)
</script>
