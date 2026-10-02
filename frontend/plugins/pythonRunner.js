/**
 * Vite 插件：自动化桥接 Python 回测脚本。
 *
 * 职责：
 *   1. dev server 启动时自动探测 Python 并运行 backend/main.py
 *   2. 注册中间件暴露 /api/status /api/data/* /api/rerun
 *   3. 出错时不 crash dev server，把错误写入 status 供前端展示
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
  return true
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

/** 运行 backend/export_config.py 并缓存其 stdout JSON（标的池 + 策略库 + 回测参数）。 */
function loadConfig() {
  return new Promise((resolve) => {
    if (!status.pythonCmd) status.pythonCmd = detectPython()
    if (!status.pythonCmd) return resolve(configCache)
    const [bin, ...baseArgs] = status.pythonCmd
    let out = ''
    const child = spawn(bin, [...baseArgs, 'export_config.py'], {
      cwd: BACKEND_DIR,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
    })
    child.stdout.on('data', (d) => (out += d.toString()))
    child.stderr.on('data', () => {})
    child.on('error', () => resolve(configCache))
    child.on('close', (code) => {
      if (code === 0) {
        try {
          configCache = JSON.parse(out)
        } catch {
          configCache = null
        }
      }
      resolve(configCache)
    })
  })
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

// ---------------------------------------------------------------------------
// Python 运行
// ---------------------------------------------------------------------------

function runPython(extraArgs = []) {
  return new Promise((resolve) => {
    if (!status.pythonCmd) status.pythonCmd = detectPython()
    if (!status.pythonCmd) {
      status.error =
        '未检测到 Python 环境。请安装 Python 3.10+ 并加入 PATH，然后执行 ' +
        '`pip install -r backend/requirements.txt`。'
      status.running = false
      resolve(false)
      return
    }

    status.running = true
    status.error = null
    const [bin, ...baseArgs] = status.pythonCmd
    const child = spawn(bin, [...baseArgs, 'main.py', ...extraArgs], {
      cwd: BACKEND_DIR,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
    })

    let stderr = ''
    child.stdout.on('data', (d) => process.stdout.write(`[python] ${d}`))
    child.stderr.on('data', (d) => {
      stderr += d.toString()
      process.stderr.write(`[python:err] ${d}`)
    })
    child.on('error', (err) => {
      status.error = `无法启动 Python：${err.message}`
      status.running = false
      resolve(false)
    })
    child.on('close', (code) => {
      status.running = false
      if (code === 0) {
        status.ready = true
        status.lastRun = lastRunTime()
        status.error = null
        resolve(true)
      } else {
        // 失败时若存在旧数据则仍可展示，但同时给出错误提示
        status.ready = isOutputFresh()
        status.error = (stderr.trim() || `Python 进程退出码 ${code}`).slice(-2000)
        resolve(false)
      }
    })
  })
}

// ---------------------------------------------------------------------------
// 自选扫描
// ---------------------------------------------------------------------------

/** 运行 backend/scan.py，对全部自选做收盘后扫描，返回 scan.json 内容。 */
function runScan() {
  return new Promise((resolve) => {
    if (!status.pythonCmd) status.pythonCmd = detectPython()
    if (!status.pythonCmd) return resolve(null)
    const [bin, ...baseArgs] = status.pythonCmd
    const child = spawn(bin, [...baseArgs, 'scan.py'], {
      cwd: BACKEND_DIR,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
    })
    let stderr = ''
    child.stdout.on('data', (d) => process.stdout.write(`[scan] ${d}`))
    child.stderr.on('data', (d) => {
      stderr += d.toString()
      process.stderr.write(`[scan:err] ${d}`)
    })
    child.on('error', () => resolve(null))
    child.on('close', () => {
      try {
        resolve(JSON.parse(fs.readFileSync(SCAN_PATH, 'utf-8')))
      } catch {
        resolve(null)
      }
    })
  })
}

/** 今日是否已扫描过（以 scan.json 的生成日期为准，本地日期）。 */
function scanDoneToday() {
  try {
    const d = JSON.parse(fs.readFileSync(SCAN_PATH, 'utf-8'))
    const g = d && d.generated_at
    return !!g && g.slice(0, 10) === localDateStr(new Date())
  } catch {
    return false
  }
}

/** 自动扫描：工作日 15:05 后，若今日尚未扫描则触发一次。 */
function maybeAutoScan() {
  const now = new Date()
  const day = now.getDay()
  if (day === 0 || day === 6) return
  if (now.getHours() * 100 + now.getMinutes() < 1505) return
  if (scanDoneToday()) return
  console.log('[scan] 收盘后自动扫描自选 ...')
  runScan()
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

        // 重新计算：写 config_override.json 并以 --force 重跑
        if (req.method === 'POST' && pathname === '/rerun') {
          return readBody(req).then(async (body) => {
            try {
              const override = {}
              if (body && body.strategy) override.strategy = body.strategy
              if (body && body.params && Object.keys(body.params).length) override.params = body.params
              if (Object.keys(override).length) {
                fs.writeFileSync(OVERRIDE_PATH, JSON.stringify(override, null, 2))
              } else if (fs.existsSync(OVERRIDE_PATH)) {
                fs.rmSync(OVERRIDE_PATH) // 未传参则恢复默认
              }
              const args = ['--force']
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

        // 手动全量扫描：立即运行 scan.py
        if (req.method === 'POST' && pathname === '/scan') {
          return runScan().then((data) => {
            if (data) return sendJson(res, data)
            return sendJson(res, { error: '扫描失败，请检查 Python 环境' }, 500)
          })
        }

        // 保存标的配置：接收完整标的列表，写入 targets.json 并使配置缓存失效
        if (req.method === 'POST' && pathname === '/targets') {
          return readBody(req).then((body) => {
            try {
              const targets = Array.isArray(body) ? body : body && body.targets
              if (!Array.isArray(targets)) {
                return sendJson(res, { ok: false, error: '无效的标的数据' }, 400)
              }
              fs.writeFileSync(TARGETS_PATH, JSON.stringify(targets, null, 2))
              configCache = null // 失效缓存，下次 /api/config 重新生成
              return sendJson(res, { ok: true, count: targets.length })
            } catch (err) {
              return sendJson(res, { ok: false, error: String(err) }, 500)
            }
          })
        }

        next()
      })

      // 启动钩子：预热 /api/config 缓存
      loadConfig()

      // 启动钩子：输出新鲜则跳过，否则自动跑 Python
      if (isOutputFresh()) {
        status.ready = true
        status.lastRun = lastRunTime()
        console.log('[python] 检测到 6 小时内的数据，跳过重算（如需强制请点"重新计算"）')
      } else {
        console.log('[python] 首次启动，正在调用 Python 生成数据 ...')
        runPython([])
      }

      // 定时扫描：工作日 15:05 后自动对自选做收盘扫描（启动时补一次，之后每 60s 检查）
      setTimeout(maybeAutoScan, 10 * 1000)
      setInterval(maybeAutoScan, 60 * 1000)
    },
  }
}
