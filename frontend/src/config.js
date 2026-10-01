// 前端兜底配置：仅在 /api/config 不可用（Python 环境缺失）时使用。
// 正常情况下列表/策略/参数全部来自 backend/export_config.py，无需在此维护。
export const FALLBACK_CONFIG = {
  targets: [],
  strategies: [],
  default_target: '510880',
  default_strategy: 'dual_ma',
  backtest: { initial_capital: 40000 },
}
