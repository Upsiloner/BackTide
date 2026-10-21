import axios from 'axios'

// 所有接口由 Vite 插件中间件提供，与前端同源，无需独立后端
const http = axios.create({ timeout: 180000 })

export const getStatus = () => http.get('/api/status').then((r) => r.data)
export const getConfig = () => http.get('/api/config').then((r) => r.data)
export const getKline = () => http.get('/api/data/kline').then((r) => r.data)
export const getSignals = () => http.get('/api/data/signals').then((r) => r.data)
export const getEquity = () => http.get('/api/data/equity').then((r) => r.data)
export const getTrades = () => http.get('/api/data/trades').then((r) => r.data)
export const rerun = (payload) => http.post('/api/rerun', payload).then((r) => r.data)
export const saveTargets = (targets) => http.post('/api/targets', targets).then((r) => r.data)
export const getScan = () => http.get('/api/scan').then((r) => r.data)
export const runScan = () => http.post('/api/scan').then((r) => r.data)
export const getPortfolio = () => http.get('/api/portfolio').then((r) => r.data)
export const runPortfolio = () => http.post('/api/portfolio').then((r) => r.data)
export const lookupCode = (code) => http.get('/api/lookup', { params: { code } }).then((r) => r.data)
