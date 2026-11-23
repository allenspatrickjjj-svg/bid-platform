import { useEffect, useState } from 'react'
import { api } from '../api'
import { PageTitle, Panel, Tag, notify, LoadingBlock, Modal } from '../components'

interface Canonical { id: number; code?: string; name: string; status?: string; linked_legacy_id?: number | null }
interface Legacy { id: number; name: string; tenderer?: string; project_code?: string; budget?: number; score_items: number; linked_canonical_id?: number | null }
interface Metric { canonical: Canonical[]; legacy: Legacy[] }

export default function ProjectMapping() {
  const [data, setData] = useState<Metric | null>(null)
  const [busy, setBusy] = useState(false)
  const [pick, setPick] = useState<{ canonical?: Canonical; legacy?: Legacy } | null>(null)
  const [evidence, setEvidence] = useState('')

  const load = async () => {
    try {
      setData((await api.get('/api/project-mapping/candidates')) as unknown as Metric)
    } catch (e) {
      notify((e instanceof Error ? e.message : '') || '加载失败', 'err')
    }
  }
  useEffect(() => { void load() }, [])

  if (!data) return <LoadingBlock />
  const unlinkedCanonical = data.canonical.filter((c) => !c.linked_legacy_id)

  const submit = async () => {
    if (!pick?.canonical || !pick?.legacy) return
    if (!evidence.trim()) { notify('请填写关联依据', 'err'); return }
    setBusy(true)
    try {
      await api.post('/api/project-mapping/links', {
        canonical_id: pick.canonical.id, legacy_id: pick.legacy.id, evidence: evidence.trim(),
      })
      notify('关联已建立，可进入看板查看评分项')
      setPick(null); setEvidence(''); await load()
    } catch (e) {
      notify((e instanceof Error ? e.message : '') || '关联失败', 'err')
    } finally { setBusy(false) }
  }

  return (
    <>
      <PageTitle title="🔗 项目关联管理" sub="把业务项目与其评分矩阵建立可信关联；仅同租户、需填写依据" />
      <div className="grid-2">
        <Panel title="业务项目（canonical）">
          {data.canonical.map((c) => (
            <div className="sg-row" key={c.id}>
              <span>{c.name}{c.code ? ` · ${c.code}` : ''}</span>
              {c.linked_legacy_id
                ? <Tag tone="green">已关联 #{c.linked_legacy_id}</Tag>
                : <button className="btn ghost sg-btn-sm" onClick={() => setPick({ ...pick, canonical: c })}>选择</button>}
            </div>
          ))}
          {data.canonical.length === 0 && <div className="sg-hint">暂无项目</div>}
        </Panel>
        <Panel title="评分矩阵项目（legacy）">
          {data.legacy.map((l) => (
            <div className="sg-row" key={l.id}>
              <span>{l.name} · {l.score_items} 个评分点</span>
              {l.linked_canonical_id
                ? <Tag tone="green">已关联</Tag>
                : <button className="btn ghost sg-btn-sm" onClick={() => setPick({ ...pick, legacy: l })}>选择</button>}
            </div>
          ))}
          {data.legacy.length === 0 && <div className="sg-hint">暂无项目</div>}
        </Panel>
      </div>

      {pick?.canonical && pick?.legacy && (
        <Modal title="确认关联" onClose={() => setPick(null)} width={560}
          footer={<>
            <button className="btn ghost" onClick={() => setPick(null)}>取消</button>
            <button className="btn" disabled={busy} onClick={() => void submit()}>{busy ? '提交中…' : '确认关联'}</button>
          </>}>
          <div className="sg-lead">{pick.canonical.name} ↔ {pick.legacy.name}</div>
          <div className="sg-hint">该评分矩阵含 {pick.legacy.score_items} 个评分点</div>
          <div className="sg-head">关联依据（必填，会写入审计）</div>
          <textarea className="inp" rows={3} value={evidence}
            onChange={(e) => setEvidence(e.target.value)} placeholder="例如：与招标文件项目编号一致，已人工核对" />
        </Modal>
      )}

      {unlinkedCanonical.length === 0 && data.canonical.length > 0 && (
        <div className="sg-hint sg-mt10">全部业务项目均已关联。</div>
      )}
    </>
  )
}
