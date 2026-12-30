import { useCallback, useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useProjectScope } from '../hooks/useProjectScope'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Item = {
  item_id: number; name: string; max_score: number; requirement: string
  requirement_name?: string; evidence_count: number; has_evidence: boolean
  task_id: number | null; task_status: string | null; task_version: number | null
}
type Overview = {
  project: { id: number; name: string; code?: string }
  totals: Record<string, number>
  groups: Record<'technical' | 'commercial' | 'price', Item[]>
  chapters: Array<{ id: number; name: string; category: string; order_no: number; status: string; objective?: string }>
  summary: { exists: boolean; updated_at?: string | null }
  tasks: Array<{ id: number; title: string; status: string; version: number; score_item_id: number | null; chapter_id: number | null }>
}
type Chapter = {
  id: number; name: string; order_no: number; category: string; objective: string
  focus: string; details: string; materials: string; status: string
  score_items: Array<{ id: number; name: string; max_score: number }>
  score_total: number
}

const TAB = [
  ['overview', '项目概况'],
  ['summary', '建设内容总结'],
  ['technical', '技术评分'],
  ['commercial', '商务评分'],
  ['outline', '标书框架'],
  ['progress', '编写进度与审核'],
  ['coverage', '覆盖分析'],
] as const

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿', pending_review: '待审核', approved: '已通过', rejected: '退回修改',
}
const CAT_LABEL: Record<string, string> = { technical: '技术', commercial: '商务', price: '价格' }

export default function ScoringWorkbench() {
  const { projectId: routeProjectId } = useParams()
  // 项目上下文统一：工作台路由 id 写回 store
  const { projectId } = useProjectScope(Number(routeProjectId) || undefined)
  const pid = Number(projectId)
  const [tab, setTab] = useState<(typeof TAB)[number][0]>('overview')
  const [ov, setOv] = useState<Overview | null>(null)
  const [summary, setSummary] = useState('')
  const [chapters, setChapters] = useState<Chapter[]>([])
  const [busy, setBusy] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const [detail, setDetail] = useState<Item | null>(null)
  const [selChapter, setSelChapter] = useState<Chapter | null>(null)
  const [quality, setQuality] = useState<{ score: number; grade: string; rules_version?: string; threshold?: number; dimensions: Array<{ key: string; name: string; score: number; max: number; detail: string; reason?: string; suggestion?: string; kind?: string }>; issues: Array<{ kind?: string; dim?: string; text: string; suggestion?: string }>; title: string } | null>(null)
  const [qhist, setQhist] = useState<{ snapshots: Array<{ id: number; score: number; grade: string; task_version: number; rules_version: string; created_at: string; created_by: string }>; overrides: Array<{ id: number; score: number; reason: string; task_version: number; approved_by: string; approved_at: string }> } | null>(null)
  const [claims, setClaims] = useState<{ task_id: number; title: string; claims: Array<{ claim_hash: string; category: string; level: string; text: string; status: string; note?: string }>; summary: Record<string, number>; high_risk: number } | null>(null)
  const [cov, setCov] = useState<{ items: Array<{ item_id: number; title: string; status: string; coverage_ratio: number; summary: Record<string, number>; clauses: Array<{ clause: string; status: string; ratio: number; missing_terms: string[] }>; max_score?: number }> } | null>(null)
  const [covDetail, setCovDetail] = useState<{ item: { id?: number; name: string; max_score: number }; coverage_ratio: number; summary: Record<string, number>; clauses: Array<{ clause: string; status: string; ratio: number; missing_terms: string[]; evidence: string }> } | null>(null)
  const [diff, setDiff] = useState<{ from: number; to: number; added: number; removed: number; lines: Array<{ type: string; text: string }> } | null>(null)

  const exportWord = async () => {
    try {
      const token = localStorage.getItem('token')
      const tenant = localStorage.getItem('currentTenantId') || '3'
      const res = await fetch(`/api/workbench/projects/${pid}/summary.docx`, {
        headers: { Authorization: `Bearer ${token}`, 'X-Tenant-ID': tenant },
      })
      if (!res.ok) throw new Error(`导出失败：${res.status}`)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `建设内容总结-${pid}.docx`
      a.click()
      URL.revokeObjectURL(url)
      notify('已导出 Word')
    } catch (e) { notify((e as Error).message || '导出失败', 'err') }
  }

  const load = useCallback(async () => {
    try {
      const [o, s, ol] = await Promise.all([
        api.workbenchOverview(pid),
        api.workbenchSummary(pid),
        api.workbenchOutline(pid),
      ])
      setOv(o as unknown as Overview)
      setSummary((s as { content?: string }).content || '')
      setChapters((ol as { chapters?: Chapter[] }).chapters || [])
    } catch (e) {
      notify((e as Error).message || '加载工作台失败', 'err')
    }
  }, [pid])

  useEffect(() => { void load() }, [load])

  const genSummary = async () => {
    setBusy('生成中…')
    try {
      const r = await api.generateWorkbenchSummary(pid)
      setSummary((r as { content: string }).content)
      notify('已按招标资料生成总结，可编辑后保存')
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
    finally { setBusy('') }
  }

  const saveSummary = async () => {
    setBusy('保存中…')
    try {
      await api.saveWorkbenchSummary(pid, summary)
      notify('总结已保存')
      await load()
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
    finally { setBusy('') }
  }

  const copySummary = async () => {
    try {
      await navigator.clipboard.writeText(summary)
      notify('已复制纯文本')
    } catch { notify('复制失败，请手动选择文本', 'err') }
  }

  const genOutline = async () => {
    setBusy('生成框架…')
    try {
      const r = await api.generateWorkbenchOutline(pid)
      setChapters((r as { chapters?: Chapter[] }).chapters || [])
      notify('标书框架已生成')
      await load()
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
    finally { setBusy('') }
  }

  const newTask = async (item: Item) => {
    try {
      const chapter = chapters.find((c) => c.score_items.some((s) => s.id === item.item_id))
      await api.createWorkbenchTask(pid, { score_item_id: item.item_id, chapter_id: chapter?.id })
      notify(`已创建编写任务：${item.name}`)
      await load()
    } catch (e) { notify((e as Error).message || '创建任务失败', 'err') }
  }

  const saveTask = async (taskId: number, content: string, status?: string) => {
    try {
      await api.updateWorkbenchTask(taskId, { content, status })
      notify(status ? `已${STATUS_LABEL[status] || status}` : '已保存')
      setEditing(null)
      await load()
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
  }

  const totals = ov?.totals || {}
  const pending = useMemo(() => (ov?.tasks || []).filter((t) => t.status === 'pending_review').length, [ov])

  if (!ov) return <Panel title="评分工作台">加载中…</Panel>

  const renderItems = (cat: 'technical' | 'commercial') => {
    const rows = ov.groups[cat] || []
    if (!rows.length) return <EmptyBlock>该类别暂无评分项</EmptyBlock>
    return (
      <div className="sw-scroll">
        <table>
          <thead>
            <tr><th>评分项</th><th>分值</th><th>招标要求</th><th>证据</th><th>方案</th><th>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((it) => (
              <tr key={it.item_id} data-testid={`wb-item-${it.item_id}`}>
                <td>{it.name}</td>
                <td>{it.max_score}</td>
                <td className="sw-muted-clip">{it.requirement ? it.requirement.slice(0, 90) : '—'}</td>
                <td>{it.has_evidence ? `已有 ${it.evidence_count}` : '缺失'}</td>
                <td>{it.task_status ? `${STATUS_LABEL[it.task_status] || it.task_status} v${it.task_version}` : '未开始'}</td>
                <td>
                  <button className="btn ghost sw-btn-xs"
                          data-testid={`wb-detail-${it.item_id}`}
                          onClick={() => setDetail(it)}>详情</button>
                  {it.task_id ? (
                    <button className="btn ghost sw-btn-xs"
                            onClick={() => { setEditing(it.task_id as number); setDraft('') }}>编写</button>
                  ) : (
                    <button className="btn ghost sw-btn-xs" onClick={() => newTask(it)}>创建任务</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <>
      <PageTitle title={`评分工作台 · ${ov.project.name}`}
                 sub={`项目编号 ${ov.project.code || '待确认'} · 技术 ${totals.technical || 0} 分 · 商务 ${totals.commercial || 0} 分 · 价格 ${totals.price || 0} 分`} />

      <div className="sw-tabs" role="tablist">
        {TAB.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key}
                  className={`btn ghost ${tab === key ? 'active' : ''}`}
                  data-testid={`wb-tab-${key}`} onClick={() => setTab(key)}>
            {label}{key === 'progress' && pending ? `（${pending} 待审）` : ''}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <>
          <Panel title="评分构成">
            <table>
              <thead><tr><th>类别</th><th>分值</th><th>评分项数</th></tr></thead>
              <tbody>
                {(['technical', 'commercial', 'price'] as const).map((k) => (
                  <tr key={k}>
                    <td>{CAT_LABEL[k]}</td><td>{totals[k] || 0}</td>
                    <td>{(ov.groups[k] || []).length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="sw-note">价格评分本期仅展示规则，计算引擎在下一期实现。</p>
          </Panel>
          <Panel title="标书框架概览">
            {ov.chapters.length === 0
              ? <EmptyBlock>尚未生成标书框架，去「标书框架」页生成</EmptyBlock>
              : <ul className="sw-note">{ov.chapters.map((c) => <li key={c.id}>{c.order_no}. {c.name}（{CAT_LABEL[c.category] || c.category}）</li>)}</ul>}
          </Panel>
        </>
      )}

      {tab === 'summary' && (
        <Panel title="项目建设内容总结">
          <div className="sw-tools">
            <button className="btn" onClick={genSummary} disabled={!!busy} data-testid="wb-gen-summary">
              {busy || '按招标资料生成'}
            </button>
            <button className="btn ghost" onClick={saveSummary} disabled={!!busy || !summary} data-testid="wb-save-summary">保存</button>
            <button className="btn ghost" onClick={copySummary} disabled={!summary} data-testid="wb-copy-summary">一键复制</button>
            <button className="btn ghost" onClick={exportWord} disabled={!summary} data-testid="wb-export-word">导出 Word</button>
            {ov.summary.exists && <span className="sw-note">上次保存：{ov.summary.updated_at}</span>}
          </div>
          <textarea rows={22} style={{ width: '100%', fontFamily: 'inherit' }}
                    data-testid="wb-summary-text" value={summary}
                    onChange={(e) => setSummary(e.target.value)}
                    placeholder="点击「按招标资料生成」，或直接手写总结" />
        </Panel>
      )}

      {tab === 'technical' && <Panel title={`技术评分（${totals.technical || 0} 分）`}>{renderItems('technical')}</Panel>}
      {tab === 'commercial' && (
        <Panel title={`商务评分（${totals.commercial || 0} 分）`}>
          <p className="sw-note">售后服务、进度安排、培训等方案型评分项可直接创建编写任务；纯资质/业绩类以证明材料为主。</p>
          {renderItems('commercial')}
        </Panel>
      )}

      {tab === 'outline' && (
        <Panel title={`标书框架（${chapters.length} 章）`}>
          <div className="sw-tools">
            <button className="btn" onClick={genOutline} disabled={!!busy} data-testid="wb-gen-outline">
              {busy || (chapters.length ? '已生成（重新生成需先清空）' : '按评分项生成框架')}
            </button>
          </div>
          {chapters.length === 0 ? <EmptyBlock>尚未生成</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>#</th><th>章节</th><th>对应评分项</th><th>分值</th><th>编写目标</th></tr></thead>
                <tbody>
                  {chapters.map((c) => (
                    <tr key={c.id} data-testid={`wb-chapter-${c.id}`}
                        className="wb-click" onClick={() => setSelChapter(c)}>
                      <td>{c.order_no}</td>
                      <td>{c.name}</td>
                      <td>{c.score_items.map((s) => s.name).join('、') || '—'}</td>
                      <td>{c.score_total}</td>
                      <td className="sw-muted-clip">{c.objective}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {selChapter && (
            <div className="sw-detail" data-testid="wb-chapter-detail">
              <h3>{selChapter.order_no}. {selChapter.name}（{selChapter.score_total} 分）</h3>
              <p><strong>编写目标：</strong>{selChapter.objective}</p>
              <p><strong>重点响应（招标原文）：</strong>{selChapter.focus}</p>
              <p><strong>应体现的技术细节：</strong>{selChapter.details}</p>
              <p><strong>需提供的证明材料：</strong>{selChapter.materials}</p>
              <p><strong>关联评分项：</strong>
                {selChapter.score_items.map((s) => `${s.name}（${s.max_score} 分）`).join('、') || '—'}
              </p>
              <button className="btn" onClick={async () => {
                const first = selChapter.score_items[0]
                if (!first) return
                await api.createWorkbenchTask(pid, { score_item_id: first.id, chapter_id: selChapter.id })
                notify('已为本章节创建编写任务')
                await load()
              }}>为本章创建编写任务</button>
            </div>
          )}
        </Panel>
      )}

      {quality && (
        <Panel title={`草稿质量 · ${quality.title}`}>
          <p data-testid="wb-quality-score">
            <strong>{quality.score} 分</strong>（{quality.grade}）
            {quality.threshold ? `　阈值 ${quality.threshold}` : ''}
            {quality.rules_version ? `　规则 ${quality.rules_version}` : ''}
          </p>
          <div className="sw-scroll">
            <table>
              <thead><tr><th>维度</th><th>得分</th><th>满分</th><th>扣分原因</th><th>修改建议</th></tr></thead>
              <tbody>
                {quality.dimensions.map((d) => (
                  <tr key={d.key} data-testid={`wb-dim-${d.key}`}>
                    <td>{d.name}</td><td>{d.score}</td><td>{d.max}</td>
                    <td className="sw-muted-clip">{d.reason || d.detail}</td>
                    <td className="sw-muted-clip">{d.suggestion || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {quality.issues.length > 0 && (
            <>
              <p><strong>需改进</strong></p>
              <ul className="diff-del">
                {quality.issues.map((i, k) => (
                  <li key={k} data-testid={`wb-issue-${k}`}>
                    [{i.kind || '问题'}]{i.dim ? `（${i.dim}）` : ''} {i.text}
                    {i.suggestion ? `　→ ${i.suggestion}` : ''}
                  </li>
                ))}
              </ul>
            </>
          )}
          <button className="btn ghost" onClick={() => setQuality(null)}>关闭</button>
        </Panel>
      )}

      {claims && (
        <Panel title={`核验清单 · ${claims.title}`}>
          <p className="sw-note">
            待核实 {claims.summary.pending} / 已核实 {claims.summary.verified} /
            已删除 {claims.summary.removed}（高风险 {claims.high_risk} 条）
          </p>
          {claims.claims.length === 0 ? <EmptyBlock>未发现承诺类表述</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>风险</th><th>类别</th><th>原文</th><th>状态</th><th>操作</th></tr></thead>
                <tbody>
                  {claims.claims.map((c) => (
                    <tr key={c.claim_hash} data-testid={`wb-claim-${c.claim_hash}`}>
                      <td>{c.level === 'high' ? '高' : '中'}</td>
                      <td>{c.category}</td>
                      <td className="sw-muted-clip">{c.text}</td>
                      <td>{c.status === 'verified' ? '已核实' : c.status === 'removed' ? '已删除' : '待核实'}</td>
                      <td>
                        {(['verified', 'removed', 'pending'] as const).map((st) => (
                          <button key={st} className="btn ghost sw-btn-xs"
                                  onClick={async () => {
                                    try {
                                      await api.setClaimStatus(claims.task_id, { claim_hash: c.claim_hash, status: st, claim_text: c.text, category: c.category })
                                      setClaims(await api.claimTask(claims.task_id) as unknown as typeof claims)
                                    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
                                  }}>{st === 'verified' ? '已核实' : st === 'removed' ? '已删除' : '重置'}</button>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="sw-tools">
            <button className="btn ghost" data-testid="wb-claims-copy"
                    onClick={async () => {
                      try {
                        const r = await api.claimBrief(claims.task_id) as { text: string }
                        await navigator.clipboard.writeText(r.text)
                        notify('核验清单已复制')
                      } catch (e) { notify((e as Error).message || '复制失败', 'err') }
                    }}>复制核验清单</button>
          </div>
        </Panel>
      )}

      {qhist && (
        <Panel title="质量历史">
          <p className="sw-note">最近评分（同一版本重复评分会各留一条，便于解释）</p>
          <div className="sw-scroll">
            <table>
              <thead><tr><th>分数</th><th>等级</th><th>任务版本</th><th>规则</th><th>时间</th><th>评分人</th></tr></thead>
              <tbody>
                {qhist.snapshots.map((s) => (
                  <tr key={s.id}><td>{s.score}</td><td>{s.grade}</td><td>v{s.task_version}</td>
                    <td>{s.rules_version}</td><td>{s.created_at}</td><td>{s.created_by}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {qhist.overrides.length > 0 && (
            <>
              <p className="sw-note">人工放行记录</p>
              <ul>
                {qhist.overrides.map((o) => (
                  <li key={o.id}>v{o.task_version} · {o.score} 分 · {o.approved_by} · {o.approved_at} · 理由：{o.reason}</li>
                ))}
              </ul>
            </>
          )}
          <button className="btn ghost" onClick={() => setQhist(null)}>关闭</button>
        </Panel>
      )}

      {diff && (
        <Panel title={`版本差异 v${diff.from} → v${diff.to}`}>
          <p className="sw-note"><span className="diff-add">+{diff.added}</span> / <span className="diff-del">-{diff.removed}</span></p>
          <pre className="diff-box">
            {diff.lines.map((l, i) => (
              <div key={i} className={l.type === 'add' ? 'diff-add' : l.type === 'del' ? 'diff-del' : l.type === 'hunk' ? 'diff-hunk' : ''}>
                {l.type === 'add' ? '+ ' : l.type === 'del' ? '- ' : '  '}{l.text}
              </div>
            ))}
          </pre>
          <button className="btn ghost" onClick={() => setDiff(null)}>关闭</button>
        </Panel>
      )}

      {tab === 'coverage' && (
        <Panel title="评分点逐一覆盖分析">
          <div className="sw-tools">
            <button className="btn ghost" data-testid="wb-cov-run"
                    onClick={async () => {
                      try { setCov(await api.qualityProject(pid) as unknown as typeof cov); setCovDetail(null) }
                      catch (e) { notify((e as Error).message || '分析失败', 'err') }
                    }}>重新分析</button>
            <span className="sw-note">按条款与方案正文的重合度计算；未覆盖≠会被否决，但通常是丢分点。</span>
          </div>
          {!cov ? <EmptyBlock>点「重新分析」查看每个评分点的条款覆盖情况</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>评分点</th><th>分值</th><th>覆盖率</th><th>已覆盖/部分/未覆盖</th><th>操作</th></tr></thead>
                <tbody>
                  {cov.items.map((it) => (
                    <tr key={it.item_id} data-testid={`wb-cov-${it.item_id}`}>
                      <td>{it.title}</td>
                      <td>{it.max_score ?? '—'}</td>
                      <td>{it.status === 'empty' ? '无正文' : `${(it.coverage_ratio * 100).toFixed(1)}%`}</td>
                      <td>{it.summary.covered} / {it.summary.partial} / {it.summary.missing}</td>
                      <td>
                        <button className="btn ghost sw-btn-xs"
                                onClick={async () => {
                                  try { setCovDetail(await api.qualityItem(pid, it.item_id) as unknown as typeof covDetail) }
                                  catch (e) { notify((e as Error).message || '读取失败', 'err') }
                                }}>看条款</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {covDetail && (
            <div className="sw-detail" data-testid="wb-cov-detail">
              <p><strong>{covDetail.item.name}</strong>（{covDetail.item.max_score} 分）　
                覆盖率 {(covDetail.coverage_ratio * 100).toFixed(1)}%　
                已覆盖 {covDetail.summary.covered} / 部分 {covDetail.summary.partial} / 未覆盖 {covDetail.summary.missing}</p>
              <ul>
                {covDetail.clauses.map((c, i) => (
                  <li key={i} className={c.status === 'covered' ? 'diff-add' : c.status === 'missing' ? 'diff-del' : ''}>
                    [{c.status}] {c.clause}
                    {c.missing_terms.length > 0 && <span className="sw-note">　缺：{c.missing_terms.slice(0, 5).join('、')}</span>}
                  </li>
                ))}
              </ul>
              <div className="sw-tools">
                <button className="btn ghost" data-testid="wb-cov-copy"
                        onClick={async () => {
                          try {
                            const r = await api.qualityBrief(pid, covDetail.item.id ?? 0) as { text: string }
                            await navigator.clipboard.writeText(r.text)
                            notify('补写清单已复制')
                          } catch (e) { notify((e as Error).message || '复制失败', 'err') }
                        }}>复制补写清单</button>
              </div>
            </div>
          )}
        </Panel>
      )}

      {tab === 'progress' && (
        <Panel title="编写进度与审核">
          {(ov.tasks || []).length === 0 ? <EmptyBlock>还没有编写任务</EmptyBlock> : (
            <div className="sw-scroll">
              <table>
                <thead><tr><th>任务</th><th>状态</th><th>版本</th><th>操作</th></tr></thead>
                <tbody>
                  {ov.tasks.map((t) => (
                    <tr key={t.id} data-testid={`wb-task-${t.id}`}>
                      <td>{t.title}</td>
                      <td>{STATUS_LABEL[t.status] || t.status}</td>
                      <td>v{t.version}</td>
                      <td>
                        <button className="btn ghost sw-btn-xs" onClick={() => { setEditing(t.id); setDraft('') }}>编辑</button>
                        <button className="btn ghost sw-btn-xs" data-testid={`wb-score-${t.id}`}
                                onClick={async () => {
                                  try { setQuality(await api.qualityScore(t.id) as unknown as typeof quality) }
                                  catch (e) { notify((e as Error).message || '评分失败', 'err') }
                                }}>质量分</button>
                        <button className="btn ghost sw-btn-xs" data-testid={`wb-override-${t.id}`}
                                onClick={async () => {
                                  const reason = window.prompt('质量分低于阈值时需人工放行，请填写理由（≥8 字）：')
                                  if (!reason) return
                                  try {
                                    await api.qualityOverride(t.id, reason)
                                    notify('已记录放行，可提交审核')
                                  } catch (e) { notify((e as Error).message || '放行失败（需审核权限）', 'err') }
                                }}>放行</button>
                        <button className="btn ghost sw-btn-xs" data-testid={`wb-qhist-${t.id}`}
                                onClick={async () => {
                                  try { setQhist(await api.qualityHistory(t.id) as unknown as typeof qhist) }
                                  catch (e) { notify((e as Error).message || '读取历史失败', 'err') }
                                }}>质量历史</button>
                        <button className="btn ghost sw-btn-xs" data-testid={`wb-claims-${t.id}`}
                                onClick={async () => {
                                  try { setClaims(await api.claimTask(t.id) as unknown as typeof claims) }
                                  catch (e) { notify((e as Error).message || '核验失败', 'err') }
                                }}>核验</button>
                        <button className="btn ghost sw-btn-xs" data-testid={`wb-diff-${t.id}`}
                                onClick={async () => {
                                  try { setDiff(await api.workbenchTaskDiff(t.id) as unknown as typeof diff) }
                                  catch (e) { notify((e as Error).message || '对比失败', 'err') }
                                }}>对比</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'pending_review')}>提交审核</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'approved')}>通过</button>
                        <button className="btn ghost sw-btn-xs" onClick={() => saveTask(t.id, '', 'rejected')}>退回</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {editing !== null && (
            <div className="sw-tools" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
              <textarea rows={10} data-testid="wb-task-editor" value={draft}
                        onChange={(e) => setDraft(e.target.value)}
                        placeholder="在此编写方案正文（保存后生成新版本）" />
              <div>
                <button className="btn ghost" data-testid="wb-insert-skeleton"
                        onClick={async () => {
                          try {
                            const kind = /售后/.test((ov?.tasks || []).find((x) => x.id === editing)?.title || '') ? 'after_sales'
                              : /进度|计划/.test((ov?.tasks || []).find((x) => x.id === editing)?.title || '') ? 'schedule'
                              : /培训/.test((ov?.tasks || []).find((x) => x.id === editing)?.title || '') ? 'training'
                              : 'technical'
                            const r = await api.qualitySkeleton(kind) as { text: string }
                            setDraft((draft ? draft + '\n\n' : '') + r.text)
                            notify('已插入写作骨架，按此结构填写')
                          } catch (e) { notify((e as Error).message || '插入失败', 'err') }
                        }}>插入写作骨架</button>
                <button className="btn" onClick={async () => {
                  await saveTask(editing, draft)
                  setEditing(null)
                }}>保存草稿</button>
                <button className="btn ghost" onClick={() => setEditing(null)}>关闭</button>
              </div>
            </div>
          )}
        </Panel>
      )}

      {detail && (
        <Panel title={`评分点详情 · ${detail.name}`}>
          <div className="sw-detail" data-testid="wb-detail-panel">
            <p><strong>A. 招标要求</strong><br />{detail.requirement || '待确认：未提取到该项原文'}</p>
            <p><strong>B. 评分规则</strong><br />{detail.requirement_name || '按招标评分表执行'}</p>
            <p><strong>C. 得分条件 / 满分</strong><br />满分 {detail.max_score} 分（招标分值只读，不可在编写中修改）</p>
            <p><strong>D. 需要准备的资料</strong><br />按招标要求提供对应证明材料（方案文本 / 证书 / 承诺函）</p>
            <p><strong>E. 方案编写方向</strong><br />先响应原文条款，再给实施方法与技术细节，避免空泛表述</p>
            <p><strong>F. 当前缺失内容</strong><br />
              {detail.has_evidence ? `已有证据 ${detail.evidence_count} 条` : '尚无证据记录'}
              {detail.task_status ? `；方案状态：${STATUS_LABEL[detail.task_status] || detail.task_status} v${detail.task_version}` : '；尚未创建编写任务'}
            </p>
            <p><strong>G. 人工审核意见</strong><br />在「编写进度与审核」中对任务提交审核并填写意见</p>
          </div>
          <div className="sw-tools">
            <button className="btn" onClick={() => { void newTask(detail); setDetail(null) }}>
              {detail.task_id ? '已有任务（去编写）' : '创建方案编写任务'}
            </button>
            <button className="btn ghost" onClick={() => setDetail(null)}>关闭</button>
          </div>
        </Panel>
      )}
    </>
  )
}
