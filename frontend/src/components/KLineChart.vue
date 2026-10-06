<template>
  <div ref="chartRef" class="chart kline-chart"></div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts'
import { isDark, chartPalette } from '../theme'

const props = defineProps({
  kline: { type: Object, required: true },
  signals: { type: Array, default: () => [] },
})

const chartRef = ref(null)
let chart = null

const UP = '#ef232a'
const DOWN = '#14b143'

function buildOption() {
  const data = props.kline.data || []
  const dates = data.map((d) => d.date)
  const candles = data.map((d) => [d.open, d.close, d.low, d.high])
  const volumes = data.map((d) => ({
    value: d.volume,
    itemStyle: { color: d.close >= d.open ? UP : DOWN },
  }))

  // 通用指标元数据：lines 为叠加在主图上的均线/通道，oscillator 为副图指标（如 RSI）
  const lines = props.kline.lines || []
  const osc = props.kline.oscillator || null
  const hasOsc = !!osc

  // 主题配色（白天 / 夜间）
  const c = chartPalette()
  const axisLine = { lineStyle: { color: c.axis } }

  // 买卖点：按 T+1 执行日定位到 K 线（信号 T 日收盘生成，T+1 开盘成交）
  const dateIndex = {}
  dates.forEach((d, i) => {
    dateIndex[d] = i
  })
  const buys = []
  const sells = []
  props.signals.forEach((s) => {
    const idx = dateIndex[s.exec_date]
    if (idx == null) return
    const bar = data[idx]
    if (s.type === 'buy') buys.push([s.exec_date, bar.low])
    else sells.push([s.exec_date, bar.high])
  })

  // 默认显示最近 1 年
  const start = dates.length ? Math.max(0, 100 - (365 / dates.length) * 100) : 0

  const lineLabels = lines.map((l) => l.label)
  const legendData = [...lineLabels]
  if (hasOsc) legendData.push(osc.label)

  const grids = hasOsc
    ? [
        { left: 64, right: 60, top: 34, height: '50%' },
        { left: 64, right: 60, top: '68%', height: '11%' },
        { left: 64, right: 60, top: '82%', height: '11%' },
      ]
    : [
        { left: 64, right: 60, top: 34, height: '62%' },
        { left: 64, right: 60, top: '80%', height: '14%' },
      ]

  const xAxes = hasOsc
    ? [
        { type: 'category', data: dates, gridIndex: 0, boundaryGap: true, axisLabel: { show: false }, axisLine },
        { type: 'category', data: dates, gridIndex: 1, axisLabel: { show: false }, axisLine },
        { type: 'category', data: dates, gridIndex: 2, axisLabel: { show: true, color: c.text }, axisLine },
      ]
    : [
        { type: 'category', data: dates, gridIndex: 0, boundaryGap: true, axisLabel: { show: false }, axisLine },
        { type: 'category', data: dates, gridIndex: 1, axisLabel: { show: true, color: c.text }, axisLine },
      ]

  const yAxes = hasOsc
    ? [
        { scale: true, gridIndex: 0, axisLabel: { color: c.text }, splitLine: { lineStyle: { color: c.split } } },
        { gridIndex: 1, axisLabel: { show: false }, splitLine: { show: false } },
        { gridIndex: 2, min: osc.min, max: osc.max, axisLabel: { color: c.text }, splitLine: { show: false } },
      ]
    : [
        { scale: true, gridIndex: 0, axisLabel: { color: c.text }, splitLine: { lineStyle: { color: c.split } } },
        { gridIndex: 1, axisLabel: { show: false }, splitLine: { show: false } },
      ]

  const zoomAxis = hasOsc ? [0, 1, 2] : [0, 1]

  const series = [
    {
      name: 'K线', type: 'candlestick', data: candles,
      itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN },
    },
  ]
  lines.forEach((l, idx) => {
    series.push({
      name: l.label, type: 'line', data: data.map((d) => d[l.key]),
      smooth: true, showSymbol: false, lineStyle: { width: 1 },
    })
  })
  series.push({
    name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: volumes,
  })
  if (hasOsc) {
    series.push({
      name: osc.label, type: 'line', xAxisIndex: 2, yAxisIndex: 2,
      data: data.map((d) => d[osc.key]),
      showSymbol: false, lineStyle: { width: 1 },
    })
  }
  series.push(
    {
      name: '买入', type: 'scatter', data: buys,
      symbol: 'triangle', symbolSize: 15, symbolOffset: [0, 18],
      itemStyle: { color: UP },
    },
    {
      name: '卖出', type: 'scatter', data: sells,
      symbol: 'triangle', symbolSize: 15, symbolOffset: [0, -18], symbolRotate: 180,
      itemStyle: { color: DOWN },
    },
  )

  return {
    animation: false,
    legend: { data: legendData, top: 0, textStyle: { color: c.text } },
    tooltip: {
      trigger: 'axis',
      backgroundColor: c.tooltipBg,
      borderColor: c.tooltipBorder,
      textStyle: { color: c.tooltipText },
      axisPointer: { type: 'cross', lineStyle: { color: c.text }, crossStyle: { color: c.text } },
      formatter: (params) => {
        const idx = params && params[0] ? params[0].dataIndex : null
        if (idx == null || !data[idx]) return ''
        const d = data[idx]
        const color = d.close >= d.open ? UP : DOWN
        const rows = [
          `<b>${d.date}</b>`,
          `开盘 ${d.open}　收盘 <span style="color:${color}">${d.close}</span>`,
          `最高 ${d.high}　最低 ${d.low}`,
          `成交量 ${(d.volume ?? 0).toLocaleString()}`,
        ]
        lines.forEach((l) => rows.push(`${l.label} ${d[l.key] ?? '-'}`))
        if (hasOsc) rows.push(`${osc.label} ${d[osc.key] ?? '-'}`)
        return rows.join('<br/>')
      },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    graphic: [
      {
        type: 'text', right: 12, top: 4,
        style: { text: '▲买入 / ▼卖出（T 日收盘出信号，T+1 开盘成交）', fill: c.text, fontSize: 11 },
      },
    ],
    grid: grids,
    xAxis: xAxes,
    yAxis: yAxes,
    dataZoom: [
      { type: 'inside', xAxisIndex: zoomAxis, start, end: 100 },
      {
        type: 'slider', xAxisIndex: zoomAxis, start, end: 100, bottom: 0,
        backgroundColor: c.slider.bg,
        borderColor: c.slider.border,
        fillerColor: c.slider.fill,
        handleStyle: { color: c.slider.handle },
        textStyle: { color: c.slider.text },
      },
    ],
    series,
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

watch(() => [props.kline, props.signals], render, { deep: true })
watch(isDark, render)
</script>
