'use strict';

const list = $('#sessions');
const search = $('#search');
const filters = [...document.querySelectorAll('[data-filter]')];
const labels = {working:'Working', waiting:'Waiting', done:'Done', stopped:'Stopped', idle:'Idle', unknown:'History'};
const rows = new Map();
let sessions = [], selected = 'all', timer, pending = false;

function since(seconds) {
  if (!seconds) return '—';
  const elapsed = Math.max(0, Math.floor(Date.now()/1000 - seconds));
  if (elapsed < 10) return 'Just now';
  if (elapsed < 60) return elapsed + 's ago';
  if (elapsed < 3600) return Math.floor(elapsed/60) + 'm ago';
  if (elapsed < 86400) return Math.floor(elapsed/3600) + 'h ago';
  const date = new Date(seconds * 1000);
  const year = date.getFullYear() === new Date().getFullYear() ? undefined : 'numeric';
  return date.toLocaleDateString('en', {month:'short', day:'numeric', year});
}

function createRow(session) {
  const item = $('#session').content.firstElementChild.cloneNode(true);
  const link = item.querySelector('a');
  link.href = '#session/' + session.id;
  item.querySelector('.branch').insertAdjacentHTML('afterbegin', icon('branch'));
  item.querySelector('.go').insertAdjacentHTML('beforeend', icon('next'));
  const parts = {};
  for (const selector of ['a bdi', '.project', '.branch', 'code', '.state', '.activity', 'time']) {
    parts[selector] = item.querySelector(selector);
  }
  return {item, parts, link};
}

function update(row, session) {
  const {item, parts, link} = row;
  const {title, project, branch, status, action, updated, helpers} = session;
  const label = labels[status];
  const activity = helpers ? action + ' · ' + helpers + (helpers === 1 ? ' active agent' : ' active agents') : action;
  const values = {'a bdi': title, '.project': project, code: branch, '.state':label,
    '.activity':activity, time:since(updated)};
  for (const [selector, value] of Object.entries(values)) {
    if (parts[selector].textContent !== value) parts[selector].textContent = value;
  }
  if (row.updated !== updated) {
    parts.time.title = updated ? new Date(updated*1000).toLocaleString() : 'No timestamp';
    if (updated) parts.time.dateTime = new Date(updated*1000).toISOString();
    else parts.time.removeAttribute('datetime');
    row.updated = updated;
  }
  const actionText = session.hasResult ? 'View result' : 'Details';
  link.setAttribute('aria-label', actionText + ' · ' + title + ' · ' + project + ' · ' + label);
  item.querySelector('.go span').textContent = actionText;
  item.dataset.result = String(session.hasResult);
  parts['.branch'].hidden = !branch;
  item.dataset.state = status;
}

function message(title, copy, reset = false) {
  $('#message').hidden = false;
  $('#message h2').textContent = title;
  $('#message p').textContent = copy;
  const button = $('#message button');
  button.hidden = !reset;
  button.textContent = 'Clear filters';
  button.onclick = () => {
    search.value = '';
    selected = 'all';
    render();
    search.focus();
  };
}

function included(session, filter) {
  return filter === 'all' || filter === session.status || (filter === 'results' && session.hasResult);
}

function render() {
  const waiting = sessions.filter(s => s.status === 'waiting');
  const attention = $('#attention');
  attention.hidden = !waiting.length;
  if (waiting.length) {
    attention.href = '#session/' + waiting[0].id;
    attention.querySelector('span').textContent = (waiting.length > 1 ? waiting.length + ' waiting' : 'Waiting') + ' ·';
    attention.querySelector('bdi').textContent = waiting[0].title;
  }
  const needle = search.value.trim().toLocaleLowerCase();
  const matches = sessions.filter(s =>
    [s.title, s.project, s.branch].some(value => value.toLocaleLowerCase().includes(needle)));
  for (const button of filters) {
    const filter = button.dataset.filter;
    button.setAttribute('aria-pressed', String(filter === selected));
    button.querySelector('span').textContent = matches.filter(s => included(s, filter)).length;
  }
  const shown = matches.filter(s => included(s, selected));
  const announcement = shown.length + ' matching sessions';
  if ($('#announce').textContent !== announcement) $('#announce').textContent = announcement;
  const focused = document.activeElement;
  const visible = new Set(shown.map(s => s.id));
  for (const [id, row] of rows) {
    if (!visible.has(id)) {
      row.item.remove();
      rows.delete(id);
    }
  }
  shown.forEach((s, index) => {
    if (!rows.has(s.id)) rows.set(s.id, createRow(s));
    const row = rows.get(s.id);
    update(row, s);
    if (list.children[index] !== row.item) list.insertBefore(row.item, list.children[index] || null);
  });
  if (list.contains(focused) && document.activeElement !== focused) focused.focus({preventScroll:true});
  if (focused.matches('.open') && !focused.isConnected) search.focus({preventScroll:true});
  $('#message').hidden = true;
  if (!sessions.length) message('No sessions yet', 'Start a chat in Codex to see it here. Projects work independently.');
  else if (!shown.length && !needle && selected === 'results') {
    message('No session results yet', 'Connect a project and complete a Codex turn in that checkout. Its result will appear here.', true);
  }
  else if (!shown.length) message('No matching sessions', 'Try another project, branch or activity filter.', true);
}

function unavailable(state) {
  $('#attention').hidden = true;
  const messages = {
    missing:['No local sessions yet', 'Start a Codex chat in a connected folder to see its stages and checks here. Projects also work without Codex.'],
    unavailable:['Can’t read the Codex index', 'Check the file permissions and Codex version. Dispatch will keep trying.'],
    offline:['Disconnected from Dispatch', 'Check the local server. If you restarted it, use the new URL in your terminal.'],
  };
  $('#sync').textContent = state === 'missing' ? 'Optional' : 'Retrying…';
  $('#sync').dataset.live = state === 'missing' ? 'optional' : 'false';
  $('.tools').hidden = true;
  $('#about').hidden = true;
  sessions = [];
  rows.clear();
  list.replaceChildren();
  message(...messages[state]);
  if (state === 'offline') {
    $('#comparison').hidden = true;
    for (const card of connectedCards.values()) card.suspend();
    layoutProjects();
    $('#connect-actions').hidden = true;
  }
  if ($('#announce').textContent !== messages[state][0]) $('#announce').textContent = messages[state][0];
}

async function refresh() {
  if (pending || $('#overview').hidden) return;
  pending = true;
  clearTimeout(timer);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch('/api/sessions', {
      headers:{'X-Dispatch':'1'}, cache:'no-store', signal:controller.signal,
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    updateSetup(data);
    if (data.state !== 'connected') return unavailable(data.state);
    sessions = data.sessions;
    $('.tools').hidden = !sessions.length;
    $('#about').hidden = !sessions.length;
    $('#sync').dataset.live = 'true';
    $('#sync').textContent = 'Updated ' + new Date().toLocaleTimeString('en-GB');
    render();
  } catch {
    unavailable('offline');
  } finally {
    pending = false;
    clearTimeout(timeout);
    const delay = choosing || connecting ? 350 : connectedCards.size ? 1200 : 2500;
    timer = setTimeout(refresh, document.hidden ? 15000 : delay);
  }
}

for (const button of filters) button.onclick = () => { selected = button.dataset.filter; render(); };
search.oninput = render;
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
