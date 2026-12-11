(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const str = value => typeof value === 'string' ? value : '';
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const pin = byId('pin');
  const looks = byId('looks');
  const lookRadios = [...looks.querySelectorAll('input[type="radio"]')];
  const validLook = value => ['blue', 'mint', 'lavender', 'gray', 'peach', 'rose', 'lemon', 'day'].includes(value);
  const scope = byId('chat-scope');
  const history = byId('chat-history');
  const newChat = byId('chat-new');
  const log = byId('chat-log');
  const chatText = byId('chat-text');
  const send = byId('chat-send');
  const composer = byId('chat-form');
  const chatStatus = byId('chat-status');
  const chatError = byId('chat-error');
  const feedbackButton = byId('send-feedback');
  const feedbackBox = byId('chat-feedback');
  const feedbackIntro = byId('chat-feedback-intro');
  const words = {
    en: {
      loadingHistory: 'Loading history…', waiting: 'Waiting for a reply…', loadingChat: 'Loading chat…',
      chooseChat: 'Choose a chat or start a new one.', emptyHistory: 'No chats yet.',
      noChat: 'No chat selected', untitled: 'Untitled', current: 'Current chat', newChat: 'New chat',
      feedbackChat: 'Feedback',
      connectFailed: 'Could not connect to the chat.', actionFailed: 'Could not complete the action.',
      loadingProjects: 'Loading projects…', noProjects: 'No projects yet. Start one with Elsa in the chat.',
      projectsFailed: 'Could not read your projects.', projectFailed: 'Could not read this project.',
      projectsOffline: 'The panel lost its connection to the chat. What you see may be out of date.',
      telegramPaused: 'Telegram paused: accept the new terms',
      loadingCases: 'Loading cases…', casesFailed: 'Could not read the cases.',
      casesLater: 'Cases will appear after Elsa is updated.',
      caseLater: 'The details of this case will appear after Elsa is updated.',
      ch_beta: 'beta', ch_stable: 'stable', ifMissing: 'If you don’t have it: ', approve: 'you approve',
      caseVersion: (version, channel) => `Version ${version}, ${channel}`, caseFor: 'For: ',
      caseChange: (version, date) => `What is new in ${version}${date ? ` (${date})` : ''}: `,
      recording: 'Recording', text: 'Text', s_work: 'in work', s_waiting: 'waiting for you', s_failed: 'stopped by an error',
      s_done: 'done', s_missing: 'folder not found', s_unknown: 'no steps recorded', untitledProject: 'Untitled project',
      projectsCount: n => `Projects: ${n}`, projectsMore: n => `${n} more below ↓`,
      missingNote: 'The folder is not there. It was moved or deleted, or its disk is not connected.',
      unknownNote: 'Elsa does not record steps for this project. Ask her in the chat.',
      stopped: 'Now: ', waitsYou: 'Waiting for you: ', steps: (done, total) => `Done: ${done} of ${total}`,
      p_done: 'done', p_current: 'now', p_waiting: 'waiting for you', p_todo: 'left', p_failed: 'error',
      noTodo: 'Nothing yet. Tell Elsa what you want to do later.', todoBad: 'Part of this list could not be read.',
      sending: 'Sending to the chat…', sent: 'Sent to the chat. Elsa will answer there.',
      notSent: 'Could not send it. Copy this text into the chat:',
      unsure: 'No answer yet. If the message is not in the chat, copy this text there:',
      user: 'You', assistant: 'Elsa', system: 'System', error: 'Error', message: 'Message',
      n_checking: 'Checking…', n_turningOn: 'Turning on… macOS will show a small “Elsa” box in the top right corner. Point at it with the mouse, click Options, then Allow.',
      n_turningOff: 'Turning off…', n_offline: 'The panel lost its connection to the chat.',
      n_unconfirmed: 'Not confirmed yet. Elsa will try again later.',
      n_off_unconfirmed: 'Off on this Mac. Elsa could not tell her server yet.',
      n_terms: 'Not available: the terms you accepted do not include notifications.',
      n_consent: 'Not available: Elsa could not check which terms you accepted.',
      n_macos: 'Works only on a Mac.',
      n_denied: 'macOS does not let Elsa show notifications. Allow them in System Settings → Notifications → Elsa.',
      n_permission: 'macOS could not ask for permission. Try again.',
      n_timeout: 'macOS did not answer in time. Open System Settings → Notifications → Elsa and turn on Allow notifications, then flip this switch again.',
      n_register: 'macOS could not turn on notifications for Elsa. Try again.',
      n_service: 'Elsa’s server did not answer. Try again later.',
      n_app: 'This copy of the Elsa app cannot show notifications.',
      n_data: 'Elsa’s notification settings file is damaged.',
      n_failed: 'Could not change notifications. Try again.',
      n_engine: 'Will be available once Elsa is set up on this Mac.',
      n_unreadable: 'Could not check notifications.',
      c_checking: 'Checking…', c_saving: 'Saving…', c_inactive: 'On in Settings, but not active.',
      c_failed: 'Could not save this setting. Try again.', c_unchanged: 'The switch’s setting did not change.',
      c_unreadable: 'Could not check these settings. Reopen Settings to try again.',
      s_saving: 'Saving…', s_failed: 'Could not save this setting. Try again.',
      t_accepted: (version, day) => `Accepted: version ${version}${day ? `, ${day}` : ''}.`,
      t_none: 'Not accepted yet. Until you accept them, Elsa installs and publishes nothing.',
      t_outdated: 'The terms have been updated. Read the summary and accept to go on.',
      t_ready_accept: 'Accepted. Elsa goes on in the chat.', t_ready_withdraw: 'Consent withdrawn.',
      t_not_shown: 'Read the summary above, then press «I accept» again.',
      g_env: 'Turned off when Claude was started. Open Claude the usual way to turn it back on.',
      g_off: 'Off: outside installs are not checked.',
      m_folder: folder => `Folder: ${folder}`,
      m_no_folder: 'Choose a project folder with Elsa in the chat, and the switch will work for it.',
      m_on: 'Works in Claude sessions opened in this folder.',
      m_global: 'This folder holds Claude’s own settings. Choose another project folder.',
      m_other: 'Already on in another folder. Turn it off first.',
      m_settings: 'Claude’s settings file in this folder could not be read. Nothing was changed.',
      m_folder_gone: 'The folder is not there any more.',
      l_linked: 'Linked to Elsa in Telegram.',
      l_unlinked: 'Not linked. Enter the code from your invite: it is optional, everything works without it.',
      l_terms: 'Accept the terms first: the link waits for them.',
      l_ready_link: 'Done: Telegram is linked.', l_invalid: 'Enter the eight letters or digits from the invite.',
      l_used: 'This code has already been used. The bot gives a new one with /link.',
      l_unknown: 'The bot does not know this code.', l_locked: 'Too many tries. Try again later.',
      l_revoked: 'The bot no longer accepts this link.', l_off: 'Unlinked.',
      l_off_unconfirmed: 'Unlinked on this Mac. The bot has not confirmed it yet; Elsa will try again.',
      l_not_linked: 'Telegram was not linked.',
      u_available: label => `Version ${label} is available.`, u_current: 'No newer version found.',
      u_unknown: 'Could not check for a new version.',
      u_restart: label => `Version ${label} is downloaded. Restart Claude with the button above the prompt.`,
      u_installing: 'Installing… this can take a few minutes.',
      u_installed: 'Installed. Restart Claude with the button above the prompt when it appears.',
      u_busy: 'The update will wait until Elsa’s work finishes.', u_blocked: 'Claude blocked the update.',
      u_failed: 'Could not install the update. Try again later.',
    },
    ru: {
      loadingHistory: 'Загружаем историю…', waiting: 'Ждём ответ…', loadingChat: 'Загружаем чат…',
      chooseChat: 'Выберите чат или начните новый.', emptyHistory: 'Чатов пока нет.',
      noChat: 'Чат не выбран', untitled: 'Без названия', current: 'Текущий чат', newChat: 'Новый разговор',
      feedbackChat: 'Отзыв',
      connectFailed: 'Не удалось подключиться к чату.', actionFailed: 'Не удалось выполнить действие.',
      loadingProjects: 'Загружаем проекты…', noProjects: 'Проектов пока нет. Начните первый с Эльзой в чате.',
      projectsFailed: 'Не удалось прочитать проекты.', projectFailed: 'Не удалось прочитать этот проект.',
      projectsOffline: 'Панель потеряла связь с чатом. Данные могли устареть.',
      telegramPaused: 'Telegram на паузе: примите новые условия',
      loadingCases: 'Загружаем кейсы…', casesFailed: 'Не удалось прочитать кейсы.',
      casesLater: 'Кейсы появятся после обновления Эльзы.',
      caseLater: 'Подробности этого кейса появятся после обновления Эльзы.',
      ch_beta: 'бета', ch_stable: 'стабильная', ifMissing: 'Если нет: ', approve: 'вы утверждаете',
      caseVersion: (version, channel) => `Версия ${version}, ${channel}`, caseFor: 'Для чего: ',
      caseChange: (version, date) => `Что нового в ${version}${date ? ` (${date})` : ''}: `,
      recording: 'Запись', text: 'Текст', s_work: 'в работе', s_waiting: 'ждёт вас', s_failed: 'остановлен ошибкой',
      s_done: 'готов', s_missing: 'папка не найдена', s_unknown: 'шаги не записаны', untitledProject: 'Проект без названия',
      projectsCount: n => `Проектов: ${n}`, projectsMore: n => `Ещё ${n} ниже ↓`,
      missingNote: 'Папки нет на месте. Её перенесли или удалили, или диск не подключён.',
      unknownNote: 'Для этого проекта Эльза не записывает шаги. Спросите её в чате.',
      stopped: 'Сейчас: ', waitsYou: 'Ждём от вас: ', steps: (done, total) => `Готово: ${done} из ${total}`,
      p_done: 'готово', p_current: 'сейчас', p_waiting: 'ждёт вас', p_todo: 'осталось', p_failed: 'ошибка',
      noTodo: 'Пока пусто. Скажите Эльзе, что сделать потом.', todoBad: 'Часть этого списка не удалось прочитать.',
      sending: 'Отправляем в чат…', sent: 'Отправлено в чат. Эльза ответит там.',
      notSent: 'Не удалось отправить. Скопируйте этот текст в чат:',
      unsure: 'Ответа пока нет. Если сообщения нет в чате, скопируйте туда этот текст:',
      user: 'Вы', assistant: 'Эльза', system: 'Система', error: 'Ошибка', message: 'Сообщение',
      n_checking: 'Проверяем…', n_turningOn: 'Включаем… macOS покажет справа вверху окошко «Elsa». Наведите на него мышь, нажмите «Параметры» (Options), потом «Разрешить» (Allow).',
      n_turningOff: 'Выключаем…', n_offline: 'Панель потеряла связь с чатом.',
      n_unconfirmed: 'Пока не подтверждено. Эльза попробует ещё раз позже.',
      n_off_unconfirmed: 'Выключено на этом Mac. Эльза пока не смогла сообщить об этом своему серверу.',
      n_terms: 'Недоступно: принятые вами условия не включают уведомления.',
      n_consent: 'Недоступно: Эльза не смогла проверить, какие условия вы приняли.',
      n_macos: 'Работает только на Mac.',
      n_denied: 'macOS не разрешает Эльзе показывать уведомления. Разрешите их: Системные настройки → Уведомления → Elsa.',
      n_permission: 'macOS не смогла спросить разрешение. Попробуйте ещё раз.',
      n_timeout: 'macOS не ответила вовремя. Откройте Системные настройки → Уведомления → Elsa, включите «Разрешить уведомления» и нажмите переключатель ещё раз.',
      n_register: 'macOS не смогла включить уведомления для Эльзы. Попробуйте ещё раз.',
      n_service: 'Сервер Эльзы не ответил. Попробуйте позже.',
      n_app: 'Эта копия приложения Эльзы не может показывать уведомления.',
      n_data: 'Файл настроек уведомлений повреждён.',
      n_failed: 'Не удалось изменить уведомления. Попробуйте ещё раз.',
      n_engine: 'Станет доступно, когда Эльза будет установлена на этом Mac.',
      n_unreadable: 'Не удалось проверить уведомления.',
      c_checking: 'Проверяем…', c_saving: 'Сохраняем…', c_inactive: 'Включено в настройках, но пока не действует.',
      c_failed: 'Не удалось сохранить настройку. Попробуйте ещё раз.', c_unchanged: 'Положение переключателя не изменилось.',
      c_unreadable: 'Не удалось проверить настройки. Откройте вкладку «Настройки» ещё раз.',
      s_saving: 'Сохраняем…', s_failed: 'Не удалось сохранить настройку. Попробуйте ещё раз.',
      t_accepted: (version, day) => `Приняты: версия ${version}${day ? `, ${day}` : ''}.`,
      t_none: 'Пока не приняты. До этого Эльза ничего не устанавливает и не публикует.',
      t_outdated: 'Условия обновились. Прочитайте краткое изложение и примите, чтобы продолжить.',
      t_ready_accept: 'Приняты. Эльза продолжит в чате.', t_ready_withdraw: 'Согласие отозвано.',
      t_not_shown: 'Прочитайте изложение выше и нажмите «Принимаю» ещё раз.',
      g_env: 'Выключена при запуске Claude. Откройте Claude как обычно — проверка включится.',
      g_off: 'Выключена: чужие установки не проверяются.',
      m_folder: folder => `Папка: ${folder}`,
      m_no_folder: 'Выберите папку проекта с Эльзой в чате — переключатель заработает для неё.',
      m_on: 'Действует в сессиях Claude, открытых в этой папке.',
      m_global: 'В этой папке лежат настройки самого Claude. Выберите другую папку проекта.',
      m_other: 'Уже включено в другой папке. Сначала выключите там.',
      m_settings: 'Не удалось прочитать файл настроек Claude в этой папке. Ничего не изменено.',
      m_folder_gone: 'Этой папки больше нет на месте.',
      l_linked: 'Связана с Эльзой в Telegram.',
      l_unlinked: 'Не связана. Введите код из приглашения: он необязателен, всё работает и без него.',
      l_terms: 'Сначала примите условия: связь ждёт их.',
      l_ready_link: 'Готово: Telegram связан.', l_invalid: 'Введите восемь букв или цифр из приглашения.',
      l_used: 'Этот код уже использован. Новый даст бот по команде /link.',
      l_unknown: 'Бот не знает такого кода.', l_locked: 'Слишком много попыток. Попробуйте позже.',
      l_revoked: 'Бот больше не принимает эту связь.', l_off: 'Отвязано.',
      l_off_unconfirmed: 'Отвязано на этом Mac. Бот пока не подтвердил — Эльза попробует ещё раз.',
      l_not_linked: 'Telegram не был связан.',
      u_available: label => `Доступна версия ${label}.`, u_current: 'Новой версии не найдено.',
      u_unknown: 'Не удалось проверить новую версию.',
      u_restart: label => `Версия ${label} загружена. Перезапустите Claude кнопкой над полем ввода.`,
      u_installing: 'Устанавливаем… это может занять несколько минут.',
      u_installed: 'Установлено. Перезапустите Claude кнопкой над полем ввода, когда она появится.',
      u_busy: 'Обновление подождёт, пока Эльза закончит работу.', u_blocked: 'Claude заблокировал обновление.',
      u_failed: 'Не удалось установить обновление. Попробуйте позже.',
    },
  };
  // The existing native bridge sends display strings rather than error codes.
  const nativeErrors = new Map([
    ['Не удалось переключить список разговоров.', 'Could not switch the chat list.'],
    ['Не удалось сохранить разговор.', 'Could not save the chat.'],
    ['Разговор не найден.', 'Chat not found.'],
    ['Введите сообщение.', 'Enter a message.'],
    ['Сообщение пустое или слишком длинное.', 'The message is empty or too long.'],
    ['Выберите разговор и дождитесь предыдущего ответа.', 'Choose a chat and wait for the previous reply.'],
    ['Этот разговор достиг предела. Чтобы продолжить, начните новый.', 'This chat has reached its limit. Start a new one to continue.'],
    ['Не удалось сохранить сообщение.', 'Could not save the message.'],
    ['Не удалось отправить сообщение. Попробуйте ещё раз или начните новый разговор.', 'Could not send the message. Try again or start a new chat.'],
    ['Не удалось сохранить ответ.', 'Could not save the reply.'],
    ['Не удалось получить ответ. Попробуйте ещё раз.', 'Could not get a reply. Try again.'],
  ]);
  const staticCopy = ['text', 'aria-label', 'placeholder'].flatMap(field =>
    [...document.querySelectorAll(`[data-${field}-ru]`)].map(node => {
      const en = field === 'text' ? node.textContent : node.getAttribute(field);
      const ru = node.getAttribute(`data-${field}-ru`);
      return lang => {
        const value = lang === 'ru' ? ru : en;
        if (field === 'text') node.textContent = value;
        else node.setAttribute(field, value);
      };
    }));
  let language = 'en';
  let confirmedLook = 'blue';
  const t = key => words[language][key];
  const roleLabel = role => ['user', 'assistant', 'system', 'error'].includes(role) ? t(role) : t('message');
  let pinned = false;
  let side = null;
  let sideRequested = false;
  let sidePending = null;
  let chatListKey = '';
  let renderedChat = null;
  let renderedMessages = [];
  let scrollOnShow = false;
  let chatErrorKey = '';
  let nativeError = '';
  // «Отправить отзыв» asked for a feedback chat while another side action was still in flight.
  let feedbackQueued = false;

  function post(message) {
    try {
      window.webkit.messageHandlers.panel.postMessage(message);
      return true;
    } catch {
      return false;
    }
  }

  for (const button of document.querySelectorAll('button[data-external-id]')) {
    button.addEventListener('click', () => post({op: 'openExternal', id: button.dataset.externalId}));
  }

  function setLook(value, canChoose = false) {
    const valid = validLook(value);
    looks.disabled = !valid || !canChoose;
    if (valid && value !== confirmedLook) {
      confirmedLook = value;
      document.documentElement.dataset.look = value;
    }
    for (const radio of lookRadios) radio.checked = radio.value === confirmedLook;
  }

  looks.addEventListener('change', event => {
    const radio = event.target;
    if (looks.disabled || !lookRadios.includes(radio) || !radio.checked) return;
    // Keep the checked state and palette on the last confirmed choice until the next view.
    const next = radio.value;
    if (!validLook(next)) { setLook(confirmedLook, true); return; }
    setLook(confirmedLook, post({op: 'look', look: next}));
  });

  function showText(node, value) {
    node.hidden = value.length === 0;
    if (node.textContent !== value) node.textContent = value;
  }

  function setChatError({key = '', native = ''} = {}) {
    chatErrorKey = key;
    nativeError = native;
    renderChatError();
  }

  function renderChatError() {
    const message = language === 'en' ? nativeErrors.get(nativeError) ?? nativeError : nativeError;
    showText(chatError, chatErrorKey ? t(chatErrorKey) : message);
  }

  function setLanguage(next) {
    if ((next !== 'en' && next !== 'ru') || next === language) return;
    language = next;
    document.documentElement.lang = next;
    for (const translate of staticCopy) translate(next);
    for (const option of history.querySelectorAll('[data-chat-label]')) {
      option.textContent = t(option.dataset.chatLabel) + (option.dataset.chatProject ?? '');
    }
    for (const item of log.children) item.querySelector('.message-role').textContent = roleLabel(item.dataset.role);
    renderChatError();
    syncSideControls();
    renderProjects();
    renderCases();
    renderNotify();
    renderCollection();
    renderSettings();
  }

  // ---- Settings: macOS notifications. The mod answers with a fixed code; the words are ours.
  const notifyBox = byId('notify');
  const notifyNote = byId('notify-note');
  const NOTIFY_WAIT_MS = 25_000;
  // Turning on may wait for the person to answer the macOS permission question.
  const NOTIFY_ON_WAIT_MS = 200_000;
  const notifyCodes = ['on', 'off', 'unconfirmed', 'off_unconfirmed', 'terms', 'consent', 'macos', 'denied',
    'permission', 'timeout', 'register', 'service', 'app', 'data', 'failed', 'engine', 'unreadable'];
  let notify = null;          // the last answer: {enabled, available, code}
  let notifyPending = '';     // '' | checking | turningOn | turningOff
  let notifyOffline = false;
  let notifyTimer = 0;

  function renderNotify() {
    const pending = notifyPending;
    notifyBox.checked = pending === 'turningOn' || (pending !== 'turningOff' && notify?.enabled === true);
    notifyBox.disabled = Boolean(pending) || notifyOffline || notify?.available !== true;
    const code = pending || (notifyOffline ? 'offline' : notify?.code ?? 'checking');
    // Normal on/off needs no words: the box says it.
    showText(notifyNote, code === 'on' || code === 'off' ? '' : t('n_' + code));
    notifyNote.dataset.tone = pending ? 'busy' : code === 'on' || code === 'off' ? '' : 'problem';
  }

  function askNotify(on) {
    if (notifyPending) return;
    if (!post({op: 'notify', ...(on === undefined ? {} : {on})})) {
      notify = {...(notify ?? {enabled: false, available: false}), code: on === undefined ? 'unreadable' : 'failed'};
      renderNotify();
      return;
    }
    notifyPending = on === undefined ? 'checking' : on ? 'turningOn' : 'turningOff';
    clearTimeout(notifyTimer);
    notifyTimer = setTimeout(() => {
      // No answer: the box shows the last known state again (a late answer still corrects it).
      notifyPending = '';
      notify = {...(notify ?? {enabled: false, available: false}), code: on === undefined ? 'unreadable' : 'failed'};
      renderNotify();
    }, on === true ? NOTIFY_ON_WAIT_MS : NOTIFY_WAIT_MS);
    renderNotify();
  }

  function receiveNotify(message) {
    if (typeof message.enabled !== 'boolean' || typeof message.available !== 'boolean') return;
    notify = {enabled: message.enabled, available: message.available,
      code: notifyCodes.includes(message.code) ? message.code : 'failed'};
    notifyPending = '';
    clearTimeout(notifyTimer);
    renderNotify();
  }

  notifyBox.addEventListener('change', () => {
    const wanted = notifyBox.checked;
    if (notifyPending || notifyOffline || notify?.available !== true) { renderNotify(); return; }
    askNotify(wanted);
  });
  renderNotify();

  // ---- Settings: the engine reports the preference and whether it is actually active.
  const collectionItems = ['memory', 'telemetry'];
  const collectionWait = 30_000;
  let collectionState = null;
  let collectionPending = null;
  let collectionCode = 'checking';
  let collectionItem = '';
  let collectionOffline = false;
  let collectionId = 0;
  let collectionTimer = 0;

  function renderCollection() {
    for (const item of collectionItems) {
      const box = byId(item);
      const note = byId(item + '-note');
      const state = collectionState?.[item];
      box.checked = state?.enabled === true;
      box.indeterminate = !state;
      box.disabled = Boolean(collectionPending) || collectionOffline || !state;
      let code = '';
      if (collectionPending) {
        if (collectionPending.item === item) code = 'c_saving';
        else if (!collectionPending.item && item === 'memory') code = 'c_checking';
      } else if (item === 'memory' && collectionOffline) code = 'n_offline';
      else if (item === 'memory' && collectionCode === 'engine') code = 'n_engine';
      else if (item === 'memory' && collectionCode === 'unreadable') code = 'c_unreadable';
      else if (item === collectionItem && (collectionCode === 'failed' || collectionCode === 'unchanged')) {
        code = 'c_' + collectionCode;
      }
      const inactive = state?.enabled === true && !state.active && !collectionOffline;
      const text = [code ? t(code) : '', inactive && !collectionPending ? t('c_inactive') : ''].filter(Boolean).join(' ');
      showText(note, text);
      note.dataset.tone = !text ? '' : collectionPending ? 'busy' : 'problem';
    }
  }

  function askCollection(item = '', on) {
    if (collectionPending || collectionOffline) return;
    const id = String(++collectionId);
    collectionPending = {id, item};
    collectionItem = item;
    function unavailable() {
      collectionPending = null;
      collectionState = null;
      collectionCode = 'unreadable';
      renderCollection();
    }
    if (!post({op: 'collection', id, ...(item ? {item, on} : {})})) {
      unavailable();
      return;
    }
    clearTimeout(collectionTimer);
    collectionTimer = setTimeout(unavailable, collectionWait);
    renderCollection();
  }

  function receiveCollection(message) {
    if (!collectionPending || collectionOffline || message.id !== collectionPending.id) return;
    const state = message.state;
    const valid = collectionItems.every(item => typeof state?.[item]?.enabled === 'boolean' &&
      typeof state[item].active === 'boolean');
    collectionState = valid ? state : null;
    collectionCode = valid ? ['failed', 'unchanged'].includes(message.code) ? message.code : 'ready'
      : message.code === 'engine' ? 'engine' : 'unreadable';
    collectionPending = null;
    clearTimeout(collectionTimer);
    renderCollection();
  }

  for (const item of collectionItems) {
    const box = byId(item);
    box.addEventListener('change', () => {
      if (collectionPending || collectionOffline || !collectionState?.[item]) { renderCollection(); return; }
      askCollection(item, box.checked);
    });
  }
  renderCollection();

  // ---- Settings: terms, install check, fewer questions, Telegram, update. The mod runs fixed engine
  // verbs and answers with a code; every word here is ours and every value goes in through textContent.
  const SETTINGS_WAIT_MS = 30_000;
  // Installing an update downloads the new version first.
  const SETTINGS_INSTALL_WAIT_MS = 200_000;
  const settingsSections = ['terms', 'guard', 'mode', 'link', 'update'];
  const settingsWordsByCode = {
    'terms-accept': {ready: 't_ready_accept', not_shown: 't_not_shown'},
    'terms-withdraw': {ready: 't_ready_withdraw'},
    'mode-on': {folder: 'm_folder_gone', global: 'm_global', other: 'm_other', settings: 'm_settings',
      no_folder: 'm_no_folder'},
    'mode-off': {settings: 'm_settings'},
    'link-redeem': {linked: 'l_ready_link', terms: 'l_terms', invalid: 'l_invalid', used: 'l_used',
      unknown: 'l_unknown', locked: 'l_locked', revoked: 'l_revoked'},
    'link-off': {off: 'l_off', off_unconfirmed: 'l_off_unconfirmed', not_linked: 'l_not_linked'},
    'update-install': {installed: 'u_installed', busy: 'u_busy', blocked: 'u_blocked'},
  };
  const settingsGood = ['t_ready_accept', 't_ready_withdraw', 'l_ready_link', 'l_off', 'u_installed'];
  let settingsState = null;
  let settingsPending = null;   // {id, action}
  let settingsCode = '';
  let settingsAction = '';
  let settingsOffline = false;
  let settingsId = 0;
  let settingsTimer = 0;
  let termsConfirm = false;

  const tf = (key, ...values) => t(key)(...values);
  const sectionOf = action => action.split('-')[0];

  function settingsNote(section) {
    if (settingsPending) {
      return settingsPending.action !== 'read' && sectionOf(settingsPending.action) === section
        ? {key: settingsPending.action === 'update-install' ? 'u_installing' : 's_saving', tone: 'busy'} : null;
    }
    if (!settingsAction || settingsAction === 'read' || sectionOf(settingsAction) !== section) return null;
    const key = settingsCode === 'failed' ? 's_failed' : settingsWordsByCode[settingsAction]?.[settingsCode] ?? '';
    if (!key) return null;
    return {key, tone: settingsGood.includes(key) ? '' : 'problem'};
  }

  function showNote(node, note) {
    showText(node, note ? t(note.key) : '');
    node.dataset.tone = note?.tone ?? '';
  }

  function renderSettings() {
    const state = settingsState;
    const busy = Boolean(settingsPending) || settingsOffline || !state;
    let top = '';
    if (settingsOffline) top = 'n_offline';
    else if (!settingsPending && !state && settingsCode === 'engine') top = 'n_engine';
    else if (!settingsPending && !state && settingsCode) top = 'c_unreadable';
    showText(byId('settings-problem'), top ? t(top) : '');
    byId('settings-problem').dataset.tone = top ? 'problem' : '';

    // Terms.
    const terms = state?.terms;
    const open = terms?.state === 'none' || terms?.state === 'outdated';
    let termsLine = '';
    if (terms?.state === 'accepted') termsLine = tf('t_accepted', terms.version, dayOf(terms.acceptedAt));
    else if (terms?.state === 'none') termsLine = t('t_none');
    else if (terms?.state === 'outdated') termsLine = t('t_outdated');
    showText(byId('terms-status'), termsLine);
    showText(byId('terms-summary'), open && terms.summary ? terms.summary[language] : '');
    const accept = byId('terms-accept');
    accept.hidden = !(open && terms.summary);
    accept.disabled = busy;
    if (terms?.state !== 'accepted') termsConfirm = false;
    const withdraw = byId('terms-withdraw');
    withdraw.hidden = terms?.state !== 'accepted' || termsConfirm;
    withdraw.disabled = busy;
    byId('terms-confirm').hidden = !termsConfirm;
    byId('terms-withdraw-yes').disabled = busy;
    byId('terms-withdraw-no').disabled = Boolean(settingsPending);
    showNote(byId('terms-note'), settingsNote('terms'));

    // Install check.
    const guard = byId('guard');
    const guardState = state?.guard;
    guard.checked = guardState?.enabled === true && !guardState.envOff;
    guard.indeterminate = !guardState;
    guard.disabled = busy || guardState?.envOff === true;
    const guardNote = settingsNote('guard') ?? (guardState?.envOff ? {key: 'g_env', tone: 'problem'}
      : guardState?.enabled === false ? {key: 'g_off', tone: 'problem'} : null);
    showNote(byId('guard-note'), guardNote);

    // Fewer questions in the project folder.
    const mode = byId('mode');
    const modeState = state?.mode;
    mode.checked = modeState?.enabled === true;
    mode.indeterminate = !modeState;
    mode.disabled = busy || (!modeState.enabled && !modeState.folder);
    showText(byId('mode-folder'), !modeState ? '' : modeState.folder ? tf('m_folder', modeState.folder)
      : t('m_no_folder'));
    const modeNote = settingsNote('mode');
    showNote(byId('mode-note'), modeNote);
    if (modeState?.enabled && !modeNote) showText(byId('mode-note'), t('m_on'));

    // Telegram.
    const link = state?.link;
    let linkLine = '';
    if (link?.linked === true) linkLine = t('l_linked');
    else if (link?.linked === false) linkLine = link.termsAccepted ? t('l_unlinked') : t('l_terms');
    showText(byId('link-status'), linkLine);
    const form = byId('link-form');
    form.hidden = link?.linked !== false;
    byId('link-code').disabled = busy || !link?.termsAccepted;
    byId('link-redeem').disabled = busy || !link?.termsAccepted;
    const off = byId('link-off');
    off.hidden = link?.linked !== true;
    off.disabled = busy;
    showNote(byId('link-note'), settingsNote('link'));

    // Update.
    const update = state?.update;
    let updateLine = '';
    if (update?.restart && update.label) updateLine = tf('u_restart', update.label);
    else if (update?.available && update.label) updateLine = tf('u_available', update.label);
    else if (update?.checked) updateLine = t('u_current');
    else if (update) updateLine = t('u_unknown');
    showText(byId('update-status'), updateLine);
    const install = byId('update-install');
    install.hidden = !(update?.available && !update.restart);
    install.disabled = busy;
    showNote(byId('update-note'), settingsNote('update'));
  }

  const isBool = value => typeof value === 'boolean';

  function sanitizeSettings(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const {terms, guard, mode, link, update} = raw;
    if (!['accepted', 'outdated', 'none'].includes(terms?.state) || !isBool(guard?.enabled) ||
      !isBool(mode?.enabled) || !link || typeof link !== 'object' || !update || typeof update !== 'object') return null;
    const summary = terms.summary && str(terms.summary.ru) && str(terms.summary.en)
      ? {ru: str(terms.summary.ru), en: str(terms.summary.en)} : null;
    return {
      terms: {state: terms.state, version: str(terms.version), acceptedAt: str(terms.acceptedAt), summary},
      guard: {enabled: guard.enabled, envOff: guard.envOff === true},
      mode: {enabled: mode.enabled, folder: str(mode.folder)},
      link: {linked: isBool(link.linked) ? link.linked : null, termsAccepted: link.termsAccepted === true},
      update: {checked: update.checked === true, available: update.available === true, label: str(update.label),
        restart: update.restart === true},
    };
  }

  function askSettings(action = 'read', fields = {}) {
    if (settingsPending || settingsOffline) return;
    const id = String(++settingsId);
    settingsPending = {id, action};
    function unavailable() {
      settingsPending = null;
      settingsAction = action;
      settingsCode = action === 'read' ? 'unreadable' : 'failed';
      if (action === 'read') settingsState = null;
      renderSettings();
    }
    if (!post({op: 'settings', id, action, ...fields})) {
      unavailable();
      return;
    }
    clearTimeout(settingsTimer);
    settingsTimer = setTimeout(unavailable, action === 'update-install' ? SETTINGS_INSTALL_WAIT_MS : SETTINGS_WAIT_MS);
    renderSettings();
  }

  function receiveSettings(message) {
    if (!settingsPending || settingsOffline || message.id !== settingsPending.id) return;
    const state = sanitizeSettings(message.state);
    const action = settingsPending.action;
    settingsPending = null;
    clearTimeout(settingsTimer);
    settingsAction = action;
    settingsCode = str(message.code);
    if (state) settingsState = state;
    else if (action === 'read') settingsState = null;
    if (action === 'terms-withdraw') termsConfirm = false;
    if (action === 'link-redeem' && settingsCode === 'linked') byId('link-code').value = '';
    renderSettings();
  }

  byId('terms-accept').addEventListener('click', () => askSettings('terms-accept'));
  byId('terms-withdraw').addEventListener('click', () => {
    if (settingsPending || settingsOffline) return;
    termsConfirm = true;
    renderSettings();
    byId('terms-withdraw-no').focus();
  });
  byId('terms-withdraw-no').addEventListener('click', () => {
    termsConfirm = false;
    renderSettings();
    byId('terms-withdraw').focus();
  });
  byId('terms-withdraw-yes').addEventListener('click', () => askSettings('terms-withdraw'));
  byId('guard').addEventListener('change', event => {
    const wanted = event.target.checked;
    if (settingsPending || settingsOffline || !settingsState) { renderSettings(); return; }
    askSettings(wanted ? 'guard-on' : 'guard-off');
  });
  byId('mode').addEventListener('change', event => {
    const wanted = event.target.checked;
    if (settingsPending || settingsOffline || !settingsState) { renderSettings(); return; }
    askSettings(wanted ? 'mode-on' : 'mode-off');
  });
  byId('link-form').addEventListener('submit', event => {
    event.preventDefault();
    const code = byId('link-code').value.trim();
    if (!/^[0-9A-Za-z -]{1,32}$/.test(code)) {
      settingsAction = 'link-redeem';
      settingsCode = 'invalid';
      renderSettings();
      return;
    }
    askSettings('link-redeem', {code});
  });
  byId('link-off').addEventListener('click', () => askSettings('link-off'));
  byId('update-install').addEventListener('click', () => askSettings('update-install'));
  for (const section of settingsSections) byId(section + '-note').hidden = true;
  renderSettings();


  // ---- Projects: the engine's state, read only. Every text goes in through textContent.
  const PROJECT_WAIT_MS = 25_000;
  const projectStatuses = ['work', 'waiting', 'failed', 'done', 'missing', 'unknown'];
  const marks = {done: '✓', current: '▸', waiting: '◆', todo: '○', failed: '!'};
  const projectId = value => /^[0-9a-f]{16}$/.test(str(value)) ? value : '';
  let projects = null;            // the last good {rows, selected, detail}
  let projectsState = 'loading';  // loading | ready | error
  let projectsOffline = false;
  let watching = false;
  let wanted = '';                // chosen here, not confirmed by an answer yet
  let projectsTimer = 0;
  let said = null;                // {id, key}
  let saidTimer = 0;

  function watchProjects() {
    watching = true;
    clearTimeout(projectsTimer);
    const id = wanted || projects?.selected;
    if (!post({op: 'projects', action: 'watch', ...(id ? {id} : {})})) {
      projectsState = 'error';
    } else {
      if (projectsState === 'error') projectsState = projects ? 'ready' : 'loading';
      projectsTimer = setTimeout(() => {
        if (projects && !wanted) return;
        wanted = '';
        projectsState = 'error';
        renderProjects();
      }, PROJECT_WAIT_MS);
    }
    renderProjects();
  }

  // Nothing is read while the tab is closed or the window cannot be seen.
  function syncProjectsWatch() {
    const open = !byId('projects').hidden && document.visibilityState !== 'hidden';
    if (open && !watching) watchProjects();
    else if (!open && watching) {
      watching = false;
      clearTimeout(projectsTimer);
      post({op: 'projects', action: 'stop'});
    }
  }

  function setSaid(id, key) {
    clearTimeout(saidTimer);
    said = {id, key};
    if (key === 'sending') saidTimer = setTimeout(() => setSaid(id, 'unsure'), 12_000);
    renderProjects();
  }

  const inWords = value => value && typeof value === 'object' ? str(value[language]) : '';
  const statusWord = status => t('s_' + (projectStatuses.includes(status) ? status : 'unknown'));

  function dayOf(value) {
    const date = new Date(str(value));
    return Number.isNaN(date.getTime()) ? '' :
      date.toLocaleString(language, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
  }

  function markedItem(status, mark, label, spoken) {
    const item = document.createElement('li');
    item.dataset.status = status;
    const sign = document.createElement('span');
    sign.textContent = mark;
    sign.setAttribute('aria-hidden', 'true');
    const body = document.createElement('span');
    body.textContent = label;
    const aloud = document.createElement('span');
    aloud.className = 'sr-only';
    aloud.textContent = ` (${spoken})`;
    body.append(aloud);
    item.append(sign, body);
    return item;
  }

  function renderRows(rows, selected) {
    const rowList = byId('projects-list');
    if (!rowList.dataset.watched) {
      rowList.dataset.watched = '1';
      rowList.addEventListener('scroll', showMore, {passive: true});
      // Also fires when the tab is shown: a hidden list has no size to measure.
      new ResizeObserver(showMore).observe(rowList);
      byId('projects-more').addEventListener('click', () =>
        rowList.scrollBy({top: rowList.clientHeight * 0.8, behavior: 'smooth'}));
    }
    const key = JSON.stringify([language, rows, selected]);
    if (rowList.dataset.key === key) return showMore();
    const focused = projectId(document.activeElement?.dataset?.project);
    rowList.replaceChildren(...rows.map(row => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'project-row';
      button.dataset.project = row.id;
      button.setAttribute('aria-pressed', String(row.id === selected));
      button.textContent = str(row.title) || t('untitledProject');
      const note = document.createElement('span');
      note.textContent = [statusWord(row.status), dayOf(row.date)].filter(Boolean).join(' · ');
      button.append(note);
      button.addEventListener('click', () => {
        if (row.id === (wanted || projects?.selected)) return;
        wanted = row.id;
        watchProjects();
      });
      item.append(button);
      return item;
    }));
    rowList.dataset.key = key;
    if (focused) rowList.querySelector(`[data-project="${focused}"]`)?.focus({preventScroll: true});
    showText(byId('projects-count'), t('projectsCount')(rows.length));
    showMore();
  }

  // Owner, 2026-12-04: a short list must not hide that more projects are below it.
  function showMore() {
    const rowList = byId('projects-list');
    const more = byId('projects-more');
    const bottom = rowList.getBoundingClientRect().bottom;
    const below = [...rowList.children].filter(item => item.getBoundingClientRect().bottom > bottom + 1).length;
    rowList.dataset.more = below ? 'below' : '';
    more.hidden = !below;
    if (below) more.textContent = t('projectsMore')(below);
  }

  function renderDetail(detail) {
    byId('project').hidden = !detail;
    if (!detail) return;
    const missing = detail.status === 'missing';
    const phases = Array.isArray(detail.phases) ? detail.phases.filter(one => one && typeof one === 'object') : [];
    const todo = Array.isArray(detail.todo) ? detail.todo.filter(one => one && str(one.text)) : [];
    showText(byId('project-title'), str(detail.title) || t('untitledProject'));
    showText(byId('project-meta'), [t(detail.kind === 'text' ? 'text' : 'recording'), statusWord(detail.status),
      dayOf(detail.date)].filter(Boolean).join(' · '));
    const wait = inWords(detail.waiting?.text);
    const now = inWords(detail.current);
    showText(byId('project-waiting'), missing ? t('missingNote') : !phases.length ? t('unknownNote') :
      [now && t('stopped') + now, wait && (detail.waiting.person === true ? t('waitsYou') + wait : wait)]
        .filter(Boolean).join('\n'));
    byId('project-progress').hidden = !phases.length;
    byId('project-steps').hidden = !phases.length;
    const done = phases.filter(one => one.status === 'done').length;
    showText(byId('project-count'), t('steps')(done, phases.length));
    byId('project-bar').max = Math.max(1, phases.length);
    byId('project-bar').value = done;
    byId('project-phases').replaceChildren(...phases.map(one => {
      const status = Object.hasOwn(marks, str(one.status)) ? one.status : 'todo';
      return markedItem(status, marks[status], inWords(one.label), t('p_' + status));
    }));
    byId('project-todo').replaceChildren(...todo.map(one => one.done === true ?
      markedItem('done', marks.done, str(one.text), t('p_done')) :
      markedItem('todo', marks.todo, str(one.text), t('p_todo'))));
    showText(byId('project-todo-note'), detail.todoUnreadable === true ? t('todoBad') : todo.length ? '' : t('noTodo'));

    const state = said?.id === detail.id ? said.key : '';
    byId('project-actions').hidden = missing;
    byId('project-continue').disabled = projectsOffline || said?.key === 'sending';
    showText(byId('project-said'), state ? t(state) : '');
    const message = byId('project-message');
    message.hidden = state !== 'notSent' && state !== 'unsure';
    if (message.value !== str(detail.message)) message.value = str(detail.message);
  }

  function renderProjects() {
    const rows = projects?.rows ?? [];
    const failed = projectsState === 'error';
    const loading = projectsState === 'loading' || Boolean(wanted);
    const status = failed ? 'projectsFailed' : projectsOffline ? 'projectsOffline' : loading ? 'loadingProjects' :
      !rows.length ? 'noProjects' : !projects.detail ? 'projectFailed' : '';
    showText(byId('projects-status'), status ? t(status) : '');
    // Owner, 0.12.6: the link sends nothing until the new terms are accepted; say so plainly.
    showText(byId('projects-telegram'), projects?.telegramPaused === true ? t('telegramPaused') : '');
    byId('projects-retry').hidden = !['projectsFailed', 'projectsOffline', 'projectFailed'].includes(status);
    byId('projects-body').hidden = !rows.length;
    renderRows(rows, wanted || projects?.selected || '');
    renderDetail(wanted ? null : projects?.detail ?? null);
  }

  function receiveProjects(message) {
    if (message.status === 'continue') {
      if (said && said.id === message.id) setSaid(said.id, message.ok === true ? 'sent' : 'notSent');
      return;
    }
    projectsOffline = false;
    if (message.status === 'ready' && Array.isArray(message.rows)) {
      const rows = message.rows.filter(row => row && projectId(row.id));
      const selected = projectId(message.selected);
      // An answer to an older choice: the one the person wants is still coming.
      if (wanted && wanted !== selected && rows.some(row => row.id === wanted)) return;
      const detail = message.detail && message.detail.id === selected ? message.detail : null;
      projects = {rows, selected, detail, telegramPaused: message.telegramPaused === true};
      projectsState = 'ready';
    } else {
      projectsState = 'error';
    }
    wanted = '';
    clearTimeout(projectsTimer);
    renderProjects();
  }

  byId('projects-retry').addEventListener('click', watchProjects);
  byId('project-continue').addEventListener('click', () => {
    const id = projects?.detail?.id;
    if (!id) return;
    setSaid(id, post({op: 'projects', action: 'continue', id}) ? 'sending' : 'notSent');
  });
  byId('project-message').addEventListener('focus', event => event.target.select());
  document.addEventListener('visibilitychange', syncProjectsWatch);

  // ---- Cases: the shipped cases on rails, read only. One button sends a fixed text to the chat.
  // Contract: docs/knowledge/cases/CONTRACT.md, section "Panel". Every text goes in through textContent.
  const caseId = value => /^[a-z0-9-]{1,64}$/.test(str(value)) ? value : '';
  const caseChannel = value => value === 'stable' ? 'stable' : 'beta';
  let cases = null;               // the last good {rails, others, selected, detail}
  let casesState = 'loading';     // loading | ready | error
  let casesOffline = false;
  let casesWatching = false;
  let caseWanted = '';            // chosen here, not confirmed by an answer yet
  let casesTimer = 0;
  let caseSaid = null;            // {id, key}
  let caseSaidTimer = 0;

  function watchCases() {
    casesWatching = true;
    clearTimeout(casesTimer);
    const id = caseWanted || cases?.selected;
    if (!post({op: 'cases', action: 'watch', ...(id ? {id} : {})})) {
      casesState = 'error';
    } else {
      if (casesState === 'error') casesState = cases ? 'ready' : 'loading';
      casesTimer = setTimeout(() => {
        if (cases && !caseWanted) return;
        caseWanted = '';
        casesState = 'error';
        renderCases();
      }, PROJECT_WAIT_MS);
    }
    renderCases();
  }

  // Like Projects: nothing is read while the tab is closed or the window cannot be seen.
  function syncCasesWatch() {
    const open = !byId('cases').hidden && document.visibilityState !== 'hidden';
    if (open && !casesWatching) watchCases();
    else if (!open && casesWatching) {
      casesWatching = false;
      clearTimeout(casesTimer);
      post({op: 'cases', action: 'stop'});
    }
  }

  function setCaseSaid(id, key) {
    clearTimeout(caseSaidTimer);
    caseSaid = {id, key};
    if (key === 'sending') caseSaidTimer = setTimeout(() => setCaseSaid(id, 'unsure'), 12_000);
    renderCases();
  }

  const badgeOf = one => `${t('ch_' + caseChannel(one.channel))} ${str(one.version)}`;

  function caseItem(text, quiet = '', className = '') {
    const item = document.createElement('li');
    const body = document.createElement('span');
    body.textContent = text;
    item.append(body);
    if (quiet) {
      const note = document.createElement('span');
      note.className = className || 'case-quiet';
      note.textContent = quiet;
      item.append(note);
    }
    return item;
  }

  function renderCaseRows(rails, selected) {
    const rowList = byId('cases-list');
    const key = JSON.stringify([language, rails, selected]);
    if (rowList.dataset.key === key) return;
    const focused = caseId(document.activeElement?.dataset?.case);
    rowList.replaceChildren(...rails.map(one => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'project-row case-row';
      button.dataset.case = one.id;
      button.setAttribute('aria-pressed', String(one.id === selected));
      const title = document.createElement('span');
      title.className = 'case-row-title';
      title.textContent = inWords(one.title);
      const badge = document.createElement('span');
      badge.className = 'case-badge';
      badge.dataset.channel = caseChannel(one.channel);
      badge.textContent = badgeOf(one);
      title.append(' ', badge);
      button.append(title);
      const material = inWords(one.for);
      if (material) {
        const note = document.createElement('span');
        note.textContent = material;
        button.append(note);
      }
      button.addEventListener('click', () => {
        if (one.id === (caseWanted || cases?.selected)) return;
        caseWanted = one.id;
        watchCases();
      });
      item.append(button);
      return item;
    }));
    rowList.dataset.key = key;
    if (focused) rowList.querySelector(`[data-case="${focused}"]`)?.focus({preventScroll: true});
  }

  function renderCaseDetail(detail, selected) {
    byId('case').hidden = !selected;
    if (!selected) return;
    const rail = cases?.rails?.find(one => one.id === selected);
    showText(byId('case-title'), inWords((detail ?? rail)?.title));
    showText(byId('case-meta'), rail ? t('caseVersion')(str(rail.version), t('ch_' + caseChannel(rail.channel))) : '');
    showText(byId('case-later'), detail ? '' : t('caseLater'));
    const summary = detail ? inWords(detail.summary) : '';
    showText(byId('case-summary'), summary);
    const listOf = value => Array.isArray(value) ? value.filter(one => one && typeof one === 'object') : [];
    const result = detail ? listOf(detail.result).map(inWords).filter(Boolean) : [];
    const material = detail ? listOf(detail.material).filter(one => inWords(one.text)) : [];
    const steps = detail ? listOf(detail.steps).filter(one => inWords(one.title)) : [];
    byId('case-result-part').hidden = !result.length;
    byId('case-result').replaceChildren(...result.map(text => caseItem(text)));
    byId('case-material-part').hidden = !material.length;
    byId('case-material').replaceChildren(...material.map(one => {
      const missing = inWords(one.ifMissing);
      return caseItem(inWords(one.text), missing ? t('ifMissing') + missing : '');
    }));
    byId('case-steps-part').hidden = !steps.length;
    byId('case-steps').replaceChildren(...steps.map(one => {
      const item = caseItem(inWords(one.title), one.approve === true ? t('approve') : '', 'case-gate');
      if (one.approve === true) item.dataset.gate = 'approve';
      return item;
    }));
    const change = detail?.changelog && typeof detail.changelog === 'object' ? detail.changelog : null;
    showText(byId('case-changelog'), change && str(change.text) ?
      t('caseChange')(str(change.version), str(change.date)) + str(change.text) : '');

    const state = caseSaid?.id === selected ? caseSaid.key : '';
    byId('case-actions').hidden = !detail || !str(detail.message);
    byId('case-start').disabled = casesOffline || caseSaid?.key === 'sending';
    showText(byId('case-said'), state ? t(state) : '');
    const message = byId('case-message');
    message.hidden = state !== 'notSent' && state !== 'unsure';
    const text = detail ? str(detail.message) : '';
    if (message.value !== text) message.value = text;
  }

  function renderCases() {
    const rails = cases?.rails ?? [];
    const others = cases?.others ?? [];
    const failed = casesState === 'error';
    const loading = casesState === 'loading' || Boolean(caseWanted);
    const status = failed ? 'casesFailed' : casesOffline ? 'projectsOffline' : loading ? 'loadingCases' :
      !rails.length ? 'casesLater' : '';
    showText(byId('cases-status'), status ? t(status) : '');
    byId('cases-retry').hidden = !['casesFailed', 'projectsOffline'].includes(status);
    byId('cases-body').hidden = !rails.length;
    renderCaseRows(rails, caseWanted || cases?.selected || '');
    renderCaseDetail(caseWanted ? null : cases?.detail ?? null, caseWanted ? '' : cases?.selected ?? '');
    byId('cases-others').hidden = !others.length;
    const otherKey = JSON.stringify([language, others]);
    const otherList = byId('cases-other-list');
    if (otherList.dataset.key !== otherKey) {
      otherList.replaceChildren(...others.map(one => caseItem(inWords(one.title), inWords(one.result))));
      otherList.dataset.key = otherKey;
    }
  }

  function receiveCases(message) {
    if (message.status === 'start') {
      if (caseSaid && caseSaid.id === message.id) setCaseSaid(caseSaid.id, message.ok === true ? 'sent' : 'notSent');
      return;
    }
    casesOffline = false;
    if (message.status === 'ready' && Array.isArray(message.rails) && Array.isArray(message.others)) {
      const rails = message.rails.filter(one => one && caseId(one.id) && one.title && typeof one.title === 'object');
      const others = message.others.filter(one => one && caseId(one.id));
      const selected = caseId(message.selected);
      // An answer to an older choice: the one the person wants is still coming.
      if (caseWanted && caseWanted !== selected && rails.some(one => one.id === caseWanted)) return;
      const detail = message.detail && message.detail.id === selected ? message.detail : null;
      cases = {rails, others, selected: rails.some(one => one.id === selected) ? selected : '', detail};
      casesState = 'ready';
    } else {
      casesState = 'error';
    }
    caseWanted = '';
    clearTimeout(casesTimer);
    renderCases();
  }

  byId('cases-retry').addEventListener('click', watchCases);
  byId('case-start').addEventListener('click', () => {
    const id = cases?.detail?.id;
    if (!id) return;
    setCaseSaid(id, post({op: 'cases', action: 'start', id}) ? 'sending' : 'notSent');
  });
  byId('case-message').addEventListener('focus', event => event.target.select());
  document.addEventListener('visibilitychange', syncCasesWatch);

  function chatOption(key, value, project = '') {
    const option = new Option(t(key) + project, value);
    option.dataset.chatLabel = key;
    if (project) option.dataset.chatProject = project;
    return option;
  }

  function activateTab(tab, focus) {
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute('aria-selected', String(selected));
      item.tabIndex = selected ? 0 : -1;
      byId(item.getAttribute('aria-controls')).hidden = !selected;
    }
    document.body.classList.toggle('side-open', tab.id === 'tab-side');
    if (focus) tab.focus();
    syncProjectsWatch();
    syncCasesWatch();
    if (tab.id === 'tab-settings') {
      // The settings read goes first: the switches below keep their own order.
      askSettings();
      askCollection();
      askNotify();
    }
    if (tab.id === 'tab-side') {
      fitComposer();
      if (scrollOnShow) {
        log.scrollTop = log.scrollHeight;
        scrollOnShow = false;
      }
      if (!sideRequested) {
        sideRequested = post({op: 'side', action: 'state'});
        if (!sideRequested) {
          showText(chatStatus, '');
          setChatError({key: 'connectFailed'});
        }
      }
    }
  }

  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => activateTab(tab, false));
    tab.addEventListener('keydown', event => {
      const keys = {ArrowLeft: (i + tabs.length - 1) % tabs.length, ArrowRight: (i + 1) % tabs.length,
        Home: 0, End: tabs.length - 1};
      if (!Object.prototype.hasOwnProperty.call(keys, event.key)) return;
      event.preventDefault();
      activateTab(tabs[keys[event.key]], true);
    });
  });

  function setPinned(value) {
    pinned = value;
    pin.setAttribute('aria-pressed', String(value));
    pin.disabled = false;
  }

  pin.addEventListener('click', () => {
    const value = !pinned;
    if (post({op: 'preferences', alwaysOnTop: value})) setPinned(value);
  });

  // The input grows upward with its text, as in Claude's own chat: up to 40% of the window, then it
  // scrolls; the message log above gives up the same height (owner, 2026-11-27).
  function fitComposer() {
    // Native can deliver SideChat state before the tab has any layout.
    if (!chatText.getClientRects().length) return;
    const scrollTop = chatText.scrollTop;
    const stickToEnd = log.scrollHeight - log.clientHeight - log.scrollTop <= 30;
    chatText.style.height = 'auto';
    const base = chatText.offsetHeight;
    const border = base - chatText.clientHeight;
    const height = Math.max(base, Math.min(chatText.scrollHeight + border, Math.round(window.innerHeight * 0.4)));
    chatText.style.height = `${height}px`;
    chatText.scrollTop = scrollTop;
    if (stickToEnd) log.scrollTop = log.scrollHeight;
  }

  function syncSideControls() {
    fitComposer();
    const locked = !side || Boolean(sidePending);
    const writingLocked = locked || !side.active || side.waiting;
    scope.disabled = locked;
    history.disabled = locked || side.chats.length === 0;
    newChat.disabled = locked;
    chatText.readOnly = writingLocked;
    chatText.disabled = !side || !side.active;
    send.disabled = writingLocked || !chatText.value.trim();
    showText(chatStatus, !side ? (chatErrorKey === 'connectFailed' ? '' : t('loadingHistory')) : sidePending || side.waiting
      ? t(sidePending?.action === 'send' || side.waiting ? 'waiting' : 'loadingChat')
      : side.active ? '' : t(side.chats.length ? 'chooseChat' : 'emptyHistory'));
  }

  function sideAction(action, fields = {}) {
    if (sidePending) return false;
    if (!post({op: 'side', action, ...fields})) {
      setChatError({key: 'actionFailed'});
      return false;
    }
    sidePending = {action, ...fields};
    setChatError();
    syncSideControls();
    return true;
  }

  // Feedback is written right here, in a side chat marked as feedback, not sent out to Telegram.
  function openFeedback() {
    if (!side || sidePending) {
      feedbackQueued = true;
      return;
    }
    feedbackQueued = false;
    const current = side.chats.find(chat => chat.id === side.active);
    // An empty feedback chat is already open: reuse it rather than stacking empty ones.
    if (current?.kind === 'feedback' && renderedChat === side.active && renderedMessages.length === 0) {
      if (!chatText.disabled && !chatText.readOnly) chatText.focus({preventScroll: true});
      return;
    }
    sideAction('new', {kind: 'feedback'});
  }

  feedbackButton.addEventListener('click', () => {
    activateTab(byId('tab-side'), false);
    openFeedback();
  });

  function renderLog(active, messages) {
    let common = 0;
    if (active === renderedChat) {
      while (common < messages.length && common < renderedMessages.length &&
          messages[common].role === renderedMessages[common].role &&
          messages[common].text === renderedMessages[common].text) common += 1;
    }
    if (active === renderedChat && common === renderedMessages.length && common === messages.length) return;
    const scrollToEnd = active !== renderedChat || log.scrollHeight - log.clientHeight - log.scrollTop <= 30;
    while (log.children.length > common) log.lastElementChild.remove();
    const additions = document.createDocumentFragment();
    for (const message of messages.slice(common)) {
      const item = document.createElement('article');
      item.className = 'message';
      item.dataset.role = message.role;
      const role = document.createElement('strong');
      role.className = 'message-role';
      role.textContent = roleLabel(message.role);
      const words = document.createElement('p');
      words.className = 'message-text';
      words.textContent = message.text;
      item.append(role, words);
      additions.append(item);
    }
    log.append(additions);
    renderedChat = active;
    renderedMessages = messages;
    if (scrollToEnd) {
      if (log.clientHeight) log.scrollTop = log.scrollHeight;
      else scrollOnShow = true;
    }
  }

  function renderSide(message) {
    const chats = (Array.isArray(message.chats) ? message.chats : []).filter(chat => chat && str(chat.id));
    const messages = (Array.isArray(message.messages) ? message.messages : []).filter(item => item && typeof item.text === 'string');
    const active = str(message.active);
    const error = str(message.error);
    const waiting = message.waiting === true;
    const created = sidePending?.action === 'new' && !error && active && active !== side?.active;
    const hasNewMessage = messages.length > renderedMessages.length;
    if (sidePending?.action === 'send' && (waiting || hasNewMessage || error)) {
      if (!error || hasNewMessage) chatText.value = '';
      sidePending = null;
    } else if (sidePending?.action !== 'send' || active !== side?.active) {
      sidePending = null;
    }
    if (active !== side?.active) chatText.value = '';
    side = {active, waiting, chats};
    const feedbackChat = message.kind === 'feedback' && Boolean(active);
    feedbackBox.hidden = !feedbackChat;
    feedbackIntro.hidden = !feedbackChat || messages.length > 0;

    scope.value = message.all === true ? 'all' : 'current';
    const emptyActive = messages.length === 0 ? active : '';
    const newListKey = JSON.stringify([chats, emptyActive, active && !chats.some(chat => chat.id === active) ? active : '']);
    if (newListKey !== chatListKey) {
      const options = [chatOption('noChat', '')];
      options[0].disabled = true;
      for (const chat of chats) {
        const title = str(chat.title);
        const project = str(chat.project);
        const suffix = project && project !== title ? ` · ${project}` : '';
        if (chat.kind === 'feedback') options.push(chatOption('feedbackChat', chat.id, suffix));
        else if (!title) options.push(chatOption('untitled', chat.id, suffix));
        // Only an empty active chat is known to have this native default, not a user-authored title.
        else if (chat.id === emptyActive && title === words.ru.newChat) options.push(chatOption('newChat', chat.id, suffix));
        else options.push(new Option(title + suffix, chat.id));
      }
      if (active && !chats.some(chat => chat.id === active)) options.push(chatOption('current', active));
      history.replaceChildren(...options);
      chatListKey = newListKey;
    }
    history.value = active;
    renderLog(active, messages);
    setChatError({native: error});
    syncSideControls();
    if (created && !chatText.disabled && !chatText.readOnly && !byId('side').hidden) {
      chatText.focus({preventScroll: true});
    }
    if (feedbackQueued && !sidePending) openFeedback();
  }

  scope.addEventListener('change', () => sideAction('all', {all: scope.value === 'all'}));
  history.addEventListener('change', () => {
    if (history.value) sideAction('select', {chat: history.value});
  });
  newChat.addEventListener('click', () => sideAction('new'));
  chatText.addEventListener('input', syncSideControls);
  window.addEventListener('resize', fitComposer);
  chatText.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    if (!send.disabled) send.click();
  });
  composer.addEventListener('submit', event => {
    event.preventDefault();
    if (!send.disabled) sideAction('send', {chat: side.active, text: chatText.value.trim()});
  });

  window.panelReceive = message => {
    if (!message || typeof message !== 'object') return;
    if (message.op === 'state') {
      setLanguage(message.lang);
      setLook(message.look, message.lookControls === true);
      if (settingsOffline) {
        settingsOffline = false;
        if (!byId('settings').hidden) askSettings();
        else renderSettings();
      }
      if (collectionOffline) {
        collectionOffline = false;
        if (!byId('settings').hidden) askCollection();
        else renderCollection();
      }
      if (notifyOffline) {
        notifyOffline = false;
        renderNotify();
        if (!byId('settings').hidden) askNotify();
      }
      if (projectsOffline) {
        projectsOffline = false;
        watching = false;
        syncProjectsWatch();
        renderProjects();
      }
      if (casesOffline) {
        casesOffline = false;
        casesWatching = false;
        syncCasesWatch();
        renderCases();
      }
    } else if (message.op === 'disconnected') {
      setLook();
      settingsOffline = true;
      settingsPending = null;
      clearTimeout(settingsTimer);
      renderSettings();
      notifyOffline = true;
      renderNotify();
      collectionOffline = true;
      collectionPending = null;
      collectionState = null;
      clearTimeout(collectionTimer);
      renderCollection();
      projectsOffline = true;
      renderProjects();
      casesOffline = true;
      renderCases();
    } else if (message.op === 'projects') receiveProjects(message);
    else if (message.op === 'cases') receiveCases(message);
    else if (message.op === 'notify') receiveNotify(message);
    else if (message.op === 'collection') receiveCollection(message);
    else if (message.op === 'settings') receiveSettings(message);
    else if (message.op === 'preferences' && typeof message.alwaysOnTop === 'boolean') setPinned(message.alwaysOnTop);
    else if (message.op === 'side') renderSide(message);
  };

  post({op: 'ready'});
})();
