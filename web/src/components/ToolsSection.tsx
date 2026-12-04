import { useEffect, useState } from 'react'
import { Check, Info, Loader2, RefreshCw, Save, Trash2 } from 'lucide-react'

import { api, type ToolPolicy, type ToolSettings } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'

interface Props {
  onDirty: (dirty: boolean) => void
  onBusy: (busy: boolean) => void
}

export function ToolsSection({ onDirty, onBusy }: Props) {
  const [settings, setSettings] = useState<ToolSettings | null>(null)
  const [policies, setPolicies] = useState<Record<string, ToolPolicy>>({})
  const [key, setKey] = useState('')
  const [clearKey, setClearKey] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null)

  const load = async () => {
    setLoading(true)
    setFeedback(null)
    try {
      const result = await api.tools()
      setSettings(result)
      setPolicies(Object.fromEntries(result.tools.map(tool => [tool.name, tool.policy])))
    } catch (error) {
      setFeedback({ error: true, text: error instanceof Error ? error.message : String(error) })
    } finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [])

  const isDirty = (next: Record<string, ToolPolicy>, nextKey: string, clear: boolean) =>
    Boolean(nextKey || clear || settings?.tools.some(tool => next[tool.name] !== tool.policy))
  const dirty = isDirty(policies, key, clearKey)
  const change = (name: string, value: ToolPolicy) => {
    const next = { ...policies, [name]: value }
    setPolicies(next)
    setFeedback(null)
    onDirty(isDirty(next, key, clearKey))
  }
  const save = async () => {
    if (saving || !settings) return
    setSaving(true); onBusy(true); setFeedback(null)
    try {
      const result = await api.saveTools(policies, clearKey ? '' : key.trim() || undefined)
      setSettings(result)
      setPolicies(Object.fromEntries(result.tools.map(tool => [tool.name, tool.policy])))
      setKey(''); setClearKey(false); onDirty(false)
      setFeedback({ error: false, text: '工具设置已保存。' })
    } catch (error) {
      setFeedback({ error: true, text: error instanceof Error ? error.message : String(error) })
    } finally { setSaving(false); onBusy(false) }
  }

  return <>
    <div className="settings-scroll">
      {loading ? <div role="status" className="flex items-center gap-2 py-6 text-muted-foreground"><Loader2 size={18} className="animate-spin" />正在加载工具…</div> : !settings ? <Button variant="outline" onClick={() => void load()}><RefreshCw size={16} />重新加载</Button> : <fieldset disabled={saving} className="settings-fields">
        {['文件', '执行', '联网', '任务'].map(category => <div key={category}>
          <h3 className="settings-group-title">{category}</h3>
          {settings.tools.filter(tool => tool.category === category).map(tool => <div className="settings-tool" key={tool.name}>
            <div className="settings-tool-heading">
              <label htmlFor={'tool-' + tool.name} className="font-medium">{tool.title}</label>
              <Switch id={'tool-' + tool.name} checked={policies[tool.name] !== 'disabled'} onCheckedChange={enabled => change(tool.name, enabled ? 'default' : 'disabled')} />
            </div>
            <p className="settings-tool-description">{tool.description}</p>
            <div className="settings-tool-options">
              <span className="min-w-0 break-all font-mono text-[13px] text-muted-foreground">{tool.name}</span>
              <Select value={policies[tool.name] === 'ask' ? 'ask' : 'default'} disabled={saving || policies[tool.name] === 'disabled'} onValueChange={value => change(tool.name, value as ToolPolicy)}>
                <SelectTrigger aria-label={tool.title + '权限'} className="settings-select settings-tool-policy"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="default">按全局权限</SelectItem><SelectItem value="ask">每次确认</SelectItem></SelectContent>
              </Select>
            </div>
            {tool.name === 'web_search' && !settings.search_api_key_set && !key && <span className="text-[14px] text-muted-foreground">待配置搜索密钥</span>}
          </div>)}
        </div>)}
        <h3 className="settings-group-title">Brave Search</h3>
        <div className="settings-row">
          <label htmlFor="search-api-key" className="settings-row-label">搜索 API Key</label>
          <div className="settings-row-control">
            <div className="settings-input-action">
              <Input id="search-api-key" type="password" autoComplete="new-password" disabled={settings.search_key_locked} value={key} placeholder={clearKey ? '保存后清除密钥' : settings.search_api_key_set ? '已配置，留空保持不变' : '输入 Brave Search API Key'} onChange={event => { setKey(event.target.value); setClearKey(false); setFeedback(null); onDirty(isDirty(policies, event.target.value, false)) }} />
              {settings.search_api_key_set && !settings.search_key_locked && <button type="button" aria-label="清除搜索密钥" title="清除搜索密钥" className="settings-icon-button" onClick={() => { setClearKey(!clearKey); setKey(''); onDirty(isDirty(policies, '', !clearKey)) }}><Trash2 size={16} /></button>}
            </div>
            {settings.search_key_locked && <span className="text-[13px] text-muted-foreground">由服务器环境变量管理</span>}
          </div>
        </div>
      </fieldset>}
      {feedback && <div role={feedback.error ? 'alert' : 'status'} className={'settings-notice ' + (feedback.error ? 'is-error' : 'is-success')}>{feedback.error ? <Info size={16} /> : <Check size={16} />}<span>{feedback.text}</span></div>}
    </div>
    <footer className="settings-footer">
      <span className="settings-save-status">{dirty ? '有未保存的更改' : '所有更改已保存'}</span>
      <Button size="sm" disabled={!settings || saving || !dirty} onClick={() => void save()}>{saving ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />}保存</Button>
    </footer>
  </>
}
