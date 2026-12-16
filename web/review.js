'use strict';

// The URL fragment keeps the session identity out of HTTP request logs for the page.
const review = $('#review');
const overview = $('#overview');
const primary = $('#launch');
const stopButton = $('#end');
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const checkText = {pass:'Full check passed', fail:'Full check failed', stale:'Check outdated',
  running:'Full check running', interrupted:'Check interrupted', missing:'No full check recorded'};
const phase = {pending:'Pending', completed:'Completed', in_progress:'In progress'};
const stageCopy = {plan:'plan', reported:'Agent updates'};
const providers = {connected:'Connected project', workspace:'Worktree', result:'Agent result', companion:'Local Dispatch', checks:'Worktree'};
let active, lastRow, savedScroll = 0, version = 0, reviewTimer, busy = false, details;
$('#back').insertAdjacentHTML('afterbegin', icon('back'));
$('#chat').insertAdjacentHTML('beforeend', icon('arrow'));
stopButton.insertAdjacentHTML('afterbegin', icon('stop'));

function setText(selector, text) {
  const el = $(selector);
  if (el.textContent !== text) el.textContent = text;
}

function clock(value, day = false) {
  if (!value) return '';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '';
  return date.toLocaleString('en-GB', day
    ? {day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'}
    : {hour:'2-digit', minute:'2-digit'});
}

function duration(ms) {
  if (!Number.isFinite(ms)) return '';
  return ms < 1000 ? ms + ' ms' : (ms/1000).toFixed(1) + ' s';
}

const stepLists = new WeakMap();
function renderSteps(selector, items) {
  const el = $(selector);
  const signature = JSON.stringify(items);
  if (stepLists.get(el) === signature) return;
  stepLists.set(el, signature);
  const fragment = document.createDocumentFragment();
  for (const {text, status, detail, title} of items) {
    const row = document.createElement('li');
    row.dataset.phase = status || '';
    const name = document.createElement('bdi');
    name.textContent = text;
    const label = document.createElement('span');
    label.textContent = detail;
    if (title) label.title = title;
    row.append(name, label);
    fragment.append(row);
  }
  el.replaceChildren(fragment);
  el.hidden = !items.length;
}

const recentLimit = 7;
const feedToggle = $('#feed-toggle');
const feedList = $('#activity-feed');
const feedLabels = {running:'Running', pass:'Passed', fail:'Failed', stopped:'Stopped',
  unknown:'No verdict', interrupted:'Interrupted', stale:'Outdated'};

function feedText(tag, text, style) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (style) node.className = style;
  return node;
}

function fileList(files) {
  const list = document.createElement('ul');
  for (const file of files) {
    const item = document.createElement('li');
    const path = feedText('code', file.path);
    path.dir = 'ltr';
    const changes = document.createElement('span');
    if (file.action) changes.append(feedText('span', file.action, 'file-action'));
    addDelta(changes, file);
    item.append(path, changes);
    list.append(item);
  }
  return list;
}

function feedEntry(entry, agent) {
  const row = document.createElement('li');
  row.dataset.kind = entry.kind;
  row.dataset.state = entry.state;
  const heading = document.createElement('div');
  const label = feedText('strong', entry.title);
  const source = entry.kind === 'verification' ? 'Dispatch' : agent;
  const older = new Date(entry.at).toDateString() !== new Date().toDateString();
  const stamp = feedText('span', [source, clock(entry.at, older)].filter(Boolean).join(' · '), 'event-source');
  stamp.title = clock(entry.at, true);
  heading.append(label, stamp);
  row.append(heading);

  let status = feedLabels[entry.state];
  const facts = [];
  if (entry.recovered) status = entry.afterEdits ? 'Passed after edits' : 'Passed on retry';
  if (entry.state === 'fail' && entry.failed) status = entry.failed + ' failed';
  if (entry.state === 'pass' && !entry.recovered && Number.isInteger(entry.passed)) {
    status = entry.passed + ' passed';
  } else if (Number.isInteger(entry.passed)) {
    facts.push(entry.passed + (entry.recovered ? ' passing' : ' passed'));
  }
  if (entry.code && entry.state !== 'pass') facts.push('exit ' + entry.code);
  if (Number.isFinite(entry.ms)) facts.push(duration(entry.ms));
  if (status && entry.kind !== 'turn' && entry.kind !== 'files') {
    const line = feedText('p', '', 'event-detail');
    line.append(feedText('span', status, 'event-state'));
    for (const fact of facts) line.append(' · ', feedText('span', fact, 'event-fact'));
    row.append(line);
  }
  if (entry.problem && !(entry.failed && entry.problem === 'Tests failed')) {
    row.append(feedText('p', entry.problem, 'event-problem'));
  }

  const files = entry.files || [];
  if (files.length) row.append(fileList(files.slice(0, 3)));
  if (files.length > 3) {
    const more = document.createElement('details');
    const count = files.length - 3;
    more.append(feedText('summary', count + (count === 1 ? ' more file' : ' more files')), fileList(files.slice(3)));
    row.append(more);
  }
  if (entry.hiddenFiles) {
    const hidden = entry.hiddenFiles === 1 ? '1 hidden path' : entry.hiddenFiles + ' hidden paths';
    row.append(feedText('p', hidden, 'event-detail'));
  }
  return row;
}

// Count only reported edits. A file can appear in several patches, and
// some providers report paths without line counts.
function collectFiles(entries) {
  const paths = new Map();
  let added = 0, removed = 0, hidden = 0;
  for (const entry of entries) {
    hidden += entry.hiddenFiles || 0;
    for (const change of entry.files || []) {
      const file = paths.get(change.path) || {path:change.path, added:0, removed:0, edits:0};
      file.entry = entry.id;
      file.action = change.action;
      file.edits++;
      file.added += change.added || 0;
      file.removed += change.removed || 0;
      added += change.added || 0;
      removed += change.removed || 0;
      paths.set(file.path, file);
    }
  }
  return {paths, added, removed, hidden};
}

function addDelta(el, file) {
  if (file.added) el.append(feedText('span', '+' + file.added, 'added'));
  if (file.removed) el.append(feedText('span', '−' + file.removed, 'removed'));
}

function jumpToEdit(file) {
  const row = feedRows.get(file.entry)?.row;
  if (!row) return;
  const path = [...row.querySelectorAll('code')].find(el => el.textContent === file.path);
  if (!path) return;
  eventFilter = 'files';
  limitFeed(true);
  const more = path.closest('details');
  if (more) more.open = true;
  path.tabIndex = -1;
  path.focus({preventScroll:true});
  path.scrollIntoView({block:'center'});
}

function folderList(files, openFolders, expand) {
  const root = {dirs:new Map(), files:[]};
  for (const file of files) {
    const parts = file.path.split('/');
    parts.pop();
    let dir = root;
    for (const part of parts) {
      if (!dir.dirs.has(part)) dir.dirs.set(part, {dirs:new Map(), files:[]});
      dir = dir.dirs.get(part);
    }
    dir.files.push(file);
  }

  function render(dir, prefix) {
    const list = document.createElement('ul');
    for (let [name, child] of dir.dirs) {
      // Collapse chains of single directories into one readable label.
      while (!child.files.length && child.dirs.size === 1) {
        const [part, next] = child.dirs.entries().next().value;
        name += '/' + part;
        child = next;
      }
      const path = prefix + name + '/';
      const item = document.createElement('li');
      const group = document.createElement('details');
      group.open = openFolders.get(path) ?? expand;
      const title = feedText('summary', name + '/');
      title.dataset.path = path;
      group.append(title, render(child, path));
      item.append(group);
      list.append(item);
    }
    for (const file of dir.files) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.dataset.path = file.path;
      const name = feedText('code', file.path.slice(prefix.length));
      name.dir = 'ltr';
      const facts = document.createElement('span');
      if (file.edits > 1) facts.append(feedText('span', file.edits + ' edits'));
      else if (file.action) facts.append(feedText('span', file.action));
      addDelta(facts, file);
      facts.insertAdjacentHTML('beforeend', icon('next'));
      button.append(name, facts);
      button.title = 'Show latest edit of ' + file.path;
      button.onclick = () => jumpToEdit(file);
      item.append(button);
      list.append(item);
    }
    return list;
  }
  return render(root, '');
}

let lastFileList;
function showFiles(entries, reset) {
  const files = collectFiles(entries);
  const count = files.paths.size;
  const ordered = [...files.paths.values()].sort((a, b) => a.path.localeCompare(b.path));
  const signature = JSON.stringify([ordered, files.hidden]);
  if (!reset && lastFileList === signature) return;
  lastFileList = signature;
  const tree = $('#file-tree'), jump = $('#to-files');
  const focus = tree.contains(document.activeElement) && document.activeElement.dataset.path;
  const scroll = reset ? 0 : tree.scrollTop;
  const folders = new Map();
  if (!reset) {
    for (const title of tree.querySelectorAll('summary')) folders.set(title.dataset.path, title.parentElement.open);
  }
  $('#session-files').hidden = jump.hidden = !count;
  tree.replaceChildren();
  if (!count) return;
  const label = count + (count === 1 ? ' file' : ' files');
  setText('#file-heading', 'Changed files · ' + count);
  jump.replaceChildren(feedText('span', label));
  addDelta(jump, files);
  jump.insertAdjacentHTML('beforeend', icon('next'));
  $('#file-totals').replaceChildren();
  addDelta($('#file-totals'), files);
  const scope = ['Select a file for its latest edit.'];
  if (files.added || files.removed) scope.push('Totals include repeat edits.');
  if (files.hidden) scope.push('Some paths are hidden.');
  setText('#file-scope', scope.join(' '));
  tree.append(...folderList(ordered, folders, count <= 12).children);
  tree.scrollTop = scroll;
  if (focus) {
    const next = [...tree.querySelectorAll('[data-path]')].find(el => el.dataset.path === focus);
    (next || $('#file-heading')).focus({preventScroll:true});
  }
}

$('#to-files').onclick = () => {
  $('#file-heading').focus({preventScroll:true});
  $('#session-files').scrollIntoView({block:'start'});
};

const eventButtons = [...document.querySelectorAll('#feed-filters button')];
let eventFilter = 'all';

function limitFeed(expanded) {
  const rows = [...feedList.children];
  const matches = {
    all:rows,
    files:rows.filter(row => row.dataset.kind === 'files'),
    checks:rows.filter(row => ['check','verification'].includes(row.dataset.kind)),
    issues:rows.filter(row => row.dataset.issue === 'true'),
  };
  if (!matches[eventFilter].length) eventFilter = 'all';
  const filtered = matches[eventFilter];
  const seen = new Set();
  const recent = filtered.filter(row => {
    // Surface distinct actions even when several turns had no tool events.
    const title = row.querySelector('strong').textContent;
    if (row.dataset.kind !== 'turn' || !['Turn started', 'Turn completed'].includes(title)) return true;
    if (seen.has(title)) return false;
    seen.add(title);
    return true;
  }).slice(0, recentLimit);
  const collapsible = recent.length < filtered.length;
  const visible = expanded && collapsible ? filtered : recent;
  const showFilters = matches.files.length || matches.checks.length || matches.issues.length;
  $('#feed-filters').hidden = !showFilters;
  for (const button of eventButtons) {
    const filter = button.dataset.events;
    const count = matches[filter].length;
    button.hidden = !count;
    button.setAttribute('aria-pressed', String(eventFilter === filter));
    const label = button.querySelector('span');
    if (label && label.textContent !== String(count)) label.textContent = count;
  }
  feedToggle.hidden = !collapsible;
  feedToggle.setAttribute('aria-expanded', String(expanded && collapsible));
  setText('#feed-toggle', expanded ? 'Show recent' : 'Show all ' + filtered.length);
  for (const row of rows) row.hidden = !visible.includes(row);
  setText('#filtered-count', 'Showing ' + visible.length + ' of ' + filtered.length + ' events');
}
feedToggle.onclick = () => limitFeed(feedToggle.getAttribute('aria-expanded') !== 'true');
for (const button of eventButtons) {
  button.onclick = () => {
    eventFilter = button.dataset.events;
    limitFeed(false);
  };
}

// Reuse unchanged entries. Polling should preserve expanded file lists and keyboard focus.
const feedRows = new Map();
function replaceEntry(old, row) {
  const more = row.querySelector('details');
  if (more && old.querySelector('details[open]')) more.open = true;
  const focus = old.contains(document.activeElement) && document.activeElement;
  old.replaceWith(row);
  if (!focus) return;
  const target = focus.matches('code')
    ? [...row.querySelectorAll('code')].find(el => el.textContent === focus.textContent)
    : more?.querySelector('summary');
  if (target?.matches('code')) target.tabIndex = -1;
  (target || feedList).focus({preventScroll:true});
}

function showFeed(data, reset) {
  const entries = data.feed?.entries || [];
  const agent = agentName(data);
  if (reset) {
    feedList.replaceChildren();
    feedRows.clear();
    eventFilter = 'all';
  }
  const ids = new Set(entries.map(entry => entry.id));
  for (const [id, old] of feedRows) {
    if (ids.has(id)) continue;
    old.row.remove();
    feedRows.delete(id);
  }
  let failures = 0, stopped = 0, retries = 0, next = feedList.firstChild;
  for (const entry of [...entries].reverse()) {
    const failed = entry.state === 'fail';
    const interrupted = ['stopped','interrupted'].includes(entry.state);
    if (failed) failures++;
    if (interrupted) stopped++;
    if (entry.recovered) retries++;
    const signature = JSON.stringify([agent, entry]);
    let cached = feedRows.get(entry.id);
    if (cached?.signature !== signature) {
      const row = feedEntry(entry, agent);
      row.dataset.issue = String(failed || interrupted || Boolean(entry.recovered));
      if (cached) {
        if (cached.row === next) next = row;
        replaceEntry(cached.row, row);
      }
      cached = {row, signature};
      feedRows.set(entry.id, cached);
    }
    if (cached.row !== next) feedList.insertBefore(cached.row, next);
    next = cached.row.nextSibling;
  }
  const focus = [...feedList.children].findIndex(row => row.contains(document.activeElement));
  limitFeed(!reset && (feedToggle.getAttribute('aria-expanded') === 'true' || focus >= recentLimit));
  showFiles(entries, reset);
  const actions = entries.filter(entry => entry.kind !== 'turn');
  const summary = [];
  // When checks are the only actions the filter already gives their count.
  if (actions.some(entry => !['check','verification'].includes(entry.kind))) {
    summary.push(actions.length + (actions.length === 1 ? ' action' : ' actions'));
  }
  if (failures) summary.push(failures + ' failed');
  if (stopped) summary.push(stopped + ' stopped');
  if (retries) summary.push(retries + (retries === 1 ? ' retry passed' : ' retries passed'));
  if (!actions.length) {
    summary.push(data.status === 'working' ? 'Waiting for file changes or checks.' : 'No file changes or checks recorded.');
  }
  setText('#feed-summary', summary.join(' · '));
  $('#feed-summary').hidden = !summary.length;
  $('#feed-limit').hidden = !data.feed?.truncated;
}

let planChosen = false;
$('#session-plan summary').addEventListener('click', () => { planChosen = true; });

function showStages(data, reset) {
  const {stageSource} = data;
  const generic = ['Turn started','Turn completed','Turn interrupted','No recent details','Used a tool'];
  const stages = stageSource === 'events' ? (data.stages || []).filter(s => !generic.includes(s.text)) :
    stageCopy[stageSource] ? data.stages || [] : [];
  const plan = $('#session-plan');
  const isPlan = stageSource === 'plan';
  if (reset || plan.dataset.source !== stageSource) planChosen = false;
  if (!planChosen && (reset || plan.dataset.source !== stageSource || plan.dataset.narrow !== String(narrowReview.matches))) {
    plan.open = !narrowReview.matches && stages.length <= 4 && (stageSource !== 'events' || !data.feed?.entries?.some(e => e.kind === 'files'));
  }
  plan.dataset.narrow = String(narrowReview.matches);
  plan.dataset.source = stageSource;
  plan.hidden = !stages.length;
  const complete = stages.filter(s => s.status === 'completed').length;
  const current = isPlan ? stages.find(s => s.status === 'in_progress') : stages.at(-1);
  setText('#stage-current', current?.text || '');
  setText('#stage-progress', isPlan ? complete + ' of ' + stages.length + ' done' : String(stages.length));
  const history = $('#update-history');
  history.hidden = !data.updateHistory?.length;
  renderSteps('#update-history ol', (data.updateHistory || []).map(s => ({
    text:s.text, detail:clock(s.at, true),
  })));
  $('#updates').hidden = !data.updates?.length;
  renderSteps('#updates ol', (data.updates || []).map(s => ({
    text:s.text, detail:clock(s.at), title:clock(s.at, true),
  })));
  setText('#stage-source', isPlan ? agentName(data) + ' plan' : stageCopy[stageSource] || 'Latest turn activity');
  renderSteps('#timeline', stages.map((s, i) => ({
    text:s.text, detail:phase[s.status] || clock(s.at), title:clock(s.at, true),
    status:s.status || (i === stages.length-1 ? 'latest' : ''),
  })));
}

function showCheck(result) {
  showProblem($('#check-problem'), result);
  const check = result?.check || {state:'missing'};
  const state = result?.stale && check.state === 'pass' ? 'stale' : check.state;
  const verdict = $('#check');
  verdict.dataset.state = state;
  verdict.innerHTML = icon(state === 'pass' ? 'pass' :
    ['fail', 'stale', 'interrupted'].includes(state) ? 'warning' : 'working');
  verdict.append(verdictText(result, state));
  const command = result?.kind === 'connected' && result.checkLabel;
  $('#check-command').hidden = !command;
  setText('#check-command', command || '');
  const steps = check.steps || [];
  const single = result?.kind === 'connected' && steps.length === 1 && steps[0].name === 'Project check'
    && state === (steps[0].ok ? 'pass' : 'fail') ? steps[0] : null;
  const rev = check.rev !== result?.rev ? check.rev?.slice(0,8) : '';
  const facts = [rev, clock(check.at, true)].filter(Boolean);
  const total = duration(check.ms);
  const commandTime = duration(single?.ms);
  if (commandTime && commandTime !== total) {
    facts.push('Command ' + commandTime);
    if (total) facts.push('Total ' + total);
  } else if (total) facts.push(total);
  for (const outcome of ['passed','failed']) {
    if (Number.isInteger(check[outcome])) facts.push(check[outcome] + ' ' + outcome);
  }
  setText('#checked', facts.join(' · '));
  $('#checked').hidden = !facts.length;
  renderSteps('#steps', (single ? [] : steps).map(s => ({
    text:s.name, status:s.ok ? 'completed' : 'failed',
    detail:[s.ok ? 'Passed' : 'Failed', duration(s.ms)].filter(Boolean).join(' · '),
  })));
}

function showPreview(data) {
  const r = data.result;
  const p = r?.preview || {};
  const managed = ['result','workspace','connected'].includes(r?.kind);
  $('#recheck').hidden = r?.kind !== 'connected';
  $('#recheck').disabled = Boolean(busy || r?.queued || r?.gone || r?.check?.state === 'running');
  const stale = r?.stale || r?.gone;
  const blocked = r?.queued || ['running','interrupted'].includes(r?.check.state);
  const ready = p.state === 'ready';
  const starting = p.state === 'starting';
  const attach = !r || r.kind === 'checks';
  const connected = r?.kind === 'connected';
  $('#result').classList.toggle('connected', connected);
  $('#outcome-title').classList.toggle('sr', connected);
  $('#check-title').classList.toggle('sr', connected);
  displayFrame($('#session-frame'), r, data.project, managed && p.embed !== false);
  $('#link-project').hidden = !attach || !data.projectId;
  $('#link-project').onclick = () => {
    reviewProject(data.projectId);
    savedScroll = 0;
    returnLink = null;
    $('.workspace').scrollTop = 0;
  };
  setText('#outcome-title', attach ? 'No preview attached' : providers[r.kind]);
  setText('#summary', r?.summary || (attach
    ? data.projectId ? 'This folder is connected. Open the project for its current preview and check.'
      : 'This session has no registered preview. You can still follow its progress here.'
    : 'Open the version registered by the agent.'));
  const version = [r?.branch, r?.rev?.slice(0,8), connected && r.previewLabel].filter(Boolean);
  setText('#version', version.join(' · '));
  $('#version').hidden = !version.length;
  $('#manual').hidden = !r?.verify;
  setText('#manual p', r?.verify || '');
  $('#how').hidden = !attach || Boolean(data.projectId);
  $('#external').hidden = r?.kind !== 'companion';
  $('#external').classList.toggle('primary', !ready && !stale);
  setText('#external', ready || stale ? 'Review in local Dispatch' : 'Open in local Dispatch');
  if (!$('#external').hidden) {
    // The companion owns its launch commands and its own authenticated review page.
    $('#external').href = 'http://127.0.0.1:4848/result.html?session=' + data.id;
  }
  primary.hidden = !managed && !ready;
  const retryFirst = r?.kind === 'connected' && needsCheck(r);
  $('#recheck').classList.toggle('primary', retryFirst);
  primary.classList.toggle('primary', !retryFirst);
  primary.disabled = busy || starting || stale || blocked;
  const text = busy || starting ? 'Opening…' : p.state === 'error' ? 'Retry preview' : 'Open preview';
  if (primary.textContent !== text || primary.dataset.ready !== String(ready)) {
    primary.dataset.ready = String(ready);
    primary.innerHTML = icon(ready ? 'arrow' : 'play');
    primary.append(text);
  }
  stopButton.hidden = !managed || !p.port;
  stopButton.disabled = busy;
  $('#port').hidden = !p.port;
  $('#port').dataset.state = p.state;
  setText('#port', p.port ? '127.0.0.1:' + p.port : '');
  let hint = '';
  if (r?.gone) hint = 'This checkout is missing or unreadable.';
  else if (r?.issue) hint = 'Check failed to start. Confirm the checkout or reconnect it.';
  else if (stale && r.kind === 'connected') hint = 'The files changed. Run the check again to review this version.';
  else if (stale) hint = 'The files changed. Ask the agent to recheck this version and register it again.';
  else if (r?.check.state === 'interrupted') hint = 'The check was interrupted. Run it again before reviewing.';
  else if (blocked) hint = 'Wait for the check to finish before opening this result.';
  else if (p.state === 'error') hint = p.message || 'The preview could not start.';
  else if (p.state === 'outdated') hint = 'Opening will restart the preview with the new files.';
  else if (r?.kind === 'companion' && !ready) hint = 'The local Dispatch app manages this launch.';
  else if (starting) hint = 'Waiting for the local server to respond.';
  setText('#hint', hint);
  $('#hint').hidden = !hint;
  $('.review-actions').hidden = attach;
}

const narrowReview = matchMedia('(max-width: 53rem)');
const runToggle = $('#run-toggle');
const titleToggle = $('#title-toggle');
const runData = $('#run-data');

// Keep one copy of each live control and its disclosure state at any width.
function movable(selector) {
  const node = $(selector);
  const marker = document.createComment(selector);
  node.before(marker);
  return destination => {
    const parent = destination || marker.parentElement;
    if (node.parentElement === parent) return;
    const focus = node.contains(document.activeElement) ? document.activeElement : null;
    parent.insertBefore(node, destination ? null : marker.nextSibling);
    focus?.focus({preventScroll:true});
  };
}
const moveFiles = movable('#session-files');
const moveHistory = movable('#update-history');
const moveUpdates = movable('#updates');
const moveFacts = ['#version','#summary','#port','#check-command','#checked','#steps'].map(movable);

function showRunDetails(open) {
  runToggle.setAttribute('aria-expanded', String(open));
  runData.hidden = !open || runToggle.hidden;
}
runToggle.onclick = () => showRunDetails(runData.hidden);

function measureTitle() {
  const open = titleToggle.getAttribute('aria-expanded') === 'true';
  titleToggle.hidden = !narrowReview.matches || (!open && ![$('#session-title'), $('#where')]
    .some(el => el.scrollHeight > el.clientHeight + 1));
}
titleToggle.onclick = () => {
  const open = titleToggle.getAttribute('aria-expanded') !== 'true';
  titleToggle.setAttribute('aria-expanded', String(open));
  titleToggle.textContent = open ? 'Show less' : 'Show full title';
};
const titleSize = new ResizeObserver(measureTitle);
titleSize.observe($('#session-title'));
titleSize.observe($('#where'));

// A separate-tab preview leaves room for the plan alongside the event log.
function placeProgress() {
  const small = narrowReview.matches;
  const facts = small && $('#result').classList.contains('connected');
  for (const move of moveFacts) move(facts ? runData : null);
  runToggle.hidden = !facts;
  showRunDetails(runToggle.getAttribute('aria-expanded') === 'true');
  moveFiles(small ? $('.review-grid') : null);
  moveUpdates(small ? $('.stages') : null);
  moveHistory(small ? $('.stages') : null);
  const progress = $('#agent-progress');
  progress.hidden = $('#session-plan').hidden && (small || ($('#update-history').hidden && $('#updates').hidden));
  const compact = $('#session-frame').hidden && $('#session-files').hidden;
  const target = compact ? $('.outcome') : $('.stages');
  if (target === progress.parentElement) return;
  const focus = progress.contains(document.activeElement) ? document.activeElement : null;
  target.insertBefore(progress, compact ? null : $('#feed-filters'));
  focus?.focus({preventScroll:true});
}

narrowReview.addEventListener('change', () => {
  if (active && details) {
    showStages(details, false);
    placeProgress();
  }
  measureTitle();
});

// A failed refresh clears actionable data, not the reader's disclosures.
let displayedSession;
function display(data) {
  const first = displayedSession !== data.id;
  displayedSession = data.id;
  details = data;
  $('#loading').hidden = true;
  $('#review-content').hidden = false;
  setText('#session-title', data.title);
  $('.context').dataset.state = data.status;
  setText('.context .state', labels[data.status]);
  const branch = data.branch === data.result?.branch ? '' : data.branch;
  const context = data.status === 'waiting' ? data.action : branch;
  setText('#where', [data.project, context, data.helpers ? data.helpers + ' active helpers' : ''].filter(Boolean).join(' · '));
  setText('#last', since(data.updated));
  for (const [id,view] of [['#session-project','projects'],['#session-quality','quality']]) {
    const link = $(id);
    link.hidden = !data.projectId;
    if (data.projectId) link.href = '#' + view + '/' + data.projectId;
    else link.removeAttribute('href');
  }
  setText('#review-agent', agentName(data));
  $('#chat').hidden = $('#codex-recheck').hidden = !isCodex(data);
  if (isCodex(data)) $('#chat').href = 'codex://threads/' + data.id;
  else $('#chat').removeAttribute('href');
  if (first) {
    $('#update-history').open = false;
    showRunDetails(false);
    titleToggle.setAttribute('aria-expanded', 'false');
    titleToggle.textContent = 'Show full title';
  }
  showFeed(data, first);
  showStages(data, first);
  showPreview(data);
  showCheck(data.result);
  placeProgress();
  if (first) {
    measureTitle();
    const title = $('#session-title');
    title.focus({preventScroll:true});
    const box = title.getBoundingClientRect();
    if (box.top < 0 || box.bottom > window.innerHeight) title.scrollIntoView({block:'start'});
  }
}

function failReview(message) {
  clearFrame($('#session-frame'));
  $('#loading').hidden = true;
  $('#review-error').hidden = false;
  setText('#review-error', message);
  $('#review-content').hidden = true;
  $('#chat').hidden = true;
  details = null;
}

async function callReview(id, action, token, resource = 'sessions') {
  const headers = {'X-Dispatch':'1'};
  const options = {headers, cache:'no-store', signal:AbortSignal.timeout(12000)};
  if (action) {
    headers['Content-Type'] = 'application/json';
    if (token) headers['X-Dispatch-Version'] = token;
    Object.assign(options, {method:'POST', body:'{}'});
  }
  const route = (id ? '/' + id : '') + (action ? '/' + action : '');
  const response = await fetch('/api/' + resource + route, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function schedule(n) {
  clearTimeout(reviewTimer);
  if (n === version && active) {
    const r = details?.result;
    const delay = r?.queued || r?.check?.state === 'running' ? 350 : r?.kind === 'connected' ? 1200 : 2500;
    reviewTimer = setTimeout(() => readReview(n), document.hidden ? 15000 : delay);
  }
}

async function readReview(n) {
  if (!active || busy) return;
  try {
    let id = active;
    if (id === 'current') {
      const index = await callReview();
      id = index.sessions.find(s => s.current)?.id;
      if (!id) throw new Error('No current session. Select one from All sessions.');
    }
    const data = await callReview(id);
    if (n !== version || busy) return;
    $('#review-error').hidden = true;
    display(data);
  } catch (error) {
    if (n === version && !busy) failReview(error.message + ' Retrying…');
  } finally {
    if (n === version && !busy) schedule(n);
  }
}

async function previewAction(stop) {
  if (busy || !details) return;
  const n = ++version;
  const id = details.id;
  const token = details.result.token;
  const tab = stop ? null : waitingTab();
  clearTimeout(reviewTimer);
  busy = true;
  $('#review-error').hidden = true;
  showPreview(details);
  try {
    const data = stop ? await callReview(id, 'stop', token) :
      await openChecked(id, details.result, 'sessions', () => n === version);
    if (n !== version) { tab?.close(); return; }
    display(data);
    if (!stop) visitPreview(tab, data.result.preview);
  } catch (error) {
    tab?.close();
    if (n !== version) return;
    $('#review-error').hidden = false;
    setText('#review-error', error.message);
  } finally {
    if (n === version) {
      busy = false;
      showPreview(details);
      if (stop) primary.focus();
      schedule(n);
    }
  }
}

function navigate() {
  const key = location.hash.startsWith('#session/') ? location.hash.slice(9) : '';
  const next = location.hash === '#current' ? 'current' : uuid.test(key) ? key : null;
  const previous = active;
  active = next;
  version++;
  busy = false;
  details = null;
  clearTimeout(reviewTimer);
  clearTimeout(timer);
  review.hidden = !active;
  overview.hidden = Boolean(active);
  sourcesButton.hidden = Boolean(active);
  $('#review-agent').hidden = !active;
  setText('#review-agent', '');
  document.title = active ? 'Dispatch · Session review' : 'Dispatch · Local projects';
  clearFrame($('#session-frame'));
  if (active) {
    displayedSession = null;
    for (const card of connectedCards.values()) card.suspend();
    layoutProjects();
    if (!previous) lastRow = key;
    if (sourcesButton.getAttribute('aria-expanded') === 'true') sourcesButton.click();
    $('#loading').hidden = false;
    $('#review-content').hidden = true;
    $('#review-error').hidden = true;
    $('#chat').hidden = true;
    $('#how').open = false;
    window.scrollTo(0,0);
    readReview(version);
  } else {
    if (previous) {
      const link = returnLink?.isConnected && !returnLink.hidden ? returnLink : rows.get(lastRow)?.link;
      link?.focus({preventScroll:true});
      window.scrollTo(0,location.hash === $('#back').hash ? savedScroll : 0);
    }
    refresh();
  }
}

let returnLink;
overview.addEventListener('click', e => {
  const link = e.target.closest('a[href^="#session/"]');
  if (!link) return;
  returnLink = link;
  savedScroll = window.scrollY;
});
primary.onclick = () => previewAction(false);
stopButton.onclick = () => previewAction(true);
$('#recheck').onclick = async () => {
  if (busy || !details?.result?.projectId) return;
  const n = ++version;
  busy = true;
  showPreview(details);
  try {
    await callReview(details.result.projectId, 'check', null, 'projects');
  } catch (error) {
    if (n === version) failReview(error.message);
  } finally {
    if (n === version) {
      busy = false;
      readReview(n);
    }
  }
};
window.addEventListener('hashchange', navigate);
document.addEventListener('visibilitychange', () => {
  if (active && !document.hidden && !busy) readReview(++version);
});
$('#sync').textContent = 'Checking local index…';
navigate();
$('#startup-hint').hidden = true;
