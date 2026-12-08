'use strict';
// Jarvis onboarding client. It renders lessons and sends answers, typed
// commands, and sandbox actions to the server, which alone decides completion.
// Learner text is only ever displayed with textContent and sent as JSON.
(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const STAGE = {practice: 'Guided practice', challenge: 'Challenge'};
  const STATUS = {completed: 'Completed', current: 'In progress', locked: 'Locked'};
  const MARK = {completed: '✓', current: '•', locked: '–'};
  const CHANGE = {
    new_object: {label: 'New object', tone: 'added', icon: '+'},
    object_missing: {label: 'Object missing', tone: 'missing', icon: '−'},
    object_returned: {label: 'Object returned', tone: 'returned', icon: '↩'},
    person_count_changed: {label: 'People changed', tone: 'people', icon: '◉'},
  };
  let data = null, shownMission = null;

  async function api(path, options = {}) {
    const response = await fetch(path, {
      cache: 'no-store', credentials: 'same-origin', ...options,
      headers: options.body ? {'Content-Type': 'application/json'} : undefined,
    });
    if (response.status === 401) {
      location.assign('/login');
      throw Error('Your session ended. Sign in again.');
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(typeof body.detail === 'string' ? body.detail : 'Something went wrong. Try again.');
    return body;
  }
  const post = (path, body) => api(path, {method: 'POST', body: JSON.stringify(body || {})});

  // ---------------------------------------------------------------- progress
  function missionIndex(id) { return data.missions.findIndex(m => m.id === id); }
  function renderProgress() {
    const p = data.progress;
    $('learner-name').textContent = `Signed in as ${data.learner}`;
    $('progress-text').textContent = `${p.completed_missions} of ${p.total_missions} missions completed`;
    $('progress-meter').max = p.total_missions;
    $('progress-meter').value = p.completed_missions;
    $('unlock-text').textContent = p.unlocked
      ? 'Jarvis is unlocked for your learner ID. You can still revisit any lesson.'
      : `To unlock Jarvis, complete: ${p.remaining.join(', ')}.`;
    $('enter-jarvis').hidden = !p.unlocked;
    $('dev-reset').hidden = !data.dev_reset;
  }
  function renderNav() {
    const list = $('mission-list');
    list.replaceChildren();
    data.missions.forEach((mission, index) => {
      const item = el('li');
      const button = el('button', `jarvis-onboarding__mission is-${mission.status}`);
      button.type = 'button';
      button.dataset.mission = mission.id;
      if (mission.id === shownMission) button.setAttribute('aria-current', 'step');
      const mark = el('span', 'jarvis-onboarding__mark', MARK[mission.status]);
      mark.setAttribute('aria-hidden', 'true');
      const text = el('span', 'jarvis-onboarding__mission-text');
      text.append(el('span', 'jarvis-onboarding__mission-title', `${index + 1}. ${mission.title}`),
                  el('span', 'jarvis-onboarding__mission-status', STATUS[mission.status]));
      button.append(mark, text);
      button.onclick = () => { location.hash = mission.id; };
      item.append(button);
      list.append(item);
    });
  }
  async function refresh() {
    data = await api('/api/onboarding/missions');
    renderProgress();
    renderNav();
  }

  // ------------------------------------------------------------------ lesson
  function paragraphs(items) {
    const box = el('div', 'jarvis-onboarding__prose');
    for (const item of items) {
      if (typeof item === 'string') box.append(el('p', '', item));
      else if (Array.isArray(item.list)) {
        const list = el('ul');
        for (const entry of item.list) list.append(el('li', '', entry));
        box.append(list);
      }
    }
    return box;
  }
  function example(value) {
    const section = el('section', 'jarvis-onboarding__example');
    section.append(el('h3', '', value.title));
    if (value.kind === 'terminal') {
      const screen = el('div', 'jarvis-onboarding__terminal-screen');
      screen.setAttribute('role', 'group');
      screen.setAttribute('aria-label', 'Example terminal transcript');
      for (const line of value.lines) {
        if (line.input) screen.append(el('p', 'is-input', '> ' + line.input));
        else screen.append(el('p', 'is-output', line.output));
      }
      section.append(screen);
    } else {
      const list = el('ol');
      for (const line of value.lines) list.append(el('li', '', line));
      section.append(list);
    }
    return section;
  }
  function renderLesson(focus) {
    const lesson = $('lesson');
    const index = missionIndex(shownMission);
    const mission = data.missions[index];
    lesson.replaceChildren();
    const header = el('header', 'jarvis-onboarding__lesson-header');
    header.append(el('p', 'eyebrow', `Mission ${index + 1} of ${data.missions.length}${mission.final ? ' · Final' : ''}`));
    const title = el('h2', '', mission.title);
    title.id = 'lesson-title';
    header.append(title, el('p', `jarvis-onboarding__state is-${mission.status}`, `${MARK[mission.status]} ${STATUS[mission.status]}`));
    lesson.append(header);
    if (mission.status === 'locked') {
      const before = data.missions.slice(0, index).filter(m => m.status !== 'completed').map(m => m.title);
      const box = el('div', 'jarvis-onboarding__locked');
      box.append(el('p', '', `This mission opens after you complete: ${before.join(', ')}.`));
      const back = el('button', 'button', `Go to ${data.missions.find(m => m.status === 'current').title}`);
      back.type = 'button';
      back.onclick = () => { location.hash = data.missions.find(m => m.status === 'current').id; };
      box.append(back);
      lesson.append(box);
    } else {
      if (mission.final && data.progress.unlocked) lesson.append(completionBlock());
      const objective = el('div', 'jarvis-onboarding__objective');
      objective.append(el('h3', '', 'Objective'), el('p', '', mission.objective));
      const learn = el('section', 'jarvis-onboarding__learn');
      learn.append(el('h3', '', 'Learn'), paragraphs(mission.explanation));
      lesson.append(objective, learn, example(mission.example));
      for (const task of mission.tasks) lesson.append(renderTask(task));
      const footer = el('footer', 'jarvis-onboarding__lesson-footer');
      footer.id = 'lesson-footer';
      lesson.append(footer);
      renderFooter();
    }
    if (focus) lesson.focus({preventScroll: true});
    if (focus) lesson.scrollIntoView({block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }
  function completionBlock() {
    const block = el('section', 'jarvis-onboarding__complete');
    block.setAttribute('aria-labelledby', 'complete-title');
    const title = el('h3', '', 'Training complete');
    title.id = 'complete-title';
    const enter = el('a', 'button', 'Enter Jarvis');
    enter.href = '/';
    block.append(title, el('p', '', 'You completed all six missions. Jarvis is unlocked for your learner ID.'), enter);
    return block;
  }
  function renderFooter() {
    const footer = $('lesson-footer');
    if (!footer) return;
    const index = missionIndex(shownMission), mission = data.missions[index];
    footer.replaceChildren();
    if (mission.status !== 'completed') {
      const left = mission.tasks.filter(t => !t.completed).length;
      footer.append(el('p', 'jarvis-onboarding__muted', `${left} ${left === 1 ? 'task' : 'tasks'} left in this mission.`));
      return;
    }
    footer.append(el('p', 'jarvis-onboarding__done', '✓ Mission completed.'));
    const next = data.missions[index + 1];
    if (next) {
      const button = el('button', 'button', `Next: ${next.title}`);
      button.type = 'button';
      button.onclick = () => { location.hash = next.id; };
      footer.append(button);
    } else if (data.progress.unlocked && !$('lesson').querySelector('.jarvis-onboarding__complete')) {
      $('lesson').insertBefore(completionBlock(), $('lesson').children[1]);
    }
  }

  // ------------------------------------------------------------------- tasks
  function renderTask(task) {
    const article = el('article', 'jarvis-onboarding__task');
    article.id = 'task-' + task.id;
    const head = el('div', 'jarvis-onboarding__task-head');
    const title = el('h3', '', task.title);
    title.id = `title-${task.id}`;
    article.setAttribute('aria-labelledby', title.id);
    const badge = el('p', 'jarvis-onboarding__badge');
    head.append(el('p', 'eyebrow', STAGE[task.stage]), title, badge);
    article.append(head, el('p', 'jarvis-onboarding__prompt', task.prompt));
    const feedback = el('p', 'jarvis-onboarding__feedback');
    feedback.setAttribute('role', 'status');
    feedback.hidden = true;
    const body = el('div', 'jarvis-onboarding__task-body');
    article.append(body);
    if (task.kind === 'command') renderCommand(task, body, feedback);
    if (task.kind === 'archive') renderArchiveTask(task, body);
    if (task.kind === 'form' && task.capture) body.append(captureViewer(task.capture));
    let form = null;
    if (task.fields) {
      form = el('form', 'jarvis-onboarding__questions');
      form.noValidate = true;
      for (const field of task.fields) form.append(fieldset(task, field));
      body.append(form);
    }
    const actions = el('div', 'jarvis-onboarding__actions');
    if (task.kind !== 'command') {
      const check = el('button', 'button', task.kind === 'archive' ? 'Check my work' : 'Check answers');
      check.type = 'button';
      check.onclick = () => submitAnswers(task, article, form, feedback, check);
      if (form) form.onsubmit = event => { event.preventDefault(); check.click(); };
      actions.append(check);
    }
    const hint = el('button', 'text-button jarvis-onboarding__hint-button');
    hint.type = 'button';
    const hints = el('ol', 'jarvis-onboarding__hints');
    hints.setAttribute('aria-label', 'Hints');
    actions.append(hint);
    article.append(actions, hints, feedback);
    const showHints = list => {
      hints.replaceChildren(...list.map(text => el('li', '', text)));
      hints.hidden = !list.length;
      const more = list.length < task.hint_total;
      hint.textContent = !more ? 'No more hints' : list.length ? `Show another hint (${list.length + 1} of ${task.hint_total})` : `Show a hint (1 of ${task.hint_total})`;
      hint.setAttribute('aria-disabled', String(!more));
    };
    showHints(task.hints);
    hint.onclick = async () => {
      if (hint.getAttribute('aria-disabled') === 'true') return;
      try { const result = await post(`/api/onboarding/tasks/${encodeURIComponent(task.id)}/hint`); showHints(result.hints); }
      catch (error) { say(feedback, error.message, 'error'); }
    };
    setBadge(article, task.completed);
    return article;
  }
  function setBadge(article, completed) {
    const badge = article.querySelector('.jarvis-onboarding__badge');
    badge.textContent = completed ? '✓ Completed' : 'Not completed yet';
    badge.classList.toggle('is-completed', completed);
    article.classList.toggle('is-completed', completed);
  }
  function say(node, text, tone) {
    node.textContent = text;
    node.hidden = !text;
    node.dataset.tone = tone || '';
  }
  function fieldset(task, field) {
    const set = el('fieldset', 'jarvis-onboarding__field');
    set.dataset.field = field.id;
    set.append(el('legend', '', field.label));
    for (const option of field.options) {
      const label = el('label', 'jarvis-onboarding__option');
      const input = el('input');
      input.type = 'radio';
      input.name = `${task.id}:${field.id}`;
      input.value = option.id;
      label.append(input, el('span', '', option.label));
      set.append(label);
    }
    const note = el('p', 'jarvis-onboarding__field-note');
    note.id = `note-${task.id}-${field.id}`;
    note.hidden = true;
    set.setAttribute('aria-describedby', note.id);
    set.append(note);
    return set;
  }
  function collect(form) {
    const answers = {};
    if (!form) return answers;
    for (const set of form.querySelectorAll('fieldset[data-field]')) {
      const checked = set.querySelector('input:checked');
      if (checked) answers[set.dataset.field] = checked.value;
    }
    return answers;
  }
  async function submitAnswers(task, article, form, feedback, button) {
    // A busy flag, not `disabled`: disabling the focused button drops focus.
    if (button.getAttribute('aria-busy') === 'true') return;
    button.setAttribute('aria-busy', 'true');
    try {
      const result = await post(`/api/onboarding/tasks/${encodeURIComponent(task.id)}/attempt`, {answers: collect(form)});
      for (const item of result.fields || []) {
        const note = form?.querySelector(`#note-${CSS.escape(task.id)}-${CSS.escape(item.field)}`);
        if (!note) continue;
        const prefix = item.status === 'correct' ? '✓ Correct.' : item.status === 'missing' ? '! Not answered.' : '✗ Try again.';
        note.textContent = item.status === 'correct' ? prefix : `${prefix} ${item.message}`;
        note.dataset.tone = item.status === 'correct' ? 'success' : 'error';
        note.hidden = false;
      }
      await afterAttempt(task, article, feedback, result);
    } catch (error) {
      say(feedback, error.message, 'error');
    } finally {
      button.removeAttribute('aria-busy');
    }
  }
  async function afterAttempt(task, article, feedback, result) {
    const good = result.status === 'completed' || result.status === 'in_progress';
    say(feedback, (good ? '✓ ' : '✗ ') + result.message, good ? 'success' : 'error');
    setBadge(article, result.task_completed);
    const wasUnlocked = data.progress.unlocked;
    await refresh();
    renderFooter();
    if (!wasUnlocked && data.progress.unlocked) {
      say(feedback, '✓ ' + result.message + ' Training complete: Jarvis is unlocked. Use Enter Jarvis when you are ready.', 'success');
    }
  }

  // ----------------------------------------------------------------- command
  function renderCommand(task, body, feedback) {
    const terminal = el('div', 'jarvis-onboarding__terminal');
    terminal.append(el('p', 'jarvis-onboarding__terminal-label', `Training song: “${task.song.title}” by ${task.song.artist} · simulated, no audio plays`));
    const screen = el('div', 'jarvis-onboarding__terminal-screen');
    screen.setAttribute('role', 'log');
    screen.setAttribute('aria-live', 'off');
    screen.setAttribute('aria-label', 'Simulated Jarvis transcript');
    screen.tabIndex = 0;
    screen.append(el('p', 'is-system', 'Training terminal. Type what you would say after “Hey Jarvis”. Nothing you type is run.'));
    const steps = el('p', 'jarvis-onboarding__steps');
    const setSteps = step => { steps.textContent = task.step_total > 1 ? `Step ${Math.min(step + 1, task.step_total)} of ${task.step_total}` + (step >= task.step_total ? ' · all steps done' : '') : ''; steps.hidden = task.step_total < 2; };
    setSteps(task.step);
    const line = el('form', 'jarvis-onboarding__terminal-line');
    const id = `command-${task.id}`;
    const label = el('label', '', 'Hey Jarvis ›');
    label.htmlFor = id;
    const input = el('input');
    Object.assign(input, {id, type: 'text', autocomplete: 'off', spellcheck: false, maxLength: 200});
    input.setAttribute('autocapitalize', 'none');
    input.setAttribute('aria-describedby', `${id}-help`);
    const send = el('button', 'button', 'Send');
    send.type = 'submit';
    line.append(label, input, send);
    const help = el('p', 'jarvis-onboarding__help', 'Press Enter to send. Capitalization and punctuation don’t matter.');
    help.id = `${id}-help`;
    terminal.append(screen, line, help, steps);
    body.append(terminal);
    line.onsubmit = async event => {
      event.preventDefault();
      const command = input.value;
      if (send.getAttribute('aria-busy') === 'true') return;
      send.setAttribute('aria-busy', 'true');
      try {
        const result = await post(`/api/onboarding/tasks/${encodeURIComponent(task.id)}/attempt`, {command});
        screen.append(el('p', 'is-input', '> ' + command));
        if (result.reply) screen.append(el('p', 'is-output', result.reply));
        const good = result.status === 'completed' || result.status === 'in_progress';
        screen.append(el('p', good ? 'is-success' : 'is-error', (good ? '✓ ' : '✗ ') + result.message));
        screen.scrollTop = screen.scrollHeight;
        if (result.step !== null) { task.step = result.step; setSteps(result.step); }
        if (good) input.value = '';
        else input.select();
        await afterAttempt(task, body.closest('article'), feedback, result);
      } catch (error) {
        say(feedback, error.message, 'error');
      } finally {
        send.removeAttribute('aria-busy');
      }
    };
  }

  // ------------------------------------------------- captures and the archive
  const imageUrl = (capture, view, highlight) => `/api/onboarding/fixtures/${encodeURIComponent(capture)}.svg?view=${view}` + (highlight === undefined || highlight === null ? '' : `&highlight=${highlight}`);
  function changeList(changes) {
    const box = el('div', 'jarvis-onboarding__changes');
    box.append(el('h4', '', 'Changes in this capture'));
    if (changes === null) box.append(el('p', 'jarvis-onboarding__muted', 'This capture has no recorded change analysis.'));
    else if (!changes.length) box.append(el('p', 'jarvis-onboarding__muted', 'No confirmed changes recorded for this capture.'));
    else for (const change of changes) {
      const type = CHANGE[change.event] || {label: 'Observation', tone: 'added', icon: '·'};
      box.append(el('span', 'change-line ' + type.tone, `${type.icon} ${type.label}: ${change.message}`));
    }
    return box;
  }
  function description(text) {
    const details = el('details', 'jarvis-onboarding__description');
    details.append(el('summary', '', 'Image description'), el('p', '', text));
    return details;
  }
  function viewSwitch(current, onChange) {
    const group = el('div', 'view-switch');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', 'Image view');
    for (const [value, label] of [['photo', 'Photo'], ['overlay', 'Detection overlay']]) {
      const button = el('button', '', label);
      button.type = 'button';
      button.dataset.focus = 'view-' + value;
      button.setAttribute('aria-pressed', String(current === value));
      button.onclick = () => onChange(value);
      group.append(button);
    }
    return group;
  }
  function captureViewer(captureId) {
    // Read-only viewer for questions about one training capture.
    const box = el('div', 'jarvis-onboarding__viewer');
    let capture = null, view = 'photo';
    const draw = () => {
      box.replaceChildren();
      if (!capture) { box.append(el('p', 'jarvis-onboarding__muted', 'Loading the training capture…')); return; }
      const toolbar = el('div', 'jarvis-onboarding__toolbar');
      toolbar.append(viewSwitch(view, value => { view = value; const key = document.activeElement?.dataset?.focus; draw(); box.querySelector(`[data-focus="${key}"]`)?.focus(); }));
      const frame = el('div', 'jarvis-onboarding__frame');
      const image = el('img');
      image.src = imageUrl(capture.id, view);
      image.alt = `Training capture ${capture.id} at ${capture.time}, ${view === 'overlay' ? 'detection overlay' : 'photo'}. ${capture.description}`;
      image.width = capture.width;
      image.height = capture.height;
      frame.append(image);
      const found = capture.detections.map(d => `${d.category} ${d.number}`).join(', ');
      box.append(toolbar, frame, el('p', 'jarvis-onboarding__caption', `Training capture ${capture.id} · ${capture.time} · Detected: ${found || 'nothing'}`),
                 description(capture.description), changeList(capture.changes));
    };
    draw();
    api(`/api/onboarding/captures/${encodeURIComponent(captureId)}`).then(value => { capture = value; draw(); })
      .catch(error => { box.replaceChildren(el('p', 'jarvis-onboarding__feedback', error.message)); });
    return box;
  }
  function renderArchiveTask(task, body) {
    const box = el('div', 'jarvis-onboarding__archive');
    box.append(el('p', 'jarvis-onboarding__muted', 'Loading the training archive…'));
    body.append(box);
    const act = async (action) => {
      const key = document.activeElement?.dataset?.focus;
      try {
        const state = await post(`/api/onboarding/tasks/${encodeURIComponent(task.id)}/sandbox`, action);
        drawArchive(task, box, state, act);
        if (key) box.querySelector(`[data-focus="${CSS.escape(key)}"]`)?.focus({preventScroll: true});
      } catch (error) {
        const status = box.querySelector('.jarvis-onboarding__archive-status');
        if (status) say(status, error.message, 'error');
      }
    };
    api(`/api/onboarding/tasks/${encodeURIComponent(task.id)}/sandbox`).then(state => drawArchive(task, box, state, act))
      .catch(error => { box.replaceChildren(el('p', 'jarvis-onboarding__feedback', error.message)); });
  }
  function drawArchive(task, box, state, act) {
    box.replaceChildren();
    const viewer = el('div', 'jarvis-onboarding__archive-viewer');
    const capture = state.capture, selected = state.detection;
    const toolbar = el('div', 'jarvis-onboarding__toolbar');
    toolbar.append(viewSwitch(state.view, value => act({action: 'view', view: value})));
    viewer.append(toolbar);
    const frame = el('div', 'jarvis-onboarding__frame');
    if (capture) {
      const image = el('img');
      const view = selected ? 'overlay' : state.view;
      image.src = imageUrl(capture.id, view, selected ? selected.id : null);
      image.alt = `Training capture ${capture.id} at ${capture.time}, ${selected ? 'inspecting ' + selected.category + ' ' + selected.number : view === 'overlay' ? 'detection overlay' : 'photo'}. ${capture.description}`;
      image.width = capture.width;
      image.height = capture.height;
      image.className = 'is-inspectable';
      image.onclick = event => {
        const rect = image.getBoundingClientRect();
        const x = Math.round((event.clientX - rect.left) * capture.width / rect.width);
        const y = Math.round((event.clientY - rect.top) * capture.height / rect.height);
        act({action: 'hit', x: Math.max(0, Math.min(capture.width, x)), y: Math.max(0, Math.min(capture.height, y))});
      };
      const label = el('span', 'frame-label', selected ? `INSPECTING ${selected.category.toUpperCase()} ${selected.number}` : state.view === 'overlay' ? 'DETECTION OVERLAY' : 'ORIGINAL FRAME');
      frame.append(image, label);
    } else {
      const empty = el('div', 'empty-state');
      empty.append(el('h3', '', 'No capture open'), el('p', '', 'Choose a training capture from Daily captures.'));
      frame.append(empty);
    }
    viewer.append(frame);
    viewer.append(el('p', 'jarvis-onboarding__caption', capture ? `Training capture ${capture.id} · ${capture.time}` : 'Training archive'));
    if (capture) viewer.append(description(capture.description));
    // Object inspector, like the dashboard's.
    const inspector = el('section', 'jarvis-onboarding__inspector');
    const head = el('div', 'jarvis-onboarding__inspector-head');
    head.append(el('h4', '', 'Object inspector'));
    if (selected) {
      const clear = el('button', 'text-button', 'Clear selection ×');
      clear.type = 'button';
      clear.dataset.focus = 'clear';
      clear.onclick = () => act({action: 'clear'});
      head.append(clear);
    }
    inspector.append(head);
    const status = el('p', 'jarvis-onboarding__archive-status');
    status.setAttribute('role', 'status');
    status.textContent = state.message || (!capture ? 'Choose a picture to inspect its objects.' : selected ? `Selected ${selected.category} ${selected.number} · ${selected.position} · Detection score ${(selected.score * 100).toFixed(1)}%` : `${capture.detections.length} detections. Choose an object below or click the picture.`);
    inspector.append(status);
    if (capture) {
      const list = el('div', 'detection-list');
      list.setAttribute('role', 'group');
      list.setAttribute('aria-label', 'Detected objects in the selected training capture');
      for (const item of capture.detections) {
        const button = el('button', 'detection-choice');
        button.type = 'button';
        button.dataset.focus = 'detection-' + item.id;
        button.setAttribute('aria-pressed', String(selected?.id === item.id));
        button.setAttribute('aria-label', `Inspect ${item.category} ${item.number}`);
        button.append(el('span', '', `${item.category} ${item.number}`), el('small', '', (item.score * 100).toFixed(1) + '%'));
        button.onclick = () => act({action: 'select', detection: item.id});
        list.append(button);
      }
      inspector.append(list);
    }
    viewer.append(inspector);
    if (capture) viewer.append(changeList(capture.changes));
    // Daily captures with the changes-only filter.
    const gallery = el('aside', 'jarvis-onboarding__gallery');
    gallery.setAttribute('aria-label', 'Daily training captures');
    gallery.append(el('h4', '', 'Daily captures'));
    const filter = el('label', 'check-filter');
    const box2 = el('input');
    box2.type = 'checkbox';
    box2.checked = state.filter;
    box2.dataset.focus = 'filter';
    box2.onchange = () => act({action: 'filter', enabled: box2.checked});
    filter.append(box2, document.createTextNode('Captures with changes only'));
    gallery.append(filter, el('p', 'panel-note', `${state.shown} of ${state.total} captures on this day shown`));
    const list = el('div', 'capture-list');
    for (const card of state.captures) {
      const button = el('button', 'capture-card');
      button.type = 'button';
      button.dataset.focus = 'capture-' + card.id;
      button.setAttribute('aria-pressed', String(capture?.id === card.id));
      button.setAttribute('aria-label', `Open training capture ${card.time}, ${card.summary}`);
      const thumb = el('img');
      thumb.src = imageUrl(card.id, 'photo');
      thumb.alt = '';
      thumb.loading = 'lazy';
      const info = el('span', 'capture-info');
      info.append(el('strong', '', card.time), el('small', '', 'Training ' + card.id));
      button.append(thumb, info, el('span', 'capture-summary' + (card.has_changes ? ' has-changes' : ''), card.summary));
      button.onclick = () => act({action: 'open', capture: card.id});
      list.append(button);
    }
    if (!state.captures.length) list.append(el('p', 'gallery-empty', 'No captures with recorded changes on this day.'));
    gallery.append(list);
    box.append(viewer, gallery);
  }

  // ------------------------------------------------------------------ routing
  function chooseMission() {
    const wanted = decodeURIComponent(location.hash.slice(1));
    if (data.missions.some(m => m.id === wanted)) return wanted;
    return (data.missions.find(m => m.status === 'current') || data.missions[data.missions.length - 1]).id;
  }
  window.addEventListener('hashchange', () => {
    if (!data) return;
    shownMission = chooseMission();
    renderNav();
    renderLesson(true);
  });
  $('dev-reset').onclick = async () => {
    try { await post('/api/onboarding/reset'); location.hash = ''; location.reload(); }
    catch (error) { $('unlock-text').textContent = error.message; }
  };
  refresh().then(() => {
    shownMission = chooseMission();
    renderNav();
    renderLesson(false);
  }).catch(error => {
    $('lesson').replaceChildren(el('p', 'jarvis-onboarding__feedback', error.message));
  });
})();
