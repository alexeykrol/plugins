// Native panel transport. The host's chat and its controls do not depend on this module.
import type { EngineInterface, Timer } from 'claude-code'
import { isLook } from './persona'
import type { LookId } from './persona'
import { projectsFeed } from './panel-projects'
import type { ProjectsFeed, ProjectsHost } from './panel-projects'
import { notifyFeed } from './panel-notify'
import type { NotifyFeed, NotifyHost } from './panel-notify'

export type PanelCard = {
  title: string
  detail?: string
  document?: boolean
  buttons: readonly { id: string; label: string }[]
}

export type ProjectView = {
  paper: string
  lang: 'en' | 'ru'
  look?: LookId
  // Keep the legacy project payload for older panels. The current web view reads paper and lang.
  job: string | null
  step: string | null
  waiting: string | null
  progress: number | null
  progressText: string | null
  hint: string | null
  canStart: boolean
  cards: readonly PanelCard[]
  // Includes the active gate/card identities, but not volatile progress or ETA.
  choiceKey: string
  press(id: string): Promise<void>
}

const UNAVAILABLE = 'Панель недоступна. Продолжайте в чате.'
const SOCKET = /^\/tmp\/amc-panel\.[a-zA-Z0-9]+\/panel\.sock$/
const MAX_LINE = 256_000
const COLLECTION_TIMEOUT_MS = 12_000
const COLLECTION_ID = /^\d{1,12}$/
const SIDE_SYSTEM = 'You are a separate side chat. Answer in the person’s language. You have no access to the main conversation or its tools.'
// Added when the panel's «Отправить отзыв» opened the chat: the person is leaving feedback, not asking for work.
const SIDE_FEEDBACK = 'This is a feedback chat: the person opened it to tell the team what to improve, what gets in the way or what is missing. ' +
  'Thank them briefly. If their point is unclear, ask at most one clarifying question. Do not start project work, ' +
  'and do not promise fixes or dates. Answer in the person’s language.'
const SIDE_DATE: Intl.DateTimeFormatOptions = { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' }

async function sideSystem($: EngineInterface, feedback = false): Promise<string> {
  const base = feedback ? `${SIDE_SYSTEM} ${SIDE_FEEDBACK}` : SIDE_SYSTEM
  try {
    const now = await $.clock.now()
    // The clock gives Unix milliseconds. Use a zone supplied by the session, not the mod host's default.
    const zone = (await $.env.get('TZ').catch(() => undefined))?.trim()
    let date: Intl.DateTimeFormat
    try {
      date = new Intl.DateTimeFormat('en-US', { ...SIDE_DATE, timeZone: zone || 'UTC' })
    } catch {
      date = new Intl.DateTimeFormat('en-US', { ...SIDE_DATE, timeZone: 'UTC' })
    }
    return `${base} Today is ${date.format(now)} (${date.resolvedOptions().timeZone}).`
  } catch {
    return base
  }
}

type Connection = {
  viewOf: () => Promise<ProjectView>
  chooseLook: (look: LookId) => Promise<void>
  socket?: string
  startup?: Timer
  healthy: boolean
  sending: boolean
  dirty: boolean
  focusing: boolean
  focusOnReady: boolean
  last?: string
  shown?: { key: string; revision: number }
  answers: Set<string>
  projects?: ProjectsFeed
  notify?: NotifyFeed
  settingsPython: () => Promise<string | undefined>
  collectionBusy?: boolean
  collectionRead?: string
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
}

function collectionStatus(value: unknown): { enabled: boolean; active: boolean } {
  const { enabled, active } = record(value)
  if (typeof enabled !== 'boolean' || typeof active !== 'boolean') {
    throw new Error('Invalid collection status')
  }
  return { enabled, active }
}

async function collection($: EngineInterface, conn: Connection, id: string, item?: 'memory' | 'telemetry', on?: boolean) {
  conn.collectionBusy = true
  try {
    let result: object = { code: 'unreadable' }
    const python = await conn.settingsPython().catch(() => undefined)
    if (!python) {
      result = { code: 'engine' }
    } else {
      const run = (args: readonly string[]) => $.process.run(
        ['/usr/bin/env', `PYTHONPATH=${$.plugin.root}/src`, python, '-B', '-m', 'vp', ...args],
        { timeoutMs: COLLECTION_TIMEOUT_MS })
      let wrote = true
      if (item !== undefined && typeof on === 'boolean') {
        try {
          const answer = await run([item === 'memory' ? 'base' : 'telemetry', on ? 'on' : 'off'])
          wrote = answer.exitCode === 0
        } catch {
          wrote = false
        }
      }
      try {
        const answer = await run(['settings', 'show', '--json'])
        if (answer.exitCode === 0 && !answer.isStdoutTruncated) {
          const raw = record(JSON.parse(answer.stdout))
          // Only boolean state crosses the bridge. The page never receives engine text or a URL.
          const state = { memory: collectionStatus(raw.memory), telemetry: collectionStatus(raw.telemetry) }
          const code = !wrote ? 'failed' : item !== undefined && state[item].enabled !== on ? 'unchanged' : 'ready'
          result = { state, code }
        }
      } catch {
        // A failed read leaves both settings unknown, including after a write.
      }
    }
    if (active === conn && conn.healthy) {
      // The CLI is done. The next click can arrive before the socket acknowledges this reply.
      void post($, conn, { op: 'collection', id, ...result })
    }
  } finally {
    conn.collectionBusy = false
    const queued = conn.collectionRead
    conn.collectionRead = undefined
    if (queued && active === conn && conn.healthy) {
      void collection($, conn, queued)
    }
  }
}

let active: Connection | undefined
let warned = false
let revision = 0
let pressing = false
let project = 'Сессия'
let drawnSession = false

function unavailable($: EngineInterface): void {
  if (!warned) {
    warned = true
    try {
      $.ui.status(UNAVAILABLE)
    } catch {
      // Some hosts have no status line either.
    }
  }
}

async function post($: EngineInterface, conn: Connection, body: object): Promise<boolean> {
  if (active !== conn || conn.socket === undefined) {
    return false
  }
  try {
    const response = await $.http.fetch('http://localhost/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      socketPath: conn.socket,
      body: JSON.stringify(body),
    })

    return response.ok && record(JSON.parse(response.text)).ok === true
  } catch {
    return false
  }
}

function disconnect($: EngineInterface, conn: Connection): void {
  if (active === conn) {
    conn.healthy = false
    conn.projects?.stop()
    conn.notify?.stop()
    void post($, conn, { op: 'disconnected' })
    conn.shown = undefined
    unavailable($)
  }
}

async function sendState($: EngineInterface, conn: Connection): Promise<void> {
  conn.sending = true
  try {
    while (active === conn && conn.healthy && conn.dirty) {
      conn.dirty = false
      const { choiceKey, press: _press, ...view } = await conn.viewOf()
      const version = conn.shown?.key === choiceKey ? conn.shown.revision : ++revision
      const state = { op: 'state', ...view, revision: version }
      const serialized = JSON.stringify(state)

      if (serialized !== conn.last) {
        // A click can race the HTTP response. It still has to pass the live state check.
        conn.shown = { key: choiceKey, revision: version }
        if (!(await post($, conn, state))) {
          disconnect($, conn)
          return
        }
        conn.last = serialized
      }
    }
  } catch {
    disconnect($, conn)
  } finally {
    conn.sending = false
  }
}

export function panelRefresh($: EngineInterface): void {
  const conn = active

  if (conn?.healthy) {
    conn.dirty = true
    if (!conn.sending) {
      void sendState($, conn)
    }
  }
}

async function press($: EngineInterface, conn: Connection, id: string, version: unknown): Promise<void> {
  const shown = conn.shown

  if (pressing || !conn.healthy || shown === undefined || version !== shown.revision) {
    return
  }
  pressing = true
  let delivered = false
  try {
    const view = await conn.viewOf()

    if (active === conn && conn.healthy && conn.shown === shown && view.choiceKey === shown.key &&
        ((id === 'start' && view.canStart) || view.cards.some(card => card.buttons.some(button => button.id === id)))) {
      delivered = true
      await view.press(id)
    }
  } finally {
    pressing = false
    if (delivered && conn.shown === shown) {
      // Re-arm the web controls when a submit fails or when the guided start has not selected a job yet.
      conn.shown = undefined
    }
    panelRefresh($)
  }
}

async function sideChat($: EngineInterface, conn: Connection, chat: string, raw: unknown, feedback = false): Promise<void> {
  if (!conn.healthy || conn.answers.has(chat) || !Array.isArray(raw) || raw.length < 1 || raw.length > 300) {
    return
  }
  const messages = raw.map(record)
  if (messages.at(-1)?.role !== 'user' || messages.some(message =>
    (message.role !== 'user' && message.role !== 'assistant') || typeof message.text !== 'string')) {
    return
  }
  const prompt = messages.length === 1 ? String(messages.at(0)?.text) : messages
    .map(message => `${message.role === 'user' ? 'Person' : 'You'}: ${message.text}`).join('\n\n')

  conn.answers.add(chat)
  let result: { text: string } | { error: string } = { error: 'Не удалось получить ответ.' }
  try {
    const reply = await $.model.complete({ model: 'sonnet', system: await sideSystem($, feedback), prompt, maxTokens: 4096, timeoutMs: 120_000 })

    if (reply.isAnswered) {
      result = { text: reply.text }
    }
  } catch {
    // A side-chat failure belongs only to that conversation.
  }
  try {
    if (!(await post($, conn, { op: 'answer', chat, ...result }))) {
      disconnect($, conn)
    }
  } finally {
    conn.answers.delete(chat)
  }
}

function line($: EngineInterface, conn: Connection, text: string): void {
  let event: Record<string, unknown>
  try {
    event = record(JSON.parse(text))
  } catch {
    return
  }
  if (event.event === 'ready' && conn.socket === undefined && typeof event.socket === 'string' && SOCKET.test(event.socket)) {
    conn.startup?.cancel()
    conn.socket = event.socket
    conn.healthy = true
    panelRefresh($)
    if (conn.focusOnReady) {
      void focus($, conn)
    }
  } else if (event.event === 'press' && typeof event.id === 'string') {
    void press($, conn, event.id, event.revision).catch(() => undefined)
  } else if (event.event === 'look' && isLook(event.look) && active === conn && conn.healthy) {
    void conn.chooseLook(event.look).catch(() => undefined)
  } else if (event.event === 'projects' && active === conn && conn.healthy) {
    conn.projects?.event(event)
  } else if (event.event === 'notify' && active === conn && conn.healthy) {
    conn.notify?.event(event)
  } else if (event.event === 'collection' && active === conn && conn.healthy &&
      typeof event.id === 'string' && COLLECTION_ID.test(event.id)) {
    const { id, item, on } = event
    const fields = Object.keys(event).length
    if (fields === 2) {
      if (conn.collectionBusy) conn.collectionRead = id
      else void collection($, conn, id)
    } else if (fields === 4 && !conn.collectionBusy && (item === 'memory' || item === 'telemetry') && typeof on === 'boolean') {
      void collection($, conn, id, item, on)
    }
  } else if (event.event === 'ask' && typeof event.chat === 'string' && /^[\da-f-]{36}$/i.test(event.chat)) {
    void sideChat($, conn, event.chat, event.messages, event.kind === 'feedback')
  }
}

async function run($: EngineInterface, conn: Connection): Promise<void> {
  try {
    const root = $.plugin.root
    let binary = `${root}/panel/Elsa.app/Contents/MacOS/panel`
    if (!(await $.fs.exists(binary))) {
      binary = `${root}/panel/bin/panel`
      if (!(await $.fs.exists(binary))) {
        unavailable($)
        return
      }
    }
    const id = await $.session.id()
    const home = (await $.env.get('VP_HOME'))?.trim() || undefined
    const child = $.process.spawn({ argv: [binary, '--web', `${root}/panel/web`, '--session', id,
      '--project', project, ...(home === undefined ? [] : ['--data', `${home}/panel`])] })
    // The stream's result can also reject on a host without process spawning.
    void child.result.catch(() => undefined)
    try {
      conn.startup = $.clock.after(5000, () => {
        if (active === conn && conn.socket === undefined) {
          unavailable($)
        }
      })
    } catch {
      // A host without a clock still detects an ended child.
    }
    let rest = ''
    let dropping = false

    for await (const piece of child) {
      if (piece.stream !== 'stdout') {
        continue
      }
      const parts = piece.text.split('\n')
      for (const [i, part] of parts.entries()) {
        if (!dropping && rest.length + part.length <= MAX_LINE) {
          rest += part
        } else {
          dropping = true
        }
        if (i < parts.length - 1) {
          if (!dropping) {
            line($, conn, rest)
          }
          dropping = false
          rest = ''
        }
      }
    }
    const exit = await child.result

    if (conn.socket === undefined || exit.code !== 0) {
      unavailable($)
    }
  } catch {
    unavailable($)
  } finally {
    conn.startup?.cancel()
    conn.projects?.stop()
    conn.notify?.stop()
    if (active === conn) {
      active = undefined
    }
  }
}

async function focus($: EngineInterface, conn: Connection): Promise<void> {
  conn.focusing = true
  try {
    if (await post($, conn, { op: 'focus' })) {
      if (!conn.healthy) {
        conn.last = undefined
      }
      conn.healthy = true
      panelRefresh($)
    } else {
      disconnect($, conn)
    }
  } finally {
    conn.focusing = false
  }
}

export function panelOpen($: EngineInterface, viewOf: () => Promise<ProjectView>, chooseLook: Connection['chooseLook'],
  projects: ProjectsHost, notify: NotifyHost, settingsPython: Connection['settingsPython'], explicit = false): void {
  if (active !== undefined) {
    if (explicit) {
      if (active.socket === undefined) {
        active.focusOnReady = true
      } else if (!active.focusing) {
        void focus($, active)
      }
    }
    return
  }
  // A missing or unsupported panel is not tried on every stage entrance. The user can reopen.
  if (!explicit && (!drawnSession || warned)) {
    return
  }
  const conn: Connection = {
    viewOf, chooseLook, settingsPython, healthy: false, sending: false, dirty: false, focusing: false,
    focusOnReady: explicit, answers: new Set(),
  }

  conn.projects = projectsFeed($, body => post($, conn, body), projects)
  conn.notify = notifyFeed(body => post($, conn, body), notify)
  active = conn
  void run($, conn)
}

export async function panelPrepare($: EngineInterface, cwd: string, drawn: boolean): Promise<void> {
  project = cwd.split('/').filter(Boolean).at(-1) ?? 'Сессия'
  drawnSession = drawn
  try {
    await $.command.register({ name: 'panel', description: 'Открыть панель AI Movie Company' })
  } catch {
    // The AbovePrompt button remains available.
  }
}
