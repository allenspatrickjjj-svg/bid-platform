/** Phase 13.1 — CitationText.jsx 运行时的渐进式 TypeScript 契约（与 components.d.ts 同模式）。 */
import type { CSSProperties, ReactElement } from 'react'

export interface CitationItem extends Record<string, unknown> {
  chunk_id: number
  field_path?: string | null
  title?: string | null
  document_id?: number | string | null
  excerpt?: string | null
}

export interface CitationTextProps {
  text?: string | null
  citations?: CitationItem[]
  fieldPath?: string
  className?: string
  style?: CSSProperties
}

export default function CitationText(props: CitationTextProps): ReactElement
