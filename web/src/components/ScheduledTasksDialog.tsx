import { Calendar, Clock, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
  DialogDescription,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Switch } from '@/components/ui/switch'
import { Badge } from '@/components/ui/badge'
import type { ScheduledTask } from '@/lib/api'
import { useState, useEffect } from 'react'
import { Loader2, Plus, Play } from 'lucide-react'

interface ScheduledTasksDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  tasks: ScheduledTask[]
  running: string[]
  onCreate: (task: { name: string; cron: string; prompt: string }) => Promise<void>
  onUpdate: (id: string, updates: Partial<ScheduledTask>) => Promise<void>
  onDelete: (id: string) => Promise<void>
  onRun: (id: string) => Promise<void>
  onRefresh: () => Promise<void>
  onNote: (message: string) => void
}

export function ScheduledTasksDialog({
  open,
  onOpenChange,
  tasks,
  running,
  onCreate,
  onUpdate,
  onDelete,
  onRun,
  onRefresh,
  onNote,
}: ScheduledTasksDialogProps) {
  const [showForm, setShowForm] = useState(false)
  const [editingTask, setEditingTask] = useState<ScheduledTask | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      void onRefresh()
      const timer = window.setInterval(() => void onRefresh(), 3000)
      return () => window.clearInterval(timer)
    }
  }, [open, onRefresh])

  const handleCreate = async (updates: { name?: string; cron?: string; prompt?: string; enabled?: boolean }) => {
    setBusy('create')
    try {
      if (!updates.name || !updates.cron || !updates.prompt) {
        throw new Error('所有字段都必须填写')
      }
      await onCreate({ name: updates.name, cron: updates.cron, prompt: updates.prompt })
      setShowForm(false)
      onNote('定时任务已创建')
      await onRefresh()
    } finally {
      setBusy(null)
    }
  }

  const handleUpdate = async (id: string, updates: Partial<ScheduledTask>) => {
    setBusy(id)
    try {
      await onUpdate(id, updates)
      setEditingTask(null)
      onNote('定时任务已更新')
      await onRefresh()
    } finally {
      setBusy(null)
    }
  }

  const handleDelete = async (id: string) => {
    setBusy(id)
    try {
      await onDelete(id)
      onNote('定时任务已删除')
      await onRefresh()
    } finally {
      setBusy(null)
    }
  }

  const handleRun = async (id: string) => {
    setBusy(id)
    try {
      await onRun(id)
      onNote('任务已启动，执行记录保存在会话列表中')
      await onRefresh()
    } finally {
      setBusy(null)
    }
  }

  const handleToggleEnabled = async (task: ScheduledTask) => {
    await handleUpdate(task.id, { enabled: !task.enabled })
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85vh] max-w-4xl flex-col">
        <DialogHeader>
          <div className="flex items-start gap-3 pr-6">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-secondary">
              <Calendar className="h-5 w-5 text-foreground" />
            </div>
            <div className="min-w-0">
              <DialogTitle>定时任务</DialogTitle>
              <DialogDescription>
                配置定期执行的任务，支持 cron 表达式（分 时 日 月 周）
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {showForm ? (
            <TaskForm
              busy={busy === 'create'}
              onSubmit={handleCreate}
              onCancel={() => setShowForm(false)}
            />
          ) : editingTask ? (
            <TaskForm
              task={editingTask}
              busy={busy === editingTask.id}
              onSubmit={(updates) => handleUpdate(editingTask.id, updates)}
              onCancel={() => setEditingTask(null)}
            />
          ) : (
            <div className="grid gap-3">
              {tasks.length === 0 ? (
                <div className="rounded-xl border border-dashed border-border bg-secondary/40 px-6 py-8 text-center">
                  <Calendar className="mx-auto mb-3 h-10 w-10 text-muted-foreground" />
                  <p className="mb-2 text-[18px] font-medium text-foreground">还没有定时任务</p>
                  <p className="text-[16px] text-muted-foreground">
                    点击「新建任务」创建第一个定时任务
                  </p>
                </div>
              ) : (
                tasks.map((task) => (
                  <TaskCard
                    key={task.id}
                    task={task}
                    isRunning={running.includes(task.id)}
                    busy={busy === task.id}
                    onEdit={() => setEditingTask(task)}
                    onDelete={() => void handleDelete(task.id).catch((err: unknown) => onNote(String(err)))}
                    onRun={() => void handleRun(task.id).catch((err: unknown) => onNote(String(err)))}
                    onToggle={() => void handleToggleEnabled(task).catch((err: unknown) => onNote(String(err)))}
                  />
                ))
              )}
            </div>
          )}
        </div>

        <DialogFooter>
          {!showForm && !editingTask ? (
            <Button onClick={() => setShowForm(true)}>
              <Plus className="h-4 w-4" />
              新建任务
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function TaskForm({
  task,
  busy,
  onSubmit,
  onCancel,
}: {
  task?: ScheduledTask
  busy: boolean
  onSubmit: (updates: { name?: string; cron?: string; prompt?: string; enabled?: boolean }) => Promise<void>
  onCancel: () => void
}) {
  const [name, setName] = useState(task?.name ?? '')
  const [cron, setCron] = useState(task?.cron ?? '')
  const [prompt, setPrompt] = useState(task?.prompt ?? '')
  const [enabled, setEnabled] = useState(task?.enabled ?? true)
  const [error, setError] = useState('')

  const submit = async () => {
    setError('')
    if (!name.trim() || !cron.trim() || !prompt.trim()) {
      setError('所有字段都必须填写')
      return
    }
    try {
      await onSubmit({ name: name.trim(), cron: cron.trim(), prompt: prompt.trim(), enabled })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className="grid gap-4">
      <div className="grid gap-1.5">
        <Label>任务名称</Label>
        <Input
          value={name}
          placeholder="例如：每日摘要"
          onChange={(e) => setName(e.target.value)}
        />
      </div>

      <div className="grid gap-1.5">
        <Label>Cron 表达式</Label>
        <Input
          value={cron}
          placeholder="0 9 * * * （每天 9:00）"
          onChange={(e) => setCron(e.target.value)}
        />
        <p className="text-[15px] text-muted-foreground">
          格式：分 时 日 月 周。示例：
          <code className="ml-1 rounded bg-secondary px-1.5 py-0.5 font-mono text-[14px]">0 9 * * *</code>
          每天 9:00，
          <code className="ml-1 rounded bg-secondary px-1.5 py-0.5 font-mono text-[14px]">0 */2 * * *</code>
          每 2 小时
        </p>
      </div>

      <div className="grid gap-1.5">
        <Label>执行内容</Label>
        <Textarea
          value={prompt}
          placeholder="输入要执行的提示词，例如：检查今天的工作日志，生成一份简要摘要"
          rows={4}
          onChange={(e) => setPrompt(e.target.value)}
        />
      </div>

      {task ? (
        <div className="flex items-center gap-2">
          <Switch checked={enabled} onCheckedChange={setEnabled} />
          <Label>{enabled ? '已启用' : '已禁用'}</Label>
        </div>
      ) : null}

      {error ? (
        <p className="rounded-md border border-border border-l-4 border-l-brand bg-brand-soft px-3 py-2 text-[17px] text-foreground">
          {error}
        </p>
      ) : null}

      <DialogFooter>
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          取消
        </Button>
        <Button onClick={submit} disabled={busy}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          {task ? '保存' : '创建'}
        </Button>
      </DialogFooter>
    </div>
  )
}

function TaskCard({
  task,
  isRunning,
  busy,
  onEdit,
  onDelete,
  onRun,
  onToggle,
}: {
  task: ScheduledTask
  isRunning: boolean
  busy: boolean
  onEdit: () => void
  onDelete: () => void
  onRun: () => void
  onToggle: () => void
}) {
  return (
    <div
      className={`rounded-lg border border-border bg-background p-4 transition-colors ${
        isRunning ? 'border-info bg-info-soft/20' : ''
      }`}
    >
      <div className="task-card-layout flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <h3 className="truncate text-[18px] font-semibold text-foreground">{task.name}</h3>
            {isRunning ? (
              <Badge variant="info">
                <Loader2 className="h-3 w-3 animate-spin" />
                运行中
              </Badge>
            ) : task.enabled ? (
              <Badge variant="success">启用</Badge>
            ) : (
              <Badge variant="warning">禁用</Badge>
            )}
          </div>

          <div className="mt-2 space-y-1 text-[15px] text-muted-foreground">
            <div className="flex items-center gap-2">
              <Clock className="h-3.5 w-3.5" />
              <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[14px]">{task.cron}</code>
            </div>
            {task.next_run_at ? (
              <div className="flex items-center gap-2">
                <Calendar className="h-3.5 w-3.5" />
                <span>下次执行：{formatDateTime(task.next_run_at)}</span>
              </div>
            ) : null}
            {task.last_run_at ? (
              <div className="text-[14px]">上次执行：{formatDateTime(task.last_run_at)}</div>
            ) : null}
          </div>

          <p className="mt-2 line-clamp-2 text-[15px] text-foreground/80">{task.prompt}</p>
        </div>

        <div className="task-card-actions flex flex-col gap-2">
          <Button size="sm" variant="outline" onClick={onEdit} disabled={busy}>
            编辑
          </Button>
          <Button size="sm" variant="outline" onClick={onRun} disabled={busy || isRunning}>
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            立即执行
          </Button>
          <Button size="sm" variant="ghost" onClick={onToggle} disabled={busy}>
            切换启用
          </Button>
          <Button size="sm" variant="ghost" onClick={onDelete} disabled={busy} className="text-brand hover:text-brand">
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>
    </div>
  )
}

function formatDateTime(iso: string): string {
  try {
    const date = new Date(iso.replace(' ', 'T'))
    return date.toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}
