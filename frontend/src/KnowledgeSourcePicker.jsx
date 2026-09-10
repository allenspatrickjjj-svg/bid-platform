import { useEffect, useState } from 'react'
import { api } from './api.js'

export default function KnowledgeSourcePicker({ value, onChange, disabled = false }) {
  const [sources, setSources] = useState([])
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    api.getAIKnowledgeSources()
      .then((items) => setSources(Array.isArray(items) ? items : []))
      .catch(() => setFailed(true))
  }, [])

  const toggle = (id) => {
    onChange(value.includes(id) ? value.filter((item) => item !== id) : [...value, id])
  }

  return (
    <div className="knowledge-source-picker">
      <div className="knowledge-source-title">
        <span>引用知识来源（显式授权）</span>
        <span>{value.length ? `已选 ${value.length} 项` : '未选择则不召回'}</span>
      </div>
      {failed ? (
        <div className="knowledge-source-empty">知识来源加载失败，本次将不召回。</div>
      ) : sources.length === 0 ? (
        <div className="knowledge-source-empty">当前租户暂无可用知识文档。</div>
      ) : (
        <div className="knowledge-source-list">
          {sources.map((source) => (
            <label key={source.id} className="knowledge-source-item">
              <input
                type="checkbox"
                checked={value.includes(source.id)}
                disabled={disabled}
                onChange={() => toggle(source.id)}
              />
              <span>{source.title || `文档 ${source.id}`}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}
