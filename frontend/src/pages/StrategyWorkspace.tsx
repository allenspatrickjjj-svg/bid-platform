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
// Phase 12.5a — 策略状态（AI 推荐 ≠ 已批准：approved 只能由人工批准产生）
const STATUS_LABEL: Record<string, string> = { draft: '草稿', submitted: '待评审', approved: '已批准', rejected: '已驳回' }
const STATUS_TONE: Record<string, string> = { draft: 'gray', submitted: 'amber', approved: 'green', rejected: 'red' }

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
  status?: string
}

interface StrategyVersionRow {
  id: number
  version_no: number
  status: string
  note?: string
  created_by?: string
}

interface SwotItem {
  id: number
  content?: string
  level?: string
  mitigation?: string
  source_type?: string
  source_ref?: string
  score_item_id?: number | null
}

interface ScoreCardOption {
  id: number
  name: string
}

interface CapabilityRow {
  id: number
  name: string
  evidence_type?: string
  verified_by?: string
}

interface ScoreItemOption {
  id: number
  name: string
  weight?: number
  target_score?: number | null
  current_score?: number | null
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
  // Phase 12.3 — 评分驱动策略：评分卡 / 评分项选择源
  const [scoreCards, setScoreCards] = useState<ScoreCardOption[]>([])
  const [scoreItems, setScoreItems] = useState<ScoreItemOption[]>([])
  const [selectedCard, setSelectedCard] = useState<number | null>(null)
  // Phase 12.4 — 企业能力（仅「已核实事实能力」可被策略消费）
  const [capabilities, setCapabilities] = useState<CapabilityRow[]>([])
  // Phase 12.5a — 版本快照
  const [versions, setVersions] = useState<StrategyVersionRow[]>([])

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listStrategies(TENANT), api.listTenders(TENANT), api.listScoreCards(TENANT), api.listCapabilities(TENANT)])
      .then(([ss, ts, cs, caps]) => {
        setStrategies(ss as unknown as StrategyRow[])
        setTenders(ts as unknown as TenderOption[])
        setScoreCards(cs as unknown as ScoreCardOption[])
        setCapabilities(caps as unknown as CapabilityRow[])
      })
      .catch((e) => { notify((e as Error).message, 'err'); setStrategies([]) })
  }, [reloadKey])

  const loadVersions = useCallback(async (id: number) => {
    try {
      const vs = await api.listStrategyVersions(id, TENANT)
      setVersions(vs as unknown as StrategyVersionRow[])
    } catch { setVersions([]) }
  }, [])

  const loadSwot = useCallback(async (id: number) => {
    if (sid === id) { setSid(null); setSwot(null); setVersions([]); return }
    setSid(id)
    const s = await api.getStrategySwot(id, TENANT)
    setSwot(s as unknown as SwotData)
    loadVersions(id)
  }, [sid, loadVersions])

  // Phase 12.5a — 提交 / 批准 / 驳回（批准必须带操作者：AI 推荐 ≠ 已批准策略）
  const transition = async (action: 'submit' | 'approve' | 'reject') => {
    if (sid == null) return
    const operator = (window.prompt('操作者标识（批准必填，如 user-1 / boss-1）') || '').trim()
    const note = action === 'submit' ? '提交评审' : action === 'approve' ? '人工批准' : (window.prompt('驳回理由') || '驳回')
    const payload = { tenant_id: TENANT, created_by: operator, ...(action === 'reject' ? { reason: note } : { note }) }
    try {
      if (action === 'submit') await api.submitStrategy(sid, payload)
      else if (action === 'approve') await api.approveStrategy(sid, payload)
      else await api.rejectStrategy(sid, payload)
      notify('状态已更新'); setReload((k) => k + 1); loadVersions(sid)
    } catch (e) { notify((e as Error).message, 'err') }
  }

  // 选中评分卡 → 载入其评分项（供 SWOT 表单关联与一键生成使用）
  const loadScoreItems = useCallback(async (cardId: number) => {
    if (!cardId) { setScoreItems([]); return }
    try {
      const items = await api.listScoreItems(cardId, TENANT)
      setScoreItems(items as unknown as ScoreItemOption[])
    } catch (e) { notify((e as Error).message, 'err'); setScoreItems([]) }
  }, [])

  if (!strategies) return <LoadingBlock />

  const createStrategy = async (form: UnknownRecord) => {
    const tdr = tenders.find((t) => t.name === (form.tender as string))
    await api.createStrategy(TENANT, { tender_id: tdr?.id, name: form.name, summary: form.summary, competitive_strategy: form.competitive_strategy, source_type: form.source_type, source_ref: form.source_ref })
    setShowAdd(false); notify('策略已创建'); reload()
  }

  const addSwot = async (form: UnknownRecord) => {
    if (sid == null) return
    const item = scoreItems.find((i) => i.name === (form.score_item as string))
    const provenance = {
      // 关联了评分项 → 来源自动标注为 score_item（12.2 provenance 的结构化消费）
      source_type: item ? 'score_item' : (form.source_type as string),
      source_ref: (form.source_ref as string) || (item ? `评分项#${item.id} ${item.name}` : ''),
      created_by: '',
      score_item_id: item?.id ?? null,
    }
    if (swotForm === 'opportunities') await api.addOpportunity(sid, { content: form.content, source: form.source, ...provenance })
    else if (swotForm === 'risks') await api.addRisk(sid, { content: form.content, level: form.level, mitigation: form.mitigation, ...provenance })
    else if (swotForm === 'strengths') await api.addStrength(sid, { content: form.content, ...provenance })
    else if (swotForm === 'weaknesses') await api.addWeakness(sid, { content: form.content, ...provenance })
    setSwotForm(null); notify('已新增'); loadSwot(sid)
  }

  // Phase 12.4 — 企业能力 → 优势（仅已核实事实能力；AI 推断由服务端跳过，绝不作为企业事实）
  const generateFromCapabilities = async () => {
    if (sid == null) return
    const res = await api.generateSwotFromCapabilities(sid, { tenant_id: TENANT }) as unknown as { created_count: number; skipped_inference: number; skipped_existing: number }
    notify(`已生成 ${res.created_count} 条能力优势${res.skipped_inference ? `（AI 推断 ${res.skipped_inference} 条未采纳）` : ''}`)
    loadSwot(sid)
  }
  // Phase 12.3 — 评分驱动：按确定性规则（高/低权重 × 达标/失分）一键生成 SWOT
  const generateFromScoreCard = async () => {
    if (sid == null || !selectedCard) { notify('请先选择评分卡', 'err'); return }
    const res = await api.generateSwotFromScoreCard(sid, { tenant_id: TENANT, card_id: selectedCard }) as unknown as { created_count: number; skipped_existing: number }
    notify(`已生成 ${res.created_count} 条${res.skipped_existing ? `（跳过已存在 ${res.skipped_existing} 条）` : ''}`)
    loadSwot(sid)
  }

  // Phase 12.3 — 评分项关联（面板级选卡 → 载入评分项），让 score_item_id 真实落库
  const scoreLinkFields: FormField[] = [
    { key: 'score_item', label: '关联评分项', type: 'select', options: ['', ...scoreItems.map((i) => i.name)], default: '' },
  ]

  const provenanceFields: FormField[] = [
    { key: 'source_type', label: '来源类型', type: 'select', options: Object.keys(SOURCE_LABEL), default: 'human' },
    { key: 'source_ref', label: '来源引用说明', placeholder: '如：招标文件 3.2 节 / KB 文档编号', full: true },
  ]

  const swotFields: FormField[] = swotForm === 'risks'
    ? [{ key: 'content', label: '风险描述', required: true, type: 'textarea' },
       { key: 'level', label: '等级', type: 'select', options: ['high', 'medium', 'low'], default: 'medium' },
       { key: 'mitigation', label: '应对措施', type: 'textarea' },
       ...scoreLinkFields, ...provenanceFields]
    : swotForm === 'opportunities'
      ? [{ key: 'content', label: '机会描述', required: true, type: 'textarea' }, { key: 'source', label: '来源', placeholder: '如：招标公告' },
         ...scoreLinkFields, ...provenanceFields]
      : [{ key: 'content', label: '描述', required: true, type: 'textarea' },
         ...scoreLinkFields, ...provenanceFields]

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
            <thead><tr><th>策略名称</th><th>招标</th><th>竞争策略</th><th>状态</th><th>摘要</th><th>操作</th></tr></thead>
            <tbody>
              {strategies.length === 0 && <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无策略</td></tr>}
              {strategies.map((s) => (
                <tr key={s.id}>
                  <td style={{ fontWeight: 600 }}>{s.name}</td>
                  <td>{tenders.find((t) => t.id === s.tender_id)?.title || s.tender_id}</td>
                  <td><Tag tone="blue">{CS_LABEL[s.competitive_strategy] || s.competitive_strategy}</Tag></td>
                  <td><Tag tone={STATUS_TONE[s.status || 'draft']}>{STATUS_LABEL[s.status || 'draft'] || s.status}</Tag></td>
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
          {/* Phase 12.3 — 评分驱动策略：选评分卡 → 一键生成 / SWOT 表单可关联评分项 */}
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 12, flexWrap: 'wrap' }}>
            <span style={{ color: 'var(--text-2)', fontSize: 12.5 }}>评分来源</span>
            <select value={selectedCard ?? ''} onChange={(e) => { const v = Number(e.target.value) || null; setSelectedCard(v); if (v) loadScoreItems(v) }} style={{ maxWidth: 220 }}>
              <option value="">— 选择评分卡 —</option>
              {scoreCards.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <span style={{ color: 'var(--text-3)', fontSize: 12 }}>已载入 {scoreItems.length} 个评分项</span>
            <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={generateFromScoreCard}>⚡ 从评分项生成 SWOT</button>
            {/* Phase 12.4 — 企业能力：事实能力可消费，AI 推断仅展示不采纳 */}
            <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={generateFromCapabilities}>🧩 从企业能力生成优势</button>
            <span style={{ color: 'var(--text-3)', fontSize: 12 }}>
              企业能力：事实 {capabilities.filter((c) => c.evidence_type === 'human_fact' && c.verified_by).length} / AI 推断{' '}
              {capabilities.filter((c) => c.evidence_type !== 'human_fact' || !c.verified_by).length}（推断不作为企业事实）
            </span>
          </div>
          {/* Phase 12.5a — 状态流转 + 版本快照（append-only） */}
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 12, flexWrap: 'wrap' }}>
            <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => transition('submit')}>📤 提交评审</button>
            <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => transition('approve')}>✅ 人工批准</button>
            <button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => transition('reject')}>⛔ 驳回</button>
            <span style={{ color: 'var(--text-3)', fontSize: 12 }}>
              版本 {versions.length} 个{versions.length ? `（最新 v${versions[versions.length - 1]?.version_no} ${STATUS_LABEL[versions[versions.length - 1]?.status || ''] || ''}）` : ''}
              ；AI 推荐 ≠ 已批准策略
            </span>
          </div>
          {versions.length > 0 && (
            <div style={{ marginBottom: 12, color: 'var(--text-2)', fontSize: 12.5 }}>
              {versions.map((v) => (
                <span key={v.id} style={{ marginRight: 10 }}>
                  <Tag tone={STATUS_TONE[v.status] || 'gray'}>v{v.version_no} {STATUS_LABEL[v.status] || v.status}</Tag>
                  {v.created_by ? ` · ${v.created_by}` : ''}
                </span>
              ))}
            </div>
          )}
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
