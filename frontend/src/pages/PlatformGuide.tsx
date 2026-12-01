import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { PageTitle, Panel } from '../components'

type Status = 'done' | 'partial' | 'wip' | 'todo' | 'blocked'

const STATUS_TEXT: Record<Status, string> = {
  done: '已完成', partial: '部分完成', wip: '开发中', todo: '尚未开发', blocked: '资料待补充',
}

type Module = {
  key: string
  name: string
  status: Status
  purpose: string
  entry: string
  steps: string[]
  needs: string
  result: string
  limits: string
}

const MODULES: Module[] = [
  {
    key: 'import', name: '招标资料导入', status: 'done',
    purpose: '把 DOCX / XLSX / PDF / TXT 或一段文字，一次性识别成项目与评分标准。',
    entry: '左侧菜单 → 招标资料智能导入（/import）',
    steps: ['拖入多个文件，或粘贴项目说明', '点「上传并解析」', '逐项核对字段；冲突项必须选择并点「确认」',
            '查看评分项与设备清单，核对合计是否与招标一致', '点「确认创建项目」'],
    needs: '招标文件（正文或扫描件转出的 DOCX）、评分表、设备清单',
    result: '生成投标项目 + 技术/商务/价格三张评分卡 + 设备技术要求 + 来源文件 SHA256',
    limits: '只做规则化识别，不编造字段；识别不到的显示「待确认」，需人工补。',
  },
  {
    key: 'project', name: '自动创建投标项目', status: 'done',
    purpose: '省掉手工先建项目、再逐条录评分项的过程。',
    entry: '同上（导入确认后自动建）或 左侧菜单 → 项目中心',
    steps: ['导入确认后自动生成', '在项目中心查看项目编号与评分卡'],
    needs: '同「招标资料导入」',
    result: '项目、评分卡、评分项、技术要求全部关联到同一项目',
    limits: '重复点「确认创建」不会重复建项目（幂等）。',
  },
  {
    key: 'tech', name: '技术评分管理', status: 'partial',
    purpose: '按评分项看要求、证据缺口、方案编写与审核状态。',
    entry: '项目 → 评分工作台 → 技术评分（/workbench/{项目ID}）',
    steps: ['打开项目评分工作台', '在「技术评分」看每项分值/要求/证据', '点「详情」看评分规则与资料缺口',
            '点「创建任务」生成方案编写任务',
            '「覆盖分析」页签：把招标评分细则拆成条款，逐条标已覆盖/部分/未覆盖，可复制补写清单',
            '「质量分」按九维打分（覆盖/参数/承诺/结构/针对性/证据/承诺风险/旧项目残留/空泛），低于 60 分不能提交审核',
            '低分要放行须点「放行」并填理由（需审核权限），记录留痕；「质量历史」可看每次评分与放行'],
    needs: '已导入的评分标准',
    result: '评分项清单 + 编写任务 + 审核状态',
    limits: 'AI 自动分析与建议得分尚未接入，本期只做人工编写与审核闭环。',
  },
  {
    key: 'biz', name: '商务评分管理', status: 'partial',
    purpose: '区分「证明材料型」与「方案编写型」商务评分项。',
    entry: '项目 → 评分工作台 → 商务评分',
    steps: ['打开商务评分页', '看每项得分条件与缺失材料', '售后/进度/培训等可直接创建编写任务'],
    needs: '企业资质、业绩合同、审计报告等',
    result: '商务评分清单 + 方案型任务的编写入口',
    limits: '证明材料上传与自动核验尚未开发，目前只记录证据条数。',
  },
  {
    key: 'price', name: '价格评审', status: 'partial',
    purpose: '按招标价格规则模拟报价与得分，看毛利与敏感度。',
    entry: '左侧菜单 → 价格评审工作台（/price-eval）',
    steps: ['填最高限价、成本、拟投标报价', '填竞争报价（可留空=情景模拟）',
            '选评分方法：最低价 / 算术平均 / 去极值平均 / 自定义扣分',
            '点「试算」看得分、偏离率、毛利、每分金额',
            '点「刷新曲线」看报价—得分曲线（每点用同一引擎重算基准价）',
            '可导出 Excel（6 个工作表含图表）与 PPT（含曲线页）','看敏感度表决定报价区间'],
    needs: '招标价格评分公式原文、最高限价、可参考的竞争报价',
    result: '评标基准价、偏离率、预计价格得分、毛利、敏感度与每 1 分金额',
    limits: '价格分只算不存；导出文件均标注「情景模拟，非正式报价依据」；正式模式仅读报价模块真实数据。',
  },
  {
    key: 'sourcing', name: '产品寻源', status: 'partial',
    purpose: '按技术参数匹配可投产品。',
    entry: '左侧菜单 → 产品寻源',
    steps: ['录入产品与参数', '按评分项参数筛选'],
    needs: '厂家规格书、检测报告',
    result: '产品库 + 参数匹配',
    limits: '参数比对需人工上传资料，自动比对未接入。',
  },
  {
    key: 'quote', name: '供应商报价', status: 'partial',
    purpose: '管理供应商正式报价并比价。',
    entry: '左侧菜单 → 报价中心',
    steps: ['建供应商', '录报价单与明细', '发起比价'],
    needs: '供应商盖章报价单',
    result: '报价版本与比价记录',
    limits: '正式报价需真实单据；无报价时不可锁定。',
  },
  {
    key: 'writing', name: '方案编写', status: 'partial',
    purpose: '按评分点写方案、存草稿、提交审核、留版本。',
    entry: '项目 → 评分工作台 → 标书框架 / 编写进度',
    steps: ['先「按评分项生成框架」', '在编写进度里点「编辑」写正文', '「保存草稿」→「提交审核」→「通过/退回」',
            '每次保存自动留版本'],
    needs: '招标评分细则、公司素材',
    result: '章节框架 + 方案正文 + 版本历史 + 审核状态',
    limits: 'AI 生成内容与外部 AI 任务包交接未接入，本期为人工编写。',
  },
  {
    key: 'template', name: '模板管理', status: 'partial',
    purpose: '上传历史方案，解析章节结构并匹配当前评分点，生成 AI 编写任务包。',
    entry: '左侧菜单 → 历史模板与 AI 编写（/templates?project=项目ID）',
    steps: ['选模板类型，一次多选 DOCX/XLSX/PDF/TXT 批量上传（最多 20 个）',
            '看上传队列：每个文件独立成功/失败，重复文件会提示并可按新解析器重建',
            '在左侧列表点开模板看章节结构（表格/工作表带行列数）',
            'PDF 跨页表格：重复表头且对齐的自动合并；仅"同列数+靠页底"的会标为「可能是续表」，需点「确认合并」或「保持独立」',
            '选目标评分点 → 点「匹配模板」看推荐',
            '点「复用分析」看可参考章节、旧项目专有内容、招标未覆盖项与建议目录',
            '点「生成任务包」→ 复制或下载 TXT',
            '把任务包交给外部 AI，回来后粘贴到「导入外部 AI 编写结果」→ 保存为草稿',
            '到编写进度里提交审核'],
    needs: '历史技术/售后/实施等方案文件，当前项目评分卡',
    result: '模板章节库（含表格结构）+ 匹配建议 + 复用分析 + AI 任务包 + 可审核草稿',
    limits: '不做自动改写；匹配按关键词相似度，仅供人工判断；第三方 API 直连生成未接入。',
  },
  {
    key: 'delivery', name: '成果包生成', status: 'done',
    purpose: '把章节正文冻结成可交付 ZIP，逐文件校验。',
    entry: '左侧菜单 → 交付成果包',
    steps: ['新建成果包', '加入章节', '冻结', '导出 ZIP'],
    needs: '已完成编写的章节',
    result: 'ZIP + manifest + 每文件 SHA256',
    limits: '只做 DOCX 与 ZIP；XLSX/PPTX 未开发。',
  },
  {
    key: 'quality_alerts', name: '质量预警与整改', status: 'partial',
    purpose: '把质量分低的问题列成预警，逐条建整改任务并追踪整改前后变化。',
    entry: '左侧菜单 → 质量预警与整改（/quality-alerts）',
    steps: ['按项目/类别/整改状态筛选预警',
            '看每条的问题、当前分数与修改建议',
            '点「处理中 / 已完成」记录整改状态',
            '点「对比」看整改前后的分数、维度与问题变化'],
    needs: '已有方案任务且评过分',
    result: '预警清单 + 整改状态 + 前后对比',
    limits: '预警来自每个任务最新一次评分；整改不会自动改正文，也不会自动提交审核。',
  },
  {
    key: 'quality_dash', name: '跨项目质量看板', status: 'partial',
    purpose: '横向看各项目方案质量：平均分、等级分布、低于阈值任务、薄弱评分点与趋势。',
    entry: '左侧菜单 → 跨项目质量看板（/quality-dashboard）',
    steps: ['打开看板，看总览（项目/任务/平均分/低于阈值数）',
            '看按项目汇总表，找最低分项目',
            '看「薄弱评分点」定位具体任务与首要问题',
            '看趋势图判断近期质量走向（红线为阈值）'],
    needs: '已有方案任务且至少评过一次分',
    result: '跨项目质量对比 + 薄弱项清单',
    limits: '只按每个任务最新一次评分统计；无方案或未评分的任务不计入平均分。',
  },
  {
    key: 'multi', name: '多格式文件导出', status: 'partial',
    purpose: '把项目内容导出为 Word / Excel / PPT，各格式用各自版式。',
    entry: '左侧菜单 → 多格式成果生成（/export?project=项目ID）',
    steps: ['选内容范围（总结/技术方案/商务方案/章节/评分点）',
            '选格式（DOCX/XLSX/PPTX）并填文件名',
            '点「生成预览」，看文档结构与风险提示',
            '勾选确认 → 生成并下载'],
    needs: '已导入的评分卡与方案章节',
    result: 'DOCX（封面+目录+章节+评分映射表+页码）/ XLSX（5-6 个工作表）/ PPTX（9 页含评分柱状图）',
    limits: 'Excel 报价表仅在存在真实报价时生成；图表为确定性统计，不含 AI 配图。',
  },
  {
    key: 'ai_provider', name: 'AI 直连编写', status: 'partial',
    purpose: '配置第三方模型，经人工确认后生成方案草稿。',
    entry: '左侧菜单 → AI Provider 配置；模板工作台 → 使用平台 AI 编写',
    steps: ['在 AI Provider 配置里填地址/模型/密钥并「测试」',
            '到模板工作台选项目、评分点、参考模板',
            '点「生成发送预览」，核对将发送的文本',
            '勾选确认 → 确认发送 → 得到草稿',
            '人工修改后提交审核'],
    needs: '可用的第三方模型服务与 API Key',
    result: 'AI 草稿（新版本），不覆盖已审核内容',
    limits: '未配置真实 Provider 时不可用；服务端校验模型与正文哈希，改内容/换模型都会使授权失效；发送内容不含整份招标文件/资质/报价。',
  },
  {
    key: 'deploy', name: '平台部署与数据管理', status: 'partial',
    purpose: 'NAS 正式运行 + 电脑独立运行，同一套代码。',
    entry: '运维（本页仅供了解）',
    steps: ['NAS 用 docker compose 启动', '电脑可用同版本本地启动'],
    needs: 'NAS 主机、PostgreSQL 卷、备份目录',
    result: 'NAS 已上线 144018 版本；PC 本地可运行',
    limits: '双端数据同步未设计；迁移与回滚脚本已备但需人工执行。',
  },
]

const RELEASES = [
  {
    tag: 'v1.5.0 · MULTIFORMAT_AUTHORING_01', date: '2026-11-30',
    added: ['多格式成果生成工作台：内容范围选择 → 结构预览 → 风险确认 → 下载',
            'DOCX 封面/目录/多级标题/评分映射表/页眉页脚页码',
            'XLSX 多工作表（评分明细、设备要求、偏差响应、商务材料、建设内容、说明）',
            'PPTX 9 页含原生评分柱状图（技术/商务/价格）',
            '导出前风险扫描（7×24、到场时限、质保、业绩等）须人工确认'],
    fixed: ['中文文件名下载不再失败（RFC5987 + ASCII 兜底）'],
    usable: ['DOCX / XLSX / PPTX 实际下载与打开'],
    pending: ['AI 配图生成', 'Excel 报价表（需真实报价）', '自定义模板主题'],
  },
  {
    tag: 'v1.4.9 · AI_PROVIDER_AUTHORING_01', date: '2026-11-30',
    added: ['AI Provider 配置：地址/模型/密钥（加密存储、掩码回显）、连接测试、SSRF 校验',
            'AI 直连编写：发送预览 → 人工确认 → 生成草稿 → 人工修改 → 审核',
            '取消发送不产生外部调用；已审核版本不被覆盖'],
    fixed: ['外部 AI 回传与平台直连两条路径统一落为新版本草稿'],
    usable: ['Provider 配置与测试', 'AI 草稿生成（需真实 Provider）'],
    pending: ['真实 Provider 凭据验收', '费用/额度统计', '批量生成'],
  },
  {
    tag: 'v1.4.7 · AI_TEMPLATE_WORKSPACE_01', date: '2026-11-30',
    added: ['历史模板库：DOCX/TXT/XLSX/PDF 上传、章节切分、旧项目专有内容标记',
            '评分点模板匹配（关键词 F1 排序，附可用/需替换章节）',
            'AI 编写任务包生成（12 段结构，含禁止编造事项），一键复制/下载 TXT',
            '外部 AI 结果回传：保存为新版本，不覆盖已审核内容'],
    fixed: ['模板匹配不再被超大文档刷分'],
    usable: ['模板上传与解析', '评分点匹配', '任务包复制', '外部 AI 回传'],
    pending: ['第三方 API 直连生成', 'DOCX 导出模板内容', '自动改写'],
  },
  {
    tag: 'v1.4.4 · 62671a2', date: '2026-11-30',
    added: ['价格评审工作台：最低价/平均价/去极值/自定义扣分四种规则，Decimal 精算',
            '输出基准价、偏离率、得分、毛利、敏感度与每 1 分金额'],
    fixed: ['价格评分不再只展示规则，可实际试算'],
    usable: ['价格试算与报价区间判断'],
    pending: ['价格分落库与历史对比', 'AI 生成', '模板复用', 'XLSX/PPTX'],
  },
  {
    tag: 'v1.4.3 · fd58276', date: '2026-11-30',
    added: ['评分工作台：技术/商务评分分区、评分点详情、方案任务编写与审核',
            '项目建设内容总结：一键生成、编辑保存、复制、导出 Word',
            '标书框架：按真实评分项生成章节并保留关联'],
    fixed: ['评分表按列精确抽取（18 项 / 60-15-25 与招标一致）'],
    usable: ['导入建项', '评分浏览', '方案编写与审核', '总结导出'],
    pending: ['价格评分计算', 'AI 生成', '模板复用', 'XLSX/PPTX'],
  },
  {
    tag: 'v1.4.2 · 159b479', date: '2026-11-29',
    added: ['导入页合计校验展示（表5 60/60 ✓）', '待确认评分项标记'],
    fixed: ['xlsx 解析 500', '真实文件不再返回演示项目信息'],
    usable: ['导入建项（含 xlsx）'],
    pending: ['评分工作台'],
  },
]

const FLOW = [
  ['上传招标文件', true, '招标资料智能导入'],
  ['自动解析', true, '导入页'],
  ['检查项目信息', true, '导入页字段表'],
  ['确认创建项目', true, '导入页「确认创建」'],
  ['检查评分标准', true, '评分工作台 → 技术/商务'],
  ['技术与商务评分分析', 'partial', '评分点详情（人工分析）'],
  ['方案编写', true, '标书框架 / 编写进度'],
  ['产品寻源', 'partial', '产品寻源页'],
  ['供应商报价', 'partial', '报价中心'],
  ['价格评审', 'partial', '价格评审工作台 /price-eval'],
  ['成果文件生成', true, '交付成果包 / 导出 Word'],
]

function Badge({ status }: { status: Status | boolean | 'partial' }) {
  const s: Status = status === true ? 'done' : status === false ? 'todo'
    : (status as Status)
  return <span className={`wb-badge wb-badge-${s}`}>{STATUS_TEXT[s]}</span>
}

export default function PlatformGuide() {
  const [tab, setTab] = useState<'modules' | 'releases' | 'guide' | 'flow'>('modules')
  const [q, setQ] = useState('')
  const [info, setInfo] = useState<{ version: string; commit: string; db_revision: string | null; env: string; mode: string; deployed: Record<string, boolean>; table_count: number } | null>(null)

  useEffect(() => {
    void (async () => {
      try { setInfo(await api.platformInfo()) } catch { setInfo(null) }
    })()
  }, [])

  // 模块 → 部署特征键：只有当前环境真的建了对应表，才认为该功能已部署
  const DEPLOY_KEY: Record<string, string> = {
    import: 'import', project: 'import', tech: 'workbench', biz: 'workbench',
    writing: 'workbench', delivery: 'delivery', quote: 'supplier',
  }
  const notDeployed = (key: string) => {
    const dk = DEPLOY_KEY[key]
    return !!(dk && info && info.deployed && info.deployed[dk] === false)
  }

  const shown = useMemo(
    () => MODULES.filter((m) => !q || m.name.includes(q) || m.purpose.includes(q)),
    [q],
  )
  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    MODULES.forEach((m) => { c[m.status] = (c[m.status] || 0) + 1 })
    return c
  }, [])

  return (
    <>
      <PageTitle title="平台功能总览与使用指南"
                 sub="这里能看到每个模块现在能不能用、怎么用、还缺什么" />

      <Panel title="当前运行环境">
        {info ? (
          <p className="sw-note" data-testid="guide-env">
            版本 <strong>{info.version}</strong> · 提交 <strong>{info.commit}</strong> ·
            数据库 <strong>{info.db_revision || '未知'}</strong> · 环境 <strong>{info.env}</strong>（{info.mode}）·
            业务表 {info.table_count} 张
          </p>
        ) : <p className="sw-note">环境信息读取失败（不影响其他功能）</p>}
      </Panel>

      <div className="sw-tabs" role="tablist">
        {([['modules', '功能总览'], ['releases', '最新进展'], ['guide', '使用指南'], ['flow', '新用户操作指引']] as const).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k}
                  className={`btn ghost ${tab === k ? 'active' : ''}`}
                  data-testid={`guide-tab-${k}`} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>

      {tab === 'modules' && (
        <Panel title="模块状态（按实际验收结果标注）">
          <p className="sw-note">
            已完成 {counts.done || 0} · 部分完成 {counts.partial || 0} ·
            尚未开发 {counts.todo || 0} · 资料待补充 {counts.blocked || 0}
          </p>
          <div className="sw-scroll">
            <table>
              <thead><tr><th>模块</th><th>状态</th><th>用途</th><th>入口</th><th>当前限制</th></tr></thead>
              <tbody>
                {MODULES.map((m) => (
                  <tr key={m.key} data-testid={`guide-module-${m.key}`}>
                    <td>{m.name}</td>
                    <td>
                      <Badge status={m.status} />
                      {notDeployed(m.key) && <span className="wb-badge wb-badge-todo" style={{ marginLeft: 6 }}>当前环境未部署</span>}
                    </td>
                    <td className="sw-muted-clip">{m.purpose}</td>
                    <td className="sw-muted-clip">{m.entry}</td>
                    <td className="sw-muted-clip">{m.limits}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {tab === 'releases' && (
        <Panel title="最新开发进展">
          {RELEASES.map((r) => (
            <div key={r.tag} style={{ marginBottom: 18 }}>
              <h3 style={{ margin: '4px 0' }}>{r.tag}　<span className="sw-note">{r.date}</span></h3>
              <p><strong>新增：</strong>{r.added.join('；')}</p>
              <p><strong>修复：</strong>{r.fixed.join('；')}</p>
              <p><strong>现在能用的：</strong>{r.usable.join('、')}</p>
              <p><strong>还没做的：</strong>{r.pending.join('、')}</p>
            </div>
          ))}
        </Panel>
      )}

      {tab === 'guide' && (
        <>
          <Panel title="查找模块">
            <input placeholder="输入模块名或用途关键词" value={q}
                   onChange={(e) => setQ(e.target.value)} data-testid="guide-search" />
          </Panel>
          {shown.map((m) => (
            <Panel key={m.key} title={`${m.name}　·　${STATUS_TEXT[m.status]}`}>
              <p><strong>用途：</strong>{m.purpose}</p>
              <p><strong>从哪里进入：</strong>{m.entry}</p>
              <p><strong>操作步骤：</strong></p>
              <ol>{m.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
              <p><strong>需要准备什么：</strong>{m.needs}</p>
              <p><strong>做完会得到什么：</strong>{m.result}</p>
              <p><strong>当前限制：</strong>{m.limits}</p>
            </Panel>
          ))}
        </>
      )}

      {tab === 'flow' && (
        <Panel title="从一份招标文件到投标成果">
          <ol>
            {FLOW.map(([name, ok, where]) => (
              <li key={name as string} style={{ marginBottom: 8 }}>
                <strong>{name as string}</strong>　<Badge status={ok as boolean} />
                <span className="sw-note">　位置：{where as string}</span>
              </li>
            ))}
          </ol>
          <p className="sw-note">
            标「尚未开发」的环节暂不可用，不要在客户端承诺已支持。
          </p>
        </Panel>
      )}
    </>
  )
}
