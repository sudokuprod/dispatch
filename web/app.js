'use strict';

const board = $('#board');
const entries = new Map();
const busy = new Set();
const statusText = {waiting:'Needs your input', ready:'Ready for review', working:'In progress'};
const checks = {pass:'Full check passed', fail:'Full check failed', stale:'Check outdated',
  running:'Checking…', interrupted:'Check interrupted', missing:'No full check'};
let current, selected, online = true, generation = 0, timer;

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
  if (!current.demo) {
    visual.classList.add('live');
    displayFrame(visual, task, task.title, online);
  } else if (ready && online) {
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
      if (current?.demo) find('.visual').textContent = 'Offline';
      else clearFrame(find('.visual'));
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
      const url = localPreview(result.preview);
      if (!url) throw new Error('Invalid address.');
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
$('#board').textContent = 'Reading worktrees…';
refresh();
$('#startup-hint').hidden = true;
