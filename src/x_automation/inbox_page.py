"""Scripts that read X's chat page.

X encrypts chats, so no request of the page carries readable text: the page decrypts messages itself and keeps them
in the properties of its React components. A script of the driver runs beside the page and sees plain elements;
wrappedJSObject is Firefox's way to the element as the page itself sees it, with those properties.
"""

LIST = '[data-testid="dm-conversation-list"]'
LIST_AREA = '[data-testid="dm-conversation-scroller"]'
EMPTY = '[data-testid="dm-empty-inbox"]'
ROW = '[data-testid^="dm-conversation-item-"]'
MESSAGE = '[data-testid^="message-"][data-send-status]'
MESSAGE_AREA = '[data-testid="dm-message-scroller"]'
FIELD = '[data-testid="dm-composer-textarea"]'
SEND = '[data-testid="dm-composer-send-button"]'
BYTES_LEFT = '[data-testid="dm-composer-byte-counter"]'
REQUEST = '[data-testid="dm-message-request-prompt"]'
READ_ONLY = '[data-testid="dm-read-only-notice"]'
SEND_LIMIT = '[data-testid="dm-rate-limit-upsell-dialog"]'
FAILED = '[data-testid^="dm-failed-to-load"]'
LOADING = '[data-testid="dm-conversation-list-loading-footer"], [data-testid="dm-message-list-loading-indicator"]'

HELPERS = r"""
  const own = (element, prefix) => {
    const node = element.wrappedJSObject || element;
    const key = Object.keys(node).find(name => name.startsWith(prefix));
    return key ? node[key] : null;
  };
  const list = value => {
    const view = value && value.asJsReadonlyArrayView ? value.asJsReadonlyArrayView() : value, found = [];
    for (let i = 0; view && i < view.length; i++) found.push(view[i]);
    return found;
  };
  const text = value => value === null || value === undefined ? '' : String(value);
  const time = value => value ? Number(value.epochSeconds) * 1000 + Math.floor(Number(value.nanosecondsOfSecond || 0) / 1e6) : 0;
  const user = value => ({id: text(value && value.id && value.id.userIdString), handle: text(value && value.screenName),
                          name: text(value && (value.displayName || value.name || value.screenName))});
"""

# Which of the selectors is on the page, first one first.
PRESENT = """names => names.find(name => document.querySelector(name)) || null"""

ROWS = "([rows]) => {" + HELPERS + r"""
  const found = [];
  for (const element of document.querySelectorAll(rows)) {
    const props = own(element, '__reactProps$');
    const item = props && props.children && props.children.props && props.children.props.previewWithMetadata;
    if (!item) { found.push(null); continue; }
    const about = item.metadata.metadata, last = item.preview && item.preview.latestMessagePreview;
    found.push({
      id: element.getAttribute('data-testid').slice('dm-conversation-item-'.length), group: Boolean(item.isGroup), title: text(about.title),
      me: about.selfUser ? user(about.selfUser) : null, others: list(about.otherUsers).map(user),
      unread: Math.max(Number(item.unreadCount) || 0, item.isUnreadByMe ? 1 : 0),
      closed: Boolean(about.hasBeenRemovedFromGroup || about.isNonExistentGroup || item.metadata.isReadOnly),
      time: item.preview ? time(item.preview.timestamp) : 0,
      last: last && last.id ? {id: text(last.id), number: text(last.sequenceNumber), sender: user(last.sender), text: text(last.messageText),
                               kind: text(last.attachmentCategory && last.attachmentCategory.name), forwarded: Boolean(last.isForwarded)} : null,
    });
  }
  return found;
}"""

MESSAGES = "([messages]) => {" + HELPERS + r"""
  // The element belongs to X's markup; the message itself is a property of a component around it.
  const message = (element, id) => {
    let fiber = own(element, '__reactFiber$');
    for (let level = 0; fiber && level < 40; level++, fiber = fiber.return) {
      const props = fiber.memoizedProps;
      if (!props || typeof props !== 'object') continue;
      for (const name of Object.keys(props)) {
        try {
          const value = props[name];
          if (value && typeof value === 'object' && value.created && value.created.epochSeconds !== undefined && text(value.id) === id) return value;
        } catch (_) {}
      }
    }
    return null;
  };
  const found = [];
  for (const element of document.querySelectorAll(messages)) {
    const id = element.getAttribute('data-testid').slice('message-'.length), item = message(element, id);
    if (!item) { found.push(null); continue; }
    const from = item.senderInfo || {}, forwarded = item.forwardedMessage, sender = user(from.user);
    found.push({
      id, number: text(item.sequenceNumber), time: time(item.created), status: element.getAttribute('data-send-status'),
      mine: element.classList.contains('justify-end'), text: text(item.fullText || item.textContent),
      sender: {id: text(from.userId && from.userId.userIdString) || sender.id, handle: sender.handle, name: text(item.senderDisplayName) || sender.name},
      forwarded: forwarded ? {text: text(forwarded.fullText || forwarded.text)} : null,
      attachments: list(item.attachments).map(a => ({type: text(a.type && a.type.name), name: text(a.filename)})),
      edited: list(item.editHistory).length > 0, unreadable: Boolean(item.isUndecryptable),
    });
  }
  return found;
}"""

# Scrolls one screen on; says whether the list moved.
SCROLL = """([area, direction]) => {
  const element = document.querySelector(area);
  if (!element) return false;
  const before = element.scrollTop;
  element.scrollTop = before + direction * Math.max(100, element.clientHeight * 0.8);
  return Math.abs(element.scrollTop - before) > 1;
}"""
TO_TOP = """area => { const element = document.querySelector(area); if (element) element.scrollTop = 0; }"""
# What a list shows now: the ids of its rendered items and whether X is loading more.
RENDERED = """([items, loading]) => [[...document.querySelectorAll(items)].map(e => e.getAttribute('data-testid') + (e.getAttribute('data-send-status') || '')).join(' '),
  Boolean(document.querySelector(loading))]"""
# The signed-in person, named by the side navigation, for an inbox without a conversation.
OWNER = """() => {
  const link = document.querySelector('[data-testid="AppTabBar_Profile_Link"]');
  return link ? (link.getAttribute('href') || '').replace(/^\\//, '') : '';
}"""
