import { useCallback, useEffect, useState } from 'react'
import {
  PageTitle, Panel, Tag, Modal, LoadingBlock, EmptyBlock, notify,
} from '../components'
import { api, type BuiltinTemplateSummary, type BuiltinTemplateDetail } from '../api'

const TYPE_TONE: Record<string, string> = {
  技术方案: 'blue',
  商务方案: 'purple',
  服务与运维方案: 'green',
}

// D-02（Phase 53）：本页只接「内置官方模板包」的目录/详情/采纳。
// 内置包是平台预置的只读结构资产（章节骨架 + 写作指引），不含任何具体招标事实、
// 评分条款或客户信息；采纳只在本租户复制一份骨架（human_approval_state=PENDING，
// 不冒充已评审）。AI 按模板扩写正文不在本页范围。
export default function TemplatesCenter() {
  const [items, setItems] = useState<BuiltinTemplateSummary[] | null>(null)
  const [detail, setDetail] = useState<BuiltinTemplateDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  // 本会话内已成功采纳/已存在副本的模板 code（用于按钮态）。
  const [adopted, setAdopted] = useState<Record<string, boolean>>({})
  const [busyCode, setBusyCode] = useState<string | null>(null)

  const load = useCallback(() => {
    api.listBuiltinTemplates()
      .then((rows) => setItems(rows))
      .catch((e) => {
        notify(e instanceof Error ? e.message : '内置模板加载失败', 'err')
        setItems([])
      })
  }, [])

  useEffect(() => { load() }, [load])

  const openDetail = (code: string) => {
    setDetailLoading(true)
    setDetail(null)
    api.getBuiltinTemplate(code)
      .then((d) => setDetail(d))
      .catch((e) => notify(e instanceof Error ? e.message : '模板详情加载失败', 'err'))
      .finally(() => setDetailLoading(false))
  }

  const adopt = async (code: string) => {
    setBusyCode(code)
    try {
      const r = await api.adoptBuiltinTemplate(code)
      // 后端幂等：首次采纳 r.adopted=true；重复采纳返回既有行 r.adopted=false。
      setAdopted((m) => ({ ...m, [code]: true }))
      notify(
        r.adopted
          ? '已采纳为本租户模板副本（状态 PENDING，需经质量评审/项目确认后再用）'
          : '本租户此前已采纳过该模板（幂等，未重复创建）',
      )
    } catch (e) {
      notify(e instanceof Error ? e.message : '采纳失败', 'err')
    } finally {
      setBusyCode(null)
    }
  }

  if (!items) {
    return (
      <>
        <PageTitle
          title="🗃️ 企业模板 / 知识库"
          sub="内置官方模板包：平台预置的章节骨架与写作指引，不含具体招标事实/评分条款/客户信息；可查看结构并采纳为本租户副本后再行修改或派生。"
        />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageTitle
        title="🗃️ 企业模板 / 知识库"
        sub="内置官方模板包：平台预置的章节骨架与写作指引，不含具体招标事实/评分条款/客户信息；可查看结构并采纳为本租户副本后再行修改或派生。"
      />

      <Panel title="内置官方模板包（平台预置 · 只读）">
        <p className="tp-notice">
          以下模板仅提供<strong>结构性写法指引</strong>，所有分值、金额、工期与客户信息
          都须以招标文件、澄清结果与合同为准，模板不代填任何事实。
        </p>
        {items.length === 0 && <EmptyBlock>暂无内置模板</EmptyBlock>}
        <div className="grid-3">
          {items.map((t) => (
            <Panel
              key={t.code}
              title={t.name}
              extra={<Tag tone={TYPE_TONE[t.template_type] || 'gray'}>{t.template_type}</Tag>}
            >
              <p className="tp-summary">{t.summary}</p>
              <div className="mini-stat"><span>章节数</span><span className="ms-v tp-sm">{t.chapter_count}</span></div>
              <div className="mini-stat"><span>来源</span><span className="ms-v tp-sm">平台预置</span></div>
              <div className="tp-actions">
                <span className="btn ghost tp-btn-sm" onClick={() => openDetail(t.code)}>查看结构</span>
                {adopted[t.code] ? (
                  <Tag tone="amber">已采纳 · 待评审</Tag>
                ) : (
                  <span
                    className={`btn tp-btn-sm${busyCode === t.code ? ' tp-busy' : ''}`}
                    onClick={() => { if (busyCode !== t.code) void adopt(t.code) }}
                  >
                    {busyCode === t.code ? '采纳中…' : '采纳为本租户模板'}
                  </span>
                )}
              </div>
            </Panel>
          ))}
        </div>
      </Panel>

      {detail !== null && (
        <Modal
          title={`${detail.name} · 章节结构与写作指引`}
          onClose={() => setDetail(null)}
          width={680}
          footer={
            <>
              <span className="btn ghost tp-btn-sm" onClick={() => setDetail(null)}>关闭</span>
              {adopted[detail.code] ? (
                <Tag tone="amber">已采纳 · 待评审</Tag>
              ) : (
                <span
                  className={`btn tp-btn-sm${busyCode === detail.code ? ' tp-busy' : ''}`}
                  onClick={() => { if (busyCode !== detail.code) void adopt(detail.code) }}
                >
                  {busyCode === detail.code ? '采纳中…' : '采纳为本租户模板'}
                </span>
              )}
            </>
          }
        >
          <div className="tp-detail-head">
            <Tag tone={TYPE_TONE[detail.template_type] || 'gray'}>{detail.template_type}</Tag>
            <Tag tone="gray">平台预置 · 只读</Tag>
          </div>
          <p className="tp-notice">
            采纳仅复制骨架，副本状态为 <strong>PENDING（未评审）</strong>；
            采纳不改变内置模板，后续可在本租户内自由修改/派生，互不影响。
          </p>
          {detailLoading && <LoadingBlock compact />}
          <ol className="tp-chapters">
            {detail.chapters.map((ch, i) => (
              <li key={`${ch.title}-${i}`} className="tp-chapter">
                <div className="tp-ch-title">第 {i + 1} 章 · {ch.title}</div>
                <div className="tp-sections">
                  {ch.sections.map((s) => <span key={s} className="tp-sec">{s}</span>)}
                </div>
                <p className="tp-guide">✎ {ch.guide}</p>
              </li>
            ))}
          </ol>
        </Modal>
      )}
    </>
  )
}
