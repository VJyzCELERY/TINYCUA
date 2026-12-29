import { useCallback, useEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore } from 'react'
import { api, errorMessage } from './api/client'
import type { ApprovalMode, ModelProfile, Session, SessionInput, StreamEvent, WorkspaceMount } from './api/types'
import type { StreamStatus } from './api/useEventStream'
import { focusNextApproval } from './approvalJump'
import { AgentLinks } from './components/AgentRef'
import { AwaySummary } from './components/chat/AwaySummary'
import { ChatView } from './components/chat/ChatView'
import type { DraftRequest, ModelChoice } from './components/chat/Composer'
import { CommandPalette, type Command } from './components/CommandPalette'
import { NewSessionDialog } from './components/dialogs/NewSessionDialog'
import { SidePanel } from './components/panel/SidePanel'
import { SessionRail } from './components/rail/SessionRail'
import { ShortcutSheet } from './components/ShortcutSheet'
import { TopBar, type StripCounts } from './components/TopBar'
import { WorkspaceContext, type PanelKind, type WorkspaceActions } from './components/workspaceContext'
import { useNotifications } from './hooks/notifications'
import { useShortcuts, type Shortcut } from './hooks/shortcuts'
import { useRailStatus } from './hooks/useRailStatus'
import { useWork } from './hooks/useWork'
import { FirstRun } from './pages/FirstRun'
import { SECTIONS, SettingsOverlay, SettingsPage, type SettingsSection } from './pages/SettingsPage'
import { loadPanel, panelReducer, savePanel } from './state/panelTabs'
import { isActive, openQuestions, statusCounts, type StatusGroup } from './state/session'
import { useSessionState } from './state/useSessionState'
import { resumeTarget } from './state/workers'
import { useTheme, type Theme } from './theme'

type Route = { kind: 'session'; id: string | null } | { kind: 'settings'; section: SettingsSection }

function parseRoute(): Route {
  const hash = window.location.hash.replace(/^#\/?/, '')
  const settings = /^settings(?:\/(\w+))?/.exec(hash)
  if (settings) {
    const section = SECTIONS.find((s) => s === settings[1]) ?? 'session'
    return { kind: 'settings', section }
  }
  const session = /^s\/(.+)$/.exec(hash)
  return { kind: 'session', id: session ? decodeURIComponent(session[1]) : null }
}

function subscribeHash(onChange: () => void) {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

/** The current hash route; navigation writes `location.hash`. */
function useRoute(): Route {
  const hash = useSyncExternalStore(subscribeHash, () => window.location.hash)
  // Parsing is cheap; recompute when the hash text changes.
  return useMemo(() => parseRoute(), [hash]) // eslint-disable-line react-hooks/exhaustive-deps
}

function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const list = window.matchMedia?.(query)
      list?.addEventListener?.('change', onChange)
      return () => list?.removeEventListener?.('change', onChange)
    },
    () => window.matchMedia?.(query).matches ?? false,
  )
}

const PANEL_WIDTH_KEY = 'tinycua-panel-width'
// The Agents table needs about 540 px before its columns collide.
const PANEL_MIN = 560
const PANEL_MAX = 960
const VIEW_KEYS: PanelKind[] = ['agents', 'tasks', 'trace', 'changes', 'screen']
const VIEW_LABELS: Record<PanelKind, string> = { agents: 'Agents', tasks: 'Tasks', trace: 'Trace', changes: 'Changes', screen: 'Screen' }

const clampWidth = (w: number) => Math.min(PANEL_MAX, Math.max(PANEL_MIN, Math.round(w)))

function readWidth(): number {
  const n = Number(localStorage.getItem(PANEL_WIDTH_KEY))
  return Number.isFinite(n) && n > 0 ? clampWidth(n) : PANEL_MIN
}

/** Drag or arrow-key handle between the conversation and the side panel. */
function PanelResizer({ width, onWidth, onDrag }: { width: number; onWidth: (w: number) => void; onDrag: (dragging: boolean) => void }) {
  function onPointerDown(event: React.PointerEvent) {
    event.preventDefault()
    const startX = event.clientX
    const start = width
    const move = (e: PointerEvent) => onWidth(clampWidth(start + startX - e.clientX))
    onDrag(true)
    const up = () => {
      window.removeEventListener('pointermove', move)
      onDrag(false)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize side panel"
      aria-valuenow={width}
      aria-valuemin={PANEL_MIN}
      aria-valuemax={PANEL_MAX}
      tabIndex={0}
      className="w-1.5 shrink-0 cursor-col-resize bg-rule/40 hover:bg-action focus-visible:bg-action max-[900px]:hidden"
      onPointerDown={onPointerDown}
      onKeyDown={(e) => {
        const step = e.key === 'ArrowLeft' ? 32 : e.key === 'ArrowRight' ? -32 : 0
        if (!step) return
        e.preventDefault()
        onWidth(clampWidth(width + step))
      }}
    />
  )
}

interface WorkspaceProps {
  session: Session
  profile: ModelProfile | null
  model: ModelChoice
  onOpenSettings: () => void
  header: (stream: StreamStatus, strip: StripCounts, extra: HeaderExtra) => React.ReactNode
  /** Registers this workspace's command list and shortcut handler with the shell. */
  onCommands: (commands: Command[]) => void
  /** Pending approvals in this session (for the YOLO confirmation in settings). */
  onPending: (n: number) => void
  shortcut: { name: Shortcut; n: number } | null
}

interface HeaderExtra {
  interrupted: string[]
  onResumeInterrupted: () => void
  onShowAgent: (id: string) => void
  panelOpen: boolean
  onTogglePanel: () => void
  pending: number
}

const AWAY_TYPES = new Set(['worker.finished', 'approval.requested', 'question.asked'])

function Workspace({ session, profile, model, onOpenSettings, header, onCommands, onPending, shortcut }: WorkspaceProps) {
  // On a narrow screen the panel is a full-screen sheet, so the chat shows first.
  const [panel, panelDispatch] = useReducer(panelReducer, session.id, (id: string) => {
    const saved = loadPanel(id)
    return window.matchMedia?.('(max-width: 900px)').matches ? { ...saved, open: false } : saved
  })
  const [width, setWidth] = useState(readWidth)
  const [prefill, setPrefill] = useState<DraftRequest | null>(null)
  const [resizing, setResizing] = useState(false)
  const [filter, setFilter] = useState<StatusGroup | null>(null)
  const [approvalsOpen, setApprovalsOpen] = useState(false)
  const [awayEvents, setAwayEvents] = useState<StreamEvent[]>([])
  const [actionError, setActionError] = useState<string | null>(null)

  const openTab = useCallback((kind: PanelKind, scope?: string) => panelDispatch({ type: 'open', kind, scope }), [])
  const notify = useNotifications(session.title || 'Untitled', (event) => {
    if (event.type === 'approval.requested') focusNextApproval()
    else if (event.agent_run_id) openTab('trace', event.agent_run_id)
  })
  const { state, dispatch, stream } = useSessionState(session.id, (event) => {
    notify(event)
    if (event.seq !== null && AWAY_TYPES.has(event.type)) setAwayEvents((list) => [...list, event])
  })
  const { work } = useWork(session.id, state.workVersion)

  useEffect(() => savePanel(session.id, panel), [session.id, panel])
  useEffect(() => localStorage.setItem(PANEL_WIDTH_KEY, String(width)), [width])

  const workspaceMount = useWorkspaceMount()
  const actions = useMemo<WorkspaceActions>(
    () => ({ openTab, prefill: (text) => setPrefill((p) => ({ text, n: (p?.n ?? 0) + 1 })), workdir: session.workdir, workspaceMount }),
    [openTab, session.workdir, workspaceMount],
  )
  const agents = useMemo(() => state.agentOrder.map((id) => state.agents[id]).filter(Boolean), [state.agentOrder, state.agents])
  const counts = useMemo(() => statusCounts(agents), [agents])
  const summaries = useMemo(() => Object.fromEntries((work ?? []).map((w) => [w.worker_id, w.goal_summary])), [work])
  const interrupted = agents.filter((a) => a.status === 'interrupted').map((a) => a.id)
  const pendingIds = useMemo(
    () => new Set(Object.values(state.approvals).filter((a) => a.status === 'pending').map((a) => a.id)),
    [state.approvals],
  )
  useEffect(() => onPending(pendingIds.size), [pendingIds.size, onPending])
  const openCallIds = useMemo(() => new Set(openQuestions(state).map((q) => q.call_id)), [state])
  const mainBusy = isActive(state.mainId ? state.agents[state.mainId]?.status : undefined)

  const resumeAll = useCallback(() => {
    const targets = new Set(interrupted.map((id) => resumeTarget(state.agents[id]).id))
    Promise.all([...targets].map((id) => api.controlAgent(id, 'resume'))).then(
      (rows) => dispatch({ type: 'agents', agents: rows }),
      (e: unknown) => setActionError(errorMessage(e)),
    )
  }, [interrupted, state.agents, dispatch])

  function onCount(group: StatusGroup) {
    if (group === 'need') {
      if (pendingIds.size >= 2) setApprovalsOpen(true)
      else focusNextApproval()
      return
    }
    const next = filter === group ? null : group
    setFilter(next)
    if (next) openTab('agents')
  }

  // Shell shortcuts arrive as requests (`n` makes repeats distinct).
  useEffect(() => {
    if (!shortcut) return
    const { name } = shortcut
    if (name === 'interrupt') {
      if (mainBusy) api.interrupt(session.id).catch((e: unknown) => setActionError(errorMessage(e)))
    } else if (name === 'approval') {
      if (!focusNextApproval() && pendingIds.size > 0) setApprovalsOpen(true)
    } else if (name.startsWith('view:')) {
      openTab(VIEW_KEYS[Number(name.slice(5)) - 1])
    }
  }, [shortcut]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    onCommands([
      ...VIEW_KEYS.map((kind, i) => ({ id: `view:${kind}`, label: `Open ${VIEW_LABELS[kind]}`, group: 'Views', keys: String(i + 1), run: () => openTab(kind) })),
      { id: 'panel', label: panel.open ? 'Hide side panel' : 'Show side panel', group: 'Views', run: () => panelDispatch({ type: 'toggle' }) },
      ...(pendingIds.size > 0 ? [{ id: 'approvals', label: 'Show pending approvals', group: 'Actions', keys: 'A', run: () => setApprovalsOpen(true) }] : []),
      ...(mainBusy ? [{ id: 'interrupt', label: "Interrupt the main agent's turn", group: 'Actions', keys: 'Esc', run: () => void api.interrupt(session.id) }] : []),
      ...agents.map((a) => ({ id: `agent:${a.id}`, label: `Trace of ${a.role} ${a.id.split('-').pop()}`, group: 'Agents', run: () => openTab('trace', a.id) })),
    ])
  }, [agents, panel.open, pendingIds.size, mainBusy, session.id, openTab, onCommands])

  const disabledReason = session.model_profile_id ? null : 'This session has no model profile. Choose one to send messages.'
  const panelOpen = panel.open

  return (
    <WorkspaceContext.Provider value={actions}>
      <AgentLinks agents={state.agents} select={(id) => openTab('trace', id)}>
        {header(
          stream,
          { counts, filter, onCount },
          {
            interrupted,
            onResumeInterrupted: resumeAll,
            onShowAgent: (id) => openTab('trace', id),
            panelOpen,
            onTogglePanel: () => panelDispatch({ type: 'toggle' }),
            pending: pendingIds.size,
          },
        )}
        {actionError && (
          <p role="alert" className="bg-danger/10 px-4 py-2 text-sm text-danger">
            {actionError}
            <button className="ml-2 underline" onClick={() => setActionError(null)}>
              Dismiss
            </button>
          </p>
        )}
        <div className="flex min-h-0 flex-1">
          <main className="min-w-0 flex-1">
            <ChatView
              sessionId={session.id}
              state={state}
              dispatch={dispatch}
              model={model}
              approval={{ mode: session.approval_mode, onOpen: onOpenSettings }}
              prefill={prefill}
              summaries={summaries}
              approvalsOpen={approvalsOpen}
              onCloseApprovals={() => setApprovalsOpen(false)}
              disabledReason={disabledReason}
              banner={<AwaySummary sessionId={session.id} events={awayEvents} lastSeq={state.lastSeq} lastAt={state.lastAt} pendingIds={pendingIds} openCallIds={openCallIds} />}
            />
          </main>
          {panelOpen && <PanelResizer width={width} onWidth={setWidth} onDrag={setResizing} />}
          {/* The panel stays mounted so it can slide: its width eases to 0 (below 900 px the sheet slides off). */}
          <div
            data-side-panel
            inert={!panelOpen}
            aria-hidden={panelOpen ? undefined : true}
            style={{ width: panelOpen ? width : 0 }}
            className={`max-w-[60vw] shrink-0 overflow-hidden transition-[width,translate] ease-standard max-[900px]:fixed max-[900px]:inset-0 max-[900px]:z-30 max-[900px]:w-full! max-[900px]:max-w-none ${resizing ? 'duration-0' : panelOpen ? 'duration-250' : 'duration-200 max-[900px]:translate-x-full'}`}
          >
            <div style={{ width }} className="h-full min-w-0 max-w-[60vw] border-l border-rule bg-sheet max-[900px]:w-full! max-[900px]:max-w-none">
              <SidePanel
                sessionId={session.id}
                state={state}
                dispatch={dispatch}
                workdir={session.workdir}
                maxContext={profile?.max_context}
                panel={panel}
                panelDispatch={panelDispatch}
                work={work}
                summaries={summaries}
                filter={filter}
                onClearFilter={() => setFilter(null)}
              />
            </div>
          </div>
        </div>
      </AgentLinks>
    </WorkspaceContext.Provider>
  )
}

function go(hash: string) {
  window.location.hash = hash
}

let serverInfo: Promise<WorkspaceMount | null> | null = null

/** Docker's host folder behind `/workspace`, fetched once; null natively or on any error. */
function useWorkspaceMount(): WorkspaceMount | null {
  const [mount, setMount] = useState<WorkspaceMount | null>(null)
  useEffect(() => {
    serverInfo ??= api.serverInfo().then(
      (info) => info.workspace_mount,
      () => {
        serverInfo = null // retry on the next open session
        return null
      },
    )
    let live = true
    serverInfo.then((m) => live && setMount(m))
    return () => {
      live = false
    }
  }, [])
  return mount
}

export default function App() {
  const { theme, setTheme } = useTheme()
  const route = useRoute()
  const narrow = useMedia('(max-width: 600px)')
  const [sessions, setSessions] = useState<Session[]>([])
  const [profiles, setProfiles] = useState<ModelProfile[] | null>(null)
  const [lastSessionId, setLastSessionId] = useState<string | null>(route.kind === 'session' ? route.id : null)
  const [railCollapsed, setRailCollapsed] = useState(narrow)
  // Becoming narrow collapses the rail; there it opens as an overlay (FR-025).
  const [wasNarrow, setWasNarrow] = useState(narrow)
  if (narrow !== wasNarrow) {
    setWasNarrow(narrow)
    if (narrow) setRailCollapsed(true)
  }
  // On a narrow screen the rail is a drawer: focus moves into it and back to its opener.
  const drawerOpen = narrow && !railCollapsed
  const drawer = useRef<HTMLDivElement>(null)
  const drawerWasOpen = useRef(false)
  useEffect(() => {
    if (drawerOpen) drawer.current?.querySelector<HTMLElement>('[data-rail-toggle]')?.focus()
    else if (drawerWasOpen.current) document.querySelector<HTMLElement>('[data-sidebar-open]')?.focus()
    drawerWasOpen.current = drawerOpen
  }, [drawerOpen])
  const [dialog, setDialog] = useState<'new' | 'session-settings' | 'shortcuts' | 'palette' | null>(null)
  const [workspaceCommands, setWorkspaceCommands] = useState<Command[]>([])
  const [openPending, setOpenPending] = useState(0)
  const [shortcut, setShortcut] = useState<{ name: Shortcut; n: number } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadProfiles = useCallback(() => {
    api.listProfiles().then(setProfiles, (e: unknown) => {
      setProfiles((p) => p ?? [])
      setError(errorMessage(e))
    })
  }, [])

  useEffect(() => {
    api.listSessions().then(setSessions, (e: unknown) => setError(errorMessage(e)))
    loadProfiles()
  }, [loadProfiles])

  // Remember the open session so Settings → Back returns to it (adjusted during render).
  if (route.kind === 'session' && route.id && route.id !== lastSessionId) setLastSessionId(route.id)
  const selectedId = route.kind === 'session' ? route.id : lastSessionId

  const session = sessions.find((s) => s.id === selectedId) ?? null
  const railStatus = useRailStatus(sessions, session?.id ?? null)
  const profile = profiles?.find((p) => p.id === session?.model_profile_id) ?? null
  const select = useCallback((id: string) => go(`/s/${encodeURIComponent(id)}`), [])
  const closeDialog = useCallback(() => setDialog(null), [])

  // The approval mode is global: the backend applies it to every session (FR-052).
  const applyApprovalMode = useCallback((mode: ApprovalMode) => {
    setSessions((rows) => rows.map((r) => ({ ...r, approval_mode: mode })))
  }, [])

  const update = useCallback(
    async (patch: SessionInput) => {
      if (!session) return
      try {
        const row = await api.updateSession(session.id, patch)
        setSessions((rows) => rows.map((r) => (r.id === row.id ? row : r)))
      } catch (e) {
        setError(errorMessage(e))
        throw e
      }
    },
    [session],
  )

  useShortcuts((name) => {
    if (name === 'help') setDialog('shortcuts')
    else if (name === 'palette') setDialog((d) => (d === 'palette' ? null : 'palette'))
    else if (name === 'sidebar') setRailCollapsed((c) => !c)
    else if (route.kind !== 'session' || !session) return false
    else setShortcut((s) => ({ name, n: (s?.n ?? 0) + 1 }))
  })

  const commands = useMemo<Command[]>(
    () => [
      { id: 'new', label: 'New session', group: 'Actions', run: () => setDialog('new') },
      { id: 'settings', label: 'Open settings', group: 'Actions', run: () => go('/settings/session') },
      { id: 'theme', label: theme === 'dark' ? 'Use light theme' : 'Use dark theme', group: 'Actions', run: () => setTheme(theme === 'dark' ? 'light' : 'dark') },
      { id: 'shortcuts', label: 'Show keyboard shortcuts', group: 'Actions', keys: '?', run: () => setDialog('shortcuts') },
      { id: 'rail', label: railCollapsed ? 'Expand session list' : 'Collapse session list', group: 'Actions', keys: '⌘B', run: () => setRailCollapsed((c) => !c) },
      ...(route.kind === 'session' && session ? workspaceCommands : []),
      ...sessions.map((s) => ({ id: `s:${s.id}`, label: s.title || 'Untitled', group: 'Sessions', run: () => select(s.id) })),
    ],
    [theme, setTheme, railCollapsed, route.kind, session, workspaceCommands, sessions, select],
  )

  const header = (stream: StreamStatus | null, strip?: StripCounts, extra?: HeaderExtra) => (
    <TopBar
      session={session}
      stream={stream}
      strip={strip}
      onToggleSidebar={() => setRailCollapsed((c) => !c)}
      sidebarToggle={narrow && railCollapsed}
      onTogglePanel={extra?.onTogglePanel ?? (() => {})}
      interrupted={extra?.interrupted}
      onResumeInterrupted={extra?.onResumeInterrupted}
      onShowAgent={extra?.onShowAgent}
      panelOpen={extra?.panelOpen}
    />
  )

  // First run stays until the user starts a session, so a saved profile can be tested first.
  const [onboarding, setOnboarding] = useState(false)
  if (!onboarding && profiles !== null && profiles.length === 0) setOnboarding(true)
  const firstRun = onboarding && route.kind !== 'settings'
  let body: React.ReactNode
  if (profiles === null) {
    body = <div className="flex-1" aria-busy="true" />
  } else if (firstRun) {
    body = (
      <FirstRun
        onProfileCreated={loadProfiles}
        onNewSession={() => {
          setOnboarding(false)
          setDialog('new')
        }}
      />
    )
  } else if (route.kind === 'settings') {
    body = (
      <SettingsPage
        section={route.section}
        onSection={(s) => go(`/settings/${s}`)}
        onBack={() => go(lastSessionId ? `/s/${encodeURIComponent(lastSessionId)}` : '/')}
        profiles={profiles}
        sessions={sessions}
        onProfilesChanged={loadProfiles}
        session={session}
        onUpdateSession={update}
        onApprovalModeChange={applyApprovalMode}
        theme={theme}
        onThemeChange={(t: Theme) => setTheme(t)}
      />
    )
  } else if (session) {
    body = (
      <Workspace
        key={session.id}
        session={session}
        profile={profile}
        model={{ profiles, profileId: session.model_profile_id, onChange: (id) => void update({ model_profile_id: id }).catch(() => {}) }}
        onOpenSettings={() => setDialog('session-settings')}
        header={(stream, strip, extra) => header(stream, strip, extra)}
        onCommands={setWorkspaceCommands}
        onPending={setOpenPending}
        shortcut={shortcut}
      />
    )
  } else {
    body = (
      <>
        {header(null)}
        <div className="flex flex-1 flex-col items-center justify-center gap-3 text-muted">
          <p>{sessions.length ? 'Select a session or start a new one.' : 'No sessions yet.'}</p>
          <button className="btn btn-primary" onClick={() => setDialog('new')}>
            New session
          </button>
        </div>
      </>
    )
  }

  return (
    <div className="flex h-dvh overflow-hidden bg-ground text-ink">
      {!firstRun && profiles !== null && narrow && (
        <div
          className={`fixed inset-0 z-40 bg-scrim/40 transition-opacity duration-200 ease-standard ${drawerOpen ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
          aria-hidden
          onClick={() => setRailCollapsed(true)}
        />
      )}
      {!firstRun && profiles !== null && (
        <div
          ref={drawer}
          className={
            narrow
              ? `fixed inset-y-0 left-0 z-50 transition-transform ease-standard ${drawerOpen ? 'translate-x-0 shadow-lg duration-250' : '-translate-x-full duration-200'}`
              : 'contents'
          }
          inert={narrow && !drawerOpen}
          aria-hidden={narrow && !drawerOpen ? true : undefined}
          data-overlay={drawerOpen ? '' : undefined}
          onKeyDown={(event) => {
            if (drawerOpen && event.key === 'Escape' && !event.defaultPrevented) {
              event.preventDefault()
              setRailCollapsed(true)
            }
          }}
        >
        <SessionRail
          sessions={sessions}
          selectedId={route.kind === 'session' ? (session?.id ?? null) : null}
          status={railStatus}
          onSelect={(id) => {
            select(id)
            if (narrow) setRailCollapsed(true)
          }}
          onNew={() => setDialog('new')}
          onSettings={() => go('/settings/session')}
          onRenamed={(row) => setSessions((rows) => rows.map((r) => (r.id === row.id ? row : r)))}
          onDeleted={(id) => {
            setSessions((rows) => rows.filter((r) => r.id !== id))
            if (id === selectedId) {
              setLastSessionId(null)
              go('/')
            }
          }}
          collapsed={narrow ? false : railCollapsed}
          drawer={narrow}
          onToggle={() => setRailCollapsed((c) => !c)}
        />
        </div>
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
        {body}
      </div>
      {dialog === 'new' && profiles && (
        <NewSessionDialog
          profiles={profiles}
          recentWorkdirs={sessions.map((s) => ({ path: s.workdir, label: s.title || 'Untitled' }))}
          onClose={closeDialog}
          onCreated={(created) => {
            setSessions((rows) => [created, ...rows])
            select(created.id)
            setDialog(null)
          }}
        />
      )}
      {dialog === 'session-settings' && profiles && (
        <SettingsOverlay
          onClose={closeDialog}
          session={session}
          onUpdateSession={update}
          onApprovalModeChange={applyApprovalMode}
          profiles={profiles}
          pending={openPending}
        />
      )}
      {dialog === 'shortcuts' && <ShortcutSheet onClose={closeDialog} />}
      {dialog === 'palette' && <CommandPalette commands={commands} onClose={closeDialog} />}
    </div>
  )
}
