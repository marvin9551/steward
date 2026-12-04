const JSON_HEADERS = { 'Content-Type': 'application/json' }

export type PermissionMode = 'read-only' | 'ask-before-write' | 'workspace-write' | 'full'

export interface Status {
  version: string
  model: string
  base_url: string
  permission: PermissionMode
  permissions: PermissionMode[]
  workspace: string
  show_reasoning: boolean
  has_api_key: boolean
  busy: boolean
  busy_session: string | null
  latest_session: string | null
}

export interface SessionRow {
  session_id: string
  messages: number
  updated_at: string
  last_role: string | null
  preview: string
}

/** Wire contract from `web/stream.py`. Keep the two lists in sync. */
export type StreamEvent =
  | { type: 'turn_start'; session: string; text: string }
  | { type: 'text'; text: string }
  | { type: 'reasoning'; text: string }
  | { type: 'tool_call'; name: string; args: Record<string, unknown> }
  | { type: 'tool_result'; name: string; output: string; ok: boolean }
  | { type: 'notice'; text: string }
  | { type: 'turn_done'; text: string; steps: number; usage: Record<string, number> }
  | { type: 'error'; text: string }
  | { type: 'idle' }
  | { type: 'approval_request'; id: string; name: string; args: Record<string, unknown> }
  | { type: 'approval_resolved'; id: string; decision: string }
  | { type: 'config'; permission: PermissionMode }
  | ({ type: 'provider' } & ProviderSettings)
  | { type: 'resync' }
  | { type: 'task_start'; task_id: string; task_name: string; session_id: string; text: string }
  | { type: 'task_text'; task_id: string; text: string }
  | { type: 'task_complete'; task_id: string; task_name: string; session_id: string; text: string; ok: boolean }
  | { type: 'task_error'; task_id: string; task_name: string; error: string }

/** What `GET/POST /api/provider` accepts and returns. The key never returns. */
export interface ProviderSettings {
  base_url: string
  model: string
  temperature: number
  stream_usage: boolean
  api_key_set: boolean
  /** Fields pinned by STEWARD_* environment variables; the page cannot win. */
  env_overrides: string[]
}

export interface ProviderUpdate {
  base_url?: string
  model?: string
  api_key?: string
  temperature?: number
  stream_usage?: boolean
}

export interface ProviderProbe {
  ok: boolean
  reply?: string
  error?: string
}

export type ToolPolicy = 'default' | 'ask' | 'disabled'
export interface BuiltinTool {
  name: string
  title: string
  description: string
  category: string
  policy: ToolPolicy
  available: boolean
}
export interface ToolSettings {
  tools: BuiltinTool[]
  search_api_key_set: boolean
  search_key_locked: boolean
}

export interface ModelSyncResult {
  models: string[]
  error?: string
}

/** One saved provider profile; the key itself never leaves the server. */
export interface ProfileRow {
  name: string
  base_url: string
  model: string
  api_key_set: boolean
  temperature: number | null
  stream_usage: boolean | null
}

export interface Profiles {
  active: string | null
  profiles: ProfileRow[]
}

export interface StoredBlock {
  kind: 'user' | 'assistant' | 'reasoning' | 'notice' | 'error' | 'tool'
  text?: string
  call_id?: string
  name?: string
  args?: Record<string, unknown>
  output?: string
  ok?: boolean
}

export interface Transcript {
  session: string
  blocks: StoredBlock[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: JSON_HEADERS,
    ...init,
  })
  const raw = await response.text()
  let data: unknown = {}
  try {
    data = raw ? JSON.parse(raw) : {}
  } catch {
    data = { error: raw }
  }
  if (!response.ok) {
    const message =
      typeof data === 'object' && data && 'error' in data
        ? String((data as { error: unknown }).error)
        : `HTTP ${response.status}`
    if (response.status === 401) throw new AuthError(message || 'login required')
    throw new Error(message)
  }
  return data as T
}

/** Raised on HTTP 401; the page treats it as "not logged in yet". */
export class AuthError extends Error {}

export interface FeishuChannelStatus {
  configured: boolean
  app_id: string
  running: boolean
  error: string
  restart_required?: boolean
}


export interface ScheduledTask {
  id: string
  name: string
  cron: string
  prompt: string
  enabled: boolean
  last_run_at: string | null
  next_run_at: string | null
  created_at: string
  updated_at: string
}

export interface ScheduledTasksResponse {
  tasks: ScheduledTask[]
  running: string[]
}

export interface ScheduledTaskCreate {
  name: string
  cron: string
  prompt: string
}

export interface ScheduledTaskUpdate {
  name?: string
  cron?: string
  prompt?: string
  enabled?: boolean
}

export type LogLevel = 'INFO' | 'WARN' | 'ERROR'
export type LogCategory = 'agent' | 'tool' | 'channel' | 'system'

export interface LogRow {
  id: number
  created_at: string
  level: LogLevel
  category: LogCategory
  event: string
  session_id: string
  message: string
  detail: Record<string, unknown>
}

export interface LogsQuery {
  level?: string
  category?: string
  session_id?: string
  q?: string
  before_id?: number
  limit?: number
}

export interface LogsResponse {
  logs: LogRow[]
  has_more: boolean
}

export const api = {
  tools: () => request<ToolSettings>('/api/tools'),
  saveTools: (policies: Record<string, ToolPolicy>, search_api_key?: string) =>
    request<ToolSettings>('/api/tools', { method: 'POST', body: JSON.stringify({ policies, search_api_key }) }),
  login: (username: string, password: string) =>
    request<{ username: string }>('/api/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),

  logout: () => request<{ logged_out: boolean }>('/api/logout', { method: 'POST', body: '{}' }),

  feishuChannel: () => request<FeishuChannelStatus>('/api/channel/feishu'),

  saveFeishuChannel: (app_id: string, app_secret: string) =>
    request<FeishuChannelStatus>('/api/channel/feishu', {
      method: 'POST',
      body: JSON.stringify({ app_id, app_secret }),
    }),

  me: () => request<{ username: string }>('/api/me'),

  changePassword: (current_password: string, new_password: string) =>
    request<{ changed: boolean }>('/api/password', {
      method: 'POST',
      body: JSON.stringify({ current_password, new_password }),
    }),

  status: () => request<Status>('/api/status'),

  sessions: () => request<{ sessions: SessionRow[] }>('/api/sessions'),

  transcript: (session: string) =>
    request<Transcript>(`/api/sessions/${encodeURIComponent(session)}`),

  newSession: () => request<{ session_id: string }>('/api/sessions', { method: 'POST', body: '{}' }),

  turn: (session: string | null, text: string) =>
    request<{ session_id: string }>('/api/turn', {
      method: 'POST',
      body: JSON.stringify({ session, text }),
    }),

  approval: (id: string, decision: 'once' | 'always' | 'deny') =>
    request<{ resolved: boolean }>('/api/approval', {
      method: 'POST',
      body: JSON.stringify({ id, decision }),
    }),

  permission: (mode: PermissionMode) =>
    request<{ permission: PermissionMode }>('/api/permission', {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),

  provider: () => request<ProviderSettings>('/api/provider'),

  updateProvider: (update: ProviderUpdate) =>
    request<ProviderSettings>('/api/provider', {
      method: 'POST',
      body: JSON.stringify(update),
    }),

  testProvider: (update: ProviderUpdate = {}) =>
    request<ProviderProbe>('/api/provider/test', { method: 'POST', body: JSON.stringify(update) }),

  syncModels: (base_url?: string, api_key?: string) =>
    request<ModelSyncResult>('/api/models', {
      method: 'POST',
      body: JSON.stringify({ base_url, api_key }),
    }),

  profiles: () => request<Profiles>('/api/profiles'),

  saveProfile: (name: string, update: ProviderUpdate) =>
    request<Profiles>('/api/profiles', {
      method: 'POST',
      body: JSON.stringify({ name, ...update, mark_active: true }),
    }),

  applyProfile: (name: string) =>
    request<ProviderSettings>('/api/profiles/apply', {
      method: 'POST',
      body: JSON.stringify({ name }),
    }),

  deleteProfile: (name: string) =>
    request<Profiles>(`/api/profiles/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  // Scheduled tasks
  scheduledTasks: () => request<ScheduledTasksResponse>('/api/scheduled-tasks'),

  createScheduledTask: (task: ScheduledTaskCreate) =>
    request<ScheduledTask>('/api/scheduled-tasks', {
      method: 'POST',
      body: JSON.stringify(task),
    }),

  updateScheduledTask: (id: string, updates: ScheduledTaskUpdate) =>
    request<ScheduledTask>(`/api/scheduled-tasks/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(updates),
    }),

  deleteScheduledTask: (id: string) =>
    request<{ deleted: boolean }>(`/api/scheduled-tasks/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),

  runScheduledTask: (id: string) =>
    request<{ session_id: string; ok: boolean }>(`/api/scheduled-tasks/${encodeURIComponent(id)}/run`, {
      method: 'POST',
      body: '{}',
    }),
  logs: (query: LogsQuery = {}) => {
    const params = new URLSearchParams()
    if (query.level) params.set('level', query.level)
    if (query.category) params.set('category', query.category)
    if (query.session_id) params.set('session_id', query.session_id)
    if (query.q) params.set('q', query.q)
    if (query.before_id !== undefined) params.set('before_id', String(query.before_id))
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    const qs = params.toString()
    return request<LogsResponse>(`/api/logs${qs ? `?${qs}` : ''}`)
  },

  clearLogs: () =>
    request<{ cleared: number }>('/api/logs', { method: 'DELETE' }),
}
