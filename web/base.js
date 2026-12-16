'use strict';

const $ = selector => document.querySelector(selector);
const icons = {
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
const icon = name => '<svg aria-hidden="true" viewBox="0 0 24 24">' + icons[name] + '</svg>';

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

// The same project has the same mark in the index and its preview caption.
// Every path is local artwork. Project text only selects a variant.
const repeatPath = (count, path) => Array.from({length:count}, (_, i) => path(i)).join('');
const symbols = [
  repeatPath(12, i => `<path transform="rotate(${i * 30} 32 32)" d="M32 32V5h8l-3 27Z"/>`),
  repeatPath(6, i => `<path transform="translate(${i*7} 0)" d="M12 20 17 10v34L12 54Z"/>`),
  repeatPath(5, i => `<ellipse cx="32" cy="${12 + i * 10}" rx="25" ry="5"/>`),
  repeatPath(4, i => `<path transform="rotate(${i*90} 32 32)" d="M32 32V6a26 26 0 0 1 26 26H45a13 13 0 0 0-13-13v13Z"/>`),
  repeatPath(4, i => `<path transform="translate(0 ${i*10})" d="M7 17 20 7l12 10L45 7l12 10v9L45 16 32 26 20 16 7 26Z"/>`),
  repeatPath(8, i => `<ellipse transform="rotate(${i*45} 32 32)" cx="32" cy="19" rx="6" ry="14"/>`),
];

function projectMark(container, name) {
  if (container.dataset.mark !== undefined && container.projectName === name) return;
  container.projectName = name;
  let hash = 0;
  for (const char of name || '') hash = (Math.imul(hash, 31) + char.codePointAt(0)) >>> 0;
  const variant = hash % symbols.length;
  container.dataset.mark = String(variant);
  container.innerHTML = '<svg aria-hidden="true" viewBox="0 0 64 64">' + symbols[variant] + '</svg>';
}
