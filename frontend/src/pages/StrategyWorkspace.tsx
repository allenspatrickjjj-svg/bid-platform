import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock, type FormField,
} from '../components'
import { api, type UnknownRecord } from '../api'

const TENANT = 1
const CS_LABEL: Record<string, string> = { aggressive: '激进', balanced: '均衡', conservative: '保守', low_price: '低价', differentiation: '差异化' }
// Phase 12.2 — Strategy Provenance：来源类型（与后端 SOURCE_TYPES 对齐）
const SOURCE_LABEL: Record<string, string> = { human: '人工录入', tender_analysis: '招标分析', score_item: '评分项', capability: '企业能力', knowledge: '知识库', ai_recommendation: 'AI 推荐' }

type SwotKey = 'opportunities' | 'risks' | 'strengths' | 'weaknesses'

interface TenderOption {
  id: number
  name: string
  title?: string
}

interface StrategyRow {
  id: number
  name?: string
  tender_id?: number
  competitive_strategy: string
  summary?: string
}

interface SwotItem {
  id: number
  content?: string
  level?: string
  mitigation?: string
  source_type?: string
  source_ref?: string
}

interface SwotData {
  opportunities?: SwotItem[]
  risks?: SwotItem[]
  strengths?: SwotItem[]
  weaknesses?: SwotItem[]
}

export default function StrategyWorkspace() {
  const [strategies, setStrategies] = useState<StrategyRow[] | null>(null)
  const [tenders, setTenders] = useState<TenderOption[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [sid, setSid] = useState<number | null>(null)
  const [swot, setSwot] = useState<SwotData | null>(null)
  const [swotForm, setSwotForm] = useState<SwotKey | null>(null)
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listStrategies(TENANT), api.listTenders(TENANT)])
      .then(([ss, ts]) => {
        setStrategies(ss as unknown as StrategyRow[])
        setTenders(ts as unknown as TenderOption[])
      })
      .catch((e) => { notify((e as Error).message, 'err'); setStrategies([]) })
  }, [reloadKey])

  const loadSwot = useCallback(async (id: number) => {
    if (sid === id) { setSid(null); setSwot(null); return }
    setSid(id)
    const s = await api.getStrategySwot(id, TENANT)
    setSwot(s as unknown as SwotData)
  }, [sid])

  if (!strategies) return <LoadingBlock />

  const createStrategy = async (form: UnknownRecord) => {
    const tdr = tenders.find((t) => t.name === (form.tender as string))
    await api.createStrategy(TENANT, { tender_id: tdr?.id, name: form.name, summary: form.summary, competitive_strategy: form.competitive_strategy, source_type: form.source_type, source_ref: form.source_ref })
    setShowAdd(false); notify('策略已创建'); reload()
  }

  const addSwot = async (form: UnknownRecord) => {
    if (sid == null) return
    const provenance = { source_type: form.source_type as string, source_ref: (form.source_ref as string) || '', created_by: '' }
    if (swotForm === 'opportunities') await api.addOpportunity(sid, { content: form.content, source: form.source, ...provenance })
    else if (swotForm === 'risks') await api.addRisk(sid, { content: form.content, level: form.level, mitigation: form.mitigation, ...provenance })
    else if (swotForm === 'strengths') await api.addStrength(sid, { content: form.content, ...provenance })
    else if (swotForm === 'weaknesses') await api.addWeakness(sid, { content: form.content, ...provenance })
    setSwotForm(null); notify('已新增'); loadSwot(sid)
  }

  const provenanceFields: FormField[] = [
    { key: 'source_type', label: '来源类型', type: 'select', options: Object.keys(SOURCE_LABEL), default: 'human' },
    { key: 'source_ref', label: '来源引用说明', placeholder: '如：招标文件 3.2 节 / KB 文档编号', full: true },
  ]

  const swotFields: FormField[] = swotForm === 'risks'
    ? [{ key: 'content', label: '风险描述', required: true, type: 'textarea' },
       { key: 'level', label: '等级', type: 'select', options: ['high', 'medium', 'low'], default: 'medium' },
       { key: 'mitigation', label: '应对措施', type: 'textarea' },
       ...provenanceFields]
    : swotForm === 'opportunities'
      ? [{ key: 'content', label: '机会描述', required: true, type: 'textarea' }, { key: 'source', label: '来源', placeholder: '如：招标公告' },
         ...provenanceFields]
      : [{ key: 'content', label: '描述', required: true, type: 'textarea' },
         ...provenanceFields]

  const swotMeta: [string, SwotItem[] | undefined, SwotKey, string, string][] = [
    ['机会 Opportunities', swot?.opportunities, 'opportunities', 'up', 'green'],
    ['风险 Risks', swot?.risks, 'risks', 'down', 'red'],
    ['优势 Strengths', swot?.strengths, 'strengths', 'up', 'blue'],
    ['劣势 Weaknesses', swot?.weaknesses, 'weaknesses', 'down', 'amber'],
  ]
  const swotKeys: SwotKey[] = ['opportunities', 'risks', 'strengths', 'weaknesses']
  const swotLabel: Record<SwotKey, string> = { opportunities: '机会', risks: '风险', strengths: '优势', weaknesses: '劣势' }

  return (
    <>
      <PageTitle
        title="🧭 投标策略中心"
        sub="竞争策略 + SWOT（机会/风险/优势/劣势），承接招标与评分项，为方案编制提供策略输入"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建策略</AddButton>}
      />

      <StatGrid cols={3}>
        <StatCard label="投标策略" value={strategies.length} icon="🧭" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="当前 SWOT 条目" value={swot ? (swot.opportunities?.length || 0) + (swot.risks?.length || 0) + (swot.strengths?.length || 0) + (swot.weaknesses?.length || 0) : '—'} icon="🔀" bg="var(--ic-neutral)" />
        <StatCard label="差异化策略数" value={strategies.filter((s) => s.competitive_strategy === 'differentiation').length} icon="⭐" bg="var(--ic-green)" tone="down" />
      </StatGrid>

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
          <StatGrid cols={4} style={{ marginBottom: 12 }}>
            {swotMeta.map(([label, arr, key, , bg]) => (
              <StatCard key={key} label={label} value={arr?.length || 0} bg={`var(--ic-${bg})`} />
            ))}
          </StatGrid>
          {swotKeys.map((k) => (
            <div key={k}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', margin: '10px 0 4px' }}>
                <strong style={{ color: 'var(--text-1)' }}>{swotLabel[k]}</strong>
                <AddButton onClick={() => setSwotForm(k)}>＋ 新增</AddButton>
              </div>
              {(swot[k] || []).length === 0 && <EmptyBlock compact>暂无</EmptyBlock>}
              {(swot[k] || []).map((it) => (
                <div key={it.id} style={{ padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
                  {it.content}
                  {k === 'risks' && it.level && <span style={{ marginLeft: 8 }}><Tag tone={it.level === 'high' ? 'red' : it.level === 'medium' ? 'amber' : 'gray'}>{it.level}</Tag></span>}
                  {it.source_type && it.source_type !== 'human' && <span style={{ marginLeft: 8 }}><Tag tone="purple">{SOURCE_LABEL[it.source_type] || it.source_type}</Tag></span>}
                  {it.source_ref && <span style={{ marginLeft: 6, color: 'var(--text-2)', fontSize: 12 }}>（{it.source_ref}）</span>}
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
            ...provenanceFields,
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
