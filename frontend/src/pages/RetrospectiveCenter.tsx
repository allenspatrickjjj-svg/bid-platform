import { useEffect, useState } from 'react'
import { PageTitle, Panel, Tag, StatCard, notify, EmptyBlock, LoadingBlock } from '../components'
import { api, defaultTenant, type Id } from '../api'

const TENANT = defaultTenant()

interface Tender {
  id: Id
  title: string
  tenderer?: string | null
  status: string
}

interface KnowledgeBase {
  id: Id
  code?: string | null
  document_count?: number
  retrospective_count?: number
}

interface KbDocument {
  id: Id
  title: string
  source?: string | null
  created_at?: string | null
}

interface FlywheelResult {
  review_id?: Id | null
  simulation_id?: Id | null
}

interface DepositResult {
  deposited?: boolean
  knowledge_document_ids?: Id[]
}

/**
 * V1.0-23/24 飞轮复盘 → 知识回流页（闭环末段）。
 *
 * 链路：飞轮编排（Ops→Review→Simulation）→ 人工 Accept → 复盘沉淀到投标经验库。
 * 【Knowledge Gate】「沉淀到经验库」按钮是显式人工确认动作（confirmed=true）；
 * 飞轮 run() 本身绝不沉淀。
 */
export default function RetrospectiveCenter() {
  const [tenders, setTenders] = useState<Tender[]>([])
  const [bases, setBases] = useState<KnowledgeBase[]>([])
  const [docs, setDocs] = useState<KbDocument[]>([])
  const [, setSelectedKb] = useState<Id | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      const [ts, bs] = await Promise.all([
        api.listTenders(TENANT) as unknown as Promise<Tender[]>,
        api.listKnowledgeBases(TENANT) as unknown as Promise<KnowledgeBase[]>,
      ])
      setTenders(ts)
      setBases(bs)
      const exp = bs.find((b) => b.code === 'bid-experience')
      if (exp) {
        setSelectedKb(exp.id)
        setDocs((await api.listKbDocuments(exp.id, TENANT)) as unknown as KbDocument[])
      }
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { void load() }, [])

  const runFlywheel = async (t: Tender) => {
    setBusy(`run-${t.id}`)
    try {
      const r = (await api.runFlywheel(TENANT, t.id)) as unknown as FlywheelResult
      notify(`飞轮编排完成：评审${r.review_id ? '#' + r.review_id : '（无方案）'} · 模拟${r.simulation_id ? '#' + r.simulation_id : '（无方案）'} · 未沉淀知识（待人工确认）`, 'ok')
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '飞轮编排失败', 'err')
    } finally { setBusy(null) }
  }

  const deposit = async (t: Tender) => {
    if (!window.confirm(`确认对「${t.title}」执行人工 Accept 后复盘沉淀？\n\n该动作表示结果已通过人工审核，复盘经验将写入企业投标经验库。`)) return
    setBusy(`dep-${t.id}`)
    try {
      const r = (await api.depositKnowledge(TENANT, t.id)) as unknown as DepositResult
      if (r.deposited) notify(`复盘已沉淀到投标经验库（文档 #${(r.knowledge_document_ids || []).join(',')}）`, 'ok')
      else notify('未产生沉淀文档', 'err')
      await load()
    } catch (e: unknown) {
      notify((e instanceof Error ? e.message : '') || '沉淀失败', 'err')
    } finally { setBusy(null) }
  }

  const expKb = bases.find((b) => b.code === 'bid-experience')
  const totalRetro = bases.reduce((s, b) => s + (b.retrospective_count || 0), 0)

  return (
    <>
      <PageTitle title="🔄 飞轮复盘与知识回流"
        sub="投标结果复盘 → 经验沉淀到企业投标经验库，形成「更多项目 → 更多知识 → 更强方案」飞轮" />

      <div className="grid-4 rc-gap-b">
        <StatCard label="在库招标" value={tenders.length} tone="blue" />
        <StatCard label="投标经验库" value={expKb ? expKb.document_count : 0} tone="teal" />
        <StatCard label="复盘沉淀文档" value={totalRetro} tone="green" />
        <StatCard label="知识库总数" value={bases.length} tone="purple" />
      </div>

      <div className="grid-2">
        <Panel title="投标项目（飞轮编排 + 复盘沉淀）">
          {loading ? <LoadingBlock /> : tenders.length === 0 ? (
            <EmptyBlock>暂无招标项目</EmptyBlock>
          ) : (
            <table>
              <thead><tr><th>招标</th><th>状态</th><th className="rc-col-ops">操作</th></tr></thead>
              <tbody>
                {tenders.map((t) => (
                  <tr key={t.id}>
                    <td>
                      <div className="rc-strong">{t.title}</div>
                      <div className="rc-meta">{t.tenderer || '—'}</div>
                    </td>
                    <td><Tag tone={t.status === 'active' ? 'green' : 'gray'}>{t.status}</Tag></td>
                    <td>
                      <span className="btn sm rc-mr"
                        onClick={() => void runFlywheel(t)}>
                        {busy === `run-${t.id}` ? '编排中…' : '▶ 飞轮编排'}
                      </span>
                      <span className="btn sm primary"
                        onClick={() => void deposit(t)}>
                        {busy === `dep-${t.id}` ? '沉淀中…' : '✓ 人工确认并沉淀'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="rc-note">
            🔒 <b>Knowledge Gate</b>：飞轮编排只做分析/评审/模拟，<b>不沉淀知识</b>；
            只有「人工确认并沉淀」（Human Accept）后，复盘经验才写入企业投标经验库。
          </div>
        </Panel>

        <Panel title="企业投标经验库（复盘沉淀）" extra={expKb ? <Tag tone="teal">{expKb.document_count} 篇</Tag> : null}>
          {!expKb ? (
            <EmptyBlock>投标经验库尚未生成。<br />对任一已中/已结项招标执行「人工确认并沉淀」后自动创建。</EmptyBlock>
          ) : docs.length === 0 ? (
            <EmptyBlock>经验库已创建，暂无复盘文档</EmptyBlock>
          ) : (
            <div>
              {docs.map((d) => (
                <div key={d.id} className="card rc-card">
                  <div className="rc-row-between">
                    <span className="rc-strong">{d.title}</span>
                    <Tag tone="green">复盘</Tag>
                  </div>
                  <div className="rc-sub">
                    来源：{d.source} · {d.created_at}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </>
  )
}
