'use strict';
// Mission board. All board text is inserted with textContent, never as HTML.
const COLUMNS = [
  ['backlog', 'Backlog', 'No items in the backlog.'],
  ['ready', 'Ready', 'No items ready to start.'],
  ['active', 'In Progress', 'No work in progress.'],
  ['review', 'In Review', 'Nothing awaiting review.'],
  ['done', 'Done', 'No completed items yet.'],
];
const REFRESH_MS = 5 * 60 * 1000;
const $ = id => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function chip(text, kind) {
  return el('span', 'chip ' + kind, text);
}

function safeLink(url) {
  return typeof url === 'string' && url.startsWith('https://github.com/') ? url : null;
}

function ago(days) {
  if (days === null || days === undefined) return '';
  if (days === 0) return 'Updated today';
  if (days === 1) return 'Updated yesterday';
  return `Updated ${days} days ago`;
}

function titleNode(item) {
  const label = (item.number ? `#${item.number} ` : '') + item.title;
  const url = safeLink(item.url);
  if (!url) return el('span', 'objective-title', label);
  const link = el('a', 'objective-title', label);
  link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer';
  return link;
}

function meta(item, showStatus = true) {
  const row = el('div', 'objective-meta');
  if (item.priority) row.append(chip(item.priority, 'priority p' + item.priority.slice(1)));
  if (showStatus || item.bucket === 'blocked') row.append(chip(item.status, 'status ' + item.bucket));
  if (item.kind && item.kind !== 'Issue') row.append(chip(item.kind, 'kind'));
  (item.labels || []).slice(0, 4).forEach(label => row.append(chip(label, 'label')));
  const who = (item.assignees || []).join(', ');
  if (who) row.append(el('span', 'objective-who', '@' + who.replace(/, /g, ', @')));
  return row;
}

function renderTop(items) {
  const list = $('top-list');
  list.replaceChildren();
  if (!items.length) {
    list.append(el('li', 'empty', 'Nothing open. Enjoy it while it lasts.'));
    return;
  }
  items.slice(0, 3).forEach((item, index) => {
    const card = el('li', 'top-card ' + item.bucket);
    card.append(el('span', 'top-rank', String(index + 1).padStart(2, '0')));
    const body = el('div', 'top-body');
    body.append(titleNode(item), meta(item));
    if (item.note) body.append(el('p', 'jarvis-note', item.note));
    const age = ago(item.age_days);
    if (age) body.append(el('small', 'objective-age', age));
    card.append(body);
    list.append(card);
  });
}

function renderColumns(items, completed) {
  const host = $('board-columns');
  host.replaceChildren();
  COLUMNS.forEach(([key, label, empty]) => {
    const group = key === 'done' ? completed : items.filter(item => item.column === key);
    const column = el('section', 'board-column ' + key);
    column.setAttribute('aria-labelledby', 'board-column-' + key);
    const head = el('h3', null, label);
    head.id = 'board-column-' + key;
    head.append(el('span', 'column-count', group ? String(group.length) : '—'));
    column.append(head);
    if (!group?.length) {
      column.append(el('p', 'empty', group ? empty : 'Completed items are unavailable.'));
    }
    for (const item of group || []) {
      const card = el('article', 'objective-card');
      card.append(titleNode(item));
      const details = meta(item, false);
      if (details.childElementCount) card.append(details);
      if (item.note && item.note !== 'Already underway.') card.append(el('p', 'jarvis-note', item.note));
      column.append(card);
    }
    host.append(column);
  });
}

function setStatus(online, text) {
  $('board-dot').classList.toggle('online', online);
  $('board-badge').textContent = text;
}

function render(data) {
  const items = Array.isArray(data.objectives) ? data.objectives : [];
  const completed = Array.isArray(data.completed) ? data.completed : null;
  const counts = data.counts || {};
  $('board-remark').textContent = data.remark || '';
  $('count-open').textContent = items.length;
  $('count-active').textContent = items.filter(item => item.column === 'active').length;
  $('count-blocked').textContent = counts.blocked ?? 0;
  $('count-waiting').textContent = (counts.ready ?? 0) + (counts.backlog ?? 0);
  const project = safeLink(data.project_url);
  if (project) $('project-link').href = project;
  const fetched = data.fetched_at ? new Date(data.fetched_at) : null;
  $('board-sync').textContent = fetched && !isNaN(fetched) ? fetched.toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}) : 'Unknown';
  const notice = $('board-notice');
  if (data.stale) {
    notice.textContent = 'GitHub is unreachable right now. Showing the last saved copy of the board.';
    notice.hidden = false;
    setStatus(false, 'Saved copy');
  } else if (data.source === 'issues') {
    notice.textContent = 'Project board unavailable, so these are open repository issues without board columns. Sign in with project access to see the full board.';
    notice.hidden = false;
    setStatus(true, 'Issues only');
  } else {
    notice.hidden = true;
    setStatus(true, 'Live');
  }
  renderTop(items);
  renderColumns(items, completed);
}

async function load(refresh = false) {
  const button = $('board-refresh');
  button.disabled = true;
  try {
    const response = await fetch('/api/board' + (refresh ? '?refresh=1' : ''), {cache: 'no-store', signal: AbortSignal.timeout(40000)});
    const data = await response.json();
    if (!response.ok) {
      $('board-remark').textContent = data.error || 'I cannot reach the mission board right now.';
      const project = safeLink(data.project_url);
      if (project) $('project-link').href = project;
      setStatus(false, 'Unavailable');
      return;
    }
    render(data);
  } catch (error) {
    $('board-remark').textContent = 'The Jarvis server did not answer. Check that it is running.';
    setStatus(false, 'Offline');
  } finally {
    button.disabled = false;
  }
}

$('board-refresh').addEventListener('click', () => load(true));
load();
setInterval(load, REFRESH_MS);
