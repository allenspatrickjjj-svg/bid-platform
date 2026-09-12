import { useState } from 'react'
import { api, type Id, type UnknownRecord } from '../api'
import {
  PageTitle, Tag, Bar, useProjects, useProjectParam, useDashboard, ProjectSelect,
  useReload, FormModal, notify, confirmDelete, LoadingBlock, EmptyRow, type FormField,
} from '../components'

const catColor: Record<string, string> = { 技术: 'blue', 商务: 'purple', 价格: 'amber' }

const FIELDS: FormField[] = [
  { key: 'category', label: '评审类别', type: 'select', options: ['技术', '商务', '价格'], half: true, default: '技术' },
  { key: 'name', label: '评分点名称', half: true, required: true, placeholder: '如：技术方案' },
  { key: 'max_score', label: '满分', type: 'number', half: true, default: 0 },
  { key: 'target_score', label: '目标分', type: 'number', half: true, default: 0, hint: '不填则自动等于满分' },
  { key: 'current_score', label: '当前预估分', type: 'number', half: true, default: 0 },
  { key: 'status', label: '响应进度', type: 'select', options: ['未开始', '进行中', '已完成'], half: true, default: '未开始' },
  { key: 'requirement', label: '评审要求', type: 'textarea', rows: 2 },
  { key: 'strategy', label: '响应策略', type: 'textarea', rows: 2 },
]

// extends UnknownRecord：需作为 FormModal initial / api payload 传入（接口默认无隐式索引签名）
interface ScoreItem extends UnknownRecord {
  id: Id
  name: string
  category: string
  max_score: number
  target_score: number
  current_score: number
  status?: string
  strategy?: string
}

interface Dashboard { scores: ScoreItem[] }

export default function ScoreCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const [rk, bump] = useReload()
  const d = useDashboard(id, rk) as Dashboard | null
  const [cat, setCat] = useState('全部')
  const [editing, setEditing] = useState<ScoreItem | 'new' | null>(null)

  if (!d) return <LoadingBlock />
  const scores = d.scores.filter((s) => cat === '全部' || s.category === cat)
  const totalCur = d.scores.reduce((a, s) => a + s.current_score, 0)
  const totalMax = d.scores.reduce((a, s) => a + s.max_score, 0)

  const save = async (form: UnknownRecord) => {
    const payload = { ...form, project_id: id }
    if (editing === 'new') {
      await api.create('score', payload)
      notify('评分点已新增')
    } else if (editing) {
      await api.update('score', editing.id, payload)
      notify('评分点已更新，项目预计总分已重算')
    }
    setEditing(null)
    bump()
  }

  const del = async (s: ScoreItem) => {
    if (!confirmDelete(s.name)) return
    await api.remove('score', s.id)
    notify('评分点已删除')
    bump()
  }

  const achieved = async (s: ScoreItem) => {
    await api.update('score', s.id, { current_score: s.target_score, status: '已完成' })
    notify(`「${s.name}」已标记为达标`)
    bump()
  }

  return (
    <>
      <PageTitle title="📊 评审与评分中心" sub="逐项拆解评审标准，制定目标分与响应策略（修改后自动重算项目预计总分）" />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
          <span style={{ marginLeft: 'auto', fontSize: 13, color: 'var(--text-2)' }}>预计总分 <b style={{ fontSize: 16, color: 'var(--primary)' }}>{totalCur.toFixed(1)}</b> / {totalMax.toFixed(0)}</span>
        </div>
      </div>

      <div className="panel">
        <div className="panel-h">
          <div style={{ display: 'flex', gap: 8 }}>
            {['全部', '技术', '商务', '价格'].map((c) => (
              <button key={c} className={`nav-item ${cat === c ? 'active' : ''}`} style={{ padding: '4px 12px', width: 'auto' }} onClick={() => setCat(c)}>{c}</button>
            ))}
          </div>
          <div className="more">
            <button className="btn" onClick={() => setEditing('new')}>＋ 新增评分点</button>
          </div>
        </div>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead><tr><th>类别</th><th>评分点</th><th>满分</th><th>目标分</th><th>当前分</th><th>响应进度</th><th>响应策略</th><th style={{ textAlign: 'right' }}>操作</th></tr></thead>
            <tbody>
              {scores.map((s) => (
                <tr key={s.id}>
                  <td><Tag tone={catColor[s.category]}>{s.category}</Tag></td>
                  <td style={{ fontWeight: 600 }}>{s.name}</td>
                  <td>{s.max_score}</td>
                  <td>{s.target_score}</td>
                  <td><b style={{ color: s.current_score >= s.target_score ? 'var(--green)' : 'var(--amber)' }}>{s.current_score}</b></td>
                  <td style={{ minWidth: 110 }}><div className="progress-line"><Bar value={(s.current_score / s.max_score) * 100} tone={s.current_score >= s.target_score ? 'green' : 'amber'} /><span className="pct">{Math.round((s.current_score / s.max_score) * 100)}%</span></div></td>
                  <td style={{ color: 'var(--text-2)', maxWidth: 240 }}>{s.strategy}</td>
                  <td>
                    <div className="row-ops">
                      {s.status !== '已完成' && <span className="op" onClick={() => void achieved(s)}>标记达标</span>}
                      <span className="op" onClick={() => setEditing(s)}>编辑</span>
                      <span className="op danger" onClick={() => void del(s)}>删除</span>
                    </div>
                  </td>
                </tr>
              ))}
              {scores.length === 0 && (
                <EmptyRow cols={8}>该类别下暂无评分点，点击「＋ 新增评分点」添加</EmptyRow>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {editing && (
        <FormModal
          title={editing === 'new' ? '新增评分点' : `编辑评分点 · ${editing.name}`}
          fields={FIELDS}
          initial={editing === 'new' ? {} : editing}
          onSubmit={save}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
