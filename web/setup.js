'use strict';

const connectedCards = new Map();
let hasSeenSetup = false;
let demoBusy = false;

function verdictText(result, state) {
  if (result?.queued) return 'Checking…';
  let text = checkText[state] || checkText.missing;
  if (result?.kind === 'connected') text = text.replace('Full check', result.smoke ? 'Smoke check' : 'Project check');
  return text;
}

function waitingTab() {
  const tab = window.open('about:blank', '_blank');
  if (tab) {
    tab.opener = null;
    tab.document.title = 'Opening preview · Dispatch';
    tab.document.body.textContent = 'Checking the local preview…';
  }
  return tab;
}

function visitPreview(tab, preview) {
  const url = new URL(preview.url);
  if (preview.state !== 'ready' || url.origin !== 'http://127.0.0.1:' + preview.port || url.username || url.password) {
    throw new Error('Invalid local preview address.');
  }
  if (tab) tab.location.replace(url.href);
  else location.assign(url.href);
}

async function openChecked(id, result, resource, current) {
  const {token} = result;
  if (result.preview.state !== 'ready') {
    let data = await callReview(id, 'start', token, resource);
    const deadline = Date.now() + 35000;
    while (data.result?.preview.state === 'starting' && Date.now() < deadline && current()) {
      await new Promise(resolve => setTimeout(resolve, 350));
      data = await callReview(id, null, null, resource);
    }
    if (!current() || data.result?.preview.state !== 'ready') {
      throw new Error(data.result?.preview.message || 'Preview unavailable. Retry the launch.');
    }
  }
  return callReview(id, 'open', token, resource);
}

function checkoutCard(project) {
  const {id} = project;
  const item = $('#checkout-card').content.firstElementChild.cloneNode(true);
  const el = selector => item.querySelector(selector);
  const launch = el('.launch'), stop = el('.stop'), retry = el('.retry');
  const error = el('.project-error');
  let result, running = false, reading = false, seq = 0;

  function draw() {
    const p = result?.preview;
    const state = result?.check.state;
    const unavailable = !project.available || result?.gone;
    const checking = result?.queued || state === 'running';
    const versionLabel = result ? [result.branch, result.rev.slice(0,8)].filter(Boolean).join(' · ') : '';
    el('bdi').textContent = project.name;
    el('.project-head span').textContent = [project.stack === 'Unknown' ? 'Custom' : project.stack,
      project.auto ? 'Auto' : 'Manual'].join(' · ');
    el('code').textContent = versionLabel;
    el('.address').hidden = !p?.port;
    el('.address').dataset.state = p?.state || '';
    el('.address').textContent = p?.port ? '127.0.0.1:' + p.port : '';
    const status = el('.project-verdict');
    status.dataset.state = unavailable || result?.issue ? 'fail' : checking ? 'running' : state || 'missing';
    const facts = [verdictText(result, state), clock(result?.check.at, true), duration(result?.check.ms)];
    status.textContent = unavailable ? 'Checkout missing or replaced. Reconnect it to continue.'
      : result?.issue ? 'Could not run the check. Verify the checkout.'
      : result ? facts.filter(Boolean).join(' · ') : 'Reading check…';
    launch.disabled = running || unavailable || checking || !['pass','fail'].includes(state);
    launch.innerHTML = icon(p?.state === 'ready' ? 'arrow' : 'play');
    launch.append(p?.state === 'starting' ? 'Starting…' : p?.state === 'outdated' && state !== 'stale'
      ? 'Restart preview' : p?.state === 'error' ? 'Retry preview' : 'Open preview');
    stop.hidden = !p?.port;
    stop.disabled = running;
    retry.disabled = running || unavailable || checking || !result;
  }

  async function update(next) {
    project = next;
    if (running) return;
    if (!project.available) {
      seq++;
      result = null;
      error.hidden = true;
      draw();
      return;
    }
    if (reading) return;
    reading = true;
    const tick = ++seq;
    try {
      const data = await callReview(id, null, null, 'projects');
      if (tick !== seq) return;
      result = data.result;
      if (error.dataset.retry) error.hidden = true;
    } catch {
      if (tick !== seq) return;
      result = null;
      error.dataset.retry = 'true';
      error.textContent = 'Check unavailable. Run recheck in the terminal if this persists.';
      error.hidden = false;
    } finally {
      reading = false;
    }
    draw();
  }

  async function action(kind) {
    if (running || !result) return;
    seq++;
    running = true;
    error.hidden = true;
    delete error.dataset.retry;
    draw();
    const tab = kind === 'open' ? waitingTab() : null;
    try {
      const data = kind === 'open'
        ? await openChecked(id, result, 'projects', () => item.isConnected)
        : await callReview(id, kind, null, 'projects');
      result = data.result;
      if (kind === 'open') visitPreview(tab, result.preview);
    } catch (reason) {
      tab?.close();
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      running = false;
      draw();
      if (kind === 'stop') launch.focus();
    }
  }

  launch.onclick = () => action('open');
  stop.onclick = () => action('stop');
  retry.onclick = () => action('check');
  draw();
  return {item, update};
}

function toggleSetup(open) {
  $('#setup').hidden = !open;
  $('#connect').setAttribute('aria-expanded', String(open));
  $('#connect').textContent = open ? 'Hide setup' : 'Connect project';
  $('#connect').classList.toggle('primary', !open);
  $('#sample').classList.toggle('primary', open);
}

function updateSetup(data) {
  const projects = data.projects || [];
  const visible = new Set(projects.map(p => p.id));
  $('#source').textContent = data.state === 'connected' ? 'Local Codex' : 'Local only';
  $('#connect-actions').hidden = false;
  if (!demoBusy) showDemo(data.demoUrl);
  const hasSessions = Boolean(data.sessions?.length);
  $('#dashboard-title').textContent = !projects.length && hasSessions ? 'Codex sessions' : 'Projects';
  $('#codex-title').hidden = !projects.length && hasSessions;
  if (!hasSeenSetup || (projects.length && !connectedCards.size)) {
    toggleSetup(!projects.length && !hasSessions);
    hasSeenSetup = true;
  }
  for (const [id, card] of connectedCards) {
    if (!visible.has(id)) {
      card.item.remove();
      connectedCards.delete(id);
    }
  }
  for (const p of projects) {
    if (!connectedCards.has(p.id)) {
      const card = checkoutCard(p);
      connectedCards.set(p.id, card);
      $('#projects').append(card.item);
    }
    connectedCards.get(p.id).update(p);
  }
  $('#projects').hidden = !projects.length;
}

function showDemo(url) {
  $('#sample').textContent = url ? 'Open demo' : 'Try demo';
  $('#end-demo').hidden = !url;
}

async function sampleAction(stop) {
  if (demoBusy) return;
  demoBusy = true;
  const tab = stop ? null : waitingTab();
  $('#sample-error').hidden = true;
  $('#sample').disabled = $('#end-demo').disabled = true;
  try {
    const {url} = await callReview(null, stop ? 'stop' : 'start', null, 'demo');
    showDemo(url);
    if (!stop) visitPreview(tab, {url, port:new URL(url).port, state:'ready'});
    else $('#sample').focus();
  } catch {
    tab?.close();
    $('#sample-error').textContent = 'Demo unavailable. Check that Git is installed and temporary storage is writable.';
    $('#sample-error').hidden = false;
  } finally {
    demoBusy = false;
    $('#sample').disabled = $('#end-demo').disabled = false;
  }
}

function updateCommand() {
  const input = $('#checkout').value.trim();
  const path = input.replace(/'/g, "'\\''");
  const valid = path.startsWith('/') && !/[\u0000-\u001f\u007f]/.test(path);
  const arg = valid ? "'" + path + "'" : '/path/to/project';
  $('#connect-command').textContent = 'python3 dispatch.py connect ' + arg;
  $('#copy-command').disabled = !valid;
  $('#copy-status').textContent = !valid && input ? 'Use an absolute path starting with /.'
    : 'Use the root of a trusted Git repository with at least one commit.';
}

$('#checkout').oninput = updateCommand;
$('#connect').onclick = () => {
  toggleSetup($('#setup').hidden);
  if (!$('#setup').hidden) $('#checkout').focus();
};
$('#copy-command').onclick = async () => {
  try {
    await navigator.clipboard.writeText($('#connect-command').textContent);
    $('#copy-status').textContent = 'Copied. Paste into a terminal in the Dispatch folder.';
  } catch {
    $('#copy-status').textContent = 'Copy the command above manually.';
  }
};
$('#sample').onclick = () => sampleAction(false);
$('#end-demo').onclick = () => sampleAction(true);
updateCommand();
