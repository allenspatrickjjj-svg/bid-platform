import { useCallback, useEffect, useState } from 'react'
import { PageTitle, Panel, EmptyBlock, LoadingBlock } from '../components'

/**
 * AI 平台配置台 · 知识资产视图（REPAIR-06）
 *
 * 真数据：/api/bid-knowledge/cases（中标案例）、/api/bid-knowledge/failures（未中标案例）。
 * 原先的 mockRecommendations / mockWinningCases / mockFailedCases 全部移除——
 * 无对应后端能力的「AI 推荐」显式标注未接入，不展示任何编造内容。
 */

type Asset = {
  id: number
  type: string
  name: string
  quality_score?: number
  confidence_score?: number
  reuse_count?: number
  lifecycle_status?: string
  human_approval_state?: string
}

type Tab = 'winning' | 'failed' | 'recommend'

const TABS: Array<{ key: Tab; label: string }> = [
  { key: 'winning', label: '历史中标案例' },
  { key: 'failed', label: '未中标案例' },
  { key: 'recommend', label: 'AI 推荐' },
]

const ENDPOINT: Record<Exclude<Tab, 'recommend'>, string> = {
  winning: '/api/bid-knowledge/cases',
  failed: '/api/bid-knowledge/failures',
}

export default function BidAICenter() {
  const [tab, setTab] = useState<Tab>('winning')
  const [rows, setRows] = useState<Asset[]>([])
  const [keyword, setKeyword] = useState('')
  const [search, setSearch] = useState('')
  const [phase, setPhase] = useState<'loading' | 'ready' | 'empty' | 'error' | 'not-implemented'>('loading')
  const [errText, setErrText] = useState('')

  const load = useCallback(async () => {
    if (tab === 'recommend') { setPhase('not-implemented'); setRows([]); return }
    setPhase('loading'); setErrText('')
    try {
      const qs = search ? `?keyword=${encodeURIComponent(search)}` : ''
      const res = await fetch(ENDPOINT[tab] + qs, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem('token')}`,
          'X-Tenant-ID': String(localStorage.getItem('bid.currentTenantId') || '3'),
        },
      })
      if (!res.ok) throw new Error(`加载失败：HTTP ${res.status}`)
      const data = await res.json()
      const list: Asset[] = Array.isArray(data) ? data : (data?.items || [])
      setRows(list)
      setPhase(list.length ? 'ready' : 'empty')
    } catch (e: any) {
      setRows([]); setPhase('error'); setErrText(e?.message || '加载失败')
    }
  }, [tab, search])

  useEffect(() => { void load() }, [load])

  const applyFilter = () => {
    if (keyword !== search) setSearch(keyword)
    else void load()
  }

  return (
    <>
      <PageTitle title="🤖 AI 平台配置台"
                 sub="知识资产视图：中标 / 未中标案例来自知识中心真实接口；推荐能力尚未接入" />

      <Panel title="筛选">
        <div className="form-grid">
          <label className="field">
            <span>关键词</span>
            <input data-testid="ai-keyword" value={keyword} placeholder="案例名称关键词"
                   onChange={(e) => setKeyword(e.target.value)}
                   onKeyDown={(e) => { if (e.key === 'Enter') applyFilter() }} />
          </label>
          <div className="field">
            <span>&nbsp;</span>
            <button className="btn" data-testid="ai-filter" onClick={applyFilter}>筛选</button>
          </div>
          <div className="field">
            <span>&nbsp;</span>
            <button className="btn ghost" data-testid="ai-refresh"
                    onClick={() => void load()} disabled={phase === 'loading'}>刷新</button>
          </div>
        </div>
      </Panel>

      <Panel title="知识资产">
        <div className="tabs" style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          {TABS.map((t) => (
            <button key={t.key} data-testid={`ai-tab-${t.key}`}
                    className={`btn ${tab === t.key ? '' : 'ghost'}`}
                    onClick={() => setTab(t.key)}>{t.label}</button>
          ))}
        </div>

        {phase === 'loading' && <LoadingBlock />}

        {phase === 'not-implemented' && (
          <div data-testid="ai-recommend-not-wired" className="sw-note">
            「AI 推荐」暂无后端服务，本次不展示任何模拟推荐。
            现有可用数据：历史中标案例（/api/bid-knowledge/cases）、未中标案例
            （/api/bid-knowledge/failures）。推荐能力需先定义召回与排序口径。
          </div>
        )}

        {phase === 'error' && (
          <div data-testid="ai-error" className="sw-note" style={{ borderColor: 'var(--danger,#d9534f)' }}>
            加载失败：{errText}
            <button className="btn" style={{ marginLeft: 8 }} onClick={() => void load()}>重试</button>
          </div>
        )}

        {phase === 'empty' && (
          <EmptyBlock>
            暂无{tab === 'winning' ? '中标' : '未中标'}案例{search ? `（关键词：${search}）` : ''}
          </EmptyBlock>
        )}

        {phase === 'ready' && (
          <div className="sw-scroll">
            <table data-testid="ai-cases">
              <thead>
                <tr><th>#</th><th>名称</th><th>类型</th><th>状态</th>
                  <th>质量分</th><th>置信度</th><th>复用次数</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.type}-${r.id}`}>
                    <td>{r.id}</td>
                    <td>{r.name}</td>
                    <td>{r.type}</td>
                    <td>{r.lifecycle_status || r.human_approval_state || '—'}</td>
                    <td>{r.quality_score ?? '—'}</td>
                    <td>{r.confidence_score ?? '—'}</td>
                    <td>{r.reuse_count ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="sw-tools" style={{ marginTop: 10 }}>
          <button className="btn ghost" disabled title="知识资产写接口尚未接入">
            新增案例
          </button>
          <button className="btn ghost" disabled title="推荐服务尚未接入">
            新增推荐
          </button>
          <span className="sw-note">
            以上两个入口暂不可用：缺写接口 / 推荐服务，避免出现"点了没反应"的假按钮。
          </span>
        </div>
      </Panel>
    </>
  )
}
