// The panel's Settings switch for macOS notifications about new versions and news.
// The engine decides (`vp notify …`); the page gets only a fixed code, never the engine's text.
export type NotifyHost = {
  /** `vp notify …` answer (its JSON, even on a refusal). undefined: the engine is not installed yet. */
  run(args: readonly string[], timeoutMs: number): Promise<unknown>
  lang(): Promise<'en' | 'ru'>
}
export type NotifyFeed = { event(event: Record<string, unknown>): void; stop(): void }

/** The codes vp.notify.REASON_CODES gives, plus the panel's own: `engine` (not installed) and `unreadable`. */
const CODES = ['on', 'off', 'unconfirmed', 'off_unconfirmed', 'terms', 'consent', 'macos', 'denied', 'permission',
  'timeout', 'register', 'service', 'app', 'data', 'failed', 'engine', 'unreadable']
const READ_MS = 15_000
// `on` may wait for the person to answer the macOS permission question (the engine allows 120 s).
const ON_MS = 180_000
const OFF_MS = 30_000

type View = { enabled: boolean; registered: boolean; ok: boolean; available: boolean; code: string }

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
}

function viewOf(value: unknown): View {
  const raw = record(value)
  const code = typeof raw.code === 'string' && CODES.includes(raw.code) ? raw.code : 'failed'

  return {
    enabled: raw.enabled === true, registered: raw.registered === true, ok: raw.ok === true,
    available: raw.available === true, code,
  }
}

export function notifyFeed(send: (body: object) => Promise<boolean>, host: NotifyHost): NotifyFeed {
  let busy = false
  let stopped = false
  /** A switch pressed while a read ran: it is done right after. */
  let queued: boolean | undefined

  async function ask(args: readonly string[], timeoutMs: number): Promise<View | undefined> {
    const answer = await host.run(['notify', ...args, '--json'], timeoutMs)
    return answer === undefined ? undefined : viewOf(answer)
  }

  async function status(): Promise<object> {
    try {
      const view = await ask(['status'], READ_MS)
      if (view === undefined) {
        return { enabled: false, available: false, code: 'engine' }
      }
      return { enabled: view.enabled, available: view.available, code: view.code }
    } catch {
      return { enabled: false, available: false, code: 'unreadable' }
    }
  }

  async function reply(body: object): Promise<void> {
    if (!stopped) {
      await send({ op: 'notify', ...body })
    }
  }

  async function change(on: boolean): Promise<void> {
    let failed: string | undefined
    try {
      const done = on
        ? await ask(['on', '--lang', await host.lang()], ON_MS)
        : await ask(['off'], OFF_MS)
      if (done === undefined) {
        failed = 'engine'
      } else if (!done.ok || (on && !done.registered)) {
        failed = done.code === 'on' || done.code === 'off' ? 'failed' : done.code
        // A half-made registration (saved, not confirmed by the service) is undone, so the
        // unchecked box tells the truth. A refusal of `off` leaves what the engine reports.
        if (on && done.enabled) {
          await ask(['off'], OFF_MS).catch(() => undefined)
        }
      }
    } catch {
      failed = 'unreadable'
    }
    const now = await status()
    await reply(failed === undefined ? now : { ...now, code: failed })
  }

  async function work(run: () => Promise<void>): Promise<void> {
    if (busy) {
      return
    }
    busy = true
    try {
      await run()
      while (queued !== undefined) {
        const on = queued
        queued = undefined
        await change(on)
      }
    } finally {
      busy = false
      queued = undefined
    }
  }

  return {
    event(event) {
      stopped = false
      if (event.on === true || event.on === false) {
        const on = event.on
        if (busy) {
          queued = on
        } else {
          void work(() => change(on)).catch(() => undefined)
        }
      } else if (event.on === undefined) {
        // While a change runs, its answer (with a fresh status) is on its way.
        void work(async () => reply(await status())).catch(() => undefined)
      }
    },
    stop() {
      stopped = true
    },
  }
}
