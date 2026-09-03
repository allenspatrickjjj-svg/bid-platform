import { useState } from 'react'
import { PageTitle, Panel, Tag, useProjects, useProjectParam, useDashboard, ProjectSelect } from '../components.jsx'

const catMeta = {
  技术: { icon: '⚙️', desc: '技术方案、技术指标、自主可控、三化、六性等评审内容解读与响应' },
  商务: { icon: '💼', desc: '资质、业绩、售后服务、进度安排等商务条款解读与响应' },
  价格: { icon: '💰', desc: '报价评分办法解读、价格策略与测算' },
}

export default function AnalysisCenter({ cat }) {
  const meta = catMeta[cat]
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const d = useDashboard(id)

  if (!d) return <div className="empty">加载中…</div>
  const items = d.scores.filter((s) => s.category === cat)

  return (
    <>
      <PageTitle title={`${meta.icon} ${cat}分析中心`} sub={meta.desc} />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
        </div>
      </div>
      <div className="grid-2">
        {items.map((s) => (
          <Panel key={s.id} title={`${s.name}（${s.max_score} 分）`} extra={<Tag tone="blue">{s.category}</Tag>}>
            <div style={{ fontSize: 13, color: 'var(--text-2)', marginBottom: 8 }}><b>评审要求：</b>{s.requirement}</div>
            <div style={{ fontSize: 13, marginBottom: 4 }}><b>响应策略：</b></div>
            <div style={{ background: 'var(--panel-2)', border: '1px solid var(--border-2)', borderRadius: 8, padding: 10, fontSize: 13, color: 'var(--text-2)' }}>{s.strategy || '（待制定策略）'}</div>
          </Panel>
        ))}
      </div>
    </>
  )
}
