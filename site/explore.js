'use strict';

// Explore page and the links between it and a single episode. Uses the helpers in app.js at call time.
const PAGE_SIZE = 24;
const optionNames = {
  rating:{Excellent:'Excellent', Good:'Good', Bad:'Bad', Review:'Review', Unscored:'Unscored'},
  outcome:{success:'Success', failure:'Failure', unclear:'Unclear', none:'Not assessed'},
  check:{corrected:'Corrected by a person', automatic:'Automatic only'},
  decision:{approved:'Approved', rejected:'Rejected', waiting:'Waiting for review', none:'No decision'},
};
const rangeNames = {score:'Score', visibility:'Visibility', duration:'Seconds'};
let filters = EpisodeFilters.defaults(), page = 0, view = 'explore', exploreScroll = 0, browseIds = [];
// Datasets opened in this tab, so Back and Forward can switch between them without importing again.
const openReports = new Map();
const REPORT_ID = /^[a-f0-9]{16}$/;

const ordered = () => EpisodeFilters.apply(all(), filters);
const datasetKey = () => report === window.TAKECHECK_DEMO ? '' : report.browserImported ? 'local' : report.id;

function routeHash(episode = null, page = view, inReview = reviewing) {
  const params = EpisodeFilters.toParams(filters);
  if (datasetKey()) params.set('report', datasetKey());
  if (episode !== null) params.set('episode', episode);
  if (page === 'collections') params.set('view', 'collections');
  else if (page === 'review' || (episode !== null && inReview)) params.set('view', 'review');
  return '#' + params;
}
function writeRoute(push = false, state = history.state) {
  const url = location.pathname + location.search + routeHash(view === 'episode' ? currentId : null);
  try { history[push ? 'pushState' : 'replaceState'](state, '', url); } catch { /* Links are optional when opened as a file. */ }
}
function setView(next) {
  view = next;
  $('explore-view').hidden = view !== 'explore';
  $('episode-view').hidden = view !== 'episode';
  $('review-view').hidden = view !== 'review';
  $('collections-view').hidden = view !== 'collections';
  if (view !== 'episode') { Player.pause(); reviewing = false; }
  for (const name of ['explore', 'review', 'collections']) {
    const link = $('nav-' + name);
    link.toggleAttribute('data-current', view === name);
    if (view === name) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
  }
}
function changeRoute() {
  // A dialog belongs to the page it was opened on. The ones that start jobs stay until the job ends.
  const keep = activeJob ? ['import', 'training-export', 'live-score'] : [];
  document.querySelectorAll('dialog[open]').forEach(dialog => { if (!keep.includes(dialog.id)) dialog.close(); });
  applyRoute();
}
function applyRoute() {
  const params = new URLSearchParams(location.hash.slice(1));
  const wanted = params.get('report') || '';
  if (wanted !== datasetKey()) {
    const known = openReports.get(wanted);
    if (known) { loadReport(known); syncExportButton(); }
    else if (REPORT_ID.test(wanted)) { location.reload(); return; }
    else {
      notify(wanted === 'local' ? 'That imported dataset is no longer open. Import it again.' : 'That report is unavailable.');
      showExplore();
      writeRoute();
      return;
    }
  }
  const next = EpisodeFilters.fromParams(params);
  if (String(EpisodeFilters.toParams(next)) !== String(EpisodeFilters.toParams(filters))) page = 0;
  filters = next;
  if (filters.collection && !openCollection()) {
    filters.collection = '';
    notify('That collection is not saved in this browser.');
  }
  const id = /^\d+$/.test(params.get('episode') || '') ? Number(params.get('episode')) : null;
  if (id !== null && byId(id)) {
    enterEpisode(id, params.get('view') === 'review');
  } else if (params.get('view') === 'review') showReviewPage();
  else if (params.get('view') === 'collections') showCollectionsPage();
  else showExplore();
}
function showExplore() {
  const returning = view === 'episode' ? currentId : null;
  setView('explore');
  renderExplore();
  window.scrollTo({top:exploreScroll, behavior:'instant'});
  if (returning === null) return;
  const link = document.querySelector(`.results a[data-episode="${returning}"]`);
  (link || $('results-count')).focus({preventScroll:true});
}
// Previous and next follow the list the episode was opened from: the review queue or the filtered results.
function enterEpisode(id, inReview) {
  if (view !== 'episode' || reviewing !== inReview || !browseIds.includes(id)) {
    browseIds = inReview ? Reviews.list(report.episodes, reviewLog) : ordered().map(ep => ep.id);
  }
  setView('episode');
  reviewing = inReview;
  $('back-name').textContent = reviewing ? 'Review' : 'Explore';
  showEpisode(id);
}
function openEpisode(id, inReview = reviewing) {
  const from = view;
  if (from === 'explore') exploreScroll = window.scrollY;
  enterEpisode(id, inReview);
  writeRoute(from !== 'episode', from !== 'episode' ? {from} : history.state);
  if (from !== 'episode') { window.scrollTo({top:0, behavior:'instant'}); $('task-title').focus({preventScroll:true}); }
}
function leaveEpisode() {
  const page = reviewing ? 'review' : 'explore';
  if (history.state?.from === page) { history.back(); return; }
  openPage(page);
}
function openPage(page) {
  if (page === 'review') showReviewPage();
  else if (page === 'collections') showCollectionsPage();
  else showExplore();
  writeRoute(true, null);
}

function changeFilters(patch) {
  Object.assign(filters, patch);
  page = 0;
  renderExplore();
  writeRoute();
}
function renderExplore() {
  $('shortlist-count').textContent = exportChoice(filters.collection).included.length;
  renderFacets();
  renderActive();
  renderResults();
}
function renderFacets() {
  const episodes = all();
  for (const key of Object.keys(optionNames)) {
    const totals = EpisodeFilters.counts(episodes, filters, key);
    for (const input of document.querySelectorAll(`input[data-facet="${key}"]`)) {
      input.checked = filters[key].includes(input.value);
      const count = totals[input.value];
      input.closest('label').querySelector('.facet-count').textContent = count;
      input.closest('label').classList.toggle('empty', !count && !input.checked);
    }
  }
  $('facet-disagree').checked = filters.disagree;
  $('disagree-count').textContent = EpisodeFilters.counts(episodes, filters, 'disagree');
  for (const key of EpisodeFilters.RANGES) ['min','max'].forEach((end, i) => {
    const input = $(key + '-' + end);
    if (document.activeElement !== input) input.value = filters[key][i] ?? '';
  });
  if (document.activeElement !== $('search')) $('search').value = filters.q;
  $('sort').value = filters.sort;
  for (const layout of ['grid', 'table']) $('layout-' + layout).setAttribute('aria-pressed', String(filters.layout === layout));
  const active = EpisodeFilters.activeCount(filters);
  $('filters-toggle').textContent = active ? `Filters (${active})` : 'Filters';
}
function renderActive() {
  const row = $('active-filters');
  row.replaceChildren();
  const token = (text, patch) => {
    const button = el('button', text, 'token');
    button.type = 'button';
    button.append(el('span', '×'));
    button.setAttribute('aria-label', 'Remove filter: ' + text);
    button.onclick = () => { changeFilters(patch); $('results-count').focus({preventScroll:true}); };
    row.append(button);
  };
  if (filters.collection) token('Collection: ' + openCollection().name, {collection:''});
  if (filters.q.trim()) token(`“${filters.q.trim()}”`, {q:''});
  for (const [key, names] of Object.entries(optionNames)) for (const value of filters[key]) {
    token((key === 'outcome' && value === 'none' ? 'Outcome: ' : '') + names[value], {[key]:filters[key].filter(v => v !== value)});
  }
  for (const key of EpisodeFilters.RANGES) {
    const [low, high] = filters[key];
    if (low === null && high === null) continue;
    const span = low === null ? `up to ${high}` : high === null ? `${low} or more` : `${low} to ${high}`;
    token(`${rangeNames[key]}: ${span}`, {[key]:[null,null]});
  }
  if (filters.disagree) token('Scorer passes disagree', {disagree:false});
  if (row.children.length) {
    const clear = el('button', 'Clear all', 'clear-all');
    clear.type = 'button';
    clear.onclick = () => { clearFilters(); $('results-count').focus({preventScroll:true}); };
    row.append(clear);
  }
  row.hidden = !row.children.length;
}
function clearFilters() {
  const {sort, layout} = filters;
  changeFilters({...EpisodeFilters.defaults(), sort, layout});
}

function episodeLink(ep, text, inReview = false) {
  const link = el('a', text, 'episode-link');
  link.href = routeHash(ep.id, 'episode', inReview);
  link.dataset.episode = ep.id;
  link.onclick = event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openEpisode(ep.id, inReview);
  };
  return link;
}
function movementThumb(trace) {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path');
  svg.setAttribute('viewBox', `0 0 ${trace.length * 4} 60`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  path.setAttribute('d', trace.map((v, i) => { const h = 3 + v * 54; return `M${i * 4} ${30 - h / 2}h2.4v${h}h-2.4z`; }).join(''));
  svg.append(path);
  return svg;
}
function thumbnail(ep) {
  const box = el('div', undefined, 'thumb');
  if (ep.poster) {
    const image = el('img');
    image.src = ep.poster; image.alt = ''; image.loading = 'lazy'; image.decoding = 'async';
    box.append(image);
    return box;
  }
  box.classList.add('no-image');
  const caption = el('span', 'No preview image', 'thumb-note');
  box.append(caption);
  const draw = trace => {
    if (!trace?.length || !box.isConnected) return;
    box.prepend(movementThumb(trace));
    caption.textContent = 'Arm movement · no preview image';
  };
  if (ep.motionTrace) queueMicrotask(() => draw(ep.motionTrace));
  else if (report.repo === 'lerobot/droid_100' && location.protocol !== 'file:') {
    window.enrichDroidEpisode(ep).then(media => draw(media.motionTrace)).catch(() => {});
  }
  return box;
}
function addPreview(card, box, ep) {
  // Only bundled clips preview on hover. Hosted recordings are large shared files.
  if (!ep.views[0]?.startsWith('reports/') || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  let clip = null;
  card.onpointerenter = event => {
    if (event.pointerType !== 'mouse' || clip) return;
    clip = el('video');
    clip.muted = true; clip.loop = true; clip.playsInline = true; clip.src = ep.views[0];
    clip.setAttribute('aria-hidden', 'true');
    clip.onplaying = event => event.target.classList.add('playing');
    box.append(clip);
    clip.play().catch(() => {});
  };
  card.onpointerleave = () => {
    if (!clip) return;
    clip.pause(); clip.removeAttribute('src'); clip.load(); clip.remove(); clip = null;
  };
}
function episodeCard(ep) {
  const card = el('li', undefined, 'episode-card'), box = thumbnail(ep);
  box.append(el('span', stamp(ep.duration), 'thumb-time'));
  const body = el('div', undefined, 'card-body'), title = el('h3'), foot = el('div', undefined, 'card-foot');
  title.append(episodeLink(ep, ep.task || 'No task instruction'));
  if (!ep.task) title.classList.add('missing');
  foot.append(pill(ep.label, true));
  if (ep.score !== null) foot.append(el('b', String(ep.score), 'card-score'));
  if (ep.corrected) foot.append(el('span', 'Corrected', 'tag'));
  else if (EpisodeFilters.passesDisagree(ep)) foot.append(el('span', 'Passes disagree', 'tag warn'));
  if (['approved', 'rejected'].includes(ep.decision)) foot.append(el('span', decisionNames[ep.decision], 'tag decided ' + ep.decision));
  foot.append(el('span', '#' + epId(ep.id), 'card-id'));
  body.append(title, foot);
  card.append(box, body, pickBox(ep));
  addPreview(card, box, ep);
  return card;
}
function episodeRow(ep) {
  const row = el('tr'), id = el('td'), rating = el('td');
  id.append(pickBox(ep), episodeLink(ep, '#' + epId(ep.id)));
  rating.append(pill(ep.label, true));
  row.append(id, el('td', ep.task || 'No task instruction', ep.task ? '' : 'missing'), el('td', stamp(ep.duration)), rating,
    el('td', ep.score ?? '—'), el('td', optionNames.outcome[ep.outcome || 'none']), el('td', ep.visibility ?? '—'), el('td', ep.decision === 'none' ? '—' : decisionNames[ep.decision]));
  row.onclick = event => { if (!event.target.closest('a, input')) openEpisode(ep.id); };
  return row;
}
function emptyState() {
  const box = $('results-empty'), item = openCollection();
  if (item && !item.episodes.length) {
    const browse = el('button', 'Show all episodes', 'secondary');
    browse.type = 'button';
    browse.onclick = clearFilters;
    box.replaceChildren(el('h3', 'This collection is empty'), el('p', 'Filter or tick episodes in Explore, then add them to it.'), browse);
    return;
  }
  box.replaceChildren(el('h3', 'No episodes match these filters'));
  if (filters.rating.join() === 'Bad' && !all().some(ep => ep.label === 'Bad')) {
    box.append(el('p', 'No episodes in this report currently have a Bad rating.'));
    if (report.repo === 'lerobot/droid_100') {
      box.append(el('p', 'For a failure example, compare episode 060 with a copy cut short before pickup.'));
      const example = el('button', 'Watch the interrupted test clip', 'secondary');
      example.type = 'button';
      example.onclick = () => $('compare-open').click();
      box.append(example);
    }
  } else box.append(el('p', 'Remove a filter or widen a range to see more.'));
  const clear = el('button', 'Clear all filters', 'secondary');
  clear.type = 'button';
  clear.onclick = clearFilters;
  box.append(clear);
}
function renderResults() {
  const list = ordered(), total = report.episodes.length;
  page = Math.max(0, Math.min(page, Math.ceil(list.length / PAGE_SIZE) - 1));
  const start = page * PAGE_SIZE, shown = list.slice(start, start + PAGE_SIZE);
  const table = filters.layout === 'table';
  $('results-count').textContent = list.length === total ? `${total} ${total === 1 ? 'episode' : 'episodes'}` : `${list.length} of ${total} episodes`;
  $('episode-grid').hidden = table || !list.length;
  $('table-wrap').hidden = !table || !list.length;
  $('results-empty').hidden = !!list.length;
  $('episode-grid').replaceChildren();
  $('rows').replaceChildren();
  if (!list.length) emptyState();
  else if (table) $('rows').append(...shown.map(episodeRow));
  else $('episode-grid').append(...shown.map(episodeCard));
  $('pager').hidden = list.length <= PAGE_SIZE;
  $('range-label').textContent = `Showing ${start + 1}–${start + shown.length} of ${list.length}`;
  $('page-prev').disabled = !page;
  $('page-next').disabled = start + PAGE_SIZE >= list.length;
  $('export-note').hidden = list.length === total;
  $('export-note').textContent = filters.collection ? 'Exports take this whole collection, without the episodes you rejected.'
    : 'Exports take every Good, Excellent or approved episode, not only the ones shown here. Add results to a collection to export just those.';
  renderActions();
}
// Ticked episodes, or all results, that are neither decided nor already in the queue.
const sendable = () => targets().filter(ep => ep.decision === 'none').map(ep => ep.id);
function turnPage(step) {
  page += step;
  renderResults();
  $('results-count').scrollIntoView({block:'start', behavior:'instant'});
  $('results-count').focus({preventScroll:true});
}

function buildFacets() {
  for (const [key, names] of Object.entries(optionNames)) {
    const list = $('facet-' + key);
    for (const [value, name] of Object.entries(names)) {
      const label = el('label', undefined, 'facet-option'), input = el('input');
      input.type = 'checkbox'; input.value = value; input.dataset.facet = key;
      input.onchange = () => changeFilters({[key]:Object.keys(names).filter(v => v === value ? input.checked : filters[key].includes(v))});
      label.append(input, el('span', name), el('span', '', 'facet-count'));
      list.append(label);
    }
  }
}
function bindExplore() {
  buildFacets();
  $('facet-disagree').onchange = event => changeFilters({disagree:event.target.checked});
  for (const key of EpisodeFilters.RANGES) for (const end of ['min', 'max']) $(key + '-' + end).oninput = () => {
    changeFilters({[key]:['min', 'max'].map(side => {
      const input = $(key + '-' + side), value = input.valueAsNumber;
      return Number.isFinite(value) && value >= 0 ? value : null;
    })});
  };
  $('search').oninput = event => changeFilters({q:event.target.value});
  $('sort').onchange = event => changeFilters({sort:event.target.value});
  for (const layout of ['grid', 'table']) $('layout-' + layout).onclick = () => changeFilters({layout});
  $('filters-toggle').onclick = () => {
    const open = $('explore-view').classList.toggle('filters-open');
    $('filters-toggle').setAttribute('aria-expanded', String(open));
  };
  $('page-prev').onclick = () => turnPage(-1);
  $('page-next').onclick = () => turnPage(1);
  $('nav-explore').onclick = event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (view === 'episode' && !reviewing) leaveEpisode();
    else if (view !== 'explore') openPage('explore');
  };
  $('back').onclick = leaveEpisode;
  window.addEventListener('popstate', changeRoute);
}
