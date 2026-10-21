<template>
  <div class="panel stats-panel">
    <h3 class="panel-title">绩效指标</h3>
    <p class="stats-note">最大回撤按日收盘估值；买入持有基准不计费用。未平仓浮动盈亏已计入期末资产，未计预计平仓费用。</p>
    <p v-if="stats.execution_assumptions" class="stats-note">
      成交假设：佣金 {{ (stats.execution_assumptions.commission_rate * 10000).toFixed(2) }}‱，最低 {{ stats.execution_assumptions.minimum_commission }} 元，
      滑点 {{ (stats.execution_assumptions.slippage * 100).toFixed(2) }}%，买入整手 {{ stats.execution_assumptions.buy_lot_size }} 股 / 份；{{ stats.execution_assumptions.fill_rule }}。
    </p>
    <div class="stat-grid">
      <div v-for="card in cards" :key="card.label" class="stat-card">
        <div class="stat-value" :class="card.color">{{ card.value }}</div>
        <div class="stat-label">{{ card.label }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ stats: { type: Object, required: true } })

const fmtPct = (v) => (v == null ? '-' : `${(v * 100).toFixed(2)}%`)
const fmtMoney = (v) => (v == null ? '-' : '¥' + Number(v).toLocaleString())
const sign = (v) => (v >= 0 ? 'up' : 'down')

const cards = computed(() => {
  const s = props.stats || {}
  return [
    { label: '初始资金', value: fmtMoney(s.initial_capital), color: 'neutral' },
    { label: '期末资产', value: fmtMoney(s.final_equity), color: sign((s.final_equity ?? 0) - (s.initial_capital ?? 0)) },
    { label: '总收益率', value: fmtPct(s.total_return), color: sign(s.total_return ?? 0) },
    { label: '年化收益率', value: fmtPct(s.annual_return), color: sign(s.annual_return ?? 0) },
    { label: '最大回撤', value: fmtPct(s.max_drawdown), color: 'down' },
    { label: '夏普比率', value: s.sharpe == null ? '-' : s.sharpe.toFixed(2), color: 'neutral' },
    { label: '胜率', value: fmtPct(s.win_rate), color: 'neutral' },
    { label: '交易次数', value: s.trade_count ?? 0, color: 'neutral' },
    { label: '平均持仓(天)', value: s.avg_hold_days ?? 0, color: 'neutral' },
    { label: '盈亏比', value: s.profit_loss_ratio == null ? '-' : s.profit_loss_ratio.toFixed(2), color: 'neutral' },
    { label: '买入持有基准(未计费用)', value: fmtPct(s.benchmark_return), color: sign(s.benchmark_return ?? 0) },
    { label: '相对基准超额', value: fmtPct(s.excess_return), color: sign(s.excess_return ?? 0) },
    { label: '累计佣金', value: fmtMoney(s.total_commission), color: 'neutral' },
    { label: '累计印花税', value: fmtMoney(s.total_stamp_tax), color: 'neutral' },
    { label: '未平仓浮动盈亏', value: fmtMoney(s.open_position?.unrealized_profit), color: sign(s.open_position?.unrealized_profit ?? 0) },
  ]
})
</script>
