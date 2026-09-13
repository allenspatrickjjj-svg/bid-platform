import { useEffect, useState, useCallback } from 'react'
import {
  PageTitle, Panel, Tag, StatCard, FormModal, AddButton, notify,
  StatGrid, EmptyBlock, LoadingBlock,
} from '../components'
import { api, type UnknownRecord } from '../api'

const TENANT = 1

interface TenderOption {
  id: number
  name: string
  title?: string
}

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
  max_score: number
  current_score?: number | null
}

interface WeightedData {
  weighted_total?: number
}

export default function ScoringWorkspace() {
  const [cards, setCards] = useState<ScoreCardRow[] | null>(null)
  const [tenders, setTenders] = useState<TenderOption[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [cardId, setCardId] = useState<number | null>(null)
  const [items, setItems] = useState<ScoreItemRow[]>([])
  const [weighted, setWeighted] = useState<WeightedData | null>(null)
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

  const loadCard = useCallback(async (cid: number) => {
    if (cardId === cid) { setCardId(null); setItems([]); setWeighted(null); return }
    setCardId(cid)
    const [its, w] = await Promise.all([api.listScoreItems(cid, TENANT), api.getWeighted(cid, TENANT)])
    setItems(its as unknown as ScoreItemRow[])
    setWeighted(w as unknown as WeightedData)
  }, [cardId])

  if (!cards) return <LoadingBlock />

  const createCard = async (form: UnknownRecord) => {
    const tdr = tenders.find((t) => t.name === (form.tender as string))
    await api.createScoreCard(TENANT, { tender_id: tdr?.id, name: form.name, total_score: Number(form.total_score) || 100 })
    setShowAdd(false); notify('评分卡已创建'); reload()
  }
  const createItem = async (form: UnknownRecord) => {
    if (cardId == null) return
    await api.createScoreItem(cardId, { name: form.name, category: form.category, weight: Number(form.weight) || 0, max_score: Number(form.max_score) || 0 })
    setItemForm(false); notify('评分项已新增'); loadCard(cardId)
  }
  const setScore = async (item: ScoreItemRow) => {
    if (cardId == null) return
    const v = window.prompt(`设置「${item.name}」的 AI 推荐分（0-${item.max_score}）`, String(item.current_score ?? ''))
    if (v == null) return
    await api.updateScoreItem(item.id, { current_score: Number(v) })
    notify('评分已更新'); loadCard(cardId)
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
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>评分卡名称</th><th>招标</th><th>总分</th><th>说明</th><th>操作</th></tr></thead>
            <tbody>
              {cards.length === 0 && <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--text-2)', padding: 28 }}>暂无评分卡</td></tr>}
              {cards.map((card) => (
                <tr key={card.id}>
                  <td style={{ fontWeight: 600 }}>{card.name}</td>
                  <td>{tenders.find((t) => t.id === card.tender_id)?.title || card.tender_id}</td>
                  <td>{card.total_score}</td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 260 }}>{card.description || '—'}</td>
                  <td><button className="btn ghost" style={{ padding: '3px 12px' }} onClick={() => loadCard(card.id)}>{cardId === card.id ? '收起' : '评分项'}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {cardId && (
        <Panel title={`评分项（${items.length}）`} extra={<AddButton onClick={() => setItemForm(true)}>＋ 评分项</AddButton>}>
          {items.length === 0 && <EmptyBlock>暂无评分项</EmptyBlock>}
          <div style={{ overflowX: 'auto' }}>
            <table>
              <thead><tr><th>评分项</th><th>类别</th><th>权重</th><th>满分</th><th>AI推荐分</th><th>加权</th><th>操作</th></tr></thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.id}>
                    <td style={{ fontWeight: 600 }}>{it.name}</td>
                    <td><Tag tone="blue">{it.category}</Tag></td>
                    <td>{it.weight}</td>
                    <td>{it.max_score}</td>
                    <td>{it.current_score ?? '—'}</td>
                    <td>{it.current_score != null ? (it.current_score * it.weight).toFixed(2) : '—'}</td>
                    <td><button className="btn ghost" style={{ padding: '3px 10px' }} onClick={() => setScore(it)}>评分</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {weighted && <div style={{ marginTop: 12, color: 'var(--text-2)' }}>加权总分：<strong style={{ color: 'var(--primary)' }}>{weighted.weighted_total}</strong></div>}
        </Panel>
      )}

      {showAdd && (
        <FormModal title="新建评分卡" width={560}
          fields={[
            { key: 'name', label: '评分卡名称', required: true },
            { key: 'tender', label: '所属招标', type: 'select', options: tenders.map((t) => t.name) },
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
            { key: 'weight', label: '权重（0-1）', type: 'number', default: 0 },
            { key: 'max_score', label: '满分', type: 'number', default: 0 },
          ]}
          onClose={() => setItemForm(false)} onSubmit={createItem} submitText="新增评分项" />
      )}
    </>
  )
}
