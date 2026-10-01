<template>
  <div class="panel signal-panel">
    <h3 class="panel-title">操作提示</h3>

    <div v-if="latest" class="signal-banner" :class="isPast ? 'past' : latest.type">
      <div class="signal-main">
        <span class="signal-badge" :class="isPast ? 'past' : latest.type">
          {{ latest.type === 'buy' ? '买入' : '卖出' }}
        </span>
        <span class="signal-text">
          <strong>{{ latest.signal_date }}</strong> 收盘后出现
          <strong>{{ latest.type === 'buy' ? '买入' : '卖出' }}</strong> 信号（{{ latest.reason }}），
          <template v-if="isPast">
            已于 <strong>{{ latest.exec_date }}</strong> 开盘执行（历史信号），
            参考价 <strong>{{ latest.price }}</strong> 元。
          </template>
          <template v-else>
            请于下一交易日 <strong>{{ latest.exec_date }}</strong>
            <strong class="hl">开盘</strong> 时{{ latest.type === 'buy' ? '买入' : '卖出' }}，
            参考价 <strong>{{ latest.price }}</strong> 元。
          </template>
        </span>
      </div>
      <div class="signal-state">
        当前状态：
        <el-tag :type="holding ? 'success' : 'info'" size="small">
          {{ holding ? '持有中' : '空仓' }}
        </el-tag>
      </div>
    </div>
    <el-empty v-else description="暂无交易信号" :image-size="60" />

    <el-table
      v-if="recent.length"
      :data="recent"
      size="small"
      border
      max-height="300"
      style="margin-top: 12px"
    >
      <el-table-column prop="signal_date" label="信号日 (T)" width="112" />
      <el-table-column prop="exec_date" label="操作日 (T+1)" width="112" />
      <el-table-column label="操作时间" width="80">
        <template #default><span class="hl">开盘</span></template>
      </el-table-column>
      <el-table-column label="方向" width="72" align="center">
        <template #default="{ row }">
          <el-tag :type="row.type === 'buy' ? 'danger' : 'success'" size="small">
            {{ row.type === 'buy' ? '买入' : '卖出' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="price" label="参考价(元)" width="96" />
      <el-table-column prop="reason" label="理由" min-width="200" />
    </el-table>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ signals: { type: Array, default: () => [] } })

const latest = computed(() => props.signals[props.signals.length - 1] || null)
const recent = computed(() => props.signals.slice(-10).reverse())
const holding = computed(() => latest.value?.type === 'buy')

// 本地日期字符串（YYYY-MM-DD），用于判断信号是否已过期
function todayStr() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}
const today = todayStr()
const isPast = computed(() => !!latest.value && latest.value.exec_date < today)
</script>
