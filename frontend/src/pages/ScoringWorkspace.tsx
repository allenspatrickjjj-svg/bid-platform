import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock,
} from '../components'
import { api, defaultTenant, type UnknownRecord } from '../api'

const TENANT = defaultTenant()

interface TenderOption {
  id: number
  name?: string
  title?: string
}

const tenderLabel = (t: TenderOption) => t.title ?? t.name ?? `招标#${t.id}`

interface ScoreCardRow {
  id: number
  name?: string
  tender_id?: number
  total_score?: number
  description?: string
}

interface ScoreItemRow {
  id: number
  name?: string
  category?: string
  weight: number
  points?: number
  max_score: number
  current_score?: number | null
}

interface WeightedData {
  weighted_total?: number
}

/** 归一化权重 → 业务分值（12 分显示为 12，不是 0.12）。 */
function formatPoints(weight: unknown): string {
  const n = Number(weight)
  if (!Number.isFinite(n)) return '—'
  const pts = Math.round(n * 10000) / 100
  return Number.isInteger(pts) ? String(pts) : pts.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

export default function ScoringWorkspace() {
  const [cards, setCards] = useState<ScoreCardRow[] | null>(null)
  const [tenders, setTenders] = useState<TenderOption[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [cardId, setCardId] = useState<number | null>(null)
  const [items, setItems] = useState<ScoreItemRow[]>([])
  const [weighted, setWeighted] = useState<WeightedData | null>(null)
  const [completeness, setCompleteness] = useState<{
    expected_total: number; actual_total: number; delta: number
    complete: boolean; status: string
  } | null>(null)
  const [itemForm, setItemForm] = useState(false)
  const [reloadKey, setReload] = useState(0)

  const reload = useCallback(() => setReload((k) => k + 1), [])

  useEffect(() => {
    Promise.all([api.listScoreCards(TENANT), api.listTenders(TENANT)])
      .then(([cs, ts]) => {
        setCards(cs as unknown as ScoreCardRow[])
        setTenders(ts as unknown as TenderOption[])
      })
      .catch((e) => { notify((e as Error).message, 'err'); setCards([]) })
  }, [reloadKey])

  // 拉取并刷新指定卡的评分项与加权分（不做收起/展开 toggle）。
  const refreshItems = useCallback(async (cid: number) => {
    const [its, w] = await Promise.all([api.listScoreItems(cid, TENANT), api.getWeighted(cid, TENANT)])
    setItems(its as unknown as ScoreItemRow[])
    setWeighted(w as unknown as WeightedData)
    try {
      setCompleteness(await api.scoreCardCompleteness(cid))
    } catch {
      setCompleteness(null)
    }
  }, [])

  const loadCard = useCallback(async (cid: number) => {
    if (cardId === cid) { setCardId(null); setItems([]); setWeighted(null); return }
    setCardId(cid)
    await refreshItems(cid)
  }, [cardId, refreshItems])

  if (!cards) return <LoadingBlock />

  const createCard = async (form: UnknownRecord) => {
    const tdr = tenders.find((t) => tenderLabel(t) === (form.tender as string))
    await api.createScoreCard(TENANT, { tender_id: tdr?.id, name: form.name, total_score: Number(form.total_score) || 100 })
    setShowAdd(false); notify('评分卡已创建'); reload()
  }
  const createItem = async (form: UnknownRecord) => {
    if (cardId == null) return
    // 业务输入的是分值（0~100），服务端按 Decimal 换算成归一化权重
    await api.createScoreItem(cardId, {
      name: form.name, category: form.category, points: Number(form.points) || 0,
      max_score: Number(form.max_score) || 0,
    })
    setItemForm(false); notify('评分项已新增'); await refreshItems(cardId)
  }
  const setScore = async (item: ScoreItemRow) => {
    if (cardId == null) return
    const v = window.prompt(`设置「${item.name}」的 AI 推荐分（0-${item.max_score}）`, String(item.current_score ?? ''))
    if (v == null) return
    await api.updateScoreItem(item.id, { current_score: Number(v) })
    notify('评分已更新'); await refreshItems(cardId)
  }

  return (
    <>
      <PageTitle
        title="📊 评分拆解中心"
        sub="评分卡 / 评分项 / 权重 / 证明材料，AI 推荐分口径；最终确认走方案工作台人工环节"
        extra={<AddButton onClick={() => setShowAdd(true)}>＋ 新建评分卡</AddButton>}
      />

      <StatGrid cols={3}>
        <StatCard label="评分卡" value={cards.length} icon="📊" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="评分项" value={items.length} icon="🔢" bg="var(--ic-neutral)" />
        <StatCard label="当前卡加权分" value={weighted ? weighted.weighted_total : '—'} icon="🎯" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      <Panel title="评分卡列表">
        <div className="sw-scroll">
          <table>
            <thead><tr><th>评分卡名称</th><th>招标</th><th>总分</th><th>说明</th><th>操作</th></tr></thead>
            <tbody>
              {cards.length === 0 && <tr><td colSpan={5} className="sw-empty">暂无评分卡</td></tr>}
              {cards.map((card) => (
                <tr key={card.id}>
                  <td className="sw-strong">{card.name}</td>
                  <td>{(() => { const t = tenders.find((x) => x.id === card.tender_id); return t ? tenderLabel(t) : card.tender_id })()}</td>
                  <td>{card.total_score}</td>
                  <td className="sw-muted-clip">{card.description || '—'}</td>
                  <td><button className="btn ghost sw-btn-sm"  onClick={() => loadCard(card.id)}>{cardId === card.id ? '收起' : '评分项'}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {cardId && (
        <Panel title={`评分项（${items.length}）`}
          extra={
            <div className="sw-tools">
              {completeness && (
                <span data-testid="score-total" className="sw-note">
                  分值合计 <strong>{completeness.actual_total}</strong> / 目标 {completeness.expected_total}
                  {completeness.complete
                    ? '（完整）'
                    : `（差 ${completeness.expected_total - completeness.actual_total} 分）`}
                </span>
              )}
              <button className="btn ghost" data-testid="score-confirm" disabled={!completeness?.complete}
                onClick={async () => {
                  try {
                    await api.confirmScoreCard(cardId)
                    notify('评分矩阵已正式确认')
                    const c = await api.scoreCardCompleteness(cardId)
                    setCompleteness(c)
                  } catch (e) {
                    const msg = e instanceof Error ? e.message : ''
                    notify(/TOTAL_MISMATCH|不一致/.test(msg) ? '分值合计与总分不一致，无法确认' : (msg || '确认失败'), 'err')
                  }
                }}>确认矩阵</button>
              <AddButton onClick={() => setItemForm(true)}>＋ 评分项</AddButton>
            </div>
          }>
          {items.length === 0 && <EmptyBlock>暂无评分项</EmptyBlock>}
          <div className="sw-scroll">
            <table>
              <thead><tr><th>评分项</th><th>类别</th><th>分值</th><th>满分</th><th>AI推荐分</th><th>加权</th><th>操作</th></tr></thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.id}>
                    <td className="sw-strong">{it.name}</td>
                    <td><Tag tone="blue">{it.category}</Tag></td>
                    {/* 业务人员看「分值」，不看归一化权重 */}
                    <td data-testid={`score-points-${it.id}`}>{formatPoints(it.weight)}</td>
                    <td>{it.max_score}</td>
                    <td>{it.current_score ?? '—'}</td>
                    <td>{it.current_score != null ? (it.current_score * it.weight).toFixed(2) : '—'}</td>
                    <td><button className="btn ghost sw-btn-xs"  onClick={() => setScore(it)}>评分</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {weighted && <div className="sw-note">加权总分：<strong className="sw-link">{weighted.weighted_total}</strong></div>}
        </Panel>
      )}

      {showAdd && (
        <FormModal title="新建评分卡" width={560}
          fields={[
            { key: 'name', label: '评分卡名称', required: true },
            { key: 'tender', label: '所属招标', type: 'select', options: tenders.map(tenderLabel) },
            { key: 'total_score', label: '总分', type: 'number', default: 100 },
            { key: 'description', label: '说明', type: 'textarea', full: true },
          ]}
          onClose={() => setShowAdd(false)} onSubmit={createCard} submitText="创建评分卡" />
      )}

      {itemForm && (
        <FormModal title="新增评分项" width={560}
          fields={[
            { key: 'name', label: '评分项名称', required: true },
            { key: 'category', label: '类别', type: 'select', options: ['technical', 'business', 'qualification', 'price', 'service'], default: 'technical' },
            // 只让业务填「分值」；权重由服务端按 Decimal 换算，不再人工计算
            { key: 'points', label: '分值（0-100，如 12 / 4.5 / 22.5）',
              type: 'number', default: 0, required: true },
            { key: 'max_score', label: '满分', type: 'number', default: 0 },
          ]}
          onClose={() => setItemForm(false)} onSubmit={createItem} submitText="新增评分项" />
      )}
    </>
  )
}
