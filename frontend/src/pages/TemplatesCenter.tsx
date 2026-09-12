import { PageTitle, Panel, Tag } from '../components'

type TemplateCategory = '技术' | '商务' | '价格' | '寻源'

interface TemplateEntry {
  name: string
  category: TemplateCategory
  from: string
  updated: string
}

const TEMPLATES: TemplateEntry[] = [
  { name: '技术方案（政务云）', category: '技术', from: '某省政务云项目 · 2025 中标', updated: '2026-08' },
  { name: '技术指标响应表', category: '技术', from: '企业通用模板', updated: '2026-08' },
  { name: '自主可控说明', category: '技术', from: '信创项目模板', updated: '2026-07' },
  { name: '售后服务方案', category: '商务', from: '企业通用模板', updated: '2026-08' },
  { name: '进度安排（甘特图）', category: '商务', from: '企业通用模板', updated: '2026-06' },
  { name: '报价测算表', category: '价格', from: '财务标准表', updated: '2026-08' },
  { name: '产品指标对比表', category: '寻源', from: '选型标准模板', updated: '2026-07' },
  { name: '问询函模板', category: '商务', from: '企业通用模板', updated: '2026-05' },
]

const catTag: Record<TemplateCategory, string> = {
  技术: 'blue',
  商务: 'purple',
  价格: 'amber',
  寻源: 'green',
}

export default function TemplatesCenter() {
  return (
    <>
      <PageTitle title="🗃️ 企业模板 / 知识库" sub="沉淀历史方案模板与知识资产，供各模块套用重写" />
      <div className="grid-3">
        {TEMPLATES.map((t) => (
          <Panel key={t.name} title={t.name} extra={<Tag tone={catTag[t.category]}>{t.category}</Tag>}>
            <div className="mini-stat"><span>来源</span><span className="ms-v" style={{ fontSize: 12 }}>{t.from}</span></div>
            <div className="mini-stat"><span>更新</span><span className="ms-v" style={{ fontSize: 12 }}>{t.updated}</span></div>
            <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
              <span className="btn ghost" style={{ padding: '5px 10px', fontSize: 12 }}>预览</span>
              <span className="btn ghost" style={{ padding: '5px 10px', fontSize: 12 }}>套用重写</span>
            </div>
          </Panel>
        ))}
      </div>
    </>
  )
}
