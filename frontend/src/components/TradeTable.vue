<template>
  <div class="panel trade-table">
    <h3 class="panel-title">交易记录</h3>
    <el-table
      :data="paged"
      size="small"
      border
      :row-class-name="rowClass"
      max-height="420"
    >
      <el-table-column prop="buy_date" label="买入日期" sortable width="110" />
      <el-table-column prop="buy_price" label="买入价" sortable width="90" />
      <el-table-column prop="sell_date" label="卖出日期" sortable width="110" />
      <el-table-column prop="sell_price" label="卖出价" sortable width="90" />
      <el-table-column prop="shares" label="股数" sortable width="90" />
      <el-table-column prop="profit" label="盈亏金额" sortable width="110">
        <template #default="{ row }">
          <span :class="row.profit >= 0 ? 'up' : 'down'">
            {{ row.profit >= 0 ? '+' : '' }}{{ row.profit }}
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="return" label="收益率" sortable width="100">
        <template #default="{ row }">
          <span :class="row.return >= 0 ? 'up' : 'down'">
            {{ (row.return * 100).toFixed(2) }}%
          </span>
        </template>
      </el-table-column>
      <el-table-column prop="hold_days" label="持仓天数" sortable width="90" />
    </el-table>

    <el-pagination
      class="pagination"
      layout="prev, pager, next, total"
      :total="trades.length"
      :page-size="pageSize"
      v-model:current-page="page"
    />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({ trades: { type: Array, default: () => [] } })
const page = ref(1)
const pageSize = 10

const paged = computed(() => {
  const start = (page.value - 1) * pageSize
  return props.trades.slice(start, start + pageSize)
})

watch(() => props.trades.length, () => {
  page.value = 1
})

function rowClass({ row }) {
  return row.profit >= 0 ? 'row-profit' : 'row-loss'
}
</script>
