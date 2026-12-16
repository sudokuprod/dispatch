'use strict';

const $ = selector => document.querySelector(selector);
const icons = {
  more: '<g fill="currentColor" stroke="none"><circle cx="4.5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19.5" cy="12" r="1.8"/></g>',
  next: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
  back: '<path d="M20 12H4m7 7-7-7 7-7"/>',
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
const icon = name => '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24">' + icons[name] + '</svg>';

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
