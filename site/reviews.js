'use strict';

// A person's approve and reject decisions, and the queue of episodes waiting for one.
// Kept apart from scores. No page access, so Node can test it.
const Reviews = (() => {
  const passesDisagree = (typeof module !== 'undefined' ? require('./filters.js') : EpisodeFilters).passesDisagree;
  const REASONS = {
    task:'The task was not completed',
    hidden:'The object or gripper is hard to see',
    instruction:'The instruction does not match the recording',
    motion:'Hesitant, repeated or unnecessary movement',
    recording:'The recording is damaged or incomplete',
    other:'Something else',
  };
  const WHY = {
    unclear:'The scorer could not tell whether the task succeeded.',
    disagree:'The scorer’s two checks disagreed about success.',
    added:'You sent this episode to review.',
  };
  const NOTE_LIMIT = 300;

  const empty = () => ({added:[], removed:[], decisions:{}});
  // Based on the automatic assessment, so correcting a score does not drop the episode from the queue.
  const suggestion = ep => ep.outcome === 'unclear' ? 'unclear' : passesDisagree(ep) ? 'disagree' : null;

  // Every episode that belongs in the queue, decided or not: unclear outcomes, disagreements, then added ones.
  function queue(episodes, log) {
    const added = new Set(log.added), removed = new Set(log.removed), groups = {unclear:[], disagree:[], added:[]};
    for (const ep of episodes) {
      if (removed.has(ep.id)) continue;
      const why = suggestion(ep) || (added.has(ep.id) ? 'added' : null);
      if (why) groups[why].push({id:ep.id, why});
    }
    return [...groups.unclear, ...groups.disagree, ...groups.added];
  }
  const waiting = (episodes, log) => queue(episodes, log).filter(item => !log.decisions[item.id]);
  const statusOf = (log, id, queued) => log.decisions[id]?.status || (queued.has(id) ? 'waiting' : 'none');

  // The next episode after this one that still needs a decision, wrapping round and leaving out skipped ones.
  function next(episodes, log, after, skipped = new Set()) {
    const items = queue(episodes, log), at = items.findIndex(item => item.id === after);
    const order = [...items.slice(at + 1), ...items.slice(0, at + 1)];
    return order.find(item => item.id !== after && !log.decisions[item.id] && !skipped.has(item.id))?.id ?? null;
  }

  const copy = log => ({added:[...log.added], removed:[...log.removed], decisions:{...log.decisions}});
  function decide(log, id, status, {reason = '', note = ''} = {}, now = new Date()) {
    const result = copy(log), decision = {status, at:now.toISOString()};
    if (status === 'rejected') {
      if (!Object.hasOwn(REASONS, reason)) throw new Error('Choose a reason for rejecting this episode.');
      if (reason === 'other' && !note.trim()) throw new Error('Describe the problem in the note.');
      decision.reason = reason;
    }
    if (note.trim()) decision.note = note.trim().slice(0, NOTE_LIMIT);
    result.decisions[id] = decision;
    return result;
  }
  function clear(log, id) {
    const result = copy(log);
    delete result.decisions[id];
    return result;
  }
  function add(log, ids) {
    const result = copy(log);
    result.added = [...new Set([...log.added, ...ids])];
    result.removed = log.removed.filter(id => !ids.includes(id));
    return result;
  }
  function remove(log, id) {
    const result = copy(log);
    result.added = log.added.filter(item => item !== id);
    result.removed = [...new Set([...log.removed, id])];
    return result;
  }

  // Saved data and backup files can be edited by hand. Keep only what is well formed and in this dataset.
  function parse(raw, known) {
    const log = empty(), ids = list => Array.isArray(list) ? [...new Set(list.filter(id => known.has(id)))] : [];
    if (!raw || typeof raw !== 'object') return log;
    log.removed = ids(raw.removed);
    log.added = ids(raw.added).filter(id => !log.removed.includes(id));
    for (const [key, saved] of Object.entries(raw.decisions && typeof raw.decisions === 'object' ? raw.decisions : {})) {
      const id = Number(key);
      if (!known.has(id) || !saved || !['approved', 'rejected'].includes(saved.status)) continue;
      const at = new Date(typeof saved.at === 'string' ? saved.at : NaN);
      if (Number.isNaN(at.getTime())) continue;
      try { log.decisions[id] = decide(empty(), id, saved.status, {reason:saved.reason, note:typeof saved.note === 'string' ? saved.note : ''}, at).decisions[id]; }
      catch { /* A rejection without a valid reason is not a usable decision. */ }
    }
    return log;
  }
  // Add a backup to the current reviews. For an episode decided in both, the newer decision stays.
  function merge(log, backup) {
    let result = copy(log), restored = 0, kept = 0;
    for (const [id, decision] of Object.entries(backup.decisions)) {
      const mine = log.decisions[id];
      if (mine && mine.at >= decision.at) { if (mine.at > decision.at) kept++; continue; }
      result.decisions[id] = decision;
      restored++;
    }
    const mentioned = new Set([...log.added, ...log.removed]);
    result.added = [...log.added, ...backup.added.filter(id => !mentioned.has(id))];
    result.removed = [...log.removed, ...backup.removed.filter(id => !mentioned.has(id))];
    return {log:result, restored, kept};
  }
  return {REASONS, WHY, NOTE_LIMIT, empty, queue, waiting, statusOf, next, decide, clear, add, remove, parse, merge};
})();

if (typeof module !== 'undefined') module.exports = Reviews;
