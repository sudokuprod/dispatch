'use strict';

let wasEmpty, firstRun = true;
let demoBusy = false;
const demoError = $('#sample-error');
bindActions($('#more-actions'), $('#dashboard-menu'));
arrangeWorktree();

function verdictText(result, state) {
  if (result?.queued) return 'Checking…';
  if (state === 'setup') return result.setup ? 'Setup needed' : 'Ready to check';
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
  const url = localPreview(preview);
  if (!url) {
    throw new Error('Invalid local preview address.');
  }
  if (tab) tab.location.replace(url.href);
  else location.assign(url.href);
}

async function openChecked(id, result, resource, current, onProgress) {
  const {token} = result;
  if (result.preview.state !== 'ready') {
    let data = await callReview(id, 'start', token, resource);
    if (onProgress) onProgress(data.result);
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

function needsCheck(result) {
  return Boolean(result?.stale || result?.issue ||
    ['fail', 'stale', 'interrupted', 'missing'].includes(result?.check.state));
}

function checkoutCard(project) {
  const {id} = project;
  const item = $('#checkout-card').content.firstElementChild.cloneNode(true);
  const el = selector => item.querySelector(selector);
  const launch = el('.launch'), stop = el('.stop'), retry = el('.retry');
  const error = el('.project-error'), frame = el('.project-frame');
  el('.project-link').href = '#projects/' + id;
  const choice = document.createElement('button');
  choice.className = 'select';
  choice.innerHTML = '<strong></strong><code></code><span></span>';
  choice.onclick = () => reviewProject(id);
  el('.version-branch').insertAdjacentHTML('afterbegin', icon('branch'));
  el('.related').insertAdjacentHTML('beforeend', icon('next'));
  let result, running = false, reading = false, fresh = false, seq = 0, linked, jobTimer;

  function canFork() {
    return Boolean(fresh && project.available && result && !result.gone && !running && !result.queued &&
      ['pass','fail'].includes(result.check.state));
  }
  function canStart() {
    return canFork() && result.check.state === 'pass' && !['ready','starting'].includes(result.preview.state);
  }
  function renderFrame() {
    displayFrame(frame, result, project.name, fresh && project.available && !item.hidden && center.showPreviews() && !$('#overview').hidden);
  }
  function suspend() {
    seq++;
    fresh = false;
    clearTimeout(jobTimer);
    clearFrame(frame);
    launch.disabled = stop.disabled = retry.disabled = el('.fork').disabled = true;
  }
  function draw() {
    const p = result?.preview;
    const state = result?.check.state;
    const preparing = state === 'setup';
    const unavailable = !project.available || result?.gone;
    const checking = result?.queued || state === 'running' || (!result && project.queued);
    const branch = result?.branch || '';
    const rev = result?.rev?.slice(0,8) || '';
    const label = unavailable ? 'Checkout missing. Reconnect the original folder.'
      : result?.issue ? 'Check could not start. Verify the checkout.'
      : checking ? 'Checking…' : result ? verdictText(result, state) : 'Reading check…';
    el('h2 bdi').textContent = choice.querySelector('strong').textContent = project.displayName || project.name;
    projectMark(el('.project-mark'), project.name);
    el('.project-stack').textContent = [project.stack === 'Unknown' ? 'Custom' : project.stack,
      project.auto ? 'Auto' : 'Manual'].join(' · ');
    el('.more').setAttribute('aria-label','Project actions for ' + (project.displayName || project.name));
    el('.fork').disabled = !canFork();
    el('.related').hidden = !linked;
    if (linked) {
      el('.related').href = '#session/' + linked.id;
      el('.related bdi').textContent = labels[linked.status] + ' · ' + labeledSession(linked);
      el('.related').dataset.state = linked.status;
    }
    el('.version-branch code').textContent = branch;
    el('.version-sha').textContent = rev;
    choice.querySelector('code').textContent = [branch, rev].filter(Boolean).join(' · ');
    choice.querySelector('span').textContent = label;
    const status = el('.project-verdict');
    choice.dataset.state = status.dataset.state = unavailable || result?.issue ? 'fail' : checking ? 'running' : state || 'missing';
    status.innerHTML = icon(status.dataset.state === 'pass' ? 'pass' :
      ['running','missing'].includes(status.dataset.state) ? 'working' : 'warning');
    status.append(label);
    el('.project-time').textContent = checking ? '' : [clock(result?.check.at, true), duration(result?.check.ms)].filter(Boolean).join(' · ');
    el('.address').dataset.state = p?.state || '';
    el('.address').textContent = p?.port ? ':' + p.port : p?.state === 'error' ? 'Failed' : 'Stopped';
    const message = el('.problem');
    message.classList.toggle('setup-note', preparing);
    if (preparing) {
      message.hidden = false;
      message.querySelector('strong').textContent = result.setup ? 'Set up this checkout' : 'Dependencies found';
      message.querySelector('p').textContent = result.setup || (result.startPreview
        ? 'Run the first check to start the preview when it passes.'
        : 'Run the first check to verify this checkout.');
    } else showProblem(message, result);
    if (!running && p?.state === 'error' && p.message) {
      error.textContent = p.message;
      error.hidden = false;
      error.dataset.retry = 'true';
    }
    const ready = p?.state === 'ready';
    if (ready && p.embed === false) launch.title = 'Open preview in a separate tab';
    else launch.removeAttribute('title');
    launch.disabled = !canFork() || checking || p?.state === 'starting';
    launch.innerHTML = icon(ready ? 'arrow' : 'play');
    launch.append(p?.state === 'starting' ? 'Starting…' : ready ? 'Open preview' :
      p?.state === 'outdated' && state !== 'stale' ? 'Restart preview' :
      p?.state === 'error' ? 'Retry preview' : 'Start preview');
    stop.hidden = !p?.port;
    stop.disabled = running;
    launch.hidden = preparing;
    const retryFirst = preparing ? !result.setup : needsCheck(result);
    launch.classList.toggle('primary', !retryFirst);
    retry.classList.toggle('primary', retryFirst);
    retry.disabled = running || unavailable || checking || (preparing && Boolean(result.setup));
    layoutProjects();
    center.changed();
  }

  function followCheck() {
    clearTimeout(jobTimer);
    if (!item.isConnected || running) return;
    if (result?.queued || result?.check.state === 'running' || (!result && project.queued) ||
        result?.preview.state === 'starting') {
      jobTimer = setTimeout(() => { if (!$('#overview').hidden) update(project, linked); },350);
    }
  }

  async function update(next, session) {
    project = next;
    linked = session;
    if (running || $('#overview').hidden) return;
    if (!project.available) {
      suspend();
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
      fresh = true;
      result = data.result;
      if (error.dataset.retry) error.hidden = true;
    } catch {
      if (tick !== seq) return;
      fresh = false;
      result = null;
      error.dataset.retry = 'true';
      error.textContent = 'Check unavailable. Choose Run check to retry.';
      error.hidden = false;
    } finally { reading = false; }
    draw();
    followCheck();
  }

  async function action(kind) {
    if (running || (!result && kind !== 'check')) return;
    const tick = ++seq;
    running = true;
    error.hidden = true;
    delete error.dataset.retry;
    draw();
    const tab = kind === 'open' ? waitingTab() : null;
    try {
      const data = kind === 'open' || kind === 'start'
        ? await openChecked(id, result, 'projects', () => tick === seq, r => {
            if (tick === seq) { result = r; draw(); }
          })
        : await callReview(id, kind, null, 'projects');
      if (tick !== seq) { tab?.close(); return; }
      fresh = true;
      result = data.result;
      if (kind === 'check' && !result) project = {...project, queued:true};
      if (kind === 'open') visitPreview(tab, result.preview);
    } catch (reason) {
      tab?.close();
      if (tick !== seq) return;
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      running = false;
      if (tick === seq) {
        draw();
        followCheck();
        if (kind === 'stop') launch.focus();
      }
    }
  }

  launch.onclick = () => action(result?.preview.state === 'ready' ? 'open' : 'start');
  stop.onclick = () => action('stop');
  retry.onclick = () => action('check');
  bindActions(el('.more'), el('.project-menu'));
  el('.fork').onclick = () => manageProject(project,result,true);
  el('.forget').onclick = () => manageProject(project,result,false);
  const dispose = () => {
    if (item.contains(openActions?.trigger)) closeMenus();
    suspend();
    item.remove();
    choice.remove();
  };
  return {item, choice, update, renderFrame, suspend, dispose, canStart, canFork,
    read:() => ({result, fresh, running, error:error.hidden ? '' : error.textContent}),
    start:() => action('start'),
    fork:() => manageProject(project,result,true)};
}

function updateSetup(data) {
  const projects = data.projects || [];
  const visible = new Set(projects.map(p => p.id));
  const empty = !projects.length;
  showSources(data);
  // Older running servers may not send firstRun until they restart.
  const showGuide = empty && (data.firstRun ?? firstRun);
  if (firstRun !== showGuide) {
    closeMenus();
    firstRun = showGuide;
    demoError.hidden = true;
    $(firstRun ? '.guide' : '#dashboard-menu').append(demoError);
  }
  $('#connect-actions').hidden = firstRun;
  $('#connect').hidden = empty;
  const fresh = firstRun && (data.state === 'missing' || (data.state === 'connected' && !data.sessions.length));
  $('.desk').classList.toggle('first-project', fresh);
  $('.first-sources').hidden = !fresh;
  $('.guide').hidden = !firstRun;
  $('.choose').classList.toggle('welcome', firstRun);
  if (!demoBusy) showDemo(data.demoUrl);
  $('#dashboard-title').textContent = firstRun ? 'Get started' : 'Projects';
  if (wasEmpty !== empty) {
    wasEmpty = empty;
    toggleSetup(empty);
  }
  if (connecting && projects.length) {
    connecting = false;
    setupStatus();
  }
  selectProposal(data.setup);
  for (const [id,card] of connectedCards) {
    if (!visible.has(id)) {
      card.dispose();
      connectedCards.delete(id);
    }
  }
  for (const p of projects) {
    if (!connectedCards.has(p.id)) {
      const card = checkoutCard(p);
      connectedCards.set(p.id, card);
      $('#projects').append(card.item);
      $('#project-queue').append(card.choice);
    }
    connectedCards.get(p.id).update({...p,displayName:checkoutName(projects,p.id,p.name)}, data.sessions.find(s => s.id === p.sessionId));
  }
  $('#comparison').hidden = !projects.length;
  layoutProjects();
}

function showDemo(url) {
  for (const el of [$('#sample'),$('#try-demo')]) el.textContent = url ? 'Open demo' : 'Try demo';
  $('#end-demo').hidden = $('#close-demo').hidden = !url;
}

async function sampleAction(stop) {
  if (demoBusy) return;
  demoBusy = true;
  const fromGuide = firstRun;
  if (!fromGuide) $('#more-actions').focus({preventScroll:true});
  const tab = stop ? null : waitingTab();
  demoError.hidden = true;
  const buttons = [$('#sample'),$('#end-demo'),$('#try-demo'),$('#close-demo')];
  for (const button of buttons) button.disabled = true;
  try {
    const {url} = await callReview(null, stop ? 'stop' : 'start', null, 'demo');
    showDemo(url);
    if (!stop) visitPreview(tab, {url, port:Number(new URL(url).port), state:'ready'});
    if (openActions?.panel === $('#dashboard-menu')) closeMenus(true);
  } catch {
    tab?.close();
    if (fromGuide === firstRun && wasEmpty !== undefined) {
      demoError.textContent = stop ? 'Could not stop the demo. Try again.' :
        'Demo unavailable. Check that Git is installed and temporary storage is writable.';
      demoError.hidden = false;
    }
  } finally {
    demoBusy = false;
    for (const button of buttons) button.disabled = false;
    if (firstRun && document.activeElement === document.body) $('#try-demo').focus();
  }
}
$('#sample').onclick = $('#try-demo').onclick = () => sampleAction(false);
$('#end-demo').onclick = $('#close-demo').onclick = () => sampleAction(true);
