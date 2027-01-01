'use strict';

// Read the episode index first. Shared camera files can be much larger than the index.
(() => {
  const cameras = ['observation.images.exterior_image_1_left', 'observation.images.exterior_image_2_left', 'observation.images.wrist_image_left'];
  const maximumArchive = 2_000_000_000;
  const maximumMetadata = 16 * 1024 * 1024;
  const readers = () => import('./vendor/dataset-readers.js');
  const pad = value => String(value).padStart(3, '0');
  const videoPath = (camera, chunk, file) => 'videos/' + camera + '/chunk-' + pad(chunk) + '/file-' + pad(file) + '.mp4';
  let currentZip = null;
  let droidIndex = null;

  function parseRepo(value) {
    const input = String(value).trim();
    const match = /^(?:https:\/\/huggingface\.co\/datasets\/)?([a-z\d][\w.-]*\/[a-z\d][\w.-]*)\/?$/i.exec(input);
    if (!match) throw new Error('Enter a public Hugging Face dataset link or owner/dataset name.');
    return match[1];
  }

  async function fetchFile(url, limit = maximumMetadata) {
    const response = await fetch(url, {credentials: 'omit', signal: AbortSignal.timeout(45000)});
    if (!response.ok) throw new Error('Could not read this public dataset (' + response.status + '). Check the link and access settings.');
    if (Number(response.headers.get('content-length')) > limit) throw new Error('This dataset index is too large for the browser.');
    const reader = response.body.getReader();
    const chunks = [];
    let size = 0;
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel();
        throw new Error('This dataset index is too large for the browser.');
      }
      chunks.push(value);
    }
    return new Blob(chunks);
  }

  async function fromHub(input) {
    const repo = parseRepo(input);
    const api = await fetchFile('https://huggingface.co/api/datasets/' + repo);
    const {sha, siblings = []} = JSON.parse(await api.text());
    if (!/^[a-f\d]{40}$/i.test(sha)) throw new Error('Could not identify this public dataset revision.');
    const base = 'https://huggingface.co/datasets/' + repo + '/resolve/' + sha + '/';
    const paths = new Set(siblings.map(entry => entry.rfilename));
    return {repo, revision:sha, paths, blob:path => fetchFile(base + path), view:path => base + path};
  }

  async function fromZip(input, lib) {
    if (!(input instanceof Blob) || !input.size || input.size > maximumArchive) throw new Error('Choose a LeRobot dataset ZIP up to 2 GB.');
    const reader = new lib.ZipReader(new lib.BlobReader(input), {useWebWorkers:false});
    const entries = [];
    for await (const entry of reader.getEntriesGenerator()) {
      if (!entry.directory && !entry.filename.startsWith('__MACOSX/')) entries.push(entry);
      if (entries.length > 10000) throw new Error('The ZIP contains too many files.');
    }
    const roots = entries.filter(e => /(?:^|\/)meta\/info\.json$/.test(e.filename));
    if (roots.length !== 1) throw new Error('Choose a ZIP containing exactly one dataset with meta/info.json.');
    const prefix = roots[0].filename.slice(0, -'meta/info.json'.length);
    const files = new Map();
    let total = 0;
    for (const entry of entries) {
      if (!entry.filename.startsWith(prefix)) continue;
      const path = entry.filename.slice(prefix.length);
      if (files.has(path) || path.split('/').includes('..')) throw new Error('This ZIP contains ambiguous dataset paths.');
      total += entry.uncompressedSize;
      if (total > maximumArchive) throw new Error('The expanded ZIP exceeds 2 GB.');
      files.set(path, entry);
    }
    async function blob(path, video = false) {
      const entry = files.get(path);
      if (!entry || entry.encrypted) throw new Error('A required dataset file is missing or encrypted.');
      if (!video && entry.uncompressedSize > maximumMetadata) throw new Error('This episode index is too large.');
      return entry.getData(new lib.BlobWriter(video ? 'video/mp4' : 'application/octet-stream'), {checkSignature:true, useWebWorkers:false});
    }
    const key = crypto.randomUUID();
    const urls = new Map();
    const identity = Array.from(files, ([name, e]) => [name, e.uncompressedSize, e.signature]);
    const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(identity)));
    const revision = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2,'0')).join('');
    return {repo:'local:' + input.name, revision, paths:new Set(files.keys()), blob,
      view:path => 'zip-media:' + key + '/' + path, key, urls, reader};
  }

  window.resolveBrowserVideo = async function(view) {
    if (!view.startsWith('zip-media:')) return view;
    const archive = currentZip;
    if (!archive || !view.startsWith('zip-media:' + archive.key + '/')) throw new Error('Reopen the dataset ZIP to view its recordings.');
    if (!archive.urls.has(view)) {
      const path = view.slice(('zip-media:' + archive.key + '/').length);
      archive.urls.set(view, archive.blob(path, true).then(file => URL.createObjectURL(file)).catch(error => {
        archive.urls.delete(view);
        throw error;
      }));
    }
    return archive.urls.get(view);
  };

  function checkInfo(info) {
    const features = info.features || {};
    if (!/^v3(?:\.|$)/.test(info.codebase_version) || !features['observation.state'] || !cameras.every(key => features[key]?.dtype === 'video')) {
      throw new Error('Choose a LeRobot v3 dataset with DROID arm state, two exterior cameras and a wrist camera.');
    }
    if (!(Number.isInteger(info.total_episodes) && info.total_episodes > 0 && info.total_episodes <= 500 && info.fps > 0 && info.fps <= 120)) {
      throw new Error('Choose a dataset with 1–500 episodes and a frame rate up to 120 fps.');
    }
  }

  function episodeFromRow(row, source, fps) {
    const id = Number(row.episode_index), length = Number(row.length);
    if (!Number.isSafeInteger(id) || id < 0 || !Number.isSafeInteger(length) || length <= 0) throw new Error('The dataset contains an invalid episode.');
    const task = Array.isArray(row.tasks) ? row.tasks.find(t => typeof t === 'string' && t.trim()) || '' : '';
    const views = [], viewStarts = [], ends = [];
    for (const camera of cameras) {
      const prefix = 'videos/' + camera + '/';
      const fields = ['chunk_index','file_index','from_timestamp','to_timestamp'].map(key => row[prefix + key]);
      if (fields.some(value => value == null)) break;
      const [chunk,file,start,end] = fields.map(Number);
      const path = videoPath(camera, chunk, file);
      if (![chunk,file].every(v => Number.isInteger(v) && v >= 0) || !source.paths.has(path) || !(Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end > start)) break;
      views.push(source.view(path)); viewStarts.push(start); ends.push(end - start);
    }
    const complete = views.length === cameras.length;
    return {id, length, task, duration:Math.min(length/fps,...ends), score:null, label:'Unscored',
      reason:complete ? 'Ready to score.' : 'A required camera recording or timestamp is missing.',
      views:complete ? views : [], viewStarts:complete ? viewStarts : []};
  }

  window.importBrowserDataset = async function(kind, input, onStatus = () => {}) {
    onStatus('Reading the dataset index…');
    const lib = await readers();
    const source = kind === 'zip' ? await fromZip(input, lib) : await fromHub(input);
    try {
      const info = JSON.parse(await (await source.blob('meta/info.json')).text());
      checkInfo(info);
      const indexes = [...source.paths].filter(path => /^meta\/episodes\/(?:chunk-\d+\/)?file-\d+\.parquet$/.test(path)).sort();
      if (!indexes.length) throw new Error('No LeRobot v3 episode index was found.');
      const columns = ['episode_index','length','tasks',...cameras.flatMap(camera =>
        ['chunk_index','file_index','from_timestamp','to_timestamp'].map(field => 'videos/' + camera + '/' + field))];
      const episodes = [];
      for (const path of indexes) {
        onStatus('Reading camera timings and task instructions…');
        const file = await (await source.blob(path)).arrayBuffer();
        const metadata = lib.parquetMetadata(file);
        const expanded = metadata.row_groups.reduce((bytes, group) => bytes + Number(group.total_byte_size), 0);
        if (!Number.isFinite(expanded) || expanded > 64 * 1024 * 1024) throw new Error('This episode index is too large to read in the browser.');
        if (Number(metadata.num_rows) + episodes.length > info.total_episodes) throw new Error('The episode count does not match the dataset index.');
        const rows = await lib.parquetReadObjects({file, metadata, columns, compressors:{ZSTD:(bytes, size) => lib.zstd(bytes, new Uint8Array(size))}});
        episodes.push(...rows.map(row => episodeFromRow(row,source,info.fps)));
      }
      if (episodes.length !== info.total_episodes || new Set(episodes.map(ep=>ep.id)).size !== episodes.length) throw new Error('The dataset episode index is incomplete.');
      const previous = currentZip;
      currentZip = kind === 'zip' ? source : null;
      if (previous) {
        for (const pending of previous.urls.values()) pending.then(url => URL.revokeObjectURL(url)).catch(()=>{});
        await previous.reader.close();
      }
      return {id:source.revision.slice(0,16),repo:source.repo,revision:source.revision,version:'browser-import-1',fps:info.fps,robot:'Franka Panda · DROID format',episodes:episodes.sort((a,b)=>a.id-b.id)};
    } catch (error) {
      await source.reader?.close();
      throw error;
    }
  };

  window.enrichDroidEpisode = async function(episode) {
    if (episode.views.length) return episode;
    if (!droidIndex) droidIndex = fetch('vendor/droid-episodes.json').then(response=>{
      if (!response.ok) throw new Error('Could not open the DROID camera index.');
      return response.json();
    }).catch(error=>{droidIndex=null;throw error;});
    const row = (await droidIndex)[episode.id];
    if (!row) throw new Error('This recording has no available camera index.');
    const base = 'https://huggingface.co/datasets/lerobot/droid_100/resolve/87301a2d2e99340e2010c9ef0f1d8e780b08aaf9/';
    return {...episode,views:row.cameras.map(([chunk,file],i)=>base + videoPath(cameras[i],chunk,file)),viewStarts:row.cameras.map(c=>c[2]),duration:Math.min(episode.duration,...row.cameras.map(c=>c[3]-c[2])),use:row.use,useReason:row.useReason,motionTrace:row.motionTrace};
  };
})();
