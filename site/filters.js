'use strict';

// Filtering, sorting and shareable links for Explore. No page access, so Node can test it.
const EpisodeFilters = (() => {
  const RATINGS = ['Excellent', 'Good', 'Bad', 'Review', 'Unscored'];
  const OUTCOMES = ['success', 'failure', 'unclear', 'none'];
  const CHECKS = ['corrected', 'automatic'];
  const DECISIONS = ['approved', 'rejected', 'waiting', 'none'];
  const RANGES = ['score', 'visibility', 'duration'];
  const SORTS = ['best', 'worst', 'shortest', 'longest', 'id'];
  const LAYOUTS = ['grid', 'table'];
  const LISTS = {rating:RATINGS, outcome:OUTCOMES, check:CHECKS, decision:DECISIONS};

  const defaults = () => ({q:'', collection:'', rating:[], outcome:[], check:[], decision:[], score:[null,null], visibility:[null,null],
    duration:[null,null], disagree:false, sort:'best', layout:'grid'});
  const outcomeOf = ep => ep.outcome || 'none';
  const checkOf = ep => ep.corrected ? 'corrected' : ep.outcome ? 'automatic' : 'none';
  // The first pass over the whole sequence said failure and the per-camera check overruled it.
  const passesDisagree = ep => !ep.corrected && ep.outcome === 'success' && ep.sequenceOutcome === 'failure';
  const valueOf = {rating:ep => ep.label, outcome:outcomeOf, check:checkOf, decision:ep => ep.decision || 'none'};

  function inRange(value, [low, high]) {
    if (low === null && high === null) return true;
    return Number.isFinite(value) && (low === null || value >= low) && (high === null || value <= high);
  }
  function matches(ep, state, ignore) {
    for (const key of Object.keys(LISTS)) {
      if (key !== ignore && state[key].length && !state[key].includes(valueOf[key](ep))) return false;
    }
    if (state.collection && !(ep.collections || []).includes(state.collection)) return false;
    if (RANGES.some(key => !inRange(ep[key], state[key]))) return false;
    if (ignore !== 'disagree' && state.disagree && !passesDisagree(ep)) return false;
    const words = state.q.toLowerCase().split(/\s+/).filter(Boolean);
    const text = [String(ep.id).padStart(3, '0'), ep.task, ep.label, ep.reason, ep.note].join(' ').toLowerCase();
    return words.every(word => text.includes(word));
  }
  function compare(sort) {
    const rank = ep => Number.isFinite(ep.score) ? 0 : ep.label === 'Review' ? 1 : 2;
    return (a, b) => {
      let order = 0;
      if (sort === 'best' || sort === 'worst') {
        order = rank(a) - rank(b) || (sort === 'best' ? 1 : -1) * ((b.score ?? 0) - (a.score ?? 0));
      } else if (sort === 'shortest') order = a.duration - b.duration;
      else if (sort === 'longest') order = b.duration - a.duration;
      return order || a.id - b.id;
    };
  }
  const apply = (episodes, state) => episodes.filter(ep => matches(ep, state)).sort(compare(state.sort));

  // Each count answers: how many results would this option give, with the other filters kept?
  function counts(episodes, state, key) {
    const pool = episodes.filter(ep => matches(ep, state, key));
    if (key === 'disagree') return pool.filter(passesDisagree).length;
    return Object.fromEntries(LISTS[key].map(option => [option, pool.filter(ep => valueOf[key](ep) === option).length]));
  }
  function activeCount(state) {
    return Object.keys(LISTS).reduce((sum, key) => sum + state[key].length, 0)
      + RANGES.filter(key => state[key].some(v => v !== null)).length + (state.disagree ? 1 : 0) + (state.collection ? 1 : 0);
  }

  function toParams(state) {
    const params = new URLSearchParams();
    if (state.collection) params.set('collection', state.collection);
    if (state.q.trim()) params.set('q', state.q.trim());
    for (const key of Object.keys(LISTS)) if (state[key].length) params.set(key, state[key].join(','));
    for (const key of RANGES) if (state[key].some(v => v !== null)) params.set(key, state[key].map(v => v ?? '').join('-'));
    if (state.disagree) params.set('disagree', '1');
    if (state.sort !== 'best') params.set('sort', state.sort);
    if (state.layout !== 'grid') params.set('layout', state.layout);
    return params;
  }
  // Links can be edited by hand, so anything unrecognized falls back to the default.
  function fromParams(params) {
    const state = defaults();
    state.q = (params.get('q') || '').slice(0, 200);
    if (/^[a-f0-9]{12}$/.test(params.get('collection') || '')) state.collection = params.get('collection');
    for (const [key, options] of Object.entries(LISTS)) {
      const wanted = (params.get(key) || '').split(',');
      state[key] = options.filter(option => wanted.includes(option));
    }
    for (const key of RANGES) {
      const found = (params.get(key) || '').match(/^(\d+(?:\.\d+)?)?-(\d+(?:\.\d+)?)?$/);
      if (found) state[key] = [found[1], found[2]].map(v => v === undefined ? null : Number(v));
    }
    state.disagree = params.get('disagree') === '1';
    if (SORTS.includes(params.get('sort'))) state.sort = params.get('sort');
    if (LAYOUTS.includes(params.get('layout'))) state.layout = params.get('layout');
    return state;
  }
  return {RANGES, defaults, apply, counts, activeCount, passesDisagree, toParams, fromParams};
})();

if (typeof module !== 'undefined') module.exports = EpisodeFilters;
