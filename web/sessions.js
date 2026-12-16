'use strict';

const list = $('#sessions');
const search = $('#search');
const filters = [...document.querySelectorAll('[data-filter]')];
const labels = {working:'Working', waiting:'Waiting', done:'Done', stopped:'Stopped', idle:'Idle', unknown:'History'};
const rows = new Map();
let sessions = [], selected = 'all', timer, pending = false;

function jumpToHeading(selector) {
  const title = $(selector);
  title.focus({preventScroll:true});
  title.scrollIntoView({block:'start'});
}

$('#to-sessions').onclick = () => jumpToHeading('#sessions-title');
$('#to-projects').onclick = () => jumpToHeading('#dashboard-title');
$('#to-sessions').insertAdjacentHTML('beforeend', icon('next'));
$('#to-projects').insertAdjacentHTML('beforeend', icon('next'));

const sourcesButton = $('#agents-toggle');
const sourcesPanel = $('#agents');
const setupAgents = $('#setup-agents');
let sourcesTrigger = sourcesButton;
$('#source-alert').insertAdjacentHTML('beforeend', icon('warning'));
function setSources(open, restore = false) {
  sourcesPanel.hidden = !open;
  for (const trigger of [sourcesButton,setupAgents]) trigger.setAttribute('aria-expanded', String(open));
  if (open) {
    closeMenus();
    const id = center.currentProject();
    if (id || agentProject.options.length !== 2) {
      // Never retain another checkout's command when the current one is unavailable.
      agentProject.value = [...agentProject.options].some(o => o.value === id) ? id : '';
      updateAgentCommands();
    }
    sourcesPanel.scrollTop = 0;
    sourcesPanel.querySelector('h2').focus({preventScroll:true});
  } else if (restore) (sourcesTrigger.getClientRects().length ? sourcesTrigger : sourcesButton).focus();
}
for (const trigger of [sourcesButton,setupAgents]) trigger.onclick = () => {
  sourcesTrigger = trigger;
  if (trigger === setupAgents) window.scrollTo(0,0);
  setSources(sourcesPanel.hidden);
};
$('#close-sources').onclick = () => setSources(false,true);
function leaveSources(event) {
  if (!sourcesPanel.hidden && !sourcesPanel.contains(event.target) &&
      !sourcesButton.contains(event.target) && !setupAgents.contains(event.target)) setSources(false);
}
document.addEventListener('focusin', leaveSources);
document.addEventListener('click', leaveSources);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !sourcesPanel.hidden) {
    event.preventDefault();
    setSources(false,true);
  }
});
for (const part of sourcesPanel.querySelectorAll('details')) {
  part.addEventListener('toggle', () => {
    if (!part.open) return;
    for (const other of sourcesPanel.querySelectorAll('details[open]')) {
      if (other !== part) other.open = false;
    }
    const box = part.getBoundingClientRect(), panel = sourcesPanel.getBoundingClientRect();
    const heading = sourcesPanel.querySelector('.sources-heading').getBoundingClientRect();
    const top = Math.max(panel.top,heading.bottom) + 8;
    if (box.top < top || box.bottom > panel.bottom) sourcesPanel.scrollTop += box.top - top;
  });
}

function isCodex(session) {
  return !session.provider || session.provider === 'codex';
}

function agentName(session) {
  return isCodex(session) ? 'Codex' : session.agent || 'External agent';
}

// Some clients provide an agent name and short ID in place of a task title.
function agentPrefix(session) {
  const name = agentName(session);
  return session.title.startsWith(name + ' · ') ? '' : name;
}

function labeledSession(session) {
  return [agentPrefix(session), session.title].filter(Boolean).join(' · ');
}

const agentProject = $('#agent-project');
let projectSnapshot, commandVersion = 0;
const agentCommands = [...sourcesPanel.querySelectorAll('details > code')].map(code => {
  const template = code.textContent;
  if (!code.dataset.copy) return {code, template};
  const line = document.createElement('div');
  line.className = 'snippet';
  const copy = document.createElement('button');
  copy.textContent = 'Copy';
  copy.disabled = true;
  copy.setAttribute('aria-label', 'Copy ' + code.dataset.copy + ' command');
  const feedback = document.createElement('p');
  feedback.setAttribute('role', 'status');
  code.replaceWith(line, feedback);
  line.append(code, copy);
  copy.onclick = async () => {
    const id = agentProject.value;
    if (!uuid.test(id) || copy.hasAttribute('aria-disabled')) return;
    const version = commandVersion;
    copy.setAttribute('aria-disabled', 'true');
    feedback.textContent = 'Copying…';
    try {
      await navigator.clipboard.writeText(template.replace('/path/to/project', '@' + id));
      if (version === commandVersion) feedback.textContent = 'Copied. Run in the Dispatch folder.';
    } catch {
      if (version === commandVersion) feedback.textContent = 'Select and copy the command above manually.';
    } finally {
      if (version === commandVersion) copy.removeAttribute('aria-disabled');
    }
  };
  return {code, template, copy, feedback};
});

function updateAgentCommands() {
  commandVersion++;
  const id = agentProject.value;
  const target = uuid.test(id) ? '@' + id : '';
  for (const {code, template, copy, feedback} of agentCommands) {
    code.textContent = target ? template.replace('/path/to/project', target) : template;
    if (copy) {
      copy.removeAttribute('aria-disabled');
      copy.disabled = !target;
      feedback.textContent = '';
    }
  }
  $('#agent-guide').textContent = target ? 'Run the command for your client in the Dispatch folder.' :
    agentProject.options.length > 1 ? 'Choose a connected project to get its commands.' :
    'Connect a trusted project first to get commands for that folder.';
}
agentProject.onchange = updateAgentCommands;

function checkoutName(projects, id, name) {
  return projects.some(p => p.name === name && p.id !== id) ? name + ' · ' + id.slice(0,8) : name;
}

function showAgentProjects(projects = []) {
  const choices = projects.filter(p => p.available && uuid.test(p.id)).map(p => [p.id, p.name]);
  const snapshot = JSON.stringify(choices);
  if (snapshot === projectSnapshot) return;
  const previous = agentProject.value;
  const first = !projectSnapshot || projectSnapshot === '[]';
  projectSnapshot = snapshot;
  const options = choices.map(([id, name]) => new Option(checkoutName(projects,id,name), id));
  agentProject.replaceChildren(new Option('Choose a project', ''), ...options);
  if (choices.some(([id]) => id === previous)) agentProject.value = previous;
  else agentProject.value = first && choices.length === 1 ? choices[0][0] : '';
  $('#agent-target').hidden = !choices.length;
  updateAgentCommands();
}

let sourceSnapshot;
function showSources(data) {
  showAgentProjects(data.projects);
  const sources = data.agents?.sources || [];
  const codex = data.agents?.codex || data.state;
  const snapshot = JSON.stringify([codex, sources]);
  if (sourceSnapshot === snapshot) return;
  sourceSnapshot = snapshot;
  const list = $('#source-list');
  list.replaceChildren();
  const offline = data.state === 'offline';
  const issues = codex === 'unavailable' || sources.some(source => source.issue);
  $('#source-alert').hidden = !issues && !offline;
  const notice = $('#source-state');
  notice.hidden = !offline && !issues;
  notice.textContent = offline ? 'Reconnect to Dispatch to see source status.' :
    issues ? 'Some sources need attention.' : '';
  if (offline) return;
  const index = codex === 'connected' ? 'Index available' : codex === 'missing' ? 'No local index' : 'Index unavailable';
  const local = {name:'Codex', active:codex === 'connected',
    issue:codex === 'unavailable' ? 'Check your local index permissions and Codex version.' : ''};
  for (const source of [local, ...sources]) {
    const row = document.createElement('li');
    const name = document.createElement('bdi');
    name.textContent = [source.name, source.project].filter(Boolean).join(' · ');
    const status = document.createElement('span');
    status.textContent = source === local ? index : source.issue ? 'Check source' : source.active ? 'Enabled' : 'Inactive';
    status.dataset.state = source.issue ? 'issue' : source.active ? 'active' : 'inactive';
    row.append(name, status);
    if (source.issue) {
      const problem = document.createElement('p');
      problem.textContent = source.issue;
      row.append(problem);
    }
    list.append(row);
  }
}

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

// The folder identifies a checkout by name, never its check or agent.
function folderInitials(name) {
  const words = name.replace(/(\p{Ll})(\p{Lu})/gu, '$1 $2').match(/[\p{L}\p{N}]+/gu);
  if (!words) return '';
  const abbreviated = words.length === 1 ? words[0] :
    Array.from(words[0])[0] + Array.from(words[words.length - 1])[0];
  return Array.from(abbreviated.toUpperCase()).slice(0, 2).join('');
}

function projectMark(container, name) {
  if (container.projectName === name) return;
  container.projectName = name;
  const label = (name || '').normalize();
  let hash = 0;
  for (const char of label) hash = (Math.imul(hash, 31) + char.codePointAt(0)) >>> 0;
  container.dataset.mark = String(hash % 6);
  container.title = 'Project folder · ' + label;
  container.innerHTML = `<svg viewBox="0 0 48 48" aria-hidden="true">
    <path d="M0 8Q0 4 4 4H17Q19 4 20.5 5.5L24 9Q25.5 10.5 28 10.5H44Q48 10.5 48 14.5V40Q48 44 44 44H4Q0 44 0 40Z"/>
    <text x="5" y="38"></text>
  </svg>`;
  container.querySelector('text').textContent = folderInitials(label);
}

function createRow(session) {
  const item = $('#session').content.firstElementChild.cloneNode(true);
  const link = item.querySelector('a');
  link.href = '#session/' + session.id;
  item.querySelector('.branch').insertAdjacentHTML('afterbegin', icon('branch'));
  item.querySelector('.go').insertAdjacentHTML('beforeend', icon('next'));
  const parts = {};
  for (const selector of ['a bdi', '.agent-name', '.project', '.unlinked', '.branch', 'code', '.state', '.activity', 'time']) {
    parts[selector] = item.querySelector(selector);
  }
  return {item, parts, link};
}

function update(row, session) {
  const {item, parts, link} = row;
  const {title, project, branch, status, action, updated, helpers} = session;
  projectMark(item.querySelector('.project-mark'), project);
  const unlinked = center.unlinked(session);
  parts['.unlinked'].hidden = !unlinked;
  item.classList.toggle('unmatched',unlinked);
  const label = labels[status];
  const activity = helpers ? action + ' · ' + helpers + (helpers === 1 ? ' active agent' : ' active agents') : action;
  const values = {'a bdi': title, '.agent-name': agentPrefix(session), '.project': project, code: branch, '.state':label,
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
  link.setAttribute('aria-label', [actionText, labeledSession(session), project,
    unlinked ? 'Unlinked folder' : '', label].filter(Boolean).join(' · '));
  parts['.activity'].hidden = !activity || (status === 'done' && /^(Turn completed|Finished|Done)$/i.test(activity))
    || (status === 'unknown' && activity === 'No activity data');
  parts['.agent-name'].hidden = !values['.agent-name'];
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
    if ($('#agent-filter').value && !$('#agent-scope').hidden) {
      $('#agent-filter').value = '';
      $('#agent-filter').onchange();
    }
    render();
    search.focus();
  };
}

function included(session, filter) {
  return filter === 'all' || filter === session.status || (filter === 'results' && session.hasResult);
}

function render() {
  const waiting = sessions.filter(s => s.status === 'waiting' && center.inScope(s));
  const attention = $('#attention');
  attention.hidden = !waiting.length;
  if (waiting.length) {
    attention.href = '#session/' + waiting[0].id;
    attention.querySelector('span').textContent = (waiting.length > 1 ? waiting.length + ' waiting' : 'Waiting') + ' ·';
    attention.querySelector('bdi').textContent = labeledSession(waiting[0]);
  }
  const needle = search.value.trim().toLocaleLowerCase();
  const matches = sessions.filter(s => center.inScope(s) &&
    [s.title, s.project, s.branch, agentName(s)].some(value => value?.toLocaleLowerCase().includes(needle)));
  for (const button of filters) {
    const filter = button.dataset.filter;
    button.setAttribute('aria-pressed', String(filter === selected));
    const count = matches.filter(s => included(s, filter)).length;
    button.querySelector('span').textContent = count;
    button.hidden = !count && filter !== selected && filter !== 'all';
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
  if (!sessions.length) message('No sessions yet', 'Start a Codex chat or open Agent sources to connect another client.');
  else if (!shown.length && !needle && selected === 'results') {
    message('No session results yet', 'Connect a project and let the agent finish a task in that checkout.', true);
  }
  else if (!shown.length) message('No matching sessions', 'Try another agent, project, branch or activity filter.', true);
}

function unavailable(state) {
  $('#attention').hidden = true;
  const messages = {
    missing:['No sessions yet', 'Open Agent sources to connect a client or start a local Codex chat. You can also review projects without an agent.'],
    unavailable:['Can’t read the Codex index', 'Check the file permissions and Codex version. Dispatch will keep trying.'],
    offline:['Disconnected from Dispatch', 'Check the local server. If you restarted it, use the new URL in your terminal.'],
  };
  $('#sync').textContent = state === 'missing' ? 'Optional' : 'Retrying…';
  $('#sync').removeAttribute('title');
  $('#sync').dataset.live = state === 'missing' ? 'optional' : 'false';
  $('.tools').hidden = true;
  $('#about').hidden = true;
  sessions = [];
  rows.clear();
  list.replaceChildren();
  message(...messages[state]);
  if (state === 'offline') {
    $('.desk').classList.remove('first-project');
    showSources({state:'offline'});
    $('#comparison').hidden = true;
    for (const card of connectedCards.values()) card.suspend();
    layoutProjects();
    closeMenus();
    center.disconnect();
    demoError.hidden = true;
    $('#connect-actions').hidden = true;
    $('#setup').hidden = true;
    wasEmpty = undefined;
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
    center.sync(data);
    if (data.state !== 'connected') return unavailable(data.state);
    sessions = data.sessions;
    $('.tools').hidden = !sessions.length;
    $('#about').hidden = !sessions.length;
    $('#sync').dataset.live = 'true';
    $('#sync').textContent = 'Live';
    $('#sync').title = 'Updated ' + new Date().toLocaleTimeString('en-GB');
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
