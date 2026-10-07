import { useCallback, useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, EmptyBlock, LoadingBlock, notify,
} from '../components'
import { api, defaultTenant, type UnknownRecord } from '../api'

/* ------------------------------------------------------------------
 * Phase 37 — 商务条款中心（/commercial）
 *
 * 最小 canonical 商务域：per tender 一个逻辑商务条款，状态机
 * DRAFT → SUBMITTED → APPROVED。
 *
 * 红线（与 R1 §9–§20 一致）：
 * - 租户经 query/body tenant_id 传递；服务端 fail-closed 解析；
 * - 批准服务端身份派生（AI 不得直接批准）；前端必须以真实 window.prompt
 *   让人工输入操作者方可触发批准（不得自动批准）；
 * - APPROVED 后任何内容变更被服务端 DENIED（409）。
 * ------------------------------------------------------------------ */

interface CanonicalTender {
  tender_id: number
  code?: string | null
  title?: string | null
}

interface CommercialTerm {
  id: number
  tenant_id: number
  tender_id: number
  name?: string | null
  status: string
  payment?: string | null
  delivery?: string | null
  warranty?: string | null
  risk?: string | null
  note?: string | null
  created_by?: string | null
  approved_by?: string | null
  created_at?: string | null
  approved_at?: string | null
  digest?: string | null
}

const STATUS_LABEL: Record<string, string> = {
  DRAFT: '草稿',
  SUBMITTED: '已提交',
  APPROVED: '已批准',
}

const STATUS_TONE: Record<string, 'blue' | 'amber' | 'green' | 'red' | 'gray'> = {
  DRAFT: 'blue',
  SUBMITTED: 'amber',
  APPROVED: 'green',
}

const FIELD_META: Array<{ key: keyof CommercialTerm; label: string; placeholder: string; required?: boolean }> = [
  { key: 'name', label: '条款名称', placeholder: '如：标准商务条款包', required: true },
  { key: 'payment', label: '付款条件', placeholder: '如：合同签订后预付30%，验收后付60%，质保金10%' },
  { key: 'delivery', label: '交付与工期', placeholder: '如：中标后30个日历日内交付' },
  { key: 'warranty', label: '质保与售后', placeholder: '如：整机质保2年，7×24 响应' },
  { key: 'risk', label: '商务风险', placeholder: '如：汇率波动、尾款回收风险' },
  { key: 'note', label: '其他说明', placeholder: '补充说明（选填）' },
]

const pageStyle: React.CSSProperties = { padding: '16px', maxWidth: 960, margin: '0 auto' }
const formStyle: React.CSSProperties = { display: 'grid', gap: 14 }
const labelStyle: React.CSSProperties = { fontWeight: 600, marginBottom: 4, display: 'block' }
const inputStyle: React.CSSProperties = {
  width: '100%', padding: '10px 12px', borderRadius: 8, border: '1px solid #d0d7de',
  background: '#fff', fontSize: 14, boxSizing: 'border-box',
}
const btnBase: React.CSSProperties = {
  padding: '10px 18px', borderRadius: 8, border: 'none', cursor: 'pointer',
  fontSize: 14, fontWeight: 600, color: '#fff',
}
const rowStyle: React.CSSProperties = { display: 'flex', gap: 12, marginTop: 8, flexWrap: 'wrap' }

export default function CommercialCenter() {
  const [tenders, setTenders] = useState<CanonicalTender[]>([])
  const [selectedTenderId, setSelectedTenderId] = useState<number | null>(null)
  const [term, setTerm] = useState<CommercialTerm | null>(null)
  const [form, setForm] = useState<UnknownRecord>({})
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const loadTenders = useCallback(async () => {
    const tenant = defaultTenant()
    try {
      const data = await api.listCanonicalTenders(tenant) as { tenders?: CanonicalTender[] } | CanonicalTender[]
      const list = Array.isArray(data) ? data : (data.tenders || [])
      setTenders(list)
      if (list.length && selectedTenderId == null) {
        const first = list[0]
        if (first) setSelectedTenderId(first.tender_id)
      }
    } catch (e) {
      setError((e as Error).message || '招标列表加载失败')
    } finally {
      setLoading(false)
    }
  }, [selectedTenderId])

  const loadTerm = useCallback(async (tenderId: number) => {
    const tenant = defaultTenant()
    setBusy(true)
    setError('')
    try {
      const data = await api.getCommercialTerm(tenderId, tenant) as CommercialTerm
      setTerm(data)
      setForm({
        name: data.name ?? '',
        payment: data.payment ?? '',
        delivery: data.delivery ?? '',
        warranty: data.warranty ?? '',
        risk: data.risk ?? '',
        note: data.note ?? '',
      })
    } catch (e) {
      // 404 = 尚未创建商务条款 → 进入新建/编辑态
      if (String((e as Error).message).includes('404')) {
        setTerm(null)
        setForm({ name: '', payment: '', delivery: '', warranty: '', risk: '', note: '' })
        setError('')
      } else {
        setError((e as Error).message || '商务条款加载失败')
      }
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => { loadTenders() }, [loadTenders])

  useEffect(() => {
    if (selectedTenderId != null) loadTerm(selectedTenderId)
  }, [selectedTenderId, loadTerm])

  const onSelectTender = (e: React.ChangeEvent<HTMLSelectElement>) => {
    setSelectedTenderId(Number(e.target.value))
  }

  const setField = (key: string, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }))

  const handleSave = async () => {
    if (selectedTenderId == null) return
    const tenant = defaultTenant()
    setBusy(true); setError('')
    try {
      const data = await api.saveCommercialTerm(selectedTenderId, form, tenant) as CommercialTerm
      setTerm(data)
      notify('商务条款已保存（草稿）', 'ok')
      await loadTerm(selectedTenderId)
    } catch (e) {
      setError((e as Error).message || '保存失败')
    } finally { setBusy(false) }
  }

  const handleSubmit = async () => {
    if (!term) return
    const tenant = defaultTenant()
    setBusy(true); setError('')
    try {
      const data = await api.submitCommercialTerm(term.id, tenant) as CommercialTerm
      setTerm(data)
      notify('商务条款已提交', 'ok')
      await loadTerm(selectedTenderId!)
    } catch (e) {
      setError((e as Error).message || '提交失败')
    } finally { setBusy(false) }
  }

  const handleApprove = async () => {
    if (!term) return
    // 红线：批准必须真实人工触发（window.prompt 输入操作者），AI 不得自动批准。
    const operator = window.prompt('请输入审批操作者姓名以确认商务条款批准（须人工确认，AI 不可代批）：')
    if (!operator || !operator.trim()) {
      notify('未输入操作者，已取消批准')
      return
    }
    const tenant = defaultTenant()
    setBusy(true); setError('')
    try {
      const data = await api.approveCommercialTerm(term.id, tenant) as CommercialTerm
      setTerm(data)
      notify(`商务条款已批准（操作者：${operator.trim()}）`, 'ok')
      await loadTerm(selectedTenderId!)
    } catch (e) {
      setError((e as Error).message || '批准失败')
    } finally { setBusy(false) }
  }

  const isApproved = term?.status === 'APPROVED'

  return (
    <div style={pageStyle}>
      <PageTitle title="商务条款中心" sub="投标商务核心条款：付款 / 交付 / 质保 / 风险 / 说明" />
      {loading ? <LoadingBlock /> : (
        <>
          <Panel title="选择招标">
            <label style={labelStyle}>招标项目</label>
            <select style={inputStyle} value={selectedTenderId ?? ''} onChange={onSelectTender}>
              {tenders.length === 0 && <option value="">（无可用招标）</option>}
              {tenders.map((t) => (
                <option key={t.tender_id} value={t.tender_id}>
                  #{t.tender_id} {t.title || t.code || '未命名招标'}
                </option>
              ))}
            </select>
            {tenders.length === 0 && (
              <EmptyBlock>当前租户下暂无 canonical 招标，请先在招标作战中心创建招标。</EmptyBlock>
            )}
          </Panel>

          {error && (
            <Panel title="提示">
              <div style={{ color: '#b42318' }}>{error}</div>
            </Panel>
          )}

          {!error && term && (
            <Panel
              title="商务条款"
              extra={term.status ? <Tag tone={STATUS_TONE[term.status] || 'gray'}>{STATUS_LABEL[term.status] || term.status}</Tag> : null}
            >
              <div style={formStyle}>
                {FIELD_META.map((f) => (
                  <div key={String(f.key)}>
                    <label style={labelStyle}>
                      {f.label}{f.required && <span style={{ color: '#b42318' }}> *</span>}
                    </label>
                    <textarea
                      rows={f.key === 'note' ? 2 : 3}
                      style={{ ...inputStyle, resize: 'vertical' }}
                      placeholder={f.placeholder}
                      value={String(form[String(f.key)] ?? '')}
                      disabled={isApproved}
                      onChange={(e) => setField(String(f.key), e.target.value)}
                    />
                  </div>
                ))}
              </div>

              {isApproved && (
                <div style={{ marginTop: 12, color: '#667085', fontSize: 13 }}>
                  条款已于 {term.approved_at} 由 {term.approved_by} 批准并锁定（内容不可变更）。
                  {term.digest && <div style={{ marginTop: 4 }}>内容摘要：{term.digest}</div>}
                </div>
              )}

              <div style={rowStyle}>
                <button style={{ ...btnBase, background: '#2563eb' }} onClick={handleSave} disabled={busy || isApproved}>
                  保存（草稿）
                </button>
                <button style={{ ...btnBase, background: '#d97706' }} onClick={handleSubmit} disabled={busy || isApproved || term.status === 'SUBMITTED'}>
                  提交
                </button>
                <button style={{ ...btnBase, background: '#16a34a' }} onClick={handleApprove} disabled={busy || isApproved || term.status !== 'SUBMITTED'}>
                  批准（人工确认）
                </button>
              </div>
              {busy && <div style={{ marginTop: 8, color: '#667085' }}>处理中…</div>}
            </Panel>
          )}

          {!error && !term && selectedTenderId != null && !busy && (
            <Panel title="新建商务条款">
              <div style={formStyle}>
                {FIELD_META.map((f) => (
                  <div key={String(f.key)}>
                    <label style={labelStyle}>
                      {f.label}{f.required && <span style={{ color: '#b42318' }}> *</span>}
                    </label>
                    <textarea
                      rows={f.key === 'note' ? 2 : 3}
                      style={{ ...inputStyle, resize: 'vertical' }}
                      placeholder={f.placeholder}
                      value={String(form[String(f.key)] ?? '')}
                      onChange={(e) => setField(String(f.key), e.target.value)}
                    />
                  </div>
                ))}
              </div>
              <div style={rowStyle}>
                <button style={{ ...btnBase, background: '#2563eb' }} onClick={handleSave} disabled={busy}>
                  创建并保存（草稿）
                </button>
              </div>
            </Panel>
          )}
        </>
      )}
    </div>
  )
}
