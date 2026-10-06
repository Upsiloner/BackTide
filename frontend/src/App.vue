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
      title="无法加载标的 / 策略配置（Python 环境不可用），仅能展示已有数据"
    />

    <el-tabs v-model="mainTab" class="main-tabs" @tab-change="onTabChange">
      <!-- 回测分析 -->
      <el-tab-pane label="回测分析" name="analyze">
        <ControlPanel
          v-if="appConfig"
          :status="status"
          :loading="loading"
          :config="appConfig"
          @rerun="handleRerun"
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

        <template v-else-if="kline && equity">
          <el-tabs v-model="activeTab" class="result-tabs">
            <el-tab-pane label="K线图" name="kline" lazy>
              <SignalPanel :signals="signals" />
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

      <!-- 标的配置 -->
      <el-tab-pane label="标的配置" name="config" lazy>
        <ConfigPanel v-if="appConfig" :config="appConfig" @saved="onConfigSaved" />
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { reactive, ref, onMounted, onUnmounted } from 'vue'
import { Loading, Sunny, Moon } from '@element-plus/icons-vue'
import { isDark, setTheme } from './theme'
import {
  getStatus, getConfig, getKline, getSignals, getEquity, getTrades, rerun,
} from './api/dataApi'
import ControlPanel from './components/ControlPanel.vue'
import ConfigPanel from './components/ConfigPanel.vue'
import ScanPanel from './components/ScanPanel.vue'
import SignalPanel from './components/SignalPanel.vue'
import KLineChart from './components/KLineChart.vue'
import EquityChart from './components/EquityChart.vue'
import DrawdownChart from './components/DrawdownChart.vue'
import TradeTable from './components/TradeTable.vue'
import StatsPanel from './components/StatsPanel.vue'

const status = reactive({ ready: false, running: false, error: null, lastRun: null })
const loading = ref(false)
const appConfig = ref(null)
const mainTab = ref('analyze')
const activeTab = ref('kline')
const scanKey = ref(0)

const kline = ref(null)
const signals = ref([])
const equity = ref(null)
const trades = ref([])

let pollTimer = null

async function loadAllData() {
  const [k, s, e, t] = await Promise.all([
    getKline(), getSignals(), getEquity(), getTrades(),
  ])
  kline.value = k
  signals.value = s.signals || []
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
    await refreshStatus()
    if (status.ready) {
      stopPolling()
      await loadAllData()
    } else if (status.error) {
      stopPolling()
    }
  }, 2000)
}

async function handleRerun({ code, strategy, params }) {
  loading.value = true
  status.running = true
  status.error = null
  try {
    await rerun({ code, strategy, params })
    await refreshStatus()
    if (status.ready) {
      await loadAllData()
    } else if (status.running) {
      startPolling()
    }
  } catch (err) {
    status.error = err?.response?.data?.error || err.message || String(err)
    status.running = false
  } finally {
    loading.value = false
  }
}

async function onConfigSaved() {
  try {
    appConfig.value = await getConfig()
  } catch {
    appConfig.value = null
  }
}

function onTabChange(name) {
  // 每次切入自选扫描页时重新挂载，拉取最新扫描结果
  if (name === 'scan') scanKey.value++
}

onMounted(async () => {
  try {
    appConfig.value = await getConfig()
  } catch {
    appConfig.value = null
  }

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
