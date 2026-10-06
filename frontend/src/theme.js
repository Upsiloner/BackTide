// 主题状态：白天 / 夜间模式（挂 class `dark` 到 <html>，配合 main.css 与 Element Plus 深色变量）
import { ref } from 'vue'

const STORAGE_KEY = 'theme'

function resolveInitial() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved === 'dark') return true
    if (saved === 'light') return false
  } catch {
    /* localStorage 不可用时忽略 */
  }
  return typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: dark)').matches
    : false
}

export const isDark = ref(resolveInitial())

export function applyTheme(dark) {
  document.documentElement.classList.toggle('dark', !!dark)
}

export function setTheme(dark) {
  isDark.value = !!dark
  applyTheme(isDark.value)
  try {
    localStorage.setItem(STORAGE_KEY, isDark.value ? 'dark' : 'light')
  } catch {
    /* ignore */
  }
}

// 图表配色（跟随主题，供 ECharts 使用）
export function chartPalette() {
  const dark = isDark.value
  return {
    text: dark ? '#9aa7b4' : '#5c6470',
    axis: dark ? '#2a3542' : '#cbd0d6',
    split: dark ? '#202a35' : '#eef1f5',
    tooltipBg: dark ? '#1c2530' : '#ffffff',
    tooltipText: dark ? '#e6edf3' : '#303133',
    tooltipBorder: dark ? '#2a3542' : '#e6e9ee',
    primary: dark ? '#14b8a6' : '#007a72',
    slider: {
      bg: dark ? '#1c2530' : '#f5f7fa',
      border: dark ? '#2a3542' : '#e6e9ee',
      fill: dark ? 'rgba(20, 184, 166, 0.35)' : 'rgba(0, 122, 114, 0.25)',
      handle: dark ? '#14b8a6' : '#007a72',
      text: dark ? '#9aa7b4' : '#5c6470',
    },
  }
}

// 首次加载即应用一次
applyTheme(isDark.value)
