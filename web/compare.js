'use strict';

function showProblem(el, result) {
  const check = result?.check;
  const problem = check?.state === 'fail' && !result.stale && !result.queued && check.problem;
  el.hidden = !problem;
  if (problem) {
    const step = check.steps?.find(s => !s.ok);
    const facts = [problem.title];
    if (Number.isInteger(problem.code)) {
      facts.push(problem.code < 0 ? 'Signal ' + Math.abs(problem.code) : 'Exit ' + problem.code);
    }
    if (step && check.steps.length > 1) facts.unshift(step.name);
    if (Number.isInteger(problem.failed)) facts.push(problem.failed + ' failed');
    if (Number.isInteger(problem.passed)) facts.push(problem.passed + ' passed');
    el.querySelector('strong').textContent = facts.join(' · ');
    el.querySelector('p').textContent = problem.action;
  }
}

const connectedCards = new Map();
let focusedProject = null;

function layoutProjects() {
  const cards = [...connectedCards.values()];
  if (!connectedCards.has(focusedProject) || cards.length < 2) focusedProject = null;
  const review = Boolean(focusedProject);
  $('#project-layout').classList.toggle('focused', review);
  $('#project-queue').hidden = !review;
  $('#project-tools').hidden = !cards.length;
  $('#project-tools [role=group]').hidden = cards.length < 2;
  $('#together').setAttribute('aria-pressed', String(!review));
  $('#focus-project').setAttribute('aria-pressed', String(review));
  const targets = cards.filter(c => c.canStart());
  $('#start-all').hidden = review || cards.length !== 2 || targets.length < 2;
  $('#add-worktree').hidden = cards.length !== 1;
  $('#add-worktree').disabled = !cards[0]?.canFork();
  for (const [id,card] of connectedCards) {
    card.item.querySelector('.fork').hidden = cards.length === 1;
    card.item.hidden = review && focusedProject !== id;
    card.choice.setAttribute('aria-pressed', String(focusedProject === id));
    card.renderFrame();
  }
}

function reviewProject(id) {
  focusedProject = id;
  layoutProjects();
}

$('#together').onclick = () => reviewProject(null);
$('#focus-project').onclick = () => reviewProject(focusedProject || connectedCards.keys().next().value);
$('#start-all').onclick = () => {
  const pair = [...connectedCards.values()].filter(c => c.canStart());
  for (const card of pair) card.start();
};
// Keep the single-checkout action available without a second mobile toolbar.
const compactHeader = matchMedia('(max-width:38rem)');
function arrangeWorktree() {
  const button = $('#add-worktree');
  const focused = document.activeElement === button;
  closeMenus();
  if (compactHeader.matches) $('#dashboard-menu').prepend(button);
  else $('#connect').before(button);
  if (focused) (compactHeader.matches ? $('#more-actions') : button).focus();
}
compactHeader.addEventListener('change',arrangeWorktree);
$('#add-worktree').onclick = () => {
  closeMenus(true);
  connectedCards.values().next().value?.fork();
};

// One disclosure can be open at a time. Both menus use ordinary buttons
// so Tab works with the rest of the dashboard, including after a refresh.
let openActions;
function closeMenus(restoreFocus = false) {
  if (!openActions) return;
  const {trigger, panel} = openActions;
  openActions = null;
  panel.hidden = true;
  trigger.setAttribute('aria-expanded', 'false');
  if (restoreFocus) trigger.focus({preventScroll:true});
}

function bindActions(trigger, panel) {
  trigger.innerHTML = icon('more');
  trigger.onclick = () => {
    const opening = panel.hidden;
    closeMenus();
    if (!opening) return;
    openActions = {trigger, panel};
    panel.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
  };
  function navigate(event) {
    if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
    event.preventDefault();
    if (panel.hidden) trigger.click();
    const items = [...panel.querySelectorAll('button:not([hidden]):enabled')];
    if (!items.length) return;
    const index = items.indexOf(event.target);
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const start = index < 0 && step < 0 ? 0 : index;
    items[(start + step + items.length) % items.length].focus();
  }
  trigger.onkeydown = panel.onkeydown = navigate;
}

function dismissOutside(event) {
  if (openActions && !openActions.panel.contains(event.target) &&
      !openActions.trigger.contains(event.target)) closeMenus();
}
document.addEventListener('click', dismissOutside);
document.addEventListener('focusin', dismissOutside);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') closeMenus(true);
});
