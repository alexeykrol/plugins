// The panel's Cases tab: the shipped cases on rails, read from the engine (`vp case …`), read only.
// The one action is «Start with this case»: a fixed message to the main chat as the person's words.
// Contract: docs/knowledge/cases/CONTRACT.md, section "Panel".
import type { EngineInterface, Timer } from 'claude-code'

type Words = { ru: string; en: string }
export type CasesHost = {
  /** Quiet engine read (`vp case …`). undefined: the engine is not installed yet. */
  read(args: readonly string[]): Promise<unknown>
  /** Send one message to the main chat as the person's own words. */
  say(text: string): Promise<void>
  lang(): Promise<'en' | 'ru'>
}
export type CasesFeed = { event(event: Record<string, unknown>): void; stop(): void }

export const CASE_ID = /^[a-z0-9-]{1,64}$/
const VERSION = /^\d{1,3}(\.\d{1,3}){0,2}$/
const CHANNEL = ['beta', 'stable']
const GATES = ['approve', 'always']
const MAX_RAILS = 20
const MAX_OTHERS = 30
const MAX_ITEMS = 12
const MAX_STEPS = 30
// Cases change with a release, not while the tab is open: never read more often than Projects.
const REFRESH_MS = 60_000
const REFRESH_MAX_MS = 300_000

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
}

function list(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.map(record) : []
}

function line(value: unknown, most = 200): string {
  return typeof value === 'string' ? value.replace(/[\s\p{Cc}‪-‮⁦-⁩]+/gu, ' ').trim().slice(0, most) : ''
}

/** Both languages, or one of them standing in for the other; null when neither is there. */
function words(value: unknown, most = 200): Words | null {
  const { ru, en } = record(value)
  const both = { ru: line(ru, most), en: line(en, most) }
  if (both.ru === '' && both.en === '') {
    return null
  }
  return { ru: both.ru || both.en, en: both.en || both.ru }
}

function version(value: unknown): string {
  const text = typeof value === 'number' ? String(value) : typeof value === 'string' ? value : ''
  return VERSION.test(text) ? text : ''
}

type Rail = { id: string; title: Words; version: string; channel: string; for: Words | null }

function railOf(raw: Record<string, unknown>): Rail | null {
  const title = words(raw.title)
  const v = version(raw.version)
  if (typeof raw.id !== 'string' || !CASE_ID.test(raw.id) || title === null || v === '') {
    return null
  }
  return {
    id: raw.id, title, version: v,
    channel: typeof raw.channel === 'string' && CHANNEL.includes(raw.channel) ? raw.channel : 'beta',
    for: words(raw.for) ?? words(raw.summary),
  }
}

function otherOf(raw: Record<string, unknown>) {
  const title = words(raw.title)
  return typeof raw.id === 'string' && CASE_ID.test(raw.id) && title !== null
    ? { id: raw.id, title, result: words(raw.result) } : null
}

/** What leaves for the page: clipped words, closed codes, capped lists; no commands, rules or files. */
function detailOf(rail: Rail, raw: Record<string, unknown>) {
  const result = list(raw.result).flatMap(item => words(item) ?? []).slice(0, MAX_ITEMS)
  const material = list(raw.material).flatMap(item => {
    const text = words(item)
    return text === null ? [] : [{ text, ifMissing: words(item.if_missing) }]
  }).slice(0, MAX_ITEMS)
  const steps = list(raw.steps).flatMap(step => {
    const title = words(step.title)
    return title === null ? [] : [{ title, approve: typeof step.gate === 'string' && GATES.includes(step.gate) }]
  }).slice(0, MAX_STEPS)
  const changes = list(raw.changelog).flatMap(entry => {
    const v = version(entry.version)
    const text = line(entry.ru)
    return v === '' || text === '' ? [] : [{ version: v, date: line(entry.date, 10), text }]
  })
  const change = changes.find(entry => entry.version === rail.version) ?? changes.at(-1) ?? null

  return { ...rail, summary: words(raw.summary, 400), result, material, steps, changelog: change }
}

export function messageOf(lang: 'en' | 'ru', title: Words, v: string): string {
  return lang === 'ru'
    ? `Эльза, новый проект по кейсу «${title.ru}» (версия ${v}, ручной режим).`
    : `Elsa, a new project with the case “${title.en}” (version ${v}, manual mode).`
}

export function casesFeed($: EngineInterface, send: (body: object) => Promise<boolean>, host: CasesHost): CasesFeed {
  let rails = new Map<string, Rail>()
  let watching = false
  let selected = ''
  let reading = false
  let again = false
  let saying = false
  let interval = REFRESH_MS
  let last = ''
  let timer: Timer | undefined

  async function snapshot(): Promise<object> {
    const answer = await host.read(['list', '--json'])
    if (answer !== undefined && !Array.isArray(answer)) {
      throw new Error('Unexpected case list')
    }
    const all = list(answer)
    const found = all.filter(raw => raw.rails === true).flatMap(raw => railOf(raw) ?? []).slice(0, MAX_RAILS)
    const others = all.filter(raw => raw.rails !== true).flatMap(raw => otherOf(raw) ?? []).slice(0, MAX_OTHERS)

    rails = new Map(found.map(rail => [rail.id, rail]))
    if (!rails.has(selected)) {
      selected = found[0]?.id ?? ''
    }
    const rail = rails.get(selected)
    const rows = found.map(({ id, title, version, channel, for: material }) => ({ id, title, version, channel, for: material }))
    if (rail === undefined) {
      return { status: 'ready', rails: rows, others, selected: '', detail: null }
    }
    try {
      const raw = record(await host.read(['show', selected, '--json']))
      if (raw.id !== selected) {
        throw new Error('Unexpected case')
      }
      const detail = { ...detailOf(rail, raw), message: messageOf(await host.lang(), rail.title, rail.version) }
      return { status: 'ready', rails: rows, others, selected, detail }
    } catch {
      // An engine without `case show` for this package: the list stays, the detail waits for an update.
      return { status: 'ready', rails: rows, others, selected, detail: null }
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

      if (watching && !again) {
        interval = text === last && !isForced ? Math.min(interval * 2, REFRESH_MAX_MS) : REFRESH_MS
        if ((text !== last || isForced) && !(await send({ op: 'cases', ...body }))) {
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

  async function start(id: string): Promise<void> {
    const rail = rails.get(id)

    if (saying || rail === undefined) {
      return
    }
    saying = true
    let ok = false
    try {
      await host.say(messageOf(await host.lang(), rail.title, rail.version))
      ok = true
    } catch {
      // Not delivered: the page offers the text to copy.
    } finally {
      saying = false
    }
    await send({ op: 'cases', status: 'start', id, ok })
  }

  return {
    event(event) {
      const id = typeof event.id === 'string' && CASE_ID.test(event.id) ? event.id : ''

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
      } else if (event.action === 'start') {
        void start(id).catch(() => undefined)
      }
    },
    stop() {
      watching = false
      again = false
      timer?.cancel()
    },
  }
}
