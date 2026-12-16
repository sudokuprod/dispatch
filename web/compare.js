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
const pendingPreviews = new Set();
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
$('#add-worktree').onclick = () => connectedCards.values().next().value?.fork();

function closeMenus(except) {
  for (const card of connectedCards.values()) {
    if (card.item === except) continue;
    card.item.querySelector('.project-menu').hidden = true;
    card.item.querySelector('.more').setAttribute('aria-expanded','false');
  }
}
document.addEventListener('click', e => closeMenus(e.target.closest('.more')?.closest('article')));
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const open = $('#projects .more[aria-expanded=true]');
  if (open) { closeMenus(); open.focus(); }
});
