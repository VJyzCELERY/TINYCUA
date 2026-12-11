import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, errorMessage } from './api/client'
import type { StreamStatus } from './api/useEventStream'
import { focusNextApproval, isApprovalShortcut } from './approvalJump'
import type { ModelProfile, Session, SessionInput } from './api/types'
import { AgentLinks } from './components/AgentRef'
import { ChatView } from './components/chat/ChatView'
import { NewSessionDialog } from './components/dialogs/NewSessionDialog'
import { SettingsDialog } from './components/dialogs/SettingsDialog'
import { RightPanel } from './components/panels/RightPanel'
import { Sidebar } from './components/Sidebar'
import { TopBar, type StripCounts } from './components/TopBar'
import { statusCounts, type StatusGroup } from './state/session'
import { useSessionState } from './state/useSessionState'
import { useTheme } from './theme'

const hashId = () => decodeURIComponent(window.location.hash.replace(/^#\/?s\//, '')) || null

interface WorkspaceProps {
  session: Session
  panelOpen: boolean
  onOpenPanel: () => void
  header: (stream: StreamStatus, strip: StripCounts) => React.ReactNode
  maxContext?: number
}

function Workspace({ session, panelOpen, onOpenPanel, header, maxContext }: WorkspaceProps) {
  const { state, dispatch, stream } = useSessionState(session.id)
  const [focus, setFocus] = useState<{ id: string; n: number } | null>(null)
  const [filter, setFilter] = useState<StatusGroup | null>(null)
  const [agentsRequest, setAgentsRequest] = useState<{ n: number } | null>(null)
  const select = useCallback((id: string) => setFocus((f) => ({ id, n: (f?.n ?? 0) + 1 })), [])
  const counts = useMemo(() => statusCounts(Object.values(state.agents)), [state.agents])

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (isApprovalShortcut(event) && focusNextApproval()) event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function onCount(group: StatusGroup) {
    if (group === 'need') {
      focusNextApproval()
      return
    }
    const next = filter === group ? null : group
    setFilter(next)
    if (next) {
      onOpenPanel()
      setAgentsRequest((r) => ({ n: (r?.n ?? 0) + 1 }))
    }
  }

  return (
    <AgentLinks agents={state.agents} select={select}>
      {header(stream, { counts, filter, onCount })}
      <div className="flex min-h-0 flex-1">
        <main className="min-w-0 flex-1">
          <ChatView sessionId={session.id} state={state} dispatch={dispatch} />
        </main>
        {panelOpen && (
          <div className="w-[28rem] max-w-[45vw] border-l border-rule bg-sheet">
            <RightPanel
              sessionId={session.id}
              state={state}
              dispatch={dispatch}
              workdir={session.workdir}
              focus={focus}
              maxContext={maxContext}
              filter={filter}
              onClearFilter={() => setFilter(null)}
              agentsRequest={agentsRequest}
            />
          </div>
        )}
      </div>
    </AgentLinks>
  )
}

export default function App() {
  const { theme, toggle } = useTheme()
  const [sessions, setSessions] = useState<Session[]>([])
  const [profiles, setProfiles] = useState<ModelProfile[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(hashId)
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [panelOpen, setPanelOpen] = useState(true)
  const [dialog, setDialog] = useState<'new' | 'settings' | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadProfiles = useCallback(() => {
    api.listProfiles().then(setProfiles, (e: unknown) => setError(errorMessage(e)))
  }, [])

  useEffect(() => {
    api.listSessions().then(setSessions, (e: unknown) => setError(errorMessage(e)))
    loadProfiles()
  }, [loadProfiles])

  const select = (id: string) => {
    setSelectedId(id)
    window.location.hash = `/s/${encodeURIComponent(id)}`
  }
  const closeDialog = useCallback(() => setDialog(null), [])
  const session = sessions.find((s) => s.id === selectedId) ?? null

  function update(patch: SessionInput) {
    if (!session) return
    api.updateSession(session.id, patch).then(
      (row) => setSessions((rows) => rows.map((r) => (r.id === row.id ? row : r))),
      (e: unknown) => setError(errorMessage(e)),
    )
  }

  const header = (stream: StreamStatus | null, strip?: StripCounts) => (
    <TopBar
      session={session}
      profiles={profiles}
      stream={stream}
      strip={strip}
      theme={theme}
      onToggleTheme={toggle}
      onToggleSidebar={() => setSidebarOpen((o) => !o)}
      onTogglePanel={() => setPanelOpen((o) => !o)}
      onUpdate={update}
    />
  )

  return (
    <div className="flex h-screen bg-ground text-ink">
      {sidebarOpen && (
        <Sidebar
          sessions={sessions}
          selectedId={selectedId}
          onSelect={select}
          onNew={() => setDialog('new')}
          onSettings={() => setDialog('settings')}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        {error && (
          <p role="alert" className="bg-danger/10 px-4 py-2 text-sm text-danger">
            {error}
            <button className="ml-2 underline" onClick={() => setError(null)}>
              Dismiss
            </button>
          </p>
        )}
        {session ? (
          <Workspace
            key={session.id}
            session={session}
            panelOpen={panelOpen}
            onOpenPanel={() => setPanelOpen(true)}
            header={header}
            maxContext={profiles.find((p) => p.id === session.model_profile_id)?.max_context}
          />
        ) : (
          <>
            {header(null)}
            <div className="flex flex-1 flex-col items-center justify-center gap-3 text-muted">
              <p>Select a session or start a new one.</p>
              <button className="btn btn-primary" onClick={() => setDialog('new')}>
                New session
              </button>
            </div>
          </>
        )}
      </div>
      {dialog === 'new' && (
        <NewSessionDialog
          profiles={profiles}
          onClose={closeDialog}
          onCreated={(created) => {
            setSessions((rows) => [created, ...rows])
            select(created.id)
            setDialog(null)
          }}
        />
      )}
      {dialog === 'settings' && (
        <SettingsDialog profiles={profiles} onProfilesChanged={loadProfiles} onClose={closeDialog} />
      )}
    </div>
  )
}
