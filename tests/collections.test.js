'use strict';
const test = require('node:test');
const assert = require('node:assert');
const C = require('../site/collections.js');

const A = 'aaaaaaaaaaaa', B = 'bbbbbbbbbbbb';
const at = day => new Date(Date.UTC(2026, 0, day));
const known = new Set([0, 1, 2, 3, 4, 5]);
const base = () => C.create([], A, 'Good placements', [3, 1, 3], at(1));

test('a new collection has a clean name and distinct episodes in order', () => {
  assert.deepEqual(C.create([], A, '  Good\n placements ', [3, 1, 3], at(1)), [{id:A, name:'Good placements', episodes:[1, 3], at:at(1).toISOString()}]);
  assert.throws(() => C.create([], A, ' \n'), /Enter a name/);
  assert.throws(() => C.create(base(), B, 'good PLACEMENTS'), /already has that name/);
  assert.equal([...C.create([], A, '🤖'.repeat(80))[0].name].length, 60);
});
test('renaming, adding and removing change one collection and leave the original list alone', () => {
  const list = C.create(base(), B, 'Other', [5]), before = JSON.stringify(list);
  assert.equal(C.rename(list, A, 'GOOD placements')[0].name, 'GOOD placements');
  assert.throws(() => C.rename(list, A, 'other'), /already has that name/);
  assert.deepEqual(C.add(list, A, [2, 3])[0].episodes, [1, 2, 3]);
  assert.deepEqual(C.take(list, A, [1, 4])[0].episodes, [3]);
  assert.equal(C.add(list, A, [1]), list);
  assert.equal(JSON.stringify(list), before);
});
test('undoing a delete keeps collections made since', () => {
  const gone = base()[0], list = C.create([], B, 'Good placements', [5], at(2));
  assert.deepEqual(C.putBack(list, gone).map(item => [item.name, item.episodes]), [['Good placements', [5]], ['Good placements (2)', [1, 3]]]);
  assert.equal(C.putBack(base(), gone).length, 1);
});
test('saved data survives a round trip and bad entries are dropped', () => {
  assert.deepEqual(C.parse(JSON.parse(JSON.stringify(base())), known), base());
  const bad = [null, {id:'x', name:'a', episodes:[]}, {id:A, name:7, episodes:[]}, {id:A, name:'', episodes:[]}, {id:A, name:'a', episodes:'1'}, {id:B, name:'b', episodes:[1, '2', 99], at:'2999-01-01'}];
  assert.deepEqual(C.parse(bad, known), [{id:B, name:'b', episodes:[1], at:new Date(0).toISOString()}]);
  assert.deepEqual(C.parse({}, known), []);
});
test('restoring a backup keeps the version changed last', () => {
  const mine = C.add(base(), A, [5], at(5));
  const older = C.create(C.add(base(), A, [2], at(3)), B, 'Second', [4], at(3));
  assert.deepEqual([C.merge(mine, older).restored, C.merge(mine, older).kept], [1, 1]);
  assert.deepEqual(C.merge(mine, older).list.map(item => item.episodes), [[1, 3, 5], [4]]);
  assert.deepEqual(C.merge(base(), older).list[0].episodes, [1, 2, 3]);
  assert.deepEqual([C.merge(mine, mine).restored, C.merge(mine, mine).kept], [0, 0]);
});

const episodes = [
  {id:0, label:'Good', decision:'none'}, {id:1, label:'Excellent', decision:'rejected'}, {id:2, label:'Unscored', decision:'approved'},
  {id:3, label:'Bad', decision:'waiting'}, {id:4, label:'Unscored', decision:'none'}, {id:5, label:'Bad', decision:'rejected'},
];
const ids = list => list.map(ep => ep.id);
test('without a collection, exports take good and approved episodes but not rejected ones', () => {
  const chosen = C.select(episodes);
  assert.deepEqual([ids(chosen.included), ids(chosen.leftOut)], [[0, 2], [1]]);
  assert.equal(C.summary(chosen), '2 episodes will be exported: 1 you approved, 1 rated Good or Excellent that you have not decided on. 1 you rejected will be left out.');
});
test('a collection exports its own episodes except rejected ones, and says which are unchecked', () => {
  const chosen = C.select(episodes, {episodes:[2, 3, 4, 5]});
  assert.deepEqual([ids(chosen.included), ids(chosen.leftOut)], [[2, 3, 4], [5]]);
  assert.match(C.summary(chosen), /2 with neither your approval nor a Good or Excellent rating/);
  assert.match(C.summary(C.select(episodes, {episodes:[5]})), /You rejected every episode/);
  assert.match(C.summary(C.select(episodes, {episodes:[]})), /Nothing to export yet/);
});
test('undoing a creation keeps episodes another tab added since', () => {
  assert.deepEqual(C.unmake(base(), A, [1, 3]), []);
  assert.deepEqual(C.unmake(C.add(base(), A, [5]), A, [1, 3])[0].episodes, [5]);
  assert.deepEqual(C.unmake([], A, [1]), []);
});
test('names keep joined emoji and lose hidden control characters', () => {
  assert.equal(C.create([], A, 'a\u202eb\u0000c 👩\u200d🔬')[0].name, 'ab c 👩\u200d🔬');
});
