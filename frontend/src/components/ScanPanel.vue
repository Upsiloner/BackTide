<template>
  <div class="scan-panel">
    <div v-if="results.length" class="scan-strategy">
      <div class="scan-strategy-title">总策略</div>
      <div class="scan-strategy-body">
        <div class="scan-strategy-row">
          <el-tag type="danger" effect="dark" size="small">建议买入</el-tag>
          <span class="scan-strategy-count">{{ buyList.length }} 个</span>
          <span class="scan-strategy-names">
            {{ buyList.length ? buyList.map((t) => `${t.name} (${t.code})`).join('、') : '—' }}
          </span>
        </div>
        <div class="scan-strategy-row">
          <el-tag type="success" effect="dark" size="small">建议卖出</el-tag>
          <span class="scan-strategy-count">{{ sellList.length }} 个</span>
          <span class="scan-strategy-names">
            {{ sellList.length ? sellList.map((t) => `${t.name} (${t.code})`).join('、') : '—' }}
          </span>
        </div>
      </div>
    </div>

    <div class="scan-toolbar">
      <div class="scan-meta">
        <span class="scan-time">
          上次分析时间：{{ generatedAt ? formatTime(generatedAt) : '尚未分析' }}
        </span>
        <el-tag v-if="dataDate" type="info" effect="plain" size="small">数据截至 {{ dataDate }}</el-tag>
        <el-tag v-if="favoriteCount > 0" type="info" effect="plain" size="small">{{ favoriteCount }} 个自选</el-tag>
        <el-tag v-if="buyCount > 0" type="danger" effect="dark" size="small">{{ buyCount }} 个建议买入</el-tag>
        <el-tag v-if="sellCount > 0" type="success" effect="dark" size="small">{{ sellCount }} 个建议卖出</el-tag>
      </div>
      <el-button type="primary" :loading="scanning" @click="doScan">
        {{ scanning ? '分析中…' : '手动全量分析' }}
      </el-button>
    </div>

    <el-alert
      v-if="favoriteCount === 0"
      type="info"
      :closable="false"
      show-icon
      title="尚未标记自选。请先到「标的配置」给标的点亮星标，本页将自动分析这些自选。"
    />

    <el-table
      v-else-if="results.length"
      :data="results"
      border
      :row-class-name="rowClassName"
    >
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
        <template #default="{ row }">{{ row.strategy_label || row.strategy }}</template>
      </el-table-column>
      <el-table-column prop="last_close" label="最新收盘" width="100" align="right">
        <template #default="{ row }">{{ row.last_close ?? '-' }}</template>
      </el-table-column>
      <el-table-column label="建议" width="130" align="center">
        <template #default="{ row }">
          <el-tag :type="actionType(row.action)" effect="dark" size="small">
            {{ actionText(row.action) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="reason" label="说明" min-width="220" />
    </el-table>

    <el-empty v-else description="暂无扫描结果，点击「手动全量分析」开始" :image-size="80" />
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { getScan, runScan } from '../api/dataApi'

const scan = ref(null)
const scanning = ref(false)

const results = computed(() => scan.value?.results || [])
const generatedAt = computed(() => scan.value?.generated_at || null)
const favoriteCount = computed(() => scan.value?.favorite_count ?? 0)
const buyCount = computed(() => results.value.filter((r) => r.action === 'buy').length)
const sellCount = computed(() => results.value.filter((r) => r.action === 'sell').length)
const buyList = computed(() => results.value.filter((r) => r.action === 'buy'))
const sellList = computed(() => results.value.filter((r) => r.action === 'sell'))
const dataDate = computed(
  () => results.value.map((r) => r.data_date).filter(Boolean).sort().pop() || null,
)

function formatTime(iso) {
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

function actionText(a) {
  return { buy: '建议买入', sell: '建议卖出', hold: '持有中', none: '不买', error: '出错' }[a] || a
}

function actionType(a) {
  return { buy: 'danger', sell: 'success', hold: 'info', none: 'info', error: 'warning' }[a] || 'info'
}

function rowClassName({ row }) {
  if (row.action === 'buy') return 'scan-buy-row'
  if (row.action === 'sell') return 'scan-sell-row'
  return ''
}

async function load() {
  try {
    scan.value = await getScan()
  } catch {
    scan.value = null
  }
}

async function doScan() {
  scanning.value = true
  try {
    scan.value = await runScan()
  } catch {
    scan.value = scan.value || null
  } finally {
    scanning.value = false
  }
}

onMounted(load)
</script>
