'use strict';

const featured = window.TAKECHECK_DEMO?.episodes.find(episode => episode.id === 54);
if (featured?.views.length) {
  const video = document.getElementById('sample-video');
  video.poster = featured.poster;
  video.src = featured.views[0];
  if (featured.score !== null) {
    document.getElementById('sample-score').textContent = featured.score;
    document.getElementById('sample-scale').hidden = false;
  }
  document.getElementById('sample-label').textContent = featured.label;
  document.getElementById('sample-reason').textContent = featured.reason;
}

if (document.documentElement.dataset.hosting === 'static' || location.protocol === 'file:') {
  document.getElementById('support-intro').textContent =
    'Explore the scored sample here. To analyze your own recordings, run the RoboSift app.';
}
