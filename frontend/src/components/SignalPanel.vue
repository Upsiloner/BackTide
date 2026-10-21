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
          <template v-if="isPending">
            等待{{ latest.exec_date ? ` ${latest.exec_date} ` : '下一交易日 ' }}开盘执行；实际开盘价尚未确定。
          </template>
          <template v-else-if="isPast">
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
  </div>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  signals: { type: Array, default: () => [] },
  pendingSignal: { type: Object, default: null },
})

// 最新信号：按执行日取最大（不依赖后端是否有序）
const executedLatest = computed(() => {
  const arr = props.signals || []
  if (!arr.length) return null
  return arr.reduce((a, b) => ((a.exec_date || '') >= (b.exec_date || '') ? a : b))
})
const latest = computed(() => props.pendingSignal || executedLatest.value)
const isPending = computed(() => latest.value?.status === 'pending')
const holding = computed(() => executedLatest.value?.type === 'buy')

// 当前日期（每分钟刷新，跨午夜也能正确判断信号是否过期）
const now = ref(new Date())
let timer = null
onMounted(() => {
  timer = setInterval(() => {
    now.value = new Date()
  }, 60 * 1000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
})

function dayStr(d) {
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

const isPast = computed(() => !isPending.value && !!latest.value && latest.value.exec_date < dayStr(now.value))
</script>
