'use strict';
const test = require('node:test');
const assert = require('node:assert');
const T = require('../site/player.js');

test('playback stops before the next episode in a shared file', () => {
  assert.ok(T.lastFrame(10, 15) < 10 && T.lastFrame(10, 15) > 10 - 1 / 15);
  assert.equal(T.lastFrame(0, 15), 0);
});
test('stepping lands on frame boundaries and stays inside the episode', () => {
  assert.equal(T.step(1.01, 1, 10, 10), 1.1);
  assert.equal(T.step(0, -1, 10, 10), 0);
  assert.equal(T.step(9.94, 1, 10, 10), T.lastFrame(10, 10));
});
test('a camera that is ahead slows down, one behind speeds up, a far one jumps', () => {
  assert.deepEqual(T.follow(.01, 2), {jump:false, rate:2});
  assert.ok(T.follow(.1, 1).rate < 1);
  assert.ok(T.follow(-.1, 1).rate > 1);
  assert.equal(T.follow(-.6, 1).jump, true);
});
test('still time is a share of the recording and ignores missing values', () => {
  assert.deepEqual(T.still(1, 2, 10), {start:.1, end:.2});
  assert.deepEqual(T.still(undefined, 99, 10), {start:0, end:1});
  assert.deepEqual(T.still(1, 1, 0), {start:0, end:0});
});
test('times show tenths and roll over at a minute', () => {
  assert.equal(T.label(0), '0:00.0');
  assert.equal(T.label(5.3), '0:05.3');
  assert.equal(T.label(59.99), '0:59.9');
  assert.equal(T.label(61.25), '1:01.2');
});
