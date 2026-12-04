// The panel's Projects tab: what the engine says about the person's projects, read only.
// The page names a project by an opaque id. Folders are looked up here, from the engine's own list.
import type { EngineInterface, Timer } from 'claude-code'

type Words = { ru: string; en: string }
export type ProjectsHost = {
  /** Quiet engine read (`vp projects …`). undefined: the engine is not installed yet. */
  read(args: readonly string[]): Promise<unknown>
  /** Send one message to the main chat as the person's own words. */
  say(text: string): Promise<void>
  lang(): Promise<'en' | 'ru'>
}
export type ProjectsFeed = { event(event: Record<string, unknown>): void; stop(): void }

const ID = /^[0-9a-f]{16}$/
const STATUS = ['work', 'waiting', 'failed', 'done', 'missing', 'unknown']
const PHASE = ['done', 'current', 'waiting', 'todo', 'failed']
const MAX_ROWS = 30
const MAX_PHASES = 30
const MAX_TODO = 60
const REFRESH_MS = 15_000
const REFRESH_MAX_MS = 60_000

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
}

function list(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.map(record) : []
}

function line(value: unknown, most = 200): string {
  return typeof value === 'string' ? value.replace(/[\s\p{Cc}‪-‮⁦-⁩]+/gu, ' ').trim().slice(0, most) : ''
}

function words(value: unknown): Words | null {
  const { ru, en } = record(value)
  const both = { ru: line(ru), en: line(en) }

  return both.ru !== '' && both.en !== '' ? both : null
}

function oneOf(value: unknown, known: readonly string[], otherwise: string): string {
  return typeof value === 'string' && known.includes(value) ? value : otherwise
}

function rowOf(raw: Record<string, unknown>) {
  return {
    id: String(raw.id),
    title: line(raw.title),
    kind: raw.kind === 'text' ? 'text' : 'recording',
    status: oneOf(raw.status, STATUS, 'unknown'),
    date: line(raw.last_activity, 40),
  }
}

/** What leaves for the page: closed codes, clipped lines, no folder and no raw engine text. */
function detailOf(raw: Record<string, unknown>) {
  const phases = list(raw.phases).slice(0, MAX_PHASES).flatMap(phase => {
    const label = words(phase.label)
    return label === null ? [] : [{ label, status: oneOf(phase.status, PHASE, 'todo') }]
  })
  const wait = record(raw.waiting)
  const waiting = words(wait.text)
  const todo = list(raw.todo).flatMap(item => {
    const text = line(item.text)
    return text === '' || (item.status !== 'open' && item.status !== 'done') ? [] : [{ text, done: item.status === 'done' }]
  })
  const open = todo.filter(item => !item.done).slice(0, MAX_TODO)
  const closed = todo.filter(item => item.done)

  return {
    ...rowOf(raw),
    current: words(record(raw.current).label),
    phases,
    done: phases.filter(phase => phase.status === 'done').length,
    waiting: waiting === null ? null : { text: waiting, person: wait.person === true },
    todo: [...open, ...closed.slice(Math.max(0, closed.length - (MAX_TODO - open.length)))],
    todoUnreadable: raw.todo_unreadable === true,
  }
}

function messageOf(lang: 'en' | 'ru', title: string, folder: string): string {
  return lang === 'ru' ? `Эльза, продолжим проект «${title}». Папка: ${folder}` : `Elsa, let's continue the project “${title}”. Folder: ${folder}`
}

export function projectsFeed($: EngineInterface, send: (body: object) => Promise<boolean>, host: ProjectsHost): ProjectsFeed {
  let folders = new Map<string, { folder: string; title: string; missing: boolean }>()
  let watching = false
  let selected = ''
  let reading = false
  let again = false
  let saying = false
  let interval = REFRESH_MS
  let last = ''
  let timer: Timer | undefined

  /** Telegram is linked, but it sends nothing until the person accepts the new terms. */
  async function telegramPaused(): Promise<boolean> {
    try {
      return record(await host.read(['telegram', '--json'])).paused === true
    } catch {
      return false
    }
  }

  async function snapshot(): Promise<object> {
    const paused = await telegramPaused()
    const body = await listed()
    // Only when paused: the page clears the line when the flag is gone.
    return paused ? { ...body, telegramPaused: true } : body
  }

  async function listed(): Promise<object> {
    const answer = await host.read(['list', '--json', '--all', '--limit', String(MAX_ROWS)])
    if (answer !== undefined && !Array.isArray(answer)) {
      throw new Error('Unexpected project list')
    }
    const found = list(answer).filter(raw => typeof raw.id === 'string' && ID.test(raw.id) &&
      typeof raw.folder === 'string' && raw.folder.startsWith('/')).slice(0, MAX_ROWS)

    folders = new Map(found.map(raw => [String(raw.id),
      { folder: String(raw.folder), title: line(raw.title), missing: raw.status === 'missing' }]))
    const rows = found.map(rowOf)
    if (!folders.has(selected)) {
      selected = (rows.find(row => row.status !== 'missing') ?? rows[0])?.id ?? ''
    }
    const target = folders.get(selected)
    if (target === undefined) {
      return { status: 'ready', rows, selected: '', detail: null }
    }
    try {
      const raw = record(await host.read(['show', target.folder, '--json']))
      if (raw.id !== selected) {
        throw new Error('Unexpected project')
      }
      const detail = { ...detailOf(raw), message: messageOf(await host.lang(), target.title, target.folder) }
      return { status: 'ready', rows, selected, detail }
    } catch {
      // One unreadable project must not hide the others.
      return { status: 'ready', rows, selected, detail: null }
    }
  }

  async function refresh(isForced: boolean): Promise<void> {
    if (reading) {
      again ||= isForced
      return
    }
    reading = true
    timer?.cancel()
    try {
      const body = await snapshot().catch(() => ({ status: 'error' }))
      const text = JSON.stringify(body)

      // `again`: a newer choice was made while this one was read, and its answer is on its way.
      if (watching && !again) {
        interval = text === last && !isForced ? Math.min(interval * 2, REFRESH_MAX_MS) : REFRESH_MS
        if ((text !== last || isForced) && !(await send({ op: 'projects', ...body }))) {
          // The panel closed, or it is too old for this tab. Opening the tab asks again.
          watching = false
        }
        last = text
      }
    } finally {
      reading = false
    }
    if (again) {
      again = false
      void refresh(true).catch(() => undefined)
    } else if (watching) {
      try {
        timer = $.clock.after(interval, () => { void refresh(false).catch(() => undefined) })
      } catch {
        // A host without a clock: the tab refreshes when it is opened.
      }
    }
  }

  async function proceed(id: string): Promise<void> {
    const target = folders.get(id)

    if (saying || target === undefined || target.missing) {
      return
    }
    saying = true
    let ok = false
    try {
      await host.say(messageOf(await host.lang(), target.title, target.folder))
      ok = true
    } catch {
      // Not delivered: the page offers the text to copy.
    } finally {
      saying = false
    }
    await send({ op: 'projects', status: 'continue', id, ok })
  }

  return {
    event(event) {
      const id = typeof event.id === 'string' && ID.test(event.id) ? event.id : ''

      if (event.action === 'watch') {
        watching = true
        interval = REFRESH_MS
        if (id !== '') {
          selected = id
        }
        void refresh(true).catch(() => undefined)
      } else if (event.action === 'stop') {
        watching = false
        timer?.cancel()
      } else if (event.action === 'continue') {
        void proceed(id).catch(() => undefined)
      }
    },
    stop() {
      watching = false
      again = false
      timer?.cancel()
    },
  }
}
