import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Tpl = {
  id: number; name: string; kind: string; kind_label: string; scenario?: string
  original_project?: string; sha256: string; status: string; confirmed: boolean; uploaded_at?: string
}
type Section = { id: number; level: number; order_no: number; title: string; body: string; generic: boolean }
type Detail = Tpl & { sections: Section[] }
type Item = { item_id: number; name: string; max_score: number; requirement?: string }
type Match = { template_id: number; name: string; kind: string; score: number; matched_keywords: string[]; usable_sections: Array<{ order_no: number; title: string }>; specific_sections: Array<{ order_no: number; title: string }> }

export default function TemplateWorkspace() {
  const [params] = useSearchParams()
  const pid = Number(params.get('project') || 0)
  const [kinds, setKinds] = useState<Array<{ code: string; label: string }>>([])
  const [kind, setKind] = useState('')
  const [q, setQ] = useState('')
  const [list, setList] = useState<Tpl[]>([])
  const [cur, setCur] = useState<Detail | null>(null)
  const [items, setItems] = useState<Item[]>([])
  const [itemId, setItemId] = useState<number | null>(null)
  const [matches, setMatches] = useState<Match[]>([])
  const [pack, setPack] = useState('')
  const [taskId, setTaskId] = useState<number | null>(null)
  const [paste, setPaste] = useState('')
  const [meta, setMeta] = useState({ name: '', kind: 'after_sales', scenario: '', original_project: '' })
  const [busy, setBusy] = useState('')
  const [providers, setProviders] = useState<Array<{ id: number; name: string; model: string; enabled: boolean; api_key_masked: string }>>([])
  const [providerId, setProviderId] = useState<number | null>(null)
  const [pv, setPv] = useState<{ request_id: string; provider: string; model: string; payload: string; chars: number; flags: string[]; expires_at: string } | null>(null)
  const [ackSend, setAckSend] = useState(false)
  const [aiOut, setAiOut] = useState('')
  const [aiVer, setAiVer] = useState<number | null>(null)
  const [aiTaskId, setAiTaskId] = useState<number | null>(null)
  const [aiModel, setAiModel] = useState('')
  const [aiPayload, setAiPayload] = useState('')
  const [aiError, setAiError] = useState('')
  const [diff, setDiff] = useState<{ from: number; to: number; added: number; removed: number; lines: Array<{ type: string; text: string }> } | null>(null)

  useEffect(() => {
    void (async () => {
      try {
        const r = await api.aiProviders() as unknown as { providers: typeof providers }
        const list = (r.providers || []).filter((x) => x.enabled)
        setProviders(list)
        if (list.length && !providerId) setProviderId(list[0]!.id)
      } catch { /* 未配置 Provider 时保持空 */ }
    })()
  }, [providerId])

  const loadList = useCallback(async () => {
    try {
      const r = await api.templateList(kind || undefined, q || undefined)
      setList((r as { templates?: Tpl[] }).templates || [])
    } catch (e) { notify((e as Error).message || '加载模板失败', 'err') }
  }, [kind, q])

  useEffect(() => { void api.templateKinds().then((r) => setKinds((r as { kinds: typeof kinds }).kinds)) }, [])
  useEffect(() => { void loadList() }, [loadList])
  useEffect(() => {
    if (!pid) return
    void (async () => {
      try {
        const o = await api.workbenchOverview(pid) as unknown as { groups: Record<string, Item[]> }
        const all = [...(o.groups.technical || []), ...(o.groups.commercial || [])]
        setItems(all)
        if (all.length && !itemId) setItemId(all[0]!.item_id)
      } catch { /* 没有项目上下文时保持空 */ }
    })()
  }, [pid, itemId])

  const openDetail = async (id: number) => {
    try {
      setCur(await api.templateDetail(id) as unknown as Detail)
      setPack(''); setTaskId(null)
    } catch (e) { notify((e as Error).message || '读取模板失败', 'err') }
  }

  const upload = async (f: File | null) => {
    if (!f) return
    setBusy('上传解析中…')
    try {
      const r = await api.templateUpload(f, { ...meta, name: meta.name || f.name.replace(/\.[^.]+$/, '') })
      notify(`已上传，解析出 ${(r as { sections?: number }).sections ?? 0} 个章节`)
      await loadList()
    } catch (e) { notify((e as Error).message || '上传失败', 'err') }
    finally { setBusy('') }
  }

  const doMatch = async () => {
    if (!pid || !itemId) { notify('请先选择项目与评分点', 'err'); return }
    try {
      const r = await api.templateMatch(pid, itemId) as unknown as { matches: Match[]; note: string }
      setMatches(r.matches || [])
      if (!r.matches?.length) notify(r.note || '未找到合适模板')
    } catch (e) { notify((e as Error).message || '匹配失败', 'err') }
  }

  const genPack = async (templateId?: number) => {
    if (!pid || !itemId) { notify('请先选择项目与评分点', 'err'); return }
    try {
      const r = await api.workbenchTaskpack(pid, { score_item_id: itemId, template_id: templateId })
      setPack(r.text)
      notify('任务包已生成')
    } catch (e) { notify((e as Error).message || '生成失败', 'err') }
  }

  const copyPack = async () => {
    try { await navigator.clipboard.writeText(pack); notify('已复制，可直接粘贴到外部 AI') }
    catch { notify('复制失败，请手动选择', 'err') }
  }

  const downloadPack = () => {
    const blob = new Blob([pack], { type: 'text/plain;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `AI任务包-${itemId || 'item'}.txt`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const ensureTask = async () => {
    if (taskId) return taskId
    if (!pid || !itemId) throw new Error('缺少项目或评分点')
    const r = await api.createWorkbenchTask(pid, { score_item_id: itemId })
    setTaskId((r as { id: number }).id)
    return (r as { id: number }).id
  }

  const importDraft = async () => {
    if (!paste.trim()) { notify('请先粘贴 AI 返回内容', 'err'); return }
    try {
      const id = await ensureTask()
      const r = await api.importExternalDraft(id, paste, '外部 AI 回传')
      notify(`已保存为 v${(r as { version: number }).version}（${(r as { status: string }).status}），需人工审核`)
      setPaste('')
    } catch (e) { notify((e as Error).message || '回传失败', 'err') }
  }

  const selItem = useMemo(() => items.find((i) => i.item_id === itemId) || null, [items, itemId])

  return (
    <>
      <PageTitle title="历史模板与 AI 编写工作台"
                 sub="上传旧方案 → 解析章节 → 匹配评分点 → 生成任务包 → 外部 AI 回传 → 审核" />

      <Panel title="1. 上传模板">
        <div className="form-grid">
          <label className="field"><span>模板类型</span>
            <select value={meta.kind} onChange={(e) => setMeta({ ...meta, kind: e.target.value })} data-testid="tpl-kind">
              {kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
            </select></label>
          <label className="field"><span>模板名称（可空）</span>
            <input value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></label>
          <label className="field"><span>原项目名称（留档）</span>
            <input value={meta.original_project} onChange={(e) => setMeta({ ...meta, original_project: e.target.value })} /></label>
          <label className="field"><span>适用场景</span>
            <input value={meta.scenario} onChange={(e) => setMeta({ ...meta, scenario: e.target.value })} /></label>
          <label className="field full"><span>文件（DOCX / TXT / XLSX / PDF）</span>
            <input type="file" data-testid="tpl-file"
                   onChange={(e) => void upload(e.target.files?.[0] || null)} /></label>
        </div>
        {busy && <p className="sw-note">{busy}</p>}
      </Panel>

      <div className="tpl-grid">
        <Panel title="2. 模板库">
          <div className="sw-tools">
            <select value={kind} onChange={(e) => setKind(e.target.value)} data-testid="tpl-filter">
              <option value="">全部类型</option>
              {kinds.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
            </select>
            <input placeholder="搜索名称" value={q} onChange={(e) => setQ(e.target.value)} data-testid="tpl-search" />
          </div>
          {list.length === 0 ? <EmptyBlock>还没有模板，先上传一份历史方案</EmptyBlock> : (
            <ul className="tpl-list">
              {list.map((t) => (
                <li key={t.id} data-testid={`tpl-item-${t.id}`}
                    className={cur?.id === t.id ? 'active' : ''} onClick={() => void openDetail(t.id)}>
                  <strong>{t.name}</strong>
                  <span className="sw-note">　{t.kind_label} · {t.uploaded_at}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="3. 章节结构">
          {!cur ? <EmptyBlock>选择左侧模板查看章节</EmptyBlock> : (
            <>
              <p className="sw-note">SHA256 {cur.sha256.slice(0, 16)}… · 状态 {cur.status} ·
                {cur.confirmed ? ' 已人工确认' : ' 未确认'}
                <button className="btn ghost sw-btn-xs" style={{ marginLeft: 8 }}
                        onClick={async () => { await api.templateConfirm(cur.id); await openDetail(cur.id) }}>标记已确认</button>
              </p>
              <div className="sw-scroll">
                <table>
                  <thead><tr><th>#</th><th>章节</th><th>层级</th><th>可参考</th></tr></thead>
                  <tbody>
                    {cur.sections.map((s) => (
                      <tr key={s.id} data-testid={`tpl-sec-${s.id}`}>
                        <td>{s.order_no}</td>
                        <td title={s.body?.slice(0, 120)}>{s.title}</td>
                        <td>{s.level}</td>
                        <td>{s.generic ? '✔ 框架' : '✘ 旧项目专有'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Panel>

        <Panel title="4. 评分点与任务包">
          {!pid ? <EmptyBlock>从项目评分工作台进入可自动带入评分点</EmptyBlock> : (
            <>
              <label className="field full"><span>目标评分点</span>
                <select value={itemId ?? ''} onChange={(e) => setItemId(Number(e.target.value))} data-testid="tpl-item-select">
                  {items.map((i) => <option key={i.item_id} value={i.item_id}>{i.name}（{i.max_score} 分）</option>)}
                </select></label>
              <div className="sw-tools">
                <button className="btn ghost" onClick={doMatch} data-testid="tpl-match">匹配模板</button>
                <button className="btn" onClick={() => genPack(cur?.id)} disabled={!itemId} data-testid="tpl-taskpack">生成任务包</button>
              </div>
              {matches.length > 0 && (
                <div className="sw-detail">
                  <p><strong>推荐模板（按关键词 F1 排序，仅供人工判断）</strong></p>
                  {matches.map((m) => (
                    <p key={m.template_id} className="sw-note">
                      {m.name} · 相似度 {m.score}% · 可参考 {m.usable_sections.length} 节
                      {m.specific_sections.length > 0 && ` · 旧项目专有 ${m.specific_sections.length} 节需替换`}
                    </p>
                  ))}
                </div>
              )}
              {selItem && <p className="sw-note">当前评分点：{selItem.name}（{selItem.max_score} 分）</p>}
            </>
          )}
        </Panel>
      </div>

      {pack && (
        <Panel title="5. AI 编写任务包">
          <div className="sw-tools">
            <button className="btn ghost" onClick={copyPack} data-testid="tpl-copy">一键复制</button>
            <button className="btn ghost" onClick={downloadPack} data-testid="tpl-download">下载 TXT</button>
            <span className="sw-note">{pack.length} 字符</span>
          </div>
          <textarea rows={16} readOnly value={pack} data-testid="tpl-pack-text" />
        </Panel>
      )}

      <Panel title="6. 使用平台 AI 编写（第三方直连）">
        {providers.length === 0 ? (
          <EmptyBlock>还没有可用的 AI Provider，请先到「AI Provider 配置」新增并测试连接</EmptyBlock>
        ) : (
          <>
            <div className="form-grid">
              <label className="field"><span>模型（默认取 Provider 配置）</span>
                <input data-testid="ai-model" value={aiModel}
                       placeholder={providers.find((x) => x.id === providerId)?.model || ''}
                       onChange={(e) => setAiModel(e.target.value)} /></label>
              <label className="field"><span>Provider</span>
                <select data-testid="ai-provider" value={providerId ?? ''}
                        onChange={(e) => { setProviderId(Number(e.target.value)); setPv(null); setAiOut('') }}>
                  {providers.map((x) => <option key={x.id} value={x.id}>{x.name}（{x.model}）</option>)}
                </select></label>
            </div>
            <div className="sw-tools">
              <button className="btn ghost" data-testid="ai-preview"
                      onClick={async () => {
                        if (!pid || !itemId || !providerId) { notify('请先选项目、评分点与 Provider', 'err'); return }
                        try {
                          setAiError('')
                          const r = await api.aiAuthoringPreview({ project_id: pid, score_item_id: itemId, provider_id: providerId, template_id: cur?.id,
                            ...(aiModel ? { model: aiModel } : {}) }) as unknown as typeof pv
                          setPv(r); setAiPayload(r?.payload || ''); setAckSend(false); setAiOut('')
                        } catch (e) { const m = (e as Error).message || '预览失败'; setAiError(m); notify(m, 'err') }
                      }}>生成发送预览</button>
            </div>

            {pv && (
              <div className="sw-detail" data-testid="ai-preview-box">
                <p><strong>发送确认</strong>　Provider：{pv.provider} · 模型：{pv.model} · {pv.chars} 字符 · 有效期至 {pv.expires_at}</p>
                <p className="sw-note">将发送以下文本（不含整份招标文件、资质、报价）：</p>
                <textarea rows={10} data-testid="ai-payload-edit" value={aiPayload}
                          onChange={(e) => { setAiPayload(e.target.value); setAckSend(false) }}
                          style={{ width: '100%', fontFamily: 'inherit' }} />
                {aiPayload !== pv.payload && (
                  <p className="diff-add">正文已修改：需点「重新授权」生成新的发送授权，旧授权自动失效。</p>
                )}
                <div className="sw-tools">
                  <button className="btn ghost" data-testid="ai-repreview"
                          onClick={async () => {
                            try {
                              setAiError('')
                              const r = await api.aiAuthoringPreview({ project_id: pid, score_item_id: itemId, provider_id: providerId,
                                template_id: cur?.id, payload_text: aiPayload, ...(aiModel ? { model: aiModel } : {}) }) as unknown as typeof pv
                              setPv(r); setAiPayload(r?.payload || ''); setAckSend(false)
                              notify('已按修改后的正文重新生成授权')
                            } catch (e) { const m = (e as Error).message || '重新授权失败'; setAiError(m); notify(m, 'err') }
                          }}>重新授权</button>
                </div>
                {pv.flags.map((f, i) => <p key={i} className="sw-note">· {f}</p>)}
                <label className="sw-note" style={{ display: 'block', margin: '8px 0' }}>
                  <input type="checkbox" checked={ackSend} data-testid="ai-ack"
                         onChange={(e) => setAckSend(e.target.checked)} /> 我已确认以上内容可发送给该第三方模型
                </label>
                <div className="sw-tools">
                  <button className="btn" disabled={!ackSend} data-testid="ai-send"
                          onClick={async () => {
                            try {
                              setAiError('')
                              const r = await api.aiAuthoringRun(pv.request_id, true, {
                                ...(aiModel ? { model: aiModel } : {}),
                                payload_text: aiPayload,
                              }) as unknown as { content: string; version: number; task_id: number }
                              setAiOut(r.content); setAiVer(r.version); setAiTaskId(r.task_id); setDiff(null)
                              notify(`已生成草稿 v${r.version}，请人工核对后提交审核`)
                            } catch (e) { const m = (e as Error).message || '发送失败'; setAiError(m); notify(m, 'err') }
                          }}>确认发送</button>
                  <button className="btn ghost" data-testid="ai-cancel"
                          onClick={async () => {
                            try { await api.aiAuthoringCancel(pv.request_id); notify('已取消，未调用外部模型') }
                            catch (e) { notify((e as Error).message || '取消失败', 'err') }
                            finally { setPv(null); setAckSend(false) }
                          }}>取消发送</button>
                </div>
                {aiError && <p className="diff-del" data-testid="ai-error">发送失败：{aiError}</p>}
              </div>
            )}

            {aiOut && (
              <div className="sw-detail" data-testid="ai-result">
                <p><strong>AI 返回（v{aiVer} 草稿）</strong>　内容未经核验，仅供修改</p>
                <textarea rows={12} value={aiOut} data-testid="ai-output"
                          onChange={(e) => setAiOut(e.target.value)} />
                <div className="sw-tools">
                  <button className="btn ghost" data-testid="ai-diff" disabled={!aiTaskId}
                          onClick={async () => {
                            if (!aiTaskId) return
                            try { setDiff(await api.workbenchTaskDiff(aiTaskId) as unknown as typeof diff) }
                            catch (e) { notify((e as Error).message || '对比失败', 'err') }
                          }}>与旧草稿对比</button>
                  <span className="sw-note">已保存为新草稿；在「编写进度与审核」中提交审核后可导出 DOCX。</span>
                </div>
                {diff && (
                  <div className="sw-detail" data-testid="ai-diff-panel">
                    <p><strong>版本差异</strong>　v{diff.from} → v{diff.to}　
                      <span className="diff-add">+{diff.added}</span> / <span className="diff-del">-{diff.removed}</span></p>
                    <pre className="diff-box">
                      {diff.lines.map((l, i) => (
                        <div key={i} className={l.type === 'add' ? 'diff-add' : l.type === 'del' ? 'diff-del' : l.type === 'hunk' ? 'diff-hunk' : ''}>
                          {l.type === 'add' ? '+ ' : l.type === 'del' ? '- ' : '  '}{l.text}
                        </div>
                      ))}
                    </pre>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </Panel>

      <Panel title="7. 导入外部 AI 编写结果">
        <p className="sw-note">把外部 AI 返回的正文粘贴到这里；保存后进入待审核，不会覆盖已审核版本。</p>
        <textarea rows={8} value={paste} onChange={(e) => setPaste(e.target.value)}
                  placeholder="粘贴 AI 返回的方案正文…" data-testid="tpl-paste" />
        <div className="sw-tools">
          <button className="btn" onClick={importDraft} data-testid="tpl-import">保存为草稿</button>
          <span className="sw-note">保存后到「编写进度与审核」提交审核</span>
        </div>
      </Panel>
    </>
  )
}
