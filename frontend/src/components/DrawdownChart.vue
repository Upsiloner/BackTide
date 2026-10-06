<template>
  <div ref="chartRef" class="chart drawdown-chart"></div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts'
import { isDark, chartPalette } from '../theme'

const props = defineProps({ equity: { type: Object, required: true } })
const chartRef = ref(null)
let chart = null

function buildOption() {
  const c = chartPalette()
  const data = props.equity.data || []
  const dates = data.map((d) => d.date)
  const dd = data.map((d) => Number((d.drawdown * 100).toFixed(2)))

  let minVal = 0
  let minIdx = -1
  dd.forEach((v, i) => {
    if (v < minVal) {
      minVal = v
      minIdx = i
    }
  })

  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      backgroundColor: c.tooltipBg,
      borderColor: c.tooltipBorder,
      textStyle: { color: c.tooltipText },
      valueFormatter: (v) => (v == null ? '-' : `${v.toFixed(2)}%`),
    },
    grid: { left: 70, right: 40, top: 40, bottom: 40 },
    xAxis: {
      type: 'category', data: dates,
      axisLabel: { color: c.text },
      axisLine: { lineStyle: { color: c.axis } },
    },
    yAxis: {
      type: 'value', axisLabel: { formatter: '{value}%', color: c.text }, name: '回撤',
      nameTextStyle: { color: c.text },
      splitLine: { lineStyle: { color: c.split } },
    },
    dataZoom: [
      { type: 'inside' },
      {
        type: 'slider', bottom: 0,
        backgroundColor: c.slider.bg,
        borderColor: c.slider.border,
        fillerColor: c.slider.fill,
        handleStyle: { color: c.slider.handle },
        textStyle: { color: c.slider.text },
      },
    ],
    series: [
      {
        name: '回撤', type: 'line', data: dd, showSymbol: false,
        lineStyle: { color: '#f56c6c', width: 1 },
        areaStyle: { color: '#f56c6c', opacity: 0.25 },
        markPoint: minIdx >= 0
          ? {
              data: [{ name: '最大回撤', coord: [dates[minIdx], minVal], value: `${minVal.toFixed(2)}%` }],
              label: { formatter: (p) => `最大回撤 ${p.data.value}` },
              itemStyle: { color: '#f56c6c' },
            }
          : undefined,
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
watch(isDark, render)
</script>
