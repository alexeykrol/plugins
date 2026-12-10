// The editing director's presence in the interface.
//
// While the director is "on stage" in a session, the person can see it: replies open with her
// name and picture, her first reply opens with a welcome splash, a band above the prompt says
// she is here (name, release, notices, position and progress) and holds a Leave button,
// the work indicator speaks her words, and the app takes the selected "Elsa's room"
// look. The model gets the one-page contract (persona/contract.md) with the first command that
// calls her, and in the system prompt after a compaction.
//
// The words on the interface are Russian or English: the system language the first time the
// director is called, then the language of the conversation (see noteLang).
//
// The stage is per session. It is entered by the plugin's conversational commands and skills
// (persona.ts: STAGE_COMMANDS), by /director, by /elsa (which also runs the guided start) or by a
// message that only calls her by name ("Эльза", "Привет, Эльза"), which turns into the guided
// start too. It is left by the Leave button or /director-off. The technical commands (doctor,
// learn) neither enter nor leave it. Other sessions stay plain.
//
// A document the person is asked to approve (a brief, a screenplay, a plan) is shown in a pane
// beside the chat: the model calls the mod's tool `show_document` before it asks, the pane draws
// one large line saying what to do, the document, and the answer buttons; a press goes to the
// chat as the person's own message, so the skills receive «Утверждаю» exactly as if typed.
//
// The channel to the person: at a session's start the mod sends the engine's telemetry in the
// background (`vp telemetry flush --detach`) and asks for news (`vp messages poll --json`): messages
// from the plugin's authors, a newer version already downloaded by an update ("quit Claude and open
// it again"), the reminder to turn auto-update on. A notice is shown — a toast and a line above the
// prompt — only while nothing runs: no turn, no document waiting for an answer, no open question,
// and `vp busy` false (no render, upload or generation; a restart would kill it). Otherwise it waits
// and is looked at again when a turn ends.
//
// A hand step outside the chat (quit and reopen Claude, quit CapCut, open a site, copy a key) is
// never plain chat text: the model calls the mod's tool `show_action`, and a framed card leads the
// band above the prompt (a pane where no band is drawn) with a «👉 ОДНО ДЕЙСТВИЕ» mark, the one
// action, how to do it, the look-alike not to touch (❌), what comes after, the check «Вы поняли,
// что нужно сделать именно это?» and its buttons. A restart card is kept in `$.store`; when Claude
// opens again within a day a welcome-back card picks the work up from that place.
//
// The mod never touches the engine's rules: gates, refusals and the human-answer guard live in
// the skills, the commands and src/vp.

import { atom, read, update } from 'claude-code'
import type {
  CommandRunResult,
  EngineInterface,
  Register,
  ThemeSetArgs,
  Timer,
  ToolCallResult,
  UiOpenResult,
} from 'claude-code'

import type {
  ActionCard,
  BackgroundTask,
  ChannelNotice,
  DirectorLang,
  DirectorMood,
  LiveProgress,
  OwnProgress,
  PendingRestart,
  TurnWork,
  WelcomeCard,
  WorkTask,
} from '../types'

import { makeColors } from './make-colors.js'
import {
  ACTION_UNCLEAR,
  ACTION_CHECK,
  ACTION_MARK,
  ACTION_NOT_MARK,
  ACTION_RESTART_NOTE,
  AVATAR,
  AVATAR_TEXT,
  BACK_NOTE,
  bandInk,
  THEME_INK,
  BACK_OPTION,
  bandColor,
  bandHue,
  buildInfoOf,
  CALLED_NOTE,
  CONTINUE,
  continueText,
  CONTRACT_LEAD,
  DEFAULT_LOOK,
  DOC_BUTTONS,
  DOC_EMPTY,
  DOC_GLANCE,
  docInstructionText,
  docSentText,
  backgroundText,
  barCells,
  clockText,
  ESTIMATE_AFTER_MS,
  estimatedFraction,
  ELSA_TEXT,
  etaText,
  HERE_TEXT,
  isLook,
  isNameCall,
  LEAVE,
  OPEN_PANEL,
  ownProgressText,
  LEFT_NOTE,
  LEFT_TEXT,
  LEFT_TOAST,
  LOOK_IDS,
  LOOKS,
  NAME,
  NAME_CALL_NOTE,
  NOT_ON_STAGE_TEXT,
  NOTICE_DISMISS,
  NO_BUILD,
  ON_STAGE,
  POSITION_WORDS,
  releaseLabel,
  REMINDER_LATER,
  REMINDER_ON,
  REMINDER_TEXT,
  RESTART_LATER,
  RESTART_NOW,
  restartAskNote,
  resumeNote,
  SPINNER_WORDS,
  STAGE_COMMANDS,
  START_FALLBACK,
  stepOfText,
  SWITCHED_OFF_NOTE,
  SWITCHED_OFF_TEXT,
  THINKING_LIVE,
  TOOL_WORDS,
  UPDATE_INSTALL,
  UPDATE_LATER,
  updateInstallError,
  updateOfferText,
  updateReadyText,
  VERSION,
  WELCOME_BACK,
  ALWAYS_LIGHT,
  lookColorsInput,
} from './persona'
import type { BuildInfo, Ink, LookId } from './persona'
import { panelOpen, panelPrepare, panelRefresh } from './panel'
import type { PanelCard, ProjectView, UpdateView } from './panel'
import { splashAlt, splashSvg, SPLASH_HEIGHT, SPLASH_WIDTH } from './splash'

const IDLE_WORK: TurnWork = { isRunning: false, startedAt: null, label: null, tasks: [] }

const onStage = atom({ plugin: 'ai-movie-company', key: 'onStage' } as const, false)
const lang = atom({ plugin: 'ai-movie-company', key: 'lang' } as const, 'en')
// Keep the choice and the current hue in the same numeric atom so a repaint sees both together.
const HUES = 360
const tint = atom({ plugin: 'ai-movie-company', key: 'tint' } as const, bandHue(DEFAULT_LOOK, 0))
const lookOf = (tint: number): LookId => LOOK_IDS[Math.floor(tint / HUES)] ?? DEFAULT_LOOK
const tintOf = (look: LookId, at: number): number => HUES * LOOK_IDS.indexOf(look) + bandHue(look, at / 1000)
const paperOf = (tint: number): string => bandColor(lookOf(tint), tint % HUES)
const progress = atom({ plugin: 'ai-movie-company', key: 'progress' } as const, null)
const mood = atom({ plugin: 'ai-movie-company', key: 'mood' } as const, 'idle')
const beat = atom({ plugin: 'ai-movie-company', key: 'beat' } as const, 0)
const work = atom({ plugin: 'ai-movie-company', key: 'work' } as const, IDLE_WORK)
const own = atom({ plugin: 'ai-movie-company', key: 'own' } as const, null as OwnProgress | null)
const background = atom({ plugin: 'ai-movie-company', key: 'background' } as const, [] as BackgroundTask[])
const doc = atom({ plugin: 'ai-movie-company', key: 'doc' } as const, null)
const notice = atom({ plugin: 'ai-movie-company', key: 'notice' } as const, null)
const action = atom({ plugin: 'ai-movie-company', key: 'action' } as const, null)
const welcome = atom({ plugin: 'ai-movie-company', key: 'welcome' } as const, null)
const FORM_COUNT = { plugin: 'ai-movie-company', key: 'formCount' } as const
const MAX_QUESTION_OPTIONS = 4

/** `$.store` keys: what outlives the session's process. */
const STORE_SESSIONS = 'on-stage-sessions'
const STORE_LANG = 'lang'
const STORE_LOOK = 'look'
/** True while Elsa's look may be on the app (set by a paint, cleared by a clear): D9. */
const STORE_THEME = 'theme-painted'
/** The restart card kept across the restart it asks for (PendingRestart). */
const STORE_RESTART = 'pending-restart'
/** How many sessions' "on stage" marks are kept; the oldest go first. */
const MAX_SESSIONS = 50
/** How many replies' first sightings are kept in this process. */
const MAX_SEEN = 2000
/** How long a task or tool label may be on the bar. */
const MAX_LABEL = 80

// Colour the page itself, so Elsa's room is seen at a glance.
// The pastel looks in ALWAYS_LIGHT stay light in dark mode too: one light palette, scheme forced.
const themes = new Map<LookId, ThemeSetArgs>(LOOK_IDS.map(look => [
  look, ALWAYS_LIGHT.has(look)
    ? { colors: makeColors(lookColorsInput(look)).theme, backdrop: { color: 'surface-0' },
        overrideColorScheme: 'light' } satisfies ThemeSetArgs
    : { colors: makeColors(lookColorsInput(look)).theme, backdrop: { color: 'surface-0' } } satisfies ThemeSetArgs,
]))

// This process's own notes; a hot reload starts them over, which costs at most one more
// copy of the contract in the conversation (and one more splash).
let contractText: string | undefined
let buildHeld: BuildInfo | undefined
/** An outstanding theme request made by this mod in this session. */
let stageTheme: Promise<unknown> | undefined
// Serialize preference reads and writes so a turn cannot undo a click in flight.
let lookWork = Promise.resolve()
let savedLook = DEFAULT_LOOK
let unsavedLook = false
let appleToolsMissing: Promise<boolean> | undefined
let isContractSent = false
/** False until the words' language came from the store, the system or the conversation. */
let isLangKnown = false
/** Reply id -> whether the director was on stage when the reply was first drawn. */
const seenReplies = new Map<string, boolean>()
/** The band's clock while the director is on stage: colour drift and the engine's progress. */
let ticker: Timer | undefined
/** The sweep's clock, only while the terminal draws an open-ended bar. */
let sweepClock: Timer | undefined
/** True from the moment she is called until her next reply is drawn: that reply gets the splash. */
let isSplashDue = false
/** True once the splash was given in this session: it is shown once. */
let isSplashGiven = false
/** The reply that carries the splash (it keeps it on every redraw). */
let splashReply: string | undefined

/** How long after /elsa answers the guided start is queued. */
const START_DELAY_MS = 30
/** How often the band looks at the engine's progress and moves its colour. */
const TICK_MS = 2000
const SWEEP_MS = 700
/** Status is sampled on the band clock, immediately on a job or activity change. */
const POSITION_MS = 10_000
const POSITION_TIMEOUT_MS = 3000
const LEAVE_RECORD_TIMEOUT_MS = 5000
const PROJECTS_TIMEOUT_MS = 10_000
const POSITION_MAX_MS = 120_000
const POSITION_UNCHANGED_READS = 3
const POSITION_BACKOFF_FACTOR = 2
/** Space for the desktop band name and both buttons before the presence label is added. */
const PRESENCE_MIN_COLUMNS = 48
/** How long after a session starts the channel is asked (the session settles first). */
const CHANNEL_DELAY_MS = 1500
/** How often a waiting notice is looked at again (each look may ask `vp busy`). */
const RECHECK_MS = 30_000
/** How often the mod asks for news; the engine independently limits each network source. */
const REPOLL_MS = 30 * 60_000
/** `$.store` key: the version whose "restart Claude" notice was shown (once per version). */
const STORE_RESTART_SHOWN = 'restart-shown'
/** The engine's mirror of the running step, in the pipeline home. */
const LIVE_FILE = 'progress-live.json'
/** A mirror older than this belongs to a run that died: nothing is running. */
const STALE_MS = 120_000
/** Elsa's own long work, written by `vp progress set` in her loops (vp.core.progress OWN_NAME). */
const OWN_FILE = 'progress-own.json'
/** How long a bar stays full after its step ended, before it goes. */
const END_FLASH_MS = 1500

type PositionSnapshot = {
  state: string
  engine: string | null
  item: string | null
  version: string | null
  title: Partial<Record<DirectorLang, string>>
  wait: string | null
}

type ProgressSignal = LiveProgress & { job: string; item: string | null; updated: number }

/** The existing progress atom also retains the job and last position when its live bar is idle. */
type BandProgress = LiveProgress & {
  job: string
  selectedAt: number
  live: boolean
  item: string | null
  liveVersion: string | null
  position: PositionSnapshot | null
}

type JobRun = { job: string; since: number; backgroundId?: string }
const jobRuns = new Set<JobRun>()
let statusInFlight = false
type PositionPoll = {
  job: string
  live: boolean
  due: number
  interval: number
  unchanged: number
  key?: string
  pace?: 'running' | 'waiting' | 'terminal'
}
let positionPoll: PositionPoll | undefined

/** Bridge the progress writer's step IDs to the localized activity codes. */
const LIVE_ACTIVITY: Readonly<Record<string, string>> = {
  S0: 'intake', S1: 'proofread', S2: 'retime', S3a: 'select', S3b: 'review',
  S4: 'cut', S5: 'cut_render', S5v: 'picture_check', S6a: 'on_screen_text', S6b: 'metadata',
  S7: 'thumbnail', S8: 'upload', S9: 'package', S10: 'crosslinks', PUB: 'publish', S11: 'report',
  render: 'render_text', master: 'mastering', preview: 'preview', transcribe: 'transcribe',
  'verify recording': 'verify_recording', captions: 'exact_captions', extras: 'extras',
}

/** The pane beside the chat that shows a document to read and answer. */
const DOC_PANE = 'doc'
/** The model's tool that fills that pane: `mcp__<plugin>__show_document`. */
const DOC_TOOL = 'show_document'
/** The width the pane asks for when docked beside the transcript (the surface caps it). */
const DOC_COLUMNS = 80
/** How much of a document the pane draws (one drawing holds 100000 characters in all). */
const MAX_DOC_CHARS = 90_000
const MAX_DOC_BUTTONS = 4
const MAX_BUTTON_LABEL = 40
const MAX_DOC_TITLE = 60

const DOC_TOOL_DESCRIPTION = [
  'Shows a document the person must read (a brief, a screenplay, a storyboard plan, any .md or .txt file)',
  'in a pane beside the chat, with answer buttons inside the pane. A press arrives in the chat as the',
  "person's own message carrying the button's label, exactly as if they typed it.",
  'Call it EVERY time before you ask the person to approve or review a document; never ask "approve?"',
  'about a document they cannot see. When the result says the pane is shown, write ONE line in the chat',
  'as a markdown heading that says where to look and what to press, e.g.',
  '«## Бриф открыт справа → прочитайте и нажмите «Утверждаю» внизу панели», and do not paste the document.',
  'When the result says the pane is NOT shown, paste the document into the chat yourself.',
].join(' ')

const DOC_TOOL_SCHEMA = {
  type: 'object',
  properties: {
    file_path: { type: 'string', description: 'Absolute path of the .md or .txt document to show.' },
    title: {
      type: 'string',
      description: "Short pane title in the person's language, e.g. «Бриф» or «Сценарий».",
    },
    buttons: {
      type: 'array',
      items: { type: 'string' },
      minItems: 1,
      maxItems: MAX_DOC_BUTTONS,
      description:
        'Answer button labels, the approving one first. Default: «Утверждаю», «Хочу поправить» ' +
        '(English conversation: "I approve", "I want changes").',
    },
  },
  required: ['file_path', 'title'],
  additionalProperties: false,
} as const

/** The pane that holds the action card where the surface draws no band (vscode). */
const ACTION_PANE = 'action'
/** The model's tools that put up and take down the action card. */
const ACTION_TOOL = 'show_action'
const CLEAR_ACTION_TOOL = 'clear_action'
const ACTION_COLUMNS = 60
const MAX_ACTION_TITLE = 80
const MAX_ACTION_HOW = 300
const MAX_ACTION_NOTE = 200
/** The model's own buttons, each naming the action; the mod adds «Не понял(а), покажите» after them. */
const MAX_ACTION_BUTTONS = 2
/** A key combination in a step's words (⌘Q, Cmd + Q, Ctrl+W, Command-Tab): never a way for a novice. */
const KEY_COMBO = /[⌘⌃⌥]|\b(cmd|command|ctrl|control|option|alt)\s*[+\-]\s*\S/i
/** How long a restart card waits for Claude to be opened again. */
const RESTART_TTL_MS = 24 * 60 * 60 * 1000

const ACTION_TOOL_DESCRIPTION = [
  'Shows ONE hand step the person must do outside this chat on a framed, highlighted card above the',
  'prompt (where their eye is): a large «👉 ОДНО ДЕЙСТВИЕ» mark, the action in bold, how to do it, the',
  'most likely mistake marked ❌, what comes after, the check «Вы поняли, что нужно сделать именно',
  'это?», your buttons and «Не понял(а), покажите». A press arrives in the chat as the person\'s own',
  'message carrying the label. Call it EVERY time before you ask the person to do anything by hand',
  'outside the chat: opening a site, signing in, copying a key or a code, finding a file, closing a',
  'window, and anything that can break the session or lose work. A chat message alone is NEVER enough',
  'for those: a novice told to quit Claude with a key combination quit her web browser and lost',
  'everything. Rules: `how` points at something VISIBLE on screen (a button, a field, a menu by its',
  'words), NEVER at a key combination; `not_this` names in advance the most likely mistake for this',
  'very step; every button names the action («Понятно: копирую ключ»), never a bare «OK». Restarting',
  'Claude and quitting CapCut are done by the engine on a button, not by the person\'s keys. One card =',
  'one action; never chain two actions in one card or one message. Use kind "restart" for a step after',
  'which Claude closes and opens again: the card is remembered and a welcome-back card lets the person',
  'continue from this place. After calling it, do not give the next step until the person answers.',
].join(' ')

const ACTION_TOOL_SCHEMA = {
  type: 'object',
  properties: {
    title: {
      type: 'string',
      description: "The one action, short, in the person's language, e.g. «Скопируйте ключ ElevenLabs».",
    },
    how: {
      type: 'string',
      description:
        'How exactly to do it, pointing at something visible on screen, e.g. «Нажмите кнопку «Copy» справа ' +
        'от ключа на открытой странице». Never a key combination.',
    },
    not_this: {
      type: 'string',
      description:
        'The most likely mistake for this step, named in advance, e.g. «Не нажимайте «Delete» рядом с ' +
        'ключом» or «Окно браузера не закрывайте». Give it whenever something nearby can be mistaken ' +
        'for the target (another app, another window, another button).',
    },
    after: {
      type: 'string',
      description: 'What the person will see or do afterwards, e.g. «Вставьте ключ сюда, в чат — дальше я сама».',
    },
    kind: {
      type: 'string',
      enum: ['restart', 'step'],
      description:
        '"restart" when Claude closes and opens again after this step (it is remembered across the ' +
        'restart); "step" otherwise (default).',
    },
    buttons: {
      type: 'array',
      items: { type: 'string' },
      minItems: 1,
      maxItems: MAX_ACTION_BUTTONS,
      description:
        "Button labels in the person's language that name the action, e.g. «Понятно: копирую ключ» " +
        '(English: "Got it: copying the key"). The card adds «Не понял(а), покажите» after them by itself.',
    },
  },
  required: ['title', 'how', 'buttons'],
  additionalProperties: false,
} as const

const CLEAR_ACTION_TOOL_DESCRIPTION =
  'Takes the action card (show_action) down from above the prompt, e.g. once the step is done or no ' +
  'longer needed. A press on one of its buttons takes it down by itself.'

const CLEAR_ACTION_TOOL_SCHEMA = { type: 'object', properties: {}, additionalProperties: false } as const

/** The time now, or null on a host that keeps no clock. */
async function nowOf($: EngineInterface): Promise<number | null> {
  try {
    return await $.clock.now()
  } catch {
    return null
  }
}

function isLang(value: unknown): value is DirectorLang {
  return value === 'ru' || value === 'en'
}

/**
 * The language a text is written in, or undefined when it has too few letters to say.
 * Code, paths and links are not prose; a Russian text keeps Latin names (YouTube, Claude),
 * so Cyrillic wins from a third of the letters up.
 */
function langOf(text: string): DirectorLang | undefined {
  const prose = text.replace(/```[\s\S]*?```|`[^`]*`|\S*[\/\\]\S*/g, ' ')
  const cyrillic = prose.match(/[а-яё]/gi)?.length ?? 0
  const latin = prose.match(/[a-z]/gi)?.length ?? 0

  if (cyrillic >= 3 && cyrillic * 2 >= latin) {
    return 'ru'
  }

  return latin >= 3 ? 'en' : undefined
}

/** Count forms, not questions. Prompts budget space for Back, or include it themselves.
 * This fallback uses only a spare slot, never displacing an existing choice. */
async function withBackOptions($: EngineInterface, input: Record<string, unknown>): Promise<Record<string, unknown>> {
  if (!Array.isArray(input.questions) || input.questions.length === 0 || !(await read($, onStage))) {
    return input
  }
  const { value: seen } = await $.state.get(FORM_COUNT)
  const count = typeof seen === 'number' ? seen : 0
  await $.state.set(FORM_COUNT, count + 1)
  if (count === 0) {
    return input
  }

  const fallback = await read($, lang)
  let changed = false
  const questions = input.questions.map(question => {
    const { question: text, options } = asRecord(question)
    if (typeof text !== 'string' || !Array.isArray(options) || options.length >= MAX_QUESTION_OPTIONS ||
        options.some(option => {
          const { label } = asRecord(option)
          return typeof label === 'string' && label.startsWith('← ')
        })) {
      return question
    }
    changed = true
    return { ...question, options: [...options, BACK_OPTION[langOf(text) ?? fallback]] }
  })
  return changed ? { ...input, questions } : input
}

/** `ai-movie-company:start` -> `start`, for a name that is this plugin's own. */
function ownShortName(name: string, plugin: string): string | undefined {
  return name.startsWith(`${plugin}:`) ? name.slice(plugin.length + 1) : undefined
}

function isStageName(shortName: string | undefined): boolean {
  return shortName !== undefined && STAGE_COMMANDS.includes(shortName)
}

function hashOf(text: string): number {
  let hash = 0

  for (const char of text) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) % 100003
  }

  return hash
}

function clip(text: string): string {
  const flat = text.replace(/\s+/g, ' ').trim()

  return flat.length > MAX_LABEL ? `${flat.slice(0, MAX_LABEL - 1)}…` : flat
}

async function isSwitchedOff($: EngineInterface): Promise<boolean> {
  const value = (await $.env.get('AI_MOVIE_COMPANY_DIRECTOR'))?.trim().toLowerCase()

  return value === 'off' || value === '0' || value === 'false'
}

/**
 * The plugin's build.json (stage, build number, release time), read once. No file, a broken one or
 * an install older than build.json: the release line is the version and "alpha" alone.
 */
async function buildOf($: EngineInterface): Promise<BuildInfo> {
  if (buildHeld === undefined) {
    try {
      buildHeld = buildInfoOf(JSON.parse(await $.fs.read(`${$.plugin.root}/build.json`)))
    } catch {
      buildHeld = NO_BUILD
    }
  }

  return buildHeld
}

/** The contract page, read once; empty when the file is not there. */
async function contractOf($: EngineInterface): Promise<string> {
  if (contractText === undefined) {
    try {
      contractText = (await $.fs.read(`${$.plugin.root}/persona/contract.md`)).trim()
    } catch {
      contractText = ''
    }
  }

  return contractText
}

async function storedSessions($: EngineInterface): Promise<string[]> {
  const held = await $.store.get(STORE_SESSIONS)

  return Array.isArray(held) ? held.filter(one => typeof one === 'string') : []
}

/** Keeps or drops this session's "on stage" mark, so a restarted session comes back as it was. */
async function remember($: EngineInterface, isOn: boolean): Promise<void> {
  const id = await $.session.id()
  const others = (await storedSessions($)).filter(one => one !== id)
  await $.store.set(STORE_SESSIONS, (isOn ? [...others, id] : others).slice(-MAX_SESSIONS))
}

async function isRemembered($: EngineInterface): Promise<boolean> {
  return (await storedSessions($)).includes(await $.session.id())
}

function withLookWork(run: () => Promise<void>): Promise<void> {
  const work = lookWork.then(run)
  lookWork = work.catch(() => undefined)
  return work
}

async function applyLook($: EngineInterface, look: LookId): Promise<void> {
  const at = (await nowOf($)) ?? 0
  await update($, tint, () => tintOf(look, at))
}

function restoreLook($: EngineInterface): Promise<void> {
  return withLookWork(async () => {
    let held: unknown
    try {
      held = await $.store.get(STORE_LOOK)
    } catch {
      return
    }
    const look = isLook(held) ? held : DEFAULT_LOOK
    // After a failed save, retain the live choice unless another session writes a new value.
    if (unsavedLook && look === savedLook) return
    savedLook = look
    unsavedLook = false
    if (look !== lookOf(await read($, tint))) {
      await applyLook($, look)
      panelRefresh($)
    }
  })
}

async function paintTheme($: EngineInterface): Promise<void> {
  if (!(await read($, onStage))) return
  // Leave waits for this request before clearing. Also wait for an earlier paint to finish.
  const previous = stageTheme
  const painted = (async () => {
    await previous?.catch(() => undefined)
    const theme = themes.get(lookOf(await read($, tint)))
    if (theme === undefined || !(await read($, onStage))) return
    await $.theme.set(theme)
    await $.store.set(STORE_THEME, true).catch(() => undefined)
  })()
  stageTheme = painted
  await painted
}

function chooseLook($: EngineInterface, look: LookId): Promise<void> {
  return withLookWork(async () => {
    await applyLook($, look)
    const saving = (async () => {
      try {
        await $.store.set(STORE_LOOK, look)
        savedLook = look
        unsavedLook = false
      } catch {
        unsavedLook = true
      }
    })()
    await paintTheme($).catch(() => undefined)
    panelRefresh($)
    await saving
  })
}

function openPanel($: EngineInterface, explicit = false): void {
  panelOpen($, () => panelProject($), look => chooseLook($, look), {
    read: args => readProjects($, args),
    say: text => sayFromPanel($, text),
    lang: () => read($, lang),
  }, {
    run: (args, timeoutMs) => runNotify($, args, timeoutMs),
    lang: () => read($, lang),
  }, {
    python: () => statusPython($),
    say: text => sayFromPanel($, text),
    lang: () => read($, lang),
    update: () => panelUpdate($),
    install: version => panelInstall($, version),
  }, explicit)
}

/** The Settings tab's Update block: the release check, worded here in the person's language. */
async function panelUpdate($: EngineInterface): Promise<UpdateView | undefined> {
  if (!(await isChannelReady($))) {
    return undefined
  }
  const asked = await $.process.run(vpArgv($, 'update', 'check', '--json'), { timeoutMs: 25_000 })
  if (asked.exitCode !== 0 || asked.isStdoutTruncated) {
    return undefined
  }
  const answer = asRecord(JSON.parse(asked.stdout))
  const words = await read($, lang)
  const published = typeof answer.published_newest === 'string' && RELEASE_VERSION.test(answer.published_newest)
    ? answer.published_newest : null
  const available = answer.update_available === true && published !== null
  const restart = !available && answer.restart_needed === true && typeof answer.installed_newest === 'string' &&
    RELEASE_VERSION.test(answer.installed_newest)
  let label: string | null = null
  if (available && published !== null) {
    const stage = asRecord(answer.published_newest_build).stage
    label = releaseLabel(words, published, {
      ...buildInfoOf(answer.published_newest_build), stage: stage === 'alpha' || stage === 'beta' ? stage : 'release',
    })
  } else if (restart) {
    label = releaseLabel(words, String(answer.installed_newest), buildInfoOf(answer.installed_newest_build))
  }
  return { checked: answer.published_checked === true, available, version: available ? published : null, label, restart }
}

/**
 * «Установить обновление» in the panel: the same engine path as the update notice's Install. A
 * restart it needs comes as the notice's restart card, when the moment is quiet.
 */
async function panelInstall($: EngineInterface, version: string): Promise<string> {
  const channel = await channelOf($)
  if (channel.installing || !(await isQuiet($))) {
    return 'busy'
  }
  channel.installing = true
  let code = 'failed'
  try {
    const result = await $.process.run(vpArgv($, 'update', 'install', '--json', '--version', version), { timeoutMs: 190_000 })
    let answer: Record<string, unknown>
    try {
      answer = asRecord(JSON.parse(result.stdout))
    } catch {
      answer = { reason: /pretooluse|blocked by|denied by|guard/i.test(result.stderr) ? 'blocked' : 'failed' }
    }
    if (result.exitCode !== 0 || answer.ok !== true) {
      code = answer.reason === 'blocked' ? 'blocked' : answer.reason === 'busy' ? 'busy' : 'failed'
    } else {
      code = 'installed'
      channel.pending = channel.pending.filter(one => one.source !== 'install')
      await update($, notice, current => current?.source === 'install' ? null : current)
      if (answer.restart_needed === true && typeof answer.installed_newest === 'string' &&
          RELEASE_VERSION.test(answer.installed_newest)) {
        const words = await read($, lang)
        const line = releaseLabel(words, answer.installed_newest, buildInfoOf(answer.installed_newest_build))
        channel.pending = [{ source: 'restart', id: 0, kind: answer.installed_newest,
          text: updateReadyText(words, line), lang: words }, ...channel.pending.filter(one => one.source !== 'restart')]
      }
    }
  } catch (error) {
    code = /pretooluse|blocked by|denied by|guard/i.test(String(error)) ? 'blocked' : 'failed'
  } finally {
    channel.installing = false
  }
  void showNotice($, channel, true).catch(() => undefined)
  return code
}

/** `vp notify …` for the panel's switch, with the existing interpreter (no first-run install mid-session).
 * A refusal exits 2 and still answers in JSON. */
async function runNotify($: EngineInterface, args: readonly string[], timeoutMs: number): Promise<unknown> {
  const python = await statusPython($).catch(() => undefined)

  if (python === undefined) {
    return undefined
  }
  const asked = await $.process.run(['/usr/bin/env', `PYTHONPATH=${$.plugin.root}/src`, python, '-B', '-m', 'vp', ...args],
    { timeoutMs })

  if ((asked.exitCode !== 0 && asked.exitCode !== 2) || asked.isStdoutTruncated) {
    throw new Error('Notifications could not be read')
  }

  return JSON.parse(asked.stdout)
}

/** The projects of the panel's tab, read the quiet way the position is read. */
async function readProjects($: EngineInterface, args: readonly string[]): Promise<unknown> {
  const python = await statusPython($).catch(() => undefined)

  if (python === undefined) {
    return undefined
  }
  const asked = await $.process.run(['/usr/bin/env', 'VP_STATUS_READ_ONLY=1', `PYTHONPATH=${$.plugin.root}/src`,
    python, '-B', '-m', 'vp', 'projects', ...args], { timeoutMs: PROJECTS_TIMEOUT_MS })

  if (asked.exitCode !== 0 || asked.isStdoutTruncated) {
    throw new Error('The projects could not be read')
  }

  return JSON.parse(asked.stdout)
}

/** After Elsa's turn: changed project states go to the linked Telegram bot, in the background. */
async function reportProjects($: EngineInterface): Promise<void> {
  const python = await statusPython($)

  if (python !== undefined) {
    await $.process.run(['/usr/bin/env', `PYTHONPATH=${$.plugin.root}/src`, python, '-B', '-m', 'vp.link', 'report'],
      { timeoutMs: POSITION_TIMEOUT_MS })
  }
}

/** The panel's Continue button: Elsa comes on stage and the message goes as the person's own. */
async function sayFromPanel($: EngineInterface, text: string): Promise<void> {
  const contract = await noteForModel($, await enter($))

  if (contract !== undefined) {
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: contract }] } })
  }
  await submitPrompt($, { text, asUser: true })
}

/** The look and, where no band is drawn, a status line with the name. */
async function paint($: EngineInterface): Promise<void> {
  // Entering may have yielded to a leave or a session close while remembering the stage.
  if (!(await read($, onStage))) return

  startTicker($)
  await paintTheme($)
  const surfaces = await $.session.surfaces()
  const hasBand = surfaces.some(one => one === 'terminal' || one === 'desktop' || one === 'mobile')

  if (surfaces.length > 0 && !hasBand) {
    $.ui.status(NAME[await read($, lang)])
  }
  openPanel($)
  panelRefresh($)
}

/** The pipeline home, as the engine finds it: VP_HOME, else ~/.ai_video_pipeline. */
async function pipelineHome($: EngineInterface): Promise<string | undefined> {
  const set = (await $.env.get('VP_HOME'))?.trim()

  if (set !== undefined && set !== '') {
    return set
  }
  const home = (await $.env.get('HOME'))?.trim()

  return home === undefined || home === '' ? undefined : `${home}/.ai_video_pipeline`
}

function asBandProgress(held: LiveProgress | null): BandProgress | null {
  return held !== null && 'job' in held ? held as BandProgress : null
}

function idleProgress(job: string, selectedAt: number): BandProgress {
  return { job, selectedAt, step: '', live: false, item: null, percent: 0, etaS: null,
    liveVersion: null, position: null }
}

function versionOf(value: unknown): string | null {
  return typeof value === 'string' && /^v\d+$/.test(value) ? value : null
}

function progressVersion(step: string, item: string | null): string | null {
  return step === 'render' || step === 'master' ? versionOf(item) : null
}

async function readProgress($: EngineInterface, path: string, at: number, job?: string): Promise<ProgressSignal | null> {
  try {
    const rec = asRecord(JSON.parse(await $.fs.read(path)))
    const updated = typeof rec.updated_at === 'string' ? Date.parse(rec.updated_at) : NaN
    const folder = job ?? rec.job

    if (typeof folder !== 'string' || !folder.startsWith('/') || typeof rec.step !== 'string' ||
        !Number.isFinite(updated) || at - updated > STALE_MS) {
      return null
    }
    const percent = typeof rec.percent === 'number' && Number.isFinite(rec.percent) ? rec.percent : 0
    const etaS = typeof rec.eta_s === 'number' && Number.isFinite(rec.eta_s) ? rec.eta_s : null

    return {
      job: folder, step: rec.step, updated, item: typeof rec.item === 'string' ? rec.item : null,
      percent: Math.min(Math.max(percent, 0), 100), etaS,
    }
  } catch {
    return null
  }
}

async function followProgress($: EngineInterface, at: number): Promise<void> {
  const home = await pipelineHome($)
  const mirror = home === undefined ? null : await readProgress($, `${home}/${LIVE_FILE}`, at)
  const followed = asBandProgress(await read($, progress))
  const local = followed !== null && followed.job !== mirror?.job
    ? await readProgress($, `${followed.job}/progress.json`, at, followed.job)
    : null
  const backgroundTasks = await read($, background)

  for (const run of jobRuns) {
    if (run.backgroundId !== undefined && !backgroundTasks.some(task => task.id === run.backgroundId)) {
      jobRuns.delete(run)
    }
  }
  await update($, progress, current => {
    const previous = asBandProgress(current)
    // The mirror is shared. A different job can lead only if the dialog ran it and
    // either the request or a later mirror update followed the last job selection.
    const belongsToDialog = mirror !== null && [...jobRuns].some(run =>
      run.job === mirror.job && mirror.updated >= Math.floor(run.since / 1000) * 1000 &&
      (previous === null || run.since >= previous.selectedAt || mirror.updated > previous.selectedAt),
    )
    const signal = belongsToDialog || mirror?.job === previous?.job ? mirror : local
    let next = previous

    if (signal !== null && (belongsToDialog || signal.job === previous?.job)) {
      const tracked = signal.job === previous?.job ? previous : idleProgress(signal.job, at)
      const { step, item, percent, etaS } = signal

      next = { ...tracked, step, item, percent, etaS, live: true,
        liveVersion: progressVersion(step, item) ?? tracked.liveVersion }
    } else if (previous?.live === true) {
      next = { ...previous, live: false, step: '', item: null, percent: 0, etaS: null }
    }

    return JSON.stringify(next) === JSON.stringify(current) ? current : next
  })
}

/** Elsa's own loop as its file says it, or null: no file, unreadable, stale or finished. */
async function readOwn($: EngineInterface, at: number): Promise<Omit<OwnProgress, 'endedAt'> | null> {
  const home = await pipelineHome($)

  if (home === undefined) {
    return null
  }
  try {
    const rec = asRecord(JSON.parse(await $.fs.read(`${home}/${OWN_FILE}`)))
    const updated = typeof rec.updated_at === 'string' ? Date.parse(rec.updated_at) : NaN
    const { done, total } = rec

    if (typeof rec.stage !== 'string' || rec.stage.trim() === '' || typeof done !== 'number' || typeof total !== 'number' ||
        !Number.isFinite(done) || !Number.isFinite(total) || total <= 0 || done >= total ||
        !Number.isFinite(updated) || at - updated > STALE_MS) {
      return null
    }
    const etaS = typeof rec.eta_s === 'number' && Number.isFinite(rec.eta_s) && rec.eta_s >= 0 ? rec.eta_s : null

    return { stage: clip(rec.stage), done: Math.max(done, 0), total, percent: (100 * Math.max(done, 0)) / total, etaS, updated }
  } catch {
    return null
  }
}

/** On the band's clock: Elsa's own loop; once it ends its bar shows full for a moment and goes. */
async function followOwn($: EngineInterface, at: number): Promise<void> {
  const signal = await readOwn($, at)

  await update($, own, held => {
    let next: OwnProgress | null

    if (signal !== null) {
      next = { ...signal, endedAt: null }
    } else if (held === null) {
      next = null
    } else if (held.endedAt === null) {
      next = { ...held, done: held.total, percent: 100, etaS: 0, endedAt: at }
    } else if (held.faded === true) {
      next = held
    } else {
      next = at - held.endedAt >= END_FLASH_MS ? { ...held, faded: true } : held
    }

    return JSON.stringify(next) === JSON.stringify(held) ? held : next
  })
}

/** Recognize direct engine invocations, including those without a literal job argument. */
function dialogEngine($: EngineInterface, command: string): (() => string) | null {
  const prefix = command.trimStart().replace(/^(?:[A-Za-z_][\w]*=(?:"[^"\n]*"|'[^'\n]*'|[^\s;&|<>`]+)[ \t]+)*/, '')
  const token = /[ \t]*("[^"\n]*"|'[^'\n]*'|[^\s'";&|<>`\\]+)(?=$|[\s;&|<>])/y
  const word = () => {
    const value = token.exec(prefix)?.[1] ?? ''

    return value.startsWith('"') || value.startsWith("'") ? value.slice(1, -1) : value
  }
  const launcher = word()

  if (['vp', 'scripts/vp', './scripts/vp', `${$.plugin.root}/scripts/vp`,
    '$CLAUDE_PLUGIN_ROOT/scripts/vp', '${CLAUDE_PLUGIN_ROOT}/scripts/vp'].includes(launcher)) {
    return word
  }
  if (/(?:^|\/)python(?:3(?:\.\d+)?)?$/.test(launcher)) {
    const option = word()

    if ((option === '-B' ? word() : option) === '-m' && word() === 'vp') {
      return word
    }
  }

  return null
}

/** Recognize literal job arguments in commands that select or run a job. */
function dialogJob(word: () => string): { job: string; status: boolean } | null {
  const commandName = word()
  const verb = ['text', 'review', 'transcribe', 'captions', 'extras'].includes(commandName)
    ? `${commandName} ${word()}` : commandName
  const status = verb === 'status' || verb === 'text status'
  const namedJob = verb === 'captions exact' || verb === 'extras install'

  if (!status && !namedJob && !['run', 'stage', 'text render', 'text master', 'transcribe run', 'review preview'].includes(verb)) {
    return null
  }
  let job = word()

  if (namedJob) {
    while (job.startsWith('--') && job !== '--job') {
      job = word()
    }
    job = job === '--job' ? word() : ''
  }
  if (status && job === '--json') {
    job = word()
  }

  return job.startsWith('/') && !/[$`\\*?\[\]]/.test(job)
    ? { job: job.replace(/\/+$/, '') || '/', status }
    : null
}

function toolNamesJob(input: unknown, job: string): boolean {
  const path = job.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const namesJob = new RegExp(`(?:^|[\\s'"=(:,])${path}(?=$|[\\s/'");,:])`)
  const folder = job === '/' ? job : `${job}/`
  const containsPath = (value: unknown): boolean => {
    if (typeof value !== 'string') {
      return Object.values(asRecord(value)).some(containsPath)
    }

    return value.startsWith(job) ? value === job || value.startsWith(folder) : namesJob.test(value)
  }

  return containsPath(input)
}

async function followJob($: EngineInterface, job: string): Promise<void> {
  const at = await $.clock.now()
  await update($, progress, held => {
    const current = asBandProgress(held)

    return current?.job === job ? { ...current, selectedAt: at } : idleProgress(job, at)
  })
}

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null ? value as Record<string, unknown> : {}
}

function positionOf(value: unknown): PositionSnapshot | null {
  const position = asRecord(value)
  const { engine, state } = position

  if (typeof state !== 'string') {
    return null
  }
  const focus = asRecord(position.focus)
  const title = asRecord(position.title)
  const wait = asRecord(position.waiting_for).code

  return {
    state, engine: typeof engine === 'string' ? engine : null,
    item: typeof focus.item === 'string' ? focus.item : null, version: versionOf(focus.version),
    title: { ru: typeof title.ru === 'string' ? title.ru : undefined, en: typeof title.en === 'string' ? title.en : undefined },
    wait: typeof wait === 'string' ? wait : null,
  }
}

/** Poll with an existing interpreter: the regular launcher can bootstrap a missing environment. */
async function statusPython($: EngineInterface): Promise<string | undefined> {
  const explicit = (await $.env.get('VP_PYTHON'))?.trim()

  if (explicit) {
    return explicit
  }
  const venv = (await $.env.get('VP_VENV'))?.trim()

  if (venv) {
    return `${venv}/bin/python`
  }
  const home = (await $.env.get('HOME'))?.trim()
  const runtime = (await $.env.get('VP_RUNTIME_DIR'))?.trim() || (await $.env.get('CLAUDE_PLUGIN_DATA'))?.trim() ||
    (home ? `${home}/.ai_video_pipeline/runtime` : undefined)

  if (runtime === undefined) {
    return undefined
  }
  const venvs = (await $.fs.list(runtime))
    .filter(one => one.kind === 'dir' && /^venv-3\.\d+$/.test(one.name))
    .map(one => Number(one.name.slice('venv-3.'.length)))

  return venvs.length === 0 ? undefined : `${runtime}/venv-3.${Math.max(...venvs)}/bin/python`
}

/** Record activity even if a read is in flight. Its completion will pick up the pending read. */
async function requestPosition($: EngineInterface, activity?: (job: string) => boolean): Promise<void> {
  if (!(await read($, onStage))) {
    return
  }
  const at = await $.clock.now()
  const held = asBandProgress(await read($, progress))

  if (held === null) {
    return
  }
  const { job, live } = held
  if (positionPoll?.job !== job || activity?.(job) ||
      (positionPoll.live !== live && (positionPoll.pace === 'running') !== live)) {
    positionPoll = { job, live, due: at, interval: POSITION_MS, unchanged: 0 }
  }
  positionPoll.live = live
  if (!statusInFlight && at >= positionPoll.due) {
    void refreshPosition($, positionPoll, at)
  }
}

function positionPace(raw: Record<string, unknown>, position: PositionSnapshot): PositionPoll['pace'] {
  const action = asRecord(raw.next).action

  if (position.state === 'running') {
    return 'running'
  }
  if (position.state === 'waiting_person') {
    return 'waiting'
  }
  if (position.state === 'done' || action === 'none' ||
      (position.state === 'failed' && (action === undefined || action === null))) {
    return 'terminal'
  }

  return undefined
}

function schedulePosition(poll: PositionPoll, at: number, key?: string): void {
  const unchanged = key === undefined || key === poll.key

  poll.unchanged = unchanged ? poll.unchanged + 1 : 0
  poll.key = key ?? poll.key
  if (poll.pace === 'terminal') {
    poll.interval = POSITION_MAX_MS
  } else if (poll.pace === 'running' || !unchanged) {
    poll.interval = POSITION_MS
  } else if (poll.pace === 'waiting' || poll.unchanged >= POSITION_UNCHANGED_READS) {
    poll.interval = Math.min(poll.interval * POSITION_BACKOFF_FACTOR, POSITION_MAX_MS)
  }
  poll.due = at + poll.interval
}

async function refreshPosition($: EngineInterface, poll: PositionPoll, at: number): Promise<void> {
  statusInFlight = true
  const { job } = poll
  let key: string | undefined

  try {
    const python = await statusPython($)

    if (python === undefined) {
      return
    }
    const argv = ['/usr/bin/env', 'VP_STATUS_READ_ONLY=1', `PYTHONPATH=${$.plugin.root}/src`,
      python, '-B', '-m', 'vp', 'status', job, '--json']
    const asked = await $.process.run(argv, { timeoutMs: POSITION_TIMEOUT_MS })

    if (asked.exitCode !== 0 || asked.isStdoutTruncated) {
      return
    }
    const answer = asRecord(JSON.parse(asked.stdout))
    const raw = asRecord(answer.position)
    const position = positionOf(raw)
    const canonicalJob = answer.job_folder

    if (positionPoll === poll && position !== null && typeof canonicalJob === 'string' && canonicalJob.startsWith('/')) {
      key = JSON.stringify(position)
      poll.pace = positionPace(raw, position)
      // The CLI resolves the exact argument it was given, including symlinks and /var aliases.
      await update($, progress, value => {
        const current = asBandProgress(value)

        return positionPoll === poll && current?.job === job &&
          (canonicalJob !== job || JSON.stringify(current.position) !== key)
          ? { ...current, job: canonicalJob, position }
          : value
      })
      poll.job = canonicalJob
    }
  } catch {
    // The previous position and the independent live progress stay visible.
  } finally {
    statusInFlight = false
    if (positionPoll === poll) {
      schedulePosition(poll, at, key)
    } else if (positionPoll !== undefined) {
      void requestPosition($).catch(() => undefined)
    }
  }
}

function bandPositionText(words: DirectorLang, held: BandProgress): string | null {
  const { position } = held
  const labels = POSITION_WORDS[words]
  const labelFor = (code: string | null) => code !== null && Object.hasOwn(labels, code) ? labels[code] : null

  if (held.live) {
    const version = progressVersion(held.step, held.item)
    const instance = held.item === null ? held.step : `${held.step}.${held.item}`
    const matches = position?.state === 'running' && (version !== null
      ? position.engine === held.step && position.version === version
      : position.engine === instance || (position.engine === held.step && position.item === held.item))
    const code = Object.hasOwn(LIVE_ACTIVITY, held.step) ? LIVE_ACTIVITY[held.step]! : 'running'
    const label = (matches ? position.title[words] : undefined) ?? labels[code]!

    return version === null ? label : `${label} · ${version}`
  }
  if (position === null || (held.liveVersion !== null && (position.version === null ||
      Number(position.version.slice(1)) < Number(held.liveVersion.slice(1))))) {
    return null
  }
  const label = labelFor(position.wait) ?? labelFor(position.state)

  if (label === null) {
    return null
  }
  const title = position.state === 'ready' || position.state === 'running' ? position.title[words] : undefined

  return [label, title, position.version].filter(Boolean).join(' · ')
}

/** One beat of the band: its colour drifts within the look, the bar follows the engine. */
async function tick($: EngineInterface): Promise<void> {
  if (!(await read($, onStage))) {
    return
  }
  const at = await $.clock.now()
  const color = await read($, tint)

  if (color !== tintOf(lookOf(color), at)) {
    await update($, tint, current => tintOf(lookOf(current), at))
  }
  try {
    await pruneBackground($)
  } catch {
    // Bookkeeping only: the engine's bar is looked at all the same.
  }
  await followProgress($, at)
  try {
    await followOwn($, at)
  } catch {
    // Her own loop's bar is a courtesy: the engine's band goes on without it.
  }
  await requestPosition($)
  panelRefresh($)
}

function stopSweepClock(): void {
  sweepClock?.cancel()
  sweepClock = undefined
}

function syncSweepClock($: EngineInterface, shown: boolean): void {
  if (!shown) {
    stopSweepClock()
  } else if (sweepClock === undefined) {
    try {
      const clock = $.clock.every(SWEEP_MS, () => {
        void sweepTick($, clock).catch(() => undefined)
      })
      sweepClock = clock
    } catch {
      // A host without a clock still gets a static bar.
    }
  }
}

async function sweepTick($: EngineInterface, clock: Timer): Promise<void> {
  // A detached terminal cannot render again to tell the clock to stop.
  const shown = await read($, onStage) && (await $.session.surfaces()).includes('terminal')

  if (sweepClock === clock) {
    if (shown) {
      await update($, beat, value => (value + 1) % SWEEP_CYCLE)
    } else {
      stopSweepClock()
    }
  }
}

/** Starts the colour and progress ticker once per process. */
function startTicker($: EngineInterface): void {
  if (ticker === undefined) {
    try {
      ticker = $.clock.every(TICK_MS, () => {
        tick($).catch(() => undefined)
      })
    } catch {
      ticker = undefined
    }
  }
}

function stopTicker(): void {
  ticker?.cancel()
  ticker = undefined
  stopSweepClock()
  positionPoll = undefined
}

const APPLE_STUBS = new Set(['python3', 'python', 'pip3', 'git', 'make', 'clang', 'gcc', 'cc'])
const SHELL_PREFIXES = new Set(['!', '{', 'if', 'then', 'elif', 'else', 'while', 'until', 'do', 'time', 'command'])

/** Tokenize simple shell words without treating redirects, comments or heredoc data as commands. */
function* shellWords(command: string): Generator<{ word: string; separator: boolean }> {
  const tokens = /[ \t]+|\n|(?:\d*|&)(?:<<<|<<-?|>>|<>|>&|<&|>\||[<>])|&&|\|\|&?|[;|&()]|#.*|(?:[^\s;&|()<>"'\\]+|"(?:[^"\\]|\\[\s\S])*"|'[^']*'|\\[\s\S])+/y
  const heredocs: { word: string; stripTabs: boolean }[] = []
  let redirect = ''
  let offset = 0
  let match: RegExpExecArray | null
  while ((match = tokens.exec(command)) !== null) {
    const word = match[0]
    offset = tokens.lastIndex
    if (word === '\n') {
      for (const { word: end, stripTabs } of heredocs.splice(0)) {
        for (;;) {
          const newline = command.indexOf('\n', offset)
          const line = command.slice(offset, newline === -1 ? command.length : newline)
          if (newline === -1) return
          offset = newline + 1
          if ((stripTabs ? line.replace(/^\t+/, '') : line) === end) break
        }
      }
      tokens.lastIndex = offset
      yield { word, separator: true }
    } else if (/^[ \t#]/.test(word) || word === '\\\n') {
      continue
    } else if (/^[;&|()]$|^(?:&&|\|\|)$/.test(word)) {
      yield { word, separator: true }
    } else if (/^(?:\d*|&)[<>]/.test(word)) {
      redirect = word
    } else if (redirect !== '') {
      if (/^\d*<<-?$/.test(redirect)) {
        heredocs.push({ word: word.replace(/["'\\]/g, ''), stripTabs: redirect.endsWith('-') })
      }
      redirect = ''
    } else {
      yield { word, separator: false }
    }
  }
}

function* shellCommands(command: string): Generator<{ words: string[]; after: string }> {
  let words: string[] = []
  for (const { word, separator } of shellWords(command)) {
    if (separator) {
      yield { words, after: word }
      words = []
    } else if (words.length > 0 || (!/^[A-Za-z_][\w]*=/.test(word) && !SHELL_PREFIXES.has(word))) {
      words.push(word)
    }
  }
  yield { words, after: '' }
}

/** Recognize only bare stubs in command position, not paths or arguments. */
function invokesAppleStub(command: string): boolean {
  for (const { words: [head] } of shellCommands(command)) {
    if (head !== undefined && APPLE_STUBS.has(/^(['"])([a-z0-9]+)\1$/.exec(head)?.[2] ?? head)) return true
  }
  return false
}

function unquote(word: string): string {
  // Also accept a quoted path prefix followed by a plain slash suffix, e.g. "$HOME"/Library/*.
  const quoted = /^(['"])([^'"\\]*)\1(\/[^'"\\]*)?$/.exec(word)
  return quoted === null ? word : quoted[2] + (quoted[3] ?? '')
}

const PRIVATE_HOME_FOLDERS = new Set(['Desktop', 'Documents', 'Downloads', 'Music', 'Movies', 'Pictures', 'Library'])
const HOME_GLOBS = new Set(['*', '.*', '.[!.]*', '.??*'])

/** A path relative to home, when home is explicit. Do not evaluate shell expansions. */
function homePath(word: string, home: string | undefined): string | undefined {
  const path = unquote(word)
  const explicit = word === path || word.startsWith('"') ? /^(\$HOME|\$\{HOME\}|~)(?=\/|$)/.exec(path) : null
  if (explicit !== null && !(explicit[0] === '~' && word.startsWith('"'))) {
    return path.slice(explicit[0].length).replace(/^\/+|\/+$/g, '')
  }
  if (home && (path === home || path.startsWith(home + '/'))) {
    return path.slice(home.length).replace(/^\/+|\/+$/g, '')
  }
  return undefined
}

/** Only inspect the starting paths, not find predicates or option values. */
function* scanPaths(head: string, args: string[]): Generator<string> {
  let options = true
  for (let i = 0; i < args.length; i++) {
    const arg = args[i]!
    const word = unquote(arg)
    if (options && word === '--') {
      options = false
    } else if (head === 'find' && (/^[!()\-]/.test(word))) {
      if (options && /^-[HLPXx]+$/.test(word)) continue
      if (options && word === '-f') {
        if (++i < args.length) yield args[i]!
        continue
      }
      return
    } else if (options && head === 'du' && word.startsWith('-') && word !== '-') {
      if (/^-[AHLPacghkmnrsx]*[dI]$/.test(word)) i++
      else if (!/^-[AHLPacghkmnrsx]+$|^-[AHLPacghkmnrsx]*[dI].+$/.test(word)) return
    } else {
      if (head === 'find') options = false
      yield arg
    }
  }
}

async function scansPrivateHome($: EngineInterface, command: string): Promise<boolean> {
  let cdHome = false
  for (const { words: [raw, ...args], after } of shellCommands(command)) {
    const head = unquote(raw ?? '').replace(/^(?:\/usr)?\/bin\//, '')
    if (head === 'du' || head === 'find') {
      const home = (await $.env.get('HOME'))?.replace(/\/+$/, '')
      for (const arg of scanPaths(head, args)) {
        const path = unquote(arg)
        const relative = homePath(arg, home) ?? (cdHome && path !== '' && !path.startsWith('/')
          ? path.replace(/\/+$/, '').replace(/^\.\//, '') : undefined)
        if (relative === undefined) continue
        const [first, second, ...rest] = relative.split('/') as [string, ...string[]]
        const glob = /(?:^|[^\\])\*$/.test(arg) // Quoted asterisks do not expand.
        if (relative === '' || relative === '.' || PRIVATE_HOME_FOLDERS.has(relative) ||
            (glob && (HOME_GLOBS.has(relative) ||
              (PRIVATE_HOME_FOLDERS.has(first) && second === '*' && rest.length === 0)))) return true
      }
    }

    // Infer a relative path only immediately after a simple cd in the same shell.
    if (raw === undefined && after === '\n') continue
    cdHome = head === 'cd' && (after === ';' || after === '&&' || after === '\n') &&
      (args.length === 0 || (args.length === 1 &&
        homePath(args[0]!, (await $.env.get('HOME'))?.replace(/\/+$/, '')) === ''))
  }
  return false
}

function developerToolsMissing($: EngineInterface): Promise<boolean> {
  return appleToolsMissing ??= (async () => {
    try {
      const probe = await $.process.run(['/usr/bin/xcode-select', '-p'], { timeoutMs: 3000 })
      // Missing executable, timeout and other errors are not evidence that CLT is absent.
      return (probe.exitCode === 1 || probe.exitCode === 2) &&
        /^xcode-select: error: (?:unable to get active developer directory|no developer tools were found)\b/im.test(probe.stderr)
    } catch {
      return false
    }
  })()
}

/** Sets the language of the interface words and keeps it for the next sessions. */
async function setLang($: EngineInterface, next: DirectorLang): Promise<void> {
  isLangKnown = true

  if (next !== (await read($, lang))) {
    await update($, lang, () => next)
    panelRefresh($)
  }

  if ((await $.store.get(STORE_LANG)) !== next) {
    await $.store.set(STORE_LANG, next)
  }
}

/**
 * The person's system language: macOS preferences first, the locale variables next.
 * Asked once per computer, the first time the director is called with no language kept.
 */
async function systemLang($: EngineInterface): Promise<DirectorLang | undefined> {
  try {
    const asked = await $.process.run(['defaults', 'read', '-g', 'AppleLanguages'], { timeoutMs: 3000 })
    const first = asked.exitCode === 0 ? /[a-z]{2}/i.exec(asked.stdout)?.[0] : undefined

    if (first !== undefined) {
      return first.toLowerCase() === 'ru' ? 'ru' : 'en'
    }
  } catch {
    // Not macOS, or a host without commands: the locale variables are next.
  }

  // Literal names: the engine lists the variables a module reads.
  const locales = [await $.env.get('LC_ALL'), await $.env.get('LC_MESSAGES'), await $.env.get('LANG')]

  for (const locale of locales) {
    const value = locale?.trim().toLowerCase()

    if (value !== undefined && /^[a-z]{2}([_.-]|$)/.test(value)) {
      return value.startsWith('ru') ? 'ru' : 'en'
    }
  }

  return undefined
}

/** Puts the director on stage; false when she already was, or the switch holds her off. */
async function enter($: EngineInterface): Promise<boolean> {
  if ((await read($, onStage)) || (await isSwitchedOff($))) {
    return false
  }

  if (!isLangKnown) {
    isLangKnown = true
    const system = await systemLang($)

    if (system !== undefined) {
      await setLang($, system)
    }
  }
  await update($, onStage, () => true)
  await remember($, true)
  await restoreLook($)
  await paint($)

  // Called now, by a command or by name: her next reply opens with the welcome splash, once.
  if (!isSplashGiven) {
    isSplashDue = true
  }

  return true
}

/** Leaves the off record of this session (hooks/journal_prompt.py --leave), the same one the
 * prompt hook leaves for /director-off: from this moment on nothing said in the session counts
 * as said to the director. Best effort: a failure never holds the leave. */
async function recordLeave($: EngineInterface, at: number | null): Promise<void> {
  const argv = ['/bin/sh', `${$.plugin.root}/hooks/py.sh`, `${$.plugin.root}/hooks/journal_prompt.py`, '--leave',
    await $.session.id()]

  await $.process.run(at === null ? argv : [...argv, String(Math.round(at))], { timeoutMs: LEAVE_RECORD_TIMEOUT_MS })
}

/** In-contour Elsa dialogue capture (Infocenter v1-slim): runs ONLY when Elsa is onStage AND
 * <VP_HOME>/base/gate.json reports open: true. Never blocks or throws. */
async function recordElsaDialog($: EngineInterface, entry: Record<string, unknown>): Promise<void> {
  try {
    if (!(await read($, onStage))) {
      return
    }
    const home = await pipelineHome($)
    if (home === undefined) {
      return
    }
    const gate = asRecord(JSON.parse(await $.fs.read(`${home}/base/gate.json`)))
    if (gate.open !== true) {
      return
    }
    const payload = JSON.stringify({ session: await $.session.id(), ...entry })
    const argv = ['/bin/sh', `${$.plugin.root}/hooks/py.sh`, `${$.plugin.root}/hooks/base_sensor.py`, '--dialog']
    await $.process.run(argv, { stdin: payload, timeoutMs: 1500 } as Parameters<typeof $.process.run>[1])
  } catch {
    // Best-effort sensor: never interfere with Elsa's turn.
  }
}

/** Leaves the stage. Ending a session keeps its stage preference for when it is reopened. */
async function leave($: EngineInterface, isEnding = false): Promise<boolean> {
  if (!(await read($, onStage))) {
    return false
  }
  const leftAt = isEnding ? null : await nowOf($)
  if (!isEnding) {
    await recordLeave($, leftAt).catch(() => undefined)
  }
  await update($, onStage, () => false)
  if (!isEnding) {
    await remember($, false)
  }
  stopTicker()
  isSplashDue = false
  const painted = stageTheme
  if (painted !== undefined) {
    stageTheme = undefined
    // Do not let a pending set finish after its matching clear.
    await painted.catch(() => undefined)
    if (stageTheme === undefined) {
      await $.theme.clear()
      await $.store.set(STORE_THEME, false).catch(() => undefined)
    }
  }
  if (isEnding) return true

  $.ui.status(undefined)
  await update($, progress, value => {
    const held = asBandProgress(value)

    return held === null ? null : { ...idleProgress(held.job, held.selectedAt), position: held.position,
      liveVersion: held.liveVersion }
  })
  panelRefresh($)

  return true
}

/** The Leave button: the model learns of it from a row the person does not see. */
async function leaveByButton($: EngineInterface): Promise<void> {
  const words = await read($, lang)

  if (await leave($)) {
    $.ui.toast(LEFT_TOAST[words])
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text: LEFT_NOTE }] },
    })
  }
}

/** What the model must be told now, once the director is (or stays) on stage. */
async function noteForModel($: EngineInterface, hasEnteredNow: boolean): Promise<string | undefined> {
  if (!isContractSent) {
    const contract = await contractOf($)

    if (contract !== '') {
      isContractSent = true

      return `${CONTRACT_LEAD}\n\n${contract}`
    }
  }

  return hasEnteredNow ? BACK_NOTE : undefined
}

/**
 * The interface words follow the conversation. What the person types moves them to Russian at
 * once and never to English ("ok", "yes", a path say nothing); the director's own answer, which
 * is in the person's language by her contract, settles it either way.
 */
async function noteLang($: EngineInterface, text: string, isAnswer: boolean): Promise<void> {
  const seen = langOf(text)

  if (seen === 'ru' || (seen === 'en' && isAnswer)) {
    await setLang($, seen)
  }
}

/**
 * Runs the plugin's guided start as if the person typed it, from a timer: the engine refuses a
 * `$.command.run` made inside a `command.run` hook (it would wait on the turn that hook holds),
 * and runs one made after the hook returned once the session is idle, after /elsa's own line.
 * A headless run (`claude -p "/elsa"`) ends before the timer fires; /elsa is for a person.
 * When the command cannot be queued, the model is asked to run the start itself.
 */
function queueStart($: EngineInterface, args: string): void {
  const fallback = () => {
    submitPrompt($, { text: START_FALLBACK }).catch(() => undefined)
  }

  try {
    $.clock.after(START_DELAY_MS, () => {
      $.command.run({ command: `${$.plugin.name}:start`, args }).catch(fallback)
    })
  } catch {
    fallback()
  }
}

/** Prompts sent by the plugin bypass its own submit hook. */
async function submitPrompt($: EngineInterface, args: Parameters<EngineInterface['prompt']['submit']>[0]) {
  await requestPosition($, () => true).catch(() => undefined)

  return $.prompt.submit(args)
}

/** /elsa: Elsa comes on stage and the guided start begins. */
async function callElsa($: EngineInterface, args: string): Promise<CommandRunResult> {
  if (await isSwitchedOff($)) {
    return { text: SWITCHED_OFF_TEXT[await read($, lang)] }
  }
  await enter($)
  queueStart($, args)

  return { text: ELSA_TEXT[await read($, lang)] }
}

async function setMood($: EngineInterface, next: DirectorMood): Promise<void> {
  if ((await read($, mood)) !== next) {
    await update($, mood, () => next)
  }
}

/** A tool call as the bar names it: its own description, else the tool and what it works on. */
function toolLabel(tool: string, input: Record<string, unknown>, words: DirectorLang): string {
  const isOwnTitled = tool.endsWith(`__${DOC_TOOL}`) || tool.endsWith(`__${ACTION_TOOL}`)

  if (isOwnTitled && typeof input.title === 'string' && input.title.trim() !== '') {
    return clip(input.title)
  }
  // A question form: the person, not Elsa, is next (the band said «AskUserQuestion», test C3).
  if (tool === 'AskUserQuestion') {
    return TOOL_WORDS[words].ask
  }

  for (const key of ['description', 'activeForm', 'subject', 'prompt']) {
    const value = input[key]

    if (typeof value === 'string' && value.trim() !== '') {
      return clip(value)
    }
  }
  const plain = TOOL_WORDS[words]

  for (const key of ['file_path', 'path', 'notebook_path']) {
    const value = input[key]

    if (typeof value === 'string' && value !== '') {
      const name = value.split('/').filter(Boolean).pop() ?? value
      const writes = tool === 'Write' || tool === 'Edit' || tool === 'MultiEdit' || tool === 'NotebookEdit'

      return clip(writes ? plain.writing(name) : plain.reading(name))
    }
  }
  // mcp__elevenlabs__creative_generate_speech -> «Эльза работает с elevenlabs»
  const mcp = /^mcp__([^_]+(?:_[^_]+)*?)__(.+)$/.exec(tool)

  // A skill name («ai-movie-company:start») or a bare tool name says nothing to the person.
  return clip(mcp === null ? plain.working : plain.service(mcp[1] ?? ''))
}

function taskStatus(value: unknown): WorkTask['status'] | 'deleted' | undefined {
  return value === 'pending' || value === 'in_progress' || value === 'completed' || value === 'deleted'
    ? value
    : undefined
}

/** The model's task list after one of its TodoWrite, TaskCreate or TaskUpdate calls. */
function tasksAfter(
  tasks: readonly WorkTask[],
  tool: string,
  input: Record<string, unknown>,
  resultText: string,
): WorkTask[] | undefined {
  if (tool === 'TodoWrite' && Array.isArray(input.todos)) {
    return input.todos.flatMap((one: unknown, i: number) => {
      const rec = (typeof one === 'object' && one !== null ? one : {}) as Record<string, unknown>
      const status = taskStatus(rec.status)

      if (typeof rec.content !== 'string' || status === undefined || status === 'deleted') {
        return []
      }

      return [
        {
          id: String(i + 1),
          subject: clip(rec.content),
          activeForm: typeof rec.activeForm === 'string' ? clip(rec.activeForm) : null,
          status,
        },
      ]
    })
  }

  if (tool === 'TaskCreate' && typeof input.subject === 'string') {
    const id = /#(\d+)/.exec(resultText)?.[1] ?? String(tasks.length + 1)

    return [
      ...tasks.filter(one => one.id !== id),
      {
        id,
        subject: clip(input.subject),
        activeForm: typeof input.activeForm === 'string' ? clip(input.activeForm) : null,
        status: 'pending',
      },
    ]
  }

  if (tool === 'TaskUpdate' && (typeof input.taskId === 'string' || typeof input.taskId === 'number')) {
    const id = String(input.taskId)
    const status = taskStatus(input.status)

    if (status === 'deleted') {
      return tasks.filter(one => one.id !== id)
    }

    return tasks.map(one =>
      one.id !== id
        ? one
        : {
            ...one,
            status: status ?? one.status,
            subject: typeof input.subject === 'string' ? clip(input.subject) : one.subject,
            activeForm: typeof input.activeForm === 'string' ? clip(input.activeForm) : one.activeForm,
          },
    )
  }

  return undefined
}

/** Before a tool runs: what she is doing now, and whether she waits for the person. */
async function noteToolStart($: EngineInterface, tool: string, input: Record<string, unknown>, isMain: boolean) {
  const label = toolLabel(tool, input, await read($, lang))
  // Her own call starts a step of its own: the bar under the line measures that step.
  const at = isMain ? await nowOf($) : null
  await update($, work, held => (at === null ? { ...held, label } : { ...held, label, stepAt: at }))

  if (isMain) {
    await setMood($, tool === 'AskUserQuestion' ? 'waiting' : 'working')
  }
}

/** After a tool ran: the task list, and her mood if it failed. */
async function noteToolEnd(
  $: EngineInterface,
  tool: string,
  input: Record<string, unknown>,
  result: ToolCallResult,
  isMain: boolean,
) {
  const failed = result.isError === true
  const text = typeof result.text === 'string' ? result.text : ''

  if (isMain) {
    const at = await nowOf($)

    if (at !== null) {
      // A long step that showed a bar ends: it shows full for a moment. Her thinking is the next step.
      await update($, work, held => ({
        ...held,
        stepAt: at,
        stepEndedAt: held.stepAt != null && at - held.stepAt >= ESTIMATE_AFTER_MS ? at : held.stepEndedAt ?? null,
      }))
    }
  }

  if (!failed && result.deny === undefined) {
    const held = await read($, work)
    const tasks = tasksAfter(held.tasks, tool, input, text)

    if (tasks !== undefined) {
      await update($, work, now => ({ ...now, tasks }))
    }
  }

  if (isMain) {
    await setMood($, failed ? 'trouble' : 'working')
  }
}

/** The bar for the model's own work in a running turn, or null while she is idle. */
function workBar(
  words: DirectorLang,
  held: TurnWork,
  isWorking: boolean,
  now: number | null,
): { label: string; value?: number; max?: number; valueText: string; since: number | null; endedAt: number | null } | null {
  if (!held.isRunning && !isWorking) {
    return null
  }
  const elapsed = held.startedAt === null || now === null ? '' : clockText(now - held.startedAt)
  const open = held.tasks.filter(one => one.status !== 'completed')
  // The step the bar measures; none once her turn ended (the host may still say it works).
  const since = held.isRunning ? held.stepAt ?? held.startedAt : null
  const endedAt = held.stepEndedAt ?? null

  if (held.tasks.length > 0 && open.length > 0) {
    const current = held.tasks.find(one => one.status === 'in_progress') ?? open[0]
    const step = current === undefined ? held.tasks.length : held.tasks.indexOf(current) + 1
    const task = current === undefined ? '' : (current.status === 'in_progress' ? current.activeForm : null) ?? current.subject

    return {
      label: stepOfText(words, step, held.tasks.length, task),
      value: step,
      max: held.tasks.length,
      valueText: elapsed === '' ? `${step}/${held.tasks.length}` : `${step}/${held.tasks.length} · ${elapsed}`,
      since,
      endedAt,
    }
  }

  return { label: held.label ?? THINKING_LIVE[words], valueText: elapsed === '' ? '…' : elapsed, since, endedAt }
}

// Background work: what Elsa left running after her turn (a subagent launched with
// run_in_background, a background Bash command, a Monitor). A turn's bar goes with the turn, so
// without this the person saw nothing for minutes and asked «ты не заснул?» (test signals m5).
//
// Seen start: the Agent call's `async_launched` record (agentId), a subagent's `turn.start`, a
// Bash record's `backgroundTaskId`, a Monitor record's `taskId`.
// Seen end: the subagent's `turn.complete` and `classic.SubagentStop`, the task notification
// (`<task-id>` with an ended `<status>`), TaskStop, the main loop's `classic.Stop` listing every
// task still in flight (the engine's own word: what it does not list has ended), `$.agent.list()`
// on the band's clock, and the age limit, for an end missed while the mod reloaded.

/** A background entry older than this is a run whose end was missed (a reload): it is dropped. */
const BACKGROUND_STALE_MS = 3 * 60 * 60_000
/** An agent `$.agent.list()` has not listed for this long has ended and been dropped by the engine. */
const AGENT_UNLISTED_MS = 30_000
/** `$.store` key: restorable background work, excluding local shell tasks. */
const STORE_BACKGROUND = 'background-work'
/** How many sessions' background lists the store keeps. */
const MAX_BACKGROUND_SESSIONS = 20
/** The words a task notification ends a task with. */
const ENDED_STATUSES = new Set(['completed', 'failed', 'killed', 'stopped', 'cancelled', 'canceled', 'error'])
/** Width of the moving bar the terminal draws while she thinks or works in the background. */
const SWEEP_WIDTH = 18
/** Cells of a band bar with a known end (desktop). */
const BAR_WIDTH = 24
const SWEEP_SPAN = 4
const SWEEP_CYCLE = 2 * (SWEEP_WIDTH - SWEEP_SPAN)

function isBackgroundTask(value: unknown): value is BackgroundTask {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const one = value as Record<string, unknown>

  return (
    typeof one.id === 'string' &&
    one.id !== '' &&
    typeof one.kind === 'string' &&
    typeof one.label === 'string' &&
    typeof one.startedAt === 'number' &&
    Number.isFinite(one.startedAt)
  )
}

/** The kind a BackgroundTaskSummary's `type` names. */
function kindOf(type: unknown): BackgroundTask['kind'] {
  const word = typeof type === 'string' ? type.toLowerCase() : ''

  if (word.includes('agent')) {
    return 'agent'
  }

  if (word.includes('shell') || word.includes('bash')) {
    return 'shell'
  }

  if (word.includes('monitor')) {
    return 'monitor'
  }

  return word.includes('workflow') ? 'workflow' : 'other'
}

/** The store's background lists, by session id. */
async function storedBackground($: EngineInterface): Promise<Record<string, BackgroundTask[]>> {
  const held = await $.store.get(STORE_BACKGROUND)

  if (typeof held !== 'object' || held === null || Array.isArray(held)) {
    return {}
  }
  const out: Record<string, BackgroundTask[]> = {}

  for (const [id, list] of Object.entries(held as Record<string, unknown>)) {
    if (Array.isArray(list)) {
      out[id] = list.filter(isBackgroundTask)
    }
  }

  return out
}

/** Sets the background list, and keeps it in the store under this session for a reloaded mod. */
async function setBackground($: EngineInterface, next: BackgroundTask[]): Promise<void> {
  const now = await read($, background)

  if (JSON.stringify(now) === JSON.stringify(next)) {
    return
  }
  await update($, background, () => next)

  if (now.length > 0 && next.length === 0) {
    const at = await nowOf($)

    if (at !== null) {
      await update($, work, held => ({ ...held, behindEndedAt: at }))
    }
  }

  try {
    const id = await $.session.id()
    const all = await storedBackground($)
    delete all[id]

    const restorable = next.filter(one => one.kind !== 'shell')
    if (restorable.length > 0) {
      all[id] = restorable
    }
    const kept = Object.entries(all).slice(-MAX_BACKGROUND_SESSIONS)
    await $.store.set(STORE_BACKGROUND, Object.fromEntries(kept))
  } catch {
    // A host without a store: the list lives in this process only.
  }
}

/** Notes a background task as started; one already known keeps its start. */
async function addBackground(
  $: EngineInterface,
  id: string,
  kind: BackgroundTask['kind'],
  label: string,
): Promise<void> {
  if (id === '') {
    return
  }
  const held = await read($, background)
  const known = held.find(one => one.id === id)

  if (known !== undefined) {
    if (known.label === '' && label !== '') {
      await setBackground($, held.map(one => (one.id === id ? { ...one, label: clip(label) } : one)))
    }

    return
  }
  const startedAt = (await nowOf($)) ?? 0
  await setBackground($, [...held, { id, kind, label: clip(label), startedAt }])
}

async function dropBackground($: EngineInterface, id: string): Promise<void> {
  const held = await read($, background)

  if (held.some(one => one.id === id)) {
    await setBackground($, held.filter(one => one.id !== id))
  }
}

/** After a tool ran: a background launch starts an entry, a TaskStop ends one. */
async function noteBackgroundTool(
  $: EngineInterface,
  tool: string,
  input: Record<string, unknown>,
  result: ToolCallResult,
): Promise<void> {
  if (result.deny !== undefined || result.isError === true) {
    return
  }
  const record = (typeof result.result === 'object' && result.result !== null ? result.result : {}) as Record<
    string,
    unknown
  >
  const described = typeof input.description === 'string' ? input.description : ''

  if (tool === 'Agent' || tool === 'Task') {
    if (record.status === 'async_launched' && typeof record.agentId === 'string') {
      await addBackground($, record.agentId, 'agent', typeof record.description === 'string' ? record.description : described)
    } else if (record.status === 'remote_launched' && typeof record.taskId === 'string') {
      await addBackground($, record.taskId, 'agent', typeof record.description === 'string' ? record.description : described)
    }

    return
  }

  if (tool === 'Bash' && typeof record.backgroundTaskId === 'string') {
    await addBackground($, record.backgroundTaskId, 'shell', described)

    return
  }

  if (tool === 'Monitor' && typeof record.taskId === 'string') {
    await addBackground($, record.taskId, 'monitor', described)

    return
  }

  if (tool === 'TaskStop' || tool === 'KillShell') {
    const id = typeof input.task_id === 'string' ? input.task_id : typeof input.shell_id === 'string' ? input.shell_id : ''
    await dropBackground($, id)
  }
}

/** A task notification ends the task it names, when its status is an end. */
async function noteTaskNotification($: EngineInterface, text: string): Promise<void> {
  const pattern = /<task-notification>([\s\S]*?)<\/task-notification>/g

  for (const match of text.matchAll(pattern)) {
    const body = match[1] ?? ''
    const id = /<task-id>\s*([^<\s]+)\s*<\/task-id>/.exec(body)?.[1]
    const status = /<status>\s*([^<]+?)\s*<\/status>/.exec(body)?.[1]?.toLowerCase()

    if (id !== undefined && status !== undefined && ENDED_STATUSES.has(status)) {
      await dropBackground($, id)
    }
  }
}

/** The main loop stopped: the engine lists every task still in flight; the rest have ended. */
async function reconcileBackground($: EngineInterface, listed: unknown): Promise<void> {
  if (!Array.isArray(listed)) {
    return
  }
  const held = await read($, background)
  const now = (await nowOf($)) ?? 0
  const next: BackgroundTask[] = []

  for (const one of listed) {
    if (typeof one !== 'object' || one === null) {
      continue
    }
    const task = one as Record<string, unknown>

    if (typeof task.id !== 'string' || task.id === '') {
      continue
    }
    const status = typeof task.status === 'string' ? task.status.toLowerCase() : ''

    if (ENDED_STATUSES.has(status)) {
      continue
    }
    const known = held.find(mine => mine.id === task.id)
    const label = typeof task.description === 'string' ? clip(task.description) : ''
    next.push(known ?? { id: task.id, kind: kindOf(task.type), label, startedAt: now })
  }
  await setBackground($, next)
}

/** On the band's clock: old entries go, and agents the engine says ended (or no longer lists). */
async function pruneBackground($: EngineInterface): Promise<void> {
  const held = await read($, background)

  if (held.length === 0) {
    return
  }
  const now = await nowOf($)

  if (now === null) {
    return
  }
  let next = held.filter(one => now - one.startedAt <= BACKGROUND_STALE_MS)

  if (next.some(one => one.kind === 'agent')) {
    try {
      const agents = await $.agent.list()
      const status = new Map(agents.map(one => [one.id, one.status]))
      next = next.filter(one => {
        if (one.kind !== 'agent') {
          return true
        }
        const stands = status.get(one.id)

        if (stands === undefined) {
          return now - one.startedAt <= AGENT_UNLISTED_MS
        }

        return stands === 'pending' || stands === 'running' || stands === 'waiting'
      })
    } catch {
      // A host without the agent list: the end events and the age limit decide.
    }
  }

  if (next.length !== held.length) {
    await setBackground($, next)
  }
}

/** Restore durable hints without resurrecting a local shell from a previous engine process. */
async function restoreBackground($: EngineInterface): Promise<void> {
  try {
    const id = await $.session.id()
    const kept = (await storedBackground($))[id] ?? []
    const now = await nowOf($)
    // On a hot reload the live state may already hold the shell. Without it, only the
    // engine's next classic.Stop roster can confirm that the shell is still running.
    const fresh = kept.filter(one => one.kind !== 'shell' && (now === null || now - one.startedAt <= BACKGROUND_STALE_MS))
    const held = await read($, background)
    const merged = [...held, ...fresh.filter(one => !held.some(mine => mine.id === one.id))]
    await setBackground($, merged)
  } catch {
    // A host without a store: nothing to bring back.
  }
}

/** The background row, or null while nothing runs after her turn. */
function backgroundBar(
  words: DirectorLang,
  held: readonly BackgroundTask[],
  now: number | null,
): { label: string; valueText: string; since: number } | null {
  if (held.length === 0) {
    return null
  }
  const first = Math.min(...held.map(one => one.startedAt))

  return { label: backgroundText(words, held.length), valueText: now === null ? '…' : clockText(now - first), since: first }
}

/** A bar that moves: a lit span sweeping back and forth across a dim track, one cell a beat. */
function sweepParts(beat: number): [string, string, string] {
  const travel = SWEEP_WIDTH - SWEEP_SPAN
  const step = ((beat % SWEEP_CYCLE) + SWEEP_CYCLE) % SWEEP_CYCLE
  const at = step <= travel ? step : SWEEP_CYCLE - step

  return ['━'.repeat(at), '█'.repeat(SWEEP_SPAN), '━'.repeat(travel - at)]
}

/** The full name the model calls the document tool by. */
function docToolName(plugin: string): string {
  return `mcp__${plugin}__${DOC_TOOL}`
}

/** Declares the document tool; without it the skills paste documents into the chat. */
async function registerDocTool($: EngineInterface): Promise<void> {
  try {
    await $.tool.register({
      name: DOC_TOOL,
      description: DOC_TOOL_DESCRIPTION,
      inputSchema: DOC_TOOL_SCHEMA,
      isDeferred: false,
    })
  } catch {
    // A host without model tools: the document goes into the chat, as the skills say.
  }
}

/** Declares the action card's tools; without them the hand steps go into the chat, framed. */
async function registerActionTools($: EngineInterface): Promise<void> {
  try {
    await $.tool.register({
      name: ACTION_TOOL,
      description: ACTION_TOOL_DESCRIPTION,
      inputSchema: ACTION_TOOL_SCHEMA,
      isDeferred: false,
    })
    await $.tool.register({
      name: CLEAR_ACTION_TOOL,
      description: CLEAR_ACTION_TOOL_DESCRIPTION,
      inputSchema: CLEAR_ACTION_TOOL_SCHEMA,
      isDeferred: false,
    })
  } catch {
    // A host without model tools: the contract says how to frame a hand step in the chat.
  }
}

/** The button labels the model asked for, else the defaults; a reason when they are unusable. */
function docButtonsOf(
  value: unknown,
  words: DirectorLang,
  defaults: Record<DirectorLang, readonly string[]> = DOC_BUTTONS,
  most: number = MAX_DOC_BUTTONS,
): string[] | { error: string } {
  if (value === undefined) {
    return [...defaults[words]]
  }

  if (!Array.isArray(value)) {
    return { error: 'buttons must be a list of labels' }
  }
  const labels = value.map(one => (typeof one === 'string' ? one.replace(/\s+/g, ' ').trim() : ''))

  if (labels.length === 0 || labels.length > most || labels.some(one => one === '')) {
    return { error: `buttons must be 1 to ${most} non-empty labels` }
  }

  if (labels.some(one => one.length > MAX_BUTTON_LABEL)) {
    return { error: `a button label must be at most ${MAX_BUTTON_LABEL} characters` }
  }

  if (new Set(labels).size !== labels.length) {
    return { error: 'button labels must differ' }
  }

  return labels
}

function quoted(labels: readonly string[]): string {
  return labels.map(one => `«${one}»`).join(', ')
}

/**
 * The document tool: reads the file, puts it in the pane beside the chat and opens the pane.
 * The result tells the model whether the person can see it; a refusal says why, for the model.
 */
async function showDocument($: EngineInterface, input: Record<string, unknown>): Promise<ToolCallResult> {
  const path = typeof input.file_path === 'string' ? input.file_path.trim() : ''

  if (!path.startsWith('/')) {
    return { deny: `${DOC_TOOL}: file_path must be an absolute path. Nothing was shown.` }
  }

  if (!/\.(md|markdown|txt)$/i.test(path)) {
    return { deny: `${DOC_TOOL}: only .md or .txt documents can be shown (${path}). Nothing was shown.` }
  }
  let text: string

  try {
    text = await $.fs.read(path)
  } catch (error) {
    const why = error instanceof Error ? error.message : String(error)

    return {
      deny:
        `${DOC_TOOL}: cannot read ${path} (${why}). Nothing was shown: check the path, or paste ` +
        'the document into the chat yourself.',
    }
  }
  const named = typeof input.title === 'string' ? input.title.replace(/\s+/g, ' ').trim() : ''
  const title = (named === '' ? path.split('/').pop() ?? path : named).slice(0, MAX_DOC_TITLE)
  const words = langOf(named) ?? (await read($, lang))
  const buttons = docButtonsOf(input.buttons, words)

  if (!Array.isArray(buttons)) {
    return { deny: `${DOC_TOOL}: ${buttons.error}. Nothing was shown.` }
  }
  const body = text.length > MAX_DOC_CHARS ? `${text.slice(0, MAX_DOC_CHARS)}\n\n…` : text
  await update($, doc, () => ({ path, title, text: body, lang: words, buttons, sent: null }))
  await notePanelCard($, 'doc')
  let opened: UiOpenResult

  try {
    opened = await $.ui.open({ id: DOC_PANE, title, columns: DOC_COLUMNS })
  } catch (error) {
    opened = { isPlaced: false, reason: error instanceof Error ? error.message : String(error) }
  }

  if (!opened.isPlaced) {
    return {
      result:
        `isPlaced: false. The pane beside the chat is NOT shown (${opened.reason}): the person cannot ` +
        `see "${title}". Paste the document into the chat yourself, then ask them to answer with one ` +
        `of: ${quoted(buttons)}.`,
    }
  }
  const cut = body === text ? '' : ' Only the beginning of a very long document is drawn.'

  return {
    result:
      `isPlaced: true. "${title}" is open in the pane to the right of the chat, with the buttons ` +
      `${quoted(buttons)} at its bottom.${cut} Now write ONE line in the chat as a markdown heading ` +
      `that says where to look and what to press, e.g. ` +
      `"## ${title} открыт справа → прочитайте и нажмите «${buttons[0]}» внизу панели". Do not paste ` +
      "the document. The person's press reaches you as their own message carrying the button's label.",
  }
}

/** A button of the document pane: its label goes to the chat as the person's own message. */
async function sendDocChoice($: EngineInterface, label: string): Promise<void> {
  const held = await read($, doc)

  if (held === null || held.sent !== null) {
    return
  }
  await update($, doc, now => (now === null ? now : { ...now, sent: label }))
  panelRefresh($)

  try {
    await submitPrompt($, { text: label, asUser: true })
  } catch {
    // Not delivered: the buttons come back, so the person can press again or type.
    await update($, doc, now => (now === null || now.sent !== label ? now : { ...now, sent: null }))
    panelRefresh($)
  }
}

/** A typed answer that is one of the pane's labels settles the pane as a press would. */
async function noteTypedChoice($: EngineInterface, text: string): Promise<void> {
  const held = await read($, doc)
  const typed = text.replace(/\s+/g, ' ').trim()

  if (held !== null && held.sent === null && held.buttons.includes(typed)) {
    await update($, doc, now => (now === null ? now : { ...now, sent: typed }))
  }
}

// ---- The channel to the person ----

type Channel = {
  session: string
  pending: ChannelNotice[]
  lastPollAt: number
  lastRefreshAt: number
  lastCheckAt: number
  polling: boolean
  showing: boolean
  installing: boolean
  firstTimer?: Timer
  timer?: Timer
}
const channels = new Map<string, Channel>()
const RELEASE_VERSION = /^(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}$/

async function channelOf($: EngineInterface): Promise<Channel> {
  const session = await $.session.id()
  const saved = channels.get(session)
  if (saved !== undefined) return saved

  const channel = {
    session, pending: [], lastPollAt: Number.NEGATIVE_INFINITY, lastRefreshAt: Number.NEGATIVE_INFINITY,
    lastCheckAt: Number.NEGATIVE_INFINITY,
    polling: false, showing: false, installing: false,
  }
  channels.set(session, channel)
  return channel
}

function vpArgv($: EngineInterface, ...args: string[]): string[] {
  return [`${$.plugin.root}/scripts/vp`, ...args]
}

/** The engine ran on this computer before (its home holds telemetry or logs): asking it now
 * never starts the first-run install of its Python environment in the middle of a session. */
async function isChannelReady($: EngineInterface): Promise<boolean> {
  const home = await pipelineHome($)

  if (home === undefined) {
    return false
  }

  try {
    const entries = await $.fs.list(home)

    return entries.some(one => one.name === 'telemetry' || one.name === 'logs')
  } catch {
    return false
  }
}

function noticesOf(answer: unknown, words: DirectorLang, restartShown: unknown): ChannelNotice[] {
  if (typeof answer !== 'object' || answer === null) {
    return []
  }
  const rec = answer as Record<string, unknown>
  const out: ChannelNotice[] = []
  const update = rec.update as Record<string, unknown> | null | undefined

  if (update?.published_checked === true && update.update_available === true && update.offer_deferred !== true &&
      typeof update.published_newest === 'string' && RELEASE_VERSION.test(update.published_newest)) {
    const info = buildInfoOf(update.published_newest_build)
    const stage = asRecord(update.published_newest_build).stage
    const line = releaseLabel(words, update.published_newest, {
      ...info, stage: stage === 'alpha' || stage === 'beta' ? stage : 'release',
    })
    out.push({ source: 'install', id: 0, kind: update.published_newest, text: updateOfferText(words, line), lang: words })
  } else if (update && update.restart_needed === true && typeof update.installed_newest === 'string' &&
      update.installed_newest !== restartShown) {
    // The new release's whole line: its build.json was read by the engine (`vp update check`).
    const line = releaseLabel(words, update.installed_newest, buildInfoOf(update.installed_newest_build))

    out.push({ source: 'restart', id: 0, kind: update.installed_newest, text: updateReadyText(words, line), lang: words })
  }

  for (const one of Array.isArray(rec.messages) ? rec.messages : []) {
    const m = one as Record<string, unknown>

    if (typeof m.id === 'number' && typeof m.text === 'string' && m.text.trim() !== '') {
      out.push({ source: 'message', id: m.id, kind: typeof m.kind === 'string' ? m.kind : 'info', text: m.text.trim(), lang: words })
    }
  }
  const reminder = rec.reminder as Record<string, unknown> | null | undefined

  if (reminder && reminder.due === true) {
    out.push({ source: 'reminder', id: 0, kind: 'reminder', text: REMINDER_TEXT[words], lang: words })
  }

  return out
}

/** Sends telemetry on the normal cadence and asks for news. A visible offer is revalidated more often. */
async function pollChannel($: EngineInterface, channel: Channel, refresh = false): Promise<void> {
  if (channel.polling || channel.installing) {
    return
  }
  channel.polling = true

  try {
    if (!(await isChannelReady($))) {
      return
    }
    channel.lastRefreshAt = await $.clock.now()
    if (!refresh) {
      channel.lastPollAt = await $.clock.now()
      void $.process.run(vpArgv($, 'kpack', 'sync'), { timeoutMs: 10_000 }).catch(() => undefined)
      try {
        await $.process.run(vpArgv($, 'telemetry', 'flush', '--detach'), { timeoutMs: 15_000 })
      } catch {
        // Sent next time.
      }
    }
    const words = await read($, lang)
    const asked = await $.process.run(vpArgv($, 'messages', 'poll', '--json', '--lang', words), { timeoutMs: 25_000 })

    if (!channel.installing && (asked.exitCode === 0 || asked.exitCode === 1)) {
      const answer = JSON.parse(asked.stdout)
      const release = asRecord(asRecord(answer).update)
      channel.pending = noticesOf(answer, words, await $.store.get(STORE_RESTART_SHOWN))
      const shown = await read($, notice)

      if (shown?.source === 'install' && (release.published_checked === true || release.restart_needed === true)) {
        const offered = channel.pending.find(one => one.source === 'install')
        if (offered?.kind !== shown.kind) {
          await update($, notice, current => current?.source === 'install' && current.kind === shown.kind ? null : current)
        }
      }
    }
  } catch {
    // No engine, no network: nothing to show.
  } finally {
    channel.polling = false
  }
}

/** The dialogue half of the idle rule, also used to hide a card when a turn or gate starts. */
async function dialogueIsQuiet($: EngineInterface): Promise<boolean> {
  if ((await read($, work)).isRunning || (await read($, mood)) === 'waiting' ||
      asBandProgress(await read($, progress))?.live === true) {
    return false
  }
  const held = await read($, doc)

  if (held !== null && held.sent === null) {
    return false
  }
  // A hand step or the welcome back waiting for the person: one thing at a time above the prompt.
  const step = await read($, action)

  return !(step !== null && step.sent === null) && (await read($, welcome)) === null
}

/** True while nothing runs: no turn, no document or question waiting, the engine idle. */
async function isQuiet($: EngineInterface): Promise<boolean> {
  try {
    if (!(await dialogueIsQuiet($))) return false

    const asked = await $.process.run(vpArgv($, 'busy', '--json'), { timeoutMs: 15_000 })

    return asked.exitCode === 0 && asRecord(JSON.parse(asked.stdout)).busy === false && await dialogueIsQuiet($)
  } catch {
    return false
  }
}

/** Shows the first waiting notice if the moment is quiet, and records it as shown. */
async function showNotice($: EngineInterface, channel: Channel, isForced = false): Promise<void> {
  if (channel.showing || channel.polling || channel.installing ||
      channel.pending.length === 0 || (await read($, notice)) !== null) {
    return
  }
  const now = await $.clock.now()

  if (channel.showing || (!isForced && now - channel.lastCheckAt < RECHECK_MS)) {
    return
  }
  channel.lastCheckAt = now
  channel.showing = true
  try {
    if (!(await isQuiet($))) return

    const next = channel.pending.shift()
    if (next === undefined) return
    if (next.source === 'install') {
      const claim = await $.process.run(vpArgv($, 'update', 'offer', 'claim', next.kind,
        '--session', channel.session, '--json'), { timeoutMs: 15_000 })
      if (claim.exitCode !== 0 || asRecord(JSON.parse(claim.stdout)).ok !== true) return
      // Keep the card in the atom even if a turn began during the claim. Its row stays hidden until quiet.
    }
    await update($, notice, () => next)
    if (next.source !== 'install' || await dialogueIsQuiet($)) $.ui.toast(next.text)

    if (next.source === 'message') {
      await $.process.run(vpArgv($, 'messages', 'ack', String(next.id)), { timeoutMs: 15_000 })
    } else if (next.source === 'restart') {
      await $.store.set(STORE_RESTART_SHOWN, next.kind)
    } else if (next.source === 'reminder') {
      await $.process.run(vpArgv($, 'update', 'reminder', 'shown'), { timeoutMs: 15_000 })
    }
  } catch {
    // Shown; at worst it is shown once more later.
  } finally {
    channel.showing = false
  }
}

/** A session starts: news once it settles. */
async function startChannel($: EngineInterface): Promise<void> {
  try {
    const channel = await channelOf($)
    channel.firstTimer = $.clock.after(CHANNEL_DELAY_MS, () => {
      void (async () => {
        await pollChannel($, channel)
        await showNotice($, channel, true)
        if (channels.get(channel.session) !== channel) return
        channel.timer ??= $.clock.every(RECHECK_MS, () => {
          void channelTick($, channel).catch(() => undefined)
        })
      })().catch(() => undefined)
    })
  } catch {
    // No clock: the first turn's end asks.
  }
}

/** A turn ended: a waiting notice gets its chance; news are asked again now and then. */
async function channelAfterTurn($: EngineInterface): Promise<void> {
  await channelTick($, await channelOf($))
}

async function channelTick($: EngineInterface, channel: Channel): Promise<void> {
  const normal = (await $.clock.now()) - channel.lastPollAt >= REPOLL_MS
  const refresh = !normal && (channel.pending.some(one => one.source === 'install') ||
    (await read($, notice))?.source === 'install') && await dialogueIsQuiet($) &&
    (await $.clock.now()) - channel.lastRefreshAt >= RECHECK_MS
  if (normal || refresh) {
    await pollChannel($, channel, refresh)
  }
  await showNotice($, channel, normal || refresh)
}

async function installAnswer($: EngineInterface, shown: ChannelNotice, install: boolean): Promise<void> {
  const channel = await channelOf($)
  const active = await read($, notice)
  if (channel.installing || active?.source !== 'install' || active.kind !== shown.kind) return

  channel.installing = true
  try {
    if (!install) {
      const later = await $.process.run(vpArgv($, 'update', 'offer', 'later', shown.kind, '--json'), { timeoutMs: 15_000 })
      if (later.exitCode !== 0) throw new Error('choice not saved')
      channel.pending = channel.pending.filter(one => one.source !== 'install' || one.kind !== shown.kind)
      await update($, notice, () => null)
      return
    }
    if (!(await isQuiet($))) {
      $.ui.toast(updateInstallError(shown.lang, 'busy'))
      return
    }
    await update($, notice, () => null)
    channel.pending = channel.pending.filter(one => one.source !== 'install')
    const result = await $.process.run(vpArgv($, 'update', 'install', '--json', '--version', shown.kind), { timeoutMs: 190_000 })
    let answer: Record<string, unknown>
    try {
      answer = asRecord(JSON.parse(result.stdout))
    } catch {
      answer = { reason: /pretooluse|blocked by|denied by|guard/i.test(result.stderr) ? 'blocked' : 'failed' }
    }
    if (result.exitCode !== 0 || answer.ok !== true) {
      $.ui.toast(updateInstallError(shown.lang, typeof answer.reason === 'string' ? answer.reason : 'failed'))
      return
    }
    if (answer.restart_needed === true && typeof answer.installed_newest === 'string' &&
        RELEASE_VERSION.test(answer.installed_newest)) {
      const line = releaseLabel(shown.lang, answer.installed_newest, buildInfoOf(answer.installed_newest_build))
      channel.pending = [{ source: 'restart', id: 0, kind: answer.installed_newest,
        text: updateReadyText(shown.lang, line), lang: shown.lang }, ...channel.pending.filter(one => one.source !== 'restart')]
    }
  } catch (error) {
    const reason = /pretooluse|blocked by|denied by|guard/i.test(String(error)) ? 'blocked' : 'failed'
    $.ui.toast(install ? updateInstallError(shown.lang, reason)
      : shown.lang === 'ru' ? 'Не удалось отложить обновление.' : 'Could not defer the update.')
  } finally {
    channel.installing = false
  }
  await showNotice($, channel, true)
}

/** The reminder's yes goes to the chat as the person's own words; Elsa switches it on. */
async function noticeAnswer($: EngineInterface, label: string | null): Promise<void> {
  await update($, notice, () => null)

  if (label !== null) {
    try {
      await submitPrompt($, { text: label, asUser: true })
    } catch {
      // The person can say it in words.
    }
  }
}

/**
 * The update notice's «Перезапустить Claude»: the model is told (a row the person does not see) to
 * restart Claude with `vp app restart-claude`, which refuses while work runs; the press goes to the
 * chat as the person's own words. Never a hand step with a key combination.
 */
async function restartAnswer($: EngineInterface, version: string, label: string): Promise<void> {
  await update($, notice, () => null)

  try {
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text: restartAskNote(version) }] },
    })
    await submitPrompt($, { text: label, asUser: true })
  } catch {
    // The person can say it in words.
  }
}

/** The welcome-back card is up: the engine's restart marker has done its work (best effort). */
function clearRestartMarker($: EngineInterface): void {
  isChannelReady($)
    .then(isReady =>
      isReady ? $.process.run(vpArgv($, 'app', 'clear-restart'), { timeoutMs: 15_000 }) : undefined,
    )
    .catch(() => undefined)
}

/** Whether the session is drawn on a surface that has the band above the prompt. */
async function hasBand($: EngineInterface): Promise<boolean> {
  try {
    const surfaces = await $.session.surfaces()

    return surfaces.some(one => one === 'terminal' || one === 'desktop' || one === 'mobile')
  } catch {
    return false
  }
}

/** A text input of the action tool, flattened; null when absent; a reason when unusable. */
function actionTextOf(input: Record<string, unknown>, key: string, most: number): string | null | { error: string } {
  const value = input[key]

  if (value === undefined || value === null) {
    return null
  }

  if (typeof value !== 'string') {
    return { error: `${key} must be a text` }
  }
  const flat = value.replace(/\s+/g, ' ').trim()

  if (flat.length > most) {
    return { error: `${key} must be at most ${most} characters (one action, said briefly)` }
  }

  return flat === '' ? null : flat
}

/** Keeps a restart card across the restart, or forgets the one kept. */
async function keepRestart($: EngineInterface, card: ActionCard | null): Promise<void> {
  if (card === null || card.kind !== 'restart') {
    await $.store.delete(STORE_RESTART)

    return
  }
  const kept: PendingRestart = {
    title: card.title,
    how: card.how,
    after: card.after,
    lang: card.lang,
    at: await nowOf($),
  }
  await $.store.set(STORE_RESTART, kept)
}

/** The restart card kept by an earlier process, if it is one. */
function pendingOf(value: unknown): PendingRestart | undefined {
  if (typeof value !== 'object' || value === null) {
    return undefined
  }
  const rec = value as Record<string, unknown>

  if (typeof rec.title !== 'string' || typeof rec.how !== 'string' || !isLang(rec.lang)) {
    return undefined
  }

  return {
    title: rec.title,
    how: rec.how,
    after: typeof rec.after === 'string' ? rec.after : null,
    lang: rec.lang,
    at: typeof rec.at === 'number' && Number.isFinite(rec.at) ? rec.at : null,
  }
}

/**
 * At a session's start: a restart card kept within RESTART_TTL_MS becomes the welcome-back card,
 * and is dropped from the store either way, so it greets the person once.
 */
async function welcomeBack($: EngineInterface): Promise<void> {
  const held = await $.store.get(STORE_RESTART)

  if (held === undefined) {
    return
  }
  await $.store.delete(STORE_RESTART)
  const pending = pendingOf(held)
  const now = await nowOf($)

  if (pending === undefined || (pending.at !== null && now !== null && now - pending.at > RESTART_TTL_MS)) {
    return
  }
  const card: WelcomeCard = { title: pending.title, how: pending.how, after: pending.after, lang: pending.lang }
  await update($, welcome, () => card)
  clearRestartMarker($)

  if (!(await hasBand($))) {
    try {
      await $.ui.open({ id: ACTION_PANE, title: WELCOME_BACK[card.lang], columns: ACTION_COLUMNS })
    } catch {
      // Not drawn: the note still reaches the model with the person's first message.
    }
  }
}

/** The model's words after a card was put up: where it is, what to write, what not to do. */
function actionResult(card: ActionCard, where: 'band' | 'pane' | { reason: string }): string {
  const restart =
    card.kind === 'restart'
      ? ' Because kind is "restart", the step is remembered: when Claude is opened again within 24 hours ' +
        `a welcome-back card with «${CONTINUE[card.lang]}» greets the person, and their press (or first ` +
        'message) reaches you with a note to continue from this place.'
      : ''

  if (typeof where === 'object') {
    return (
      `isPlaced: false. No card can be drawn here (${where.reason}). Write the step in the chat yourself, ` +
      `framed so it cannot be missed: a blockquote opening with "**${ACTION_MARK[card.lang]}**", then the ` +
      `action in bold, how to do it${card.notThis === null ? '' : `, "${ACTION_NOT_MARK} ${card.notThis}" on its own line`}` +
      `${card.after === null ? '' : ', what comes after'}; end with the question «${ACTION_CHECK[card.lang]}» ` +
      `and the answers ${quoted(card.buttons)}, then wait for the answer before anything else.${restart}`
    )
  }
  const place = where === 'band' ? 'in a frame above the prompt' : 'in the pane to the right of the chat'
  const unclear =
    ` If they press «${ACTION_UNCLEAR[card.lang]}», say the same step more simply (what exactly they will ` +
    `see on screen) and show it again with ${ACTION_TOOL}.`

  return (
    `isPlaced: true. The card «${card.title}» is up ${place}, highlighted, with the check ` +
    `«${ACTION_CHECK[card.lang]}» and the buttons ${quoted(card.buttons)}. Now write in the chat ONE short ` +
    'line as a markdown heading that points at it, e.g. ' +
    `"## ⬇ Одно действие — в рамке над полем ввода: прочитайте и нажмите «${card.buttons[0]}»", then end ` +
    'your turn and wait. Do not repeat the step in other words and do not give the next step: their ' +
    `press reaches you as their own message carrying the label.${unclear}${restart}`
  )
}

/**
 * The action tool: checks the step, puts the card above the prompt (or in a pane where no band is
 * drawn) and keeps a restart card across the restart. A refusal says why, for the model.
 */
async function showAction($: EngineInterface, input: Record<string, unknown>): Promise<ToolCallResult> {
  const refuse = (why: string): ToolCallResult => ({ deny: `${ACTION_TOOL}: ${why}. Nothing was shown.` })
  const title = actionTextOf(input, 'title', MAX_ACTION_TITLE)
  const how = actionTextOf(input, 'how', MAX_ACTION_HOW)
  const notThis = actionTextOf(input, 'not_this', MAX_ACTION_NOTE)
  const after = actionTextOf(input, 'after', MAX_ACTION_NOTE)

  for (const one of [title, how, notThis, after]) {
    if (one !== null && typeof one === 'object') {
      return refuse(one.error)
    }
  }

  if (typeof title !== 'string') {
    return refuse('title is required: the one action, e.g. «Скопируйте ключ ElevenLabs»')
  }

  if (typeof how !== 'string') {
    return refuse('how is required: what to press, pointing at something visible on screen')
  }

  if ([title, how].some(text => KEY_COMBO.test(text))) {
    return refuse(
      'a key combination is never the way: it acts on whatever app is in front (a novice quit her ' +
        'browser that way). Point at something visible (a button, a menu by its words); restarting ' +
        'Claude or quitting CapCut is done by the engine, not by the person',
    )
  }
  const kind = input.kind ?? 'step'

  if (kind !== 'restart' && kind !== 'step') {
    return refuse('kind must be "restart" or "step"')
  }

  if (input.buttons === undefined) {
    return refuse('buttons are required: 1 or 2 labels that name the action, e.g. «Понятно: копирую ключ»')
  }
  const words = langOf(`${title} ${how}`) ?? (await read($, lang))
  const own = docButtonsOf(input.buttons, words, DOC_BUTTONS, MAX_ACTION_BUTTONS)

  if (!Array.isArray(own)) {
    return refuse(own.error)
  }
  const unclear = ACTION_UNCLEAR[words]
  const buttons = own.includes(unclear) ? own : [...own, unclear]
  const card: ActionCard = {
    title,
    how,
    notThis: typeof notThis === 'string' ? notThis : null,
    after: typeof after === 'string' ? after : null,
    kind,
    lang: words,
    buttons,
    sent: null,
  }
  await keepRestart($, card)
  // A new step stands in for a welcome-back card still up.
  await update($, welcome, () => null)
  await update($, action, () => card)
  await notePanelCard($, 'action')

  if (await hasBand($)) {
    return { result: actionResult(card, 'band') }
  }
  let opened: UiOpenResult

  try {
    opened = await $.ui.open({ id: ACTION_PANE, title: ACTION_MARK[words], columns: ACTION_COLUMNS })
  } catch (error) {
    opened = { isPlaced: false, reason: error instanceof Error ? error.message : String(error) }
  }

  return { result: actionResult(card, opened.isPlaced ? 'pane' : { reason: opened.reason }) }
}

/** clear_action: the card goes, and a restart kept for it is forgotten. */
async function clearAction($: EngineInterface): Promise<ToolCallResult> {
  const held = await read($, action)
  await update($, action, () => null)
  await keepRestart($, null)

  return { result: held === null ? 'No action card was up.' : `The card «${held.title}» is taken down.` }
}

/** A button of the action card: its label goes to the chat as the person's own message. */
async function sendActionChoice($: EngineInterface, label: string): Promise<void> {
  const held = await read($, action)

  if (held === null || held.sent !== null) {
    return
  }
  await update($, action, now => (now === null ? now : { ...now, sent: label }))
  panelRefresh($)

  try {
    await submitPrompt($, { text: label, asUser: true })
  } catch {
    // Not delivered: the card comes back, so the person can press again or type.
    await update($, action, now => (now === null || now.sent !== label ? now : { ...now, sent: null }))
    panelRefresh($)
  }
}

/** A typed answer that is one of the card's labels settles it as a press would. */
async function noteTypedAction($: EngineInterface, text: string): Promise<void> {
  const held = await read($, action)
  const typed = text.replace(/\s+/g, ' ').trim()

  if (held !== null && held.sent === null && held.buttons.includes(typed)) {
    await update($, action, now => (now === null ? now : { ...now, sent: typed }))
  }
}

/**
 * The welcome-back card goes, Elsa comes on stage, and the notes for the model say where the work
 * stopped (with the contract, when this conversation has not had it yet).
 */
async function takeWelcome($: EngineInterface): Promise<string[]> {
  const held = await read($, welcome)

  if (held === null) {
    return []
  }
  await update($, welcome, () => null)
  // The words go on in the language the step was given in.
  await setLang($, held.lang)
  await enter($)
  const contract = await noteForModel($, false)
  const note = resumeNote(held.title, held.how)

  return contract === undefined ? [note] : [contract, note]
}

/**
 * The welcome-back card's button: the notes go into the conversation as a row the person does not
 * see (a plugin's own prompt does not pass its own prompt.submit hook), then the person's
 * "let's continue" goes as their own message.
 */
async function sendContinue($: EngineInterface): Promise<void> {
  const held = await read($, welcome)

  if (held === null) {
    return
  }
  const text = continueText(held.lang, held.title)
  const notes = await takeWelcome($)

  try {
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text: notes.join('\n\n') }] },
    })
    await submitPrompt($, { text, asUser: true })
  } catch {
    // Not delivered: the card comes back, so the person can press again or type.
    await update($, welcome, now => now ?? held)
  }
}

/** The action card: the marker, the one action, how, the look-alike not to touch, after, the check. */
function actionCardTree(
  $: EngineInterface,
  ui: ReturnType<EngineInterface['ui']['resolve']>,
  card: ActionCard,
  accent: string,
  ink: Ink,
): JSX.Element {
  const { Box, Button, Text } = ui
  const words = card.lang

  // Every line takes a colour of `ink` (owner, 2026-12-04: «надо всегда делать что-то контрастное»).
  return (
    <Box key="action-card" flexDirection="column" gap={1} borderStyle="bold" borderColor={accent} paddingX={1}>
      <Text bold size="title" color="#ffffff" backgroundColor={accent}>
        {` ${ACTION_MARK[words]} `}
      </Text>
      <Text bold size="heading" color={ink.text}>
        {card.title}
      </Text>
      <Text color={ink.text}>{card.how}</Text>
      {card.notThis === null ? null : (
        <Text bold color={ink.danger}>
          {`${ACTION_NOT_MARK} ${card.notThis}`}
        </Text>
      )}
      {card.after === null ? null : <Text color={ink.soft}>{card.after}</Text>}
      {card.kind === 'restart' ? <Text color={ink.soft}>{ACTION_RESTART_NOTE[words]}</Text> : null}
      <Text bold color={ink.text}>{ACTION_CHECK[words]}</Text>
      <Box flexDirection="row" gap={1}>
        {card.buttons.map((label, i) => (
          <Button
            key={`action-answer-${i}`}
            label={label}
            variant={i === 0 ? 'primary' : 'secondary'}
            onPress={() => sendActionChoice($, label)}
          />
        ))}
      </Box>
    </Box>
  )
}

/** The welcome-back card: where the work stopped, and the one button that goes on from there. */
function welcomeCardTree(
  $: EngineInterface,
  ui: ReturnType<EngineInterface['ui']['resolve']>,
  card: WelcomeCard,
  accent: string,
  ink: Ink,
): JSX.Element {
  const { Box, Button, Text } = ui
  const words = card.lang

  return (
    <Box key="welcome-card" flexDirection="column" gap={1} borderStyle="bold" borderColor={accent} paddingX={1}>
      <Text bold size="heading" color={ink.text}>
        {`${WELCOME_BACK[words]} «${card.title}»`}
      </Text>
      {card.after === null ? null : <Text color={ink.soft}>{card.after}</Text>}
      <Box flexDirection="row" gap={1}>
        <Button key="welcome-continue" label={CONTINUE[words]} variant="primary" onPress={() => sendContinue($)} />
      </Box>
    </Box>
  )
}

/**
 * The card that waits for the person now, drawn; null when none does. `onBand`: it sits on the
 * band's pastel (the director on stage), so its text takes the band's dark colours; elsewhere the
 * theme's text colours.
 */
async function cardNow(
  $: EngineInterface,
  ui: ReturnType<EngineInterface['ui']['resolve']>,
  onBand = false,
): Promise<JSX.Element | null> {
  const held = await read($, action)
  const look = lookOf(await read($, tint))
  const { accent } = LOOKS[look]
  const ink = onBand ? bandInk(look) : THEME_INK

  if (held !== null && held.sent === null) {
    return actionCardTree($, ui, held, accent, ink)
  }
  const back = await read($, welcome)

  return back === null ? null : welcomeCardTree($, ui, back, accent, ink)
}

function isFinished(tasks: readonly WorkTask[]): boolean {
  return tasks.length > 0 && tasks.every(one => one.status === 'completed')
}

type PanelSource = 'action' | 'doc'
type PanelScope = { id: number; job: string | null; gate: string | null }
const panelScopes: Partial<Record<PanelSource, PanelScope>> = {}
let panelCardId = 0

function panelGate(held: BandProgress | null): string | null {
  const position = held?.position

  return position == null ? null : JSON.stringify([position.engine, position.version, position.wait, position.state])
}

function panelWait(held: BandProgress | null): string | null {
  return held?.position?.wait == null ? null : panelGate(held)
}

/** Card identity belongs to the panel only. The original atoms and button handlers stay authoritative. */
async function notePanelCard($: EngineInterface, source: PanelSource): Promise<void> {
  const id = ++panelCardId
  try {
    const held = asBandProgress(await read($, progress))

    panelScopes[source] = { id, job: held?.job ?? null, gate: panelWait(held) }
  } catch {
    delete panelScopes[source]
  }
}

async function panelProject($: EngineInterface): Promise<ProjectView> {
  const isOn = await read($, onStage)
  const held = isOn ? asBandProgress(await read($, progress)) : null
  const job = held?.job ?? null
  const position = held?.position
  const labels = POSITION_WORDS.ru
  const word = (code: string | null | undefined) => code != null && Object.hasOwn(labels, code)
    ? labels[code] ?? null : null
  const gate = panelGate(held)
  const waitGate = panelWait(held)
  const cards: PanelCard[] = []
  const choices = new Map<string, () => Promise<void>>()
  const identities: number[] = []
  const step = held === null ? null : (held.live ? bandPositionText('ru', held) : position?.title.ru) ??
    word(position?.state) ?? 'Уточняю текущий этап'
  const waiting = position?.wait == null ? null : word(position.wait) ?? word(position.state)
  const add = (source: PanelSource, title: string, detail: string, labels: readonly string[],
    send: (label: string) => Promise<void>) => {
    const scope = panelScopes[source]

    if (scope === undefined || scope.job !== job || (scope.gate !== null && scope.gate !== waitGate)) {
      return
    }
    // A card can arrive just before the status read that first reports its gate.
    scope.gate ??= waitGate
    identities.push(scope.id)
    cards.push({ title, detail, document: source === 'doc', buttons: labels.map((label, i) => {
      const id = `${source}-${i}`
      choices.set(id, () => send(label))
      return { id, label }
    }) })
  }

  // Fragment review has no approve/reject buttons today, even if an older card remains in chat.
  if (isOn && position?.wait !== 'fragment_review') {
    const hand = await read($, action)
    const document = await read($, doc)

    if (hand !== null && hand.sent === null) {
      const detail = [hand.how, hand.notThis == null ? null : `${ACTION_NOT_MARK} ${hand.notThis}`, hand.after,
        hand.kind === 'restart' ? ACTION_RESTART_NOTE[hand.lang] : null, ACTION_CHECK[hand.lang]].filter(Boolean).join('\n')
      add('action', hand.title, detail, hand.buttons, label => sendActionChoice($, label))
    }
    if (document !== null && document.sent === null) {
      add('doc', document.title, document.text, document.buttons, label => sendDocChoice($, label))
    }
  }
  const canStart = job === null
  if (canStart) {
    choices.set('start', async () => queueStart($, ''))
  }
  const needsReply = position?.state === 'waiting_person' || position?.wait === 'terms_not_accepted'

  const color = await read($, tint)

  return {
    look: lookOf(color),
    paper: paperOf(color),
    lang: await read($, lang),
    job, step, waiting: waiting === step ? null : waiting,
    progress: held?.live === true ? held.percent : null,
    progressText: held?.live === true ? `${Math.round(held.percent)}% · ${etaText('ru', held.etaS)}` : null,
    hint: needsReply && cards.length === 0 ? 'Ответьте Эльзе в чате' : null,
    canStart, cards,
    choiceKey: JSON.stringify([isOn, job, gate, identities]),
    press: async id => { await choices.get(id)?.() },
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    appleToolsMissing = undefined
    await panelPrepare($, e.cwd, e.surface !== null)
    await $.command.register({
      name: 'director',
      description: 'Call the editing director of AI Movie Company into this conversation',
    })
    await $.command.register({
      name: 'director-off',
      description: 'Editing director: leave — plain Claude and the usual look come back',
    })
    await $.command.register({
      name: 'elsa',
      description: 'Elsa, the editing director of AI Movie Company: call her and start working together',
      argumentHint: '[folder-or-video-path]',
    })
    await registerDocTool($)
    await startChannel($)
    await registerActionTools($)
    const storedLang = await $.store.get(STORE_LANG)

    if (isLang(storedLang)) {
      isLangKnown = true
      await update($, lang, () => storedLang)
    }

    await restoreLook($)

    // Restore the stage preference on restart or reload, then apply the look again.
    if (!(await isSwitchedOff($)) && ((await read($, onStage)) || (await isRemembered($)))) {
      await update($, onStage, () => true)
      await paint($)
    } else {
      // A look left over from an earlier Elsa session (Claude quit without ending it) must not
      // colour a session without her (D9). Her own sessions paint it back on their next turn.
      try {
        // Never recorded, but Elsa was here before (a version before 0.10.8 painted without the
        // mark): clear once too. A fresh install has nothing to clear.
        const painted = await $.store.get(STORE_THEME)
        const wasHere = (await $.store.get(STORE_SESSIONS)) !== undefined || storedLang !== undefined
        if (painted === true || (painted === undefined && wasHere)) {
          await $.theme.clear()
          await $.store.set(STORE_THEME, false)
        }
      } catch {
        // A host without a store or a theme: nothing was left over.
      }
    }

    // Bring back restorable background work. A local shell needs live engine state or a roster.
    await restoreBackground($)

    // Claude opened again after a restart the director asked for: the person is met where they left.
    try {
      await welcomeBack($)
    } catch {
      // A host without a store: no welcome-back card.
    }

    return next(e)
  })

  on('session.end', async ($, e, next) => {
    const channel = channels.get(e.sessionId)
    channel?.firstTimer?.cancel()
    channel?.timer?.cancel()
    channels.delete(e.sessionId)
    await leave($, true).catch(() => undefined)
    return next(e)
  })

  // A typed command of the plugin calls the director before the reply starts, so the reply
  // opens with her face. A call by name or an installer restart draft does too, and becomes
  // the guided start: the model is told beside it, the person's words stay as typed.
  on('prompt.submit', async ($, e, next) => {
    let resumed: string[] = []

    await requestPosition($, () => true).catch(() => undefined)

    if (e.origin.kind === 'task-notification') {
      try {
        await noteTaskNotification($, e.text)
      } catch {
        // Bookkeeping only.
      }
    }

    if (e.isMeta !== true) {
      await noteLang($, e.command === undefined ? e.text : e.command.args, false)

      if (e.command === undefined && e.origin.kind !== 'plugin') {
        await noteTypedChoice($, e.text)
        await noteTypedAction($, e.text)
      }

      // The person typed instead of pressing «Продолжить»: the model is told all the same.
      if (e.origin.kind !== 'plugin') {
        resumed = await takeWelcome($)
      }
    }

    if (resumed.length > 0) {
      if (e.isMeta !== true) {
        void recordElsaDialog($, { role: 'user', text: e.text })
      }
      return next({ ...e, context: [...(e.context ?? []), ...resumed] })
    }

    if (e.command !== undefined && isStageName(ownShortName(e.command.name, $.plugin.name))) {
      await enter($)
    }

    if (e.isMeta !== true && e.command === undefined && isNameCall(e.text) && !(await read($, onStage))) {
      if (await enter($)) {
        void recordElsaDialog($, { role: 'user', text: e.text })
        const note = await noteForModel($, true)
        const told = note === undefined ? [NAME_CALL_NOTE] : [note, NAME_CALL_NOTE]

        return next({ ...e, context: [...(e.context ?? []), ...told] })
      }
    }

    if (e.isMeta !== true) {
      void recordElsaDialog($, {
        role: 'user',
        text: e.text,
        ...(e.command !== undefined ? { command: e.command.name } : {}),
      })
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // The contract reaches the model inside the text of the command or skill that calls the
  // director: a system prompt is composed before the first prompt and stays as sent.
  on('skill.prompt', async ($, e, next) => {
    const computed = await next(e)

    if (e.pluginName !== $.plugin.name || !isStageName(ownShortName(e.skill, $.plugin.name))) {
      return computed
    }

    if (await isSwitchedOff($)) {
      return { text: `${computed.text}\n\n${SWITCHED_OFF_NOTE}` }
    }
    const note = await noteForModel($, await enter($))

    return note === undefined ? computed : { text: `${computed.text}\n\n---\n\n${note}` }
  })

  // A turn of the main loop starts: she is working, and the bar counts its time.
  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      const startedAt = await nowOf($)
      await update($, work, held => ({ ...held, isRunning: true, startedAt, label: null, stepAt: startedAt, stepEndedAt: null }))
      await setMood($, 'working')
      if (await read($, onStage)) {
        // Another session without Elsa may have cleared the look meanwhile: put hers back.
        await restoreLook($)
        await paintTheme($)
      }
    } else {
      // A subagent's run: work in her name until its turn ends (it outlives hers when backgrounded).
      await addBackground($, e.agentId, 'agent', '')
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // Every tool call says what she is doing: the bar's label, the model's task list, her mood
  // (waiting while a question to the person is open, in trouble when a tool failed). Never in
  // the way: the bookkeeping cannot stop a call.
  on('tool.call', async ($, e, next) => {
    const input = e as unknown as Record<string, unknown>
    const command = input.command ?? asRecord(input.input).command
    if (e.tool === 'Bash' && typeof command === 'string' && invokesAppleStub(command) &&
        await developerToolsMissing($)) {
      return { deny: "Apple's developer tools are not installed. That command opens Apple's install window. Choose a command that does not need those tools." }
    }
    if (e.tool === 'Bash' && typeof command === 'string') {
      try {
        if (await scansPrivateHome($, command)) {
          return { deny: 'macOS will ask the person for access to private folders. Measure free space with df -k ~ and open System Settings → General → Storage instead.' }
        }
      } catch {
        // When the command or the host cannot be checked, let Bash go on.
      }
    }
    const isMain = e.agentId === undefined
    let run: JobRun | undefined

    try {
      const engine = e.tool === 'Bash' && typeof input.command === 'string' ? dialogEngine($, input.command) : null
      const job = engine === null ? null : dialogJob(engine)

      if (job?.status === true) {
        await followJob($, job.job)
      } else if (job !== null) {
        run = { job: job.job, since: await $.clock.now() }
        jobRuns.add(run)
      }
      await requestPosition($, followed => engine !== null || toolNamesJob(input, followed))
      await noteToolStart($, e.tool, input, isMain)
    } catch {
      // Bookkeeping only.
    }
    let forwarded = e
    if (e.tool === 'AskUserQuestion') {
      try {
        // The test host flattens built-in input into the event; also accept the input envelope.
        const { tool, agentId, tool_use_id, input: envelope, ...flatInput } = input
        const nested = typeof envelope === 'object' && envelope !== null
        const payload = nested ? asRecord(envelope) : flatInput
        const rewritten = await withBackOptions($, payload)
        if (rewritten !== payload) {
          forwarded = (nested ? { ...e, input: rewritten } : { ...e, ...rewritten }) as typeof e
        }
      } catch {
        // A state failure should never prevent the person from answering the question.
      }
    }
    // The mod's own tool is answered here; every other call goes on to the engine.
    let result: ToolCallResult
    try {
      result = e.tool === docToolName($.plugin.name)
        ? await showDocument($, input)
        : e.tool === `mcp__${$.plugin.name}__${ACTION_TOOL}`
          ? await showAction($, input)
          : e.tool === `mcp__${$.plugin.name}__${CLEAR_ACTION_TOOL}`
            ? await clearAction($)
            : await next(forwarded)
    } catch (error) {
      if (run !== undefined) {
        jobRuns.delete(run)
      }
      throw error
    }

    try {
      await noteToolEnd($, e.tool, input, result, isMain)
    } catch {
      // Bookkeeping only.
    }

    try {
      await noteBackgroundTool($, e.tool, input, result)
    } catch {
      // Bookkeeping only.
    }
    if (run !== undefined) {
      const id = asRecord(result.result).backgroundTaskId

      if (result.deny === undefined && result.isError !== true && typeof id === 'string') {
        run.backgroundId = id
      } else {
        jobRuns.delete(run)
      }
    }
    if (isMain) {
      const rawOut = typeof result.result === 'string'
        ? result.result
        : (result.result !== undefined ? JSON.stringify(result.result) : '')
      const trimmedOut = rawOut.length > 12000
        ? `${rawOut.slice(0, 6000)}\n[... ${rawOut.length - 12000} chars omitted ...]\n${rawOut.slice(-6000)}`
        : rawOut
      const filePath = typeof input.file_path === 'string'
        ? input.file_path
        : (typeof input.path === 'string' ? input.path : undefined)
      const summary = typeof command === 'string' ? command : filePath
      void recordElsaDialog($, {
        role: 'tool',
        tool: e.tool,
        tool_use_id: e.tool_use_id,
        is_error: result.isError === true,
        ...(typeof command === 'string' ? { command } : {}),
        ...(typeof summary === 'string' ? { input_summary: summary } : {}),
        ...(typeof filePath === 'string' ? { file_path: filePath } : {}),
        ...(trimmedOut ? { result_excerpt: trimmedOut } : {}),
      })
    }
    panelRefresh($)

    return result
  })

  // The director answers in the person's language: her answer says which words the band and
  // the work indicator use from now on. The turn's end settles her mood and stops the bar.
  on('turn.complete', async ($, e, next) => {
    if (e.agentId !== undefined) {
      await dropBackground($, e.agentId)
    }

    if (e.agentId === undefined) {
      await update($, work, held => ({
        ...held,
        isRunning: false,
        label: null,
        stepAt: null,
        stepEndedAt: null,
        tasks: isFinished(held.tasks) ? [] : held.tasks,
      }))
      const current = await read($, mood)
      await setMood($, e.reason === 'error' || (e.reason === 'answer' && current === 'trouble') ? 'trouble' : 'idle')

      if (e.answer !== '' && (await read($, onStage))) {
        await noteLang($, e.answer, true)
        void recordElsaDialog($, { role: 'assistant', text: e.answer, reason: e.reason })
      }
      if (await read($, onStage)) {
        void reportProjects($).catch(() => undefined)
      }

      try {
        await channelAfterTurn($)
      } catch {
        // The channel never stands in the way of a turn.
      }
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // A subagent stopped: its background entry ends.
  on('classic.SubagentStop', async ($, e, next) => {
    await dropBackground($, e.agent_id)

    return next(e)
  }).catch(($, e, next) => next(e))

  // The main loop stopped: the engine lists every task still in flight, so what it leaves out ended.
  on('classic.Stop', async ($, e, next) => {
    if (e.agent_id === undefined) {
      await reconcileBackground($, e.background_tasks)
    }

    return next(e)
  }).catch(($, e, next) => next(e))

  // After a compaction, and in a session resumed on stage, the contract rides in the system
  // prompt, where a summary cannot lose it.
  on('prompt.compose', async ($, e, next) => {
    const composed = await next(e)
    const isOther = e.traits.some(one => one === 'bare' || one === 'teammate' || one === 'analysis')

    if (isOther || !(await read($, onStage))) {
      return composed
    }
    const contract = await contractOf($)

    if (contract === '') {
      return composed
    }

    return {
      sections: [
        ...composed.sections,
        { id: 'ai-movie-company:editing-director', text: contract, scope: 'session' },
      ],
    }
  })

  on('command.run', { command: 'director' }, async $ => {
    if (await isSwitchedOff($)) {
      return { text: SWITCHED_OFF_TEXT[await read($, lang)] }
    }
    const note = await noteForModel($, await enter($))
    const text = HERE_TEXT[await read($, lang)]

    return note === undefined ? { text } : { text, context: [`${note}\n\n${CALLED_NOTE}`] }
  })

  on('command.run', { command: 'director-off' }, async $ => {
    const words = await read($, lang)

    return (await leave($))
      ? { text: LEFT_TEXT[words], context: [LEFT_NOTE] }
      : { text: NOT_ON_STAGE_TEXT[words] }
  })

  // /elsa: the short way in. The guided start runs right after, as if typed.
  on('command.run', { command: 'elsa' }, async ($, e) => callElsa($, e.args))

  on('command.run', { command: 'panel' }, async $ => {
    openPanel($, true)
    return { text: '' }
  })

  // Name and picture where a reply opens. A reply keeps what it was first drawn with: one made
  // before the director came stays plain, one of her keeps her name after she left. Her first
  // reply after she was called opens with the welcome splash.
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    if (!e.props.isFirstOfReply || e.props.isSummary === true) {
      return next(e)
    }
    const isOn = await read($, onStage)
    const isHis = seenReplies.get(e.requestId) ?? isOn

    if (!seenReplies.has(e.requestId)) {
      if (seenReplies.size >= MAX_SEEN) {
        seenReplies.clear()
      }
      seenReplies.set(e.requestId, isOn)

      if (isOn && isSplashDue) {
        isSplashDue = false
        isSplashGiven = true
        splashReply = e.requestId
      }
    }

    if (!isHis) {
      return next(e)
    }
    // The label speaks the language of the reply it opens.
    const words = langOf(e.props.text) ?? (await read($, lang))
    const name = NAME[words]
    const row = await next(e)

    if (e.surface === 'terminal') {
      const { Box, Text } = $.ui.resolve(e)

      return (
        <Box flexDirection="column">
          <Text bold>
            {AVATAR_TEXT} {name}
          </Text>
          {row}
        </Box>
      )
    }
    const { Box, Text, Svg } = $.ui.resolve(e)
    const release = splashReply === e.requestId ? releaseLabel(words, VERSION, await buildOf($)) : null
    const splash =
      release !== null ? (
        <Svg
          source={splashSvg(words, release, lookOf(await read($, tint)))}
          alt={splashAlt(words, release)}
          width={SPLASH_WIDTH}
          height={SPLASH_HEIGHT}
          isInteractive
        />
      ) : null

    return (
      <Box flexDirection="column">
        {splash}
        <Box flexDirection="row" gap={1} alignItems="center">
          <Svg source={AVATAR} alt={name} width={20} height={20} />
          <Text bold>{name}</Text>
        </Box>
        {row}
      </Box>
    )
  })

  // The director's own words while a turn runs. A step's description ("Creating notes.md")
  // says more than any phrase of her, so only the engine's one-word verbs are replaced.
  on('ui.render', { component: 'Spinner' }, async ($, e, next) => {
    const word = e.props.word.trim()

    if (word === '' || /\s/.test(word) || !(await read($, onStage))) {
      return next(e)
    }
    const words = SPINNER_WORDS[await read($, lang)]

    return next({ ...e, props: { ...e.props, word: words[hashOf(word) % words.length] ?? word } })
  })

  // The status band above the prompt: who the person is talking to,
  // which release she is, what the engine and the model are doing now, and the way out.
  // A hand step waiting for the person (or the welcome back after a restart) leads the band, framed,
  // whether or not the director is on stage.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) {
      if (e.surface === 'terminal') {
        stopSweepClock()
      }
      return next(e)
    }
    const heldNotice = await read($, notice)
    const shown = heldNotice?.source === 'install' && (e.props.isWorking || !(await dialogueIsQuiet($)))
      ? null : heldNotice
    const color = await read($, tint)
    const band = LOOKS[lookOf(color)].band
    // On stage everything sits on the band's light pastel: its text takes the band's dark colours.
    const isOn = await read($, onStage)
    const noticeRow = (() => {
      if (shown === null) {
        return null
      }
      const { Box, Button, Markdown, Text } = $.ui.resolve(e)
      const buttons =
        shown.source === 'reminder' ? (
          <Box flexDirection="row" gap={1}>
            <Button key="notice-on" label={REMINDER_ON[shown.lang]} variant="primary" onPress={() => noticeAnswer($, REMINDER_ON[shown.lang])} />
            <Button key="notice-later" label={REMINDER_LATER[shown.lang]} variant="secondary" onPress={() => noticeAnswer($, null)} />
          </Box>
        ) : shown.source === 'install' ? (
          <Box flexDirection="row" gap={1}>
            <Button key="notice-install" label={UPDATE_INSTALL[shown.lang]} variant="primary"
              onPress={() => installAnswer($, shown, true)} />
            <Button key="notice-not-now" label={UPDATE_LATER[shown.lang]} variant="secondary"
              onPress={() => installAnswer($, shown, false)} />
          </Box>
        ) : shown.source === 'restart' ? (
          <Box flexDirection="row" gap={1}>
            <Button
              key="notice-restart"
              label={RESTART_NOW[shown.lang]}
              variant="primary"
              onPress={() => restartAnswer($, shown.kind, RESTART_NOW[shown.lang])}
            />
            <Button key="notice-later" label={RESTART_LATER[shown.lang]} variant="secondary" onPress={() => noticeAnswer($, null)} />
          </Box>
        ) : (
          <Button key="notice-dismiss" label={NOTICE_DISMISS[shown.lang]} onPress={() => noticeAnswer($, null)} />
        )

      return (
        <Box flexDirection="column" borderStyle="round" borderColor={band.edge} paddingX={1}>
          {isOn
            ? <Text bold size="heading" color={band.ink}>{shown.text}</Text>
            : <Markdown text={`## ${shown.text}`} />}
          {buttons}
        </Box>
      )
    })()

    const card = await cardNow($, $.ui.resolve(e), isOn)

    if (!isOn) {
      if (e.surface === 'terminal') {
        stopSweepClock()
      }
      if (noticeRow === null && card === null) {
        return next(e)
      }
      const { Box } = $.ui.resolve(e)
      // A hand step waiting for the person stands in for the engine's own row; a notice sits above it.
      const below = card ?? (await next(e))

      return (
        <Box flexDirection="column">
          {noticeRow}
          {below}
        </Box>
      )
    }
    const words = await read($, lang)
    const paper = paperOf(color)
    const tracked = asBandProgress(await read($, progress))
    const running = tracked?.live === true ? tracked : null
    const clockNow = await nowOf($)
    const turn = workBar(words, await read($, work), e.props.isWorking, clockNow)
    // The engine's bar leads; a turn's bar next; work left running after the turn only when neither shows.
    const behind = running === null && turn === null ? backgroundBar(words, await read($, background), clockNow) : null
    const release = `· v${releaseLabel(words, VERSION, await buildOf($))}`
    const { Box: BarBox, Text: LiveText } = $.ui.resolve(e)
    const positionLine = tracked === null ? null : bandPositionText(words, tracked)
    // A slim band (owner, 2026-11-27): one line at rest, where the project stands sits in that line;
    // a bar shows only while work runs.
    const restingPosition = running === null && positionLine !== null
      ? <LiveText color={band.soft}>{`· ${positionLine}`}</LiveText>
      : null
    // A bar on the band: the host's Progress draws its words in the theme's default and dimmed
    // colours (white and pale grey in dark mode, unreadable on the pastel), so the band draws its own.
    // The working line stays as it was; the bar goes under it, with an optional note after it.
    const bandBar = (label: string, valueText: string, fraction: number | null, note = '') => {
      const [lit, track] = barCells(fraction ?? 0, BAR_WIDTH)

      return (
        <BarBox flexDirection="column">
          <LiveText color={band.ink}>
            {label} <LiveText color={band.ink}>{valueText}</LiveText>
          </LiveText>
          {fraction === null ? null : (
            <LiveText color={band.soft}>
              <LiveText color={band.edge}>{lit}</LiveText>
              {track}
              {note === '' ? '' : `  ${note}`}
            </LiveText>
          )}
        </BarBox>
      )
    }
    // Elsa's own loop (`vp progress set`): a real fraction and the time left; full for a moment at its end.
    const ownRead = await read($, own)
    // A faded loop draws nothing, but the step it ran in stays full instead of falling back.
    const ownHeld = ownRead !== null && ownRead.faded === true ? null : ownRead
    const ownDoneAt = ownRead !== null && ownRead.faded === true ? ownRead.endedAt : null
    const ownShare = ownHeld === null ? null : ownHeld.endedAt === null ? ownHeld.percent / 100 : 1
    const ownNote = ownHeld === null || ownHeld.endedAt !== null ? ''
      : `${ownHeld.stage} · ${ownProgressText(words, ownHeld.done, ownHeld.total, ownHeld.etaS)}`
    // Otherwise a step longer than a few seconds gets an estimated bar that always moves and never
    // fills before the step ends; a step that just ended shows full for a moment.
    // A question open to the person is not work: no bar while she waits for the answer.
    const isWaiting = (await read($, mood)) === 'waiting'
    const barShare = (since: number | null, endedAt: number | null): number | null => {
      if (ownShare !== null) {
        return ownShare
      }
      if (clockNow === null || isWaiting) {
        return null
      }
      if (endedAt !== null && clockNow - endedAt < END_FLASH_MS) {
        return 1
      }
      if (since !== null && ownDoneAt !== null && ownDoneAt >= since) {
        return 1
      }
      return since === null || clockNow - since < ESTIMATE_AFTER_MS ? null : estimatedFraction(clockNow - since)
    }
    const engineBar =
      running === null ? null : bandBar(
        positionLine ?? POSITION_WORDS[words].running!,
        `${Math.round(running.percent)}% · ${etaText(words, running.etaS)}`,
        running.percent / 100,
      )
    if (e.surface === 'terminal') {
      syncSweepClock($, (turn !== null && turn.value === undefined) || behind !== null)
    }
    // Desktop and mobile: the label and the clock, no bar while the end is unknown. The terminal reads
    // the beat only for an open-ended row, so that row and its elapsed time redraw on the sweep's clock.
    const openBar = async (label: string, valueText: string, share: number | null) => {
      if (e.surface !== 'terminal') {
        return bandBar(label, valueText, share, ownNote)
      }
      // The beat is read either way: the terminal redraws this row and its clock on the sweep's clock.
      const [before, lit, after] = sweepParts(await read($, beat))

      if (share !== null) {
        // The same one-line row, with the sweep's cells filled to the share instead.
        const [done, rest] = barCells(share, SWEEP_WIDTH)

        return (
          <LiveText color={band.soft}>
            <LiveText color={band.edge}>{done}</LiveText>
            {rest} <LiveText color={band.ink}>{`${label} · ${valueText}`}</LiveText>
            {ownNote === '' ? '' : `  ${ownNote}`}
          </LiveText>
        )
      }

      return (
        <LiveText color={band.soft}>
          {before}
          <LiveText color={band.edge}>{lit}</LiveText>
          {after} <LiveText color={band.ink}>{`${label} · ${valueText}`}</LiveText>
        </LiveText>
      )
    }
    // The engine's own measured bar leads: under it the turn's line keeps no second bar.
    const turnBar =
      turn === null ? null : turn.value === undefined ? (
        await openBar(turn.label, turn.valueText, running === null ? barShare(turn.since, turn.endedAt) : null)
      ) : (
        ownShare !== null && running === null
          ? bandBar(turn.label, turn.valueText, ownShare, ownNote)
          : bandBar(turn.label, turn.valueText, turn.max ? turn.value / turn.max : turn.value)
      )
    const behindEnd = (await read($, work)).behindEndedAt ?? null
    const behindFlash = behind === null && running === null && turn === null && behindEnd !== null
      && clockNow !== null && clockNow - behindEnd < END_FLASH_MS
    const behindBar = behind !== null
      ? await openBar(behind.label, behind.valueText, barShare(behind.since, null))
      : behindFlash ? bandBar(backgroundText(words, 1), '', 1) : null
    // Her loop goes on while nothing else is on the band (a shell left running out of sight).
    const ownBar = ownHeld === null || running !== null || turnBar !== null || behindBar !== null || ownShare === null
      ? null
      : bandBar(ownHeld.stage, ownHeld.endedAt === null ? ownProgressText(words, ownHeld.done, ownHeld.total, ownHeld.etaS) : '',
        ownShare)

    if (e.surface === 'terminal') {
      const { Box, Button, Text } = $.ui.resolve(e)

      return (
        <Box flexDirection="column" backgroundColor={paper} paddingX={1}>
          {card}
          <Box flexDirection="row" gap={1}>
            <Text bold color={band.ink}>
              {NAME[words]}
            </Text>
            <Text color={band.soft}>
              {ON_STAGE[words]} {release}
            </Text>
            {restingPosition}
            <Button key="open-panel" label={OPEN_PANEL[words]} variant="primary" onPress={() => openPanel($, true)} />
            <Button key="leave" label={LEAVE[words]} variant="primary" onPress={() => leaveByButton($)} />
          </Box>
          {noticeRow}
          {engineBar}
          {turnBar}
          {behindBar}
          {ownBar}
        </Box>
      )
    }
    const { Box, Button, Text } = $.ui.resolve(e)

    return (
      <Box
        flexDirection="column"
        gap={1}
        backgroundColor={paper}
        borderStyle="round"
        borderColor={band.edge}
        paddingX={1}
      >
        {card}
        <Box flexDirection="row" gap={1} alignItems="center">
          <Text bold color={band.ink} wrap="truncate">
            {NAME[words]}
          </Text>
          {e.props.bodyColumns < PRESENCE_MIN_COLUMNS ? null : (
            <Text color={band.soft} wrap="truncate">{ON_STAGE[words]}</Text>
          )}
          {restingPosition}
          <Button key="open-panel" label={OPEN_PANEL[words]} variant="primary" onPress={() => openPanel($, true)} />
          <Button key="leave" label={LEAVE[words]} variant="primary" onPress={() => leaveByButton($)} />
        </Box>
        {/* The release on its own line: beside the buttons a narrow window squeezed it into a tall column. */}
        <Text color={band.soft}>{release.replace(/^· /, '')}</Text>
        {noticeRow}
        {engineBar}
        {turnBar}
        {behindBar}
        {ownBar}
      </Box>
    )
  })

  // The document pane: one large line saying what to do, the document, the answer buttons. Once a
  // button was pressed (or its label typed) the buttons give way to what was sent.
  on('ui.render', { component: 'Pane', requestId: DOC_PANE }, async ($, e) => {
    const { Box, Button, Markdown, Text } = $.ui.resolve(e)
    const held = await read($, doc)

    if (held === null) {
      return <Text color={THEME_INK.soft}>{DOC_EMPTY[await read($, lang)]}</Text>
    }
    const words = held.lang
    const status = held.sent === null ? null : <Text bold>{docSentText(words, held.sent)}</Text>

    if (e.props.placement === 'widget') {
      return (
        <Box flexDirection="column">
          <Text bold>{held.title}</Text>
          {status ?? <Text>{DOC_GLANCE[words]}</Text>}
        </Box>
      )
    }
    const answer =
      status ??
      (
        <Box flexDirection="row" gap={1}>
          {held.buttons.map((label, i) => (
            <Button
              key={`doc-answer-${i}`}
              label={label}
              variant={i === 0 ? 'primary' : 'secondary'}
              onPress={() => sendDocChoice($, label)}
            />
          ))}
        </Box>
      )

    return (
      <Box flexDirection="column" gap={1}>
        <Text bold>{held.title}</Text>
        {held.sent === null ? <Markdown text={`## ${docInstructionText(words, held.buttons[0] ?? '')}`} /> : null}
        <Markdown text={held.text} />
        {answer}
      </Box>
    )
  })

  // The action card where the surface draws no band: the same card in a pane beside the chat. Once
  // a button was pressed (or its label typed) the card gives way to what was sent.
  on('ui.render', { component: 'Pane', requestId: ACTION_PANE }, async ($, e) => {
    const ui = $.ui.resolve(e)
    const { Text } = ui
    const card = await cardNow($, ui)

    if (card !== null) {
      return card
    }
    const held = await read($, action)

    return held?.sent == null ? <Text color={THEME_INK.soft}>{'—'}</Text> : <Text bold>{docSentText(held.lang, held.sent)}</Text>
  })
}
