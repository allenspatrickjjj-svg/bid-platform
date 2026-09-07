import { useEffect, useState, useCallback } from 'react'
import { PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify } from '../components.jsx'
import { api } from '../api.js'

const TENANT = 1
const CS_LABEL = { aggressive: '激进', balanced: '均衡', conservative: '保守', low_price: '低价', differentiation: '差异化' }

export default function StrategyWorkspace() {
  const [strategies, setStrategies] = useState(null)
  const [tenders, setTenders] = useState([])
  const [showAdd, setShowAdd] = useState(false)
  const [sid, setSid] = useState(null)
  const [swot, setSwot] = useState(null)
  const [swotForm, setSwotForm] = useState(null) // null | 'opportunities' | 'risks' | 'strengths' | 'weaknesses'
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listStrategies(TENANT), api.listTenders(TENANT)])
      .then(([ss, ts]) => { setStrategies(ss); setTenders(ts) })
      .catch((e) => { notify(e.message, 'err'); setStrategies([]) })
  }, [reloadKey])

  const loadSwot = useCallback(async (id) => {
    if (sid === id) { setSid(null); setSwot(null); return }
    setSid(id)
    const s = await api.getStrategySwot(id, TENANT)
    setSwot(s)
  }, [sid])

  if (!strategies) return <div className="empty">加载中…</div>

  const createStrategy = async (form) => {
    const tdr = tenders.find((t) => t.name === form.tender)
    await api.createStrategy(TENANT, { tender_id: tdr?.id, name: form.name, summary: form.summary, competitive_strategy: form.competitive_strategy })
    setShowAdd(false); notify('策略已创建'); reload()
  }

  const addSwot = async (form) => {
    if (swotForm === 'opportunities') await api.addOpportunity(sid, { content: form.content, source: form.source })
    else if (swotForm === 'risks') await api.addRisk(sid, { content: form.content, level: form.level, mitigation: form.mitigation })
    else if (swotForm === 'strengths') await api.addStrength(sid, { content: form.content })
    else if (swotForm === 'weaknesses') await api.addWeakness(sid, { content: form.content })
    setSwotForm(null); notify('已新增'); loadSwot(sid)
  }

  const swotFields = swotForm === 'risks'
    ? [{ key: 'content', label: '风险描述', required: true, type: 'textarea' },
       { key: 'level', label: '等级', type: 'select', options: ['high', 'medium', 'low'], default: 'medium' },
       { key: 'mitigation', label: '应对措施', type: 'textarea' }]
    : swotForm === 'opportunities'
      ? [{ key: 'content', label: '机会描述', required: true, type: 'textarea' }, { key: 'source', label: '来源', placeholder: '如：招标公告' }]
      : [{ key: 'content', label: '描述', required: true, type: 'textarea' }]

  return (
    <>
      <PageTitle
        title="🧭 投标策略中心"
        sub="竞争策略 + SWOT（机会/风险/优势/劣势），承接招标与评分项，为方案编制提供策略输入"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建策略</AddButton>}
      />

      <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(3,1fr)' }}>
        <StatCard label="投标策略" value={strategies.length} icon="🧭" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="当前 SWOT 条目" value={swot ? (swot.opportunities?.length || 0) + (swot.risks?.length || 0) + (swot.strengths?.length || 0) + (swot.weaknesses?.length || 0) : '—'} icon="🔀" bg="var(--ic-neutral)" />
        <StatCard label="差异化策略数" value={strategies.filter((s) => s.competitive_strategy === 'differentiation').length} icon="⭐" bg="var(--ic-green)" tone="down" />
      </div>

      <Panel title="策略列表">
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>策略名称</th><th>招标</th><th>竞争策略</th><th>摘要</th><th>操作</th></tr></thead>
            <tbody>
              {strategies.length === 0 && <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无策略</td></tr>}
              {strategies.map((s) => (
                <tr key={s.id}>
                  <td style={{ fontWeight: 600 }}>{s.name}</td>
                  <td>{tenders.find((t) => t.id === s.tender_id)?.title || s.tender_id}</td>
                  <td><Tag tone="blue">{CS_LABEL[s.competitive_strategy] || s.competitive_strategy}</Tag></td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 280 }}>{s.summary || '—'}</td>
                  <td><button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => loadSwot(s.id)}>{sid === s.id ? '收起' : 'SWOT'}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {swot && (
        <Panel title="SWOT 分析">
          <div className="kpi-grid" style={{ gridTemplateColumns: 'repeat(4,1fr)', marginBottom: 12 }}>
            {[
              ['机会 Opportunities', swot.opportunities, 'opportunities', 'up', 'green'],
              ['风险 Risks', swot.risks, 'risks', 'down', 'red'],
              ['优势 Strengths', swot.strengths, 'strengths', 'up', 'blue'],
              ['劣势 Weaknesses', swot.weaknesses, 'weaknesses', 'down', 'amber'],
            ].map(([label, arr, key, , bg]) => (
              <StatCard key={key} label={label} value={arr?.length || 0} bg={`var(--ic-${bg})`} />
            ))}
          </div>
          {['opportunities', 'risks', 'strengths', 'weaknesses'].map((k) => (
            <div key={k}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', margin: '10px 0 4px' }}>
                <strong style={{ color: 'var(--text-1)' }}>
                  {{ opportunities: '机会', risks: '风险', strengths: '优势', weaknesses: '劣势' }[k]}
                </strong>
                <AddButton onClick={() => setSwotForm(k)}>＋ 新增</AddButton>
              </div>
              {(swot[k] || []).length === 0 && <div className="empty" style={{ padding: 8 }}>暂无</div>}
              {(swot[k] || []).map((it) => (
                <div key={it.id} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
                  {it.content}
                  {k === 'risks' && it.level && <span style={{ marginLeft: 8 }}><Tag tone={it.level === 'high' ? 'red' : it.level === 'medium' ? 'amber' : 'gray'}>{it.level}</Tag></span>}
                  {k === 'risks' && it.mitigation && <div style={{ color: 'var(--text-2)', fontSize: 12.5, marginTop: 2 }}>应对：{it.mitigation}</div>}
                </div>
              ))}
            </div>
          ))}
        </Panel>
      )}

      {showAdd && (
        <FormModal title="新建投标策略" width={560}
          fields={[
            { key: 'name', label: '策略名称', required: true },
            { key: 'tender', label: '所属招标', type: 'select', options: tenders.map((t) => t.name) },
            { key: 'competitive_strategy', label: '竞争策略', type: 'select', options: Object.keys(CS_LABEL), default: 'balanced' },
            { key: 'summary', label: '摘要', type: 'textarea', full: true },
          ]}
          onClose={() => setShowAdd(false)} onSubmit={createStrategy} submitText="创建策略" />
      )}

      {swotForm && (
        <FormModal title={`新增${swotForm === 'risks' ? '风险' : swotForm === 'opportunities' ? '机会' : swotForm === 'strengths' ? '优势' : '劣势'}`} width={560}
          fields={swotFields} onClose={() => setSwotForm(null)} onSubmit={addSwot} />
      )}
    </>
  )
}