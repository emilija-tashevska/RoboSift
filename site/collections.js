'use strict';

// Named groups of episodes, and the choice of which episodes an export takes.
// No page access, so Node can test it.
const Collections = (() => {
  const NAME_LIMIT = 60, MOST = 100, ID = /^[a-f0-9]{12}$/;
  const cut = (text, length) => [...text].slice(0, length).join('').trim(); // By character, so an emoji is not split.
  const clean = ids => [...new Set(ids)].sort((a, b) => a - b);
  const same = (a, b) => a.length === b.length && a.every((id, i) => id === b[i]);
  const find = (list, id) => list.find(item => item.id === id);
  const change = (list, id, patch, now) => list.map(item => item.id === id ? {...item, ...patch, at:now.toISOString()} : item);

  function checkName(list, raw, self = null) {
    // Invisible formatting characters go, except the two joiners that some scripts and emoji need.
    let name = String(raw ?? '').replace(/(?![\u200c\u200d])\p{Cf}/gu, '').replace(/[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\s]+/gu, ' ').trim();
    name = cut(name, NAME_LIMIT);
    if (!name) throw new Error('Enter a name for the collection.');
    if (list.some(item => item.id !== self && item.name.toLowerCase() === name.toLowerCase())) throw new Error('Another collection already has that name.');
    return name;
  }
  function create(list, id, name, ids = [], now = new Date()) {
    if (list.length >= MOST) throw new Error(`Keep at most ${MOST} collections. Delete one first.`);
    return [...list, {id, name:checkName(list, name), episodes:clean(ids), at:now.toISOString()}];
  }
  const rename = (list, id, name, now = new Date()) => change(list, id, {name:checkName(list, name, id)}, now);
  const remove = (list, id) => list.filter(item => item.id !== id);
  function add(list, id, ids, now = new Date()) {
    const item = find(list, id), episodes = item && clean([...item.episodes, ...ids]);
    return !item || same(episodes, item.episodes) ? list : change(list, id, {episodes}, now);
  }
  function take(list, id, ids, now = new Date()) {
    const item = find(list, id), episodes = item && item.episodes.filter(ep => !ids.includes(ep));
    return !item || same(episodes, item.episodes) ? list : change(list, id, {episodes}, now);
  }
  // Undo a creation: take back its first episodes, and keep the collection if others were added since.
  function unmake(list, id, ids, now = new Date()) {
    const rest = take(list, id, ids, now);
    return find(rest, id)?.episodes.length ? rest : remove(list, id);
  }
  // Put back a deleted collection. Its name may have been used again since.
  function putBack(list, item) {
    if (find(list, item.id) || list.length >= MOST) return list;
    return [...list, {...item, name:freeName(list, item.name)}];
  }
  function freeName(list, name) {
    const taken = new Set(list.map(item => item.name.toLowerCase()));
    for (let n = 2, next = name; ; n++) {
      if (!taken.has(next.toLowerCase())) return next;
      next = cut(name, NAME_LIMIT - 6) + ` (${n})`;
    }
  }

  // Saved data and backup files can be edited by hand. Keep only what is well formed and in this dataset.
  function parse(raw, known, now = new Date()) {
    let list = [];
    for (const item of Array.isArray(raw) ? raw : []) {
      if (!item || typeof item.id !== 'string' || !ID.test(item.id) || find(list, item.id) || typeof item.name !== 'string' || !Array.isArray(item.episodes)) continue;
      let at = new Date(typeof item.at === 'string' ? item.at : 0);
      if (Number.isNaN(at.getTime()) || at - now > 864e5) at = new Date(0);
      try { list = create(list, item.id, item.name, item.episodes.filter(id => known.has(id)), at); }
      catch { /* An unnamed or repeated collection is not usable. */ }
    }
    return list;
  }
  // Add a backup to the current collections. For one in both, the version changed last stays.
  function merge(list, backup) {
    let result = list, restored = 0, kept = 0;
    for (const item of backup) {
      const mine = find(result, item.id);
      if (!mine) { const next = putBack(result, item); if (next !== result) restored++; result = next; continue; }
      if (mine.name === item.name && same(mine.episodes, item.episodes)) continue;
      if (mine.at >= item.at) { kept++; continue; }
      const others = remove(result, item.id);
      result = result.map(other => other.id === item.id ? {...item, name:freeName(others, item.name)} : other);
      restored++;
    }
    return {list:result, restored, kept};
  }

  // The episodes an export takes. A collection exports what is in it. Without one, Good, Excellent and approved
  // episodes are exported. Rejected episodes are always left out. export_selection in dataset_io.py does the same.
  const isGood = ep => ep.label === 'Good' || ep.label === 'Excellent';
  function select(episodes, collection = null) {
    const members = collection && new Set(collection.episodes);
    const picked = episodes.filter(ep => members ? members.has(ep.id) : isGood(ep) || ep.decision === 'approved');
    const included = picked.filter(ep => ep.decision !== 'rejected'), leftOut = picked.filter(ep => ep.decision === 'rejected');
    const approved = included.filter(ep => ep.decision === 'approved').length;
    const rated = included.filter(ep => ep.decision !== 'approved' && isGood(ep)).length;
    return {included, leftOut, approved, rated, neither:included.length - approved - rated};
  }
  function summary({included, leftOut, approved, rated, neither}) {
    const count = n => `${n} ${n === 1 ? 'episode' : 'episodes'}`, parts = [];
    if (!included.length) return leftOut.length ? 'Nothing to export. You rejected every episode here.' : 'Nothing to export yet.';
    if (approved) parts.push(`${approved} you approved`);
    if (rated) parts.push(`${rated} rated Good or Excellent that you have not decided on`);
    if (neither) parts.push(`${neither} with neither your approval nor a Good or Excellent rating`);
    return `${count(included.length)} will be exported: ${parts.join(', ')}.` + (leftOut.length ? ` ${leftOut.length} you rejected will be left out.` : '');
  }
  return {NAME_LIMIT, ID, find, create, rename, remove, add, take, unmake, putBack, parse, merge, select, summary};
})();

if (typeof module !== 'undefined') module.exports = Collections;
