import { useEffect, useState } from 'react'
import { AddButton, EmptyBlock, LoadingBlock, PageTitle, Panel, Tag, notify } from '../components'
import { api, defaultTenant } from '../api'

const tone: Record<string, string> = { DRAFT: 'blue', REVIEWING: 'amber', FROZEN: 'green', SUPERSEDED: 'gray' }

export default function BidAssemblyWorkspace() {
  const tenantId = defaultTenant()
  const [tenders, setTenders] = useState<any[]>([])
  const [tenderId, setTenderId] = useState<number | null>(null)
  const [assembly, setAssembly] = useState<any>(null)
  const [version, setVersion] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [finding, setFinding] = useState<any>(null)

  useEffect(() => { api.listCanonicalTenders(tenantId).then((r: any) => {
    const items = r?.items || []; setTenders(items); if (items[0]) setTenderId(Number(items[0].tender_id ?? items[0].id))
  }).catch((e: any) => notify(`加载招标失败：${e.message}`, 'err')) }, [tenantId])

  const run = async (fn: () => Promise<any>, message: string) => {
    setBusy(true)
    try { const result = await fn(); notify(message); return result }
    catch (e: any) { notify(e?.message || String(e), 'err'); throw e }
    finally { setBusy(false) }
  }
  const ensure = async () => {
    if (!tenderId) return
    const a = await run(() => api.ensureBidAssembly(tenderId, tenantId), '投标文件组装工作区已就绪')
    setAssembly(a); const current = a.versions?.find((v: any) => v.status === 'FROZEN') || a.versions?.at(-1); setVersion(current || null)
  }
  const createVersion = async () => {
    const v = await run(() => api.createBidAssemblyVersion(assembly.id, tenantId), '已创建草稿版本'); setVersion(v)
    setAssembly(await api.getBidAssembly(assembly.id, tenantId))
  }
  const addItem = async () => {
    const key = window.prompt('章节标识（如 technical-solution）'); if (!key) return
    const title = window.prompt('章节标题'); if (!title) return
    const v = await run(() => api.addBidManifestItem(version.id, { item_key: key, title, category: 'TECHNICAL', sequence_no: (version.items?.length || 0) + 1, required: true }, tenantId), '章节已加入清单')
    setVersion(v)
  }
  const bind = async (item: any) => {
    const sourceType = window.prompt('权威来源类型', 'SCORECARD'); if (!sourceType) return
    const sourceId = window.prompt('权威来源 ID'); if (!sourceId) return
    await run(() => api.bindBidAssemblySource(item.id, sourceType, Number(sourceId), tenantId), '来源已由服务端校验并绑定')
    const a = await api.getBidAssembly(assembly.id, tenantId); setAssembly(a); setVersion(a.versions.find((v: any) => v.id === version.id))
  }
  const validate = async () => setFinding(await run(() => api.validateBidAssembly(version.id, tenantId), '校验完成'))
  const submit = async () => setVersion(await run(() => api.submitBidAssemblyReview(version.id, tenantId), '已提交人工复核'))
  const freeze = async () => {
    const r = await run(() => api.freezeBidAssembly(version.id, tenantId), '正式投标文件包已冻结'); setVersion(r.version)
    const blob = await api.downloadBidArtifact(r.artifact.id, tenantId); const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = r.artifact.file_name; anchor.click(); URL.revokeObjectURL(url)
  }
  const revise = async () => setVersion(await run(() => api.reviseBidAssembly(version.id, tenantId), '已创建修订草稿；原冻结版本仍有效'))

  return <div>
    <PageTitle title="投标文件组装工作区" sub="权威来源 → 清单 → 校验 → 人工复核 → 不可变快照与 DOCX 制品" />
    <Panel title="选择招标">
      <select aria-label="选择招标" value={tenderId || ''} onChange={e => setTenderId(Number(e.target.value))}>
        {tenders.map((t: any) => <option key={t.tender_id ?? t.id} value={t.tender_id ?? t.id}>{t.title}</option>)}
      </select> <AddButton onClick={ensure}>打开组装工作区</AddButton>
    </Panel>
    {busy && <LoadingBlock />}
    {assembly && <Panel title={assembly.name} extra={<AddButton onClick={createVersion}>新建版本</AddButton>}>
      {!version ? <EmptyBlock>尚无组装版本</EmptyBlock> : <>
        <div style={{display:'flex', gap:8, alignItems:'center'}}><b>v{version.version_no}</b><Tag tone={tone[version.status] || 'gray'}>{version.status}</Tag></div>
        <div style={{margin:'12px 0'}}>
          {version.status !== 'FROZEN' && <AddButton onClick={addItem}>添加清单章节</AddButton>} {' '}
          <button onClick={validate}>运行校验</button> {' '}
          {version.status === 'DRAFT' && <button onClick={submit}>提交人工复核</button>} {' '}
          {version.status === 'REVIEWING' && <button onClick={freeze}>冻结并生成 DOCX</button>} {' '}
          {version.status === 'FROZEN' && <button onClick={revise}>创建修订版本</button>}
        </div>
        {(version.items || []).length === 0 ? <EmptyBlock>清单为空</EmptyBlock> : (version.items || []).map((item: any) =>
          <div className="card" key={item.id} style={{marginBottom:8}}><b>{item.sequence_no}. {item.title}</b> <Tag>{item.category}</Tag>
            <div>来源：{item.sources?.length ? item.sources.map((s: any) => `${s.source_type}#${s.source_id}@${s.source_version}`).join('、') : '尚未绑定'}</div>
            {version.status !== 'FROZEN' && <button onClick={() => bind(item)}>绑定权威来源</button>}
          </div>)}
        {finding && <div>{finding.findings?.map((f: any) => <p key={f.id}><Tag tone={f.severity === 'BLOCKER' ? 'red' : 'amber'}>{f.severity}</Tag> {f.message}</p>)}</div>}
      </>}
    </Panel>}
  </div>
}
