/**
 * Vite 插件：自动化桥接 Python 回测脚本。
 *
 * 职责：
 *   1. dev server 启动时自动探测 Python 并运行 backend/main.py
 *   2. 注册中间件暴露 /api/status /api/data/* /api/rerun /api/scan /api/lookup /api/targets
 *   3. 出错时不 crash dev server，把错误写入 status 供前端展示
 *   4. 用互斥锁避免并发起多个 Python 进程互相覆盖输出文件
 */
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const PROJECT_ROOT = path.resolve(__dirname, '..', '..')
const BACKEND_DIR = path.join(PROJECT_ROOT, 'backend')
const OUTPUT_DIR = path.join(BACKEND_DIR, 'output')
const OVERRIDE_PATH = path.join(BACKEND_DIR, 'config_override.json')
const TARGETS_PATH = path.join(BACKEND_DIR, 'targets.json')
const SCAN_PATH = path.join(OUTPUT_DIR, 'scan.json')

const DATA_FILES = ['kline.json', 'signals.json', 'equity.json', 'trades.json']
const FRESH_MS = 6 * 60 * 60 * 1000 // 6 小时内视为"新鲜"

const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'

// 全局运行状态
const status = {
  ready: false,
  running: false,
  lastRun: null,
  error: null,
  pythonCmd: null,
}

// /api/config 缓存（启动时预热，之后直接返回，避免每次请求都 spawn Python）
let configCache = null

// Python 任务互斥锁：同一时刻只允许一个 Python 进程运行，避免并发写坏输出文件
let pythonBusy = false
function tryStartPython() {
  if (pythonBusy) return false
  pythonBusy = true
  return true
}
function endPython() {
  pythonBusy = false
}

// ---------------------------------------------------------------------------
// 工具函数
// ---------------------------------------------------------------------------

function isOutputFresh() {
  for (const name of DATA_FILES) {
    const p = path.join(OUTPUT_DIR, name)
    try {
      if (Date.now() - fs.statSync(p).mtimeMs > FRESH_MS) return false
    } catch {
      return false
    }
  }
  try {
    const k = JSON.parse(fs.readFileSync(path.join(OUTPUT_DIR, 'kline.json'), 'utf-8'))
    if (!configCache || !k.run_id || k.data_stale || k.code !== configCache.default_target) return false
    const latestExpected = latestExpectedTradingDate()
    if (latestExpected && k.data_date < latestExpected) return false
    const target = (configCache.targets || []).find((t) => t.code === k.code)
    let saved = {}
    try { saved = JSON.parse(fs.readFileSync(OVERRIDE_PATH, 'utf-8')) } catch { saved = {} }
    const override = saved?.targets?.[k.code] || {}
    const strategy = override.strategy || target?.strategy || configCache.default_strategy
    const definition = (configCache.strategies || []).find((s) => s.name === strategy)
    if (k.strategy !== strategy || !definition) return false
    const params = { ...(definition.default_params || {}) }
    const allowed = new Set(Object.keys(params))
    if (target?.strategy === strategy) {
      for (const [key, value] of Object.entries(target.params || {})) if (allowed.has(key)) params[key] = value
    }
    for (const [key, value] of Object.entries(override.params || {})) if (allowed.has(key)) params[key] = value
    const normalize = (obj) => JSON.stringify(Object.fromEntries(Object.entries(obj || {}).sort(([a], [b]) => a.localeCompare(b))))
    const capital = Number(target?.initial_capital ?? configCache.backtest?.initial_capital ?? 40000)
    const backtest = configCache.backtest || {}
    const expectedExecution = {
      commission_rate: Number(backtest.commission_rate),
      minimum_commission: Number(backtest.min_commission),
      slippage: Number(backtest.slippage),
      stamp_tax: Number(configCache.type_config?.[target?.type || 'etf']?.stamp_tax ?? 0),
      buy_lot_size: k.code.startsWith('688') || k.code.startsWith('689') ? 200 : 100,
      max_position: Number(backtest.max_position),
      risk_free_rate: Number(backtest.risk_free_rate),
      fill_rule: '收盘信号次日开盘，固定比例滑点；未模拟涨跌停排队和成交量冲击',
    }
    return normalize(k.params) === normalize(params) && Number(k.initial_capital) === capital &&
      normalize(k.execution_assumptions) === normalize(expectedExecution)
  } catch {
    return false
  }
}

function latestExpectedTradingDate() {
  const dates = configCache?.trade_calendar
  if (!Array.isArray(dates) || !dates.length) return null
  const today = localDateStr(new Date())
  let index = -1
  for (let i = 0; i < dates.length && dates[i] <= today; i++) index = i
  if (index < 0) return null
  const now = new Date()
  if (dates[index] === today && now.getHours() < 15) index -= 1
  return index >= 0 ? dates[index] : null
}

/** 探测 Python 命令：Windows 优先 python 再 py -3；其他平台优先 python3 再 python。 */
function detectPython() {
  const isWin = process.platform === 'win32'
  const candidates = isWin
    ? [['python'], ['py', '-3']]
    : [['python3'], ['python']]
  for (const cmd of candidates) {
    const [bin, ...args] = cmd
    try {
      const r = spawnSync(bin, [...args, '--version'], { timeout: 8000 })
      if (r.status === 0) return cmd
    } catch {
      /* 继续尝试下一个 */
    }
  }
  return null
}

/**
 * 运行一个 backend/ 下的 Python 脚本，返回 Promise<{code, stdout, stderr}>。
 * captureStdout=true 时不把 stdout 转发到终端（用于需要解析 stdout 的场景，如 export_config）。
 */
function spawnPython(script, args = [], { captureStdout = false, logPrefix = 'python' } = {}) {
  return new Promise((resolve, reject) => {
    if (!status.pythonCmd) status.pythonCmd = detectPython()
    if (!status.pythonCmd) {
      const err = new Error(
        '未检测到 Python 环境。请安装 Python 3.10+ 并加入 PATH，然后执行 ' +
          '`pip install -r backend/requirements.txt`。'
      )
      err.noPython = true
      reject(err)
      return
    }
    const [bin, ...baseArgs] = status.pythonCmd
    const child = spawn(bin, [...baseArgs, script, ...args], {
      cwd: BACKEND_DIR,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
    })
    let stdout = ''
    let stderr = ''
    child.stdout.on('data', (d) => {
      stdout += d.toString()
      if (!captureStdout) process.stdout.write(`[${logPrefix}] ${d}`)
    })
    child.stderr.on('data', (d) => {
      stderr += d.toString()
      process.stderr.write(`[${logPrefix}:err] ${d}`)
    })
    child.on('error', (err) => reject(err))
    child.on('close', (code) => resolve({ code, stdout, stderr }))
  })
}

/** 运行 backend/export_config.py 并缓存其 stdout JSON（标的池 + 策略库 + 回测参数）。 */
function loadConfig() {
  return spawnPython('export_config.py', [], { captureStdout: true, logPrefix: 'config' })
    .then(({ code, stdout }) => {
      if (code === 0) {
        try {
          configCache = JSON.parse(stdout)
        } catch {
          configCache = null
        }
      }
      return configCache
    })
    .catch(() => configCache)
}

function localDateStr(d) {
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function lastRunTime() {
  try {
    const p = path.join(OUTPUT_DIR, 'kline.json')
    return new Date(fs.statSync(p).mtimeMs).toISOString()
  } catch {
    return null
  }
}

/** 原子写 JSON 文件：先写临时文件再 rename，避免并发读时读到半截内容。 */
function writeJsonAtomic(filePath, obj) {
  const tmp = filePath + '.tmp'
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2))
  fs.renameSync(tmp, filePath)
}

// ---------------------------------------------------------------------------
// Python 运行
// ---------------------------------------------------------------------------

/** 运行 backend/main.py 生成回测数据。返回 Promise<boolean>（成功与否）。 */
function runPython(extraArgs = []) {
  if (!tryStartPython()) {
    status.error = '已有计算或扫描任务在进行中，请稍候再试'
    return Promise.resolve(false)
  }
  status.running = true
  status.error = null
  return spawnPython('main.py', extraArgs)
    .then(({ code, stderr }) => {
      endPython()
      status.running = false
      if (code === 0) {
        status.ready = true
        status.lastRun = lastRunTime()
        status.error = null
        return true
      }
      // 失败时若存在旧数据则仍可展示，但同时给出错误提示
      status.ready = isOutputFresh()
      status.error = (stderr.trim() || `Python 进程退出码 ${code}`).slice(-2000)
      return false
    })
    .catch((err) => {
      endPython()
      status.running = false
      status.error = err.noPython ? err.message : `无法启动 Python：${err.message}`
      return false
    })
}

// ---------------------------------------------------------------------------
// 自选扫描
// ---------------------------------------------------------------------------

/** 运行 backend/scan.py，对全部自选做收盘后扫描，返回 scan.json 内容（失败返回 null）。 */
function runScan() {
  if (!tryStartPython()) return Promise.resolve(null)
  return spawnPython('scan.py', [], { logPrefix: 'scan' })
    .then(() => {
      endPython()
      try {
        return JSON.parse(fs.readFileSync(SCAN_PATH, 'utf-8'))
      } catch {
        return null
      }
    })
    .catch(() => {
      endPython()
      return null
    })
}

/** 运行共享现金的自选组合回测。 */
function runPortfolio() {
  if (!tryStartPython()) return Promise.resolve(null)
  return spawnPython('portfolio.py', ['--force'], { logPrefix: 'portfolio' })
    .then(({ code, stderr }) => {
      endPython()
      if (code !== 0) throw new Error(stderr.trim() || `组合回测退出码 ${code}`)
      return JSON.parse(fs.readFileSync(path.join(OUTPUT_DIR, 'portfolio.json'), 'utf-8'))
    })
    .catch((err) => {
      endPython()
      throw err
    })
}

/** 今日收盘扫描是否已完成（以 scan.json 的生成日期/时间为准，本地时间）。
 *  收盘（15:00）前生成的扫描基于上一交易日，不算"今日收盘"已完成；
 *  数据未就绪（not_ready）同样视为未完成，允许稍后重扫补全。 */
function scanDoneToday() {
  try {
    const d = JSON.parse(fs.readFileSync(SCAN_PATH, 'utf-8'))
    const g = d && d.generated_at
    if (!g) return false
    const isToday = g.slice(0, 10) === localDateStr(new Date())
    if (!isToday) return false
    // 收盘前生成的扫描基于上一交易日，收盘后仍需重扫获取当日收盘价
    const hour = parseInt(g.slice(11, 13), 10)
    if (Number.isFinite(hour) && hour < 15) return false
    // 当日行情尚未发布时不算完成，稍后重扫补全
    const incomplete = d && Array.isArray(d.results)
      ? d.results.some((r) => r.action === 'not_ready')
      : false
    return !incomplete
  } catch {
    return false
  }
}

/** 自动扫描：工作日 15:05 后、18:00 前，若今日尚未完整扫描则触发（未就绪时每分钟重试补全）。 */
function maybeAutoScan() {
  const now = new Date()
  const day = now.getDay()
  if (day === 0 || day === 6) return
  const hhmm = now.getHours() * 100 + now.getMinutes()
  if (hhmm < 1505) return
  if (hhmm >= 1800) return
  if (scanDoneToday()) return
  console.log('[scan] 收盘后自动扫描自选 ...')
  runScan()
}

// ---------------------------------------------------------------------------
// 代码查名称（直接在 Node 里请求腾讯/新浪行情，避免为一次查询起 Python 进程）
// ---------------------------------------------------------------------------

function marketPrefix(code) {
  return code[0] === '5' || code[0] === '6' ? 'sh' : 'sz'
}

function guessType(code) {
  return ['5', '1', '2'].includes(code[0]) ? 'etf' : 'stock'
}

/** 从 `xxx="value";` 形式中取出引号内内容。 */
function parseQuoted(text) {
  const start = text.indexOf('="')
  if (start < 0) return null
  const end = text.indexOf('"', start + 2)
  if (end < 0) return null
  return text.slice(start + 2, end)
}

async function fetchText(url, headers = {}) {
  const res = await fetch(url, { headers: { 'User-Agent': UA, ...headers } })
  const buf = await res.arrayBuffer()
  return new TextDecoder('gbk').decode(buf)
}

/** 查询证券名称：腾讯 -> 新浪，返回 {code,name,type} 或 null（未找到）。 */
async function lookupCodeNode(code) {
  const prefix = marketPrefix(code)
  const errors = []

  // 腾讯行情
  try {
    const content = parseQuoted(await fetchText(`https://qt.gtimg.cn/q=${prefix}${code}`))
    if (content) {
      const parts = content.split('~')
      const name = parts.length > 1 ? parts[1].trim() : ''
      if (name && name.toLowerCase() !== 'nan') {
        return { code, name, type: guessType(code) }
      }
    }
  } catch (e) {
    errors.push(`腾讯: ${e.message}`)
  }

  // 新浪行情
  try {
    const content = parseQuoted(
      await fetchText(`https://hq.sinajs.cn/list=${prefix}${code}`, {
        Referer: 'https://finance.sina.com.cn/',
      })
    )
    if (content) {
      const name = content.split(',')[0].trim()
      if (name && name.toLowerCase() !== 'nan') {
        return { code, name, type: guessType(code) }
      }
    }
  } catch (e) {
    errors.push(`新浪: ${e.message}`)
  }

  if (errors.length) throw new Error('查询失败：' + errors.join('；'))
  return null
}

// ---------------------------------------------------------------------------
// HTTP 辅助
// ---------------------------------------------------------------------------

function sendJson(res, obj, code = 200) {
  const body = JSON.stringify(obj)
  res.statusCode = code
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.setHeader('Cache-Control', 'no-store')
  res.end(body)
}

function sendFile(res, filePath) {
  try {
    const data = fs.readFileSync(filePath, 'utf-8')
    res.setHeader('Content-Type', 'application/json; charset=utf-8')
    res.setHeader('Cache-Control', 'no-store')
    res.end(data)
  } catch {
    sendJson(res, { error: '数据文件不存在，请稍后重试' }, 404)
  }
}

function readBody(req) {
  return new Promise((resolve) => {
    let body = ''
    req.on('data', (chunk) => (body += chunk))
    req.on('end', () => {
      try {
        resolve(body ? JSON.parse(body) : {})
      } catch {
        resolve({})
      }
    })
  })
}

// ---------------------------------------------------------------------------
// 插件本体
// ---------------------------------------------------------------------------

export default function pythonRunner() {
  return {
    name: 'red-etf-python-runner',
    apply: 'serve',

    configureServer(server) {
      // 中间件：所有 API 挂在 /api 下
      server.middlewares.use('/api', (req, res, next) => {
        const url = new URL(req.url, 'http://localhost')
        const pathname = url.pathname

        // 状态查询
        if (req.method === 'GET' && pathname === '/status') {
          return sendJson(res, { ...status })
        }

        // 配置查询：标的池 + 策略库 + 回测参数（单一数据源，来自 backend/export_config.py）
        if (req.method === 'GET' && pathname === '/config') {
          if (configCache) return sendJson(res, configCache)
          return loadConfig().then((cfg) => {
            if (cfg) return sendJson(res, cfg)
            return sendJson(res, { error: '无法读取配置（Python 环境不可用）' }, 500)
          })
        }

        // 数据文件：接口 /api/data/kline 对应磁盘文件 kline.json
        if (req.method === 'GET' && pathname.startsWith('/data/')) {
          const name = pathname.slice('/data/'.length)
          const fileName = `${name}.json`
          if (!DATA_FILES.includes(fileName)) {
            return sendJson(res, { error: '未知数据文件' }, 404)
          }
          return sendFile(res, path.join(OUTPUT_DIR, fileName))
        }

        // 重新计算：写 config_override.json 并重跑（默认走数据缓存，body.force 时强制刷新数据）
        if (req.method === 'POST' && pathname === '/rerun') {
          if (pythonBusy) {
            return sendJson(res, { ok: false, error: '已有计算或扫描任务在进行中，请稍候再试', ...status }, 409)
          }
          return readBody(req).then(async (body) => {
            try {
              const code = String(body?.code || configCache?.default_target || '')
              const saved = (() => {
                try { return JSON.parse(fs.readFileSync(OVERRIDE_PATH, 'utf-8')) } catch { return {} }
              })()
              const targets = { ...(saved?.targets || {}) }
              const override = {}
              if (body && body.strategy) override.strategy = body.strategy
              if (body && body.params && Object.keys(body.params).length) override.params = body.params
              if (code && Object.keys(override).length) targets[code] = override
              else if (code) delete targets[code]
              writeJsonAtomic(OVERRIDE_PATH, { targets })
              const args = []
              if (body && body.force) args.push('--force')
              if (body && body.code) args.push('--code', body.code)
              const ok = await runPython(args)
              return sendJson(res, { ok, ...status })
            } catch (err) {
              return sendJson(res, { ok: false, error: String(err), ...status })
            }
          })
        }

        // 自选扫描结果：读取 scan.json（不存在则返回空结果）
        if (req.method === 'GET' && pathname === '/scan') {
          try {
            return sendJson(res, JSON.parse(fs.readFileSync(SCAN_PATH, 'utf-8')))
          } catch {
            return sendJson(res, { generated_at: null, favorite_count: 0, buy_count: 0, results: [] })
          }
        }

        if (req.method === 'GET' && pathname === '/portfolio') {
          return sendFile(res, path.join(OUTPUT_DIR, 'portfolio.json'))
        }

        if (req.method === 'POST' && pathname === '/portfolio') {
          if (pythonBusy) return sendJson(res, { error: '已有计算或扫描任务在进行中，请稍候再试' }, 409)
          return runPortfolio().then(
            (data) => sendJson(res, data),
            (err) => sendJson(res, { error: err.message || String(err) }, 500),
          )
        }

        // 手动全量扫描：立即运行 scan.py
        if (req.method === 'POST' && pathname === '/scan') {
          if (pythonBusy) {
            return sendJson(res, { error: '已有计算或扫描任务在进行中，请稍候再试' }, 409)
          }
          return runScan().then((data) => {
            if (data) return sendJson(res, data)
            return sendJson(res, { error: '扫描失败，请检查 Python 环境' }, 500)
          })
        }

        // 代码查名称：GET /api/lookup?code=xxx（Node 直连行情源，不起 Python 进程）
        if (req.method === 'GET' && pathname === '/lookup') {
          const code = (url.searchParams.get('code') || '').trim()
          if (!/^\d{6}$/.test(code)) {
            return sendJson(res, { error: '代码应为 6 位数字' }, 400)
          }
          return lookupCodeNode(code).then(
            (data) => {
              if (data && data.name) return sendJson(res, data)
              return sendJson(res, { error: '未找到对应证券' }, 404)
            },
            (err) => sendJson(res, { error: err.message || '查询失败' }, 502)
          )
        }

        // 保存标的配置：接收完整标的列表，写入 targets.json 并使配置缓存失效
        if (req.method === 'POST' && pathname === '/targets') {
          return readBody(req).then((body) => {
            try {
              const targets = Array.isArray(body) ? body : body && body.targets
              if (!Array.isArray(targets)) {
                return sendJson(res, { ok: false, error: '无效的标的数据' }, 400)
              }
              writeJsonAtomic(TARGETS_PATH, targets)
              // targets.json 是持久配置；清除临时覆盖，避免旧参数压过刚保存的配置。
              writeJsonAtomic(OVERRIDE_PATH, { targets: {} })
              configCache = null // 失效缓存，下次 /api/config 重新生成
              return sendJson(res, { ok: true, count: targets.length })
            } catch (err) {
              return sendJson(res, { ok: false, error: String(err) }, 500)
            }
          })
        }

        next()
      })

      // 启动配置加载完成后再判断输出身份，避免读取旧标的/参数的 JSON。
      loadConfig().then(() => {
        if (isOutputFresh()) {
          status.ready = true
          status.lastRun = lastRunTime()
          console.log('[python] 检测到与默认配置匹配的近期数据，跳过重算')
        } else {
          console.log('[python] 输出过期或配置不匹配，正在生成默认标的数据 ...')
          runPython(['--force'])
        }
      })

      // 定时扫描：工作日 15:05 后自动对自选做收盘扫描（启动时补一次，之后每 60s 检查）
      setTimeout(maybeAutoScan, 10 * 1000)
      setInterval(maybeAutoScan, 60 * 1000)
    },
  }
}
