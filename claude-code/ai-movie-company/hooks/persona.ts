// The editing director's face: every word, picture and color the mod shows.
//
// One place to change the persona's name, interface words, picture and look.
// The voice itself (who the director is, how she speaks) is persona/contract.md; a unit test
// holds the two names here to the names written there.

import type { DirectorLang } from '../types'

/** The name on replies and on the band above the prompt. */
export const NAME: Record<DirectorLang, string> = {
  ru: 'Эльза',
  en: 'Elsa',
}

/** The dim words after the name on the band. */
export const ON_STAGE: Record<DirectorLang, string> = {
  ru: 'на связи',
  en: 'on stage',
}

/** The label of the band button that opens the panel. */
export const OPEN_PANEL: Record<DirectorLang, string> = {
  ru: 'Открыть панель',
  en: 'Open panel',
}

/** The label of the button that sends the director away. */
export const LEAVE: Record<DirectorLang, string> = {
  ru: 'Выйти',
  en: 'Leave',
}

/** The toast after the Leave button. */
export const LEFT_TOAST: Record<DirectorLang, string> = {
  ru: 'Эльза вышла — дальше отвечает обычный Claude.',
  en: 'Elsa has left — plain Claude from here.',
}

/** What /director-off prints when the director was on stage. */
export const LEFT_TEXT: Record<DirectorLang, string> = {
  ru: 'Эльза вышла: дальше отвечает обычный Claude, оформление вернулось к прежнему. Позвать её снова — /director или любая команда плагина.',
  en: 'Elsa has left: plain Claude answers from here and the usual look is back. To call her again: /director or any command of the plugin.',
}

/** What /director-off prints when there was nobody to send away. */
export const NOT_ON_STAGE_TEXT: Record<DirectorLang, string> = {
  ru: 'Эльзы в этом разговоре сейчас нет. Позвать — /director.',
  en: 'Elsa is not in this conversation now. To call her: /director.',
}

/** What /director prints. */
export const HERE_TEXT: Record<DirectorLang, string> = {
  ru: 'Эльза на связи. Отпустить её — кнопка «Выйти» над полем ввода или /director-off.',
  en: 'Elsa is on stage. To let her go: the Leave button above the prompt, or /director-off.',
}

/** What /director prints when the environment switch holds the persona off. */
export const SWITCHED_OFF_TEXT: Record<DirectorLang, string> = {
  ru: 'Эльза выключена переменной AI_MOVIE_COMPANY_DIRECTOR=off.',
  en: 'Elsa is switched off by AI_MOVIE_COMPANY_DIRECTOR=off.',
}

/**
 * The director's words while a turn runs. Generic on purpose: the indicator shows during any
 * step, and the director never claims to watch a picture she has not seen.
 */
export const SPINNER_WORDS: Record<DirectorLang, readonly string[]> = {
  ru: ['Работаю с записью', 'Думаю над монтажом', 'Сверяюсь с материалом'],
  en: ['Working on the recording', 'Thinking about the cut', 'Checking the material'],
}

/**
 * The release line, shown wherever the person sees the version (the band, the update notice):
 * "0.8.8 alpha · build 57 · 2026-11-23 22:40 UTC".
 *
 * The version is the manifest's: a unit test holds VERSION to .claude-plugin/plugin.json and to the
 * top heading of CHANGELOG.md. The stage, the build number and the time of the release are read
 * from build.json in the plugin's folder, which only scripts/stamp_build.py writes (never a hand,
 * never a model). The engine words the same line in src/vp/buildinfo.py (`vp version`); a unit test
 * holds the two to the same words.
 */
export const VERSION = '0.13.15'

/** The closed list of stages. `release` shows no word; the word stays English in every language. */
export const STAGES = ['alpha', 'beta', 'release'] as const
export type Stage = (typeof STAGES)[number]
export const DEFAULT_STAGE: Stage = 'alpha'
export const QUIET_STAGE: Stage = 'release'

/** What build.json says; null where it does not (no file, a broken one, an install older than it). */
export type BuildInfo = {
  stage: Stage
  build: number | null
  /** UTC, as the stamp writes it: "2026-11-23T22:40:00Z". */
  released: string | null
}

/** No build.json: the line is the version and the default stage alone ("X.Y.Z alpha"). */
export const NO_BUILD: BuildInfo = { stage: DEFAULT_STAGE, build: null, released: null }

/** The word before the build number. */
export const BUILD_WORD: Record<DirectorLang, string> = {
  ru: 'сборка',
  en: 'build',
}

/** Between the parts of the release line. */
export const RELEASE_SEP = ' · '

const RELEASED_FORM = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::\d\d)?Z$/

/** build.json as read (or the engine's `installed_newest_build`), each field checked on its own. */
export function buildInfoOf(held: unknown): BuildInfo {
  if (typeof held !== 'object' || held === null) {
    return NO_BUILD
  }
  const rec = held as Record<string, unknown>

  return {
    stage: STAGES.find(one => one === rec.stage) ?? DEFAULT_STAGE,
    build: typeof rec.build === 'number' && Number.isInteger(rec.build) && rec.build > 0 ? rec.build : null,
    released: typeof rec.released === 'string' && RELEASED_FORM.test(rec.released) ? rec.released : null,
  }
}

/**
 * The release line as the person reads it: "0.8.8 alpha · build 57 · 2026-11-23 22:40 UTC"
 * (ru: "0.8.8 alpha · сборка 57 · 23.11.2026 22:40 UTC"). What is not known is left out.
 */
export function releaseLabel(words: DirectorLang, version: string, info: BuildInfo): string {
  const parts = [info.stage === QUIET_STAGE ? version : `${version} ${info.stage}`]

  if (info.build !== null) {
    parts.push(`${BUILD_WORD[words]} ${info.build}`)
  }
  const at = info.released === null ? null : RELEASED_FORM.exec(info.released)

  if (at !== null) {
    const [, year, month, day, hour, minute] = at

    parts.push(
      words === 'ru' ? `${day}.${month}.${year} ${hour}:${minute} UTC` : `${year}-${month}-${day} ${hour}:${minute} UTC`,
    )
  }

  return parts.join(RELEASE_SEP)
}

/**
 * Elsa's face: a woman of about forty with an auburn bob, gold earrings and a warm smile. She
 * blinks, her head sways a little and the circle behind her slowly changes colour. SMIL only,
 * no script; where a surface draws it as a still image she simply holds still.
 */
export const AVATAR =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">' +
  '<defs>' +
  '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">' +
  '<stop offset="0" stop-color="#9cd3ff"><animate attributeName="stop-color" ' +
  'values="#9cd3ff;#a8e8d3;#cbbafa;#ccd7e2;#9cd3ff" dur="30s" repeatCount="indefinite"/></stop>' +
  '<stop offset="1" stop-color="#7bace0"><animate attributeName="stop-color" ' +
  'values="#7bace0;#81c9af;#a592dc;#a6b7c8;#7bace0" dur="30s" repeatCount="indefinite"/></stop>' +
  '</linearGradient>' +
  '<clipPath id="disc"><circle cx="16" cy="16" r="16"/></clipPath>' +
  '</defs>' +
  '<circle cx="16" cy="16" r="16" fill="url(#bg)"/>' +
  '<g clip-path="url(#disc)">' +
  '<g><animateTransform attributeName="transform" type="rotate" values="-3 16 22;3 16 22;-3 16 22" ' +
  'dur="7s" repeatCount="indefinite"/>' +
  '<path d="M7 18C7 8 11.5 5 16 5S25 8 25 18L25 24.5C23 25.5 21 25.5 20 24L12 24C11 25.5 9 25.5 7 24.5Z" fill="#8a3b1f"/>' +
  '<rect x="13.6" y="21" width="4.8" height="5" fill="#eebc9c"/>' +
  '<path d="M5 33C6 27 10.5 25.5 16 25.5S26 27 27 33Z" fill="#2f3d63"/>' +
  '<path d="M13 25.6L16 28.5L19 25.6" fill="none" stroke="#f3d27a" stroke-width="0.9"/>' +
  '<ellipse cx="16" cy="16" rx="6" ry="7" fill="#f6d2b8"/>' +
  '<path d="M9.8 14C10.6 8.5 14.5 7.2 17.8 7.8C21 8.5 22.4 11 22.6 14.6C19.6 12.1 15 11.6 9.8 14Z" fill="#9b4423"/>' +
  '<circle cx="9.9" cy="19.3" r="0.8" fill="#f3d27a"/><circle cx="22.1" cy="19.3" r="0.8" fill="#f3d27a"/>' +
  '<path d="M12.4 14.3Q13.6 13.6 14.8 14.2M17.2 14.2Q18.4 13.6 19.6 14.3" stroke="#6b2f17" ' +
  'stroke-width="0.6" fill="none" stroke-linecap="round"/>' +
  '<ellipse cx="13.6" cy="16.1" rx="0.85" ry="1.1" fill="#2a1a12"><animate attributeName="ry" ' +
  'values="1.1;1.1;0.12;1.1;1.1" keyTimes="0;0.9;0.94;0.98;1" dur="4.6s" repeatCount="indefinite"/></ellipse>' +
  '<ellipse cx="18.4" cy="16.1" rx="0.85" ry="1.1" fill="#2a1a12"><animate attributeName="ry" ' +
  'values="1.1;1.1;0.12;1.1;1.1" keyTimes="0;0.9;0.94;0.98;1" dur="4.6s" repeatCount="indefinite"/></ellipse>' +
  '<circle cx="12.3" cy="18.6" r="1.1" fill="#f29a8e" opacity="0.45"/>' +
  '<circle cx="19.7" cy="18.6" r="1.1" fill="#f29a8e" opacity="0.45"/>' +
  '<path d="M13.9 19.8Q16 21.5 18.1 19.8" stroke="#b5503f" stroke-width="0.9" fill="none" stroke-linecap="round"/>' +
  '</g></g></svg>'

/** The picture's stand-in where a surface draws no SVG (the terminal). */
export const AVATAR_TEXT = '👩'

/**
 * Text colours of the mod. The band is a light pastel in both light and dark mode, so text on it
 * always takes the look's own dark band colours (`band.ink`, `band.soft`, `BAND_DANGER`) and never
 * the theme's default or a dimmed colour (white or pale grey there in dark mode). Anywhere else
 * text takes the theme's own text keys, which make-colors keeps readable in both modes.
 * Every pair is at least 4.5:1 (WCAG AA); the mod tests check it for every look and band hue.
 */
export type Ink = { text: string; soft: string; danger: string }

/** The theme's light-mode danger text: at least 4.9:1 on every band pastel. */
export const BAND_DANGER = '#a32849'

export const THEME_INK: Ink = { text: 'text-primary', soft: 'text-secondary', danger: 'text-danger' }

export function bandInk(look: LookId): Ink {
  const band = LOOKS[look].band

  return { text: band.ink, soft: band.soft, danger: BAND_DANGER }
}

/** The band's light pastel drifts there and back through the chosen look's range. */
export const BAND_CYCLE_S = 180

export function bandHue(look: LookId, seconds: number): number {
  const { from, to } = LOOKS[look].band
  const phase = (((seconds / BAND_CYCLE_S) % 1) + 1) % 1
  const there = phase < 0.5 ? phase * 2 : 2 - phase * 2

  return Math.round(from + (to - from) * there)
}

/** A pastel at hue `hue` (degrees), as hex: lightness 90%, with the look’s saturation. */
export function bandColor(look: LookId, hue: number): string {
  const s = LOOKS[look].band.saturation
  const l = 0.9
  const c = (1 - Math.abs(2 * l - 1)) * s
  const h = (((hue % 360) + 360) % 360) / 60
  const x = c * (1 - Math.abs((h % 2) - 1))
  const [r, g, b] =
    h < 1 ? [c, x, 0] : h < 2 ? [x, c, 0] : h < 3 ? [0, c, x] : h < 4 ? [0, x, c] : h < 5 ? [x, 0, c] : [c, 0, x]
  const m = l - c / 2
  const hex = (v: number) => Math.round((v + m) * 255).toString(16).padStart(2, '0')

  return `#${hex(r)}${hex(g)}${hex(b)}`
}

/** Closed position states and wait codes, with activity labels for a live mirror without a matching position. */
export const POSITION_WORDS: Record<DirectorLang, Readonly<Record<string, string>>> = {
  ru: {
    new: 'Работа ещё не началась',
    ready: 'Готово к следующему этапу',
    running: 'Работаю',
    done: 'Работа завершена',
    blocked: 'Работа приостановлена',
    failed: 'Этап завершился с ошибкой',
    waiting_person: 'Жду вашего решения',
    waiting_judgment: 'Жду оценки Эльзы',
    fragment_review: 'Жду, когда вы проверите фрагменты',
    publish_approval: 'Жду вашего решения о публикации',
    terms_not_accepted: 'Жду, когда вы примете условия',
    brief_approval: 'Жду, когда вы утвердите бриф',
    sketch_approval: 'Жду, когда вы утвердите раскадровку',
    music_choice: 'Жду вашего решения о музыке',
    voice_choice: 'Жду вашего решения о голосе',
    service_connect: 'Жду, когда вы подключите сервис',
    person_choice: 'Жду вашего ответа',
    youtube_quota: 'Жду обновления лимита YouTube',
    missing_transcript: 'Жду расшифровки речи',
    route_disabled: 'Этот способ обработки отключён',
    missing_fragments: 'Работа приостановлена: нет списка фрагментов',
    item_dependency: 'Жду завершения работы над другим роликом',
    stale_lock: 'После остановки нужно проверить блокировку работы',
    unverified_lock: 'Жду работу, запущенную на другом компьютере',
    lock_no_progress: 'Работа занята, жду подтверждения хода',
    intake: 'Принимаю запись',
    proofread: 'Вычитываю субтитры',
    retime: 'Выравниваю субтитры по речи',
    select: 'Выбираю фрагменты',
    review: 'Готовлю фрагменты к просмотру',
    cut: 'Режу фрагменты',
    cut_render: 'Собираю ролики',
    picture_check: 'Проверяю кадр',
    on_screen_text: 'Пишу тексты на экран',
    metadata: 'Пишу названия и описания',
    thumbnail: 'Делаю обложки',
    upload: 'Загружаю на YouTube',
    crosslinks: 'Связываю ролики ссылками',
    package: 'Собираю пакет',
    publish: 'Публикую',
    report: 'Пишу отчёт',
    preview: 'Готовлю превью',
    render_text: 'Собираю видео',
    mastering: 'Выравниваю громкость видео',
    transcribe: 'Расшифровываю речь',
    verify_recording: 'Проверяю запись',
    exact_captions: 'Уточняю время появления субтитров',
    extras: 'Подготавливаю инструменты',
  },
  en: {
    new: 'Work has yet to start',
    ready: 'Ready for the next step',
    running: 'Working',
    done: 'Work is complete',
    blocked: 'Work is paused',
    failed: 'The step ended with an error',
    waiting_person: 'Waiting for your decision',
    waiting_judgment: 'Waiting for Elsa’s assessment',
    fragment_review: 'Waiting for you to review the fragments',
    publish_approval: 'Waiting for your publishing decision',
    terms_not_accepted: 'Waiting for you to accept the terms',
    brief_approval: 'Waiting for you to approve the brief',
    sketch_approval: 'Waiting for you to approve the storyboard',
    music_choice: 'Waiting for your choice of music',
    voice_choice: 'Waiting for your choice of voice',
    service_connect: 'Waiting for you to connect the service',
    person_choice: 'Waiting for your answer',
    youtube_quota: 'Waiting for the YouTube quota to reset',
    missing_transcript: 'Waiting for a transcript',
    route_disabled: 'This workflow is disabled',
    missing_fragments: 'Work is paused until the fragment list is available',
    item_dependency: 'Waiting for work on another video to finish',
    stale_lock: 'The job lock needs checking after work stopped',
    unverified_lock: 'Waiting for work on another computer',
    lock_no_progress: 'Waiting for the job to report progress',
    intake: 'Taking in the recording',
    proofread: 'Proofreading the subtitles',
    retime: 'Timing the subtitles to the speech',
    select: 'Choosing fragments',
    review: 'Getting fragments ready for review',
    cut: 'Cutting fragments',
    cut_render: 'Rendering the videos',
    picture_check: 'Checking the picture',
    on_screen_text: 'Writing on-screen texts',
    metadata: 'Writing titles and descriptions',
    thumbnail: 'Making thumbnails',
    upload: 'Uploading to YouTube',
    crosslinks: 'Linking the videos',
    package: 'Packing up',
    publish: 'Publishing',
    report: 'Writing the report',
    preview: 'Making a preview',
    render_text: 'Rendering the video',
    mastering: 'Adjusting the video’s loudness',
    transcribe: 'Transcribing the speech',
    verify_recording: 'Checking the recording',
    exact_captions: 'Refining the subtitle timings',
    extras: 'Preparing the tools',
  },
}

/** "~2 мин" — what is left, as the person reads it; undefined while it is still unknown. */
export function etaText(words: DirectorLang, seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) {
    return words === 'ru' ? 'считаю время' : 'estimating'
  }

  if (seconds < 60) {
    const s = Math.max(Math.round(seconds), 1)

    return words === 'ru' ? `ещё ~${s} с` : `~${s} s left`
  }
  const minutes = Math.round(seconds / 60)

  return words === 'ru' ? `ещё ~${minutes} мин` : `~${minutes} min left`
}

/** Surface and text anchors for make-colors, from the background through the raised surfaces. */
function room(surface: string, panel: string, raised: string, popover: string | null, ink: string, soft: string, muted: string) {
  return { gray: { anchors: {
    'surface-0': surface, 'surface-1': panel, 'surface-2': raised, ...(popover === null ? {} : { 'surface-3': popover }),
    'text-primary': ink, 'text-secondary': soft, 'text-muted': muted,
  } } }
}

/** Filled controls, their hover state and the role's standalone text need separate contrast. */
function controls(seed: string, fill: string, hover: string, text: string, textStop: number, fillShade = 450) {
  return { seed, fillShade, stops: { [fillShade]: fill, [fillShade === 450 ? 400 : 250]: hover, [textStop]: text } }
}

function lookInput(
  name: string, accent: string, accentHover: string, darkAccent: readonly [string, string, string],
  light: ReturnType<typeof room>, dark: ReturnType<typeof room>,
) {
  return { accent, input: {
    label: `Elsa's room · ${name}`,
    light: {
      ...light,
      roles: {
        accent: controls(accent, accent, accentHover, accent, 600),
        danger: controls('#b2294c', '#ab2848', '#a32c50', '#a32849', 600),
        success: controls('#287750', '#25744d', '#286d49', '#21613f', 600),
        warning: controls('#748811', '#c1b927', '#b4ac22', '#545409', 600, 200),
        pro: controls('#6d4f94', '#695097', '#624986', '#695097', 600),
      },
      git: {
        added: '#22663f', removed: '#ae3155', modified: '#475b9b', merged: '#5f4691',
        closed: '#a62b45', conflicting: '#683d92', draft: '#525b65',
      },
    },
    dark: {
      // The bright endpoints keep borders and shortcut labels legible on raised surfaces.
      gray: { ...dark.gray, stops: { 0: '#ffffff', 300: '#dbe4f0' } },
      roles: {
        accent: controls(accent, ...darkAccent, 300),
        danger: controls('#b2294c', '#e17d9a', '#ee9cb4', '#ffc2d1', 300),
        success: controls('#287750', '#67bb91', '#81cda8', '#b5efcd', 400),
        warning: controls('#748811', '#bdb63b', '#d0c958', '#f3eeae', 300, 200),
        pro: controls('#6d4f94', '#ae92d7', '#bca5e2', '#dfc8ff', 300),
      },
      git: {
        added: '#b5efd0', removed: '#ffbed3', modified: '#cce0ff', merged: '#e6d6ff',
        closed: '#fac0d0', conflicting: '#e6d6ff', draft: '#d6e0ec',
      },
    },
  } }
}

export const LOOK_IDS = ['blue', 'mint', 'lavender', 'gray', 'peach', 'rose', 'lemon', 'day'] as const
export type LookId = (typeof LOOK_IDS)[number]
export const DEFAULT_LOOK: LookId = 'blue'

export function isLook(value: unknown): value is LookId {
  return LOOK_IDS.some(id => id === value)
}

/** Elsa's four fixed looks. The band and welcome splash stay pastel in either mode. */
export const LOOKS = {
  blue: {
    name: { ru: 'Голубой', en: 'Light blue' },
    band: { from: 195, to: 218, saturation: 0.85, ink: '#172f49', soft: '#34546f', edge: '#427aa7' },
    splash: {
      sky: '#f4faff', paper: '#d9efff', glow: '#c5e5ff', shade: '#7baed7', sparkle: '#ffffff',
      film: '#244767', clapper: '#193b5a', stripe: '#f1f9ff', title: '#d4ebff',
      ink: '#18395a', soft: '#315673',
      pictures: ['#85c9f6', '#afe1fa', '#a7bdf5', '#8abce9', '#a1dce8', '#b9dafa', '#8ea9e6', '#a9d1ff'],
    },
    panel: {
      swatch: '#c6e5fc',
      light: { surface: '#edf7ff', panel: '#f8fcff', text: '#172e47', muted: '#405e7d', border: '#93b9d7', accent: '#205e94' },
      dark: { surface: '#293f57', panel: '#334c65', text: '#f0f7ff', muted: '#d3e4f3', border: '#708fae', accent: '#a8d4ff' },
    },
    ...lookInput('Light blue', '#23659a', '#1a5388', ['#588fc7', '#5c91c9', '#b7dcff'],
      room('#edf7ff', '#f4faff', '#f8fcff', null, '#070b11', '#344f6a', '#495e75'),
      room('#132136', '#16263d', '#19283f', '#1a2941', '#ffffff', '#e4effa', '#d0dfed')),
  },
  mint: {
    name: { ru: 'Мятный', en: 'Mint' },
    band: { from: 145, to: 170, saturation: 0.63, ink: '#173b31', soft: '#37594d', edge: '#408473' },
    splash: {
      sky: '#f3fffa', paper: '#d8f7e9', glow: '#c3f0d9', shade: '#73b9a5', sparkle: '#ffffff',
      film: '#255245', clapper: '#193e35', stripe: '#effff8', title: '#cff5e6',
      ink: '#1b4237', soft: '#34594c',
      pictures: ['#89dcb6', '#aaecd8', '#a8dfa1', '#96dcce', '#bdebc4', '#94d5b8', '#86cfca', '#b3f2d6'],
    },
    panel: {
      swatch: '#c3ecd9',
      light: { surface: '#eefaf5', panel: '#f8fefa', text: '#193e32', muted: '#42685a', border: '#93c4b1', accent: '#176747' },
      dark: { surface: '#29463e', panel: '#33574c', text: '#effcf7', muted: '#cfe8de', border: '#709d8e', accent: '#a2e2c8' },
    },
    ...lookInput('Mint', '#216c58', '#176047', ['#579278', '#5c937a', '#bbebd9'],
      room('#edf9f3', '#f4fcf8', '#f9fefa', null, '#070d09', '#38534b', '#4b6259'),
      room('#17251f', '#1a2a24', '#1f2e27', '#213027', '#ffffff', '#e2f2eb', '#ccdfd7')),
  },
  lavender: {
    name: { ru: 'Лавандовый', en: 'Lavender' },
    band: { from: 248, to: 276, saturation: 0.71, ink: '#322653', soft: '#574771', edge: '#7864a9' },
    splash: {
      sky: '#faf7ff', paper: '#ebe1fc', glow: '#dfccff', shade: '#ae93d5', sparkle: '#ffffff',
      film: '#4b396c', clapper: '#382853', stripe: '#fbf6ff', title: '#eee1ff',
      ink: '#3f2b61', soft: '#5a4778',
      pictures: ['#cdb7f2', '#b9b5ed', '#d6b8f4', '#b8a2e0', '#dcbfef', '#b7c2f2', '#c6aeed', '#e4d0fa'],
    },
    panel: {
      swatch: '#e5d4fa',
      light: { surface: '#f6f1ff', panel: '#fcf9ff', text: '#33284a', muted: '#645579', border: '#b4a0cf', accent: '#664297' },
      dark: { surface: '#403453', panel: '#4c3e63', text: '#f7f0ff', muted: '#e1d3f0', border: '#9680b1', accent: '#e0c3ff' },
    },
    ...lookInput('Lavender', '#67519e', '#59438f', ['#9079c6', '#947cc9', '#dfd0ff'],
      room('#f5f0fc', '#f9f5fe', '#fcf9ff', null, '#0b0711', '#4d4364', '#625775'),
      room('#261d34', '#2a2239', '#2e263e', '#312841', '#ffffff', '#eee7fa', '#ddd1f0')),
  },
  gray: {
    name: { ru: 'Серый', en: 'Gray' },
    band: { from: 205, to: 231, saturation: 0.12, ink: '#27323c', soft: '#475460', edge: '#687989' },
    splash: {
      sky: '#f7f9fb', paper: '#e1e7ec', glow: '#d3dce5', shade: '#98a6b3', sparkle: '#ffffff',
      film: '#3d4b58', clapper: '#2c3742', stripe: '#f6f8fb', title: '#e3eaf0',
      ink: '#2e3b47', soft: '#4c5a67',
      pictures: ['#b7c6d2', '#c8d2dc', '#a9bac8', '#c0cad5', '#c5d0da', '#b0bfcb', '#a6b5c4', '#d5dce4'],
    },
    panel: {
      swatch: '#dce1e6',
      light: { surface: '#f1f4f6', panel: '#fafbfc', text: '#263039', muted: '#555f69', border: '#a5afb9', accent: '#4b5966' },
      dark: { surface: '#373f48', panel: '#444d58', text: '#f4f6f8', muted: '#e0e5e9', border: '#8493a2', accent: '#cdd7df' },
    },
    ...lookInput('Gray', '#515e6b', '#46535f', ['#808a98', '#828d9a', '#dce5ee'],
      room('#f1f4f7', '#f6f8fa', '#fafbfc', null, '#0b0c0d', '#44505d', '#565f6a'),
      room('#232831', '#262c35', '#292f37', '#2a3038', '#ffffff', '#e8eef4', '#d4dde6')),
  },
  // The pastel looks below stay light even when the Mac is in dark mode (owner, 2026-12-09:
  // "only programmers work in dark"): their theme sets overrideColorScheme 'light' (ALWAYS_LIGHT).
  peach: {
    name: { ru: 'Персиковый', en: 'Peach' },
    band: { from: 14, to: 34, saturation: 0.85, ink: '#4a2a1c', soft: '#6e4636', edge: '#a0532e' },
    splash: {
      sky: '#fff8f3', paper: '#ffe6d8', glow: '#ffd8c4', shade: '#e0a181', sparkle: '#ffffff',
      film: '#6b3a26', clapper: '#552c1c', stripe: '#fff6f0', title: '#ffe3d3',
      ink: '#5a3020', soft: '#7a4c39',
      pictures: ['#f9c3a6', '#ffd5bd', '#f5b49a', '#fbd0b0', '#f7bfa1', '#ffe0cc', '#f2ad8e', '#fdcbb2'],
    },
    panel: {
      swatch: '#ffd9c6',
      light: { surface: '#fff4ee', panel: '#fffaf7', text: '#3a2218', muted: '#6e4c3d', border: '#e0ad94', accent: '#a34c25' },
      dark: { surface: '#fff4ee', panel: '#fffaf7', text: '#3a2218', muted: '#6e4c3d', border: '#e0ad94', accent: '#a34c25' },
    },
    ...lookInput('Peach', '#93421e', '#7e3818', ['#d9885f', '#dd8d64', '#ffd7c2'],
      room('#fff3ec', '#fff8f4', '#fffbf8', null, '#1f0f08', '#523429', '#5f4339'),
      room('#fff3ec', '#fff8f4', '#fffbf8', null, '#1f0f08', '#523429', '#5f4339')),
  },
  rose: {
    name: { ru: 'Розовый', en: 'Rose' },
    band: { from: 328, to: 350, saturation: 0.7, ink: '#4a2232', soft: '#6f4556', edge: '#a04a6c' },
    splash: {
      sky: '#fff7fa', paper: '#fbe1ea', glow: '#f8d0de', shade: '#d896ae', sparkle: '#ffffff',
      film: '#6a3247', clapper: '#542436', stripe: '#fff5f8', title: '#fbe0e9',
      ink: '#58293b', soft: '#784b5c',
      pictures: ['#f4b8cc', '#f9cfdc', '#eeaec4', '#f6c4d4', '#f1bcd0', '#fcdbe5', '#e9a5bd', '#f8c9d8'],
    },
    panel: {
      swatch: '#f8d3e0',
      light: { surface: '#fdf1f5', panel: '#fff8fa', text: '#3d1f2a', muted: '#6e4a58', border: '#dba6b9', accent: '#9c355c' },
      dark: { surface: '#fdf1f5', panel: '#fff8fa', text: '#3d1f2a', muted: '#6e4a58', border: '#dba6b9', accent: '#9c355c' },
    },
    ...lookInput('Rose', '#9c355c', '#882d50', ['#d47b9b', '#d880a0', '#ffd2e1'],
      room('#fdf0f4', '#fff7f9', '#fffafc', null, '#1e0a12', '#50323e', '#5e424e'),
      room('#fdf0f4', '#fff7f9', '#fffafc', null, '#1e0a12', '#50323e', '#5e424e')),
  },
  lemon: {
    name: { ru: 'Лимонный', en: 'Lemon' },
    band: { from: 44, to: 60, saturation: 0.85, ink: '#3e3510', soft: '#625630', edge: '#7d6912' },
    splash: {
      sky: '#fffdf2', paper: '#fdf3c4', glow: '#fbecaa', shade: '#d8c26a', sparkle: '#ffffff',
      film: '#5c4f18', clapper: '#463b10', stripe: '#fffcec', title: '#fcf1c0',
      ink: '#4a3f12', soft: '#6a5e32',
      pictures: ['#f5e48c', '#faefb2', '#efdc7c', '#f8e9a0', '#f2e192', '#fdf4c6', '#ead576', '#f7e7a6'],
    },
    panel: {
      swatch: '#fbefb0',
      light: { surface: '#fffbea', panel: '#fffdf5', text: '#2f2a12', muted: '#5f5734', border: '#d6c584', accent: '#735800' },
      dark: { surface: '#fffbea', panel: '#fffdf5', text: '#2f2a12', muted: '#5f5734', border: '#d6c584', accent: '#735800' },
    },
    ...lookInput('Lemon', '#735800', '#614a00', ['#c9a93a', '#cdad3f', '#fff0b3'],
      room('#fffbe8', '#fffdf3', '#fffef8', null, '#141206', '#433d22', '#524b31'),
      room('#fffbe8', '#fffdf3', '#fffef8', null, '#141206', '#433d22', '#524b31')),
  },
  day: {
    name: { ru: 'Светлый', en: 'Daylight' },
    band: { from: 192, to: 214, saturation: 0.45, ink: '#1f3346', soft: '#3f566b', edge: '#4d7698' },
    splash: {
      sky: '#f8fbfd', paper: '#e6eff7', glow: '#d8e6f2', shade: '#9ab6cf', sparkle: '#ffffff',
      film: '#2e4458', clapper: '#213547', stripe: '#f6f9fc', title: '#e4edf6',
      ink: '#253a4e', soft: '#435a6f',
      pictures: ['#c3d8ea', '#d6e5f2', '#b7cfe4', '#cfe0ee', '#bed4e7', '#e0ecf6', '#adc7df', '#d2e2f0'],
    },
    panel: {
      swatch: '#e3eef7',
      light: { surface: '#f5f9fc', panel: '#fcfdfe', text: '#1d2a36', muted: '#4a5c6d', border: '#a9bfd2', accent: '#2a6496' },
      dark: { surface: '#f5f9fc', panel: '#fcfdfe', text: '#1d2a36', muted: '#4a5c6d', border: '#a9bfd2', accent: '#2a6496' },
    },
    ...lookInput('Daylight', '#2a6496', '#235683', ['#6c9fcc', '#71a3d0', '#cfe4f7'],
      room('#f5f9fc', '#fbfdfe', '#fdfeff', null, '#0a1118', '#354554', '#455665'),
      room('#f5f9fc', '#fbfdfe', '#fdfeff', null, '#0a1118', '#354554', '#455665')),
  },
} as const

/** Looks that stay light in dark mode too: their theme overrides the colour scheme to light. */
export const ALWAYS_LIGHT: ReadonlySet<LookId> = new Set<LookId>(['peach', 'rose', 'lemon', 'day'])

/** The darkest gray of an always-light look: without it switches and strong borders fall just
 *  under the contrast bar on these very light pages. Tinted near-black, one per look. */
const DARKEST: Partial<Record<LookId, string>> = {
  peach: '#0d0603', rose: '#0d0408', lemon: '#090802', day: '#04080c',
}

/** What `makeColors` gets for a look: an always-light look gives its light half alone. */
export function lookColorsInput(look: LookId) {
  const input = LOOKS[look].input
  if (!ALWAYS_LIGHT.has(look)) return input
  const light = { ...input.light, gray: { ...input.light.gray, stops: { 900: DARKEST[look] as string } } }
  return { label: input.label, light, only: 'light' as const }
}

/**
 * The commands and skills of this plugin that are a conversation with the director. The
 * technical ones (doctor, learn, judge) are not: they neither call her nor send her away.
 */
export const STAGE_COMMANDS: readonly string[] = [
  'start',
  'run',
  'review',
  'approve',
  'status',
  'help',
  'connect',
  'pipeline',
]

/** The heading the contract page opens with: how a note names it to the model. */
export const CONTRACT_TITLE = 'Editing director — the contract'

/** Put before the contract where it is handed to the model inside a command's or skill's text. */
export const CONTRACT_LEAD =
  'The editing director (Elsa) is on stage in this conversation. The page below is the contract: who ' +
  'you are while you talk with the person here. It is not a task and needs no acknowledgement; ' +
  'follow it together with the instructions above.'

/** Told to the model when the director comes back in a conversation that already has the contract. */
export const BACK_NOTE =
  `The editing director is back on stage: the page "${CONTRACT_TITLE}" given earlier in this ` +
  'conversation applies again.'

/** Told to the model when the person sends the director away. */
export const LEFT_NOTE =
  'The person asked the editing director to leave (the Leave button or /director-off). From now ' +
  `on answer as plain Claude: drop the director's voice and the page "${CONTRACT_TITLE}". The ` +
  "plugin's engine rules and gates are unchanged. The director returns when the person runs " +
  '/director or a command of the ai-movie-company plugin.'

/** Told to the model when the environment switch holds the persona off. */
export const SWITCHED_OFF_NOTE =
  'The editing director is switched off here (AI_MOVIE_COMPANY_DIRECTOR=off): do not read ' +
  'persona/contract.md and do not speak as the director; answer in a plain neutral voice.'

/** Told to the model when the person calls the director with /director, no job named yet. */
export const CALLED_NOTE =
  'The person called the editing director with /director and has not said what they want yet. ' +
  'On their next message, answer as the director.'

/** What /elsa prints while the guided start is queued. */
export const ELSA_TEXT: Record<DirectorLang, string> = {
  ru: 'Эльза выходит на сцену…',
  en: 'Elsa is coming on stage…',
}

/**
 * Told to the model when a message calls Elsa by name or accepts an installer prompt:
 * the person means the plugin's guided start.
 */
export const NAME_CALL_NOTE =
  'The person called the editing director by name: they want to start working with her. Begin the ' +
  'guided start right now: invoke the Skill tool with skill "ai-movie-company:start" (no arguments) ' +
  'and follow it. Greet the person inside that start; do not answer the greeting separately first.'

/** Sent as a prompt when /elsa cannot queue the start command itself. */
export const START_FALLBACK =
  'The person typed /elsa: start working with the editing director. Invoke the Skill tool with skill ' +
  '"ai-movie-company:start" (no arguments) and follow it.'

/** Greetings that may stand beside the name in a message that only calls her. */
const GREETINGS: readonly string[] = [
  'привет',
  'приветик',
  'здравствуй',
  'здравствуйте',
  'добрый день',
  'доброе утро',
  'добрый вечер',
  'салют',
  'хай',
  'эй',
  'hi',
  'hello',
  'hey',
  'good morning',
  'good afternoon',
  'good evening',
]

/** The spellings of the name a message may call her by. */
const NAMES: readonly string[] = ['эльза', 'эльзочка', 'elsa']

/** The RESTART drafts printed by install.sh, without the keystroke hint. */
const INSTALLER_CALLS: readonly string[] = [
  'Эльза, привет! Плагин установлен — начнём.',
  'Эльза, плагин обновился — продолжим мой проект с того места, где остановились.',
  "Elsa, hi! The plugin is installed. Let's start.",
  "Elsa, the plugin is updated. Let's go on with my project from where we stopped.",
]
const INSTALLER_ENTER_HINTS: readonly string[] = [
  '(👉 Нажмите Enter, чтобы отправить)',
  '(👉 Press Enter to send)',
]

function nameCallWords(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\p{L}\s]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ')
}

/**
 * Whether a message calls Elsa for guided start: just her name and an optional greeting, or one
 * of the installer's own restart drafts. Ignore case and punctuation, but not extra words.
 */
export function isNameCall(text: string): boolean {
  const words = nameCallWords(text)
  if (INSTALLER_CALLS.some(call =>
    words === nameCallWords(call) ||
    INSTALLER_ENTER_HINTS.some(hint => words === nameCallWords(`${call} ${hint}`)),
  )) {
    return true
  }

  if (words === '' || words.length > 40) {
    return false
  }

  return NAMES.some(
    name =>
      words === name ||
      GREETINGS.some(greeting => words === `${greeting} ${name}` || words === `${name} ${greeting}`),
  )
}

/** The bar's words for a turn that runs before its first tool call. */
export const THINKING: Record<DirectorLang, string> = {
  ru: 'Думаю',
  en: 'Thinking',
}

/** "Шаг 2 из 5: Рендерю ролик" — the model's task list on the bar. */
export function stepOfText(words: DirectorLang, step: number, total: number, task: string): string {
  return words === 'ru' ? `Шаг ${step} из ${total}: ${task}` : `Step ${step} of ${total}: ${task}`
}

/** "идёт 1:05" — how long the running turn has gone on, as the bar shows it. */
export function elapsedText(words: DirectorLang, ms: number): string {
  const total = Math.max(Math.floor(ms / 1000), 0)
  const minutes = Math.floor(total / 60)
  const seconds = String(total % 60).padStart(2, '0')

  return words === 'ru' ? `идёт ${minutes}:${seconds}` : `${minutes}:${seconds} so far`
}

/** "1:42" — a running clock, minutes and seconds, as the live bar shows it. */
export function clockText(ms: number): string {
  const total = Math.max(Math.floor(ms / 1000), 0)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = String(total % 60).padStart(2, '0')

  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`
}

// The progress bar under the working line (owner, LESSONS 9.9 and field lesson 2026-12-05: a
// timer alone for six minutes is not calming; a bar that visibly moves is).

/** A step shorter than this gets no bar: the line and its clock are enough. */
export const ESTIMATE_AFTER_MS = 5000
/** How long a step is assumed to take when nothing says more. */
export const ESTIMATE_DEFAULT_MS = 180_000
/** An estimated bar never passes this until the step ends. */
export const ESTIMATE_CAP = 0.9

/**
 * The share an estimated bar shows after `elapsedMs` of a step expected to take `expectedMs`:
 * quick at first, slower later, creeping towards ESTIMATE_CAP and never reaching it (about 78% at
 * the expected time, 88% at twice it).
 */
export function estimatedFraction(elapsedMs: number, expectedMs: number = ESTIMATE_DEFAULT_MS): number {
  if (!Number.isFinite(elapsedMs) || elapsedMs <= 0) {
    return 0
  }
  const expected = Number.isFinite(expectedMs) && expectedMs > 0 ? expectedMs : ESTIMATE_DEFAULT_MS

  return Math.min(ESTIMATE_CAP * (1 - Math.exp((-2 * elapsedMs) / expected)), ESTIMATE_CAP)
}


/**
 * The cells of a bar `width` wide at `fraction`: [lit, track]. The lit part ends in a partial cell;
 * both parts together are always `width` cells. Below 1 the last cell stays dark: full only at exactly 1.
 */
export function barCells(fraction: number, width: number): [string, string] {
  const share = Number.isFinite(fraction) ? Math.min(Math.max(fraction, 0), 1) : 0
  // Whole cells only: a partial block (▏…▉) is drawn flush left in its cell and leaves a gap
  // before the track in Desktop's font (VM check 2026-12-06).
  const whole = share >= 1 ? width : Math.min(Math.floor(share * width), width - 1)

  return ['█'.repeat(whole), '━'.repeat(width - whole)]
}

/** «4 из 10 · ещё ~2 мин» — the position of Elsa's own loop, with the time left when known. */
export function ownProgressText(words: DirectorLang, done: number, total: number, etaS: number | null): string {
  const count = words === 'ru' ? `${done} из ${total}` : `${done} of ${total}`

  return etaS === null || !Number.isFinite(etaS) ? count : `${count} · ${etaText(words, etaS)}`
}

/** «Эльза думает» — a turn runs and no tool or task says more. */
export const THINKING_LIVE: Record<DirectorLang, string> = {
  ru: 'Эльза думает',
  en: 'Elsa is thinking',
}

/**
 * Plain words for a tool call that carries no words of its own. The band showed raw tool names
 * («AskUserQuestion 3:13», «ai-movie-company:start 2:41») — clean-Mac test 2026-12-04, C3.
 */
export const TOOL_WORDS: Record<DirectorLang, {
  ask: string
  working: string
  reading: (name: string) => string
  writing: (name: string) => string
  service: (name: string) => string
}> = {
  ru: {
    ask: 'Эльза ждёт вашего ответа',
    working: 'Эльза работает',
    reading: name => `Эльза читает ${name}`,
    writing: name => `Эльза пишет ${name}`,
    service: name => `Эльза работает с ${name}`,
  },
  en: {
    ask: 'Elsa is waiting for your answer',
    working: 'Elsa is working',
    reading: name => `Elsa is reading ${name}`,
    writing: name => `Elsa is writing ${name}`,
    service: name => `Elsa is working with ${name}`,
  },
}

/** «Эльза работает в фоне: 2 задачи» — her turn ended, work she started still runs. */
export function backgroundText(words: DirectorLang, count: number): string {
  if (words === 'en') {
    return `Elsa is working in the background: ${count} ${count === 1 ? 'task' : 'tasks'}`
  }
  const tens = count % 100
  const ones = count % 10
  const noun =
    tens >= 11 && tens <= 14 ? 'задач' : ones === 1 ? 'задача' : ones >= 2 && ones <= 4 ? 'задачи' : 'задач'

  return `Эльза работает в фоне: ${count} ${noun}`
}

export const BACK_OPTION = {
  en: { label: '← Back', description: 'Back to the previous question' },
  ru: { label: '← Назад', description: 'Вернуться к прошлому вопросу' },
} as const

/** The document pane: the buttons it shows when the model names none (approve first). */
export const DOC_BUTTONS: Record<DirectorLang, readonly string[]> = {
  ru: ['Утверждаю', 'Хочу поправить'],
  en: ['I approve', 'I want changes'],
}

/** The one large line at the top of the document pane: what to do, and where the button is. */
export function docInstructionText(words: DirectorLang, approve: string): string {
  return words === 'ru'
    ? `Прочитайте и нажмите «${approve}» внизу`
    : `Read it and press "${approve}" at the bottom`
}

/** The line that takes the buttons' place once one was pressed. */
export function docSentText(words: DirectorLang, label: string): string {
  return words === 'ru' ? `Отправлено: «${label}»` : `Sent: "${label}"`
}

/** The pane's body before any document was shown (a pane reopened by the person). */
export const DOC_EMPTY: Record<DirectorLang, string> = {
  ru: 'Здесь появится документ, который нужно прочитать.',
  en: 'A document to read will appear here.',
}

/**
 * The action card: a hand step the person does outside the chat (quit and reopen Claude, close
 * CapCut, open a site, copy a key). Plain chat text is not enough for those: a novice quit her
 * browser when told to quit Claude with a key combination. The card frames the one action, names the look-alike not
 * to touch, and asks whether it is clear before anything else happens.
 */
export const ACTION_MARK: Record<DirectorLang, string> = {
  ru: '👉 ОДНО ДЕЙСТВИЕ',
  en: '👉 ONE ACTION',
}

/** The check under every action card, before its buttons. */
export const ACTION_CHECK: Record<DirectorLang, string> = {
  ru: 'Вы поняли, что нужно сделать именно это?',
  en: 'Is it clear that this, and only this, is what to do?',
}

/**
 * The button the mod adds after the model's own (which name the action, e.g. «Понятно: копирую
 * ключ»): the way to say the step is not clear is always there.
 */
export const ACTION_UNCLEAR: Record<DirectorLang, string> = {
  ru: 'Не понял(а), покажите',
  en: 'Not clear, show me',
}

/** The mark before the look-alike the person must not touch. */
export const ACTION_NOT_MARK = '❌'

/** The line a restart card adds: the person will be met when Claude opens again. */
export const ACTION_RESTART_NOTE: Record<DirectorLang, string> = {
  ru: 'Когда снова откроете Claude, я встречу вас здесь — нажмите «Продолжить».',
  en: 'When you open Claude again I will meet you here: press "Continue".',
}

/** The welcome-back card after a restart the director asked for. */
export const WELCOME_BACK: Record<DirectorLang, string> = {
  ru: 'С возвращением! Мы остановились здесь:',
  en: 'Welcome back! We stopped here:',
}

/** The welcome-back card's one button. */
export const CONTINUE: Record<DirectorLang, string> = {
  ru: 'Продолжить',
  en: 'Continue',
}

/** What the welcome-back card's button sends as the person's message. */
export function continueText(words: DirectorLang, title: string): string {
  return words === 'ru' ? `Эльза, продолжаем: ${title}` : `Elsa, let's continue: ${title}`
}

/**
 * Told to the model beside the first message after the welcome-back card (its button, or anything
 * the person types instead): the person came back after the restart the director asked for.
 */
export function resumeNote(title: string, how: string): string {
  return (
    `The person has reopened Claude after the hand step you asked of them before the restart: «${title}» ` +
    `(${how}). The welcome-back card met them, and this message is their first one since. Continue the ` +
    'work from exactly that place, in the director\'s voice. If this conversation does not show the work in ' +
    'progress (a new conversation), find the job\'s state first (the plugin\'s status skill) and do not make ' +
    'the person repeat what they already did.'
  )
}

/** The pane's small form (a desktop widget): where to look. */
export const DOC_GLANCE: Record<DirectorLang, string> = {
  ru: 'Разверните панель, чтобы прочитать и ответить',
  en: 'Expand the pane to read and answer',
}

// ---- The channel to the person: messages from the authors, a newer version, auto-update ----

/** The dismiss button of a notice above the prompt. */
export const NOTICE_DISMISS: Record<DirectorLang, string> = {
  ru: 'Понятно',
  en: 'Got it',
}

export function updateOfferText(words: DirectorLang, version: string): string {
  return words === 'ru' ? `Доступна версия ${version}` : `Version ${version} is available`
}

export const UPDATE_INSTALL: Record<DirectorLang, string> = { ru: 'Установить', en: 'Install' }
export const UPDATE_LATER: Record<DirectorLang, string> = { ru: 'Не сейчас', en: 'Not now' }

export function updateInstallError(words: DirectorLang, reason: string): string {
  switch (reason) {
    case 'busy':
      return words === 'ru' ? 'Обновление подождёт, пока закончится работа.' : 'The update can wait until work finishes.'
    case 'blocked':
      return words === 'ru' ? 'Claude заблокировал обновление.' : 'Claude blocked the update.'
    case 'claude':
      return words === 'ru' ? 'Не удалось найти Claude Code.' : 'Claude Code was not found.'
    case 'git':
      return words === 'ru' ? 'Не удалось найти Git.' : 'Git is not available.'
    case 'offline':
      return words === 'ru' ? 'Не удалось связаться с магазином плагинов.' : 'The plugin store could not be reached.'
    case 'timeout':
      return words === 'ru' ? 'Магазин или Claude не ответили вовремя.' : 'The plugin update timed out.'
    case 'unverified':
      return words === 'ru' ? 'Не удалось подтвердить, что новая версия установлена.'
        : 'Claude did not leave a verified new plugin version on disk.'
    default:
      return words === 'ru' ? 'Не удалось установить обновление.' : 'The plugin update could not be completed.'
  }
}

/**
 * A newer version was downloaded by an update: it loads when Claude starts again. Never a key
 * combination: ⌘Q quits whatever app is in front (a tester quit her browser that way). Elsa restarts
 * Claude herself (`vp app restart-claude`) when the person presses RESTART_NOW.
 */
export function updateReadyText(words: DirectorLang, version: string): string {
  // `version` is the new release's whole line (releaseLabel): version, stage, build, time.
  return words === 'ru'
    ? `Вышла новая версия ${version}. Она заработает после перезапуска Claude — я перезапущу сама, нажмите кнопку ниже`
    : `Version ${version} is out. It starts working once Claude restarts — I will restart it myself, press the button below`
}

/** The update notice's buttons: restart now (Elsa does it), or later. */
export const RESTART_NOW: Record<DirectorLang, string> = {
  ru: 'Перезапустить Claude',
  en: 'Restart Claude',
}
export const RESTART_LATER: Record<DirectorLang, string> = {
  ru: 'Позже',
  en: 'Later',
}

/** Told to the model beside the person's «Перезапустить Claude» on the update notice. */
export function restartAskNote(version: string): string {
  return (
    `The person pressed «Перезапустить Claude» on the notice that version ${version} of the plugin is ` +
    'downloaded and loads when Claude restarts. Restart Claude for them now: run `vp app restart-claude ' +
    '--reason update --json` through the plugin\'s scripts/vp. It refuses while a render, upload or ' +
    'generation runs: then say so in one line and offer to restart once it is done. Never tell the person ' +
    'to quit Claude by hand or with a key combination. Before it runs, say in one line that Claude will ' +
    'close and open again by itself in a few seconds and that you will continue from this place.'
  )
}

/** The auto-update reminder (after «Не сейчас»), with its two buttons. */
export const REMINDER_TEXT: Record<DirectorLang, string> = {
  ru: 'Новые возможности выходят часто — включите автообновление, и они будут приходить сами.',
  en: 'New features come out often — turn on auto-update and they will arrive by themselves.',
}
export const REMINDER_ON: Record<DirectorLang, string> = {
  ru: 'Включить автообновление',
  en: 'Turn on auto-update',
}
export const REMINDER_LATER: Record<DirectorLang, string> = {
  ru: 'Не сейчас',
  en: 'Not now',
}
