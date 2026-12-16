'use strict';

// The existing checkout cards own check and preview actions. Reports observe
// those same cards and delegate to their guarded handlers, including retries.
const center = (() => {
  const tabs = [...document.querySelectorAll('#sections a')];
  const desk = $('.desk'), hub = $('#hub'), body = $('#hub-body'), index = $('#hub-list');
  const scope = $('#agent-filter'), notice = $('#hub-notice');
  let view, target, model, routeKey, scheduled = false, remembered = '';
  let lastProject = '', homeFilter, singleCheckout = '';
  let savedSearch = '', savedFilter = 'all';
  let cache, pending, lastCheck, disconnected = false;
  const titles = {projects:'Projects', quality:'Quality', radar:'Radar', resources:'Resources'};
  const showPreviews = () => view === 'home';
  const projectViews = ['projects','quality','radar'];
  function currentProject() {
    const projects = model?.projects || [];
    if (projectViews.includes(view) || view === 'agents') return target || (projects.length === 1 ? projects[0].id : '');
    if (view === 'home' && focusedProject) return focusedProject;
    return projects.length === 1 ? projects[0].id : view === 'resources' ? lastProject : '';
  }
  const unlinked = s => !s.projectId && Boolean(model?.projects?.some(p => p.name === s.project));
  const inScope = s => {
    const id = view === 'agents' ? target : view === 'home' ? homeFilter : '';
    return !id || s.projectId === id;
  };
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
    const expanded = new Set(preserve ? [...element.querySelectorAll('details[open]')].map(e=>e.className) : []);
    const position = find('.report-search')?.selectionStart;
    const items = () => [...element.querySelectorAll('a,button,input,select,summary')];
    const focusKey = el => [el.tagName,el.getAttribute('href'),el.dataset.action,el.dataset.filterRun,
      el.closest('details')?.className,el.closest('li')?.dataset.run,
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
    for (const part of element.querySelectorAll('details')) {
      if (expanded.has(part.className)) part.open = true;
    }
    if (search && position != null) find('.report-search')?.setSelectionRange(position,position);
    if (activeRun) find('[data-filter-run="' + activeRun + '"]')?.click();
    if (focused) items().find(el => focusKey(el) === focused)?.focus({preventScroll:true});
  }
  function invalidate(keepReport = false) {
    pending?.abort();
    pending = lastCheck = null;
    if (!keepReport) cache = null;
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
      card.item.querySelector('.project-head').dataset.mark = marked;
      replace(plate,[p.name,rows.map(s=>s.status)],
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
    const details = projectViews.includes(view);
    const selected = details && target ? projects.find(p => p.id === target) :
      projects.find(p => p.id === lastProject) || projects[0];
    if (details && selected) lastProject = selected.id;
    const reporting = details || (view === 'home' && projects.length === 1);
    const p = selected && {...selected,displayName:checkoutName(projects,selected.id,selected.name)};
    const card = p && cards.get(p.id);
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
    const key = view + ':' + (details ? p?.id || target : '');
    const solo = !details || (projects.length <= 1 && (!projects.length || Boolean(p)));
    hub.classList.toggle('solo',solo);
    index.hidden = solo;
    const same = routeKey === key;
    routeKey = key;
    const statuses = projects.map(item => cards.get(item.id)?.read());
    const sizes = projects.map(item => peers(item.id).length);
    const compact = projects.map((item,i)=>[item.id,item.name,item.available,sizes[i],statuses[i]?.fresh,
      statuses[i]?.result?.check.state,statuses[i]?.result?.queued,statuses[i]?.result?.stale]);
    replace(index,[key,compact],() => {
      if (solo) return [];
      return projects.map((item,i) => reports.indexRow(item,view,item === selected,statuses[i],sizes[i],checkoutName(projects,item.id,item.name)));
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
      if (view === 'radar') replace(body,[key,p.displayName,facts],()=>reports.radar(p,facts),same);
      else replace(body,[key,p,card.read(),facts,subset],()=>reports[view](p,card,facts,subset),same);
    }
  }

  function sync(next) {
    model = next;
    disconnected = false;
    const projects = next.projects || [];
    // Persist the checkout in the URL so reload and Back cannot select another folder.
    if (projectViews.includes(view) && !target && projects.length) {
      target = projects.find(p=>p.id === lastProject)?.id || projects[0].id;
      history.replaceState(null,'','#' + view + '/' + target);
    }
    if (projectViews.includes(view) && projects.some(p=>p.id === target)) lastProject = target;
    const ids = projects.map(p => [p.id,checkoutName(projects,p.id,p.name)]);
    replace(scope,ids,() => [new Option('All projects',''), ...ids.map(([id,name])=>new Option(name,id))]);
    const sole = projects.length === 1 ? projects[0].id : '';
    if (singleCheckout !== sole) {
      singleCheckout = sole;
      homeFilter = undefined;
    }
    const matches = sole && next.sessions?.some(s => s.projectId === sole);
    const selectable = matches && next.sessions.some(s => s.projectId !== sole);
    if (!matches) homeFilter = undefined;
    // Keep an explicit 'All projects' selection when the index refreshes.
    if (homeFilter === undefined && selectable) homeFilter = sole;
    $('#agent-scope').hidden = !(view === 'agents' && projects.length || view === 'home' && selectable);
    scope.value = view === 'home' ? homeFilter || '' :
      view === 'agents' && projects.some(p => p.id === target) ? target : '';
    if (scope.value) lastProject = scope.value;
    $('#agent-project-link').hidden = view !== 'agents' || !scope.value;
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

  scope.onchange = () => {
    selected = 'all';
    search.value = '';
    if (view === 'home') {
      homeFilter = scope.value;
      render();
    } else location.hash = 'agents' + (scope.value ? '/' + scope.value : '');
  };
  $('#overview').addEventListener('click', event => {
    if (!event.target.closest('a[href^="#session/"]')) return;
    const back = $('#back');
    back.href = view === 'home' ? '#home' : location.hash;
    back.lastChild.textContent = titles[view] || (view === 'home' ? 'Overview' : 'Agents');
  });
  // Reveal the first rows on explicit expansion, never on a background refresh.
  body.addEventListener('click', event => {
    const part = event.target.closest('details > summary')?.parentElement;
    if (!part) return;
    requestAnimationFrame(() => {
      if (!part.isConnected || !part.open) return;
      const rect = part.getBoundingClientRect();
      const bottom = Math.min(innerHeight, $('.workspace').getBoundingClientRect().bottom);
      if (rect.top + Math.min(rect.height,180) > bottom) {
        part.scrollIntoView({block:rect.height > innerHeight * .75 ? 'start' : 'nearest'});
      }
    });
  });
  function route() {
    const [page,id] = location.hash.slice(1).split('/');
    const previous = view, priorTarget = target;
    const valid = tabs.some(a => a.hash === '#' + page);
    const reviewPage = location.hash === '#current' ||
      /^#session\/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(location.hash);
    view = valid ? page : reviewPage ? 'review' : 'home';
    target = /^[a-f0-9-]{36}$/.test(id || '') ? id : '';
    if (view === 'agents' && !target && projectViews.includes(previous) && priorTarget) {
      target = priorTarget;
      history.replaceState(null,'','#agents/' + target);
    }
    if (previous === 'home' && view !== 'home') {
      savedSearch = search.value;
      savedFilter = selected;
    }
    if (view === 'home' && previous !== 'home') {
      search.value = savedSearch;
      selected = savedFilter;
    }
    if (view === 'agents' && previous && !['agents','review'].includes(previous)) {
      // A project link promises the complete list for its checkout.
      search.value = '';
      selected = 'all';
    }
    if (!sourcesPanel.hidden) setSources(false);
    if (view !== 'home' && wasEmpty === false && !$('#setup').hidden && !choosing) toggleSetup(false);
    desk.dataset.page = view;
    $('#sessions-title').setAttribute('aria-level',view === 'agents' ? '1' : '2');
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
    // Some fragment names are also element IDs. Safari and Chrome may move
    // focus to an offscreen or hidden section after following those links.
    if (previous && previous !== view && previous !== 'review' && valid) {
      const current = view;
      requestAnimationFrame(() => {
        if (view !== current) return;
        const heading = $(centerPage ? '#hub-title' : view === 'agents' ? '#sessions-title' : '#dashboard-title');
        heading.focus({preventScroll:true});
        if (heading.getBoundingClientRect().bottom > innerHeight) heading.scrollIntoView({block:'nearest'});
      });
    }
    closeMenus();
    // Keep the report mounted during a session review. Revalidate it on return.
    invalidate(view === 'review' || previous === 'review');
    for (const card of connectedCards.values()) card.renderFrame();
    changed();
  }
  window.addEventListener('hashchange', route);
  route();
  return {sync,changed,disconnect,inScope,showPreviews,unlinked,currentProject};
})();
