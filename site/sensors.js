'use strict';

// Gripper and joint readings for the timeline. No page access, so Node can test it.
const Sensors = (() => {
  const JOINTS = 7, LEAST_SPAN = 10; // Degrees. Keeps sensor noise from filling a chart when nothing moves.
  const whole = list => Array.isArray(list) && list.every(Number.isInteger);

  // Readings come one per frame: gripper in hundredths closed, joints in tenths of a degree.
  function parse(raw, duration) {
    const fps = raw?.fps, gripper = raw?.gripper, joints = raw?.joints;
    if (!(fps > 0) || !whole(gripper) || !gripper.length || !Array.isArray(joints) || joints.length !== JOINTS
      || !joints.every(list => whole(list) && list.length === gripper.length)) throw new Error('The sensor readings are incomplete.');
    // Readings from another recording would line up with the wrong moments.
    if (Math.abs(gripper.length / fps - duration) > 1.5 / fps) throw new Error('The sensor readings have a different length.');
    return {fps, frames:gripper.length, gripper:gripper.map(value => Math.max(0, Math.min(1, value / 100))), joints:joints.map(list => list.map(value => value / 10))};
  }
  const frameAt = (data, time) => Math.max(0, Math.min(data.frames - 1, Math.floor(time * data.fps + 1e-3)));

  // A line across a chart 1000 wide and 100 high. Each reading sits at the middle of its frame, as the playhead does.
  function line(values, low, high) {
    const x = i => +((i + .5) / values.length * 1000).toFixed(1), y = value => +(100 - (value - low) / (high - low) * 100).toFixed(1);
    const points = values.map((value, i) => `${x(i)} ${y(value)}`);
    return `M0 ${y(values[0])}L${points.join('L')}L1000 ${y(values[values.length - 1])}`;
  }
  // Every joint is drawn on the same number of degrees, so a joint that moved more looks like it did.
  function jointRanges(joints) {
    const ends = joints.map(list => list.reduce(([low, high], value) => [Math.min(low, value), Math.max(high, value)], [Infinity, -Infinity]));
    const span = Math.max(LEAST_SPAN, ...ends.map(([low, high]) => high - low));
    return ends.map(([low, high]) => [(low + high - span) / 2, (low + high + span) / 2]);
  }
  const gripperText = value => { const closed = Math.round(value * 100); return closed === 0 ? 'Open' : closed === 100 ? 'Closed' : `${closed}% closed`; };
  const jointText = value => `${value < -.05 ? '−' : ''}${Math.abs(value).toFixed(1)}°`;
  return {JOINTS, parse, frameAt, line, jointRanges, gripperText, jointText};
})();

if (typeof module !== 'undefined') module.exports = Sensors;
