'use strict';

// Build from text nodes. Names, file paths and package metadata are untrusted.
const reports = (() => {
  function node(tag, name, ...children) {
    const item = document.createElement(tag);
    if (name) item.className = name;
    item.append(...children.filter(c => c != null));
    return item;
  }
  const div = (name, ...children) => node('div', name, ...children);
  const line = (...children) => div('fact-line', ...children);
  const text = label => node('span', '', label);
  const note = label => node('p', 'caption', label);
  const mono = value => node('code', '', value || '—');
  const qty = (n, name) => n + ' ' + name + (n === 1 ? '' : 's');
  const sha = rev => rev?.slice(0, 8);
  const date = value => value ? clock(value, true) : 'Time unavailable';
  const title = (label, side) => div('report-heading', node('h3', '', label), side);
  const section = (label, ...children) => node('section', 'report-section', title(label), ...children);
  const positive = n => node('span', 'positive', '+' + n);
  const negative = n => node('span', 'negative', '−' + n);
  function link(path, label, name = '') {
    const a = node('a', name, label);
    a.href = '#' + path;
    return a;
  }
  function button(label, action, name = '') {
    const b = node('button', name, label);
    b.onclick = action;
    return b;
  }
  function folder(name) {
    const el = node('span', 'project-mark');
    el.setAttribute('aria-hidden', 'true');
    projectMark(el, name);
    return el;
  }
  function stamp(label, state) {
    const badge = node('span', 'signal', label);
    badge.dataset.tone = state;
    return badge;
  }
  function countText(check) {
    if (!check || !['pass','fail'].includes(check.state)) return '';
    const counts = check.problem || check;
    if (check.state === 'fail' && !counts.failed) return '';
    const terms = [];
    if (Number.isInteger(counts.passed)) terms.push(counts.passed + ' passed');
    if (counts.failed) terms.push(counts.failed + ' failed');
    return terms.join(' · ');
  }
  function status(p, snapshot) {
    const r = snapshot?.result;
    if (!p.available || r?.gone) return ['Missing checkout', 'fail'];
    if (r?.issue) return ['Check unavailable', 'fail'];
    if (r?.queued || r?.check.state === 'running' || (!r && p.queued)) return ['Checking…', 'working'];
    if (snapshot?.error && !snapshot.fresh) return ['Unavailable', 'fail'];
    if (!r) return ['Reading check…', 'idle'];
    if (r.stale || r.check.state === 'stale') return ['Check outdated', 'stale'];
    const label = {pass:r.smoke ? 'Smoke check passed' : 'Passed', fail:'Failed', setup:'Setup needed',
      interrupted:'Interrupted', missing:'Not checked'}[r.check.state];
    return [label || 'Not checked', r.check.state];
  }
  function route(view, p, label) {
    const a = link(view + '/' + p.id, label, 'row-link');
    a.insertAdjacentHTML('beforeend', icon('next'));
    return a;
  }
  function actions(card, options) {
    const box = div('center-actions');
    for (const selector of options) {
      const source = card.item.querySelector('.' + selector);
      if (source.hidden) continue;
      const b = button(source.textContent, () => source.click(), source.classList.contains('primary') ? 'primary' : '');
      b.dataset.action = selector;
      b.disabled = source.disabled;
      box.append(b);
    }
    return box;
  }
  function identity(p, current) {
    const name = div('report-title', folder(p.name), node('h2','',node('bdi','',p.displayName || p.name)));
    const parts = [p.stack === 'Unknown' ? 'Custom' : p.stack, current?.branch, sha(current?.rev)].filter(Boolean);
    return div('identity-line', name, mono(parts.join(' · ')));
  }

  function indexRow(p, view, current, data, focusCount, displayName) {
    const a = link(view + '/' + p.id, '', 'index-row');
    const [label, tone] = status(p, data);
    a.append(folder(p.name), div('index-text', node('bdi', '', displayName),
      div('index-sub', stamp(label, tone), text(qty(focusCount, 'session')))));
    if (current) a.setAttribute('aria-current','page');
    a.insertAdjacentHTML('beforeend', icon('next'));
    return a;
  }

  function activity(p, rows) {
    const active = rows.filter(s => s.status === 'working').length;
    const waiting = rows.filter(s => s.status === 'waiting').length;
    const caption = [qty(rows.length,'session') + ' in this checkout'];
    if (active) caption.push(active + ' working');
    if (waiting) caption.push(waiting + ' waiting');
    return route('agents',p,caption.join(' · '));
  }

  function tracking(git) {
    const ref = git?.upstream;
    if (!ref || ref.ahead == null) return '';
    const delta = [];
    if (ref.ahead) delta.push(ref.ahead + ' ahead');
    if (ref.behind) delta.push(ref.behind + ' behind');
    return delta.length ? delta.join(' · ') + ' ' + ref.branch : '';
  }

  function disclosure(key, label, ...children) {
    return node('details',key,node('summary','',label),...children);
  }

  function changes(git) {
    if (git.conflicts) return qty(git.conflicts,'conflict');
    return git.dirty ? qty(git.changed,'changed file') : 'Clean worktree';
  }
  function quick(p, r, facts) {
    const head = facts?.git;
    const files = route('projects',p,head ? [head.dirty && changes(head),tracking(head) || (!head.dirty && changes(head))]
      .filter(Boolean).join(' · ') : 'Git & files');
    if (tracking(head)) {
      files.title = 'Compared to the local tracking reference. No fetch performed.';
      files.classList.add('diverged');
    }
    const command = r?.checkLabel || facts?.commands.check || 'Check history';
    const counts = countText(r?.check);
    const checks = route('quality',p,counts ? node('span','',node('span','check-label',command + ' · '),counts) : command);
    checks.setAttribute('aria-label',[command,counts,'Check history'].filter(Boolean).join(' · '));
    return [files,checks,route('radar',p,'Dependencies')];
  }

  function historyRows(history, sessions) {
    const owners = new Set(sessions.map(s => s.id));
    const log = node('ol','run-log');
    for (const run of history) {
      const label = {fail:'Failed',pass:'Passed',stale:'Files changed',interrupted:'Interrupted'}[run.state];
      const total = countText(run);
      const ref = run.rev ? sha(run.rev) + (run.dirty ? ' + edits' : '') : '—';
      const row = node('li','',stamp(total || label || 'Unknown',run.state), mono(ref),text(date(run.at)),
        text(duration(run.ms) || '—'));
      row.dataset.run = String(run.at);
      const origin = run.automatic == null ? 'Linked' : run.automatic ? 'Automatic' : 'Manual';
      if (owners.has(run.sessionId)) {
        const session = link('session/' + run.sessionId, run.automatic == null ? 'Session' : origin + ' · Session');
        session.setAttribute('aria-label', origin + ' · Open session · ' + date(run.at));
        session.insertAdjacentHTML('beforeend',icon('next'));
        row.append(session);
      } else row.append(text(run.automatic == null ? '—' : origin));
      if (run.problem?.title) row.append(note([run.problem.title,run.problem.action].filter(Boolean).join(' · ')));
      log.append(row);
    }
    return log;
  }

  function quality(p, card, facts, rows) {
    const snapshot = card.read(), r = snapshot.result;
    const [label,tone] = status(p,snapshot);
    const {git,history,commands} = facts;
    const call = r?.checkLabel || commands.check;
    const block = div('report');
    const lead = div('report-lead',div('lead-row',identity(p,git),actions(card,['retry','launch'])));
    const check = r?.check;
    const counts = countText(check);
    const running = r?.queued || check?.state === 'running';
    const result = counts && !r.stale && !running && !r.issue && !r.smoke && snapshot.fresh ? counts : label;
    const when = !running && !r?.stale ? [duration(check?.ms),check?.at && date(check.at)].filter(Boolean) : [];
    lead.append(div('run-title',div('report-controls',stamp(result,tone),mono(call)),text(when.join(' · '))));
    if (r?.queued || check?.state === 'running') lead.append(note('Checking the connected files…'));
    else if (r?.stale || check?.state === 'stale') lead.append(note('Files changed since the last run. Run the check again before opening a preview.'));
    if (check?.problem?.title && !r.stale && !r.queued) {
      lead.append(node('p','error',check.problem.title + '. ' + check.problem.action));
    }
    if (r?.setup) lead.append(note(r.setup));
    if (snapshot.error) lead.append(node('p','error',snapshot.error));
    if (r?.smoke && check?.state === 'pass' && !running) lead.append(note('Smoke check only. Review its coverage before merging.'));
    block.append(lead);
    const runs = section('Check history');
    if (!history.length) runs.append(note('Completed project checks will appear here.'));
    else {
      const successes = history.filter(h => h.state === 'pass').length;
      const failures = history.filter(h => h.state === 'fail').length;
      const list = historyRows(history,rows);
      const filters = div('report-filters');
      for (const [value,name] of [['all','All ' + history.length],['pass','Passed ' + successes],['fail','Failed ' + failures]]) {
        const option = button(name, () => {
          for (const b of filters.children) b.setAttribute('aria-pressed',String(b===option));
          history.forEach((h,i) => {list.children[i].hidden = value!=='all' && h.state!==value});
        });
        option.setAttribute('aria-pressed',String(value==='all'));
        option.dataset.filterRun = value;
        option.disabled = (value === 'fail' && !failures) || (value === 'pass' && !successes);
        filters.append(option);
      }
      if (failures && successes) runs.firstChild.append(filters);
      runs.append(list);
    }
    block.append(runs,disclosure('commands','Check settings',
      line(text('Project check'),mono(call)),line(text('Preview'),mono(commands.preview)),
      line(text('Run after an agent finishes'),text(p.auto ? 'Enabled' : 'Off'))));
    return block;
  }

  function project(p, card, facts, rows) {
    const {git,commands} = facts;
    const block = div('report');
    const lead = div('report-lead',div('lead-row',identity(p,git),actions(card,['retry','launch'])));
    const ref = git.upstream;
    const origin = !ref ? 'No tracking branch' : ref.ahead == null ? 'Tracking reference unavailable' :
      tracking(git) || 'Up to date with ' + ref.branch;
    lead.append(div('report-links',stamp(...status(p,card.read())),
      route('quality',p,commands.check),route('radar',p,'Dependencies')));
    if (card.read().error) lead.append(node('p','error',card.read().error));
    block.append(lead);
    const files = section(changes(git));
    if (git.dirty) {
      files.append(div('count-line',text(git.staged + ' staged'),text(git.unstaged + ' unstaged'),
        text(git.untracked + ' untracked'),positive(git.added),negative(git.removed)));
      for (const f of git.files) {
        const name = f.staged && f.unstaged ? 'Staged + edited' : f.staged ? 'Staged' : f.status;
        files.append(line(mono(f.path),stamp(name,f.status === 'conflict' ? 'fail' : 'idle'),
          f.added != null ? positive(f.added) : null,f.removed != null ? negative(f.removed) : null));
      }
      if (git.truncated || git.hiddenFiles) files.append(note('Some paths are hidden or beyond the display limit.'));
      if (git.lineCountsComplete === false) files.append(note('Line counts cover visible tracked text files only.'));
    }
    files.firstChild.append(node('span',tracking(git) ? 'diverged' : 'caption',
      origin + (ref ? ' · local reference' : '')));
    block.append(files);
    const trees = disclosure('worktrees','Worktrees · ' + git.worktrees.length + (git.worktrees.length === 16 ? ' shown' : ''));
    for (const tree of git.worktrees) {
      trees.append(div('fact-line worktree-row',mono(tree.branch),text([tree.current && 'Current', tree.locked && 'Locked',
        tree.prunable && 'Missing'].filter(Boolean).join(' · ')),mono(sha(tree.rev))));
    }
    if (!git.worktrees.length) trees.append(note('Worktree list unavailable in this Git version.'));
    const commits = disclosure('commits','Recent commits · ' + git.commits.length);
    for (const c of git.commits) commits.append(line(mono(sha(c.rev)),text(date(c.at))));
    const links = section('Agent sessions');
    if (rows.length) links.firstChild.append(route('agents',p,rows.length > 8 ? 'View all ' + rows.length : 'Open in Agents'));
    if (!rows.length) links.append(note('No agent sessions matched this checkout.'));
    for (const row of rows.slice(0,8)) {
      const a = link('session/' + row.id, '', 'fact-line');
      a.append(node('bdi','',labeledSession(row)),stamp(labels[row.status],row.status),text(since(row.updated)));
      a.insertAdjacentHTML('beforeend',icon('next'));
      links.append(a);
    }
    block.append(links,trees,commits);
    return block;
  }

  function radar(p, data) {
    const block = div('report');
    const source = [data.manifest,data.lockfile].filter(Boolean).join(' + ');
    const lead = div('report-lead',div('lead-row',identity(p),source ? mono(source) : null));
    const comparisons = data.outdated.state === 'imported';
    const npm = ['package-lock.json','npm-shrinkwrap.json'].includes(data.lockfile);
    const available = !!data.lockfile && data.packages.some(p => p.locked) && data.total <= 512;
    for (const [field,label] of [['outdated','Available versions'],['audit','Advisories']]) {
      const report = data[field];
      if (report.state === 'missing') continue;
      const detail = {invalid:'Invalid report',stale:'Files changed · import again',
        imported:'Report from ' + date(report.sourceAt || report.at)}[report.state];
      lead.append(line(text(label),stamp(detail,report.state === 'imported' ? 'working' : 'stale')));
    }
    if (available) {
      const help = disclosure('import-help',comparisons ? 'Update reports' : 'Import report',
        note('From the Dispatch folder, import a matching npm outdated JSON report.'),
        mono('python3 dispatch.py radar @' + p.id + ' --outdated /path/to/outdated.json'));
      if (npm) help.append(note('For npm audit, keep the matching npm v2 or v3 lockfile beside the report.'),
        mono('python3 dispatch.py radar @' + p.id + ' --audit /path/to/audit.json'));
      else help.append(note('Security reports require an npm lockfile.'));
      lead.append(div('report-origin',note(comparisons ? 'Imported snapshot. No automatic updates.' :
        'Local versions only. Registry updates not checked.'),help));
    }
    for (const warning of data.warnings) lead.append(node('p','warning-text',warning));
    block.append(lead);
    if (data.findings.length) {
      const risks = section('Reported advisories');
      for (const f of data.findings) risks.append(line(mono(f.name),text(f.direct ? 'Direct' : 'Transitive'),
        stamp(f.severity,['critical','high'].includes(f.severity)?'fail':'stale')));
      block.append(risks);
    }
    if (!data.packages.length) return block;
    const packages = section(qty(data.total,'direct package'));
    const query = node('input','report-search');
    query.type = 'search';
    query.placeholder = 'Search';
    query.setAttribute('aria-label','Find a package');
    const pick = node('select','report-select');
    pick.setAttribute('aria-label','Filter dependencies');
    const fragments = {all:'All packages',changes:'Updates or issues',unlocked:'No locked version',
      dev:'Development',runtime:'Runtime'};
    for (const [value,name] of Object.entries(fragments)) pick.add(new Option(name,value));
    const list = div('packages');
    const columns = ['Package','Requested','Locked'];
    if (comparisons) columns.push('Latest reported');
    packages.classList.toggle('local-versions',!comparisons);
    const heading = div('package-head',...columns.map(text));
    const empty = note('No matching packages.');
    const sorted = data.packages.slice().sort((a,b) => a.name.localeCompare(b.name));
    for (const item of sorted) {
      const name = div('package-key', mono(item.name),text(item.scope));
      if (item.status === 'unresolved') name.append(stamp('Unresolved','stale'));
      if (item.status === 'mismatch') name.append(stamp('Mismatch','fail'));
      if (item.severity) name.append(stamp(item.severity,'stale'));
      const values = [item.declared,item.locked];
      if (comparisons) values.push(item.latest);
      const cells = values.map((value,i) => {
        const cell = div('version-cell',text(columns[i+1]),mono(value));
        if (i===2 && value) cell.classList.add('newer');
        return cell;
      });
      list.append(div('package',name,...cells));
    }
    function filter() {
      const needle = query.value.toLowerCase().trim();
      let count = 0;
      sorted.forEach((pkg,i) => {
        const match = {all:true,changes:pkg.latest || pkg.severity || ['mismatch','unresolved'].includes(pkg.status),
          unlocked:!pkg.locked,dev:pkg.scope === 'dev',runtime:pkg.scope === 'runtime'}[pick.value];
        const shown = Boolean(match) && pkg.name.toLowerCase().includes(needle);
        list.children[i].hidden = !shown;
        if (shown) count++;
      });
      empty.hidden = count > 0;
      heading.hidden = !count;
    }
    pick.onchange = query.oninput = filter;
    filter();
    packages.firstChild.append(div('package-tools',query,pick));
    packages.append(heading,list,empty);
    block.append(packages);
    return block;
  }

  function resources(projects, cards, host) {
    const list = section('Managed previews');
    if (!projects.length) list.append(link('connect-project','Connect a project','row-link'));
    for (const p of projects) {
      const card = cards.get(p.id);
      if (!card) continue;
      const snap = card.read(), preview = snap.result?.preview;
      const port = preview?.port;
      const live = preview?.state === 'ready';
      const state = {ready:'Running',starting:'Starting…',error:'Launch failed',outdated:'Restart needed',off:'Stopped'};
      const service = div('service',folder(p.name),div('service-name',route('projects',p,checkoutName(projects,p.id,p.name)),
        mono(snap.result?.previewLabel || p.stack)),
        div('service-state',stamp(!snap.fresh ? 'Unavailable' : state[preview?.state] || 'Stopped',
          live ? 'pass' : preview?.state === 'error' ? 'fail' : 'idle'),
          port ? mono('127.0.0.1:' + port) : null),actions(card,['stop','launch']));
      service.dataset.project = p.id;
      if (snap.error) service.append(node('p','error',snap.error));
      list.append(service);
    }
    const checks = section('Running checks');
    for (const p of projects) {
      const r = cards.get(p.id)?.read().result;
      if (r?.queued || r?.check.state === 'running' || p.queued) {
        checks.append(line(route('quality',p,checkoutName(projects,p.id,p.name)),mono(r?.checkLabel || 'Checking…')));
      }
    }
    const system = disclosure('runtime','Local runtime',line(text('Dashboard'),mono(location.host)));
    if (host) {
      for (const [label,value] of [['Dispatch',host.dispatch],['System',host.system + ' · ' + host.architecture],
        ['Python',host.python],['Git',host.git]]) system.append(line(text(label),mono(value)));
    }
    return div('report',list,checks.children.length>1 ? checks : null,system);
  }
  return {node,div,link,note,indexRow,activity,quick,projects:project,quality,radar,resources};
})();
