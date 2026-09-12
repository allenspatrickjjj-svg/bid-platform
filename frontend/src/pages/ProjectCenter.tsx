import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type Id, type UnknownRecord } from '../api'
import {
  PageTitle, StatCard, Tag, Bar, useProjects, useReload, FormModal, notify, confirmDelete,
  StatGrid, EmptyRow, type FormField,
} from '../components'

const stageTag: Record<string, string> = {
  '获取招标文件': 'gray', '招标分析': 'gray', '评审分析': 'blue', '投标策略': 'blue',
  '产品寻源': 'purple', '产品选型': 'purple', '方案编制': 'blue', '成本报价': 'amber',
  '文件编制': 'amber', '内部审核': 'gray', '正式投标': 'gray', '开标结果': 'gray',
}
const riskTag: Record<string, string> = { '高': 'red', '中': 'amber', '低': 'green' }
const statusTag: Record<string, string> = { '中标': 'green', '未中标': 'red', '进行中': 'blue', '已暂停': 'gray' }

const STAGES = ['获取招标文件', '招标分析', '评审分析', '投标策略', '产品寻源', '产品选型', '方案编制', '成本报价', '文件编制', '内部审核', '正式投标', '开标结果']
const STATUSES = ['进行中', '中标', '未中标', '已暂停']

const FIELDS: FormField[] = [
  { key: 'name', label: '项目名称', required: true, placeholder: '如：某市智慧城市政务云平台建设项目' },
  { key: 'project_code', label: '项目编号', half: true },
  { key: 'tenderer', label: '招标单位', half: true },
  { key: 'agency', label: '代理机构', half: true },
  { key: 'owner', label: '项目负责人', half: true },
  { key: 'budget', label: '项目预算（万元）', type: 'number', half: true, default: 0 },
  { key: 'risk_level', label: '风险等级', type: 'select', options: ['低', '中', '高'], half: true, default: '低' },
  { key: 'deadline', label: '投标截止时间', type: 'date', half: true, hint: '自动计算剩余天数' },
  { key: 'open_time', label: '开标时间', half: true, default: '' },
  { key: 'stage', label: '当前阶段', type: 'select', options: STAGES, half: true, default: '获取招标文件' },
  { key: 'status', label: '项目状态', type: 'select', options: STATUSES, half: true, default: '进行中' },
  { key: 'scale', label: '建设规模', half: true },
  { key: 'description', label: '建设内容概况', type: 'textarea', rows: 3, placeholder: '简述本次建设内容，用于跨项目检索与 AI 方案生成' },
]

// useProjects 的契约只声明 id/name，本页需读更多字段 → 显式视图模型（extends UnknownRecord 便于作 FormModal initial）
interface ProjectRow extends UnknownRecord {
  id: Id
  name: string
  tenderer: string
  agency?: string | null
  owner: string
  stage: string
  status: string
  deadline?: string | null
  completion: number
  risk_level: string
}

export default function ProjectCenter() {
  const [rk, bump] = useReload()
  const projects = useProjects(rk) as unknown as ProjectRow[]
  const navigate = useNavigate()
  const [status, setStatus] = useState('全部')
  const [q, setQ] = useState('')
  const [editing, setEditing] = useState<ProjectRow | 'new' | null>(null)   // null | 'new' | project对象

  const filtered = projects.filter((p) =>
    (status === '全部' || p.status === status) &&
    (p.name + p.tenderer + p.owner + p.stage).includes(q))

  const counts: Record<string, number> = {
    全部: projects.length,
    进行中: projects.filter((p) => p.status === '进行中').length,
    中标: projects.filter((p) => p.status === '中标').length,
    未中标: projects.filter((p) => p.status === '未中标').length,
  }

  const save = async (form: UnknownRecord) => {
    if (editing === 'new') {
      await api.create('project', form)
      notify('项目已创建')
    } else if (editing) {
      await api.update('project', editing.id, form)
      notify('项目已更新')
    }
    setEditing(null)
    bump()
  }

  const del = async (p: ProjectRow) => {
    if (!confirmDelete(p.name)) return
    await api.remove('project', p.id)
    notify('项目已删除')
    bump()
  }

  return (
    <>
      <PageTitle
        title="📁 项目作战中心"
        sub="管理全部投标项目，跟踪项目阶段、完成度与风险"
        extra={<button className="btn" onClick={() => setEditing('new')}>＋ 新建项目</button>}
      />
      <StatGrid cols={4}>
        <StatCard label="全部项目" value={counts.全部} icon="📁" bg="var(--ic-blue)" tone="primary" />
        <StatCard label="进行中" value={counts.进行中} icon="🔄" bg="var(--ic-neutral)" />
        <StatCard label="已中标" value={counts.中标} icon="🏆" bg="var(--ic-red)" tone="up" />
        <StatCard label="未中标" value={counts.未中标} icon="📉" bg="var(--ic-green)" tone="down" />
      </StatGrid>

      <div className="panel">
        <div className="panel-h">
          <div style={{ display: 'flex', gap: 8 }}>
            {['全部', '进行中', '中标', '未中标'].map((s) => (
              <button key={s} className={`nav-item ${status === s ? 'active' : ''}`} style={{ padding: '4px 12px', width: 'auto' }} onClick={() => setStatus(s)}>{s} ({counts[s]})</button>
            ))}
          </div>
          <div className="more" style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <input placeholder="搜索项目 / 招标单位 / 负责人" value={q} onChange={(e) => setQ(e.target.value)}
              style={{ padding: '6px 10px', border: '1px solid var(--border)', borderRadius: 8, width: 220, fontSize: 13 }} />
          </div>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>项目名称</th><th>招标单位</th><th>代理机构</th><th>截止</th><th>阶段</th><th>完成度</th><th>风险</th><th>状态</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
            <tbody>
              {filtered.map((p) => (
                <tr className="hover-row" key={p.id}>
                  <td><span className="proj-name" onClick={() => navigate(`/project/${p.id}`)}>{p.name}</span></td>
                  <td>{p.tenderer}</td>
                  <td>{p.agency}</td>
                  <td>{(p.deadline || '').slice(0, 10)}</td>
                  <td><Tag tone={stageTag[p.stage] || 'gray'}>{p.stage}</Tag></td>
                  <td style={{ minWidth: 100 }}><div className="progress-line"><Bar value={p.completion} /><span className="pct">{p.completion}%</span></div></td>
                  <td><Tag tone={riskTag[p.risk_level] || 'gray'}>{p.risk_level}</Tag></td>
                  <td><Tag tone={statusTag[p.status] || 'gray'}>{p.status}</Tag></td>
                  <td>
                    <div className="row-ops">
                      <span className="op" onClick={() => setEditing(p)}>编辑</span>
                      <span className="op danger" onClick={() => void del(p)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <EmptyRow cols={9}>{projects.length ? '没有符合条件的项目' : '还没有项目，点击右上角「＋ 新建项目」开始'}</EmptyRow>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {editing && (
        <FormModal
          title={editing === 'new' ? '新建投标项目' : `编辑项目 · ${editing.name}`}
          fields={FIELDS}
          initial={editing === 'new' ? {} : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
          submitText={editing === 'new' ? '创建项目' : '保存修改'}
        />
      )}
    </>
  )
}
