import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, notify, EmptyBlock } from '../components'


type Src = { id: number; filename: string; kind: string; sha256: string; size: number; text_len: number; stored_path?: string; stats?: Record<string, number> }
type FieldRow = { id: number; value: string; source_id: number | null; locator: string; confidence: number; status: string }
type Preview = {
  session: { id: number; status: string; committed_project_id?: number | null }
  sources: Src[]
  fields: Record<string, FieldRow[]>
  score_items: Array<{ name: string; points: number; category: string; locator?: string }>
  score_totals: Record<string, number>
  score_checks?: Array<{ table: number; declared_total: number | null; sum: number; ok: boolean }>
  pending_scores?: Array<{ name: string }>
  equipment: Array<{ no: number; name: string; quantity: string; locator?: string }>
  conflicts: string[]
  missing: string[]
}

const LABELS: Record<string, string> = {
  project_name: '项目名称', project_code: '项目编号', tenderer: '采购单位',
  agency: '招标代理机构', budget: '预算金额', bid_ceiling: '最高限价',
  deadline: '投标截止时间',
}
const CAT_LABEL: Record<string, string> = { technical: '技术', commercial: '商务', price: '价格' }

export default function ImportWorkspace() {
  const nav = useNavigate()
  const [sid, setSid] = useState<number | null>(null)
  const [files, setFiles] = useState<FileList | null>(null)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState('')
  const [draft, setDraft] = useState<Record<string, string>>({})

  useEffect(() => {
    void (async () => {
      try {
        const r = await api.createImportSession()
        setSid(r.id)
      } catch (e) {
        notify((e as Error).message || '创建导入会话失败', 'err')
      }
    })()
  }, [])

  const upload = async () => {
    if (!sid) return
    if (!files?.length && !text.trim()) { notify('请选择文件或粘贴文本', 'err'); return }
    setBusy('上传中…')
    try {
      for (const f of Array.from(files || [])) {
        await api.addImportSource(sid, f)
      }
      if (text.trim()) await api.addImportSource(sid, undefined, text)
      setBusy('解析中…')
      const p = await api.parseImportSession(sid)
      setPreview(p as unknown as Preview)
      notify('解析完成，请核对字段')
    } catch (e) {
      notify((e as Error).message || '上传/解析失败', 'err')
    } finally { setBusy('') }
  }

  const saveField = async (field: string, row: FieldRow) => {
    const value = draft[field] ?? row.value
    try {
      await api.patchImportField(row.id, { value, status: 'manual' })
      const p = await api.getImportSession(Number(sid))
      setPreview(p as unknown as Preview)
      notify(`${LABELS[field] || field} 已确认`)
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
  }

  const commit = async () => {
    if (!sid) return
    setBusy('创建项目中…')
    try {
      const r = await api.commitImportSession(sid)
      notify(`项目已创建（#${r.project_id}）`)
      nav(`/project/${r.project_id}`)
    } catch (e) {
      notify((e as Error).message || '创建失败', 'err')
    } finally { setBusy('') }
  }

  const totals = useMemo(() => {
    const t = preview?.score_totals || {}
    return ['technical', 'commercial', 'price']
      .filter((k) => t[k] != null)
      .map((k) => `${CAT_LABEL[k]} ${t[k]} 分`)
      .join(' · ')
  }, [preview])

  return (
    <>
      <PageTitle title="招标资料智能导入" sub="上传多份资料或粘贴文本 → 解析 → 核对 → 一键建项" />

      <Panel title="1. 资料来源">
        <div className="form-grid">
          <label className="field full">
            <span>上传文件（DOCX / XLSX / PDF / TXT，可多选）</span>
            <input type="file" multiple data-testid="imp-files"
                   onChange={(e) => setFiles(e.target.files)} />
          </label>
          <label className="field full">
            <span>或粘贴项目说明 / 招标要点</span>
            <textarea rows={4} data-testid="imp-text" value={text}
                      onChange={(e) => setText(e.target.value)}
                      placeholder="项目名称：…&#10;项目编号：…&#10;采购单位：…" />
          </label>
        </div>
        <div className="sw-tools">
          <button className="btn" data-testid="imp-upload" onClick={upload} disabled={!sid || !!busy}>
            {busy || '上传并解析'}
          </button>
          {preview && <span className="sw-note">
            来源 {preview.sources.length} 份 · 评分项 {preview.score_items.length} 条 · {totals}
          </span>}
        </div>
      </Panel>

      {preview && (
        <>
          <Panel title="2. 项目基本信息（可改，冲突需确认）">
            <table>
              <thead><tr><th>字段</th><th>值</th><th>来源</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                {Object.entries(LABELS).map(([key, label]) => {
                  const rows = preview.fields[key] || []
                  const row = rows.find((r) => r.status === 'manual') || rows[0]
                  const conflict = rows.some((r) => r.status === 'conflict')
                  return (
                    <tr key={key} data-testid={`imp-field-${key}`}>
                      <td>{label}</td>
                      <td>
                        {rows.length > 1 && conflict ? (
                          <select value={draft[key] ?? row?.value ?? ''}
                                  onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}>
                            {rows.map((r) => (
                              <option key={r.id} value={r.value}>
                                {r.value || '（空）'} · 来源#{r.source_id}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <input value={draft[key] ?? row?.value ?? ''}
                                 onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
                        )}
                      </td>
                      <td className="sw-muted-clip">{row?.source_id ? `#${row.source_id}` : '—'}</td>
                      <td>{conflict ? '冲突' : row?.status === 'missing' ? '待确认' : '已识别'}</td>
                      <td>
                        {row && (
                          <button className="btn ghost sw-btn-xs"
                                  onClick={() => saveField(key, row)}>确认</button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Panel>

          <Panel title={`3. 评分标准${totals ? `（${totals}）` : ''}`}>
            {preview.score_items.length === 0
              ? <EmptyBlock>未识别到评分项，请补充资料或手工建卡</EmptyBlock>
              : (
                <div className="sw-scroll">
                  <table>
                    <thead><tr><th>类别</th><th>评分项</th><th>分值</th><th>定位</th><th>核对</th></tr></thead>
                    <tbody>
                      {preview.score_items.map((it, i) => (
                        <tr key={`${it.name}-${i}`}>
                          <td>{CAT_LABEL[it.category] || it.category}</td>
                          <td>{it.name}</td>
                          <td>{it.points}</td>
                          <td className="sw-muted-clip">{it.locator || '—'}</td>
                          <td>{(it as { status?: string }).status === 'pending' ? '待确认' : '已识别'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
          </Panel>

          <Panel title={`4. 设备 / 技术要求（${preview.equipment.length}）`}>
            {preview.equipment.length === 0
              ? <EmptyBlock>未识别到设备清单</EmptyBlock>
              : (
                <div className="sw-scroll">
                  <table>
                    <thead><tr><th>序号</th><th>名称</th><th>数量</th><th>定位</th></tr></thead>
                    <tbody>
                      {preview.equipment.slice(0, 50).map((eq) => (
                        <tr key={eq.no}>
                          <td>{eq.no}</td><td>{eq.name}</td><td>{eq.quantity}</td>
                          <td className="sw-muted-clip">{eq.locator || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
          </Panel>

          <Panel title="5. 来源与确认">
            <ul className="sw-note">
              {preview.sources.map((s) => (
                <li key={s.id}>
                  {s.filename}（{s.kind}，{s.text_len} 字，SHA256 {s.sha256.slice(0, 12)}…，{s.stored_path ? '已存盘' : '仅文本'}）
                </li>
              ))}
            </ul>
            {(preview.score_checks || []).length > 0 && (
              <div className="sw-note" data-testid="imp-checks">
                合计校验：
                {(preview.score_checks || []).map((c) => (
                  <span key={c.table} style={{ marginRight: 10 }}>
                    表{c.table} {c.sum}/{c.declared_total ?? '—'} {c.ok ? '✓' : '✗ 不一致'}
                  </span>
                ))}
              </div>
            )}
            {preview.conflicts.length > 0 && (
              <div className="sw-note">待解决冲突：{preview.conflicts.map((c) => LABELS[c] || c).join('、')}</div>
            )}
            <div className="sw-tools">
              <button className="btn" data-testid="imp-commit" onClick={commit}
                      disabled={!!busy || preview.session.status === 'committed'}>
                {preview.session.status === 'committed' ? '已创建' : '确认创建项目'}
              </button>
            </div>
          </Panel>
        </>
      )}
    </>
  )
}
