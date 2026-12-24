"""An invented page that keeps its data the way X's chat page does: in the properties of its elements.

Lists render only the part in view, older messages load at the top, the message field sends on Enter, and the
Send button exists only while there is something to send.
"""

ME, ANN = "1000", "2000"
FIRST = 1_700_000_000_000

HTML = r"""<!doctype html><title>Chat / X</title>
<style>body{margin:0;display:flex;font:14px sans-serif} .area{height:400px;overflow-y:auto;position:relative} #list{width:300px} #panel{width:500px}
 .item{position:absolute;left:0;right:0;height:56px;box-sizing:border-box;border:1px solid #ccc;overflow:hidden} a{display:block;height:100%}</style>
<nav><a data-testid="AppTabBar_Profile_Link" href="/max">me</a></nav><div id="list"></div><div id="panel"></div>
<script>
const ME = '1000', FIRST = 1700000000000, EPOCH = 1288834974657n;
class Id { constructor(v) { this.v = v } get userIdString() { return this.v } }
class User { constructor(id, handle, name) { this.a = [id, handle, name] } get id() { return new Id(this.a[0]) } get screenName() { return this.a[1] } get displayName() { return this.a[2] } }
class Time { constructor(ms) { this.ms = ms } get epochSeconds() { return BigInt(Math.floor(this.ms / 1000)) } get nanosecondsOfSecond() { return this.ms % 1000 * 1e6 } }
class List { constructor(items) { this.items = items } asJsReadonlyArrayView() { return this.items } }
class Number_ { constructor(ms, n) { this.num = ((BigInt(ms) - EPOCH) << 22n) + BigInt(n) } toString() { return String(this.num) } }
class Message {
  constructor(values) { Object.assign(this, {v: values}) }
  get id() { return this.v.id } get created() { return new Time(this.v.ms + 7) } get sequenceNumber() { return new Number_(this.v.ms, this.v.n) }
  get senderInfo() { return {userId: this.v.from.id, user: this.v.from} } get senderDisplayName() { return this.v.from.displayName }
  get textContent() { return this.v.text } get fullText() { return this.v.full || null }
  get attachments() { return new List(this.v.files || []) } get editHistory() { return new List(this.v.edits || []) }
  get isUndecryptable() { return Boolean(this.v.lost) } get forwardedMessage() { return this.v.forwarded || null }
}
const me = new User(ME, 'max', 'Max Owner'), ann = new User('2000', 'ann', 'Ann'), bob = new User('3000', 'bob', 'Bob');
const text = (n, from, ms, words, more) => new Message({id: 'm' + n, n, from, ms, text: words, ...more});
const chats = {};
const annChat = [];
for (let n = 0; n < 60; n++) annChat.push(text(n, n % 2 ? me : ann, FIRST + n * 1000, 'line ' + n));
annChat[59] = text(59, ann, FIRST + 59000, 'short', {full: 'the whole text', files: [{type: {name: 'Image'}, filename: 'a.png'}, {}], edits: [1]});
annChat[58] = text(58, ann, FIRST + 58000, '', {lost: true});
annChat[57] = text(57, me, FIRST + 57000, '', {forwarded: {text: 'passed on'}});
chats['1000:2000'] = {people: [ann], messages: annChat, unread: 2};
chats['g77'] = {people: [ann, bob], title: 'Trip', group: true, messages: [text(1, bob, FIRST - 5000, 'plan')], draft: 'unsent'};
chats['1000:3000'] = {people: [bob], messages: [text(1, bob, FIRST - 9000, 'hey')], request: true};
for (let n = 0; n < 40; n++) chats['1000:' + (5000 + n)] = {people: [new User(String(5000 + n), 'p' + n, 'P' + n)], messages: [text(1, me, FIRST - 1e6 - n * 1000, 'old')]};
const order = Object.keys(chats), left = document.querySelector('#list'), right = document.querySelector('#panel');
const make = (parent, tag, id, more) => { const e = document.createElement(tag); if (id) e.dataset.testid = id; Object.assign(e, more || {}); parent.append(e); return e; };
let loadedChats = 20;

function row(id, top) {
  const chat = chats[id], last = chat.messages.at(-1), e = make(area, 'div', 'dm-conversation-item-' + id, {className: 'item'});
  e.style.top = top + 'px';
  const link = make(e, 'a', '', {textContent: chat.people[0].displayName, href: '/i/chat/' + id.replace(':', '-')});
  link.onclick = event => { event.preventDefault(); history.pushState({}, '', link.href); render(); };
  const about = {title: chat.title || '', selfUser: me, otherUsers: new List(chat.people), hasBeenRemovedFromGroup: false, isNonExistentGroup: false};
  const preview = {timestamp: new Time(last.v.ms + 90000), latestMessagePreview: {id: last.id, sender: last.v.from, messageText: last.v.full || last.v.text,
                   sequenceNumber: last.sequenceNumber, attachmentCategory: last.v.files ? {name: 'PHOTOS'} : null, isForwarded: false}};
  e['__reactProps$x1'] = {children: {props: {rowHref: link.href, previewWithMetadata: {preview, metadata: {metadata: about, isReadOnly: false},
                          isUnreadByMe: Boolean(chat.unread), unreadCount: chat.unread || 0, isGroup: Boolean(chat.group)}}}};
}
let area;
function drawList() {
  for (const e of [...area.querySelectorAll('.item')]) e.remove();
  const from = Math.max(0, Math.floor(area.scrollTop / 56) - 1);
  for (let i = from; i < Math.min(loadedChats, from + 10); i++) row(order[i], i * 56);
  area.firstChild.style.height = loadedChats * 56 + 'px';
  if (area.scrollTop + 400 > loadedChats * 56 * 0.75 && loadedChats < order.length && !area.waiting) {
    area.waiting = make(left, 'p', 'dm-conversation-list-loading-footer', {textContent: '…'});
    setTimeout(() => { loadedChats = Math.min(order.length, loadedChats + 20); area.waiting.remove(); area.waiting = null; drawList(); }, 700);
  }
}
make(left, 'div', 'dm-conversation-list');
area = make(left.firstChild, 'div', 'dm-conversation-scroller', {className: 'area'});
make(area, 'div'); area.onscroll = drawList;
setTimeout(drawList, 300);  // decrypted a moment later

function render() {
  right.replaceChildren();
  const id = decodeURIComponent(location.pathname.split('/')[3] || '').replace('-', ':'), chat = chats[id];
  if (!chat) return;
  fetch('/marked-read', {method: 'POST', body: id});
  const box = make(right, 'div', 'dm-message-scroller', {className: 'area'}); make(box, 'div');
  let loaded = Math.min(20, chat.messages.length), waiting = false;
  const draw = () => {
    for (const e of [...box.querySelectorAll('.item')]) e.remove();
    const shown = chat.messages.slice(-loaded), from = Math.max(0, Math.floor(box.scrollTop / 56) - 1);
    box.firstChild.style.height = shown.length * 56 + 'px';
    for (let i = from; i < Math.min(shown.length, from + 10); i++) {
      const m = shown[i], e = make(box, 'div', 'message-' + m.id, {className: 'item ' + (m.v.from === me ? 'justify-end' : 'justify-start'), textContent: m.v.text});
      e.dataset.sendStatus = m.v.status || 'sent'; e.style.top = i * 56 + 'px';
      make(e, 'span', 'message-text-' + m.id);  // other elements share the prefix
      e['__reactFiber$x1'] = {memoizedProps: {className: 'x', get broken() { throw new Error('no') }}, return: {memoizedProps: null, return: {memoizedProps: {messageItem: m}, return: null}}};
    }
    if (box.scrollTop < 60 && loaded < chat.messages.length && !waiting) {
      waiting = true;
      setTimeout(() => { const more = Math.min(20, chat.messages.length - loaded); loaded += more; waiting = false; draw(); box.scrollTop += more * 56; draw(); }, 400);
    }
  };
  box.onscroll = draw; draw(); box.scrollTop = 1e6; draw();
  if (chat.request) return void make(right, 'div', 'dm-message-request-prompt', {textContent: 'Accept?'});
  const field = make(right, 'textarea', 'dm-composer-textarea', {value: chat.draft || ''});
  const buttons = () => {
    for (const name of ['dm-composer-send-button', 'dm-composer-byte-counter']) right.querySelector('[data-testid=' + name + ']')?.remove();
    if (!field.value.trim()) return;
    const over = new TextEncoder().encode(field.value).length > 1000;
    make(right, 'button', 'dm-composer-send-button', {textContent: 'Send', disabled: over, onclick: send});
    if (over) make(right, 'span', 'dm-composer-byte-counter', {textContent: '-1'});
  };
  const send = () => {
    const words = field.value, ms = FIRST + 1e6 + chat.messages.length, n = chat.messages.length;
    fetch('/sent', {method: 'POST', body: words});
    field.value = ''; buttons();
    const m = text('s' + n, me, ms, words, {n, status: 'pending'}); chat.messages.push(m); loaded++; draw(); box.scrollTop = 1e6; draw();
    if (words !== 'stuck') setTimeout(() => { m.v.status = words === 'refused' ? 'failed' : 'sent'; draw(); }, 500);
  };
  field.addEventListener('input', buttons);
  field.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(); } });
  buttons();
}
addEventListener('popstate', render); render();
</script>"""
