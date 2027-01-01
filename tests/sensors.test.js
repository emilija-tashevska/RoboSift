'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const S = require('../site/sensors.js');

const raw = (frames = 30) => ({fps:15, gripper:Array(frames).fill(50), joints:Array.from({length:7}, (_, j) => Array.from({length:frames}, (_, i) => i * j * 10))});

test('readings are converted to a share closed and degrees', () => {
  const data = S.parse(raw(), 2);
  assert.deepEqual([data.frames, data.gripper[0], data.joints[2][3]], [30, .5, 6]);
});
test('incomplete readings and readings of another length are refused', () => {
  const broken = [null, {}, {...raw(), fps:0}, {...raw(), gripper:[]}, {...raw(), joints:raw().joints.slice(1)}, {...raw(), gripper:Array(30).fill(null)}, {...raw(), joints:raw(29).joints}];
  for (const item of broken) assert.throws(() => S.parse(item, 2), /incomplete/);
  assert.throws(() => S.parse(raw(), 3), /different length/);
});
test('the reading shown belongs to the frame on screen', () => {
  const data = S.parse(raw(), 2);
  assert.deepEqual([0, 1 / 15, 1.5 / 15, 99].map(time => S.frameAt(data, time)), [0, 1, 1, 29]);
});
test('lines span the chart with each reading at the middle of its frame', () => {
  assert.equal(S.line([0, 1], 0, 1), 'M0 100L250 100L750 0L1000 0');
});
test('joints share one number of degrees and small movements stay small', () => {
  const ranges = S.jointRanges([[0, 40], [5, 6]]);
  assert.deepEqual(ranges, [[0, 40], [-14.5, 25.5]]);
  assert.deepEqual(S.jointRanges([[1, 1]]), [[-4, 6]]);
});
test('values are written in words and degrees', () => {
  assert.deepEqual([0, .004, .81, 1].map(S.gripperText), ['Open', 'Open', '81% closed', 'Closed']);
  assert.deepEqual([-12.34, 0, -.01].map(S.jointText), ['−12.3°', '0.0°', '0.0°']);
});
test('every bundled episode has readings that fit its recording', () => {
  const site = path.join(__dirname, '../site'), seed = fs.readFileSync(path.join(site, 'seed.js'), 'utf8');
  const report = JSON.parse(seed.slice(seed.indexOf('=') + 1).trim().replace(/;$/, ''));
  for (const ep of report.episodes) {
    const file = path.join(site, 'sensors', `ep-${String(ep.id).padStart(3, '0')}.json`);
    assert.doesNotThrow(() => S.parse(JSON.parse(fs.readFileSync(file, 'utf8')), ep.duration), ep.id);
  }
});
