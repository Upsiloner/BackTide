<template>
  <div ref="chartRef" class="chart equity-chart"></div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({ equity: { type: Object, required: true } })
const chartRef = ref(null)
let chart = null

function buildOption() {
  const data = props.equity.data || []
  const dates = data.map((d) => d.date)
  const strategy = data.map((d) => d.equity)
  const benchmark = data.map((d) => d.benchmark)
  const initial = data.length ? data[0].equity : 0

  return {
    animation: false,
    legend: { data: ['策略净值', '买入持有基准'] },
    tooltip: { trigger: 'axis' },
    grid: { left: 80, right: 40, top: 40, bottom: 40 },
    xAxis: { type: 'category', data: dates },
    yAxis: { type: 'value', scale: true, name: '资产(元)' },
    dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 0 }],
    series: [
      {
        name: '策略净值', type: 'line', data: strategy, showSymbol: false,
        lineStyle: { width: 2, color: '#409eff' },
        itemStyle: { color: '#409eff' },
        areaStyle: { opacity: 0.08 },
        markLine: initial
          ? {
              silent: true,
              symbol: 'none',
              data: [{ yAxis: initial }],
              label: { formatter: `初始资金 ${initial}`, position: 'insideEndTop' },
              lineStyle: { color: '#e6a23c', type: 'dashed' },
            }
          : undefined,
      },
      {
        name: '买入持有基准', type: 'line', data: benchmark, showSymbol: false,
        lineStyle: { width: 1.5, type: 'dashed', color: '#909399' },
        itemStyle: { color: '#909399' },
      },
    ],
  }
}

function render() {
  if (!chart) return
  chart.setOption(buildOption(), true)
}

let resizeObserver = null

onMounted(() => {
  chart = echarts.init(chartRef.value)
  render()
  // 用 ResizeObserver 在容器尺寸变化（含 Tab 显示/隐藏、窗口缩放）时自动 resize
  resizeObserver = new ResizeObserver(() => chart && chart.resize())
  resizeObserver.observe(chartRef.value)
})

onUnmounted(() => {
  resizeObserver && resizeObserver.disconnect()
  resizeObserver = null
  chart && chart.dispose()
  chart = null
})

watch(() => props.equity, render, { deep: true })
</script>
