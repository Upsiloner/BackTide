import axios from 'axios'

const http = axios.create({ timeout: 180000 })

const native = typeof window !== 'undefined' ? window.BacktideAndroid : null
let nextId = 0
const pending = new Map()

if (native && typeof window !== 'undefined') {
  window.__backtideResolve = (id, raw) => {
    const request = pending.get(Number(id))
    if (!request) return
    pending.delete(Number(id))
    try {
      const response = JSON.parse(raw)
      if (response.status >= 400) {
        const error = new Error(response.data?.error || `请求失败（${response.status}）`)
        error.response = { status: response.status, data: response.data }
        request.reject(error)
      } else {
        request.resolve({ data: response.data, status: response.status })
      }
    } catch (error) {
      request.reject(error)
    }
  }
}

function request(method, path, body) {
  if (!native) {
    const config = body === undefined ? {} : { data: body }
    return http.request({ method, url: path, ...config }).then((r) => r.data)
  }

  return new Promise((resolve, reject) => {
    const id = ++nextId
    pending.set(id, {
      resolve: (response) => resolve(response.data),
      reject,
    })
    try {
      native.request(String(id), JSON.stringify({ method, path, body }))
    } catch (error) {
      pending.delete(id)
      reject(error)
    }
  })
}

export const getStatus = () => request('GET', '/api/status')
export const getConfig = () => request('GET', '/api/config')
export const getKline = () => request('GET', '/api/data/kline')
export const getSignals = () => request('GET', '/api/data/signals')
export const getEquity = () => request('GET', '/api/data/equity')
export const getTrades = () => request('GET', '/api/data/trades')
export const rerun = (payload) => request('POST', '/api/rerun', payload)
export const saveTargets = (targets) => request('POST', '/api/targets', targets)
export const getScan = () => request('GET', '/api/scan')
export const runScan = () => request('POST', '/api/scan')
export const getPortfolio = () => request('GET', '/api/portfolio')
export const runPortfolio = () => request('POST', '/api/portfolio')
export const lookupCode = (code) => request('GET', `/api/lookup?code=${encodeURIComponent(code)}`)
