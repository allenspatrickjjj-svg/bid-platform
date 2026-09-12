import {
  PageTitle,
  Panel,
  Tag,
  useProjects,
  useProjectParam,
  useDashboard,
  ProjectSelect,
  LoadingBlock,
} from '../components'

type DocStatus = '已完成' | '进行中' | '未开始'

interface DocTypeEntry {
  name: string
  files: string[]
  status: DocStatus
}

const DOC_TYPES: DocTypeEntry[] = [
  { name: '招标文件', files: ['招标文件（正本）', '招标文件（副本）'], status: '已完成' },
  { name: '澄清文件', files: ['澄清回复函'], status: '已完成' },
  { name: '技术方案', files: ['技术方案书', '技术指标响应表', '自主可控说明'], status: '进行中' },
  { name: '商务文件', files: ['商务响应书', '售后服务方案', '进度安排表'], status: '进行中' },
  { name: '报价文件', files: ['报价表', '分项报价清单'], status: '未开始' },
  { name: '资质文件', files: ['企业资质证书', '业绩证明材料'], status: '已完成' },
  { name: '人员资料', files: ['项目团队名单', '人员证书'], status: '未开始' },
  { name: '最终投标文件', files: ['合稿装订', '电子标上传'], status: '未开始' },
]

const statusTag: Record<DocStatus, string> = {
  '已完成': 'green',
  '进行中': 'amber',
  '未开始': 'gray',
}

export default function DocumentsCenter() {
  const projects = useProjects()
  const [pid, setPid] = useProjectParam(projects)
  const id = pid ?? projects[0]?.id
  const d = useDashboard(id)

  if (!d) return <LoadingBlock />

  return (
    <>
      <PageTitle title="🗂️ 投标文件中心" sub="按章节管理投标文件，每个文件反向关联对应评分点" />
      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="panel-b" style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <span style={{ fontSize: 13, color: 'var(--text-2)' }}>当前项目：</span>
          <ProjectSelect projects={projects} value={id} onChange={setPid} />
        </div>
      </div>

      <div className="grid-2">
        {DOC_TYPES.map((t) => (
          <Panel key={t.name} title={t.name} extra={<Tag tone={statusTag[t.status]}>{t.status}</Tag>}>
            {t.files.map((f) => (
              <div className="mini-stat" key={f}><span>📄 {f}</span><span className="ms-v" style={{ color: 'var(--text-3)', fontWeight: 400, fontSize: 12 }}>草稿 v1</span></div>
            ))}
          </Panel>
        ))}
      </div>
    </>
  )
}
