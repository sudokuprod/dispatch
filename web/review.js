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
const stageCopy = {plan:'Codex plan', reported:'Agent updates', events:'Recent activity from Codex'};
const providers = {workspace:'Worktree', result:'Agent result', companion:'Local Dispatch', checks:'Worktree'};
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

function renderSteps(selector, items) {
  const el = $(selector);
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

function showStages(data) {
  const {stages, stageSource} = data;
  $('#updates').hidden = !data.updates?.length;
  renderSteps('#updates ol', (data.updates || []).map(s => ({
    text:s.text, detail:clock(s.at), title:clock(s.at, true),
  })));
  setText('#stage-source', stages.length ? stageCopy[stageSource] : 'No stages or recent events available.');
  renderSteps('#timeline', stages.map((s, i) => ({
    text:s.text, detail:phase[s.status] || clock(s.at), title:clock(s.at, true),
    status:s.status || (i === stages.length-1 ? 'latest' : ''),
  })));
}

function showCheck(result) {
  const check = result?.check || {state:'missing'};
  const state = result?.stale && check.state === 'pass' ? 'stale' : check.state;
  const verdict = $('#check');
  verdict.dataset.state = state;
  verdict.innerHTML = icon(state === 'pass' ? 'pass' :
    ['fail', 'stale', 'interrupted'].includes(state) ? 'warning' : 'working');
  verdict.append(checkText[state] || checkText.missing);
  const facts = [check.rev?.slice(0,8), clock(check.at, true), duration(check.ms)].filter(Boolean);
  setText('#checked', facts.join(' · ') || 'A finished turn alone does not verify the code.');
  renderSteps('#steps', (check.steps || []).map(s => ({
    text:s.name, status:s.ok ? 'completed' : 'failed',
    detail:[s.ok ? 'Passed' : 'Failed', duration(s.ms)].filter(Boolean).join(' · '),
  })));
}

function showPreview(data) {
  const r = data.result;
  const p = r?.preview || {};
  const managed = ['result','workspace'].includes(r?.kind);
  const stale = r?.stale || r?.gone;
  const blocked = ['running','interrupted'].includes(r?.check.state);
  const ready = p.state === 'ready';
  const starting = p.state === 'starting';
  const attach = !r || r.kind === 'checks';
  setText('#outcome-title', attach ? 'No preview attached' : providers[r.kind]);
  setText('#summary', r?.summary || (attach
    ? 'This session has no registered preview. You can still follow its progress here.'
    : 'Open the version registered by the agent.'));
  setText('#version', [r?.branch, r?.rev?.slice(0,8)].filter(Boolean).join(' · '));
  $('#manual').hidden = !r?.verify;
  setText('#manual p', r?.verify || '');
  $('#how').hidden = !attach;
  $('#external').hidden = r?.kind !== 'companion';
  $('#external').classList.toggle('primary', !ready && !stale);
  setText('#external', ready || stale ? 'Review in local Dispatch' : 'Open in local Dispatch');
  if (!$('#external').hidden) {
    // The companion owns its launch commands and its own authenticated review page.
    $('#external').href = 'http://127.0.0.1:4848/result.html?session=' + data.id;
  }
  primary.hidden = !managed && !ready;
  primary.disabled = busy || starting || stale || blocked;
  const text = busy || starting ? 'Opening…' : p.state === 'error' ? 'Retry preview' : 'Open preview';
  primary.innerHTML = icon(ready ? 'arrow' : 'play');
  primary.append(text);
  stopButton.hidden = !managed || !p.port;
  stopButton.disabled = busy;
  $('#port').hidden = !p.port;
  $('#port').dataset.state = p.state;
  setText('#port', p.port ? '127.0.0.1:' + p.port : '');
  let hint = '';
  if (r?.gone) hint = 'This checkout is missing or unreadable.';
  else if (stale) hint = 'The files changed. Ask the agent to recheck this version and register it again.';
  else if (blocked) hint = 'Wait for a complete check before opening this result.';
  else if (p.state === 'error') hint = p.message || 'The preview could not start.';
  else if (p.state === 'outdated') hint = 'Opening will restart the preview with the new files.';
  else if (r?.kind === 'companion' && !ready) hint = 'The local Dispatch app manages this launch.';
  else if (starting) hint = 'Waiting for the local server to respond.';
  setText('#hint', hint);
  $('#hint').hidden = !hint;
  $('.review-actions').hidden = attach;
}

function display(data) {
  const first = !details;
  details = data;
  $('#loading').hidden = true;
  $('#review-content').hidden = false;
  setText('#session-title', data.title);
  $('.context').dataset.state = data.status;
  setText('.context .state', labels[data.status]);
  setText('#where', [data.project, data.action, data.helpers ? data.helpers + ' active helpers' : ''].filter(Boolean).join(' · '));
  setText('#last', since(data.updated));
  $('#chat').href = 'codex://threads/' + data.id;
  $('#chat').hidden = false;
  showStages(data);
  showPreview(data);
  showCheck(data.result);
  if (first) $('#session-title').focus({preventScroll:true});
}

function failReview(message) {
  $('#loading').hidden = true;
  $('#review-error').hidden = false;
  setText('#review-error', message);
  $('#review-content').hidden = true;
  $('#chat').hidden = true;
  details = null;
}

async function callReview(id, action, token) {
  const headers = {'X-Dispatch':'1'};
  const options = {headers, cache:'no-store', signal:AbortSignal.timeout(12000)};
  if (action) {
    headers['Content-Type'] = 'application/json';
    if (token) headers['X-Dispatch-Version'] = token;
    Object.assign(options, {method:'POST', body:'{}'});
  }
  const route = id ? '/' + id + (action ? '/' + action : '') : '';
  const response = await fetch('/api/sessions' + route, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function schedule(n) {
  clearTimeout(reviewTimer);
  if (n === version && active) {
    reviewTimer = setTimeout(() => readReview(n), document.hidden ? 15000 : 2500);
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
  const tab = stop ? null : window.open('about:blank', '_blank');
  if (tab) {
    tab.opener = null;
    tab.document.title = 'Opening preview · Dispatch';
    tab.document.body.textContent = 'Checking the local preview…';
  }
  clearTimeout(reviewTimer);
  busy = true;
  $('#review-error').hidden = true;
  showPreview(details);
  try {
    const needStart = !stop && details.result.preview.state !== 'ready';
    let data = await callReview(id, stop ? 'stop' : needStart ? 'start' : 'open', token);
    if (needStart) {
      const deadline = Date.now() + 35000;
      while (data.result?.preview.state === 'starting' && Date.now() < deadline && n === version) {
        await new Promise(resolve => setTimeout(resolve, 350));
        data = await callReview(id);
      }
      if (n !== version || data.result?.preview.state !== 'ready') {
        throw new Error(data.result?.preview.message || 'Preview unavailable. Retry the launch.');
      }
      data = await callReview(id, 'open', token);
    }
    if (n !== version) { tab?.close(); return; }
    display(data);
    if (!stop) {
      const p = data.result.preview;
      const url = new URL(p.url);
      if (p.state !== 'ready' || url.origin !== 'http://127.0.0.1:' + p.port || url.username || url.password) {
        throw new Error('Invalid local preview address.');
      }
      if (tab) tab.location.replace(url.href);
      else location.assign(url.href);
    }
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
  document.title = active ? 'Dispatch · Session review' : 'Dispatch · Codex sessions';
  if (active) {
    if (!previous) lastRow = key;
    $('#loading').hidden = false;
    $('#review-content').hidden = true;
    $('#review-error').hidden = true;
    $('#chat').hidden = true;
    $('#how').open = false;
    window.scrollTo(0,0);
    readReview(version);
  } else {
    if (previous) {
      rows.get(lastRow)?.link.focus({preventScroll:true});
      window.scrollTo(0,savedScroll);
    }
    refresh();
  }
}

list.addEventListener('click', () => { savedScroll = window.scrollY; });
primary.onclick = () => previewAction(false);
stopButton.onclick = () => previewAction(true);
window.addEventListener('hashchange', navigate);
document.addEventListener('visibilitychange', () => {
  if (active && !document.hidden && !busy) readReview(++version);
});
navigate();
