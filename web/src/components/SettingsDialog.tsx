import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Check, ChevronDown, ExternalLink, Eye, EyeOff, Info, KeyRound, Layers, Loader2, LockKeyhole, Plug, PlugZap, RefreshCw, Rss, Save, Trash2, UserRound, Wrench } from 'lucide-react'
import { ToolsSection } from '@/components/ToolsSection'

import type { FeishuChannelStatus, ModelSyncResult, ProfileRow, Profiles, ProviderProbe, ProviderSettings, ProviderUpdate, Status } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import '@/settings.css'

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  provider: ProviderSettings | null
  profiles: Profiles
  user: string
  status: Status | null
  feishu: FeishuChannelStatus | null
  onSave: (update: ProviderUpdate) => Promise<ProviderSettings>
  onTest: (update: ProviderUpdate) => Promise<ProviderProbe>
  onSyncModels: (base_url?: string, api_key?: string) => Promise<ModelSyncResult>
  onSaveProfile: (name: string, update: ProviderUpdate) => Promise<unknown>
  onApplyProfile: (name: string) => Promise<unknown>
  onDeleteProfile: (name: string) => Promise<unknown>
  onChangePassword: (current: string, next: string) => Promise<void>
  onSaveFeishu: (app_id: string, app_secret: string) => Promise<void>
  onNote: (note: string) => void
}

const PRESETS = [
  { id: 'custom', label: 'OpenAI 兼容（自定义）', base_url: '', model: '' },
  { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4o' },
  { id: 'deepseek', label: 'DeepSeek', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { id: 'glm', label: '智谱 GLM', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4-plus' },
  { id: 'moonshot', label: 'Moonshot', base_url: 'https://api.moonshot.cn/v1', model: 'moonshot-v1-8k' },
  { id: 'ollama', label: 'Ollama', base_url: 'http://127.0.0.1:11434/v1', model: 'qwen2.5' },
  { id: 'opencode-go', label: 'OpenCode Go', base_url: 'https://opencode.ai/inference/go/v1', model: '' },
]
const SECTIONS = [
  { id: 'provider', label: '供应商', icon: Plug },
  { id: 'profiles', label: '供应商预设', icon: Layers },
  { id: 'tools', label: '工具', icon: Wrench },
  { id: 'channel', label: '渠道', icon: Rss },
  { id: 'account', label: '账号', icon: UserRound },
  { id: 'about', label: '关于', icon: Info },
] as const

type Section = typeof SECTIONS[number]['id']
type Feedback = { kind: 'success' | 'error'; text: string } | null
interface FormEvents { onDirty: (dirty: boolean) => void; onBusy: (busy: boolean) => void }
const describeError = (error: unknown) => error instanceof Error ? error.message : String(error)
const providerForm = (provider: ProviderSettings): ProviderUpdate => ({ base_url: provider.base_url, model: provider.model, temperature: provider.temperature, stream_usage: provider.stream_usage, api_key: '' })

export function SettingsDialog(props: Props) {
  const { open, onOpenChange, profiles, status } = props
  const [section, setSection] = useState<Section>('provider')
  const [dirty, setDirty] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [confirmClose, setConfirmClose] = useState(false)
  useEffect(() => { if (open) { setDirty({}); setBusy(false) } }, [open])
  const requestClose = (next: boolean) => {
    if (next) return onOpenChange(true)
    if (busy) return
    if (Object.values(dirty).some(Boolean)) setConfirmClose(true)
    else onOpenChange(false)
  }
  const formEvents = (id: Section): FormEvents => ({ onDirty: (value) => setDirty((current) => ({ ...current, [id]: value })), onBusy: setBusy })
  return <>
    <Dialog open={open} onOpenChange={requestClose}>
      <DialogContent className="settings-dialog" aria-describedby={undefined}>
        <aside className="settings-sidebar">
          <DialogTitle className="settings-title">设置</DialogTitle>
          <nav aria-label="设置分类" className="settings-nav">
            {SECTIONS.map(({ id, label, icon: Icon }) => <button key={id} type="button" className={cn('settings-nav-item', section === id && 'is-active')} title={label} aria-label={label} aria-current={section === id ? 'page' : undefined} aria-controls={'settings-' + id} disabled={busy} onClick={() => setSection(id)}>
              <Icon size={17} /><span>{label}</span>{id === 'profiles' && profiles.profiles.length > 0 && <span className="settings-count">{profiles.profiles.length}</span>}
            </button>)}
          </nav>
          <span className="settings-sidebar-version">steward{status ? ' ' + status.version : ''}</span>
        </aside>
        <main className="settings-main">
          <Panel id="provider" active={section} title="供应商"><ProviderSection {...props} {...formEvents('provider')} /></Panel>
          <Panel id="profiles" active={section} title="供应商预设">
            <div className="settings-scroll">{profiles.profiles.length ? profiles.profiles.map((row) => <ProfileRowView key={row.name} row={row} active={profiles.active === row.name} onApply={() => props.onApplyProfile(row.name)} onDelete={() => props.onDeleteProfile(row.name)} onBusy={setBusy} />) : <div className="settings-empty"><Layers size={28} /><p>暂无供应商预设</p><Button size="sm" variant="outline" onClick={() => setSection('provider')}><Plug />添加供应商</Button></div>}</div>
            <Footer status={profiles.profiles.length + ' 个预设'} />
          </Panel>
          <Panel id="tools" active={section} title="内置工具"><ToolsSection {...formEvents('tools')} /></Panel>
          <Panel id="channel" active={section} title="渠道"><ChannelSection feishu={props.feishu} onSave={props.onSaveFeishu} {...formEvents('channel')} /></Panel>
          <Panel id="account" active={section} title="账号"><AccountSection user={props.user} onChange={props.onChangePassword} {...formEvents('account')} /></Panel>
          <Panel id="about" active={section} title="关于">
            <div className="settings-scroll">
              <div className="settings-about-brand"><span className="settings-wordmark">s</span><div><h3>steward</h3><span>个人 AI 助理{status ? ' · ' + status.version : ''}</span></div></div>
              <InfoRow label="当前模型" value={status?.model} /><InfoRow label="服务地址" value={status?.base_url} /><InfoRow label="工作目录" value={status?.workspace} /><InfoRow label="权限模式" value={status?.permission} /><InfoRow label="API Key" value={status?.has_api_key ? '已配置' : '未配置'} />
            </div><Footer status="配置保存在本机" />
          </Panel>
        </main>
      </DialogContent>
    </Dialog>
    <Dialog open={confirmClose} onOpenChange={setConfirmClose}>
      <DialogContent className="settings-confirm"><DialogTitle>放弃未保存的更改？</DialogTitle><DialogDescription>关闭设置后，未保存的内容将被清除。</DialogDescription><div className="flex justify-end gap-2"><Button size="sm" variant="outline" onClick={() => setConfirmClose(false)}>继续编辑</Button><Button size="sm" variant="destructive" onClick={() => { setConfirmClose(false); onOpenChange(false) }}>放弃更改</Button></div></DialogContent>
    </Dialog>
  </>
}

function ProviderSection({ provider, onSave, onSaveProfile, onTest, onSyncModels, onNote, onDirty, onBusy }: Props & FormEvents) {
  const [form, setForm] = useState<ProviderUpdate>(provider ? providerForm(provider) : {})
  const [baseline, setBaseline] = useState<ProviderUpdate>(provider ? providerForm(provider) : {})
  const [preset, setPreset] = useState(PRESETS.find((item) => item.base_url === provider?.base_url)?.id ?? 'custom')
  const [profileName, setProfileName] = useState('')
  const [busy, setBusy] = useState<'save' | 'test' | 'sync' | null>(null)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const [synced, setSynced] = useState<string[]>([])
  const [showKey, setShowKey] = useState(false)
  const initialized = useRef(Boolean(provider))
  const hasDraft = useRef(false)
  const modelListId = useId()
  useEffect(() => {
    if (!provider || (initialized.current && hasDraft.current)) return
    initialized.current = true
    setForm(providerForm(provider)); setBaseline(providerForm(provider))
    setPreset(PRESETS.find((item) => item.base_url === provider.base_url)?.id ?? 'custom')
  }, [provider])
  const locked = (field: string) => Boolean(provider?.env_overrides.includes(field))
  const isDirty = (next: ProviderUpdate, name: string) => Boolean(name.trim() || next.api_key || (['base_url', 'model', 'temperature', 'stream_usage'] as const).some((field) => !locked(field) && next[field] !== baseline[field]))
  const dirty = isDirty(form, profileName)
  hasDraft.current = dirty
  const update = (values: ProviderUpdate) => { const next = { ...form, ...values }; setForm(next); onDirty(isDirty(next, profileName)); setFeedback(null) }
  const payload = () => Object.fromEntries(Object.entries(form).filter(([key]) => !locked(key))) as ProviderUpdate
  const run = async (action: 'save' | 'test' | 'sync') => {
    if (busy || !provider) return
    if (!form.base_url?.trim() || !form.model?.trim() && action !== 'sync') return setFeedback({ kind: 'error', text: '请填写服务地址和模型 ID。' })
    if (action === 'save' && profileName.trim() && !/^[A-Za-z0-9_][A-Za-z0-9_-]{0,31}$/.test(profileName.trim())) return setFeedback({ kind: 'error', text: '预设名称需为 1 至 32 位字母、数字、下划线或连字符。' })
    setBusy(action); onBusy(true); setFeedback(null)
    try {
      if (action === 'save') {
        const values = payload()
        const saved = await onSave(values)
        if (profileName.trim()) await onSaveProfile(profileName.trim(), values)
        const next = providerForm(saved)
        setForm(next); setBaseline(next); setProfileName(''); onDirty(false)
        setFeedback({ kind: 'success', text: '供应商设置已保存。' }); onNote('供应商设置已保存')
      } else if (action === 'test') {
        const result = await onTest(payload())
        setFeedback(result.ok ? { kind: 'success', text: '连接成功，模型响应正常。' } : { kind: 'error', text: result.error || '连接失败，请检查供应商配置。' })
      } else {
        const result = await onSyncModels(locked('base_url') ? undefined : form.base_url, locked('api_key') ? undefined : form.api_key || undefined)
        if (result.error) throw new Error(result.error)
        setSynced(result.models)
        if (!form.model && !locked('model')) update({ model: result.models[0] ?? '' })
        setFeedback({ kind: 'success', text: '已同步 ' + result.models.length + ' 个模型。' })
      }
    } catch (error) { setFeedback({ kind: 'error', text: describeError(error) }) }
    finally { setBusy(null); onBusy(false) }
  }
  return <>
    <div className="settings-scroll">
      {!provider && <Notice feedback={{ kind: 'error', text: '供应商配置加载失败，请关闭设置后重试。' }} />}
      <fieldset disabled={Boolean(busy) || !provider} className="settings-fields">
        <SettingRow label="供应商" htmlFor="provider-preset">
          <Select value={preset} disabled={Boolean(busy) || locked('base_url')} onValueChange={(id) => {
            setPreset(id); setSynced([]); setFeedback(null)
            const item = PRESETS.find((item) => item.id === id)
            if (item && id !== 'custom') update({ base_url: item.base_url, ...(!locked('model') ? { model: item.model } : {}) })
          }}><SelectTrigger id="provider-preset" className="settings-select"><SelectValue /></SelectTrigger><SelectContent>{PRESETS.map((item) => <SelectItem key={item.id} value={item.id} className="text-base">{item.label}</SelectItem>)}</SelectContent></Select>
        </SettingRow>
        <SettingRow label="服务地址" htmlFor="provider-url" locked={locked('base_url')}><Input id="provider-url" value={form.base_url ?? ''} disabled={locked('base_url')} placeholder="https://api.example.com/v1" spellCheck={false} onChange={(event) => { update({ base_url: event.target.value }); setPreset('custom'); setSynced([]) }} /></SettingRow>
        <SettingRow label="API Key" htmlFor="provider-key" locked={locked('api_key')}><div className="settings-secret"><Input id="provider-key" type={showKey ? 'text' : 'password'} autoComplete="off" value={form.api_key ?? ''} disabled={locked('api_key')} placeholder={provider?.api_key_set ? '已配置，留空保持不变' : '输入 API Key'} onChange={(event) => update({ api_key: event.target.value })} /><button type="button" className="settings-icon-button" title={showKey ? '隐藏 API Key' : '显示 API Key'} aria-label={showKey ? '隐藏 API Key' : '显示 API Key'} onClick={() => setShowKey(!showKey)}>{showKey ? <EyeOff size={16} /> : <Eye size={16} />}</button></div></SettingRow>
        <SettingRow label="模型" htmlFor="provider-model" locked={locked('model')}><div className="settings-input-action"><Input id="provider-model" list={modelListId} value={form.model ?? ''} disabled={locked('model')} placeholder="模型 ID" spellCheck={false} onChange={(event) => update({ model: event.target.value })} /><Button type="button" variant="outline" size="sm" onClick={() => void run('sync')}>{busy === 'sync' ? <Loader2 className="animate-spin" /> : <RefreshCw />}同步</Button></div><datalist id={modelListId}>{synced.map((model) => <option key={model} value={model} />)}</datalist></SettingRow>
        {preset === 'opencode-go' && <a className="settings-external-link" href="https://opencode.ai/console" target="_blank" rel="noreferrer">OpenCode Console<ExternalLink size={13} /></a>}
        <details className="settings-advanced"><summary>高级设置<ChevronDown size={15} /></summary><SettingRow label="Temperature" htmlFor="provider-temperature" locked={locked('temperature')}><Input id="provider-temperature" className="settings-number" type="number" min={0} max={2} step={0.1} value={form.temperature ?? 0.3} disabled={locked('temperature')} onChange={(event) => update({ temperature: event.target.value === '' ? undefined : Number(event.target.value) })} /></SettingRow><SettingRow label="报告 Token 用量" htmlFor="provider-usage"><Switch id="provider-usage" checked={Boolean(form.stream_usage)} disabled={Boolean(busy) || locked('stream_usage')} onCheckedChange={(stream_usage) => update({ stream_usage })} /></SettingRow></details>
        <SettingRow label="另存为预设" htmlFor="provider-profile"><Input id="provider-profile" value={profileName} placeholder="预设名称（可选）" onChange={(event) => { setProfileName(event.target.value); onDirty(isDirty(form, event.target.value)); setFeedback(null) }} /></SettingRow>
      </fieldset><Notice feedback={feedback} />
    </div>
    <Footer status={dirty ? '有未保存的更改' : '所有更改已保存'}><Button variant="outline" size="sm" onClick={() => void run('test')} disabled={Boolean(busy) || !provider}>{busy === 'test' ? <Loader2 className="animate-spin" /> : <PlugZap />}测试连接</Button><Button size="sm" onClick={() => void run('save')} disabled={Boolean(busy) || !provider || !dirty}>{busy === 'save' ? <Loader2 className="animate-spin" /> : <Save />}保存</Button></Footer>
  </>
}

function Panel({ id, active, title, children }: { id: Section; active: Section; title: string; children: ReactNode }) {
  const panel = useRef<HTMLElement>(null)
  useEffect(() => { if (id === active) panel.current?.querySelector('.settings-scroll')?.scrollTo(0, 0) }, [active, id])
  return <section id={'settings-' + id} aria-label={title} hidden={id !== active} className="settings-panel" ref={panel}><header className="settings-panel-header"><h2>{title}</h2></header>{children}</section>
}
function Footer({ status, children }: { status: string; children?: ReactNode }) {
  return <footer className="settings-footer"><span className="settings-save-status">{status}</span>{children}</footer>
}
function SettingRow({ label, htmlFor, locked, children }: { label: string; htmlFor: string; locked?: boolean; children: ReactNode }) {
  return <div className="settings-row"><div className="settings-row-label"><label htmlFor={htmlFor}>{label}</label>{locked && <span title="由环境变量管理" aria-label="由环境变量管理"><LockKeyhole size={13} /></span>}</div><div className="settings-row-control">{children}</div></div>
}
function InfoRow({ label, value }: { label: string; value?: string }) {
  return <div className="settings-info-row"><span>{label}</span><span>{value || '未设置'}</span></div>
}
function Notice({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  return <div role={feedback.kind === 'error' ? 'alert' : 'status'} className={cn('settings-notice', feedback.kind === 'error' ? 'is-error' : 'is-success')}>{feedback.kind === 'success' ? <Check size={16} /> : <Info size={16} />}<span>{feedback.text}</span></div>
}
function ProfileRowView({ row, active, onApply, onDelete, onBusy }: { row: ProfileRow; active: boolean; onApply: () => Promise<unknown>; onDelete: () => Promise<unknown>; onBusy: (busy: boolean) => void }) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const run = async (action: () => Promise<unknown>) => {
    if (busy) return
    setBusy(true); onBusy(true); setFeedback(null)
    try { await action(); setConfirming(false) } catch (error) { setFeedback({ kind: 'error', text: describeError(error) }) } finally { setBusy(false); onBusy(false) }
  }
  return <div className="settings-profile"><div className="settings-profile-heading"><div><h3>{row.name}{active && <span className="settings-active-label"><Check size={12} />当前</span>}</h3><p>{row.model || '未设置模型'}</p></div><div className="settings-profile-actions">{confirming ? <><Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>取消</Button><Button size="sm" variant="destructive" disabled={busy} onClick={() => void run(onDelete)}>确认删除</Button></> : <><Button size="sm" variant="outline" disabled={active || busy} onClick={() => void run(onApply)}>{busy ? <Loader2 className="animate-spin" /> : <Check />}{active ? '已启用' : '启用'}</Button><button className="settings-icon-button" type="button" title={'删除 ' + row.name} aria-label={'删除 ' + row.name} disabled={busy} onClick={() => setConfirming(true)}><Trash2 size={16} /></button></>}</div></div><p className="settings-profile-url">{row.base_url || '未设置服务地址'}</p><span className="settings-profile-key"><KeyRound size={12} />{row.api_key_set ? 'Key 已配置' : '使用当前 Key'}</span><Notice feedback={feedback} /></div>
}
function ChannelSection({ feishu, onSave, onDirty, onBusy }: { feishu: FeishuChannelStatus | null; onSave: Props['onSaveFeishu'] } & FormEvents) {
  const [appId, setAppId] = useState(feishu?.app_id ?? '')
  const [baseline, setBaseline] = useState(feishu?.app_id ?? '')
  const [secret, setSecret] = useState('')
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const dirty = appId !== baseline || Boolean(secret)
  const change = (nextId: string, nextSecret: string) => { setAppId(nextId); setSecret(nextSecret); setFeedback(null); onDirty(nextId !== baseline || Boolean(nextSecret)) }
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy || !appId.trim() || !secret) return
    setBusy(true); onBusy(true); setFeedback(null)
    try { await onSave(appId.trim(), secret); setAppId(appId.trim()); setBaseline(appId.trim()); setSecret(''); onDirty(false); setFeedback({ kind: 'success', text: '飞书配置已保存，重启服务后生效。' }) } catch (error) { setFeedback({ kind: 'error', text: describeError(error) }) } finally { setBusy(false); onBusy(false) }
  }
  return <form className="settings-section-form" onSubmit={submit}><div className="settings-scroll"><div className="settings-channel-heading"><Rss size={19} /><h3>飞书</h3><span className={cn('settings-status-dot', feishu?.running && 'is-connected')} /><span>{feishu?.running ? '已连接' : feishu?.configured ? '已配置' : '未配置'}</span></div><fieldset disabled={busy} className="settings-fields"><SettingRow label="App ID" htmlFor="feishu-id"><Input id="feishu-id" value={appId} placeholder="cli_xxxxxxxx" onChange={(event) => change(event.target.value, secret)} /></SettingRow><SettingRow label="App Secret" htmlFor="feishu-secret"><Input id="feishu-secret" type="password" autoComplete="new-password" value={secret} placeholder="输入 App Secret" onChange={(event) => change(appId, event.target.value)} /></SettingRow></fieldset><a className="settings-external-link" href="https://open.feishu.cn/" target="_blank" rel="noreferrer">飞书开放平台<ExternalLink size={13} /></a><Notice feedback={feedback || (feishu?.error ? { kind: 'error', text: feishu.error } : null)} /></div><Footer status={dirty ? '有未保存的更改' : '所有更改已保存'}><Button type="submit" size="sm" disabled={busy || !appId.trim() || !secret}>{busy ? <Loader2 className="animate-spin" /> : <Save />}保存</Button></Footer></form>
}
function AccountSection({ user, onChange, onDirty, onBusy }: { user: string; onChange: Props['onChangePassword'] } & FormEvents) {
  const [values, setValues] = useState({ current: '', next: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const dirty = Object.values(values).some(Boolean)
  const change = (field: keyof typeof values, value: string) => { const next = { ...values, [field]: value }; setValues(next); onDirty(Object.values(next).some(Boolean)); setFeedback(null) }
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy) return
    if (values.next.length < 8) return setFeedback({ kind: 'error', text: '新密码至少需要 8 个字符。' })
    if (values.next !== values.confirm) return setFeedback({ kind: 'error', text: '两次输入的新密码不一致。' })
    setBusy(true); onBusy(true); setFeedback(null)
    try { await onChange(values.current, values.next); setValues({ current: '', next: '', confirm: '' }); onDirty(false); setFeedback({ kind: 'success', text: '密码已更新。' }) } catch (error) { setFeedback({ kind: 'error', text: describeError(error) }) } finally { setBusy(false); onBusy(false) }
  }
  return <form className="settings-section-form" onSubmit={submit}><div className="settings-scroll"><InfoRow label="当前账号" value={user} /><h3 className="settings-group-title">修改密码</h3><fieldset className="settings-fields" disabled={busy}><SettingRow label="当前密码" htmlFor="account-current"><Input id="account-current" type="password" autoComplete="current-password" value={values.current} onChange={(event) => change('current', event.target.value)} /></SettingRow><SettingRow label="新密码" htmlFor="account-next"><Input id="account-next" type="password" autoComplete="new-password" placeholder="至少 8 个字符" value={values.next} onChange={(event) => change('next', event.target.value)} /></SettingRow><SettingRow label="确认新密码" htmlFor="account-confirm"><Input id="account-confirm" type="password" autoComplete="new-password" value={values.confirm} onChange={(event) => change('confirm', event.target.value)} /></SettingRow></fieldset><Notice feedback={feedback} /></div><Footer status={dirty ? '有未保存的更改' : '所有更改已保存'}><Button type="submit" size="sm" disabled={busy || !values.current || !values.next || !values.confirm}>{busy ? <Loader2 className="animate-spin" /> : <KeyRound />}更新密码</Button></Footer></form>
}
