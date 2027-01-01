'use strict';

// The Review page and the decision card beside an episode. The rules are in reviews.js.
const BACKUP_KIND = 'robosift-review-backup';
const decisionNames = {approved:'Approved', rejected:'Rejected', waiting:'Waiting', none:'No decision'};
const shortWhy = {unclear:'Outcome unclear', disagree:'Scorer checks disagree', added:'Added by you'};
let reviewLog = Reviews.empty(), reviewStatus = new Map(), skippedReviews = new Set(), reviewing = false, decisionFor = null;
// Reviews that browser storage refused, by dataset, so switching datasets or tabs does not drop them.
const unsavedReviews = new Map();
// A double click or double key press must not also decide the episode that opens next.
const SETTLE_MS = 500;
let decidedAt = -SETTLE_MS;
const settling = () => performance.now() - decidedAt < SETTLE_MS;

const reviewKey = () => 'robosift/reviews/v1/' + JSON.stringify([report.repo, report.revision]);
const knownIds = () => new Set(report.episodes.map(ep => ep.id));
function readReviews() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(reviewKey())); } catch { /* Start empty without usable storage. */ }
  const log = Reviews.parse(saved, knownIds()), unsaved = unsavedReviews.get(reviewKey());
  useReviews(unsaved ? Reviews.merge(unsaved, log).log : log);
}
function useReviews(log) {
  reviewLog = log;
  const queued = new Set(Reviews.queue(report.episodes, log).map(item => item.id));
  reviewStatus = new Map(report.episodes.map(ep => [ep.id, Reviews.statusOf(log, ep.id, queued)]));
  const left = Reviews.waiting(report.episodes, log).length;
  $('review-badge').textContent = left;
  $('review-badge').hidden = !left;
}
function saveReviews(log) {
  useReviews(log);
  try { localStorage.setItem(reviewKey(), JSON.stringify(log)); unsavedReviews.delete(reviewKey()); return true; }
  catch { unsavedReviews.set(reviewKey(), log); notify('Browser storage is unavailable. Download a backup to keep these reviews.'); return false; }
}
function refreshReviews() {
  if (view === 'explore') renderExplore();
  else if (view === 'review') renderReviewPage();
  else renderDecision();
}
function changeReviews(log, message) {
  const before = reviewLog;
  const saved = saveReviews(log);
  refreshReviews();
  if (saved && message) notify(message, {label:'Undo', run:() => {
    saveReviews(Reviews.revert(reviewLog, before, log));
    refreshReviews();
    focusHeading();
  }});
}
const focusHeading = () => $({explore:'results-count', review:'review-title', episode:'task-title'}[view]).focus({preventScroll:true});

function sendToReview(ids) {
  if (!ids.length) return;
  changeReviews(Reviews.add(reviewLog, ids), `${ids.length} ${ids.length === 1 ? 'episode' : 'episodes'} sent to review.`);
  focusHeading();
}
function decide(status, details) {
  if (settling()) return;
  const id = currentId, before = reviewLog;
  let log;
  try { log = Reviews.decide(reviewLog, id, status, details); }
  catch (error) { $('reject-error').textContent = error.message; return; }
  const saved = saveReviews(log);
  decidedAt = performance.now();
  skippedReviews.delete(id);
  closeReject();
  if (reviewing) advance(id);
  else { renderDecision(); if (status === 'rejected') $('decide-rejected').focus(); }
  if (saved) notify(`Episode ${epId(id)} ${decisionNames[status].toLowerCase()}.`, {label:'Undo', run:() => {
    decidedAt = -SETTLE_MS;
    saveReviews(Reviews.revert(reviewLog, before, log));
    if (view === 'episode') openEpisode(id); else refreshReviews();
    focusHeading();
  }});
}
function skipReview() {
  if (!reviewing || settling()) return;
  decidedAt = performance.now();
  skippedReviews.add(currentId);
  closeReject();
  advance(currentId);
}
function advance(from) {
  const id = Reviews.next(report.episodes, reviewLog, from, skippedReviews);
  if (id === null) { leaveEpisode(); return; }
  openEpisode(id);
  $('task-title').focus({preventScroll:true});
}
function startReview() {
  let id = Reviews.next(report.episodes, reviewLog, null, skippedReviews);
  if (id === null) { skippedReviews.clear(); id = Reviews.next(report.episodes, reviewLog, null); }
  if (id !== null) openEpisode(id, true);
}

function renderDecision() {
  const id = currentId, decision = reviewLog.decisions[id];
  if (decisionFor !== id) { decisionFor = id; closeReject(); }
  const item = Reviews.queue(report.episodes, reviewLog).find(entry => entry.id === id);
  $('decision-why').textContent = decision ? '' : item ? Reviews.WHY[item.why] : 'Decide whether this episode should be used for training.';
  $('decision-why').hidden = !!decision;
  $('decision-status').hidden = !decision;
  if (decision) {
    const text = el('p');
    text.append(el('strong', decisionNames[decision.status]), document.createTextNode(decision.reason ? '. ' + Reviews.REASONS[decision.reason] + '.' : '.'));
    $('decision-text').replaceChildren(text);
    if (decision.note) $('decision-text').append(el('p', decision.note, 'decision-note'));
  }
  for (const status of ['approved', 'rejected']) $('decide-' + status).setAttribute('aria-pressed', String(decision?.status === status));
  $('decide-skip').hidden = !reviewing;
}
function openReject() {
  const decision = reviewLog.decisions[currentId];
  $('reject-form').reset();
  $('reject-error').textContent = '';
  if (decision?.status === 'rejected') {
    $('reject-form').elements.reason.value = decision.reason;
    $('reject-note').value = decision.note || '';
  }
  $('reject-form').hidden = false;
  $('decide-rejected').setAttribute('aria-expanded', 'true');
  ($('reject-form').querySelector('input:checked') || $('reject-form').querySelector('input')).focus();
}
function closeReject() {
  $('reject-form').hidden = true;
  $('decide-rejected').setAttribute('aria-expanded', 'false');
}

function reviewRow(ep, cells) {
  const row = el('tr'), id = el('td'), rating = el('td');
  const link = episodeLink(ep, '#' + epId(ep.id), true);
  id.append(link);
  rating.append(pill(ep.label, true));
  row.append(id, el('td', ep.task || 'No task instruction', ep.task ? '' : 'missing'), rating, ...cells);
  return row;
}
function renderReviewPage() {
  const episodes = new Map(all().map(ep => [ep.id, ep]));
  const left = Reviews.waiting(report.episodes, reviewLog);
  const decided = Object.entries(reviewLog.decisions).map(([id, decision]) => ({id:Number(id), ...decision}))
    .sort((a, b) => b.at.localeCompare(a.at) || a.id - b.id);
  const approved = decided.filter(item => item.status === 'approved').length, rejected = decided.length - approved;
  const bar = $('review-bar');
  bar.replaceChildren();
  $('review-key').replaceChildren();
  for (const [name, count, cls] of [['approved', approved, 'approved'], ['rejected', rejected, 'rejected'], ['waiting', left.length, 'waiting']]) {
    if (count) { const part = el('span', undefined, cls); part.style.flex = String(count); bar.append(part); }
    const label = el('span');
    label.append(el('i', undefined, 'key-dot ' + cls), document.createTextNode(`${count} ${name}`));
    $('review-key').append(label);
  }
  $('review-start').hidden = !left.length;
  $('review-start').textContent = decided.length ? 'Continue reviewing' : 'Start reviewing';
  const skipped = left.filter(item => skippedReviews.has(item.id)).length;
  $('review-summary').textContent = left.length
    ? `${left.length} ${left.length === 1 ? 'episode is' : 'episodes are'} waiting for your decision${skipped ? ` (${skipped} skipped)` : ''}.`
    : decided.length ? 'Every episode in the queue has a decision.' : 'The queue is empty. Filter episodes in Explore, then send them to review.';
  $('waiting-count').textContent = left.length;
  $('waiting-wrap').hidden = !left.length;
  $('waiting-rows').replaceChildren(...left.map(item => {
    const cell = el('td'), button = el('button', 'Remove', 'row-action');
    button.type = 'button';
    button.setAttribute('aria-label', 'Remove episode ' + epId(item.id) + ' from the queue');
    button.onclick = () => { changeReviews(Reviews.remove(reviewLog, item.id), `Episode ${epId(item.id)} removed from the queue.`); $('review-title').focus({preventScroll:true}); };
    cell.append(button);
    return reviewRow(episodes.get(item.id), [el('td', shortWhy[item.why]), cell]);
  }));
  $('decided-section').hidden = !decided.length;
  $('decided-count').textContent = decided.length;
  $('decided-rows').replaceChildren(...decided.map(item => {
    const status = el('td');
    status.append(el('span', decisionNames[item.status], 'tag decided ' + item.status));
    return reviewRow(episodes.get(item.id), [status, el('td', [item.reason ? Reviews.REASONS[item.reason] : '', item.note].filter(Boolean).join(': ') || '—')]);
  }));
  $('backup-download').disabled = !decided.length && !reviewLog.added.length && !reviewLog.removed.length && !Object.keys(overrides).length;
}
function showReviewPage() {
  const returning = view === 'episode' ? currentId : null;
  setView('review');
  renderReviewPage();
  window.scrollTo({top:0, behavior:'instant'});
  if (returning === null) return;
  const start = $('review-start');
  (start.hidden ? $('review-title') : start).focus({preventScroll:true});
}

function downloadBackup() {
  const backup = {kind:BACKUP_KIND, version:1, dataset:report.repo, revision:report.revision, scorer_version:report.version,
    saved_at:new Date().toISOString(), reviews:reviewLog, corrections:overrides};
  const url = URL.createObjectURL(new Blob([JSON.stringify(backup, null, 2)], {type:'application/json'})), link = el('a');
  link.href = url;
  link.download = report.repo.split(/[/:]/).pop() + '-reviews.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
function validCorrections(raw) {
  const result = {}, known = knownIds();
  for (const [key, saved] of Object.entries(raw && typeof raw === 'object' ? raw : {})) {
    const id = Number(key);
    if (!known.has(id) || !byId(id).outcome || !saved || !['success', 'failure', 'unclear'].includes(saved.outcome)) continue;
    if (!fields.every(([name]) => Number.isInteger(saved[name]) && saved[name] >= 0 && saved[name] <= 100)) continue;
    const correction = {outcome:saved.outcome, note:typeof saved.note === 'string' ? saved.note.slice(0, 300) : ''};
    for (const [name] of fields) correction[name] = saved[name];
    result[id] = Object.assign(correction, labelScore(correction));
  }
  return result;
}
async function restoreBackup(file) {
  const dataset = report;
  let backup;
  try { backup = file.size <= 5e6 ? JSON.parse(await file.text()) : null; } catch { backup = null; }
  if (report !== dataset) return;
  if (backup?.kind !== BACKUP_KIND || backup.version !== 1) { notify('That file is not a RoboSift review backup.'); return; }
  if (backup.dataset !== report.repo || backup.revision !== report.revision) {
    notify('That backup is for a different dataset or a different version of this one. Nothing was changed.');
    return;
  }
  const {log, restored, kept} = Reviews.merge(reviewLog, Reviews.parse(backup.reviews, knownIds()));
  // Corrections carry a score, so they only fit the scorer version they were made for.
  const incoming = backup.scorer_version === report.version ? validCorrections(backup.corrections) : {};
  const fresh = Object.keys(incoming).filter(id => !overrides[id]);
  for (const id of fresh) overrides[id] = incoming[id];
  const stored = saveReviews(log) && (!fresh.length || storeEdits());
  renderReport();
  renderDecision();
  const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
  if (stored) notify(`Restored ${plural(restored, 'decision')} and ${plural(fresh.length, 'score correction')}.`
    + (kept ? ` Kept ${plural(kept, 'newer decision')} already here.` : '') + (fresh.length ? ' Score corrections change what is exported.' : ''));
}

function reviewKeys(event) {
  if (view !== 'episode' || document.querySelector('dialog[open]') || event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
  if (event.key === 'Escape' && !$('reject-form').hidden) { closeReject(); $('decide-rejected').focus(); return; }
  if (!$('reject-form').hidden || event.target.closest('input:not(#scrubber), select, textarea')) return;
  const key = event.key.toLowerCase();
  if (key === 'a') decide('approved');
  else if (key === 'r') openReject();
  else if (key === 's' && reviewing) skipReview();
  else return;
  event.preventDefault();
}
function bindReviews() {
  for (const [value, name] of Object.entries(Reviews.REASONS)) {
    const label = el('label', undefined, 'reason'), input = el('input');
    input.type = 'radio'; input.name = 'reason'; input.value = value;
    label.append(input, el('span', name));
    $('reject-reasons').append(label);
  }
  $('reject-note').maxLength = Reviews.NOTE_LIMIT;
  $('decide-approved').onclick = () => decide('approved');
  $('decide-rejected').onclick = () => $('reject-form').hidden ? openReject() : closeReject();
  $('decide-skip').onclick = skipReview;
  $('reject-cancel').onclick = () => { closeReject(); $('decide-rejected').focus(); };
  $('reject-form').onsubmit = event => {
    event.preventDefault();
    decide('rejected', {reason:$('reject-form').elements.reason.value, note:$('reject-note').value});
  };
  $('decision-clear').onclick = () => {
    changeReviews(Reviews.clear(reviewLog, currentId), `Decision cleared for episode ${epId(currentId)}.`);
    $('decide-approved').focus();
  };
  $('send-review').onclick = () => sendToReview(sendable());
  $('review-start').onclick = startReview;
  $('backup-download').onclick = downloadBackup;
  $('backup-restore').onclick = () => $('backup-file').click();
  $('backup-file').onchange = async event => {
    const file = event.target.files[0];
    if (file) await restoreBackup(file);
    event.target.value = '';
  };
  $('nav-review').onclick = event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (view === 'review') return;
    openPage('review');
  };
  document.addEventListener('keydown', reviewKeys);
  // Another tab changed the same dataset's reviews.
  window.addEventListener('storage', event => { if (event.key === reviewKey()) { readReviews(); refreshReviews(); } });
}
