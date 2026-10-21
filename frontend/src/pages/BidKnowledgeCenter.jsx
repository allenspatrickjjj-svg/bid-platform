import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { PageTitle, Panel, LoadingBlock, EmptyBlock, Tag } from '../components'

/**
 * 投标知识资产中心 —— 消费 canonical 知识资产接口（/api/bid-knowledge/*）。
 *
 * 交付口径（2026-10-21）：原实现为**纯静态演示页**——整页无任何接口调用，
 * 案例/金额/得分（如「智慧园区综合管控平台 ¥280万 得分 92」）全部写死，
 * 与真实数据无关，属伪造数据，正式使用会严重误导。现改为读取服务端权威：
 * 无数据即显示空态，绝不展示任何写死的示例内容。
 */

const TABS = [
  { key: 'cases', label: '中标案例库', path: '/api/bid-knowledge/cases' },
  { key: 'failures', label: '未中标案例库', path: '/api/bid-knowledge/failures' },
  { key: 'templates', label: '方案模板库', path: '/api/bid-knowledge/templates' },
  { key: 'products', label: '产品指标库', path: '/api/bid-knowledge/products' },
]

export default function BidKnowledgeCenter() {
  const [activeTab, setActiveTab] = useState('cases')
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const tab = TABS.find((t) => t.key === activeTab) || TABS[0]

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    api
      .get(tab.path)
      .then((rows) => {
        if (cancelled) return
        setItems(Array.isArray(rows) ? rows : [])
      })
      .catch((e) => {
        if (cancelled) return
        setItems([])
        setError(e instanceof Error ? e.message : '加载失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [tab.path])

  return (
    <div>
      <PageTitle
        title="投标知识资产中心"
        sub="案例库 / 未中标案例库 / 方案模板库 / 产品指标库 · 数据来自 canonical 知识资产服务"
      />

      <Panel title={tab.label} extra={<Tag tone="gray">{items.length} 条</Tag>}>
        <div className="kb-tabs">
          {TABS.map((t) => (
            <button
              key={t.key}
              className={`kb-tab${t.key === activeTab ? ' on' : ''}`}
              onClick={() => setActiveTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {loading && <LoadingBlock />}
        {!loading && error && <EmptyBlock>加载失败：{error}</EmptyBlock>}
        {!loading && !error && items.length === 0 && (
          <EmptyBlock>
            暂无{tab.label}数据。知识资产需经「人工确认（Human Accept）」沉淀流程产生，
            AI 不得自行写入或伪造。
          </EmptyBlock>
        )}
        {!loading && !error && items.length > 0 && (
          <table className="tbl">
            <thead>
              <tr>
                <th>名称</th>
                <th>类型</th>
                <th>状态</th>
                <th>质量分</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, i) => (
                <tr key={it.id ?? i}>
                  <td>{it.title ?? it.name ?? `资产 #${it.id ?? i}`}</td>
                  <td>{it.asset_type ?? it.type ?? '—'}</td>
                  <td>{it.status ?? '—'}</td>
                  <td>{it.quality_score ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  )
}
