'use strict';

// Frames are passive. Navigation and input always go through a freshly confirmed tab.
function localPreview(p) {
  if (!p || p.state !== 'ready' || !Number.isInteger(p.port) || p.port === location.port * 1) return null;
  try {
    const url = new URL(p.url);
    return url.origin === 'http://127.0.0.1:' + p.port && !url.username && !url.password ? url : null;
  } catch { return null; }
}

const frameSizes = new ResizeObserver(items => {
  for (const {target, contentRect} of items) {
    const frame = target.querySelector('iframe');
    if (!frame || !contentRect.width) continue;
    const width = Math.max(960, contentRect.width);
    frame.style.width = width + 'px';
    frame.style.height = Math.ceil(contentRect.height * width / contentRect.width) + 'px';
    frame.style.transform = 'scale(' + contentRect.width / width + ')';
  }
});

function clearFrame(el) {
  frameSizes.unobserve(el);
  el.replaceChildren();
  el.hidden = true;
  delete el.dataset.version;
}

function displayFrame(el, result, name, visible = true) {
  const p = result?.preview;
  const url = localPreview(p);
  if (!visible || !url || result.stale || result.gone || result.queued ||
      !['pass','fail','missing'].includes(result.check.state)) {
    if (!el.hidden) clearFrame(el);
    return;
  }
  el.hidden = false;
  if (p.embed === false) {
    clearFrame(el);
    el.hidden = false;
    el.textContent = 'This app requires a separate tab. Use Open preview.';
    return;
  }
  const key = (result.token || result.rev) + ':' + url.href;
  if (key === el.dataset.version) return;
  const frame = document.createElement('iframe');
  frame.title = 'Preview of ' + name;
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin');
  frame.setAttribute('inert','');
  frame.tabIndex = -1;
  frame.referrerPolicy = 'no-referrer';
  frame.src = url.href;
  el.replaceChildren(frame);
  el.dataset.version = key;
  frameSizes.observe(el);
}
