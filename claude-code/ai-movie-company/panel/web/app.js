(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const str = value => typeof value === 'string' ? value : '';
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const pin = byId('pin');
  const looks = byId('looks');
  const lookRadios = [...looks.querySelectorAll('input[type="radio"]')];
  const validLook = value => ['blue', 'mint', 'lavender', 'gray'].includes(value);
  const scope = byId('chat-scope');
  const history = byId('chat-history');
  const newChat = byId('chat-new');
  const log = byId('chat-log');
  const chatText = byId('chat-text');
  const send = byId('chat-send');
  const composer = byId('chat-form');
  const chatStatus = byId('chat-status');
  const chatError = byId('chat-error');
  const words = {
    en: {
      loadingHistory: 'Loading history…', waiting: 'Waiting for a reply…', loadingChat: 'Loading chat…',
      chooseChat: 'Choose a chat or start a new one.', emptyHistory: 'No chats yet.',
      noChat: 'No chat selected', untitled: 'Untitled', current: 'Current chat', newChat: 'New chat',
      connectFailed: 'Could not connect to the chat.', actionFailed: 'Could not complete the action.',
      user: 'You', assistant: 'Elsa', system: 'System', error: 'Error', message: 'Message',
    },
    ru: {
      loadingHistory: 'Загружаем историю…', waiting: 'Ждём ответ…', loadingChat: 'Загружаем чат…',
      chooseChat: 'Выберите чат или начните новый.', emptyHistory: 'Чатов пока нет.',
      noChat: 'Чат не выбран', untitled: 'Без названия', current: 'Текущий чат', newChat: 'Новый разговор',
      connectFailed: 'Не удалось подключиться к чату.', actionFailed: 'Не удалось выполнить действие.',
      user: 'Вы', assistant: 'Эльза', system: 'Система', error: 'Ошибка', message: 'Сообщение',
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
  }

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
        if (!title) options.push(chatOption('untitled', chat.id, suffix));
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
    } else if (message.op === 'disconnected') setLook();
    else if (message.op === 'preferences' && typeof message.alwaysOnTop === 'boolean') setPinned(message.alwaysOnTop);
    else if (message.op === 'side') renderSide(message);
  };

  post({op: 'ready'});
})();
