'use strict';

// The existing checkout cards own check and preview actions. Reports observe
// those same cards and delegate to their guarded handlers, including retries.
const center = (() => {
  const tabs = [...document.querySelectorAll('#sections a')];
  const desk = $('.desk'), hub = $('#hub'), body = $('#hub-body'), index = $('#hub-list');
  const scope = $('#agent-filter'), notice = $('#hub-notice');
  let view, target, model, routeKey, scheduled = false, remembered = '';
  let lastProject = '';
  let cache, pending, lastCheck, disconnected = false;
  const titles = {projects:'Projects', quality:'Quality', radar:'Radar', resources:'Resources'};
  const showPreviews = () => view === 'home';
  const unlinked = s => !s.projectId && Boolean(model?.projects?.some(p => p.name === s.project));
  const inScope = s => view !== 'agents' || !target || s.projectId === target;
  function changed() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; paint(); });
  }

  // Keep the focus, filters and disclosures stable across background polls.
  const stamps = new WeakMap();
  function replace(element, value, build, preserve = true) {
    const next = JSON.stringify(value);
    if (stamps.get(element) === next) return;
    const find = s => element.querySelector(s);
    const search = preserve && find('.report-search')?.value;
    const filter = preserve && find('.report-select')?.value;
    const activeRun = preserve && find('[data-filter-run][aria-pressed=true]')?.dataset.filterRun;
    const expanded = preserve && find('details')?.open;
    const items = () => [...element.querySelectorAll('a,button,input,select,summary')];
    const focusKey = el => [el.tagName,el.getAttribute('href'),el.dataset.action,el.dataset.filterRun,
      el.closest('[data-project]')?.dataset.project,el.className].join('|');
    const active = document.activeElement;
    const focused = preserve && element.contains(active) && active !== element ? focusKey(active) : '';
    const content = build();
    element.replaceChildren(...(Array.isArray(content) ? content : [content]));
    stamps.set(element,next);
    if (search && find('.report-search')) find('.report-search').value = search;
    if (filter && find('.report-select')) {
      find('.report-select').value = filter;
      find('.report-select').onchange();
    }
    if (expanded && find('details')) find('details').open = true;
    if (activeRun) find('[data-filter-run="' + activeRun + '"]')?.click();
    if (focused) items().find(el => focusKey(el) === focused)?.focus({preventScroll:true});
  }
  function invalidate() {
    pending?.abort();
    pending = cache = lastCheck = null;
  }

  function load(path, stamp) {
    if (pending || (cache?.path === path && lastCheck === stamp && Date.now() < cache.until)) return;
    const request = new AbortController();
    pending = request;
    lastCheck = stamp;
    const timeout = setTimeout(() => request.abort(), 12000);
    const ttl = path === '/api/resources' ? 60000 : view === 'radar' ? 12000 : 5500;
    fetch(path, {headers:{'X-Dispatch':'1'}, cache:'no-store',signal:request.signal})
      .then(response => {
        if (!response.ok) throw new Error();
        return response.json();
      }).then(data => {
        if (request === pending) cache = {path, data, until:Date.now()+ttl};
      }).catch(() => {
        if (request === pending) cache = {path, error:true, until:Date.now()+4000};
      }).finally(() => {
        clearTimeout(timeout);
        if (request === pending) { pending = null; changed(); }
      });
  }

  function message(label, retry = false) {
    notice.hidden = !label;
    if (notice.dataset.message === label) return;
    notice.dataset.message = label;
    notice.textContent = label;
    if (retry) {
      const again = reports.node('button','','Retry');
      again.onclick = () => { invalidate(); changed(); };
      notice.append(again);
    }
  }

  function brief(p, card, rows, facts, single) {
    const plate = card.item.querySelector('.project-activity');
    const strip = card.item.querySelector('.quick-report');
    const snap = card.read(), r = snap.result;
    const frame = card.item.querySelector('.project-frame');
    const marked = card.item.querySelector('.project-mark').dataset.mark;
    plate.hidden = !(p.available && single && snap.fresh && rows.length && !frame.dataset.version);
    if (!plate.hidden) {
      plate.dataset.mark = marked;
      replace(plate,[p.name,rows.map(s=>[s.status,s.updated]),new Date().toDateString()],
        () => reports.activity(p,rows));
    }
    strip.hidden = !single || !p.available || !snap.fresh;
    if (!strip.hidden) replace(strip,[p.id,r?.check,r?.checkLabel,facts?.git],
      () => reports.quick(p,r,facts));
  }

  function paint() {
    if (!model || disconnected || view === 'review') return;
    const projects = model.projects || [];
    const rows = model.sessions || [];
    const peers = id => rows.filter(s => s.projectId === id);
    const cards = connectedCards;
    const details = ['projects','quality','radar'].includes(view);
    const selected = details && target ? projects.find(p => p.id === target) :
      projects.find(p => p.id === lastProject) || projects[0];
    if (details && selected) lastProject = selected.id;
    const reporting = details || (view === 'home' && projects.length === 1);
    const p = selected, card = p && cards.get(p.id);
    const r = card?.read().result;
    const path = view === 'resources' ? '/api/resources' : reporting && p?.available ?
      '/api/projects/' + p.id + (view === 'radar' ? '/radar' : '/insights') : null;
    if (path && !document.hidden) load(path, view === 'resources' ? '' : r?.token + ':' + r?.check?.at + ':' + r?.check?.state);
    const record = cache?.path === path ? cache : null;
    const facts = record?.data;
    if (view === 'home') {
      for (const project of projects) {
        const c = cards.get(project.id);
        if (c) brief(project,c,peers(project.id),facts,projects.length === 1);
      }
      return;
    }
    if (!details && view !== 'resources') return;
    const key = view + ':' + (p?.id || '');
    const same = routeKey === key;
    routeKey = key;
    const statuses = projects.map(item => cards.get(item.id)?.read());
    const sizes = projects.map(item => peers(item.id).length);
    const compact = projects.map((item,i)=>[item.id,item.name,item.available,sizes[i],statuses[i]?.fresh,
      statuses[i]?.result?.check.state,statuses[i]?.result?.queued,statuses[i]?.result?.stale]);
    replace(index,[key,compact],() => {
      if (view === 'resources') return reports.note('Preview servers, active checks and the tools running Dispatch.');
      return projects.map((item,i) => reports.indexRow(item,view,item === p,statuses[i],sizes[i]));
    });
    if (view === 'resources') {
      message(record?.error ? 'Runtime details unavailable.' : '',!!record?.error);
      replace(body,[key,projects,statuses,facts],()=>reports.resources(projects,cards,facts),same);
    } else if (!p) {
      message('');
      if (target && projects.length) {
        replace(body,'missing',() => reports.div('report-lead',reports.node('h2','','Project no longer connected'),
          reports.note('Select another checkout from the project list.')));
        return;
      }
      replace(body,'empty',() => reports.div('report-lead',reports.node('h2','','No connected projects'),
        reports.note('Connect a trusted Git folder to see its work and checks here.'),
        reports.link('connect-project','Connect project','primary')));
    } else if (!p.available || !facts) {
      const failure = !p.available || record?.error;
      message(!p.available ? 'Checkout missing. Reconnect the original folder.' :
        failure ? 'Could not read the local report.' : 'Reading local data…',p.available && failure);
      replace(body,[key,'pending'],()=>[]);
    } else {
      message('');
      const subset = peers(p.id);
      if (view === 'radar') replace(body,[key,p.name,facts],()=>reports.radar(p,facts),same);
      else replace(body,[key,p,card.read(),facts,subset],()=>reports[view](p,card,facts,subset),same);
    }
  }

  function sync(next) {
    model = next;
    disconnected = false;
    const projects = next.projects || [];
    const ids = projects.map(p => [p.id,p.name]);
    replace(scope,ids,() => [new Option('All projects',''), ...ids.map(([id,name])=>new Option(name,id))]);
    scope.value = view === 'agents' && projects.some(p => p.id === target) ? target : '';
    if (scope.value) lastProject = scope.value;
    $('#agent-project-link').hidden = !scope.value;
    $('#agent-project-link').href = '#projects/' + scope.value;
    if (view === 'agents' && target && !scope.value) {
      target = '';
      history.replaceState(null,'','#agents');
    }
    if (location.hash === '#connect-project' && !remembered) {
      remembered = 'opened';
      toggleSetup(true);
      requestAnimationFrame(() => ($('#choose').hidden ? $('#checkout') : $('#choose')).focus());
    }
    changed();
  }
  function disconnect() {
    disconnected = true;
    model = null;
    invalidate();
    for (const c of connectedCards.values()) {
      c.item.querySelector('.project-activity').hidden = true;
      c.item.querySelector('.quick-report').hidden = true;
    }
    replace(index,'offline',()=>[]);
    replace(body,'offline',()=>[]);
    message('Disconnected. Waiting for the local server.');
  }

  scope.onchange = () => { location.hash = 'agents' + (scope.value ? '/' + scope.value : '') };
  $('#overview').addEventListener('click', event => {
    if (!event.target.closest('a[href^="#session/"]')) return;
    const back = $('#back');
    back.href = view === 'home' ? '#home' : location.hash;
    back.lastChild.textContent = titles[view] || (view === 'home' ? 'Overview' : 'Agents');
  });
  function route() {
    const [page,id] = location.hash.slice(1).split('/');
    const previous = view;
    const valid = tabs.some(a => a.hash === '#' + page);
    const reviewPage = location.hash === '#current' ||
      /^#session\/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(location.hash);
    view = valid ? page : reviewPage ? 'review' : 'home';
    target = /^[a-f0-9-]{36}$/.test(id || '') ? id : '';
    if (view === 'agents' && target && previous && !['agents','review'].includes(previous)) {
      // A project link promises the complete list for its checkout.
      search.value = '';
      selected = 'all';
    }
    desk.dataset.page = view;
    const centerPage = Object.hasOwnProperty.call(titles,view);
    hub.hidden = !centerPage;
    if (centerPage) $('#hub-title').textContent = titles[view];
    $('#agent-scope').hidden = view !== 'agents';
    for (const tab of tabs) {
      if (tab.hash === '#' + (view === 'review' ? 'agents' : view)) tab.setAttribute('aria-current','page');
      else tab.removeAttribute('aria-current');
    }
    if (view !== 'review') {
      if (previous !== 'review') {
        $('.workspace').scrollTop = 0;
        window.scrollTo(0,0);
      }
      if (page !== 'connect-project') remembered = '';
      if (model) sync(model);
      if (previous !== 'review' && model?.state === 'connected') render();
    }
    if (previous === 'agents' && view === 'home') scope.value = '';
    closeMenus();
    invalidate();
    for (const card of connectedCards.values()) card.renderFrame();
    changed();
  }
  window.addEventListener('hashchange', route);
  route();
  return {sync,changed,disconnect,inScope,showPreviews,unlinked};
})();
