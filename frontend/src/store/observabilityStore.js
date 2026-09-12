// 可观测性面板共享状态：过滤器 / 时间窗口 / 指标选择（Phase 13.2 状态管理）。
// 此前这些状态散落在 Observability.jsx 的局部 useState，导致 Trace / 指标 / 告警
// 三块面板各自读取、易漂移。集中后三者共享同一过滤器与时间窗口来源。
import { create } from 'zustand'

// 与后端 listTraces/aiMetrics/aiAlerts 的多维过滤键对齐；空串表示「不按该维度过滤」
export const EMPTY_OBS_FILTER = { agent: '', provider: '', model: '', execution_mode: '', success: '' }

// 时间窗口预设（分钟 → 分桶分钟），与 V1.0-55/56 前端保持一致
export const OBS_WINDOWS = [
  { label: '近 1 小时', window_minutes: 60, bucket_minutes: 5 },
  { label: '近 6 小时', window_minutes: 360, bucket_minutes: 15 },
  { label: '近 24 小时', window_minutes: 1440, bucket_minutes: 60 },
  { label: '近 7 天', window_minutes: 10080, bucket_minutes: 360 },
]

export const OBS_SERIES_METRICS = [
  ['calls', '调用量'], ['failures', '失败数'], ['cost', '成本'], ['avg_latency_ms', '平均延迟'],
]

export const useObservabilityStore = create((set) => ({
  filter: { ...EMPTY_OBS_FILTER },
  windowIdx: 2, // 默认「近 24 小时」
  metric: 'calls',
  // 单键更新（保留其余维度）
  setFilter: (key, value) => set((s) => ({ filter: { ...s.filter, [key]: value } })),
  resetFilter: () => set({ filter: { ...EMPTY_OBS_FILTER } }),
  setWindowIdx: (i) => set({ windowIdx: i }),
  setMetric: (m) => set({ metric: m }),
}))
