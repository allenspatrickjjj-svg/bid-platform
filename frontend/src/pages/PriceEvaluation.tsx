import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PageTitle, Panel, notify } from '../components'

type Result = {
  method: string; base_price: string; our_price: string; deviation_pct: string
  score: string; base_score: string; formula: string
  valid_competitors: string[]; excluded_competitors: string[]
  is_scenario: boolean; warnings: string[]
  price_ratio_to_cap?: string; profit?: string; profit_pct?: string
  money_per_point?: string
  money_per_point_note?: string
  rule_confirmed?: boolean
  segmented?: boolean
  sensitivity: Array<{ delta_points?: number; delta_pct?: number; price: string; score: string }>
}

const METHODS = [
  ['lowest', '最低有效报价为基准'],
  ['average', '有效报价算术平均为基准'],
  ['trimmed_average', '去极值平均（≥3 家）'],
  ['deduction', '自定义扣分公式'],
] as const

export default function PriceEvaluation() {
  const [maxPrice, setMaxPrice] = useState('')
  const [cost, setCost] = useState('')
  const [ourPrice, setOurPrice] = useState('')
  const [competitors, setCompetitors] = useState('')
  const [method, setMethod] = useState<string>('deduction')
  const [baseMethod, setBaseMethod] = useState<string>('lowest')
  const [baseScore, setBaseScore] = useState('25')
  const [upPer, setUpPer] = useState('1')
  const [downPer, setDownPer] = useState('0.5')
  const [bonusPer, setBonusPer] = useState('')
  const [maxBonus, setMaxBonus] = useState('')
  const [floor, setFloor] = useState('0')
  const [segmented, setSegmented] = useState(false)
  const [segments, setSegments] = useState<Array<{ upto: string; per: string }>>([
    { upto: '5', per: '2' },
    { upto: '10', per: '3' },
  ])
  const [segmentsBelow, setSegmentsBelow] = useState<Array<{ upto: string; per: string }>>([
    { upto: '5', per: '0.5' },
    { upto: '10', per: '1' },
  ])
  const [res, setRes] = useState<Result | null>(null)
  const [mode, setMode] = useState<'scenario' | 'formal'>('scenario')
  const [curve, setCurve] = useState<{ samples: Array<{ price: number; score: number | null; base: number | null }>; current: { price: number; score: number; base: number }; cap: number; disclaimer: string; generated_at: string } | null>(null)
  const [quotes, setQuotes] = useState<{ rows: unknown[]; note: string } | null>(null)
  const [range, setRange] = useState({ low: '', high: '' })
  const [busy, setBusy] = useState(false)
  const [params] = useSearchParams()
  const projectId = params.get('project')
  const [ctx, setCtx] = useState<{ project: { name: string; code?: string }; max_price: string | null; price_score: number | null; rule_text: string; note: string } | null>(null)
  const [confirmed, setConfirmed] = useState(false)

  useEffect(() => {
    if (!projectId) return
    void (async () => {
      try {
        const c = await api.priceProjectContext(projectId)
        const data = c as unknown as typeof ctx
        setCtx(data)
        if (data?.max_price) setMaxPrice(String(data.max_price).replace(/\.00$/, ''))
        if (data?.price_score) setBaseScore(String(data.price_score))
      } catch (e) { notify((e as Error).message || '读取项目价格规则失败', 'err') }
    })()
  }, [projectId])

  const run = async () => {
    if (!ourPrice.trim()) { notify('请填写拟投标报价', 'err'); return }
    setBusy(true)
    try {
      const payload = {
        mode,
        max_price: maxPrice || undefined,
        cost: cost || undefined,
        our_price: ourPrice,
        competitors: competitors.split(/[\s,，;；\n]+/).filter(Boolean),
        rule: method === 'deduction'
          ? { method: 'deduction', base_method: baseMethod, base_score: baseScore,
              up_per_pct: upPer, down_per_pct: downPer, floor, confirmed,
              ...(bonusPer ? { down_bonus_per_pct: bonusPer, max_bonus: maxBonus || '0' } : {}),
              ...(segmented
                ? { segments: segments
                      .filter((r) => r.upto && r.per)
                      .map((r) => ({ upto_pct: r.upto, per_pct: r.per })) }
                : {}) }
          : { method, base_score: baseScore, confirmed },
      }
      const r = await api.priceSimulate(payload)
      setRes(r as unknown as Result)
    } catch (e) {
      notify((e as Error).message || '计算失败', 'err')
    } finally { setBusy(false) }
  }

  const buildPayload = () => ({
    mode,
    max_price: maxPrice || undefined,
    cost: cost || undefined,
    our_price: ourPrice,
    competitors: competitors.split(/[\s,，;；\n]+/).filter(Boolean),
    rule: method === 'deduction'
      ? { method: 'deduction', base_method: baseMethod, base_score: baseScore,
          up_per_pct: upPer, down_per_pct: downPer, floor, confirmed,
          ...(bonusPer ? { down_bonus_per_pct: bonusPer, max_bonus: maxBonus || '0' } : {}),
          ...(segmented
            ? { segments_above: segments.filter((r) => r.upto && r.per)
                  .map((r) => ({ upto_pct: r.upto, per_pct: r.per })),
                segments_below: segmentsBelow.filter((r) => r.upto && r.per)
                  .map((r) => ({ upto_pct: r.upto, per_pct: r.per })) }
            : {}) }
      : { method, base_score: baseScore, confirmed },
  })

  const loadCurve = async () => {
    try {
      const body = { ...buildPayload(), range_low: range.low || undefined, range_high: range.high || undefined }
      setCurve(await api.priceCurve(body) as unknown as typeof curve)
    } catch (e) { notify((e as Error).message || '曲线计算失败', 'err') }
  }

  const download = async (kind: 'xlsx' | 'pptx') => {
    try {
      const blob = kind === 'xlsx'
        ? await api.priceExportXlsx(Number(projectId || 0), buildPayload())
        : await api.priceExportPptx(Number(projectId || 0), buildPayload())
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = `价格分析.${kind}`; a.click()
      URL.revokeObjectURL(url)
      notify(`已导出 ${kind.toUpperCase()}`)
    } catch (e) { notify((e as Error).message || '导出失败', 'err') }
  }

  return (
    <>
      <PageTitle title="价格评审工作台"
                 sub="按招标规则模拟报价与得分：基准价、偏离率、得分、毛利与敏感度" />

      {ctx && (
        <Panel title={`项目：${ctx.project.name}${ctx.project.code ? '（' + ctx.project.code + '）' : ''}`}>
          <p className="sw-note">{ctx.note}</p>
          <p><strong>招标价格规则原文：</strong></p>
          <pre className="sw-detail" style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{ctx.rule_text || '未提取到价格规则原文，请手工填写'}</pre>
          <label className="sw-note" style={{ display: 'block', marginTop: 8 }}>
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} data-testid="pe-confirm" />{' '}
            我已按招标原文核对评分方法、基准价与扣分系数
          </label>
        </Panel>
      )}

      <Panel title="模式">
        <div className="sw-tools">
          <label className="sw-note"><input type="radio" checked={mode === 'scenario'}
                 onChange={() => { setMode('scenario'); setQuotes(null) }} data-testid="pe-mode-scenario" /> 情景模拟</label>
          <label className="sw-note"><input type="radio" checked={mode === 'formal'}
                 onChange={async () => {
                   setMode('formal')
                   if (projectId) {
                     try { setQuotes(await api.priceQuotes(Number(projectId)) as unknown as typeof quotes) }
                     catch { setQuotes({ rows: [], note: '暂无已核验报价' }) }
                   }
                 }} data-testid="pe-mode-formal" /> 正式报价分析</label>
        </div>
        {mode === 'formal' && (
          <p className="sw-note" data-testid="pe-formal-note">
            {quotes ? `${quotes.note}（${quotes.rows.length} 条）` : '读取报价模块…'}
          </p>
        )}
      </Panel>

      <Panel title="1. 报价与规则">
        <div className="form-grid">
          <label className="field"><span>最高限价（元）</span>
            <input data-testid="pe-cap" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} placeholder="如 939860" /></label>
          <label className="field"><span>项目成本（元，可选）</span>
            <input data-testid="pe-cost" value={cost} onChange={(e) => setCost(e.target.value)} placeholder="用于算毛利" /></label>
          <label className="field"><span>拟投标报价（元）</span>
            <input data-testid="pe-price" value={ourPrice} onChange={(e) => setOurPrice(e.target.value)} placeholder="如 900000" /></label>
          <label className="field"><span>价格满分</span>
            <input data-testid="pe-basescore" value={baseScore} onChange={(e) => setBaseScore(e.target.value)} /></label>
          <label className="field full"><span>竞争报价（逗号/换行分隔，可留空=情景模拟）</span>
            <textarea rows={3} data-testid="pe-competitors" value={competitors}
                      onChange={(e) => setCompetitors(e.target.value)} placeholder="如 920000, 960000" /></label>
          <label className="field"><span>评分方法</span>
            <select data-testid="pe-method" value={method} onChange={(e) => setMethod(e.target.value)}>
              {METHODS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select></label>
          {method === 'deduction' && (
            <>
              <label className="field"><span>基准价来源</span>
                <select value={baseMethod} onChange={(e) => setBaseMethod(e.target.value)}>
                  <option value="lowest">最低有效报价</option>
                  <option value="average">算术平均</option>
                  <option value="trimmed_average">去极值平均</option>
                </select></label>
              <label className="field"><span>高于基准每 1% 扣</span>
                <input value={upPer} onChange={(e) => setUpPer(e.target.value)} /></label>
              <label className="field"><span>低于基准每 1% 扣</span>
                <input value={downPer} onChange={(e) => setDownPer(e.target.value)} /></label>
              <label className="field"><span>最低分</span>
                <input value={floor} onChange={(e) => setFloor(e.target.value)} /></label>
              <label className="field"><span>低于基准每 1% 加（可空）</span>
                <input data-testid="pe-bonus" value={bonusPer} placeholder="如 0.5"
                       onChange={(e) => setBonusPer(e.target.value)} /></label>
              <label className="field"><span>加分上限（分）</span>
                <input data-testid="pe-maxbonus" value={maxBonus} placeholder="如 3"
                       onChange={(e) => setMaxBonus(e.target.value)} /></label>
              <label className="field"><span>扣分方式</span>
                <select data-testid="pe-seg-mode" value={segmented ? 'segment' : 'single'}
                        onChange={(e) => setSegmented(e.target.value === 'segment')}>
                  <option value="single">单一系数（每 1% 固定扣分）</option>
                  <option value="segment">分段扣分（按偏差区间）</option>
                </select></label>
            </>
          )}
        </div>

        {method === 'deduction' && segmented && (
          <div className="sw-detail" data-testid="pe-segments">
            <p><strong>分段扣分表</strong><span className="sw-note">　高于/低于基准各一套；偏差落在哪一段就按该段每 1% 累计扣分（超出最后一段按最后一段）</span></p>
            {([
              ['高于基准', 'above', segments, setSegments],
              ['低于基准', 'below', segmentsBelow, setSegmentsBelow],
            ] as const).map(([label, key, rows, setter]) => (
              <div key={key} data-testid={`pe-seg-${key}`}>
                <p className="sw-note"><strong>{label}</strong></p>
                <table>
                  <thead><tr><th>偏差上限（%）</th><th>该段每 1% 扣分</th><th>操作</th></tr></thead>
                  <tbody>
                    {rows.map((row, i) => (
                      <tr key={i}>
                        <td><input data-testid={`pe-seg-${key}-upto-${i}`} value={row.upto}
                                   onChange={(e) => setter(rows.map((r, j) => j === i ? { ...r, upto: e.target.value } : r))} /></td>
                        <td><input data-testid={`pe-seg-${key}-per-${i}`} value={row.per}
                                   onChange={(e) => setter(rows.map((r, j) => j === i ? { ...r, per: e.target.value } : r))} /></td>
                        <td><button className="btn ghost sw-btn-xs"
                                    onClick={() => setter(rows.filter((_, j) => j !== i))}>删除</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="sw-tools">
                  <button className="btn ghost sw-btn-xs" data-testid={`pe-seg-${key}-add`}
                          onClick={() => setter([...rows, { upto: '', per: '' }])}>＋ 添加一段</button>
                </div>
              </div>
            ))}
            <p className="sw-note">例：高于基准 0–5% 扣 2 分/%；低于基准填 <strong>负值</strong> 表示加分（-0.5 = 每 1% 加 0.5 分），加分总额受「加分上限」约束。</p>
          </div>
        )}

        <div className="sw-tools">
          <button className="btn" onClick={run} disabled={busy} data-testid="pe-run">{busy ? '计算中…' : '试算'}</button>
          <button className="btn ghost" onClick={() => { setRes(null); notify('已清空结果') }}>清空结果</button>
        </div>
        <p className="sw-note">价格规则只按你填写的公式计算；未填写竞争报价时结果为情景模拟，不代表真实评标结果。</p>
      </Panel>

      {res && (
        <>
          {res.is_scenario && (
            <Panel title="⚠ 情景模拟">
              <p className="sw-note">{res.warnings.join('；')}</p>
            </Panel>
          )}
          <Panel title="2. 计算结果">
            <div className="pe-grid" data-testid="pe-result">
              <div><span>评标基准价</span><strong>{res.base_price}</strong></div>
              <div><span>我方报价</span><strong>{res.our_price}</strong></div>
              <div><span>偏离率</span><strong>{res.deviation_pct}%</strong></div>
              <div><span>预计价格得分</span><strong data-testid="pe-score">{res.score}</strong></div>
              {res.price_ratio_to_cap && <div><span>占最高限价</span><strong>{res.price_ratio_to_cap}%</strong></div>}
              {res.profit && <div><span>毛利</span><strong>{res.profit}（{res.profit_pct}%）</strong></div>}
              {res.money_per_point
                ? <div><span>每 1 分对应金额</span><strong>{res.money_per_point} 元</strong></div>
                : <div><span>每 1 分对应金额</span><strong>不适用</strong></div>}
            </div>
            <p className="sw-note" data-testid="pe-formula">计算过程：{res.formula}</p>
            {res.segmented && <p className="sw-note">本次按分段扣分计算（每分金额取当前所处区间系数）。</p>}
            {res.money_per_point_note && <p className="sw-note">每分金额说明：{res.money_per_point_note}</p>}
            {res.excluded_competitors.length > 0 && (
              <p className="sw-note">已剔除无效报价：{res.excluded_competitors.join('、')}</p>
            )}
          </Panel>

          <Panel title="3. 价格得分曲线">
            <div className="sw-tools">
              <input placeholder="区间下界" value={range.low} style={{ width: 120 }}
                     onChange={(e) => setRange({ ...range, low: e.target.value })} />
              <input placeholder="区间上界" value={range.high} style={{ width: 120 }}
                     onChange={(e) => setRange({ ...range, high: e.target.value })} />
              <button className="btn ghost" onClick={loadCurve} data-testid="pe-curve">刷新曲线</button>
              <button className="btn ghost" onClick={() => download('xlsx')} data-testid="pe-export-xlsx">导出 Excel</button>
              <button className="btn ghost" onClick={() => download('pptx')} data-testid="pe-export-pptx">导出 PPT</button>
            </div>
            {!curve ? <p className="sw-note">点「刷新曲线」按同一评分引擎逐点计算</p> : (
              <CurveChart data={curve} />
            )}
            <p className="sw-note">{curve?.disclaimer || '情景模拟，非正式报价依据'}</p>
          </Panel>

          <Panel title="4. 敏感度（按当前分段公式）">
            <div className="sw-scroll">
              <table>
                <thead>
                  <tr>
                    <th>{res.sensitivity[0]?.delta_pct !== undefined ? '报价变动' : '分数档位'}</th>
                    <th>报价</th><th>预计得分</th>
                  </tr>
                </thead>
                <tbody>
                  {res.sensitivity.map((s, i) => (
                    <tr key={i}>
                      <td>{s.delta_pct !== undefined ? `${s.delta_pct > 0 ? '+' : ''}${s.delta_pct}%`
                        : `${(s.delta_points ?? 0) > 0 ? '+' : ''}${s.delta_points} 分`}</td>
                      <td>{s.price}</td><td>{s.score}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
    </>
  )
}


function CurveChart({ data }: { data: { samples: Array<{ price: number; score: number | null }>; current: { price: number; score: number }; cap: number } }) {
  const pts = data.samples.filter((s) => s.score !== null) as Array<{ price: number; score: number }>
  if (!pts.length) return <p className="sw-note">区间内没有有效报价点</p>
  const w = 720, h = 260, pad = 34
  const xs = pts.map((p) => p.price).concat([data.current.price, data.cap])
  const minX = Math.min(...xs), maxX = Math.max(...xs)
  const ys = pts.map((p) => p.score).concat([data.current.score])
  const minY = Math.min(...ys), maxY = Math.max(...ys)
  const sx = (v: number) => pad + ((v - minX) / (maxX - minX || 1)) * (w - pad * 2)
  const sy = (v: number) => h - pad - ((v - minY) / (maxY - minY || 1)) * (h - pad * 2)
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${sx(p.price).toFixed(1)},${sy(p.score).toFixed(1)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} data-testid="pe-curve-svg" role="img">
      <rect x="0" y="0" width={w} height={h} fill="transparent" />
      <line x1={pad} y1={h - pad} x2={w - pad} y2={h - pad} stroke="#c9d1d9" />
      <line x1={pad} y1={pad} x2={pad} y2={h - pad} stroke="#c9d1d9" />
      <path d={path} fill="none" stroke="#2f6feb" strokeWidth="2" />
      <circle cx={sx(data.current.price)} cy={sy(data.current.score)} r="5" fill="#d9480f" />
      <text x={sx(data.current.price) + 8} y={sy(data.current.score) - 8} fontSize="12" fill="#d9480f">
        当前 {data.current.price.toLocaleString()} 元 / {data.current.score} 分
      </text>
      <line x1={sx(data.cap)} y1={pad} x2={sx(data.cap)} y2={h - pad} stroke="#a12626" strokeDasharray="4 4" />
      <text x={sx(data.cap) - 90} y={pad + 12} fontSize="11" fill="#a12626">最高限价</text>
      <text x={pad} y={h - 8} fontSize="11" fill="#57606a">{minX.toLocaleString()}</text>
      <text x={w - pad - 60} y={h - 8} fontSize="11" fill="#57606a">{maxX.toLocaleString()}</text>
      <text x={4} y={pad + 4} fontSize="11" fill="#57606a">{maxY}</text>
      <text x={4} y={h - pad} fontSize="11" fill="#57606a">{minY}</text>
    </svg>
  )
}
