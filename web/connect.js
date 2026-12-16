'use strict';

const approval = $('#approval');
const manager = $('#manage');
let choosing = false, submitting = false, managed, ticket, previousNotice, connecting = false;

function setupStatus(text = '', error = false) {
  const line = $('#setup-status');
  line.hidden = !text;
  line.textContent = text;
  line.classList.toggle('error', error);
}

function toggleSetup(open) {
  $('#setup').hidden = !open;
  $('#connect').setAttribute('aria-expanded', String(open));
  $('#connect span').textContent = $('#connect').title = open ? 'Close setup' : 'Connect project';
}

function selectProposal(setup) {
  if (!setup || submitting) return;
  choosing = setup.choosing;
  $('#choose').disabled = choosing;
  $('#choose').hidden = !setup.picker;
  $('#choose').textContent = choosing ? 'Choosing folder…' : 'Choose folder';
  if (!setup.picker && !$('#terminal').dataset.fallback) {
    $('#terminal').open = true;
    $('#terminal').dataset.fallback = 'true';
  }
  if (setup.notice && previousNotice !== setup.notice) {
    toggleSetup(true);
    if (setup.needsCommands) {
      // A previous selection may refer to a different checkout.
      $('#checkout').value = '';
      updateCommand();
    }
    setupStatus(setup.needsCommands ? '' : setup.notice, true);
    $('#terminal').open = true;
  }
  if (previousNotice && !setup.notice && $('#setup-status').textContent === previousNotice) setupStatus();
  $('#custom-help').hidden = !setup.needsCommands;
  previousNotice = setup.notice;
  const info = setup.proposal;
  if (!info) {
    if (approval.open) approval.close();
    ticket = null;
    return;
  }
  if (approval.open || manager.open) return;
  ticket = info.ticket;
  $('#selection').textContent = [info.name, info.branch, info.rev.slice(0,8), info.stack].filter(Boolean).join(' · ');
  $('#suggested-preview').textContent = info.preview;
  $('#check-label').textContent = info.smoke ? 'Smoke check only' : 'Project check';
  $('#suggested-check').textContent = info.check;
  $('#auto-check').checked = true;
  $('#auto-preview').checked = true;
  approval.showModal();
}

async function setupPost(path, payload = {}, token) {
  const headers = {'Content-Type':'application/json','X-Dispatch':'1'};
  if (token) headers['X-Dispatch-Version'] = token;
  const response = await fetch('/api/' + path, {method:'POST', headers,
    body:JSON.stringify(payload), signal:AbortSignal.timeout(30000)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

$('#choose').onclick = async () => {
  if (choosing) return;
  choosing = true;
  previousNotice = '';
  setupStatus();
  $('#choose').disabled = true;
  try {
    selectProposal(await setupPost('setup/choose'));
  } catch (error) {
    setupStatus(error.message, true);
    $('#terminal').open = true;
    choosing = false;
    $('#choose').disabled = false;
  } finally { refresh(); }
};

function expectProject() {
  connecting = true;
  toggleSetup(false);
  reviewProject(null);
  setupStatus('Preparing the project…');
  refresh();
}

async function decide(cancel) {
  if (submitting || !ticket) return;
  submitting = true;
  $('#approve').disabled = $('#reject').disabled = true;
  try {
    const mode = cancel ? 'cancel' : $('#auto-check').checked ? 'auto' : 'manual';
    const options = cancel ? {} : {startPreview:$('#auto-preview').checked};
    await setupPost('setup/' + ticket + '/' + mode, options);
    approval.close();
    if (!cancel) expectProject();
  } catch (e) {
    approval.close();
    toggleSetup(true);
    setupStatus(e.message, true);
  } finally {
    ticket = null;
    submitting = false;
    $('#approve').disabled = $('#reject').disabled = false;
    refresh();
  }
}
$('#approve').onclick = () => decide(false);
$('#reject').onclick = () => decide(true);
approval.oncancel = e => { e.preventDefault(); decide(true); };

function manageProject(project, result, fork) {
  managed = {project, result, fork};
  $('#manage-title').textContent = fork ? 'Add a worktree' : 'Disconnect this project?';
  $('#manage-source').textContent = fork
    ? 'Create a checkout from ' + project.name + ' at ' + result.rev.slice(0,8) + '. Open the second agent in the new folder.'
    : 'Stop the preview and forget ' + project.name + '. Your files and Git branch will stay in place.';
  $('#manage-confirm').textContent = fork ? 'Create worktree' : 'Disconnect';
  $('#manage-error').hidden = true;
  $('#worktree-fields').hidden = !fork;
  $('#worktree-preview').checked = true;
  $('#worktree-name').value = '';
  $('#manage-confirm').disabled = fork;
  if (fork) updateWorktree();
  manager.showModal();
  (fork ? $('#worktree-name') : $('#manage-cancel')).focus();
}

function updateWorktree() {
  const name = $('#worktree-name').value;
  const valid = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$/.test(name);
  $('#worktree-target').textContent = valid
    ? 'Branch dispatch/' + name + ' in the adjacent folder ' + managed.project.name + '-' + name + '.'
    : 'Use letters, numbers, hyphens or underscores. Start with a letter or number.';
  $('#manage-confirm').disabled = !valid;
}

$('#worktree-name').oninput = updateWorktree;
$('#manage-cancel').onclick = () => manager.close();
manager.oncancel = event => { if (submitting) event.preventDefault(); };
$('#manage-confirm').onclick = async () => {
  if (!managed || submitting) return;
  const {project,result,fork} = managed;
  submitting = true;
  $('#manage-confirm').disabled = $('#manage-cancel').disabled = $('#worktree-name').disabled = true;
  $('#worktree-preview').disabled = true;
  try {
    await setupPost('projects/' + project.id + (fork ? '/fork' : '/disconnect'),
      fork ? {name:$('#worktree-name').value, startPreview:$('#worktree-preview').checked} : {}, fork ? result.token : null);
    manager.close();
    if (fork) expectProject();
    else setupStatus();
  } catch(e) {
    $('#manage-error').textContent = e.message;
    $('#manage-error').hidden = false;
  } finally {
    submitting = false;
    $('#manage-confirm').disabled = $('#manage-cancel').disabled = $('#worktree-name').disabled = false;
    $('#worktree-preview').disabled = false;
    refresh();
  }
};

function updateCommand() {
  const input = $('#checkout').value.trim();
  const valid = /^(\/|~\/).+/.test(input) && !/[\u0000-\u001f\u007f]/.test(input);
  const arg = valid ? "'" + input.replace(/'/g, "'\\''") + "'" : '/path/to/project';
  $('#connect-command').textContent = 'python3 dispatch.py connect ' + arg;
  $('#copy-command').disabled = !valid;
  $('#copy-status').textContent = !valid && input ? 'Start the folder path with / or ~/.' :
    'Run this in another terminal from the Dispatch folder. You’ll be asked for any missing commands.';
}
$('#checkout').oninput = updateCommand;
$('#connect').onclick = () => {
  toggleSetup($('#setup').hidden);
  if (!$('#setup').hidden) ($('#choose').hidden ? $('#checkout') : $('#choose')).focus();
};
$('#setup').addEventListener('keydown', event => {
  if (event.key !== 'Escape' || choosing || submitting || $('#connect').hidden || firstRun) return;
  event.preventDefault();
  toggleSetup(false);
  $('#connect').focus();
});
$('#copy-command').onclick = async () => {
  try {
    await navigator.clipboard.writeText($('#connect-command').textContent);
    $('#copy-status').textContent = 'Copied. Run this in the Dispatch folder and review the commands before confirming.';
  } catch {
    $('#copy-status').textContent = 'Copy the command above manually.';
  }
};
updateCommand();
