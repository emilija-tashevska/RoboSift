'use strict';
const test = require('node:test');
const assert = require('node:assert');
const F = require('../site/filters.js');

const episodes = [
  {id:0, task:'Put the marker in the pot', label:'Good', score:78, outcome:'success', visibility:17, duration:11},
  {id:1, task:'Move the cup', label:'Excellent', score:90, outcome:'success', sequenceOutcome:'failure', visibility:60, duration:5},
  {id:2, task:'Put bread in the toaster', label:'Review', score:null, outcome:'unclear', visibility:0, duration:24},
  {id:3, task:'', label:'Unscored', score:null, duration:9},
  {id:4, task:'Put the cup away', label:'Bad', score:20, outcome:'failure', visibility:40, duration:7, corrected:true, note:'Dropped it'},
];
const ids = patch => F.apply(episodes, {...F.defaults(), ...patch}).map(ep => ep.id);

test('sorts scored episodes first in both score directions', () => {
  assert.deepEqual(ids({}), [1, 0, 4, 2, 3]);
  assert.deepEqual(ids({sort:'worst'}), [4, 0, 1, 2, 3]);
  assert.deepEqual(ids({sort:'shortest'}), [1, 4, 3, 0, 2]);
});
test('options in one filter widen, separate filters narrow', () => {
  assert.deepEqual(ids({rating:['Good', 'Bad']}), [0, 4]);
  assert.deepEqual(ids({rating:['Good', 'Bad'], outcome:['failure']}), [4]);
  assert.deepEqual(ids({outcome:['none']}), [3]);
  assert.deepEqual(ids({check:['corrected']}), [4]);
});
test('ranges include their ends and leave out episodes without a value', () => {
  assert.deepEqual(ids({visibility:[null, 17]}), [0, 2]);
  assert.deepEqual(ids({score:[0, null]}), [1, 0, 4]);
  assert.deepEqual(ids({visibility:[30, 20]}), []);
});
test('search needs every word and reads notes and episode numbers', () => {
  assert.deepEqual(ids({q:'put cup'}), [4]);
  assert.deepEqual(ids({q:'dropped'}), [4]);
  assert.deepEqual(ids({q:'003'}), [3]);
});
test('a correction settles a disagreement between scorer passes', () => {
  assert.deepEqual(ids({disagree:true}), [1]);
  assert.equal(F.passesDisagree({...episodes[1], corrected:true}), false);
});
test('filters by the decision a person made', () => {
  const list = [{...episodes[0], decision:'approved'}, {...episodes[1], decision:'waiting'}, episodes[2]];
  const found = decision => F.apply(list, {...F.defaults(), decision}).map(ep => ep.id);
  assert.deepEqual(found(['approved']), [0]);
  assert.deepEqual(found(['waiting', 'none']), [1, 2]);
});
test('counts keep the other filters but ignore their own', () => {
  const state = {...F.defaults(), rating:['Good'], outcome:['success']};
  assert.deepEqual(F.counts(episodes, state, 'rating'), {Excellent:1, Good:1, Bad:0, Review:0, Unscored:0});
  assert.equal(F.counts(episodes, state, 'outcome').failure, 0);
});
test('links restore the same filters', () => {
  const state = {...F.defaults(), q:'the cup & pot', rating:['Good', 'Bad'], outcome:['none'], decision:['rejected'], score:[null, 50.5],
    duration:[3, null], disagree:true, sort:'longest', layout:'table'};
  assert.deepEqual(F.fromParams(new URLSearchParams(String(F.toParams(state)))), state);
  assert.equal(String(F.toParams(F.defaults())), '');
  assert.equal(F.activeCount(state), 7);
});
test('unknown values in a link are ignored', () => {
  const state = F.fromParams(new URLSearchParams('rating=Great,Good&score=x-5&sort=random&layout=__proto__&visibility=-'));
  assert.deepEqual(state, {...F.defaults(), rating:['Good']});
});
test('a collection narrows results and survives in links', () => {
  const id = 'aaaaaaaaaaaa', state = {...F.defaults(), collection:id};
  const list = [{id:0, label:'Good', collections:[id]}, {id:1, label:'Good', collections:[]}, {id:2, label:'Good'}];
  assert.deepEqual(F.apply(list, state).map(ep => ep.id), [0]);
  assert.equal(F.counts(list, state, 'rating').Good, 1);
  assert.equal(F.fromParams(F.toParams(state)).collection, id);
  assert.equal(F.fromParams(new URLSearchParams('collection=<b>')).collection, '');
});
