import { useState } from 'react'

const CITE_PATTERN = /\[cite:(\d+)\]/g

export default function CitationText({ text, citations = [], fieldPath, className, style }) {
  const [active, setActive] = useState(null)
  const value = String(text ?? '')
  const matches = [...value.matchAll(CITE_PATTERN)]
  if (!matches.length) return <span className={className} style={style}>{value}</span>

  const fieldCitations = citations.filter((item) => item.field_path === fieldPath)
  const occurrence = new Map()
  const parts = []
  let cursor = 0
  matches.forEach((match, index) => {
    const chunkId = Number(match[1])
    const seen = occurrence.get(chunkId) || 0
    occurrence.set(chunkId, seen + 1)
    const citation = fieldCitations.filter((item) => item.chunk_id === chunkId)[seen]
    parts.push(value.slice(cursor, match.index))
    parts.push(citation ? (
      <button
        type="button"
        className="citation-mark"
        key={`${match.index}-${index}`}
        aria-label={`查看引用 ${citation.title || `chunk ${chunkId}`}`}
        onClick={() => setActive(active === citation ? null : citation)}
      >
        {chunkId}
      </button>
    ) : match[0])
    cursor = match.index + match[0].length
  })
  parts.push(value.slice(cursor))

  return (
    <span className={className} style={style}>
      {parts}
      {active && (
        <span className="citation-detail" role="note">
          <span className="citation-title">来源：{active.title || `文档 ${active.document_id}`} · chunk {active.chunk_id}</span>
          <span>{active.excerpt || '暂无片段摘要'}</span>
        </span>
      )}
    </span>
  )
}
