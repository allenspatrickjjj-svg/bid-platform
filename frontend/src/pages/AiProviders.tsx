import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { PageTitle, Panel, EmptyBlock, notify } from '../components'

type Provider = {
  id: number; name: string; base_url: string; model: string
  api_key_masked: string; timeout_s: number; enabled: boolean; note?: string
  last_test_at?: string | null; last_test_ok?: boolean; last_test_error?: string | null
}

const BLANK = { name: '', base_url: '', model: '', api_key: '', timeout_s: '60', note: '' }

export default function AiProviders() {
  const [rows, setRows] = useState<Provider[]>([])
  const [privateAllowed, setPrivateAllowed] = useState(false)
  const [form, setForm] = useState({ ...BLANK })
  const [editing, setEditing] = useState<number | null>(null)
  const [busy, setBusy] = useState('')

  const load = useCallback(async () => {
    try {
      const r = await api.aiProviders() as unknown as { providers: Provider[]; private_allowed: boolean }
      setRows(r.providers || [])
      setPrivateAllowed(!!r.private_allowed)
    } catch (e) { notify((e as Error).message || '加载失败', 'err') }
  }, [])

  useEffect(() => { void load() }, [load])

  const save = async () => {
    if (!form.name || !form.base_url || !form.model) { notify('名称、地址、模型必填', 'err'); return }
    if (!editing && !form.api_key) { notify('首次创建必须填写 API Key', 'err'); return }
    setBusy('保存中…')
    try {
      const payload: Record<string, unknown> = {
        name: form.name, base_url: form.base_url, model: form.model,
        timeout_s: Number(form.timeout_s || 60), note: form.note,
      }
      if (form.api_key) payload.api_key = form.api_key
      if (editing) await api.aiProviderUpdate(editing, payload)
      else await api.aiProviderCreate(payload)
      notify(editing ? '已更新' : '已创建')
      setForm({ ...BLANK }); setEditing(null)
      await load()
    } catch (e) { notify((e as Error).message || '保存失败', 'err') }
    finally { setBusy('') }
  }

  const test = async (id: number) => {
    try {
      const r = await api.aiProviderTest(id) as unknown as { ok: boolean; error?: string }
      notify(r.ok ? '连接正常' : `连接失败：${r.error || '未知'}`)
      await load()
    } catch (e) { notify((e as Error).message || '测试失败', 'err') }
  }

  const remove = async (id: number) => {
    if (!window.confirm('确认删除该 Provider？')) return
    try { await api.aiProviderDelete(id); notify('已删除'); await load() }
    catch (e) { notify((e as Error).message || '删除失败', 'err') }
  }

  return (
    <>
      <PageTitle title="AI Provider 配置"
                 sub="配置第三方模型地址与密钥；密钥仅服务端加密保存，不回显明文" />

      <Panel title={editing ? '编辑 Provider' : '新增 Provider'}>
        <div className="form-grid">
          <label className="field"><span>名称</span>
            <input data-testid="prov-name" value={form.name}
                   onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label className="field"><span>接口地址（OpenAI 兼容 base_url）</span>
            <input data-testid="prov-url" value={form.base_url} placeholder="https://api.example.com/v1"
                   onChange={(e) => setForm({ ...form, base_url: e.target.value })} /></label>
          <label className="field"><span>模型</span>
            <input data-testid="prov-model" value={form.model} placeholder="如 gpt-4o-mini"
                   onChange={(e) => setForm({ ...form, model: e.target.value })} /></label>
          <label className="field"><span>API Key{editing ? '（留空不修改）' : ''}</span>
            <input data-testid="prov-key" type="password" value={form.api_key}
                   onChange={(e) => setForm({ ...form, api_key: e.target.value })} /></label>
          <label className="field"><span>超时（秒）</span>
            <input value={form.timeout_s} onChange={(e) => setForm({ ...form, timeout_s: e.target.value })} /></label>
          <label className="field"><span>备注</span>
            <input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></label>
        </div>
        <div className="sw-tools">
          <button className="btn" onClick={save} disabled={!!busy} data-testid="prov-save">{busy || '保存'}</button>
          {editing && <button className="btn ghost" onClick={() => { setEditing(null); setForm({ ...BLANK }) }}>取消编辑</button>}
        </div>
        <p className="sw-note">
          安全限制：默认只允许 https；内网/回环地址仅在隔离测试模式（ALLOW_PRIVATE_PROVIDER=1）下放行；云元数据地址永久拒绝。
          {privateAllowed && ' 当前为隔离测试模式。'}
        </p>
      </Panel>

      <Panel title="已配置的 Provider">
        {rows.length === 0 ? <EmptyBlock>还没有 Provider，先在上方新增</EmptyBlock> : (
          <div className="sw-scroll">
            <table>
              <thead><tr><th>名称</th><th>地址</th><th>模型</th><th>密钥</th><th>上次测试</th><th>操作</th></tr></thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id} data-testid={`prov-row-${p.id}`}>
                    <td>{p.name}{!p.enabled && <span className="sw-note">（停用）</span>}</td>
                    <td className="sw-muted-clip">{p.base_url}</td>
                    <td>{p.model}</td>
                    <td>{p.api_key_masked}</td>
                    <td>
                      {p.last_test_at ? `${p.last_test_at} ${p.last_test_ok ? '✔' : '✘'}` : '—'}
                      {p.last_test_error && <div className="diff-del">失败原因：{p.last_test_error}</div>}
                    </td>
                    <td>
                      <button className="btn ghost sw-btn-xs" onClick={() => test(p.id)} data-testid={`prov-test-${p.id}`}>测试</button>
                      <button className="btn ghost sw-btn-xs"
                              onClick={() => { setEditing(p.id); setForm({ ...BLANK, name: p.name, base_url: p.base_url, model: p.model, timeout_s: String(p.timeout_s), note: p.note || '' }) }}>编辑</button>
                      <button className="btn ghost sw-btn-xs"
                              data-testid={`prov-toggle-${p.id}`}
                              onClick={async () => {
                                try { await api.aiProviderUpdate(p.id, { enabled: !p.enabled }); await load() }
                                catch (e) { notify((e as Error).message || '操作失败', 'err') }
                              }}>{p.enabled ? '停用' : '启用'}</button>
                      <button className="btn ghost sw-btn-xs" onClick={() => remove(p.id)}>删除</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  )
}
