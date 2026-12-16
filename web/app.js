'use strict';

const $ = selector => document.querySelector(selector);
const board = $('#board');
const entries = new Map();
const busy = new Set();
const icons = {
  branch: '<circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M6 8v8m0 0c0-6 12 0 12-7"/>',
  arrow: '<path d="M6 18 18 6M6 6h12v12"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  play: '<path d="M6 4v16l13-8Z"/>',
  pass: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  warning: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 3v.1"/>',
  waiting: '<path d="M20 14a8 8 0 1 0-14 3L4 21l6-1a8 8 0 0 0 10-6Z"/><path d="M9 10a3 3 0 1 1 5 2l-2 2m0 2v.1"/>',
  ready: '<path d="m4 12 5 5L20 6"/>',
  working: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/>',
  moon: '<path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/>',
};
const statusText = {waiting:'Needs your input', ready:'Ready for review', working:'In progress'};
const checks = {pass:'Full check passed', fail:'Full check failed', stale:'Check outdated',
  running:'Checking…', interrupted:'Check interrupted', missing:'No full check'};
const icon = name => '<svg aria-hidden="true" viewBox="0 0 24 24">' + icons[name] + '</svg>';
let current, selected, online = true, generation = 0, timer;

function theme(dark) {
  document.documentElement.classList.add('theme-switch');
  requestAnimationFrame(() => requestAnimationFrame(() => document.documentElement.classList.remove('theme-switch')));
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  $('#theme').innerHTML = icon(dark ? 'sun' : 'moon');
  $('#theme').title = 'Switch to ' + (dark ? 'light' : 'dark') + ' theme';
  $('#theme').setAttribute('aria-label', $('#theme').title);
}
theme(localStorage.getItem('theme') !== 'light');
$('#theme').onclick = () => {
  theme(document.documentElement.dataset.theme !== 'dark');
  localStorage.setItem('theme', document.documentElement.dataset.theme);
};

async function request(path, id) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch('/api/' + path, {
      signal: controller.signal,
      ...(id && {method:'POST', headers:{'Content-Type':'application/json', 'X-Dispatch':'1'},
        body: JSON.stringify({id})}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
  } finally { clearTimeout(timeout); }
}

function createEntry(task) {
  const el = document.createElement('article');
  el.setAttribute('aria-labelledby', 'title-' + task.id);
  // Only static product markup is parsed. All workspace strings use textContent.
  el.innerHTML = `
    <div class="handoff">
      <div class="topline"><span class="status"></span><span class="agent"></span></div>
      <h2></h2>
      <p class="note"></p>
    </div>
    <div class="visual"></div>
    <div class="evidence">
      <div class="code">${icon('branch')}<code class="branch"></code><code class="sha"></code></div>
      <details>
        <summary><span class="verdict"></span></summary>
        <dl></dl>
      </details>
      <p class="issue"></p>
      <p class="error" role="alert" hidden></p>
    </div>
    <div class="actions">
      <span class="address"></span>
      <button class="stop">${icon('stop')}Stop</button>
      <button class="primary"></button>
    </div>`;
  const find = name => el.querySelector(name);
  find('h2').id = 'title-' + task.id;
  const selector = document.createElement('button');
  selector.className = 'select';
  selector.onclick = () => { selected = task.id; layout(); };
  find('.stop').onclick = () => act(task.id, 'stop');
  find('.primary').onclick = () => act(task.id, find('.primary').dataset.action);
  board.append(el);
  $('#queue').append(selector);
  return {el, find, selector};
}

function details(task, dl) {
  const pairs = [
    ['Worktree', task.worktree],
    ['Checked commit', task.check.rev || 'None'],
    ['File fingerprint', task.check.stamp || 'None'],
    ['Full check', task.check.at ? new Date(task.check.at).toLocaleString() +
        (task.check.ms != null ? ' · ' + task.check.ms + ' ms' : '') : 'Not run'],
    ['Handoff', new Date(task.at).toLocaleString()],
  ];
  dl.replaceChildren(...pairs.flatMap(([label, text]) => {
    const key = document.createElement('dt'), value = document.createElement('dd');
    key.textContent = label;
    value.textContent = text;
    return [key, value];
  }));
}

function update(task) {
  const {id, status, preview, check} = task;
  const entry = entries.get(id);
  const {el, find, selector} = entry;
  const digest = JSON.stringify(task);
  if (digest === entry.digest && !entry.redraw) return;
  entry.redraw = false;
  if (entry.digest && digest !== entry.digest) {
    $('#announce').textContent = task.title + '. ' + statusText[status] + '. ' +
      checks[check.state] + '. ' + preview.message;
    el.classList.remove('updated');
    requestAnimationFrame(() => el.classList.add('updated'));
  }
  entry.digest = digest;
  el.dataset.status = status;
  find('.agent').textContent = current.demo ? '' : (task.agent || 'Local') + ' · CLI';
  find('.status').innerHTML = icon(status) + statusText[status];
  find('h2').textContent = task.title;
  find('.note').textContent = task.note;
  find('.branch').textContent = task.branch;
  find('.sha').textContent = task.rev.slice(0, 8) + (task.dirty ? ' + edits' : '');
  const verdict = find('.verdict');
  verdict.dataset.state = check.state;
  verdict.innerHTML = icon(check.state === 'pass' ? 'pass' :
    check.state === 'running' ? 'working' : 'warning') + checks[check.state];
  details(task, find('dl'));
  const ready = preview.state === 'ready', starting = preview.state === 'starting';
  const outdated = preview.state === 'outdated';
  const issue = task.gone ? 'Worktree unavailable. Restore it or create a new task.' :
    check.state === 'running' ? '' :
    task.stale ? 'Files changed. Run a full check for ' + id + ' before opening.' :
    outdated ? 'Preview uses older files. Restart it to see this version.' :
    preview.state === 'error' ? preview.message : '';
  find('.issue').textContent = issue;
  find('.issue').hidden = !issue;
  const visual = find('.visual');
  if (current.demo && ready && online) {
    if (visual.querySelector('iframe')?.src !== preview.url) {
      const frame = document.createElement('iframe');
      frame.title = task.title + ' sample';
      frame.setAttribute('sandbox', '');
      frame.tabIndex = -1;
      frame.src = preview.url;
      visual.replaceChildren(frame);
    }
  } else {
    visual.textContent = !online ? 'Board offline' : starting ? 'Starting preview…' :
      task.stale || outdated ? 'Preview outdated' : preview.state === 'error' ?
      'Launch failed' : 'Preview stopped';
  }
  visual.hidden = !current.demo;
  find('.address').textContent = preview.port ? ':' + preview.port :
    preview.state === 'error' ? 'Failed' : 'Stopped';
  find('.address').dataset.state = preview.state;
  const stop = find('.stop'), primary = find('.primary');
  stop.hidden = !preview.port;
  stop.setAttribute('aria-label', 'Stop preview for ' + task.title);
  primary.innerHTML = ready ? 'Open preview' + icon('arrow') :
    starting ? 'Starting…' : icon('play') + (outdated ? 'Restart' :
      preview.state === 'error' ? 'Retry' : 'Start preview');
  primary.dataset.action = ready ? 'open' : 'start';
  primary.disabled = task.stale || !online;
  primary.setAttribute('aria-disabled', String(starting || primary.disabled));
  primary.setAttribute('aria-label', primary.textContent.trim() + ' for ' + task.title);
  stop.disabled = !online;
  if (stop.hidden && entry.restoreFocus && !primary.disabled) primary.focus({preventScroll:true});
  selector.innerHTML = '<strong></strong><span><b></b><span></span></span>';
  selector.firstChild.textContent = task.title;
  selector.querySelector('b').textContent = statusText[status];
  const previewText = {starting:'Starting', error:'Failed', off:'Stopped',
    outdated:'Outdated', ready:':' + preview.port};
  selector.lastChild.lastChild.textContent = ' · ' + previewText[preview.state] + ' · ' + checks[check.state];
  selector.dataset.status = status;
}

function layout() {
  const review = location.hash === '#review';
  board.classList.toggle('review', review);
  for (const id of ['parallel','review']) {
    const link = $('#' + id);
    if ((id === 'review') === review) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  if (!current?.tasks.length) return;
  $('#queue').hidden = !review;
  for (const [id, entry] of entries) {
    entry.el.hidden = review && id !== selected;
    entry.selector.setAttribute('aria-pressed', id === selected);
  }
}

function render(data) {
  const first = !current || !current.tasks.length;
  if (first) data.tasks.sort((a,b) => Number(b.status === 'waiting') - Number(a.status === 'waiting'));
  current = data;
  $('#project').textContent = data.project;
  $('#source').textContent = data.demo ? 'Demo · Synthetic tasks' : 'Local · CLI reports';
  if (!data.tasks.length) {
    board.innerHTML = '<section class="empty"><h2>No tasks yet</h2><p>Create a worktree from your project’s HEAD.</p>' +
      '<code>python3 dispatch.py task first --title "First change"</code></section>';
  } else {
    if (first) {
      board.innerHTML = '<aside id="queue" aria-label="Select a task"></aside>';
      selected = (data.tasks.find(t => t.status === 'ready' && !t.stale) || data.tasks[0]).id;
    }
    for (const task of data.tasks) {
      if (!entries.has(task.id)) entries.set(task.id, createEntry(task));
      if (!busy.has(task.id)) update(task);
    }
  }
  layout();
}

function schedule(ms) {
  clearTimeout(timer);
  timer = setTimeout(refresh, ms);
}

async function refresh() {
  const pass = ++generation;
  try {
    const data = await request('board');
    if (pass !== generation) return;
    online = true;
    $('#connection').hidden = true;
    render(data);
  } catch {
    if (pass !== generation) return;
    online = false;
    $('#connection').textContent = 'Dashboard offline. Reconnecting…';
    $('#connection').hidden = false;
    for (const {el, find, selector} of entries.values()) {
      selector.lastChild.textContent = 'Offline';
      el.querySelectorAll('button').forEach(button => button.disabled = true);
      find('.verdict').textContent = 'Check unavailable';
      find('.verdict').dataset.state = 'missing';
      find('.visual').textContent = 'Offline';
      find('.address').textContent = 'Unknown';
      find('.address').dataset.state = 'off';
      find('.stop').hidden = true;
    }
    if (!current) board.textContent = '';
    for (const entry of entries.values()) entry.digest = '';
  }
  if (pass === generation) schedule(current?.tasks.some(t => t.preview.state === 'starting') ? 350 : 2200);
}

async function act(id, action) {
  if (busy.has(id) || !online) return;
  if (action === 'start' && entries.get(id).find('.primary').getAttribute('aria-disabled') === 'true') return;
  const entry = entries.get(id);
  const {find} = entry;
  busy.add(id);
  ++generation;
  const button = find(action === 'stop' ? '.stop' : '.primary');
  entry.restoreFocus = button === document.activeElement;
  button.textContent = action === 'stop' ? 'Stopping…' : action === 'start' ? 'Starting…' : 'Opening…';
  button.setAttribute('aria-disabled', 'true');
  find('.error').hidden = true;
  const tab = action === 'open' ? window.open('about:blank', '_blank') : null;
  if (tab) tab.opener = null;
  try {
    const result = await request(action, id);
    if (action === 'open') {
      const url = new URL(result.preview.url);
      if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1') throw new Error('Invalid address.');
      (tab || window).location.replace(url.href);
    }
  } catch (error) {
    tab?.close();
    find('.error').textContent = error.name === 'AbortError' ?
      'No response. Check the preview status before retrying.' : error.message;
    find('.error').hidden = false;
  } finally {
    button.removeAttribute('aria-disabled');
    find('.stop').innerHTML = icon('stop') + 'Stop';
    busy.delete(id);
    entry.redraw = true;
    await refresh();
    entry.restoreFocus = false;
  }
}

window.addEventListener('hashchange', layout);
refresh();
