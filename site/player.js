'use strict';

// Timing rules for playing several cameras together. No page access, so Node can test them.
const PlayerTiming = {
  // The last moment that still shows this episode. Hosted files hold many episodes back to back.
  lastFrame:(length, fps) => Math.max(0, length - .5 / fps),
  frameAt:(time, length, fps) => Math.max(0, Math.min(Math.round(length * fps) - 1, Math.floor(time * fps + 1e-3))),
  // Aim for the middle of a frame. On its edge, rounding can show the frame before.
  middle:(frame, length, fps) =>
    (Math.max(0, Math.min(Math.round(length * fps) - 1, frame)) + .5) / fps,
  // How a camera catches up with the leading one: nudge its speed for small gaps, jump for large ones.
  follow(gap, speed) {
    if (Math.abs(gap) > .25) return {jump:true, rate:speed};
    if (Math.abs(gap) > .03) return {jump:false, rate:speed * (gap > 0 ? .92 : 1.08)};
    return {jump:false, rate:speed};
  },
  // Still time at the ends, as fractions of the recording.
  still(lead, tail, length) {
    const part = value => length > 0 && Number.isFinite(value) ? Math.max(0, Math.min(1, value / length)) : 0;
    return {start:part(lead), end:part(tail)};
  },
  label:time => { const tenths = Math.floor(Math.max(0, time || 0) * 10 + 1e-6);
    return Math.floor(tenths / 600) + ':' + String(Math.floor(tenths / 10) % 60).padStart(2, '0') + '.' + tenths % 10; },
};

const Player = (() => {
  const T = PlayerTiming, SLOW_AFTER = 8000;
  let panes = [], length = 0, fps = 15, speed = 1, target = 0, playing = false, focus = 0;
  let loadId = 0, frame = 0, waitingSince = 0;
  let sensors = null, readouts = [], showJoints = false;

  const usable = () => panes.filter(pane => !pane.failed);
  // The camera that sets the clock. One that stopped loading must not freeze it.
  const lead = () => {
    const ready = usable().filter(pane => pane.video.readyState > 0);
    return ready.find(pane => !pane.late) || ready[0] || null;
  };
  const lastTime = () => T.lastFrame(length, fps);
  const local = pane => pane.video.currentTime - pane.start;
  const nearEnd = pane => pane.video.ended || pane.video.currentTime >= pane.video.duration - Math.max(.1, 1.5 / fps);
  const finished = pane => pane.video.ended || pane.video.currentTime >= pane.video.duration - .5 / fps - .001;
  function time() {
    const pane = lead();
    return pane ? Math.max(0, Math.min(length, local(pane))) : target;
  }
  function place(pane) {
    if (pane.video.readyState > 0) pane.video.currentTime = Math.min(pane.start + target, pane.video.duration - .5 / fps || Infinity);
  }
  function seek(to) {
    target = T.middle(T.frameAt(Number(to) || 0, length, fps), length, fps);
    usable().forEach(place);
    render(target);
  }
  function pause() {
    const position = time();
    const wasPlaying = playing;
    playing = false;
    waitingSince = 0;
    cancelAnimationFrame(frame);
    panes.forEach(pane => pane.video.pause());
    // Line every camera up on the same moment once playback stops.
    if (wasPlaying) seek(position); else render();
  }
  function play() {
    if (!usable().length || playing) return;
    if (time() >= lastTime() - .05 || (lead() && finished(lead()))) seek(0);
    playing = true;
    render();
    frame = requestAnimationFrame(tick);
  }
  const toggle = () => playing ? pause() : play();

  function tick() {
    if (!playing) return;
    const active = usable();
    if (!active.length) { pause(); return; }
    active.forEach(pane => { if (pane.late && pane.video.readyState >= 3) pane.late = false; });
    const waiting = active.filter(pane => !pane.late && pane.video.readyState < 3 && !nearEnd(pane));
    if (waiting.length) {
      // Hold every camera while one loads, so the views never show different moments.
      active.forEach(pane => pane.video.pause());
      waitingSince ||= performance.now();
      if (performance.now() - waitingSince > SLOW_AFTER && waiting.length < active.length) {
        waiting.forEach(pane => { pane.late = true; });
        waitingSince = 0;
      }
    } else {
      waitingSince = 0;
      const first = active.find(pane => !pane.late) || active[0], now = local(first);
      if (now >= lastTime() || finished(first)) { pause(); seek(length); return; }
      for (const pane of active) {
        if (finished(pane)) continue;
        const {jump, rate} = pane === first ? {jump:false, rate:speed} : T.follow(local(pane) - now, speed);
        if (jump && !pane.video.seeking) pane.video.currentTime = pane.start + now;
        if (pane.video.playbackRate !== rate) pane.video.playbackRate = rate;
        if (pane.video.paused) start(pane);
      }
    }
    render();
    frame = requestAnimationFrame(tick);
  }
  function start(pane) {
    pane.video.play().catch(error => {
      if (error.name !== 'NotAllowedError' || !playing) return;
      pause();
      notify('The browser blocked playback. Press play again.');
    });
  }

  function render(at = time()) {
    const end = at >= lastTime() - .001, shown = end ? length : at;
    const share = length ? Math.min(1, shown / length) : 0;
    const loading = playing && waitingSince && performance.now() - waitingSince > 250;
    $('time').textContent = T.label(shown) + ' / ' + T.label(length);
    $('timeline').style.setProperty('--played', share * 100 + '%');
    $('scrubber').value = end ? length : T.frameAt(at, length, fps) / fps;
    const gripper = renderSensors(at);
    $('scrubber').setAttribute('aria-valuetext', `${T.label(shown)} of ${T.label(length)}${gripper ? '. Gripper ' + gripper.toLowerCase() : ''}`);
    $('play').textContent = playing ? 'Ⅱ' : '▶';
    $('play').setAttribute('aria-label', playing ? 'Pause recording' : 'Play recording');
    $('stage').classList.toggle('playing', playing);
    $('stage-status').hidden = !loading;
    panes.forEach(pane => pane.box.classList.toggle('late', pane.late));
  }

  function setFocus(index) {
    focus = index;
    const main = Math.min(focus, panes.length - 1);
    panes.forEach((pane, i) => {
      pane.box.classList.toggle('main', i === main);
      pane.hit.setAttribute('aria-label', i === main ? `${pane.name}, large view. Play or pause` : `Show ${pane.name} large`);
    });
  }
  function fail(pane, message) {
    if (pane.failed) return;
    pane.failed = true;
    pane.box.classList.add('failed');
    pane.note.textContent = message;
    if (!usable().length) { pause(); showEmpty(message); }
  }
  function showEmpty(message) {
    $('empty-reason').textContent = message;
    $('video-empty').hidden = false;
    $('stage').hidden = true;
    setEnabled(false);
  }
  function setEnabled(on) {
    for (const id of ['play', 'back-frame', 'next-frame', 'scrubber', 'speed', 'expand', 'mark-evidence']) $(id).disabled = !on;
  }
  function clear() {
    loadId++;
    playing = false; waitingSince = 0; target = 0;
    cancelAnimationFrame(frame);
    for (const {video} of panes) { video.pause(); video.removeAttribute('src'); video.load(); }
    panes = [];
    $('stage').replaceChildren();
  }
  async function attach(pane, src, id) {
    try {
      const url = src.startsWith('zip-media:') ? await window.resolveBrowserVideo(src) : src;
      if (id === loadId) pane.video.src = url;
    } catch (error) {
      if (id === loadId) fail(pane, error.message || 'Could not read this recording from the ZIP.');
    }
  }
  // cameras: [{name, src, start, poster}]
  function load({cameras, duration, rate, trace, lead:still = 0, tail = 0, evidence, message, sensors:readings}) {
    held = null;
    clear();
    const id = loadId;
    length = Number(duration) || 0;
    fps = rate > 0 ? rate : 15;
    $('scrubber').max = length;
    $('scrubber').step = 1 / fps;
    loadSensors(readings, id);
    drawTimeline(trace, T.still(still, tail, length), evidence);
    if (!cameras.length) { showEmpty(message); render(0); return; }
    $('video-empty').hidden = true;
    $('stage').hidden = false;
    $('stage').dataset.count = cameras.length;
    setEnabled(true);
    panes = cameras.map((camera, i) => {
      const box = el('div', undefined, 'pane'), video = el('video'), hit = el('button', undefined, 'pane-hit');
      const note = el('span', '', 'pane-note'), pane = {box, video, hit, note, name:camera.name, start:camera.start || 0, failed:false, late:false};
      video.muted = true; video.playsInline = true; video.preload = 'auto'; video.tabIndex = -1;
      if (camera.poster) video.poster = camera.poster;
      hit.type = 'button';
      hit.onclick = () => { if (box.classList.contains('main')) toggle(); else setFocus(i); };
      video.onloadedmetadata = () => { place(pane); render(); };
      video.onerror = () => {
        if (id !== loadId || !video.getAttribute('src')) return;
        fail(pane, video.src.startsWith('https://huggingface.co/')
          ? 'This recording plays from Hugging Face, which could not be reached.' : 'This camera recording could not be opened.');
      };
      box.append(video, el('span', camera.name, 'camera-tag'), note, hit);
      return pane;
    });
    $('stage').append(...panes.map(pane => pane.box));
    setFocus(focus);
    render(0);
    cameras.forEach((camera, i) => attach(panes[i], camera.src, id));
  }
  function drawTimeline(trace, still, evidence) {
    const track = $('track');
    track.replaceChildren();
    if (trace?.length) for (const layer of ['bars', 'bars played']) {
      const bars = movementThumb(trace);
      bars.setAttribute('class', layer);
      track.append(bars);
    }
    for (const side of ['start', 'end']) if (still[side] > 0) {
      const zone = el('span', undefined, 'still ' + side);
      zone.style.width = still[side] * 100 + '%';
      track.append(zone);
    }
    $('track-note').textContent = !trace?.length ? 'No arm movement data for this episode'
      : 'Arm movement' + (still.start || still.end ? '. Shaded: arm still at the start or end' : '');
    const marked = Number.isFinite(evidence) && length > 0;
    const position = marked ? Math.max(0, Math.min(1, evidence / length)) * 100 : 0;
    for (const id of ['mark-evidence', 'evidence-line']) {
      $(id).hidden = !marked;
      $(id).style.left = position + '%';
    }
    $('mark-evidence').style.transform = `translateX(-${position}%)`;
    $('mark-evidence').textContent = 'Evidence ' + T.label(evidence);
    $('mark-evidence').onclick = () => jump(evidence);
  }
  // readings: a promise of sensor data, or nothing when this dataset has none.
  async function loadSensors(readings, id) {
    sensors = null; readouts = [];
    $('sensor-rows').replaceChildren();
    $('sensor-rows').hidden = $('joints-toggle').hidden = true;
    $('sensor-note').textContent = '';
    if (!readings) return;
    addRow('Gripper').value.textContent = 'Loading…';
    $('sensor-rows').hidden = false;
    try {
      const data = Sensors.parse(await readings, length);
      if (id !== loadId) return;
      sensors = data;
      drawSensors();
    } catch {
      if (id !== loadId) return;
      $('sensor-rows').hidden = true;
      $('sensor-note').textContent = '. Gripper and joint readings could not be loaded.';
    }
  }
  function addRow(name, path) {
    const NS = 'http://www.w3.org/2000/svg', row = el('div', undefined, 'sensor-row'), head = el('div', undefined, 'sensor-head'), value = el('b');
    const svg = document.createElementNS(NS, 'svg'), shape = document.createElementNS(NS, 'path');
    svg.setAttribute('viewBox', '0 0 1000 100');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    if (path) shape.setAttribute('d', path);
    svg.append(shape);
    head.append(el('span', name), value);
    row.append(head, svg);
    $('sensor-rows').append(row);
    return {value};
  }
  function drawSensors() {
    $('sensor-rows').replaceChildren();
    readouts = [{...addRow('Gripper', Sensors.line(sensors.gripper, 0, 1)), values:sensors.gripper, text:Sensors.gripperText}];
    const ranges = Sensors.jointRanges(sensors.joints);
    $('sensor-note').textContent = showJoints ? `. Every joint chart covers ${Math.round(ranges[0][1] - ranges[0][0])}° from bottom to top.` : '';
    if (showJoints) ranges.forEach(([low, high], i) => {
      readouts.push({...addRow('Joint ' + (i + 1), Sensors.line(sensors.joints[i], low, high)), values:sensors.joints[i], text:Sensors.jointText});
    });
    $('joints-toggle').hidden = false;
    $('joints-toggle').textContent = showJoints ? 'Hide joints' : 'Show joints';
    $('joints-toggle').setAttribute('aria-expanded', String(showJoints));
    render();
  }
  function renderSensors(at) {
    if (!sensors) return '';
    const now = Sensors.frameAt(sensors, at);
    for (const {value, values, text} of readouts) value.textContent = text(values[now]);
    return Sensors.gripperText(sensors.gripper[now]);
  }
  function jump(to) { if (playing) pause(); seek(to); }
  const stepFrames = count => jump(T.middle(T.frameAt(time(), length, fps) + count, length, fps));

  function shortcuts(event) {
    if (view !== 'episode' || !panes.length || document.querySelector('dialog[open]')) return;
    if (event.metaKey || event.ctrlKey || event.altKey || event.target.closest('input:not(#scrubber), select, textarea')) return;
    const onControl = event.target.closest('button, a, summary');
    if (event.key === ' ' && !onControl) toggle();
    else if (event.key === 'ArrowLeft') stepFrames(-1);
    else if (event.key === 'ArrowRight') stepFrames(1);
    else if (/^[1-9]$/.test(event.key) && panes[event.key - 1]) setFocus(event.key - 1);
    else return;
    event.preventDefault();
  }
  // With a touch screen, a tap or sideways drag moves the playhead and an up or down swipe only scrolls.
  let held = null;
  function touchLane(lane) {
    let dragging = false;
    const move = event => {
      const {left, width} = lane.getBoundingClientRect();
      jump(Math.min(1, Math.max(0, (event.clientX - left) / width)) * length);
    };
    lane.addEventListener('pointerdown', event => {
      if (event.target === $('scrubber') || $('scrubber').disabled || !event.isPrimary || event.button) return;
      held = event;
      dragging = false;
      lane.setPointerCapture(event.pointerId);
    });
    lane.addEventListener('pointermove', event => {
      if (!held || event.pointerId !== held.pointerId) return;
      const across = Math.abs(event.clientX - held.clientX), along = Math.abs(event.clientY - held.clientY);
      if (event.pointerType === 'mouse' || across > Math.max(6, along)) dragging = true;
      if (dragging) move(event);
    });
    lane.addEventListener('pointerup', event => {
      if (!held || event.pointerId !== held.pointerId) return;
      if (dragging || Math.abs(event.clientY - held.clientY) < 10) move(event);
      held = null;
    });
    lane.addEventListener('pointercancel', () => { held = null; });
  }
  function bind() {
    touchLane($('scrubber').parentElement);
    $('play').onclick = toggle;
    $('back-frame').onclick = () => stepFrames(-1);
    $('next-frame').onclick = () => stepFrames(1);
    $('joints-toggle').onclick = () => { showJoints = !showJoints; drawSensors(); };
    $('scrubber').oninput = event => jump(event.target.valueAsNumber);
    $('speed').onchange = event => { speed = Number(event.target.value); panes.forEach(pane => { pane.video.playbackRate = speed; }); };
    $('expand').onclick = () => {
      const main = panes.find(pane => pane.box.classList.contains('main'))?.video;
      if (document.fullscreenElement) document.exitFullscreen();
      else if ($('screen').requestFullscreen) $('screen').requestFullscreen().catch(() => {});
      else if (main?.webkitEnterFullscreen) main.webkitEnterFullscreen();
    };
    document.addEventListener('keydown', shortcuts);
    // Hidden tabs stop the sync loop, so stop playback too.
    document.addEventListener('visibilitychange', () => { if (document.hidden && playing) pause(); });
  }
  return {load, pause, jump, bind, time, state:() => ({playing, length, focus, times:panes.map(local), failed:panes.map(pane => pane.failed)})};
})();

if (typeof module !== 'undefined') module.exports = PlayerTiming;
