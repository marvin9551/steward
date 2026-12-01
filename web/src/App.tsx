import { useCallback, useEffect, useState } from 'react'
import { api, type ScheduledTask, type ScheduledTaskCreate, type ScheduledTaskUpdate } from '@/lib/api'
import { useSteward } from '@/hooks/useSteward'
import { SessionSidebar } from '@/components/SessionSidebar'
import { SettingsDialog } from '@/components/SettingsDialog'
import { ScheduledTasksDialog } from '@/components/ScheduledTasksDialog'
import { Composer } from '@/components/Composer'
import { TopBar } from '@/components/TopBar'
import { Transcript } from '@/components/Transcript'
import { LoginView } from '@/components/LoginView'
import { LogsView } from '@/components/LogsView'
import type { Block } from '@/lib/blocks'
import type { ApprovalDecision } from '@/components/ApprovalCard'

export default function App() {
  const steward = useSteward()
  const [draft, setDraft] = useState('')
  const [activeView, setActiveView] = useState<'chat' | 'logs'>('chat')
  const [showReasoning, setShowReasoning] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [scheduledTasksOpen, setScheduledTasksOpen] = useState(false)
  const [scheduledTasks, setScheduledTasks] = useState<ScheduledTask[]>([])
  const [runningTasks, setRunningTasks] = useState<string[]>([])

  useEffect(() => {
    const stored = localStorage.getItem('steward.reasoning')
    if (stored === null) return
    setShowReasoning(stored === '1')
  }, [])

  useEffect(() => {
    if (!steward.status) return
    const stored = localStorage.getItem('steward.reasoning')
    if (stored === null) setShowReasoning(steward.status.show_reasoning)
  }, [steward.status])

  const toggleReasoning = (value: boolean) => {
    setShowReasoning(value)
    localStorage.setItem('steward.reasoning', value ? '1' : '0')
  }

  const handleSend = async (text: string) => {
    const accepted = await steward.send(text)
    if (accepted) setDraft('')
  }

  const handleDecide = (block: Block, decision: ApprovalDecision) => {
    if (block.kind !== 'approval') return
    void steward.decide(block.approvalId, block.key, decision)
  }

  const pickSuggestion = (text: string) => {
    setDraft(text)
  }

  const loadScheduledTasks = useCallback(async () => {
    try {
      const response = await api.scheduledTasks()
      setScheduledTasks(response.tasks)
      setRunningTasks(response.running)
    } catch (error) {
      console.error('Failed to load scheduled tasks:', error)
    }
  }, [])

  const createScheduledTask = async (task: ScheduledTaskCreate) => {
    await api.createScheduledTask(task)
  }

  const updateScheduledTask = async (id: string, updates: ScheduledTaskUpdate) => {
    await api.updateScheduledTask(id, updates)
  }

  const deleteScheduledTask = async (id: string) => {
    await api.deleteScheduledTask(id)
  }

  const runScheduledTask = async (id: string) => {
    await api.runScheduledTask(id)
  }

  const handleNewSession = () => {
    setActiveView('chat')
    void steward.newSession()
  }

  const handleSelectSession = (id: string) => {
    setActiveView('chat')
    void steward.selectSession(id)
  }

  if (steward.user === null) {
    return <LoginView onLogin={steward.login} />
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className="flex flex-1 min-h-0">
        <SessionSidebar
          sessions={steward.sessions}
          session={steward.session}
          activeView={activeView}
          onNew={handleNewSession}
          onSelect={handleSelectSession}
          onToggleLogs={() => setActiveView((current) => current === 'logs' ? 'chat' : 'logs')}
          onOpenSettings={() => setSettingsOpen(true)}
          onOpenScheduledTasks={() => setScheduledTasksOpen(true)}
        />
        <main className="flex min-w-0 flex-1 flex-col min-h-0">
          {activeView === 'logs' ? (
            <LogsView onJumpToSession={handleSelectSession} onNote={steward.setNote} />
          ) : (
            <>
          <TopBar
            session={steward.session}
            onLogout={steward.logout}
          />
          <Transcript
            blocks={steward.blocks}
            showReasoning={showReasoning}
            busy={steward.busy}
            onDecide={handleDecide}
            onPick={pickSuggestion}
          />
          <Composer
            value={draft}
            onChange={setDraft}
            onSend={handleSend}
            busy={steward.busy}
            connected={steward.connected}
            note={steward.note}
            status={steward.status}
            showReasoning={showReasoning}
            onToggleReasoning={toggleReasoning}
            onPermission={steward.setPermission}
          />
            </>
          )}
        </main>
      </div>
      <SettingsDialog
        open={settingsOpen}
        onOpenChange={setSettingsOpen}
        provider={steward.provider}
        profiles={steward.profiles}
        user={steward.user}
        status={steward.status}
        feishu={steward.feishu}
        onSave={steward.saveProvider}
        onTest={steward.testProvider}
        onSyncModels={steward.syncModels}
        onSaveProfile={steward.saveProfile}
        onApplyProfile={steward.applyProfile}
        onDeleteProfile={steward.deleteProfile}
        onChangePassword={steward.changePassword}
        onSaveFeishu={steward.saveFeishu}
        onNote={steward.setNote}
      />
      <ScheduledTasksDialog
        open={scheduledTasksOpen}
        onOpenChange={setScheduledTasksOpen}
        tasks={scheduledTasks}
        running={runningTasks}
        onCreate={createScheduledTask}
        onUpdate={updateScheduledTask}
        onDelete={deleteScheduledTask}
        onRun={runScheduledTask}
        onRefresh={loadScheduledTasks}
        onNote={steward.setNote}
      />
    </div>
  )
}
