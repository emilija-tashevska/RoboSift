'use strict';

// The Collections page, adding episodes to collections, and choosing what to export. The rules are in collections.js.
let collectionList = [], memberships = new Map(), picked = new Set();
// Collections that browser storage refused, by dataset, so switching datasets or tabs does not drop them.
const unsavedCollections = new Map();
const collectionsKey = () => 'robosift/collections/v1/' + JSON.stringify([report.repo, report.revision]);
const episodeCount = n => `${n} ${n === 1 ? 'episode' : 'episodes'}`;
const newCollectionId = () => [...crypto.getRandomValues(new Uint8Array(6))].map(byte => byte.toString(16).padStart(2, '0')).join('');
// The collection Explore is showing, if any.
const openCollection = () => Collections.find(collectionList, filters.collection);

function readCollections() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(collectionsKey())); } catch { /* Start empty without usable storage. */ }
  const list = Collections.parse(saved, knownIds()), unsaved = unsavedCollections.get(collectionsKey());
  useCollections(unsaved ? Collections.merge(unsaved, list).list : list);
}
function useCollections(list) {
  collectionList = list;
  memberships = new Map();
  for (const item of list) for (const id of item.episodes) memberships.set(id, [...(memberships.get(id) || []), item.id]);
}
function saveCollections(list) {
  useCollections(list);
  try { localStorage.setItem(collectionsKey(), JSON.stringify(list)); unsavedCollections.delete(collectionsKey()); return true; }
  catch { unsavedCollections.set(collectionsKey(), list); notify('Browser storage is unavailable. Download a backup to keep these collections.'); return false; }
}
function refreshCollections() {
  if (filters.collection && !openCollection()) {
    filters.collection = '';
    writeRoute();
  }
  if (view === 'explore') renderExplore();
  else if (view === 'collections') renderCollectionsPage();
  else if (view === 'episode') renderMembership();
  refreshExport();
}
// After an action on many episodes, the button under the pointer may mean something else. Ignore a double click.
let bulkAt = -SETTLE_MS;
function repeated() {
  const again = performance.now() - bulkAt < SETTLE_MS;
  if (!again) bulkAt = performance.now();
  return again;
}
// Undo applies its own reverse step to the current list, so later changes in this or another tab stay.
function changeCollections(list, message, undo) {
  const saved = saveCollections(list);
  refreshCollections();
  if (saved && message) notify(message, {label:'Undo', run:() => {
    bulkAt = -SETTLE_MS;
    saveCollections(undo(collectionList));
    refreshCollections();
    focusHeading();
  }});
}
function addToCollection(id, ids) {
  const item = Collections.find(collectionList, id), fresh = ids.filter(ep => !item.episodes.includes(ep));
  const list = Collections.add(collectionList, id, ids);
  picked.clear();
  if (!fresh.length) { refreshCollections(); notify(`Already in ${item.name}.`); return; }
  changeCollections(list, `${episodeCount(fresh.length)} added to ${item.name}.`, now => Collections.take(now, id, fresh));
}
function takeFromCollection(id, ids) {
  const item = Collections.find(collectionList, id), gone = ids.filter(ep => item.episodes.includes(ep));
  picked.clear();
  changeCollections(Collections.take(collectionList, id, gone), `${episodeCount(gone.length)} removed from ${item.name}.`, now => Collections.add(now, id, gone));
}
function createCollection(name, ids) {
  const id = newCollectionId(), list = Collections.create(collectionList, id, name, ids);
  picked.clear();
  changeCollections(list, ids.length ? `${Collections.find(list, id).name} created with ${episodeCount(ids.length)}.` : `${Collections.find(list, id).name} created.`,
    now => Collections.unmake(now, id, ids));
}

// One dialog creates, renames, and adds episodes to a new or existing collection.
let collectionTask = null;
function askCollection(task) {
  collectionTask = {dataset:report, ...task};
  const adding = task.kind === 'add', item = task.kind === 'rename' && Collections.find(collectionList, task.id);
  $('collection-heading').textContent = adding ? `Add ${episodeCount(task.ids.length)}` : item ? 'Rename collection' : 'New collection';
  $('collection-submit').textContent = adding ? 'Add to collection' : item ? 'Rename' : 'Create collection';
  const pick = $('collection-pick');
  // Adding from an open collection is for copying into another one.
  const others = adding && view === 'explore' ? collectionList.filter(entry => entry.id !== filters.collection) : collectionList;
  pick.replaceChildren(...others.map(entry => new Option(`${entry.name} (${entry.episodes.length})`, entry.id)), new Option('New collection…', ''));
  $('collection-pick-line').hidden = !adding || !others.length;
  if (!adding || !others.length) pick.value = '';
  $('collection-name').value = item ? item.name : '';
  $('collection-error').textContent = '';
  syncCollectionDialog();
  $('collection-dialog').showModal();
  if ($('collection-pick-line').hidden) { $('collection-name').focus(); $('collection-name').select(); } else pick.focus();
}
function syncCollectionDialog() {
  $('collection-name-line').hidden = !$('collection-pick-line').hidden && $('collection-pick').value !== '';
}
function submitCollection(event) {
  event.preventDefault();
  const {kind, id, ids, dataset} = collectionTask, target = $('collection-pick').value, name = $('collection-name').value;
  if (report !== dataset) { $('collection-dialog').close(); return; }
  try {
    const gone = kind === 'rename' ? id : kind === 'add' && target;
    if (gone && !Collections.find(collectionList, gone)) throw new Error('That collection was deleted. Choose another one.');
    if (kind === 'rename') {
      const before = Collections.find(collectionList, id).name;
      const list = Collections.rename(collectionList, id, name), after = Collections.find(list, id).name;
      changeCollections(list, 'Collection renamed.', now => {
        if (Collections.find(now, id)?.name !== after) return now;
        try { return Collections.rename(now, id, before); } catch { return now; }
      });
    } else if (kind === 'add' && target) addToCollection(target, ids);
    else createCollection(name, ids || []);
  } catch (error) { $('collection-error').textContent = error.message; return; }
  bulkAt = performance.now();
  $('collection-dialog').close();
  if (view !== 'episode') focusHeading();
}

// Episode page: which collections this episode is in.
function renderMembership() {
  const mine = memberships.get(currentId) || [], boxes = [...$('membership-list').querySelectorAll('input')];
  if (boxes.length === collectionList.length && collectionList.every((item, i) => boxes[i].value === item.id && boxes[i].nextSibling.textContent === item.name)) {
    boxes.forEach(box => { box.checked = mine.includes(box.value); });
    return;
  }
  $('membership-list').replaceChildren(...collectionList.map(item => {
    const label = el('label', undefined, 'reason'), input = el('input');
    input.type = 'checkbox'; input.value = item.id; input.checked = mine.includes(item.id);
    input.onchange = () => {
      const change = input.checked ? addToCollection : takeFromCollection;
      change(item.id, [currentId]);
      $('membership-list').querySelector(`input[value="${item.id}"]`)?.focus();
    };
    label.append(input, el('span', item.name));
    return label;
  }));
  $('membership-empty').hidden = !!collectionList.length;
}

function renderCollectionsPage() {
  const episodes = all();
  $('collections-summary').textContent = collectionList.length
    ? 'Open a collection to see its episodes, or export it as a dataset.'
    : 'Group episodes under a name, then export exactly that group.';
  $('collections-wrap').hidden = !collectionList.length;
  $('collections-empty').hidden = !!collectionList.length;
  const names = [...collectionList].sort((a, b) => a.name.localeCompare(b.name));
  $('collection-rows').replaceChildren(...names.map(item => {
    const row = el('tr'), name = el('td'), actions = el('td', undefined, 'row-actions'), chosen = Collections.select(episodes, item);
    const link = el('a', item.name);
    link.href = '#' + new URLSearchParams({...(datasetKey() && {report:datasetKey()}), collection:item.id});
    link.onclick = event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      filters = {...EpisodeFilters.defaults(), layout:filters.layout, collection:item.id};
      page = 0; exploreScroll = 0;
      openPage('explore');
      $('results-count').focus({preventScroll:true});
    };
    name.append(link);
    const action = (text, run, off = false) => {
      const button = el('button', text, 'row-action');
      button.type = 'button'; button.disabled = off;
      button.setAttribute('aria-label', `${text} ${item.name}`);
      button.onclick = run;
      actions.append(button);
    };
    action('Export', () => canExportTraining() ? showExport(item.id) : downloadList(item.id), !chosen.included.length);
    action('Rename', () => askCollection({kind:'rename', id:item.id}));
    action('Delete', () => {
      if (repeated()) return;
      changeCollections(Collections.remove(collectionList, item.id), `${item.name} deleted.`, now => Collections.putBack(now, item));
      focusHeading();
    });
    const number = (title, value) => { const cell = el('td', String(value)); cell.dataset.title = title; return cell; };
    row.append(name, number('Episodes', item.episodes.length), number('Approved', chosen.approved), number('Rejected', chosen.leftOut.length), actions);
    return row;
  }));
}
function showCollectionsPage() {
  setView('collections');
  renderCollectionsPage();
  window.scrollTo({top:0, behavior:'instant'});
}

// Choosing what to export: '' is Good, Excellent and approved episodes. Otherwise it is a collection's id.
let exportDataset = null;
const exportChoice = choice => Collections.select(all(), choice ? Collections.find(collectionList, choice) || {episodes:[]} : null);
function fillExportChoices(choice) {
  exportDataset = report;
  $('export-choice').replaceChildren(new Option('Good, Excellent and approved episodes', ''), ...collectionList.map(item => new Option('Collection: ' + item.name, item.id)));
  $('export-choice').value = Collections.find(collectionList, choice) ? choice : '';
  renderExportSummary();
}
// Reviews or collections changed, perhaps in another tab, while the export dialog is open.
function refreshExport() {
  if (!$('training-export').open || exporting) return;
  const choice = $('export-choice').value, sameDataset = report === exportDataset;
  fillExportChoices(choice);
  if (sameDataset && $('export-choice').value !== choice) $('export-status').textContent = `${$('export-status').textContent} That collection was deleted. Check the episodes before you export.`.trim();
}
function renderExportSummary() {
  const chosen = exportChoice($('export-choice').value);
  $('export-summary').textContent = Collections.summary(chosen);
  $('export-choice').disabled = exporting;
  $('start-export').disabled = exporting || !chosen.included.length;
}
function downloadList(choice) {
  const item = Collections.find(collectionList, choice), chosen = exportChoice(choice);
  const score = ep => ep.score ?? -1, decided = chosen.approved || chosen.leftOut.length;
  const row = ep => ({episode_index:ep.id, task:ep.task, score:ep.score, rating:ep.label, reviewer_corrected:ep.corrected,
    ...(['approved', 'rejected'].includes(ep.decision) && {decision:ep.decision}), ...(ep.decision === 'rejected' && {reason:reviewLog.decisions[ep.id].reason})});
  const episodes = [...chosen.included].sort((a, b) => score(b) - score(a) || a.id - b.id);
  const result = {dataset:report.repo, revision:report.revision, selection:item ? 'Collection' : decided ? 'Excellent, Good and approved' : 'Excellent and Good',
    ...(item && {collection:item.name}), episode_indices:episodes.map(ep => ep.id), episodes:episodes.map(row), ...(chosen.leftOut.length && {left_out:chosen.leftOut.map(row)})};
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type:'application/json'})), link = el('a');
  const part = item ? item.name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'collection' : 'shortlist';
  link.href = url;
  link.download = `${report.repo.split(/[/:]/).pop()}-${part}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
  notify(`Exported a list of ${episodeCount(episodes.length)}.`);
}

// Explore: actions on the ticked episodes, or on every result when none is ticked.
const targets = () => { const list = ordered(), some = list.filter(ep => picked.has(ep.id)); return some.length ? some : list; };
function pickBox(ep) {
  const input = el('input', undefined, 'pick');
  input.type = 'checkbox'; input.checked = picked.has(ep.id);
  input.setAttribute('aria-label', 'Select episode ' + epId(ep.id));
  input.onchange = () => { if (input.checked) picked.add(ep.id); else picked.delete(ep.id); renderActions(); };
  return input;
}
function renderActions() {
  const list = ordered(), shown = new Set(list.map(ep => ep.id)), item = openCollection();
  for (const id of picked) if (!shown.has(id)) picked.delete(id);
  const chosen = targets(), fresh = sendable().length;
  $('result-actions').hidden = !list.length;
  $('picked-note').textContent = picked.size ? `${picked.size} selected` : 'For all results:';
  $('pick-clear').hidden = !picked.size;
  $('add-collection').hidden = !chosen.length;
  $('add-collection').textContent = `Add ${chosen.length} to ${item ? 'another' : 'a'} collection`;
  $('send-review').hidden = !fresh;
  $('send-review').textContent = `Send ${fresh} to review`;
  $('take-collection').hidden = !item;
  $('take-collection').textContent = `Remove ${chosen.length} from this collection`;
}

function bindCollections() {
  $('collection-form').onsubmit = submitCollection;
  $('collection-pick').onchange = () => { $('collection-error').textContent = ''; syncCollectionDialog(); if (!$('collection-name-line').hidden) $('collection-name').focus(); };
  $('collection-new').onclick = () => askCollection({kind:'new'});
  $('membership-new').onclick = () => askCollection({kind:'new', ids:[currentId]});
  $('add-collection').onclick = () => askCollection({kind:'add', ids:targets().map(ep => ep.id)});
  $('take-collection').onclick = () => { if (repeated()) return; takeFromCollection(filters.collection, targets().map(ep => ep.id)); focusHeading(); };
  $('pick-clear').onclick = () => { picked.clear(); renderResults(); focusHeading(); };
  $('export-choice').onchange = renderExportSummary;
  $('export').onclick = () => downloadList(filters.collection);
  $('nav-collections').onclick = event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (view !== 'collections') openPage('collections');
  };
  window.addEventListener('storage', event => { if (event.key === collectionsKey()) { readCollections(); refreshCollections(); } });
}
