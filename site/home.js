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

// Hosted and offline copies open the included report. Imports use the local service.
if (document.documentElement.dataset.hosting === 'static' || location.protocol === 'file:') {
  const primary = document.getElementById('main-action');
  const secondary = document.getElementById('scope-action');
  primary.href = 'workspace.html';
  primary.firstChild.textContent = 'Explore the demo ';
  secondary.href = 'https://github.com/emilija-tashevska/takecheck#open-the-app';
  secondary.firstChild.textContent = 'Get the local app ';
}
