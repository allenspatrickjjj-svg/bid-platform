// Phase 13.4 — 设计系统令牌（单一真相来源）。
// 与 styles.css 中的 CSS 变量一一对应：此处是 JS 侧的引用入口，
// 组件与页面不再硬编码「repeat(6,1fr)」「padding: 12」等魔法值。
// 改动 CSS 变量时，只需同步本文件。

/** KPI 栅格默认列数（对应 .kpi-grid 的 grid-template-columns: repeat(6, 1fr)）。 */
export const KPI_DEFAULT_COLS = 6

/** 空态内边距：常规（对应 .empty 的 padding: 40px）与面板内紧凑版。 */
export const EMPTY_PADDING = 40
export const EMPTY_PADDING_COMPACT = 12

/** 表格空态行内边距（对应 .empty-row 的 padding: 26px）与紧凑版。 */
export const EMPTY_ROW_PADDING = 26
export const EMPTY_ROW_PADDING_COMPACT = 12

/** 统一加载文案，避免各页「加载中…/加载中… /Loading…」写法不一。 */
export const LOADING_TEXT = '加载中…'

/** 语义化图标底色（对应 --ic-* 系列 CSS 变量）。 */
export const ICON_BG = {
  neutral: 'var(--ic-neutral)',
  blue: 'var(--ic-blue)',
  green: 'var(--ic-green)',
  red: 'var(--ic-red)',
  amber: 'var(--ic-amber)',
  purple: 'var(--ic-purple)',
}

/** StatCard 语义色调（对应 .kpi.* 的配色类）。 */
export const STAT_TONE = {
  primary: 'primary',
  warn: 'warn',
  up: 'up',
  down: 'down',
  none: '',
}
