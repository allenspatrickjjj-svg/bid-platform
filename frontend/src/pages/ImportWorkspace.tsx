import { Fragment, useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, notify, EmptyBlock } from '../components'


type Src = { id: number; filename: string; kind: string; sha256: string; size: number; text_len: number; stored_path?: string; stats?: Record<string, number> }
type FieldRow = {
  id: number; value: string; source_id: number | null; source_filename?: string | null
  locator: string; confidence: number; status: string
  page_no?: number | null; section_title?: string | null
  table_index?: number | null; row_index?: number | null; col_index?: number | null
  sheet_name?: string | null; cell_range?: string | null; raw_excerpt?: string | null
}
type ScoreItem = {
  name: string; points: number; category: string; locator?: string; status?: string
  trace?: { filename?: string | null; source_id?: number | null; table_index?: number | null
            row_index?: number | null; sheet_name?: string | null; locator?: string; excerpt?: string }
}
type Preview = {
  session: { id: number; status: string; committed_project_id?: number | null }
  sources: Src[]
  fields: Record<string, FieldRow[]>
  score_items: ScoreItem[]
  score_totals: Record<string, number>
  score_checks?: Array<{ table: number; declared_total: number | null; sum: number; ok: boolean }>
  pending_scores?: Array<{ name: string }>
  equipment: Array<{ no: number; name: string; quantity: string; locator?: string }>
  conflicts: string[]
  missing: string[]
  sections?: {
    basic: string[]; construction: string[]; technical: string[]; price: string[]
    labels: Record<string, string>
  }
  scores_by_category?: Record<string, ScoreItem[]>
}

const LABELS: Record<string, string> = {
  project_name: '项目名称', project_code: '项目编号', tenderer: '采购单位',
  agency: '招标代理机构', budget: '预算金额', bid_ceiling: '最高限价',
  deadline: '投标截止时间',
}
const CAT_LABEL: Record<string, string> = { technical: '技术', commercial: '商务', price: '价格' }

/** 位置描述：只用服务端给出的真实坐标，缺一项就不写，绝不补默认值。 */
function locatorText(r: FieldRow): string {
  const parts: string[] = []
  if (r.page_no != null) parts.push(`第${r.page_no}页`)
  if (r.sheet_name) parts.push(r.sheet_name)
  if (r.cell_range) parts.push(r.cell_range)
  if (r.table_index != null) parts.push(`表${r.table_index + 1}`)
  if (r.row_index != null) parts.push(`行${r.row_index + 1}`)
  if (r.col_index != null) parts.push(`列${r.col_index + 1}`)
  if (r.section_title) parts.push(r.section_title)
  return parts.join(' / ')
}

export default function ImportWorkspace() {
  const nav = useNavigate()
  const [search] = useSearchParams()
  const presetSid = Number(search.get('session')) || null
  const [sid, setSid] = useState<number | null>(null)
  const [files, setFiles] = useState<FileList | null>(null)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState('')
  const [draft, setDraft] = useState<Record<string, string>>({})
  // M1B：项目编号冲突（409）状态；不清空草稿、不丢文件
  const [conflict, setConflict] = useState<any>(null)

  // M1B：会话创建失败必须可见、可重试（不能只留一个永远灰的按钮）
  const [sessionErr, setSessionErr] = useState<{ kind: string; text: string } | null>(null)
  const [sessionLoading, setSessionLoading] = useState(false)
  // M1C：展开「查看原文出处」的字段集合（按 field key）
  const [openTrace, setOpenTrace] = useState<Record<string, boolean>>({})

  const openSession = async () => {
    if (sid || sessionLoading) return          // 幂等：已有会话不重建，避免重复会话
    setSessionLoading(true)
    setSessionErr(null)
    try {
      const r = await api.createImportSession()
      setSid(r.id)
      // 会话 id 写进 URL：刷新/回退都能恢复到同一个导入会话，草稿不丢
      nav(`/import?session=${r.id}`, { replace: true })
    } catch (e: any) {
      const status = e?.status
      const msg = String(e?.message || '')
      const kind =
        msg.includes('未绑定身份主体') ? '身份未绑定'
        : status === 404 || msg.includes('租户') ? '无租户访问权限'
        : status === 403 ? '无导入权限'
        : status >= 500 ? '会话创建服务异常'
        : /network|fetch|Failed to fetch/i.test(msg) ? '网络连接失败'
        : '会话创建失败'
      setSessionErr({ kind, text: msg || `HTTP ${status}` })
      notify(`${kind}：${msg || status}`, 'err')
    } finally { setSessionLoading(false) }
  }

  useEffect(() => {
    // 带 ?session= 进入时恢复既有会话（草稿、已确认字段与来源都还在），
    // 否则新建一个。恢复失败再回退到新建，不能让用户卡在空白页。
    if (presetSid) {
      setSid(presetSid)
      api.getImportSession(presetSid)
        .then((p) => setPreview(p as unknown as Preview))
        .catch(() => { setSid(null); void openSession() })
      return
    }
    void openSession()
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
      const label = preview?.sections?.labels?.[field] || LABELS[field] || field
      notify(`${label} 已保存`)
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
  }

  const commit = async () => {
    if (!sid || busy) return            // 防重复点击
    setBusy('创建项目中…')
    setConflict(null)
    try {
      const r = await api.commitImportSession(sid)
      notify(`项目已创建（#${r.project_id}）`)
      nav(`/project/${r.project_id}`)
    } catch (e: any) {
      if (e?.status === 409 || e?.errorCode === 'DUPLICATE_PROJECT_CODE') {
        const p = e?.payload || {}
        setConflict(p)
        notify(`项目编号 ${p.project_code || ''} 已存在`, 'err')
      } else {
        notify((e as Error).message || '创建失败', 'err')
      }
    } finally { setBusy('') }
  }

  const totals = useMemo(() => {
    const t = preview?.score_totals || {}
    return ['technical', 'commercial', 'price']
      .filter((k) => t[k] != null)
      .map((k) => `${CAT_LABEL[k]} ${t[k]} 分`)
      .join(' · ')
  }, [preview])

  const sections = preview?.sections
  const basicKeys = sections?.basic || Object.keys(LABELS)
  const constructionKeys = sections?.construction || []
  const technicalKeys = sections?.technical || []
  const priceKeys = sections?.price || []
  const labels = sections?.labels || LABELS
  const byCat = preview?.scores_by_category || {}

  /** 一组字段的核验表：识别结果可改、可保存、可展开原文出处。 */
  function FieldGroup({ keys }: { keys: string[] }) {
    if (!preview || keys.length === 0) return <EmptyBlock>该分组无字段</EmptyBlock>
    return (
      <div className="sw-scroll">
        <table>
          <thead>
            <tr><th>字段</th><th>识别结果</th><th>来源文件</th><th>位置</th><th>状态</th><th>操作</th></tr>
          </thead>
          <tbody>
            {keys.map((key) => {
              const rows = preview.fields[key] || []
              const row = rows.find((r) => r.status === 'manual') || rows[0]
              const hasConflict = rows.some((r) => r.status === 'conflict')
              const missing = !row || row.status === 'missing' || !String(row.value || '').trim()
              const open = !!openTrace[key]
              return (
                <Fragment key={key}>
                  <tr data-testid={`imp-field-${key}`}>
                    <td>{labels[key] || key}</td>
                    <td>
                      {rows.length > 1 && hasConflict ? (
                        <select value={draft[key] ?? row?.value ?? ''}
                                data-testid={`imp-input-${key}`}
                                onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}>
                          {rows.map((r) => (
                            <option key={r.id} value={r.value}>
                              {r.value || '（空）'} · {r.source_filename || `来源#${r.source_id}`}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input value={draft[key] ?? row?.value ?? ''}
                               data-testid={`imp-input-${key}`}
                               onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
                      )}
                    </td>
                    <td className="sw-muted-clip">{row?.source_filename || (row?.source_id ? `#${row.source_id}` : '—')}</td>
                    <td className="sw-muted-clip" data-testid={`imp-loc-${key}`}>
                      {row ? (locatorText(row) || '未定位') : '未定位'}
                    </td>
                    <td>{hasConflict ? '冲突' : missing ? '缺失' : '已识别'}</td>
                    <td>
                      {row && (
                        <>
                          <button className="btn ghost sw-btn-xs"
                                  data-testid={`imp-save-${key}`}
                                  onClick={() => saveField(key, row)}>保存</button>
                          <button className="btn ghost sw-btn-xs"
                                  data-testid={`imp-trace-${key}`}
                                  onClick={() => setOpenTrace({ ...openTrace, [key]: !open })}>
                            {open ? '收起原文' : '查看原文'}
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                  {open && row && (
                    <tr data-testid={`imp-trace-panel-${key}`}>
                      <td colSpan={6} style={{ background: 'var(--bg-soft, #f7f8fa)' }}>
                        <div style={{ fontSize: 12, lineHeight: 1.7 }}>
                          <div>出处：{row.source_filename || '—'} · {locatorText(row) || '未定位'}</div>
                          <div>置信度：{row.confidence ?? '—'} · 状态：{row.status}</div>
                          <div style={{ whiteSpace: 'pre-wrap', marginTop: 4 }}>
                            原文：{row.raw_excerpt || '（该字段未记录原文片段）'}
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
    )
  }

  /** 某一类评分项的明细 + 分值小计。 */
  function ScoreGroup({ cat }: { cat: string }) {
    const items = byCat[cat] || []
    if (items.length === 0) return <EmptyBlock>未识别到{CAT_LABEL[cat] || cat}评分项</EmptyBlock>
    const sum = items.reduce((n, it) => n + Number(it.points || 0), 0)
    return (
      <div className="sw-scroll">
        <table data-testid={`imp-score-${cat}`}>
          <thead><tr><th>评分项</th><th>分值</th><th>来源文件</th><th>位置</th><th>核对</th></tr></thead>
          <tbody>
            {items.map((it, i) => (
              <tr key={`${it.name}-${i}`}>
                <td>{it.name}</td>
                <td>{it.points}</td>
                <td className="sw-muted-clip">{it.trace?.filename || '—'}</td>
                <td className="sw-muted-clip">
                  {it.trace?.sheet_name ? `${it.trace.sheet_name} ` : ''}
                  {it.trace?.table_index != null ? `表${it.trace.table_index + 1} ` : ''}
                  {it.trace?.row_index != null ? `行${it.trace.row_index + 1}` : ''}
                  {it.trace?.locator ? ` (${it.trace.locator})` : ''}
                </td>
                <td>{it.status === 'pending' ? '待确认' : '已识别'}</td>
              </tr>
            ))}
            <tr>
              <td style={{ fontWeight: 600 }}>小计</td>
              <td style={{ fontWeight: 600 }} data-testid={`imp-score-${cat}-sum`}>{Math.round(sum * 100) / 100}</td>
              <td colSpan={3} />
            </tr>
          </tbody>
        </table>
      </div>
    )
  }

  const missingLabels = (preview?.missing || []).map((k) => labels[k] || k)

  return (
    <>
      <PageTitle title="招标资料智能导入" sub="上传多份资料或粘贴文本 → 解析 → 逐项核对 → 一键建项" />

      <Panel title="资料来源（上传）">
        {sessionLoading && <div className="sw-note" data-testid="imp-session-loading">正在创建导入会话…</div>}
        {sessionErr && (
          <div className="sw-note" data-testid="imp-session-error"
               style={{ borderColor: 'var(--danger,#d9534f)', marginBottom: 10 }}>
            <div style={{ fontWeight: 600 }}>{sessionErr.kind}</div>
            <div style={{ fontSize: 12, margin: '4px 0' }}>{sessionErr.text}</div>
            <button className="btn" data-testid="imp-session-retry" onClick={() => void openSession()}>
              重试创建会话
            </button>
          </div>
        )}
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
          <Panel title="1. 项目基本信息（可改，冲突需确认）">
            <FieldGroup keys={basicKeys} />
          </Panel>

          <Panel title={`2. 商务评分（${(byCat.commercial || []).length} 项 / ${preview.score_totals.commercial ?? 0} 分）`}>
            <ScoreGroup cat="commercial" />
          </Panel>

          <Panel title={`3. 技术评分（${(byCat.technical || []).length} 项 / ${preview.score_totals.technical ?? 0} 分）`}>
            <ScoreGroup cat="technical" />
          </Panel>

          <Panel title={`4. 价格评分（${(byCat.price || []).length} 项 / ${preview.score_totals.price ?? 0} 分）`}>
            <ScoreGroup cat="price" />
            {priceKeys.length > 0 && (
              <div style={{ marginTop: 8 }}>
                <FieldGroup keys={priceKeys} />
              </div>
            )}
          </Panel>

          <Panel title="5. 项目建设内容（背景 / 目标 / 范围 / 内容 / 任务）">
            <FieldGroup keys={constructionKeys} />
          </Panel>

          <Panel title="6. 技术要求（功能 / 性能 / 接口 / 安全 / 部署 / 验收）">
            <FieldGroup keys={technicalKeys} />
            {preview.equipment.length > 0 && (
              <div className="sw-scroll" style={{ marginTop: 8 }}>
                <table>
                  <thead><tr><th>序号</th><th>设备名称</th><th>数量</th><th>定位</th></tr></thead>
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

          <Panel title="7. 原始文件及来源追溯">
            <div className="sw-scroll">
              <table data-testid="imp-sources">
                <thead><tr><th>#</th><th>文件</th><th>类型</th><th>字数</th><th>块数</th><th>可定位块</th><th>SHA256</th></tr></thead>
                <tbody>
                  {preview.sources.map((s) => (
                    <tr key={s.id}>
                      <td>{s.id}</td>
                      <td>{s.filename}</td>
                      <td>{s.kind}</td>
                      <td>{s.text_len}</td>
                      <td>{s.stats?.blocks ?? '—'}</td>
                      <td>{s.stats?.located_blocks ?? '—'}</td>
                      <td className="sw-muted-clip" title={s.sha256}>{s.sha256.slice(0, 16)}…</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="sw-note" data-testid="imp-missing" style={{ marginTop: 10 }}>
              缺失字段 {missingLabels.length} 项：
              {missingLabels.length ? missingLabels.join('、') : '无'}
              <div style={{ fontSize: 12, marginTop: 4 }}>
                缺失表示本份资料里未识别到，不会阻断建项；请人工补充或确认后再创建。
              </div>
            </div>

            {(preview.score_checks || []).length > 0 && (
              <div className="sw-note" data-testid="imp-checks">
                评分总分核验：
                {(preview.score_checks || []).map((c) => (
                  <span key={c.table} style={{ marginRight: 10 }}>
                    表{c.table} 合计 {c.sum} / 声明 {c.declared_total ?? '—'} {c.ok ? '✓ 一致' : '✗ 不一致'}
                  </span>
                ))}
              </div>
            )}

            {preview.conflicts.length > 0 && (
              <div className="sw-note" data-testid="imp-conflicts">
                待解决冲突：{preview.conflicts.map((c) => labels[c] || c).join('、')}
              </div>
            )}

            {conflict && (
              <div className="sw-note" data-testid="imp-conflict"
                   style={{ borderColor: 'var(--danger,#d9534f)', marginBottom: 10 }}>
                <div style={{ fontWeight: 600, marginBottom: 4 }}>项目编号冲突，未创建新项目</div>
                <div>编号：<b>{conflict.project_code || '—'}</b></div>
                <div>已有项目：<b>{conflict.existing_project_name || '—'}</b>（#{conflict.existing_project_id ?? '—'}）</div>
                <div>原因：{conflict.message || '同租户下该编号已被占用'}</div>
                <div style={{ marginTop: 6, display: 'flex', gap: 8 }}>
                  <a className="btn" data-testid="imp-view-existing"
                     href={`/project/${conflict.existing_project_id}`}>查看已有项目</a>
                  <button className="btn" data-testid="imp-edit-code"
                          onClick={() => { setConflict(null); const el = document.querySelector('[data-testid="imp-input-project_code"]') as HTMLElement | null; el?.focus() }}>
                    返回修改项目编号
                  </button>
                </div>
                <div style={{ fontSize: 12, marginTop: 4 }}>原始文件、导入会话与已确认字段均已保留，无需重新上传。</div>
              </div>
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
