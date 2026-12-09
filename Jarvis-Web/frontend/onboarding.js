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

  // -------------------------------------------------------------------- map
  const STATE_TEXT = {completed: 'Done', current: 'Up next', locked: 'Locked'};
  function showMap(focusMission) {
    $('activity-view').hidden = true;
    $('map-view').hidden = false;
    document.title = 'Jarvis3000 · Training';
    const p = data.progress;
    $('progress-text').textContent = `${p.completed_missions} of ${p.total_missions} missions complete`;
    $('progress-meter').max = p.total_missions;
    $('progress-meter').value = p.completed_missions;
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
      node.append(marker, text);
      node.setAttribute('aria-label', `Mission ${number}: ${mission.title}. ${started}.`);
      if (mission.status === 'current') node.setAttribute('aria-current', 'step');
      if (mission.status === 'locked') node.setAttribute('aria-disabled', 'true');
      node.addEventListener('click', () => {
        if (mission.status === 'locked') {
          $('map-note').textContent = `Locked. Finish ${currentMission().title} first.`;
          return;
        }
        location.hash = `m/${mission.id}`;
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
      box.append(el('p', 'eyebrow', 'All six missions'), title,
                 el('p', `${B}next-summary`, 'Jarvis is unlocked in this browser. You can replay any mission from the map.'), enter);
      return;
    }
    const mission = currentMission();
    const title = el('h2', '', mission.title);
    title.id = 'next-title';
    const label = data.progress.completed_tasks === 0 ? 'Start training' : 'Continue';
    const go = button(`button ${B}primary`, label, () => { location.hash = `m/${mission.id}`; });
    box.append(el('p', 'eyebrow', `Mission ${missionNumber(mission)} of ${data.missions.length}${mission.final ? ' · Final' : ''}`),
               title, el('p', `${B}next-summary`, mission.summary),
               el('p', `${B}next-meta`, `${mission.done} of ${mission.tasks.length} activities done`), go);
  }

  // --------------------------------------------------------------- activity
  let view = null; // {mission, index, task, parts}
  function showActivity(mission, index) {
    const task = mission.tasks[index];
    $('map-view').hidden = true;
    const root = $('activity-view');
    root.hidden = false;
    root.replaceChildren();
    document.title = `${task.title} · Jarvis3000 Training`;
    view = {mission, index, task, parts: {}};

    const head = el('div', `${B}activity-head`);
    const back = button(`text-button ${B}back`, '← Mission map', () => { location.hash = 'map'; });
    const where = el('p', 'eyebrow', `Mission ${missionNumber(mission)} · ${mission.title}`);
    const steps = el('ol', `${B}steps`);
    steps.setAttribute('aria-label', 'Activities in this mission');
    head.append(back, where, steps);
    view.parts.steps = steps;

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

    ({pick: renderPick, command: renderCommand, archive: renderArchive, compare: renderCompare})[task.kind](task, stage);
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
  }

  function renderChrome() {
    const {mission, index, task, parts} = view;
    parts.steps.replaceChildren();
    mission.tasks.forEach((item, i) => {
      const li = el('li');
      const dot = button(`${B}step${item.completed ? ' is-done' : ''}`, item.completed ? '✓' : String(i + 1),
                         () => { location.hash = `m/${mission.id}/${i + 1}`; });
      dot.setAttribute('aria-label', `Activity ${i + 1}: ${item.title}${item.completed ? ', done' : ''}`);
      if (i === index) dot.setAttribute('aria-current', 'step');
      li.append(dot);
      parts.steps.append(li);
    });
    parts.badge.hidden = !task.completed;
    // Actions: the activity's own check button (if any) stays first.
    parts.actions.querySelectorAll('[data-nav]').forEach(node => node.remove());
    const hint = parts.actions.querySelector(`.${B}hint-button`) || button(`text-button ${B}hint-button`, '', requestHint);
    if (!hint.isConnected) parts.actions.append(hint);
    if (!task.completed) return;
    const next = mission.tasks[index + 1];
    let nav;
    if (next) nav = button(`button ${B}primary`, 'Next activity →', () => { location.hash = `m/${mission.id}/${index + 2}`; });
    else if (data.progress.unlocked && mission.final) { nav = el('a', `button ${B}primary`, 'Enter Jarvis'); nav.href = '/'; }
    else if (mission.status === 'completed') {
      const following = data.missions[missionNumber(mission)];
      nav = button(`button ${B}primary`, following && following.status !== 'locked' ? `Next mission: ${following.title} →` : 'Back to the map',
                   () => { location.hash = following && following.status !== 'locked' ? `m/${following.id}` : 'map'; });
    }
    if (nav) { nav.dataset.nav = 'true'; parts.actions.append(nav); }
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

  // ------------------------------------------------------- questions (chips)
  function questions(task, stage, beforeCheck) {
    const form = el('form', `${B}questions`);
    form.noValidate = true;
    for (const field of task.fields) {
      const set = el('fieldset', `${B}field`);
      set.dataset.field = field.id;
      set.append(el('legend', '', field.label));
      const options = el('div', `${B}chips`);
      for (const option of field.options) {
        const label = el('label', `${B}chip`);
        const input = el('input');
        Object.assign(input, {type: 'radio', name: `${task.id}:${field.id}`, value: option.id});
        input.addEventListener('change', () => set.querySelectorAll(`.${B}chip`).forEach(c => c.classList.remove('is-right', 'is-wrong')));
        label.append(input, el('span', '', option.label));
        options.append(label);
      }
      set.append(options);
      form.append(set);
    }
    const check = el('button', `button ${B}primary`, 'Check');
    check.type = 'submit';
    view.parts.actions.prepend(check);
    form.addEventListener('submit', event => {
      event.preventDefault();
      busy(check, async () => {
        const answers = {};
        for (const set of form.querySelectorAll('fieldset[data-field]')) {
          const chosen = set.querySelector('input:checked');
          if (chosen) answers[set.dataset.field] = chosen.value;
        }
        const result = await post(taskUrl(task, 'attempt'), {answers});
        markFields(form, result.fields || []);
        const wrong = (result.fields || []).filter(f => f.status !== 'correct');
        if (result.status === 'completed') {
          if (beforeCheck) beforeCheck(result);
        } else {
          say(wrong.length === 1 && task.fields.length === 1 ? wrong[0].message : result.message, 'error');
        }
        await settle(result);
      });
    });
    check.setAttribute('form', form.id = `form-${task.id}`);
    stage.append(form);
    return form;
  }
  function markFields(form, fields) {
    for (const item of fields) {
      const set = form.querySelector(`fieldset[data-field="${CSS.escape(item.field)}"]`);
      const chosen = set?.querySelector('input:checked')?.closest(`.${B}chip`);
      set?.querySelectorAll(`.${B}chip`).forEach(c => c.classList.remove('is-right', 'is-wrong'));
      if (chosen) chosen.classList.add(item.status === 'correct' ? 'is-right' : 'is-wrong');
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

  // ---------------------------------------------------------------- routing
  function route() {
    if (!data) return;
    const [kind, missionId, number] = decodeURIComponent(location.hash.slice(1)).split('/');
    const mission = kind === 'm' && data.missions.find(m => m.id === missionId);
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
