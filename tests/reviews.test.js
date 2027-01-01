'use strict';
const test = require('node:test');
const assert = require('node:assert');
const R = require('../site/reviews.js');

const episodes = [
  {id:0, outcome:'success'},
  {id:1, outcome:'success', sequenceOutcome:'failure'},
  {id:2, outcome:'unclear'},
  {id:3},
  {id:4, outcome:'unclear'},
];
const known = new Set(episodes.map(ep => ep.id));
const at = day => new Date(Date.UTC(2026, 0, day));
const ids = list => list.map(item => item.id);

test('the queue starts with unclear outcomes, then disagreements, then added episodes', () => {
  assert.deepEqual(ids(R.queue(episodes, R.empty())), [2, 4, 1]);
  assert.deepEqual(ids(R.queue(episodes, R.add(R.empty(), [3, 2]))), [2, 4, 1, 3]);
});
test('removing keeps a suggested episode out until it is added again', () => {
  const log = R.remove(R.empty(), 2);
  assert.deepEqual(ids(R.queue(episodes, log)), [4, 1]);
  assert.deepEqual(ids(R.queue(episodes, R.add(log, [2]))), [2, 4, 1]);
});
test('a rejection needs a reason, and "something else" needs a note', () => {
  assert.throws(() => R.decide(R.empty(), 1, 'rejected'), /reason/);
  assert.throws(() => R.decide(R.empty(), 1, 'rejected', {reason:'toString'}), /reason/);
  assert.throws(() => R.decide(R.empty(), 1, 'rejected', {reason:'other', note:'  '}), /note/);
  assert.equal(R.decide(R.empty(), 1, 'rejected', {reason:'other', note:' dropped '}).decisions[1].note, 'dropped');
});
test('changes return a new log, so the old one can be restored', () => {
  const before = R.empty();
  R.decide(before, 1, 'approved');
  R.add(before, [3]);
  R.remove(before, 2);
  assert.deepEqual(before, R.empty());
});
test('next moves forward, wraps round, and leaves out decided and skipped episodes', () => {
  let log = R.empty();
  assert.equal(R.next(episodes, log, null), 2);
  assert.equal(R.next(episodes, log, 2), 4);
  assert.equal(R.next(episodes, log, 1), 2);
  assert.equal(R.next(episodes, log, 1, new Set([2])), 4);
  log = R.decide(R.decide(log, 2, 'approved'), 4, 'approved');
  assert.equal(R.next(episodes, log, 1), null);
  assert.deepEqual(ids(R.waiting(episodes, log)), [1]);
});
test('saved data survives a round trip and bad entries are dropped', () => {
  const log = R.decide(R.add(R.remove(R.empty(), 4), [3]), 1, 'rejected', {reason:'task', note:'missed'}, at(2));
  assert.deepEqual(R.parse(JSON.parse(JSON.stringify(log)), known), log);
  const bad = {added:[3, 99, '3', 3], removed:'x', decisions:{99:{status:'approved', at:at(1)}, 0:{status:'maybe', at:'2026-01-01'},
    1:{status:'rejected', at:'2026-01-01'}, 2:{status:'approved', at:'never'}, 3:{status:'rejected', reason:['other'], at:at(1)}, 4:{status:'approved'}}};
  assert.deepEqual(R.parse(bad, known), {added:[3], removed:[], decisions:{}});
  assert.deepEqual(R.parse(null, known), R.empty());
});
test('restoring a backup keeps the newer decision and local queue choices', () => {
  const mine = R.decide(R.decide(R.remove(R.empty(), 2), 0, 'approved', {}, at(5)), 1, 'approved', {}, at(1));
  let backup = R.decide(R.empty(), 0, 'rejected', {reason:'task'}, at(3));
  backup = R.add(R.decide(R.decide(backup, 1, 'rejected', {reason:'task'}, at(4)), 4, 'approved', {}, at(1)), [2, 3]);
  const {log, restored, kept} = R.merge(mine, backup);
  assert.deepEqual([restored, kept], [2, 1]);
  assert.deepEqual(Object.values(log.decisions).map(d => d.status), ['approved', 'rejected', 'approved']);
  assert.deepEqual([log.added, log.removed], [[3], [2]]);
  assert.deepEqual(R.merge(log, backup).restored, 0);
});
test('undo reverses one change and keeps what another tab saved since', () => {
  const before = R.decide(R.empty(), 3, 'approved', {}, at(1)), after = R.decide(before, 0, 'approved', {}, at(2));
  const later = R.decide(after, 1, 'approved', {}, at(3));
  assert.deepEqual(Object.keys(R.revert(later, before, after).decisions), ['1', '3']);
  const changed = R.decide(after, 0, 'rejected', {reason:'task'}, at(4));
  assert.deepEqual(R.revert(changed, before, after), changed);
  const sent = R.add(R.remove(R.empty(), 2), [2, 3]);
  const undone = R.revert(R.decide(sent, 3, 'approved', {}, at(5)), R.remove(R.empty(), 2), sent);
  assert.deepEqual([undone.added, undone.removed, Object.keys(undone.decisions)], [[], [2], ['3']]);
});
test('the review list includes episodes decided without being queued', () => {
  const log = R.decide(R.decide(R.empty(), 3, 'approved'), 2, 'approved');
  assert.deepEqual(R.list(episodes, log), [...ids(R.queue(episodes, log)), 3]);
});
test('a decision dated in the future loses to one made today', () => {
  const raw = {decisions:{0:{status:'rejected', reason:'task', at:'2999-01-01T00:00:00.000Z'}}};
  const mine = R.decide(R.empty(), 0, 'approved');
  assert.equal(R.merge(mine, R.parse(raw, known)).log.decisions[0].status, 'approved');
  assert.equal(R.parse(raw, known).decisions[0].status, 'rejected');
});
test('a restore says which score corrections were left out and why', () => {
  const none = {log:R.empty(), restored:0, kept:0, queued:0};
  const good = {outcome:'success', visibility:80, use:70, quality:90, note:'seen', score:100, label:'Excellent'};
  const assessed = episodes.filter(ep => ep.outcome).map(ep => ep.id), missing = [...known].find(id => !assessed.includes(id));
  assert.ok(assessed.length >= 2 && missing !== undefined);
  const [first, second] = assessed, raw = {[first]:good, [second]:good, [missing]:good, 99:good, __proto__:good};

  const same = R.corrections(raw, episodes, {[second]:{...good, use:10}}, true);
  assert.deepEqual(same, {usable:{[first]:{outcome:'success', note:'seen', visibility:80, use:70, quality:90}}, kept:1, version:0, unassessed:1, invalid:1});
  const message = R.restoreMessage(none, same);
  for (const part of ['1 score correction.', 'Kept 1 score correction already here', 'no assessment here', 'could not be read', 'can change what is exported']) assert.ok(message.includes(part), part);

  const other = R.corrections({[first]:good, [second]:good}, episodes, {}, false);
  assert.deepEqual([Object.keys(other.usable).length, other.version], [0, 2]);
  assert.match(R.restoreMessage(none, other), /Not restored: 2 score corrections made for a different scorer version\./);
  assert.equal(R.corrections({[first]:good}, episodes, {[first]:good}, true).kept, 0);
});
test('a restore that only changes the queue says so', () => {
  const merged = R.merge(R.empty(), R.add(R.remove(R.empty(), 2), [3]));
  assert.equal(merged.queued, 2);
  assert.match(R.restoreMessage(merged, R.corrections(null, episodes, {}, true)), /Updated the queue for 2 episodes\./);
});
