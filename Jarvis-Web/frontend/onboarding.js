'use strict';
// Jarvis training journey: a mission map, then one small hands-on activity at a
// time. The server decides every completion; this page only sends clicks,
// typed commands, sample-archive actions and answers. Learner text is shown
// with textContent and sent as JSON, never executed.
(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const button = (className, text, onClick) => {
    const node = el('button', className, text);
    node.type = 'button';
    if (onClick) node.addEventListener('click', onClick);
    return node;
  };
  const B = 'jarvis-onboarding__';
  // Labels, tones and icons are the dashboard's own (app.js TYPES).
  const CHANGE = {
    object_missing: {label: 'Object missing', tone: 'missing', icon: '−'},
    new_object: {label: 'New object', tone: 'added', icon: '+'},
    object_returned: {label: 'Object returned', tone: 'returned', icon: '↩'},
    person_count_changed: {label: 'People changed', tone: 'people', icon: '◉'},
  };
  const changeType = event => CHANGE[event] || {label: 'Observation', tone: 'added', icon: '·'};
  // A change line exactly as the dashboard writes it: icon, then the message.
  const changeLine = change => {
    const type = changeType(change.event);
    const line = el('p', `${B}event is-${type.tone}`, `${type.icon} ${change.message || type.label}`);
    line.setAttribute('aria-label', `${type.label}: ${change.message || type.label}`);
    return line;
  };
  const people = n => `${n} ${n === 1 ? 'person' : 'people'}`;
  const LAB_NAMES = {1: 'Navigate', 2: 'Find and inspect', 3: 'Investigate a capture',
                     4: 'Edit and run Python', 5: 'Automatic processing', 6: 'Jarvis from the terminal'};
  let data = null;

  class ApiError extends Error {}
  async function api(path, options = {}) {
    const response = await fetch(path, {
      cache: 'no-store', credentials: 'same-origin', ...options,
      headers: options.body ? {'Content-Type': 'application/json'} : undefined,
    });
    const body = await response.json().catch(() => ({}));
    if (response.status === 403 && body.detail && !body.task_id) {
      // The training cookie is missing: usually blocked cookies. Do not loop.
      throw new ApiError('This browser didn’t keep its training record. Allow cookies for this site, then reload the page.');
    }
    if (!response.ok) throw new ApiError(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Try again.');
    return body;
  }
  const post = (path, body) => api(path, {method: 'POST', body: JSON.stringify(body || {})});
  const taskUrl = (task, part) => `/api/onboarding/tasks/${encodeURIComponent(task.id)}/${part}`;
  const imageUrl = (id, view, highlight) => `/api/onboarding/fixtures/${encodeURIComponent(id)}.svg?view=${view}` +
    (highlight === null || highlight === undefined ? '' : `&highlight=${highlight}`);

  async function refresh() { data = await api('/api/onboarding/missions'); }
  const missionNumber = mission => data.missions.indexOf(mission) + 1;
  const currentMission = () => data.missions.find(m => m.status === 'current');
  const firstOpen = mission => Math.max(0, mission.tasks.findIndex(t => !t.completed));
  // Linux Lab activities live under #lab/<activity>; other activities under #m/<mission>/<n>.
  const taskHash = (mission, i) => mission.lab ? `lab/${mission.tasks[i].id}` : `m/${mission.id}/${i + 1}`;
  const missionHash = mission => mission.lab ? taskHash(mission, firstOpen(mission)) : `m/${mission.id}`;
  const labMissions = () => data.missions.filter(m => m.lab);
  function labTask(id) {
    for (const mission of labMissions()) {
      const index = mission.tasks.findIndex(t => t.id === id);
      if (index >= 0) return {mission, index, task: mission.tasks[index]};
    }
    return null;
  }
  // "Labs 1–2": the labs a Linux Lab mission is made of.
  function labRange(mission) {
    const labs = [...new Set(mission.tasks.map(t => t.lab))].sort((a, b) => a - b);
    return labs.length === 1 ? `Lab ${labs[0]}` : `Labs ${labs[0]}–${labs[labs.length - 1]}`;
  }
  // Lab activities and missions are counted separately; say how they relate.
  function labProgressText() {
    const tasks = labMissions().flatMap(m => m.tasks);
    const parts = labMissions().map(m => `${labRange(m)} = Mission ${missionNumber(m)}`);
    return `Linux Lab: ${tasks.filter(t => t.completed).length} of ${tasks.length} lab activities done (${parts.join(', ')})`;
  }
  function setTab(name) {
    for (const [id, tab] of [['tab-missions', 'missions'], ['tab-lab', 'lab']]) {
      if (tab === name) $(id).setAttribute('aria-current', 'page'); else $(id).removeAttribute('aria-current');
    }
  }
  function showView(id) {
    for (const name of ['map-view', 'activity-view', 'lab-view']) $(name).hidden = name !== id;
  }

  // -------------------------------------------------------------------- map
  const STATE_TEXT = {completed: 'Done', current: 'Up next', locked: 'Locked'};
  function showMap(focusMission) {
    leaveTerminal();
    showView('map-view');
    setTab('missions');
    document.title = 'Jarvis3000 · Training';
    const p = data.progress;
    $('progress-text').textContent = `${p.completed_missions} of ${p.total_missions} missions complete`;
    $('progress-meter').max = p.total_missions;
    $('progress-meter').value = p.completed_missions;
    $('lab-progress-text').textContent = labProgressText();
    $('open-jarvis').hidden = !p.unlocked;
    $('map-note').textContent = '';
    const map = $('map');
    map.replaceChildren();
    for (const mission of data.missions) {
      const number = missionNumber(mission);
      const item = el('li', `${B}checkpoint is-${mission.status}`);
      const node = button(`${B}checkpoint-button`);
      node.dataset.mission = mission.id;
      const marker = el('span', `${B}marker`, mission.status === 'completed' ? '✓' : String(number));
      marker.setAttribute('aria-hidden', 'true');
      const text = el('span', `${B}checkpoint-text`);
      const started = mission.status === 'current' && mission.done ? `${mission.done} of ${mission.tasks.length} done` : STATE_TEXT[mission.status];
      text.append(el('span', `${B}checkpoint-title`, mission.title), el('span', `${B}checkpoint-state`, started));
      if (mission.lab) text.append(el('span', `${B}checkpoint-tag`, `Linux ${labRange(mission)}`));
      node.append(marker, text);
      node.setAttribute('aria-label', `Mission ${number}: ${mission.title}. ${started}.`);
      if (mission.status === 'current') node.setAttribute('aria-current', 'step');
      if (mission.status === 'locked') node.setAttribute('aria-disabled', 'true');
      node.addEventListener('click', () => {
        if (mission.status === 'locked') {
          $('map-note').textContent = `Locked. Finish ${currentMission().title} first.`;
          return;
        }
        location.hash = missionHash(mission);
      });
      item.append(node);
      map.append(item);
    }
    renderNextUp();
    $('record-note').textContent = `Progress is saved in this browser · record ${data.record}`;
    $('dev-reset').hidden = !data.dev_reset;
    const target = focusMission && map.querySelector(`[data-mission="${CSS.escape(focusMission)}"]`);
    if (target) target.focus({preventScroll: true});
  }
  function renderNextUp() {
    const box = $('next-up');
    box.replaceChildren();
    box.classList.toggle('is-complete', data.progress.unlocked);
    if (data.progress.unlocked) {
      const title = el('h2', '', 'Training complete');
      title.id = 'next-title';
      const enter = el('a', `button ${B}primary`, 'Enter Jarvis');
      enter.href = '/';
      box.append(el('p', 'eyebrow', `All ${data.missions.length} missions`), title,
                 el('p', `${B}next-summary`, 'Jarvis is unlocked in this browser. You can replay any mission from the map.'), enter);
      return;
    }
    const mission = currentMission();
    const title = el('h2', '', mission.title);
    title.id = 'next-title';
    const label = data.progress.completed_tasks === 0 ? 'Start training' : 'Continue';
    const go = button(`button ${B}primary`, label, () => { location.hash = missionHash(mission); });
    box.append(el('p', 'eyebrow', `Mission ${missionNumber(mission)} of ${data.missions.length}${mission.final ? ' · Final' : mission.lab ? ' · Linux Lab' : ''}`),
               title, el('p', `${B}next-summary`, mission.summary),
               el('p', `${B}next-meta`, `${mission.done} of ${mission.tasks.length} activities done`), go);
  }

  // --------------------------------------------------------------- activity
  let view = null; // {mission, index, task, parts}
  function showActivity(mission, index) {
    const task = mission.tasks[index];
    const shellTask = task.kind === 'shell';
    if (!shellTask) leaveTerminal();
    showView('activity-view');
    setTab(shellTask ? 'lab' : 'missions');
    const root = $('activity-view');
    if (shell.panel && root.contains(shell.panel)) shell.panel.remove(); // kept alive, re-mounted below
    shell.onCwd = null;
    root.replaceChildren();
    root.classList.toggle('is-lab', shellTask);
    document.title = `${task.title} · Jarvis3000 Training`;
    view = {mission, index, task, parts: {}};

    const head = el('div', `${B}activity-head`);
    const back = shellTask ? button(`text-button ${B}back`, '← Linux Lab', () => { location.hash = 'lab'; })
      : button(`text-button ${B}back`, '← Mission map', () => { location.hash = 'map'; });
    // Where this activity sits: its lab (Linux Lab) or its mission, then what it counts toward.
    const where = el('div', `${B}where`);
    const eyebrow = el('p', 'eyebrow');
    const context = el('p', `${B}where-context`);
    where.append(eyebrow, context);
    const steps = el('ol', `${B}steps`);
    const pager = el('nav', `${B}pager`);
    pager.setAttribute('aria-label', 'Previous and next activity');
    head.append(back, where, steps, pager);
    Object.assign(view.parts, {steps, eyebrow, context, pager});

    const article = el('article', `${B}activity`);
    const header = el('header', `${B}activity-header`);
    const title = el('h2', '', task.title);
    title.id = 'activity-title';
    title.tabIndex = -1;
    article.setAttribute('aria-labelledby', title.id);
    const badge = el('p', `${B}done-badge`, '✓ Done');
    view.parts.badge = badge;
    header.append(title, badge, el('p', `${B}goal`, task.goal));
    const instruction = el('p', `${B}instruction`);
    instruction.append(el('span', `${B}instruction-label`, mission.final ? 'Your task' : 'Try it'), document.createTextNode(task.instruction));
    const stage = el('div', `${B}stage ${B}stage--${task.kind}`);
    const result = el('p', `${B}result`);
    result.setAttribute('role', 'status');
    result.hidden = true;
    view.parts.result = result;
    const actions = el('div', `${B}actions`);
    view.parts.actions = actions;
    const hints = el('ol', `${B}hints`);
    hints.setAttribute('aria-label', 'Hints');
    view.parts.hints = hints;
    article.append(header, instruction, stage, result, actions, hints);
    root.append(head, article);

    ({pick: renderPick, command: renderCommand, archive: renderArchive, compare: renderCompare, shell: renderShell})[task.kind](task, stage);
    renderChrome();
    renderHints(task.hints);
    if (task.completed) say('You’ve done this one. Try it again any time; your progress stays.', 'info');
    title.focus({preventScroll: true});
    window.scrollTo({top: 0, behavior: 'auto'});
  }

  function say(text, tone) {
    const result = view.parts.result;
    result.textContent = text;
    result.dataset.tone = tone || '';
    result.hidden = !text;
    if (view.task.kind === 'shell') requestAnimationFrame(sizeTerminal);
  }

  // The activities Previous and Next walk through. In the Linux Lab: every lab
  // activity in lab order (Labs 1-2 and 3-6 belong to different missions).
  // Elsewhere: the journey in mission-map order.
  function track(mission) {
    const missions = mission.lab ? labMissions() : data.missions;
    return missions.flatMap(m => m.tasks.map((task, index) => ({mission: m, index, task})));
  }
  function renderChrome() {
    const {mission, index, task, parts} = view;
    const total = data.missions.length;
    const number = missionNumber(mission);
    // Dots: this lab's activities in the Linux Lab, this mission's elsewhere.
    const siblings = mission.tasks.map((item, i) => ({item, i})).filter(({item}) => !mission.lab || item.lab === task.lab);
    const position = siblings.findIndex(({i}) => i === index) + 1;
    if (mission.lab) {
      parts.eyebrow.textContent = `Linux Lab ${task.lab} of ${Object.keys(LAB_NAMES).length} · ${LAB_NAMES[task.lab]} · activity ${position} of ${siblings.length}`;
      parts.context.textContent = `Counts toward Mission ${number} of ${total}, ${mission.title}: ${mission.done} of ${mission.tasks.length} activities done`;
      parts.steps.setAttribute('aria-label', `Activities in Lab ${task.lab}`);
    } else {
      parts.eyebrow.textContent = `Mission ${number} of ${total} · ${mission.title}`;
      parts.context.textContent = `Activity ${position} of ${siblings.length} · ${mission.done} of ${mission.tasks.length} done`;
      parts.steps.setAttribute('aria-label', `Activities in Mission ${number}`);
    }
    parts.steps.replaceChildren();
    siblings.forEach(({item, i}, n) => {
      const li = el('li');
      const dot = button(`${B}step${item.completed ? ' is-done' : ''}`, item.completed ? '✓' : String(n + 1),
                         () => { location.hash = taskHash(mission, i); });
      dot.setAttribute('aria-label', `Activity ${n + 1}: ${item.title}${item.completed ? ', done' : ''}`);
      if (i === index) dot.setAttribute('aria-current', 'step');
      li.append(dot);
      parts.steps.append(li);
    });
    renderPager();
    parts.badge.hidden = !task.completed;
    // Actions: the activity's own check button (if any) stays first.
    parts.actions.querySelectorAll('[data-nav]').forEach(node => node.remove());
    const hint = parts.actions.querySelector(`.${B}hint-button`) || button(`text-button ${B}hint-button`, '', requestHint);
    if (!hint.isConnected) parts.actions.append(hint);
    if (!task.completed) return;
    const next = mission.tasks[index + 1];
    let nav;
    if (next) nav = button(`button ${B}primary`, 'Next activity →', () => { location.hash = taskHash(mission, index + 1); });
    else if (data.progress.unlocked && mission.final) { nav = el('a', `button ${B}primary`, 'Enter Jarvis'); nav.href = '/'; }
    else if (mission.status === 'completed') {
      const following = data.missions[missionNumber(mission)];
      nav = button(`button ${B}primary`, following && following.status !== 'locked' ? `Next mission: ${following.title} →` : 'Back to the map',
                   () => { location.hash = following && following.status !== 'locked' ? missionHash(following) : 'map'; });
    }
    if (nav) { nav.dataset.nav = 'true'; parts.actions.append(nav); }
    if (task.kind === 'shell') requestAnimationFrame(sizeTerminal);
  }

  function renderPager() {
    const {mission, task, parts} = view;
    const items = track(mission);
    const at = items.findIndex(item => item.task.id === task.id);
    const describe = item => item.mission.lab ? `Lab ${item.task.lab}: ${item.task.title}` : `${item.task.title} (Mission ${missionNumber(item.mission)})`;
    parts.pager.replaceChildren();
    for (const [step, text] of [[-1, '← Previous'], [1, 'Next →']]) {
      const target = items[at + step];
      const control = button(`text-button ${B}pager-button`, text);
      const which = step < 0 ? 'Previous' : 'Next';
      if (!target) {
        control.setAttribute('aria-disabled', 'true');
        control.setAttribute('aria-label', `${which} activity: none, this is the ${step < 0 ? 'first' : 'last'} one`);
      } else if (target.mission.status === 'locked') {
        const why = `${describe(target)} is locked until you finish Mission ${missionNumber(currentMission())}, ${currentMission().title}.`;
        control.setAttribute('aria-disabled', 'true');
        control.setAttribute('aria-label', `${which} activity: ${why}`);
        control.title = why;
        control.addEventListener('click', () => say(why, 'info'));
      } else {
        control.setAttribute('aria-label', `${which} activity: ${describe(target)}`);
        control.title = describe(target);
        control.addEventListener('click', () => { location.hash = taskHash(target.mission, target.index); });
      }
      parts.pager.append(control);
    }
  }

  function renderHints(list) {
    const {task, parts} = view;
    parts.hints.replaceChildren(...list.map(text => el('li', '', text)));
    parts.hints.hidden = !list.length;
    const hint = parts.actions.querySelector(`.${B}hint-button`);
    const more = list.length < task.hint_total;
    hint.textContent = more ? (list.length ? 'Another hint' : 'Need a hint?') : 'No more hints';
    hint.setAttribute('aria-disabled', String(!more));
  }
  async function requestHint(event) {
    if (event.currentTarget.getAttribute('aria-disabled') === 'true') return;
    try { renderHints((await post(taskUrl(view.task, 'hint'))).hints); }
    catch (error) { say(error.message, 'error'); }
  }

  // After every attempt: refresh progress, keep the activity on screen.
  async function settle(result) {
    const wasUnlocked = data.progress.unlocked;
    const {mission, index} = view;
    await refresh();
    view.mission = data.missions.find(m => m.id === mission.id);
    view.task = view.mission.tasks[index];
    renderChrome();
    if (result.status === 'completed') {
      let text = result.message || 'Done.';
      if (!wasUnlocked && data.progress.unlocked) text += ' Training complete: Jarvis is unlocked in this browser.';
      else if (result.mission_completed && !view.mission.tasks[index + 1]) text += ' Mission complete.';
      say(text, 'success');
      view.parts.actions.querySelector('[data-nav]')?.focus({preventScroll: true});
    }
  }

  // One busy guard per control, without `disabled`, so focus is never lost.
  async function busy(control, work) {
    if (control.getAttribute('aria-busy') === 'true') return;
    control.setAttribute('aria-busy', 'true');
    try { await work(); } catch (error) { say(error.message, 'error'); } finally { control.removeAttribute('aria-busy'); }
  }

  // ---------------------------------------- questions (chips or typed answers)
  function questions(task, stage, beforeCheck) {
    const form = el('form', `${B}questions`);
    form.noValidate = true;
    const several = task.fields.length > 1;
    for (const field of task.fields) {
      let set;
      if (field.input) {
        // A typed answer (Linux Lab): a path, a name or a number from the terminal.
        set = el('div', `${B}field ${B}field--input`);
        const id = `answer-${task.id}-${field.id}`.replace(/[^\w-]/g, '-');
        const label = el('label', `${B}field-label`, field.label);
        label.htmlFor = id;
        const input = el('input', `${B}text-input`);
        Object.assign(input, {id, type: 'text', autocomplete: 'off', spellcheck: false, maxLength: 200});
        input.setAttribute('autocapitalize', 'none');
        if (field.input === 'number') input.inputMode = 'numeric';
        if (field.placeholder) input.placeholder = field.placeholder;
        input.addEventListener('input', () => clearMark(set));
        set.append(label, input);
      } else {
        set = el('fieldset', `${B}field`);
        set.append(el('legend', '', field.label));
        const options = el('div', `${B}chips`);
        for (const option of field.options) {
          const label = el('label', `${B}chip`);
          const input = el('input');
          Object.assign(input, {type: 'radio', name: `${task.id}:${field.id}`, value: option.id});
          input.addEventListener('change', () => clearMark(set));
          label.append(input, el('span', '', option.label));
          options.append(label);
        }
        set.append(options);
      }
      set.dataset.field = field.id;
      if (several) {
        const note = el('p', `${B}field-note`);
        note.hidden = true;
        set.append(note);
      }
      form.append(set);
    }
    const check = el('button', `button ${B}primary`, 'Check');
    check.type = 'submit';
    view.parts.actions.prepend(check);
    form.addEventListener('submit', event => {
      event.preventDefault();
      busy(check, async () => {
        const answers = {};
        for (const set of form.querySelectorAll('[data-field]')) {
          const typed = set.querySelector(`.${B}text-input`);
          const chosen = typed || set.querySelector('input:checked');
          if (chosen && chosen.value) answers[set.dataset.field] = chosen.value;
        }
        const result = await post(taskUrl(task, 'attempt'), {answers});
        markFields(form, result.fields || []);
        const wrong = (result.fields || []).filter(f => f.status !== 'correct');
        if (result.status === 'completed') {
          if (beforeCheck) beforeCheck(result);
        } else {
          say(task.kind !== 'shell' && wrong.length === 1 && !several ? wrong[0].message : result.message, 'error');
        }
        await settle(result);
      });
    });
    check.setAttribute('form', form.id = `form-${task.id}`.replace(/[^\w-]/g, '-'));
    stage.append(form);
    return form;
  }
  function clearMark(set) {
    set.classList.remove('is-right', 'is-wrong');
    set.querySelectorAll(`.${B}chip`).forEach(c => c.classList.remove('is-right', 'is-wrong'));
    const note = set.querySelector(`.${B}field-note`);
    if (note) note.hidden = true;
  }
  function markFields(form, fields) {
    for (const item of fields) {
      const set = form.querySelector(`[data-field="${CSS.escape(item.field)}"]`);
      if (!set) continue;
      clearMark(set);
      const right = item.status === 'correct';
      const chosen = set.querySelector('input:checked')?.closest(`.${B}chip`);
      if (chosen) chosen.classList.add(right ? 'is-right' : 'is-wrong');
      if (set.querySelector(`.${B}text-input`)) set.classList.add(right ? 'is-right' : 'is-wrong');
      const note = set.querySelector(`.${B}field-note`);
      if (note && !right) { note.textContent = item.message; note.hidden = false; }
    }
  }

  // -------------------------------------------------- Mission 1: dashboard
  function renderPick(task, stage) {
    const preview = el('div', `${B}preview`);
    preview.setAttribute('role', 'group');
    preview.setAttribute('aria-label', 'Sample Jarvis dashboard with invented data');
    const top = el('div', `${B}preview-top`);
    const nav = el('div', `${B}preview-nav`);
    nav.setAttribute('role', 'group');
    nav.setAttribute('aria-label', 'Sample dashboard sections');
    const panels = {};
    const choose = async (target, control) => busy(control, async () => {
      const result = await post(taskUrl(task, 'attempt'), {target});
      say(result.message, result.status === 'completed' ? 'success' : 'error');
      await settle(result);
    });
    for (const [target, label, panel] of [['nav-overview', 'Overview', 'graph'], ['nav-health', 'Capture health', null],
                                           ['nav-live', 'Live', 'live'], ['nav-archive', 'Archive', 'archive']]) {
      const link = button(`${B}preview-link`, label, event => {
        Object.values(panels).forEach(p => p.classList.toggle('is-highlighted', p === panels[panel]));
        choose(target, event.currentTarget);
      });
      nav.append(link);
    }
    top.append(el('span', `${B}preview-brand`, 'JARVIS3000'), nav, el('span', `${B}tag`, 'Sample data'));

    const grid = el('div', `${B}preview-grid`);
    const captures = task.preview.captures;
    const timeOf = id => captures.find(c => c.id === id)?.time || '';
    // People graph, as app.js draws it: one bar per analyzed ten-minute photo.
    // Selecting a bar opens its matching photo in the Capture archive, in Photo view.
    const graph = el('section', `${B}preview-panel ${B}preview-graph`);
    graph.append(el('h3', '', 'People in the room'), el('p', `${B}preview-note`, '10-minute photos · sample day'));
    const bars = el('div', `${B}bars`);
    bars.setAttribute('role', 'group');
    bars.setAttribute('aria-label', 'People graph, one bar per analyzed photo');
    const readout = el('p', `${B}preview-readout`, 'Select a bar to read its count and open its photo.');
    for (const bar of task.preview.bars) {
      if (bar.people === null) {
        // No analysis, so no people count: the real graph leaves this slot blank.
        const slot = el('span', `${B}bar ${B}bar--blank`);
        slot.setAttribute('role', 'img');
        slot.setAttribute('aria-label', `${bar.time}, no saved people count`);
        slot.append(el('span', `${B}bar-fill`), el('span', `${B}bar-time`, bar.time));
        bars.append(slot);
        continue;
      }
      const control = button(`${B}bar ${B}bar--p${Math.min(bar.people, 4)}`);
      control.setAttribute('aria-label', `${people(bar.people)} at ${bar.time}; open photo`);
      control.setAttribute('aria-pressed', 'false');
      control.append(el('span', `${B}bar-fill`), el('span', `${B}bar-time`, bar.time));
      control.addEventListener('click', event => {
        bars.querySelectorAll('[aria-pressed]').forEach(b => b.setAttribute('aria-pressed', String(b === control)));
        readout.textContent = `${people(bar.people)} observed at ${timeOf(bar.capture)} · saved capture`;
        openPhoto(bar.capture, 'Opened from the people graph');
        choose(bar.id, event.currentTarget);
      });
      bars.append(control);
    }
    graph.append(bars, readout);
    // Live view: a drawn sample, never the camera.
    const live = el('section', `${B}preview-panel ${B}preview-live`);
    live.append(el('h3', '', 'Live view'));
    const screen = el('div', `${B}live-screen`);
    const start = button(`button ${B}live-start`, 'Start live view', event => {
      const image = el('img');
      image.src = imageUrl('T-100', 'original');
      image.alt = 'Simulated live view: a drawn sample of the classroom. No camera is used.';
      screen.replaceChildren(image, el('span', `${B}tag ${B}tag--over`, 'Simulated · no camera'));
      choose('live-start', event.currentTarget);
    });
    screen.append(start);
    live.append(screen);
    // Capture archive: the selected photo, then Daily captures, newest first.
    const archive = el('section', `${B}preview-panel ${B}preview-archive`);
    archive.append(el('h3', '', 'Capture archive'));
    const opened = el('figure', `${B}preview-photo`);
    const thumbs = el('div', `${B}thumbs`);
    thumbs.setAttribute('role', 'group');
    thumbs.setAttribute('aria-label', 'Daily captures, newest first');
    function openPhoto(id, how) {
      thumbs.querySelectorAll('[aria-pressed]').forEach(t => t.setAttribute('aria-pressed', String(t.dataset.capture === id)));
      const image = el('img');
      image.src = imageUrl(id, 'original');
      image.alt = `Sample capture at ${timeOf(id)}`;
      opened.replaceChildren(image, el('figcaption', '', `${timeOf(id)} · Photo · ${how}`));
      opened.hidden = false;
      Object.values(panels).forEach(p => p.classList.toggle('is-highlighted', p === archive));
    }
    opened.hidden = true;
    captures.forEach((capture, i) => {
      const thumb = button(`${B}thumb`, '', event => {
        openPhoto(capture.id, 'Selected in Daily captures');
        choose('capture-' + capture.id, event.currentTarget);
      });
      thumb.dataset.capture = capture.id;
      thumb.setAttribute('aria-pressed', 'false');
      const image = el('img');
      image.src = imageUrl(capture.id, 'original');
      image.alt = '';
      thumb.append(image, el('span', '', capture.time + (i === 0 ? ' · LATEST' : '')));
      thumb.setAttribute('aria-label', `Inspect capture ${capture.time}`);
      thumbs.append(thumb);
    });
    archive.append(opened, thumbs);
    Object.assign(panels, {graph, live, archive});
    grid.append(graph, live, archive);
    preview.append(top, grid);
    stage.append(preview);
  }

  // ------------------------------------------------------ Mission 2: music
  function renderCommand(task, stage) {
    const wrap = el('div', `${B}music`);
    const console_ = el('div', `${B}console`);
    const head = el('div', `${B}console-head`);
    head.append(el('span', '', 'Jarvis console'), el('span', `${B}tag`, 'Simulated'));
    const log = el('div', `${B}console-log`);
    log.setAttribute('role', 'log');
    log.setAttribute('aria-live', 'off'); // feedback is announced once, by the result line
    log.setAttribute('aria-label', 'Console history');
    log.tabIndex = 0;
    log.append(el('p', `${B}console-note`, 'Type what you would say after “Hey Jarvis”. Nothing you type is run.'));
    const line = el('form', `${B}console-line`);
    const id = `command-${task.id}`;
    const label = el('label', '', 'Hey Jarvis,');
    label.htmlFor = id;
    const input = el('input');
    Object.assign(input, {id, type: 'text', autocomplete: 'off', spellcheck: false, maxLength: 200});
    input.setAttribute('autocapitalize', 'none');
    const send = el('button', 'button', 'Send');
    send.type = 'submit';
    line.append(label, input, send);
    console_.append(head, log, line);

    const player = el('aside', `${B}player`);
    player.setAttribute('aria-label', 'Simulated music player');
    const drawPlayer = (state, step) => {
      const playing = state.state === 'playing';
      player.classList.toggle('is-playing', playing);
      player.replaceChildren();
      const disc = el('span', `${B}player-disc`);
      disc.setAttribute('aria-hidden', 'true');
      const status = el('p', `${B}player-state`, playing ? '▶ Playing' : '■ Stopped');
      const song = state.song || task.song;
      const info = el('div', `${B}player-info`);
      info.append(el('p', `${B}player-title`, song.title), el('p', `${B}player-artist`, song.artist));
      const steps = el('ol', `${B}player-steps`);
      steps.setAttribute('aria-label', 'Steps');
      task.step_labels.forEach((text, i) => {
        const done = i < step;
        const item = el('li', done ? 'is-done' : '', `${done ? '✓' : '○'} ${text}`);
        steps.append(item);
      });
      player.append(el('p', 'eyebrow', 'Spotify · simulated'), disc, status, info, steps, el('p', `${B}player-note`, 'No audio plays.'));
    };
    drawPlayer(task.player, task.step);
    wrap.append(console_, player);
    stage.append(wrap);

    line.addEventListener('submit', event => {
      event.preventDefault();
      const command = input.value;
      busy(send, async () => {
        const result = await post(taskUrl(task, 'attempt'), {command});
        log.append(el('p', `${B}console-you`, '› ' + command));
        if (result.reply) {
          const reply = el('p', `${B}console-jarvis`);
          reply.append(el('span', `${B}tag`, 'Simulated'), document.createTextNode(' ' + result.reply));
          log.append(reply);
        }
        log.scrollTop = log.scrollHeight;
        const good = result.status !== 'try_again';
        say(result.message + (result.status === 'in_progress' ? ' Next step.' : ''), good ? 'success' : 'error');
        if (good) input.value = ''; else input.select();
        await settle(result);
        drawPlayer(result.player, result.step >= task.step_total ? task.step_total : result.step);
      });
    });
  }

  // ------------------------------------------- Missions 3, 5, 6: the archive
  function renderArchive(task, stage) {
    const box = el('div', `${B}archive`);
    box.append(el('p', `${B}muted`, 'Loading sample captures…'));
    stage.append(box);
    const form = task.fields ? questions(task, stage) : null;
    if (!form) {
      const check = button(`button quiet`, 'Check my work', event => busy(event.currentTarget, async () => {
        const result = await post(taskUrl(task, 'attempt'), {});
        say(result.message, result.status === 'completed' ? 'success' : 'error');
        await settle(result);
      }));
      view.parts.actions.prepend(check);
    }
    // Actions run one after another, in the order the learner made them, so a
    // quick second click (open, then switch view) is never dropped.
    let queue = Promise.resolve();
    const act = action => { queue = queue.then(() => runAction(action)).catch(error => say(error.message, 'error')); return queue; };
    const runAction = async action => {
      const focus = document.activeElement?.dataset?.focus;
      const state = await post(taskUrl(task, 'sandbox'), action);
      drawArchive(task, box, state, act);
      if (focus) box.querySelector(`[data-focus="${CSS.escape(focus)}"]`)?.focus({preventScroll: true});
      if (state.status === 'completed') say(state.message || 'That’s it.', 'success');
      else if (state.message) say(state.message, 'error');
      else if (view.parts.result.dataset.tone === 'error') say('', '');
      if (state.status === 'completed' || state.task_completed !== view.task.completed) await settle(state);
    };
    api(taskUrl(task, 'sandbox')).then(state => drawArchive(task, box, state, act))
      .catch(error => box.replaceChildren(el('p', `${B}muted`, error.message)));
  }

  function viewSwitch(current, onChange, labels) {
    const group = el('div', 'view-switch');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', labels.name);
    for (const [value, text] of labels.options) {
      const control = button('', text, () => onChange(value));
      control.dataset.focus = 'view-' + value;
      control.setAttribute('aria-pressed', String(current === value));
      group.append(control);
    }
    return group;
  }
  // The dashboard's own labels (index.html): Photo / Detection overlay.
  const IMAGE_VIEWS = {name: 'Image view', options: [['original', 'Photo'], ['overlay', 'Detection overlay']]};

  // "Changes in this capture", with the dashboard's wording (app.js renderSelectedChanges).
  function changeList(capture) {
    const box = el('div', `${B}events`);
    box.append(el('h3', '', 'Changes in this capture'));
    if (capture.changes === null) box.append(el('p', `${B}event is-unknown`, 'This capture has no recorded change analysis.'));
    else if (!capture.changes.length) box.append(el('p', `${B}event is-none`, 'No confirmed changes recorded for this capture.'));
    else for (const change of capture.changes) box.append(changeLine(change));
    return box;
  }

  const score = value => Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—';

  function drawArchive(task, box, state, act) {
    box.replaceChildren();
    const capture = state.capture, selected = state.detection;
    const events = state.tools.includes('events');
    const position = state.captures.findIndex(card => card.id === capture?.id);

    // Daily captures: newest first, the changes-only filter, and the count line.
    const list = el('div', `${B}archive-list`);
    list.setAttribute('role', 'group');
    list.setAttribute('aria-label', 'Daily captures');
    list.append(el('h3', `${B}list-title`, 'Daily captures'));
    if (state.tools.includes('filter')) {
      const filter = el('label', `${B}filter`);
      const toggle = el('input');
      toggle.type = 'checkbox';
      toggle.checked = state.filter;
      toggle.dataset.focus = 'filter';
      toggle.addEventListener('change', () => act({action: 'filter', enabled: toggle.checked}));
      filter.append(toggle, el('span', '', 'Captures with changes only'));
      const hidden = state.total - state.shown;
      list.append(filter, el('p', `${B}count`, `${state.shown} of ${state.total} captures on this day shown`));
      if (hidden) list.append(el('p', `${B}count ${B}count--note`, `Training note: ${hidden} hidden by the filter, not deleted.`));
    }
    const cards = el('ul', `${B}captures`);
    state.captures.forEach((card, i) => {
      const li = el('li');
      const control = button(`${B}capture`, '', () => act({action: 'open', capture: card.id}));
      control.dataset.focus = 'capture-' + card.id;
      control.setAttribute('aria-pressed', String(capture?.id === card.id));
      control.setAttribute('aria-label', `Inspect capture ${card.time}`);
      const thumb = el('img');
      thumb.src = imageUrl(card.id, state.view);
      thumb.alt = '';
      thumb.loading = 'lazy';
      const text = el('span', `${B}capture-text`);
      text.append(el('strong', '', card.time));
      if (i === 0 && !state.filter) text.append(el('small', `${B}latest`, 'LATEST'));
      if (events) text.append(el('small', card.has_changes ? 'has-changes' : !card.analyzed ? 'is-unknown' : '', card.summary));
      control.append(thumb, text);
      li.append(control);
      cards.append(li);
    });
    if (!state.captures.length) cards.append(el('li', `${B}muted`, 'No captures with recorded changes on this day.'));
    list.append(cards);

    // Viewer: Photo / Detection overlay, the picture, and ← / → between captures.
    const viewer = el('div', `${B}viewer`);
    const toolbar = el('div', `${B}toolbar`);
    toolbar.append(viewSwitch(state.view, value => act({action: 'view', view: value}), IMAGE_VIEWS), el('span', `${B}tag`, 'Sample capture'));
    const frame = el('div', `${B}frame`);
    if (capture) {
      const image = el('img');
      const shown = selected ? 'overlay' : state.view;
      image.src = imageUrl(capture.id, shown, selected ? selected.id : null);
      image.alt = `Sample capture at ${capture.time}, ${selected ? `${selected.category} ${selected.number} highlighted` : shown === 'overlay' ? 'detection overlay' : 'photo'}. ${capture.description}`;
      image.width = capture.width;
      image.height = capture.height;
      image.className = `${B}inspectable`;
      image.addEventListener('click', event => {
        const rect = image.getBoundingClientRect();
        const x = Math.round((event.clientX - rect.left) * capture.width / rect.width);
        const y = Math.round((event.clientY - rect.top) * capture.height / rect.height);
        act({action: 'hit', x: Math.max(0, Math.min(capture.width, x)), y: Math.max(0, Math.min(capture.height, y))});
      });
      // Frame labels as app.js writes them.
      const label = selected ? `INSPECTING ${selected.category.toUpperCase()} ${selected.number}` : state.view === 'overlay' ? 'DETECTION OVERLAY' : 'ORIGINAL FRAME';
      frame.append(image, el('span', `${B}frame-label`, label));
    } else {
      frame.append(el('p', `${B}frame-empty`, 'No captures on this day. Choose another filter.'));
    }
    const footer = el('div', `${B}viewer-footer`);
    const step = offset => {
      const next = state.captures[position + offset];
      if (next) act({action: 'open', capture: next.id});
    };
    const previous = button(`${B}frame-step`, '←', () => step(-1));
    previous.setAttribute('aria-label', 'Previous capture');
    previous.dataset.focus = 'previous';
    previous.disabled = position <= 0;
    const next = button(`${B}frame-step`, '→', () => step(1));
    next.setAttribute('aria-label', 'Next capture');
    next.dataset.focus = 'next';
    next.disabled = position < 0 || position >= state.captures.length - 1;
    const counter = el('span', `${B}frame-position`, `${String(position + 1).padStart(2, '0')} / ${String(state.captures.length).padStart(2, '0')}`);
    footer.append(el('span', `${B}muted`, capture ? `Captured ${capture.time}` : 'No frame selected'), previous, counter, next);
    viewer.append(toolbar, frame, footer);

    // Object inspector, as on the dashboard: a list of this picture's detections.
    if (capture) {
      const inspector = el('section', `${B}inspector`);
      const head = el('div', `${B}inspector-head`);
      head.append(el('h3', '', 'Object inspector'));
      if (selected) {
        const clear = button('text-button', 'Clear selection ×', () => act({action: 'clear'}));
        clear.dataset.focus = 'clear';
        head.append(clear);
      }
      inspector.append(head);
      inspector.append(el('p', `${B}muted`, selected ? 'Selected mask highlighted; the rest of the picture is dimmed.'
        : `${capture.detections.length} detections in the selected categories. Choose an object below or click the picture.`));
      if (selected) {
        const detail = el('p', `${B}selection`);
        detail.append(el('strong', '', `${selected.category} ${selected.number}`), document.createTextNode(` · Detection score ${score(selected.score)} · ${capture.time}`));
        inspector.append(detail);
      }
      const objects = el('div', `${B}objects`);
      objects.setAttribute('role', 'group');
      objects.setAttribute('aria-label', 'Detected objects in the selected picture');
      for (const item of capture.detections) {
        const chip = button(`${B}object`, '', () => act(selected?.id === item.id ? {action: 'clear'} : {action: 'select', detection: item.id}));
        chip.append(el('span', '', `${item.category} ${item.number}`), el('small', '', score(item.score)));
        chip.setAttribute('aria-label', `Inspect ${item.category} ${item.number}`);
        chip.dataset.focus = 'object-' + item.id;
        chip.setAttribute('aria-pressed', String(selected?.id === item.id));
        objects.append(chip);
      }
      inspector.append(objects, el('p', `${B}footnote`, 'Numbers apply to this picture only. A detection score is a model estimate.'));
      viewer.append(inspector);
      if (events) viewer.append(changeList(capture));
    }
    box.append(list, viewer);
  }

  // ----------------------------------------------------- Mission 4: compare
  function renderCompare(task, stage) {
    const wrap = el('div', `${B}compare`);
    let side = 'after', mode = 'original';
    const toolbar = el('div', `${B}toolbar`);
    const frames = el('div', `${B}compare-frames`);
    const draw = () => {
      toolbar.replaceChildren();
      const sides = {name: 'Capture', options: [['before', `Before · ${task.captures.before.time}`], ['after', `After · ${task.captures.after.time}`]]};
      const switcher = viewSwitch(side, value => { side = value; draw(); toolbar.querySelector(`[data-focus="view-${value}"]`)?.focus(); }, sides);
      switcher.classList.add(`${B}side-switch`);
      // The same Photo / Detection overlay switch as the dashboard viewer.
      const views = viewSwitch(mode, value => { mode = value; draw(); toolbar.querySelector(`[data-focus="view-${value}"]`)?.focus(); }, IMAGE_VIEWS);
      toolbar.append(switcher, views, el('span', `${B}tag`, 'Sample captures'));
      frames.dataset.side = side;
      frames.replaceChildren();
      for (const which of ['before', 'after']) {
        const capture = task.captures[which];
        const figure = el('figure', `${B}compare-frame is-${which}`);
        const image = el('img');
        image.src = imageUrl(capture.id, mode);
        image.alt = `${which === 'before' ? 'Before' : 'After'}, sample capture at ${capture.time}${mode === 'overlay' ? ', detection overlay' : ''}. ${capture.description}`;
        image.width = capture.width;
        image.height = capture.height;
        figure.append(image, el('figcaption', '', `${which === 'before' ? 'Before' : 'After'} · ${capture.time}`));
        frames.append(figure);
      }
    };
    draw();
    wrap.append(toolbar, frames);
    stage.append(wrap);
    const revealBox = el('div', `${B}reveal`);
    const showReveal = changes => {
      revealBox.replaceChildren(el('h3', '', `Changes in the ${task.captures.after.time} capture`));
      if (!changes.length) revealBox.append(el('p', `${B}event is-none`, 'No confirmed changes recorded for this capture.'));
      for (const change of changes) revealBox.append(changeLine(change));
      revealBox.hidden = false;
    };
    revealBox.hidden = true;
    questions(task, stage, result => showReveal(result.reveal || []));
    stage.append(revealBox);
    if (task.reveal) showReveal(task.reveal);
  }

  // ---------------------------------------------------- Linux Lab activities
  // A real shell in the learner's own sandbox (linux_lab.py). Checks read the
  // shell and workspace on the server; nothing typed here is graded as text.
  // Wide screens: the guide (example, new commands, answers) beside the terminal,
  // so the instruction, the terminal and the Check button fit on a laptop screen.
  function renderShell(task, stage) {
    const layout = el('div', `${B}lab-layout`);
    const guide = el('div', `${B}lab-guide`);
    if (task.example) guide.append(exampleBox(task));
    if (task.commands && task.commands.length) guide.append(glossary(task.commands));
    const work = el('div', `${B}lab-work`);
    const slot = el('div', `${B}terminal-slot`);
    work.append(slot);
    if (task.id === 'linux-practice.music') {
      work.classList.add('has-player');
      work.append(labPlayer());
    }
    layout.append(guide, work);
    stage.append(layout);
    mountTerminal(slot);
    // The result sits beside the Check button, so a message never pushes it off screen.
    view.parts.actions.prepend(view.parts.result);
    if (task.fields) {
      questions(task, stage);
    } else {
      const check = button(`button ${B}primary`, 'Check', event => busy(event.currentTarget, async () => {
        const result = await post(taskUrl(task, 'attempt'), {});
        say(result.message, result.status === 'completed' ? 'success' : 'error');
        await settle(result);
      }));
      view.parts.actions.prepend(check);
    }
    if (!guide.childElementCount) layout.classList.add('is-terminal-only');
    requestAnimationFrame(sizeTerminal);
  }

  // On a wide screen, make the terminal as tall as the screen allows while the
  // instruction, the terminal and the Check row are all visible together. The
  // guide column scrolls within the terminal's height instead of stretching it.
  // No inline styles (OCS guide): this picks one of the height steps the
  // stylesheet defines (.lab-layout[data-height], 144px to 320px in 16px steps).
  const TERMINAL_MIN = 144, TERMINAL_STEP = 16, TERMINAL_STEPS = 11; // about 8 to 18 rows
  function sizeTerminal() {
    if (!shell.body || !shell.panel?.isConnected) return;
    const layout = view && view.task.kind === 'shell' && $('activity-view').querySelector(`.${B}lab-layout`);
    if (!layout) return;
    if (!window.matchMedia('(min-width: 1000px)').matches) {
      delete layout.dataset.height;
      fitTerminal();
      return;
    }
    const current = shell.body.getBoundingClientRect().height;
    const bottom = view.parts.actions.getBoundingClientRect().bottom + window.scrollY + 16;
    const wanted = current - (bottom - window.innerHeight);
    const step = Math.min(TERMINAL_STEPS, Math.max(0, Math.floor((wanted - TERMINAL_MIN) / TERMINAL_STEP)));
    if (layout.dataset.height !== String(step)) layout.dataset.height = String(step);
    fitTerminal();
  }

  // An example says where it runs. With a start folder, the caption compares it
  // with the folder the terminal is really in, and says how to get there.
  function exampleBox(task) {
    const example = el('figure', `${B}example`);
    const caption = el('figcaption');
    const code = el('pre');
    code.append(el('code', '', task.example));
    example.append(caption, code);
    if (task.example_kind === 'python') {
      caption.append(el('span', '', 'Python to put in the file (not a terminal command)'));
      return example;
    }
    if (!task.start) {
      caption.append(el('span', '', 'Example · works from any folder'));
      return example;
    }
    const where = el('span', `${B}example-start`);
    caption.append(el('span', '', 'Example · starts in '), el('code', '', task.start), where);
    const update = cwd => {
      where.replaceChildren();
      where.className = `${B}example-start`;
      if (!cwd) return;
      if (cwd === task.start) {
        where.classList.add('is-here');
        where.textContent = ' · ✓ you are there';
      } else {
        where.classList.add('is-elsewhere');
        where.append(document.createTextNode(` · you are in ${cwd}. To go there first: `), el('code', '', `cd ${task.start}`));
      }
    };
    shell.onCwd = update;
    update(shell.cwd);
    return example;
  }
  function glossary(commands) {
    const box = el('div', `${B}glossary`);
    const heading = el('p', `${B}glossary-title`, 'New in this activity');
    const list = el('dl');
    for (const [term, meaning] of commands) {
      const row = el('div');
      const name = el('dt');
      name.append(el('code', '', term));
      row.append(name, el('dd', '', meaning));
      list.append(row);
    }
    box.append(heading, list);
    return box;
  }

  const shell = {panel: null, body: null, status: null, reset: null, term: null, fit: null, session: null,
                 offset: 0, alive: false, reading: null, pending: '', sending: false, starting: null,
                 escape: false, resizeTimer: 0, resetArmed: 0, cwd: '', where: null, onCwd: null};
  // The shell reports its folder before every prompt (OSC 7, linux_lab.BASHRC),
  // exactly as pwd prints it, so this always matches the prompt.
  function setCwd(path) {
    shell.cwd = path;
    const text = path ? `in ${path}` : '';
    if (shell.where && shell.where.textContent !== text) { // announced only when the folder changes
      shell.where.textContent = text;
      requestAnimationFrame(sizeTerminal); // a long folder can wrap the header
      shell.where.title = path ? 'The folder your terminal is in, as pwd prints it' : '';
    }
    if (shell.onCwd) shell.onCwd(path);
  }

  function terminalPanel() {
    if (shell.panel) return shell.panel;
    const panel = el('section', `${B}terminal`);
    panel.setAttribute('aria-label', 'Linux Lab terminal');
    const head = el('div', `${B}terminal-head`);
    const title = el('span', `${B}terminal-title`, 'Terminal');
    const where = el('span', `${B}terminal-cwd`);
    where.setAttribute('aria-live', 'polite');
    const reset = button(`text-button ${B}terminal-reset`, 'Reset workspace', confirmReset);
    head.append(title, where, reset);
    const body = el('div', `${B}terminal-body`);
    const foot = el('div', `${B}terminal-foot`);
    const status = el('p', `${B}terminal-status`);
    status.setAttribute('role', 'status');
    const keys = el('p', `${B}terminal-keys`, 'Esc, then Tab, leaves the terminal');
    const tag = el('span', `${B}tag`, 'Sandboxed · no network · files kept');
    tag.title = 'Your own isolated shell. Your files, history and folder are kept between visits.';
    foot.append(tag, status, keys);
    panel.append(head, body, foot);
    Object.assign(shell, {panel, body, status, reset, title, where});
    setCwd(shell.cwd);
    return panel;
  }
  const setStatus = text => {
    if (shell.status) shell.status.textContent = text;
    requestAnimationFrame(sizeTerminal);
  };

  function mountTerminal(slot) {
    slot.append(terminalPanel());
    // Moving the terminal resets its scrollbar to the top while xterm still thinks
    // it shows the latest lines, so scrollToBottom() alone does nothing and the next
    // scroll event jumps to the top. Scrolling up and back down puts them in step.
    requestAnimationFrame(() => {
      sizeTerminal();
      if (shell.term) { shell.term.scrollToTop(); shell.term.scrollToBottom(); }
    });
    openShell();
  }
  // Leaving the lab: stop reading output. The shell keeps running on the server
  // until it is idle for 20 minutes; files and history are kept regardless.
  function leaveTerminal() {
    if (shell.reading) { shell.reading.abort(); shell.reading = null; }
    shell.panel?.remove();
  }

  function openShell() {
    if (shell.starting) return shell.starting;
    shell.starting = (async () => {
      try {
        const info = await api('/api/onboarding/lab/status');
        if (!info.available) { unavailable(info.reason); return; }
        if (!createTerminal()) return;
        await startShell();
      } catch (error) {
        setStatus(error.message);
      } finally {
        shell.starting = null;
      }
    })();
    return shell.starting;
  }
  function unavailable(reason) {
    shell.body.replaceChildren();
    const box = el('div', `${B}terminal-off`);
    box.append(el('p', '', 'The Linux Lab can’t run on this server.'), el('p', `${B}muted`, reason),
               el('p', `${B}muted`, 'Activities that use the terminal can’t be completed here. Ask the person who runs this Jarvis website.'));
    shell.body.append(box);
    shell.reset.hidden = true;
    setStatus('');
  }
  function createTerminal() {
    if (shell.term) return true;
    if (!window.Terminal || !window.FitAddon) { unavailable('The terminal display didn’t load. Reload the page.'); return false; }
    shell.body.replaceChildren();
    const term = new window.Terminal({
      cursorBlink: true, scrollback: 3000, fontSize: 14, fontFamily: 'Consolas, "Liberation Mono", monospace',
      theme: {background: '#060d15', foreground: '#e3f5fc', cursor: '#6ee6ff', selectionBackground: '#1d4a5c'},
    });
    const fit = new window.FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open(shell.body);
    term.onData(sendKeys);
    // OSC 7 "file://host/path": the shell's folder, sent before each prompt.
    term.parser.registerOscHandler(7, value => {
      const path = value.replace(/^file:\/\/[^/]*/, '');
      if (path.startsWith('/')) setCwd(path);
      return true;
    });
    term.onResize(size => {
      if (shell.session && shell.alive) post('/api/onboarding/lab/resize', {session: shell.session, cols: size.cols, rows: size.rows}).catch(() => {});
    });
    // Esc then Tab leaves the terminal, so keyboard users are never trapped.
    // The Esc is held back until the next key: sent to the shell before any
    // other key (nano and less use it), dropped before Tab, so coming back and
    // typing doesn't start with a stray Esc (bash would read Esc+c as Meta-c).
    term.attachCustomKeyEventHandler(event => {
      if (event.type !== 'keydown') return true;
      if (event.key === 'Escape' && !event.ctrlKey && !event.altKey && !event.metaKey) {
        if (shell.escape) sendKeys('\x1b');
        shell.escape = true;
        return false;
      }
      if (['Shift', 'Control', 'Alt', 'Meta'].includes(event.key)) return true;
      if (shell.escape) {
        shell.escape = false;
        if (event.key === 'Tab') {
          event.preventDefault();
          focusAround(event.shiftKey);
          return false;
        }
        sendKeys('\x1b');
      }
      return true;
    });
    term.textarea?.addEventListener('blur', () => { shell.escape = false; });
    Object.assign(shell, {term, fit});
    window.addEventListener('resize', () => { clearTimeout(shell.resizeTimer); shell.resizeTimer = setTimeout(sizeTerminal, 150); });
    fitTerminal();
    return true;
  }
  function fitTerminal() {
    if (!shell.term || !shell.panel?.isConnected) return;
    try { shell.fit.fit(); } catch { /* not laid out yet */ }
  }
  function focusAround(backwards) {
    const all = [...document.querySelectorAll('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])')]
      .filter(node => !node.hidden && node.offsetParent !== null && !shell.body.contains(node));
    const after = node => shell.panel.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING && !shell.panel.contains(node);
    const target = backwards ? shell.reset : all.find(after);
    (target || shell.reset).focus();
  }

  async function startShell() {
    setStatus('Starting your training shell…');
    const info = await post('/api/onboarding/lab/start', {cols: shell.term.cols, rows: shell.term.rows});
    if (info.session !== shell.session) {
      shell.term.reset();
      shell.session = info.session;
      shell.offset = 0;
      setCwd(''); // until the new shell's first prompt says where it is
    }
    shell.alive = true;
    shell.reset.hidden = false;
    setStatus(''); // running normally: the footer keeps to one line
    stream();
  }
  function closed() {
    shell.alive = false;
    setStatus('The shell has closed. Press Enter in the terminal to start a new one. Your files are kept.');
  }
  async function stream() {
    if (shell.reading) return;
    const controller = shell.reading = new AbortController();
    try {
      while (shell.session && shell.panel?.isConnected && !controller.signal.aborted) {
        const id = shell.session;
        const response = await fetch(`/api/onboarding/lab/stream?session=${encodeURIComponent(id)}&offset=${shell.offset}`,
                                     {cache: 'no-store', credentials: 'same-origin', signal: controller.signal});
        if (response.status === 409) { closed(); break; }
        if (!response.ok || !response.body) throw new Error('The terminal connection dropped. Reconnecting…');
        const begin = response.headers.get('X-Lab-Offset');
        if (begin !== null) shell.offset = Number(begin);
        const reader = response.body.getReader();
        for (;;) {
          const {value, done} = await reader.read();
          if (done) break;
          shell.offset += value.length;
          shell.term.write(value);
        }
        const info = await api('/api/onboarding/lab/status');
        if (!info.running || info.session !== id) { closed(); break; }
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setStatus(error.message || 'The terminal connection dropped. Reconnecting…');
        setTimeout(() => { if (shell.panel?.isConnected && shell.alive) stream(); }, 2000);
      }
    } finally {
      if (shell.reading === controller) shell.reading = null;
    }
  }
  function sendKeys(data) {
    if (!shell.alive) {
      if (data.includes('\r') && !shell.starting) openShell();
      return;
    }
    shell.pending += data;
    if (!shell.sending) flushKeys();
  }
  async function flushKeys() {
    shell.sending = true;
    try {
      while (shell.pending) {
        const chars = Array.from(shell.pending);
        shell.pending = chars.slice(4000).join('');
        try {
          await post('/api/onboarding/lab/input', {session: shell.session, data: chars.slice(0, 4000).join('')});
        } catch (error) {
          shell.pending = '';
          if (/closed/.test(error.message)) closed(); else setStatus(error.message);
        }
      }
    } finally {
      shell.sending = false;
    }
  }
  async function confirmReset(event) {
    const control = event.currentTarget;
    if (Date.now() - shell.resetArmed > 6000) {
      shell.resetArmed = Date.now();
      control.textContent = 'Erase your changes? Click again';
      setTimeout(() => { if (Date.now() - shell.resetArmed >= 6000) control.textContent = 'Reset workspace'; }, 6100);
      return;
    }
    shell.resetArmed = 0;
    control.textContent = 'Reset workspace';
    try {
      setStatus('Resetting your workspace…');
      await post('/api/onboarding/lab/reset');
      shell.alive = false;
      shell.session = null;
      if (shell.reading) { shell.reading.abort(); shell.reading = null; }
      await openShell();
      setStatus('Workspace reset: a fresh copy of the training files.');
    } catch (error) {
      setStatus(error.message);
    }
  }

  // The training music adapter's pretend player (Lab 6). It reads only this
  // learner's sandbox; nothing plays anywhere.
  function labPlayer() {
    const box = el('aside', `${B}player ${B}lab-player`);
    box.setAttribute('aria-label', 'Training music player');
    let last = '';
    const draw = state => {
      const signature = JSON.stringify(state);
      if (signature === last) return;
      last = signature;
      const playing = state.state === 'playing';
      box.classList.toggle('is-playing', playing);
      const disc = el('span', `${B}player-disc`);
      disc.setAttribute('aria-hidden', 'true');
      const info = el('div', `${B}player-info`);
      info.append(el('p', `${B}player-title`, state.track ? state.track.name : 'Nothing loaded'),
                  el('p', `${B}player-artist`, state.track ? state.track.artists : 'Play a song from the terminal'));
      const log = el('ol', `${B}player-log`);
      log.setAttribute('aria-label', 'Recent music commands');
      for (const entry of state.log.slice(-3)) log.append(el('li', entry.ok ? '' : 'is-error', `${entry.command} → ${entry.result}`));
      box.replaceChildren(el('p', 'eyebrow', 'Training adapter · no audio'), disc,
                          el('p', `${B}player-state`, playing ? '▶ Playing' : state.state === 'paused' ? '❚❚ Paused' : '■ Stopped'),
                          info, log, el('p', `${B}player-note`, 'Reads ~/.lab/music.json in your sandbox. No sound, no Spotify.'));
    };
    draw({state: 'stopped', track: null, log: []});
    const poll = async () => {
      if (!box.isConnected) return;
      try { draw(await api('/api/onboarding/lab/music')); } catch { /* keep the last state */ }
      setTimeout(poll, 1500);
    };
    setTimeout(poll, 0);
    return box;
  }

  // ------------------------------------------------------- Linux Lab tab
  const REFERENCE = [
    ['pwd', 'Print the folder you are in'],
    ['ls  ·  ls -l', 'List files (-l adds sizes and dates)'],
    ['cd folder  ·  cd ..  ·  cd', 'Go into a folder, up one, or home'],
    ['find . -name NAME', 'Search for files by name, starting here'],
    ['grep -n PATTERN FILE', 'Print matching lines with their numbers'],
    ['less FILE', 'Read a long file: Space, b, /word, n, q to quit'],
    ['cat FILE', 'Print a whole file'],
    ['A | head  ·  A | wc -l', 'Keep the first 10 lines of what A prints, or count them'],
    ['python3 -m json.tool FILE', 'Print a JSON file neatly'],
    ['nano FILE', 'Edit: Ctrl+O Enter saves, Ctrl+X exits, Ctrl+K cuts a line'],
    ['python3 FILE.py', 'Run a Python program'],
    ['pgrep -af PATTERN', 'List running programs that match, with their PIDs'],
    ['type NAME', 'Tell whether NAME is a program or command bash can run'],
    ['Ctrl+C', 'Stop the program that is running'],
  ];
  function showLab(note) {
    showView('lab-view');
    setTab('lab');
    document.title = 'Linux Lab · Jarvis3000 Training';
    const root = $('lab-view');
    if (shell.panel && root.contains(shell.panel)) shell.panel.remove();
    shell.onCwd = null;
    root.replaceChildren();
    view = null;
    const intro = el('div', `${B}intro`);
    const title = el('h1', '', 'Practice in a real terminal');
    title.id = 'lab-title';
    title.tabIndex = -1;
    intro.append(el('p', 'eyebrow', 'Linux Lab'), title,
                 el('p', `${B}lead`, 'Your own sandboxed copy of the Jarvis project. Nothing you type here reaches the classroom computer, its camera, its speakers, or Spotify.'),
                 el('p', `${B}lab-progress`, `${labProgressText()}. A mission is complete when all of its labs are done.`));
    const labs = el('div', `${B}labs`);
    const tasks = labMissions().flatMap(mission => mission.tasks.map((task, index) => ({mission, task, index})));
    for (const number of Object.keys(LAB_NAMES).map(Number)) {
      const items = tasks.filter(item => item.task.lab === number);
      if (!items.length) continue;
      const card = el('section', `${B}lab-card`);
      const heading = el('h2', '', `Lab ${number}: ${LAB_NAMES[number]}`);
      heading.id = `lab-${number}`;
      card.setAttribute('aria-labelledby', heading.id);
      const mission = items[0].mission;
      const done = items.filter(item => item.task.completed).length;
      const before = data.missions[missionNumber(mission) - 2];
      const state = `Part of Mission ${missionNumber(mission)} · ` + (mission.status === 'locked'
        ? `opens after Mission ${missionNumber(before)}, ${before.title}`
        : done === items.length ? 'all done' : `${done} of ${items.length} activities done`);
      card.classList.toggle('is-locked', mission.status === 'locked');
      card.classList.toggle('is-done', done === items.length);
      const list = el('ol', `${B}lab-tasks`);
      for (const item of items) {
        const li = el('li');
        const go = button(`${B}lab-task${item.task.completed ? ' is-done' : ''}`, '', () => {
          if (mission.status === 'locked') { $('lab-note').textContent = `Locked. Finish ${currentMission().title} first.`; return; }
          location.hash = `lab/${item.task.id}`;
        });
        go.append(el('span', `${B}lab-task-mark`, item.task.completed ? '✓' : mission.status === 'locked' ? '·' : '○'),
                  el('span', '', item.task.title));
        if (mission.status === 'locked') go.setAttribute('aria-disabled', 'true');
        go.setAttribute('aria-label', `${item.task.title}${item.task.completed ? ', done' : mission.status === 'locked' ? ', locked' : ''}`);
        li.append(go);
        list.append(li);
      }
      card.append(heading, el('p', `${B}lab-state`, state), list);
      labs.append(card);
    }
    const message = el('p', `${B}map-note`, note || '');
    message.id = 'lab-note';
    message.setAttribute('role', 'status');
    const reference = el('details', `${B}reference`);
    const table = el('table');
    const body = el('tbody');
    for (const [command, meaning] of REFERENCE) {
      const row = el('tr');
      const cell = el('td');
      cell.append(el('code', '', command));
      row.append(cell, el('td', '', meaning));
      body.append(row);
    }
    table.append(body);
    const kinds = el('p', `${B}muted`, 'Bash commands run in a terminal. Jarvis commands are sentences after “Hey Jarvis”. Website controls are buttons on the dashboard. They are not interchangeable.');
    reference.append(el('summary', '', 'Command reference'), table, kinds);
    const practice = el('section', `${B}lab-practice`);
    const practiceTitle = el('h2', '', 'Free practice');
    practiceTitle.id = 'lab-practice-title';
    practice.setAttribute('aria-labelledby', practiceTitle.id);
    const slot = el('div', `${B}terminal-slot`);
    practice.append(practiceTitle, el('p', `${B}muted`, 'Same shell and files as the activities. Use it any time as a reference.'), slot);
    root.append(intro, labs, message, reference, practice);
    mountTerminal(slot);
    title.focus({preventScroll: true});
  }

  // ---------------------------------------------------------------- routing
  function route() {
    if (!data) return;
    const [kind, missionId, number] = decodeURIComponent(location.hash.slice(1)).split('/');
    if (kind === 'lab') {
      const found = missionId ? labTask(missionId) : null;
      if (found && found.mission.status !== 'locked') { showActivity(found.mission, found.index); return; }
      showLab(found ? `Locked. Finish ${currentMission().title} first.` : '');
      return;
    }
    const mission = kind === 'm' && data.missions.find(m => m.id === missionId);
    if (mission && mission.lab && mission.status !== 'locked') {
      location.replace('#' + missionHash(mission));
      return;
    }
    if (mission && mission.status !== 'locked') {
      const wanted = Number(number) - 1;
      showActivity(mission, wanted >= 0 && wanted < mission.tasks.length ? wanted : firstOpen(mission));
      return;
    }
    const previous = view?.mission?.id;
    view = null;
    showMap(previous);
  }
  window.addEventListener('hashchange', () => { refresh().then(route).catch(fail); });
  function fail(error) {
    $('loading').hidden = false;
    $('loading').textContent = error.message;
  }
  $('dev-reset').addEventListener('click', () => {
    post('/api/onboarding/reset').then(() => { location.hash = 'map'; return refresh(); }).then(() => showMap()).catch(fail);
  });
  refresh().then(() => { $('loading').hidden = true; route(); }).catch(fail);
})();
