import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from './api.js'
import { EmptyBlock } from './components.jsx'

// 结果分组：路由映射（带 ?project= 深链预选对应页面）
const GROUPS = [
  { key: 'projects', label: '项目', icon: '📁', route: (r) => `/project/${r.id}` },
  { key: 'products', label: '产品', icon: '📦', route: (r) => `/cost?project=${r.project_id}` },
  { key: 'specs', label: '技术指标', icon: '📐', route: (r) => `/sourcing?project=${r.project_id}` },
  { key: 'scores', label: '评分点', icon: '🎯', route: (r) => `/scores?project=${r.project_id}` },
  { key: 'inquiries', label: '问询函', icon: '✉️', route: (r) => `/inquiries?project=${r.project_id}` },
]

const textOf = (g, it) => {
  switch (g.key) {
    case 'projects': return it.name
    case 'products': return `${it.name}（${it.brand} ${it.model}）`
    case 'specs': return `${it.spec_name}：${it.requirement_value || '—'} → ${it.our_value || '—'}`
    case 'scores': return it.name
    case 'inquiries': return it.question
    default: return ''
  }
}

const subOf = (g, it) => {
  switch (g.key) {
    case 'projects': return [it.project_code, it.tenderer, it.stage].filter(Boolean).join(' · ')
    case 'products': return `${it.project_name} · ${it.category} · ${it.manufacturer}`
    case 'specs': return `${it.product_name} · ${it.project_name}`
    case 'scores': return `${it.project_name} · ${it.category}`
    case 'inquiries': return `${it.project_name} · ${it.status}`
    default: return ''
  }
}

export default function GlobalSearch() {
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [res, setRes] = useState(null)
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [active, setActive] = useState(-1)
  const inputRef = useRef(null)
  const timer = useRef(null)

  // 防抖检索
  useEffect(() => {
    clearTimeout(timer.current)
    const kw = q.trim()
    if (!kw) { setRes(null); setOpen(false); setLoading(false); return }
    setLoading(true)
    timer.current = setTimeout(async () => {
      try {
        const r = await api.search(kw)
        setRes(r)
        setOpen(true)
        setActive(-1)
      } catch (e) {
        console.error(e)
      } finally {
        setLoading(false)
      }
    }, 180)
    return () => clearTimeout(timer.current)
  }, [q])

  // ⌘K / Ctrl+K 聚焦
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        inputRef.current?.focus()
        inputRef.current?.select()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // 展开的扁平结果列表（键盘上下导航用）
  const flat = []
  if (res) GROUPS.forEach((g) => (res[g.key] || []).forEach((it) => flat.push({ g, it })))

  const go = (g, it) => {
    setQ(''); setRes(null); setOpen(false)
    navigate(g.route(it))
  }

  const onKeyDown = (e) => {
    if (e.key === 'Escape') { setOpen(false); inputRef.current?.blur() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, flat.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)) }
    else if (e.key === 'Enter') {
      if (active >= 0 && flat[active]) { const { g, it } = flat[active]; go(g, it) }
    }
  }

  let idx = -1

  return (
    <div className="search-wrap">
      <div className="search">
        <span>🔎</span>
        <input
          ref={inputRef}
          value={q}
          placeholder="搜索项目 / 产品 / 型号 / 技术指标 / 评分点 / 问询函…"
          onChange={(e) => setQ(e.target.value)}
          onFocus={() => res && setOpen(true)}
          onKeyDown={onKeyDown}
        />
        {loading && <span className="spin dark" />}
        {!q && !loading && <span className="kbd">⌘K</span>}
      </div>

      {open && (
        <div className="search-pop">
          {flat.length === 0 && !loading ? (
            <EmptyBlock style={{ padding: 26 }}>未找到与「{q}」相关的记录</EmptyBlock>
          ) : (
            GROUPS.map((g) => {
              const rows = (res?.[g.key] || [])
              if (rows.length === 0) return null
              return (
                <div className="search-group" key={g.key}>
                  <div className="sg-label">{g.icon} {g.label}<span className="sg-count">{rows.length}</span></div>
                  {rows.map((it) => {
                    idx += 1
                    const i = idx
                    return (
                      <div
                        key={`${g.key}-${it.id}`}
                        className={`search-item ${active === i ? 'active' : ''}`}
                        onMouseEnter={() => setActive(i)}
                        onClick={() => go(g, it)}
                      >
                        <div className="si-t">{textOf(g, it)}</div>
                        <div className="si-s">{subOf(g, it)}</div>
                      </div>
                    )
                  })}
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}
