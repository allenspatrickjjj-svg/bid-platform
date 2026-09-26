import React from 'react'
import { Panel, Tag, EmptyBlock } from '../components'

/**
 * Phase 37.2 — Business AI Context Preview（只读预览面板）。
 *
 * 指令二十一：最小可复用业务 UI，展示「本次 AI 将获得什么范围的信息」。
 * 纯展示组件：preview 数据由父组件注入（经 POST /api/business-ai/context-preview
 * 获取），本组件不发请求、不产生任何副作用（PREVIEW_SIDE_EFFECT=0）。
 *
 * 指令十六/二十一：不显示 raw prompt / secret / fake token / fake cost /
 * fake WorkBuddy online / fake progress。本阶段只做 PREVIEW，不提前实现
 * Global AI Execution Center / Result Workspace / Human Review / runtime monitor。
 */

const READINESS_TONE = { READY: 'green', BLOCKED: 'red' }
const AUTH_TONE = {
  CONFIRMED: 'green', LOCKED: 'green', APPROVED: 'green', HUMAN_FINAL: 'green',
  FROZEN: 'green', AUTHORITATIVE: 'green', AUTHORIZED: 'green',
  MISSING: 'red', NOT_CONFIRMED: 'red', NOT_LOCKED: 'red', NOT_FROZEN: 'red',
  NOT_AVAILABLE: 'amber', NOT_AUTHORIZED: 'amber', 'N/A': 'gray',
}

function ReadinessTag({ readiness }) {
  return <Tag tone={READINESS_TONE[readiness] || 'gray'}>{readiness}</Tag>
}

function AuthTag({ status }) {
  return <Tag tone={AUTH_TONE[status] || 'gray'}>{status}</Tag>
}

export function ContextPreviewPanel({ preview }) {
  if (!preview) {
    return <EmptyBlock>尚未生成上下文预览</EmptyBlock>
  }
  const sources = preview.authoritative_sources || []
  const missing = preview.missing_required || []
  const warnings = preview.warnings || []
  return (
    <div className="ctx-preview">
      <Panel title="Business AI 上下文预览" extra={<ReadinessTag readiness={preview.context_readiness} />}>
        <div className="ctx-preview-meta">
          <span className="ctx-preview-k">任务</span><span className="ctx-preview-v">{preview.task_type}</span>
          <span className="ctx-preview-k">执行方式</span><span className="ctx-preview-v">{preview.execution_mode}</span>
          <span className="ctx-preview-k">业务域</span><span className="ctx-preview-v">{preview.business_domain}</span>
          {preview.formal_target && (
            <React.Fragment>
              <span className="ctx-preview-k">正式目标</span><span className="ctx-preview-v">{preview.formal_target}</span>
            </React.Fragment>
          )}
        </div>
        <div className="ctx-preview-note">{preview.preview_note}</div>
      </Panel>

      <Panel title={`将提供给 AI 的信息类别（${(preview.included_categories || []).length}）`}>
        {sources.length === 0 ? (
          <EmptyBlock compact>本任务无需业务上下文类别</EmptyBlock>
        ) : (
          <div className="ctx-preview-sources">
            {sources.map((s) => (
              <div key={s.category} className={`ctx-preview-src ${s.included ? 'is-included' : 'is-excluded'}`}>
                <div className="ctx-preview-src-h">
                  <span className="ctx-preview-src-name">{s.category}</span>
                  {s.required && <Tag tone="blue">必需</Tag>}
                  <AuthTag status={s.authority_status} />
                </div>
                <div className="ctx-preview-src-d">{s.note}</div>
                <div className="ctx-preview-src-p">
                  来源：{s.source_provenance || '—'}
                  {s.source_version != null && s.source_version !== '' && ` · 版本 ${s.source_version}`}
                  {s.source_count > 0 && ` · ${s.source_count} 项`}
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      {missing.length > 0 && (
        <Panel title="缺失的必要正式输入">
          <div className="ctx-preview-missing">
            {missing.map((m, i) => (
              <div key={i} className="ctx-preview-missing-item">
                <Tag tone="red">缺失</Tag>
                <span className="ctx-preview-missing-cat">{m.category}</span>
                <span className="ctx-preview-missing-why">{m.reason}</span>
              </div>
            ))}
          </div>
        </Panel>
      )}

      {warnings.length > 0 && (
        <Panel title="警告">
          <ul className="ctx-preview-warnings">
            {warnings.map((w, i) => <li key={i}>{w}</li>)}
          </ul>
        </Panel>
      )}
    </div>
  )
}

export default ContextPreviewPanel
