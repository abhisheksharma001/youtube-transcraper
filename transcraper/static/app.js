// Everything from YouTube is set as text, never as HTML.
const $ = (s, el = document) => el.querySelector(s);
const main = $('#main');

function h(tag, props = {}, ...kids) {
  const [selector, id] = tag.split('#');
  const [name, ...classes] = selector.split('.');
  const el = document.createElement(name);
  if (id) el.id = id;
  if (classes.length) el.className = classes.join(' ');
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== 'list' && typeof v !== 'string') el[k] = v;
    else if (k === 'value') el.value = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(3).filter(k => k != null && k !== false));
  return el;
}

/** replaceChildren that skips empty values instead of printing "false" or "null". */
const fill = (el, ...kids) => el.replaceChildren(...kids.flat(3).filter(k => k != null && k !== false));

async function api(path, method = 'GET', body) {
  let res;
  try {
    res = await fetch('/api/' + path, {method, headers: body ? {'Content-Type': 'application/json'} : {}, body: body && JSON.stringify(body)});
  } catch {
    throw new Error('Transcraper isn’t running. Start it again with “python app.py”.');
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === 'string' ? detail : 'That didn’t work. Check what you entered and try again.');
  }
  return res;
}
const get = async p => (await api(p)).json();
const send = async (p, m, b) => (await api(p, m, b)).json();

let toastTimer;
function toast(text) {
  const t = $('#toast');
  t.textContent = text;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 1500 + text.length * 50);
}
/** Run a click handler with its button disabled, and show any failure. */
const act = fn => async e => {
  e?.preventDefault?.();
  const b = e?.submitter ?? e?.currentTarget;
  if (b) b.disabled = true;
  try { await fn(e); } catch (err) { toast(err.message); } finally { if (b) b.disabled = false; }
};
async function copy(text, note = 'Copied') {
  try { await navigator.clipboard.writeText(text); toast(note); }
  catch { toast('Your browser blocked copying. Select the text and copy it instead.'); }
}
function ask(title, text, yes) {
  return new Promise(done => {
    const d = h('dialog', {onclose: () => { done(d.returnValue === 'yes'); d.remove(); }},
      h('form', {method: 'dialog'}, h('h2', {}, title), h('p', {style: 'margin-top:8px'}, text),
        h('div.row', {}, h('button', {value: 'no'}, 'Keep'), h('button.main', {value: 'yes'}, yes))));
    document.body.append(d);
    d.showModal();
  });
}

const clock = s => {
  if (s == null) return '';
  s = Math.floor(s);
  const m = Math.floor(s / 60) % 60, hr = Math.floor(s / 3600), p = n => String(n).padStart(2, '0');
  return hr ? `${hr}:${p(m)}:${p(s % 60)}` : `${m}:${p(s % 60)}`;
};
const compact = new Intl.NumberFormat('en', {notation: 'compact', maximumFractionDigits: 1});
const num = new Intl.NumberFormat();
const many = (n, one, more = one + 's') => `${num.format(n)} ${n === 1 ? one : more}`;
const watch = (id, t) => `https://www.youtube.com/watch?v=${id}${t ? `&t=${Math.floor(t)}s` : ''}`;
const thumb = id => `https://i.ytimg.com/vi/${id}/mqdefault.jpg`;
const langName = c => { try { return new Intl.DisplayNames('en', {type: 'language'}).of(c); } catch { return c; } };
const duration = s => s < 90 ? 'about a minute' : s < 5400 ? `about ${Math.round(s / 60)} min` : `about ${(s / 3600).toFixed(1)} hours`;
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

// ---- queue strip -----------------------------------------------------------

let lastCounts = '', onProgress = null, queueTimer;
async function pollQueue() {
  clearTimeout(queueTimer);
  let s;
  try { s = await get('status'); } catch { queueTimer = setTimeout(pollQueue, 5000); return; }
  const {ok, none, error, pending} = s.counts, box = $('#queue');
  box.hidden = !pending;
  if (pending) {
    const done = ok + none + error, running = s.state === 'running';
    const press = a => act(async () => { await send('queue/' + a, 'POST'); await pollQueue(); });
    const sig = JSON.stringify(s);
    if (box.dataset.sig !== sig) {
      const focused = box.contains(document.activeElement) && document.activeElement.textContent;
      box.dataset.sig = sig;
      box.replaceChildren(
        h('div.row', {}, h('div.grow', {},
          h('b', {}, running ? `Reading captions: ${num.format(pending)} to go` : s.state === 'blocked' ? 'YouTube asked us to stop for now' : `Paused with ${many(pending, 'video')} waiting`),
          h('div.small.soft', {}, s.message || (running ? [s.current?.title, s.eta > 60 && `${duration(s.eta)} left`].filter(Boolean).join(' · ') : 'Your place is saved.'))),
          h('button', {onclick: press(running ? 'pause' : 'resume')}, running ? 'Pause' : 'Resume'),
          h('button.plain', {onclick: act(async () => {
            if (await ask('Remove waiting videos?', `${many(pending, 'video')} without a transcript will leave your library. Finished ones stay.`, 'Remove')) { await send('queue/clear', 'POST'); await pollQueue(); }
          })}, 'Remove waiting')),
        h('div.bar', {}, h('i', {style: `width:${100 * done / (done + pending)}%`})));
      if (focused) [...box.querySelectorAll('button')].find(b => b.textContent === focused)?.focus();
    }
  }
  const sig = JSON.stringify(s.counts);
  if (lastCounts && sig !== lastCounts) onProgress?.();
  lastCounts = sig;
  queueTimer = setTimeout(pollQueue, pending && s.state === 'running' ? 1500 : 6000);
}

// ---- library ---------------------------------------------------------------

const filters = {source: '', q: '', status: '', sort: 'added'};

async function library() {
  let shown = 60;
  const grid = h('div.grid'), more = h('div', {style: 'margin-top:28px'}), summary = h('p.soft'), sources = h('div.sources'), exportRow = h('div.row');
  const query = () => new URLSearchParams(Object.entries(filters).filter(([, v]) => v));

  const links = h('textarea#links', {rows: 1, required: true, 'aria-label': 'YouTube links', placeholder: 'Paste a video, playlist or channel link',
    oninput: e => { e.target.style.height = 'auto'; e.target.style.height = e.target.scrollHeight + 4 + 'px'; },
    onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.target.form.requestSubmit(); } }});
  const limit = h('select#limit', {'aria-label': 'How many videos'}, [[10, 'Latest 10'], [25, 'Latest 25'], [100, 'Latest 100'], [500, 'Latest 500'], [0, 'Every video']].map(([v, t]) => h('option', {value: String(v), selected: v === 25}, t)));
  const tab = h('select#tab', {'aria-label': 'Which videos'}, [['videos', 'Videos'], ['shorts', 'Shorts'], ['streams', 'Live streams']].map(([v, t]) => h('option', {value: v}, t)));
  const file = h('input#oldfile', {type: 'file', accept: '.json', hidden: true, onchange: act(async () => {
    const f = file.files[0];
    file.value = '';
    if (!f) return;
    let items;
    try { items = JSON.parse(await f.text()); } catch { throw new Error('That file isn’t valid JSON.'); }
    if (!Array.isArray(items)) throw new Error('Choose a JSON file exported by this app.');
    const r = await send('import-file', 'POST', {name: f.name, items});
    toast(`Imported ${many(r.imported, 'transcript')} from ${many(r.found, 'video')}`);
    refresh();
  })});
  const submit = h('button.main', {type: 'submit'}, 'Get transcripts');
  const form = h('form.import', {onsubmit: act(async () => {
    const urls = links.value.split(/[\s,]+/).filter(Boolean);
    submit.textContent = 'Finding videos…';
    try {
      const r = await send('import', 'POST', {urls, limit: +limit.value, tab: tab.value});
      links.value = ''; links.style.height = '';
      if (r.errors.length) toast(r.errors[0]);
      else toast(r.added ? `Added ${many(r.added, 'video')}` : 'Already in your library');
      pollQueue();
      if (r.video_id) location.hash = '#/v/' + r.video_id; else refresh();
    } finally { submit.textContent = 'Get transcripts'; }
  })},
    h('h1', {}, 'Turn any YouTube video into material you can use'), links,
    h('div.row', {}, submit, h('span.soft', {}, 'For channels and playlists:'), limit, tab,
      h('button.plain', {type: 'button', onclick: () => file.click()}, 'Import an old JSON export'), file));

  async function loadSources() {
    const list = await get('sources');
    if (filters.source && !list.some(s => s.id === +filters.source)) filters.source = '';
    const pick = id => () => { filters.source = id; shown = 60; refresh(); };
    const item = (id, title, n) => h('li', {}, h('button', {'aria-pressed': String(String(filters.source) === String(id)), onclick: pick(id)}, h('span', {}, title), n != null && h('span.soft', {}, num.format(n))));
    const active = list.find(s => s.id === +filters.source);
    sources.replaceChildren(h('h2', {style: 'margin:0 0 10px 10px'}, 'Collections'), h('ul', {}, item('', 'Everything'), list.map(s => item(s.id, s.title, s.videos))),
      active ? h('button.plain.small', {style: 'color:var(--bad);margin-top:12px', onclick: act(async () => {
        if (await ask(`Delete “${active.title}”?`, `Its ${many(active.videos, 'video')} and transcripts will be deleted, except any you added on their own or that are in another collection. Saved items stay.`, 'Delete')) { await send('sources/' + active.id, 'DELETE'); filters.source = ''; refresh(); pollQueue(); }
      })}, 'Delete this collection') : '');
  }

  let run = 0;
  async function loadVideos() {
    const mine = ++run, pages = [];
    let total = 0;
    for (let o = 0; o < shown; o += 60) {
      const q = query(); q.set('offset', o);
      const r = await get('videos?' + q);
      total = r.total; pages.push(...r.videos);
      if (pages.length >= total) break;
    }
    if (mine !== run || !grid.isConnected && main.contains(form)) return;
    const filtered = filters.q || filters.status || filters.source;
    shelf.hidden = !total && !filtered;
    welcome.hidden = !shelf.hidden;
    summary.textContent = many(total, 'video');
    grid.replaceChildren(...pages.map(card));
    if (!total) grid.append(h('p.soft', {}, 'Nothing matches these filters.'));
    more.replaceChildren(pages.length < total ? h('button', {onclick: act(async () => { shown += 60; await loadVideos(); })}, 'Show more') : '');
    const q = query(); q.delete('sort');
    fill(exportRow, h('select#bulk', {'aria-label': 'Export these videos', onchange: e => { if (e.target.value) { q.set('format', e.target.value); location.href = '/api/export?' + q; e.target.value = ''; } }},
      [['', 'Export all shown…'], ['csv', 'Spreadsheet (CSV)'], ['json', 'Data (JSON)'], ['md', 'Notes (Markdown, zipped)'], ['txt', 'Plain text (zipped)']].map(([v, t]) => h('option', {value: v}, t))),
      filters.status === 'error' && total > 0 && h('button', {onclick: act(async () => { await send('queue/retry', 'POST'); filters.status = ''; await library(); pollQueue(); })}, 'Try all again'));
  }
  const refresh = () => Promise.all([loadSources(), loadVideos()]).catch(e => toast(e.message));

  const opts = (list, cur) => list.map(([v, t]) => h('option', {value: v, selected: v === cur}, t));
  const tools = h('div.row.tools', {},
    h('input.grow#filter', {type: 'search', placeholder: 'Filter by title or channel', 'aria-label': 'Filter by title or channel', value: filters.q, oninput: debounce(e => { filters.q = e.target.value; shown = 60; loadVideos(); })}),
    h('select#status', {'aria-label': 'Status', onchange: e => { filters.status = e.target.value; shown = 60; loadVideos(); }}, opts([['', 'Any status'], ['ok', 'Has transcript'], ['pending', 'Waiting'], ['none', 'No captions'], ['error', 'Failed']], filters.status)),
    h('select#sort', {'aria-label': 'Sort', onchange: e => { filters.sort = e.target.value; loadVideos(); }}, opts([['added', 'Newest added'], ['views', 'Most viewed'], ['long', 'Longest'], ['title', 'Title A–Z']], filters.sort)),
    exportRow);
  const shelf = h('div.shelf', {hidden: true}, sources, h('div', {}, tools, h('div', {style: 'margin-bottom:12px'}, summary), grid, more));
  const welcome = h('div.empty', {hidden: true}, h('h2', {}, 'Your library is empty'),
    h('p', {}, 'Paste a link above. You’ll get the full transcript with its best lines, numbers and questions already highlighted, suggested clips, and prompts to turn it into scripts and posts.'),
    h('p.soft', {}, 'You can paste several links at once, or a handle like @channelname.'));
  main.replaceChildren(form, shelf, welcome);
  onProgress = debounce(refresh, 300);
  await refresh();
}

function card(v) {
  const state = {pending: 'Waiting', none: v.error || 'No captions', error: 'Failed'}[v.status];
  return h('a.card', {href: '#/v/' + v.id},
    h('div.thumb', {}, h('img', {src: thumb(v.id), alt: '', loading: 'lazy', onerror: e => e.target.remove()}), v.duration ? h('span', {}, clock(v.duration)) : null),
    h('h3', {}, v.title),
    h('div.meta', {}, v.channel && h('span', {}, v.channel), v.views != null && h('span', {}, compact.format(v.views) + ' views'),
      state ? h('span', {class: v.status === 'error' ? 'bad' : ''}, state) : h('span', {}, v.langs.map(langName).join(', '))));
}

// ---- player ----------------------------------------------------------------

let ytApi;
const loadYT = () => ytApi ??= new Promise((ok, fail) => {
  window.onYouTubeIframeAPIReady = () => ok(window.YT);
  document.head.append(h('script', {src: 'https://www.youtube.com/iframe_api', onerror: () => { ytApi = null; fail(); }}));
  setTimeout(fail, 8000);
});

function makePlayer(id, onTime) {
  const box = h('div.player');
  let player, ready, timer;
  async function seek(t = 0) {
    if (!ready) {
      ready = (async () => {
        const YT = await loadYT(), slot = h('div');
        box.replaceChildren(slot);
        await new Promise(ok => {
          player = new YT.Player(slot, {host: 'https://www.youtube-nocookie.com', videoId: id, playerVars: {start: Math.floor(t), autoplay: 1, rel: 0, playsinline: 1, origin: location.origin},
            events: {onReady: ok, onError: () => toast('YouTube won’t play this video here. Use “Open on YouTube” instead.')}});
        });
        timer = setInterval(() => player.getPlayerState?.() === 1 && onTime(player.getCurrentTime()), 400);
      })();
      ready.catch(() => { ready = null; box.replaceChildren(poster()); toast('The YouTube player couldn’t load. Use “Open on YouTube” instead.'); });
    }
    try { await ready; } catch { return; }
    player.seekTo(t, true);
    player.playVideo();
  }
  const poster = () => h('button.poster', {onclick: () => seek(0), 'aria-label': 'Play video'}, h('img', {src: `https://i.ytimg.com/vi/${id}/hqdefault.jpg`, alt: '', onerror: e => e.target.remove()}), h('b', {}, 'Play'));
  box.append(poster());
  return {box, seek, stop: () => { clearInterval(timer); player?.destroy?.(); }};
}

// ---- video workspace -------------------------------------------------------

let cleanup = null;
const TAGS = {quote: ['Quotable lines', 'quotable line'], number: ['Numbers', 'number'], question: ['Questions', 'question']};
const saveTo = {project: ''};
const studio = {format: 'reel', language: 'same', notes: ''};

async function videoPage(id, params) {
  const lang = params.get('lang') || '';
  const v = await get(`videos/${id}?lang=${encodeURIComponent(lang)}`);
  const head = h('header', {}, h('h1', {}, v.title), h('div.meta', {},
    v.channel && h('span', {}, v.channel), v.duration && h('span', {}, clock(v.duration)), v.views != null && h('span', {}, compact.format(v.views) + ' views'),
    v.words && h('span', {}, num.format(v.words) + ' words'), h('a', {href: watch(id), target: '_blank', rel: 'noopener'}, 'Open on YouTube')));
  const remove = h('button.plain', {onclick: act(async () => {
    if (await ask('Delete this video?', 'Its transcript will be removed from your library. Saved items stay.', 'Delete')) { await send('videos/' + id, 'DELETE'); location.hash = '#/'; }
  })}, 'Delete');

  if (!v.passages) {
    const retry = h('button.main', {onclick: act(async () => { await send(`videos/${id}/retry`, 'POST'); await pollQueue(); await videoPage(id, params); })}, 'Try again');
    main.replaceChildren(h('div.stack', {}, head, v.status === 'pending'
      ? h('div.empty', {}, h('h2', {}, 'Getting the transcript…'), h('p.soft', {}, 'This page will fill in by itself.'), remove)
      : h('div.empty', {}, h('h2', {}, v.status === 'none' ? 'There’s no transcript to get' : 'This one didn’t work'), h('p', {}, v.error), h('div.row', {}, retry, remove))));
    onProgress = async () => { if ((await get('videos/' + id)).status !== v.status) route(); };
    if (v.status === 'pending') { const t = setInterval(() => onProgress?.().catch(() => {}), 2000); cleanup = () => clearInterval(t); }
    return;
  }

  const P = v.passages, timed = P.length && P[0].start != null;
  const spans = P.map(p => h('span', {class: 'p ' + (p.tag || ''), title: p.tag && TAGS[p.tag][1], onclick: () => { if (!String(getSelection())) timed && player.seek(p.start); }}, p.text));
  const text = h('div.text', {lang: v.lang});
  let para;
  P.forEach((p, i) => {
    if (p.para) { para = h('p'); text.append(h('div.para', {}, h('button', {disabled: !timed, 'aria-label': timed ? 'Play from ' + clock(p.start) : null, onclick: () => player.seek(p.start)}, clock(p.start)), para)); }
    para.append(spans[i], ' ');
  });
  let now = -1;
  const player = makePlayer(id, t => {
    let i = P.findIndex(p => p.end > t);
    if (i === now) return;
    spans[now]?.classList.remove('now'); spans[i]?.classList.add('now');
    now = i;
    if (follow.checked && spans[i] && innerWidth > 900) spans[i].scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth'});
  });
  cleanup = player.stop;
  const show = i => { spans[i].scrollIntoView({block: 'center'}); spans[i].classList.add('found'); setTimeout(() => spans[i].classList.remove('found'), 1800); };

  // Toolbar
  const n = t => P.filter(p => p.tag === t).length;
  const follow = h('input#follow', {type: 'checkbox', style: 'width:auto;min-height:0'});
  const found = h('span.soft.small', {'aria-live': 'polite'});
  let hits = [], at = -1;
  const find = h('input.grow#find', {type: 'search', placeholder: 'Find in this transcript', 'aria-label': 'Find in this transcript',
    oninput: e => { const q = e.target.value.trim().toLowerCase(); hits = q ? P.filter(p => p.text.toLowerCase().includes(q)).map(p => p.i) : []; at = -1; found.textContent = q ? (hits.length ? `${many(hits.length, 'match', 'matches')}. Press Enter to step through.` : 'No matches') : ''; },
    onkeydown: e => { if (e.key === 'Enter' && hits.length) { at = (at + (e.shiftKey ? -1 : 1) + hits.length) % hits.length; show(hits[at]); found.textContent = `${at + 1} of ${hits.length}`; } }});
  const plain = stamps => P.reduce((o, p) => o + (p.para ? (o ? '\n\n' : '') + (stamps && timed ? `[${clock(p.start)}] ` : '') : ' ') + p.text, '');
  const exporter = h('select#export', {'aria-label': 'Copy or download', onchange: async e => {
    const f = e.target.value; e.target.value = '';
    if (f === 'copy') copy(plain(false), 'Transcript copied');
    else if (f === 'stamps') copy(plain(true), 'Transcript copied');
    else if (f) location.href = `/api/videos/${id}/export?format=${f}&lang=${v.lang}`;
  }}, [['', 'Copy or download…'], ['copy', 'Copy text'], timed && ['stamps', 'Copy with timestamps'], ['txt', 'Text file'], ['md', 'Markdown with links'], timed && ['srt', 'Subtitles (SRT)'], timed && ['vtt', 'Subtitles (VTT)'], ['json', 'Data (JSON)']].filter(Boolean).map(([a, b]) => h('option', {value: a}, b)));
  const track = v.tracks.find(t => t.lang === v.lang);
  const bar = h('div.keys', {},
    h('div.row', {}, find, v.tracks.length > 1 && h('select#lang', {'aria-label': 'Transcript language', onchange: e => { location.hash = `#/v/${id}?lang=${e.target.value}`; }}, v.tracks.map(t => h('option', {value: t.lang, selected: t.lang === v.lang}, t.label))), exporter, remove),
    found,
    h('div.row', {}, Object.keys(TAGS).filter(n).map(t => h('button.key.' + t, {'aria-pressed': 'true', onclick: e => { const on = text.classList.toggle('off-' + t); e.currentTarget.setAttribute('aria-pressed', String(!on)); }}, `${TAGS[t][0]} ${n(t)}`)),
      timed && h('label.small', {style: 'display:flex;gap:8px;align-items:center;font-weight:400;margin-left:auto'}, follow, 'Follow along')),
    h('p.small.soft', {}, `${track.label}, ${track.auto ? 'automatic captions, so expect some misheard words' : 'captions written by a person'}`, !timed && '. Imported without timings: delete this video and add its link again to get them.'));

  // Side panel
  const panel = h('div.panel', {role: 'tabpanel', tabindex: 0});
  const save = (t, start, kind = 'transcript') => act(async () => {
    if (saveTo.project) { await send(`projects/${saveTo.project}/evidence`, 'POST', {video_id: id, lang: v.lang, text: t, start, kind}); toast('Added to your research'); }
    else { await send('saved', 'POST', {video_id: id, text: t, start}); toast('Saved'); }
  });
  const projects = await get('projects');
  if (!projects.some(p => String(p.id) === saveTo.project)) saveTo.project = '';
  const line = p => h('li.item', {}, h('p', {}, h('span', {class: p.tag, style: 'padding:.08em .15em;-webkit-box-decoration-break:clone;box-decoration-break:clone'}, p.text)),
    h('div.row', {}, h('button.plain', {onclick: () => { show(p.i); timed && player.seek(p.start); }}, timed ? 'Play ' + clock(p.start) : 'Show'), h('button.plain', {onclick: () => copy(p.text)}, 'Copy'), h('button.plain', {onclick: save(p.text, p.start)}, 'Save')));
  const group = (title, items) => items.length ? h('section', {}, h('h2', {}, title), h('ul', {}, items)) : null;

  const repeated = v.topics.filter(t => t.count > 1);
  const tabs = {
    Highlights: () => [
      h('p.small.soft', {}, 'Picked by quick word patterns, not AI. Use them as a starting point.'),
      projects.length ? h('label', {}, 'Save lines to', h('select#saveto', {onchange: e => saveTo.project = e.target.value}, h('option', {value: ''}, 'Saved page'), projects.map(p => h('option', {value: String(p.id), selected: String(p.id) === saveTo.project}, 'Research: ' + p.question)))) : null,
      repeated.length ? h('section', {}, h('h2', {style: 'margin-bottom:8px'}, 'Talked about most'), h('div.chips', {}, repeated.slice(0, 12).map(t => h('button', {onclick: () => { find.value = t.term; find.dispatchEvent(new Event('input')); if (hits.length) { at = 0; show(hits[0]); } }}, `${t.term} ${t.count}`)))) : null,
      group('Suggested clips', v.clips.map(c => h('li.item', {}, h('span.time', {}, `${clock(c.start)}–${clock(c.end)}, ${Math.round(c.end - c.start)} seconds`), h('p', {}, c.hook),
        h('div.row', {}, h('button.plain', {onclick: () => { show(c.from); player.seek(c.start); }}, 'Play'), h('button.plain', {onclick: () => copy(watch(id, c.start), 'Link copied')}, 'Copy link'), h('button.plain', {onclick: () => copy(c.text)}, 'Copy text'), h('button.plain', {onclick: save(c.text, c.start)}, 'Save'))))),
      ...Object.keys(TAGS).map(t => group(TAGS[t][0], P.filter(p => p.tag === t).slice(0, 40).map(line)))],
    Create: () => createPanel(v),
    Comments: () => commentsPanel(v, save),
    Details: () => {
      const box = h('div', {style: 'display:grid;gap:18px'}, h('p.soft', {}, 'Loading from YouTube…'));
      const load = act(async () => {
        try {
          const d = v.details ??= await send(`videos/${id}/details`, 'POST');
          const urls = [...new Set(d.description.match(/https?:\/\/[^\s)>\]]+/g) || [])];
          const sec = (t, copyText, ...kids) => h('section', {style: 'display:grid;gap:8px'}, h('div.row', {}, h('h2.grow', {}, t), h('button.plain', {onclick: () => copy(copyText)}, 'Copy')), ...kids);
          box.replaceChildren(...[
            h('p.soft', {}, [d.published && 'Published ' + new Date(d.published + 'T00:00').toLocaleDateString(undefined, {dateStyle: 'long'}), d.likes != null && compact.format(d.likes) + ' likes'].filter(Boolean).join(' · ')),
            d.chapters.length && sec('Chapters', d.chapters.map(c => `${clock(c.start)} ${c.title}`).join('\n'), h('ul', {}, d.chapters.map(c => h('li', {}, h('button.plain', {style: 'white-space:normal;text-align:left', onclick: () => player.seek(c.start)}, h('span.time', {}, clock(c.start)), ' ' + c.title))))),
            d.tags.length && sec('Tags', d.tags.join(', '), h('p', {}, d.tags.join(', '))),
            urls.length && sec('Links', urls.join('\n'), h('ul', {}, urls.map(u => h('li', {style: 'overflow-wrap:anywhere'}, h('a', {href: u, target: '_blank', rel: 'noopener noreferrer'}, u))))),
            sec('Description', d.description, h('p.desc', {}, d.description || 'No description.'))].filter(Boolean));
        } catch (e) { box.replaceChildren(h('p', {}, e.message), h('button', {onclick: load, style: 'justify-self:start'}, 'Try again')); }
      });
      load();
      return [h('a', {href: `https://i.ytimg.com/vi/${id}/maxresdefault.jpg`, target: '_blank', rel: 'noopener'}, 'Open full-size thumbnail'), box];
    },
  };
  const tabRow = h('div.tabs', {role: 'tablist'}, Object.keys(tabs).map(t => h('button', {role: 'tab', onclick: () => openTab(t)}, t)));
  const built = {};
  function openTab(t) {
    for (const b of tabRow.children) b.setAttribute('aria-selected', String(b.textContent === t));
    panel.setAttribute('aria-label', t);
    built[t] ??= h('div', {style: 'display:grid;gap:22px'}, tabs[t]());
    panel.replaceChildren(built[t]);
    panel.scrollTop = 0;
  }
  openTab(params.get('tab') === 'comments' ? 'Comments' : 'Highlights');
  main.replaceChildren(h('div.video', {}, head, h('article', {}, bar, text), h('aside.side', {'aria-label': 'Player and tools'}, player.box, tabRow, panel)));
  onProgress = null;
  if (params.has('t')) { const i = P.findIndex(p => p.end > +params.get('t')); if (i >= 0) requestAnimationFrame(() => show(i)); }
}

/** Stream a draft into a box. Resolves to {text, ok}; ok is false if it failed or stopped early. */
async function writeInto(out, path, body, doneText) {
  const draft = h('div.draft', {}), state = h('p.soft', {role: 'status'}, 'Claude is reading…');
  out.replaceChildren(state, draft);
  let buf = '', text = '', ok = false, error = 'The connection dropped before the draft was finished.';
  try {
    const reader = (await api(path, 'POST', body)).body.pipeThrough(new TextDecoderStream()).getReader();
    const handle = l => { const m = JSON.parse(l); if ('text' in m) { text += m.text; draft.textContent = text; state.textContent = 'Writing…'; } else if (m.error) error = m.error; else ok = true; };
    for (;;) { const {done, value} = await reader.read(); if (done) break; buf += value; const parts = buf.split('\n'); buf = parts.pop(); parts.filter(Boolean).forEach(handle); }
  } catch (e) { if (!text && e.message) error = e.message; }
  state.textContent = ok ? doneText : error;
  if (!ok) state.className = 'bad';
  if (!text) draft.remove();
  return {text, ok};
}

function commentsPanel(v, save) {
  const box = h('div', {style: 'display:grid;gap:16px'});
  const load = async refresh => {
    box.replaceChildren(h('p.soft', {role: 'status'}, 'Loading comments from YouTube…'));
    try {
      const all = await send(`videos/${v.id}/comments${refresh ? '?refresh=true' : ''}`, 'POST');
      const asks = all.filter(c => c.ask), rest = all.filter(c => !c.ask);
      const list = (title, items) => items.length ? h('section', {}, h('h2', {}, `${title} (${items.length})`), h('ul', {}, items.map(c => h('li.item', {}, h('p.desc', {}, c.text),
        h('div.row', {}, c.likes > 0 && h('span.small.soft', {style: 'margin-left:10px'}, many(c.likes, 'like')), h('button.plain', {onclick: () => copy(c.text)}, 'Copy'), h('button.plain', {onclick: save(c.text, null, 'comment')}, 'Save')))))) : null;
      fill(box, all.length ? h('p.small.soft', {}, `The top ${many(all.length, 'comment')}, without names.`) : h('p.soft', {}, 'No comments, or they’re turned off for this video.'),
        list('Questions and requests', asks), list('Other top comments', rest), h('div', {}, h('button', {onclick: () => load(true)}, 'Load again')));
    } catch (e) { box.replaceChildren(h('p', {}, e.message), h('div', {}, h('button', {onclick: () => load(refresh)}, 'Try again'))); }
  };
  load(false);
  return box;
}

function createPanel(v) {
  const box = h('div', {style: 'display:grid;gap:18px'});
  (async () => {
    const [formats, settings] = await Promise.all([get('formats'), get('settings')]);
    const out = h('div', {style: 'display:grid;gap:10px'});
    const notes = h('textarea#notes', {rows: 3, value: studio.notes, oninput: e => studio.notes = e.target.value});
    const optional = h('span.soft');
    const pick = id => { studio.format = id; for (const b of list.children) b.setAttribute('aria-pressed', String(b.dataset.id === id)); optional.textContent = id === 'custom' ? '' : ' (optional)'; notes.placeholder = id === 'custom' ? 'For example: five carousel ideas for beginners' : 'Audience, angle, length, what to avoid'; };
    const list = h('div.formats', {}, formats.map(f => h('button', {'data-id': f.id, onclick: () => pick(f.id)}, f.name, h('small', {}, f.about))));
    const body = () => ({video_id: v.id, lang: v.lang, format: studio.format, language: studio.language, notes: studio.notes});
    const copyPrompt = h('button', {class: settings.ai_ready ? '' : 'main', onclick: act(async () => { const {text} = await send('prompt', 'POST', body()); await copy(text, 'Prompt and transcript copied. Paste them into any AI chat.'); })}, 'Copy prompt');
    const write = settings.ai_ready && h('button.main', {onclick: act(async () => {
      const {text} = await writeInto(out, 'generate', body(), 'Saved to your Saved page');
      if (text) out.append(h('div', {}, h('button', {onclick: () => copy(text)}, 'Copy draft')));
    })}, 'Write with Claude');
    pick(studio.format);
    fill(box, list,
      h('label', {}, 'Write in', h('select#outlang', {onchange: e => studio.language = e.target.value}, [['same', 'Same as the video'], ['en', 'English'], ['hi', 'Hindi'], ['hinglish', 'Hinglish']].map(([a, b]) => h('option', {value: a, selected: a === studio.language}, b)))),
      h('label', {}, h('span', {}, 'What should it focus on?', optional), notes),
      h('div.row', {}, write, copyPrompt),
      settings.ai_ready ? null : h('p.small.soft', {}, 'Copy the prompt into ChatGPT, Claude or Gemini for free. To write drafts here instead, ', h('a', {href: '#/settings'}, 'add an Anthropic API key'), '.'),
      out);
  })().catch(e => box.replaceChildren(h('p.bad', {}, e.message)));
  return box;
}

// ---- research --------------------------------------------------------------

const scope = {source: ''};
const at = r => r.kind === 'comment' ? `#/v/${r.video_id}?tab=comments` : `#/v/${r.video_id}?lang=${r.lang || ''}${r.start != null ? '&t=' + r.start : ''}`;
const lift = n => n == null ? null : h('span.lift', {class: n >= 1.5 ? 'lift up' : 'lift', title: 'Views compared with this channel’s other videos from around the same time'}, `${n}×`);
const scopePicker = (sources, current, onpick) => h('select#scope', {'aria-label': 'Which videos', onchange: e => onpick(e.target.value)}, h('option', {value: ''}, 'All videos'), sources.map(s => h('option', {value: String(s.id), selected: String(s.id) === String(current)}, s.title)));

async function startProject(question) {
  const {id} = await send('projects', 'POST', {question, source_id: scope.source ? +scope.source : null});
  location.hash = '#/research/' + id;
}

const noComments = new Set();  // videos whose comments failed to load, tried last
const VIEWS = {'': 'Patterns', audience: 'Audience', watchlist: 'Watchlist', compare: 'Your channel'};
const ago = t => { const d = (Date.now() / 1000 - t) / 86400; return d < 1 / 24 ? 'just now' : d < 1 ? many(Math.floor(d * 24), 'hour') + ' ago' : d < 14 ? many(Math.floor(d), 'day') + ' ago' : new Date(t * 1000).toLocaleDateString(undefined, {dateStyle: 'medium'}); };
const topicBars = topics => {
  const most = Math.max(1, ...topics.map(t => t.videos));
  return h('ul.topics', {}, topics.map(t => h('li', {}, h('button', {title: 'Research this topic', onclick: act(() => startProject(`What do these videos say about ${t.term}?`))}, h('i', {style: `width:${100 * t.videos / most}%`}), h('span', {}, t.term), h('span', {}, t.videos), lift(t.lift)))));
};

/** What viewers ask for and agree with. */
async function audienceView(box, reload) {
  const d = await get('research/audience' + (scope.source ? '?source=' + scope.source : ''));
  const state = h('span.soft', {role: 'status'});
  const collect = h('button', {class: d.comments ? '' : 'main', onclick: act(async () => {
    let done = 0, failed = 0, inRow = 0, why = '';
    for (const id of d.next.toSorted((a, b) => noComments.has(a) - noComments.has(b))) {
      if (!collect.isConnected) return;
      state.textContent = `Reading comments: ${done} of ${d.next.length}`;
      try { await send(`videos/${id}/comments`, 'POST'); done++; inRow = 0; }
      catch (e) { noComments.add(id); failed++; why = e.message; if (++inRow === 3) break; }
    }
    if (failed) toast(done ? `Collected from ${many(done, 'video')}. ${many(failed, 'video')} didn’t load; try again later.` : why);
    if (collect.isConnected) await reload();
  })}, d.next.length === 1 ? 'Collect from 1 more video' : `Collect from ${d.next.length} more videos`);
  const list = (title, note, rows, none) => h('section', {}, h('h2', {}, title), h('p.small.soft', {}, note), rows.length ? h('ul', {}, rows.map(r => h('li.item', {}, h('p.desc', {}, r.text),
    h('p.small.soft', {}, r.likes > 0 && many(r.likes, 'like') + ' · ', h('a', {href: at(r)}, r.title)),
    h('div.row', {}, h('button.plain', {onclick: () => copy(r.text)}, 'Copy'), h('button.plain', {onclick: act(() => startProject(r.text.slice(0, 500)))}, 'Research this'))))) : h('p.item', {}, none));
  fill(box, h('div.row.wide', {}, d.next.length > 0 && collect, state, h('span.soft', {}, d.videos ? `Top comments from ${many(d.videos, 'video')} so far.` : 'Top comments show what viewers want next. Names aren’t kept.', d.next.length > 0 && ' Best performers go first.')),
    d.videos > 0 && [list('What viewers ask for', 'Questions and requests, most liked first.', d.asks, 'No questions or requests found yet.'), list('What viewers agree with', 'Other comments, most liked first.', d.liked, 'Nothing here yet.')]);
}

/** New uploads from channels the person follows. */
async function watchlistView(box, reload, sources) {
  const d = await get('research/watchlist'), can = sources.filter(s => s.kind === 'channel' || s.kind === 'playlist');
  const info = new Map(d.sources.map(s => [s.id, s]));
  const check = act(async () => {
    let added = 0, failed = '';
    for (const s of d.sources) { try { added += (await send(`sources/${s.id}/check`, 'POST')).added; } catch (e) { failed = `${s.title}: ${e.message}`; } }
    toast(failed || (added ? `Found ${many(added, 'new video')}` : 'Nothing new'));
    pollQueue();
    if (box.isConnected) await reload();
  });
  fill(box, h('section', {}, h('div.row', {}, h('h2.grow', {}, 'New in the last 3 weeks'), d.sources.length > 0 && h('button', {onclick: check}, 'Check now')),
      d.videos.length ? h('ul', {}, d.videos.map(v => h('li.stand', {}, lift(v.lift) ?? h('span'), h('div', {}, h('a', {href: '#/v/' + v.id}, h('h3', {}, v.title)),
        h('p.small.soft', {}, [v.channel, ago(v.published), v.views != null && compact.format(v.views) + ' views', v.gain != null && `gaining ${compact.format(v.gain)} a day`].filter(Boolean).join(' · ')))))) : h('p.item', {}, d.sources.length ? 'No recent uploads yet. Press “Check now” to look.' : 'Choose channels to watch and their new uploads appear here, with transcripts.')),
    h('section', {}, h('h2', {}, 'Channels to watch'), h('p.small.soft', {}, 'Checked every 6 hours while Transcraper is open.'),
      can.length ? h('ul', {}, can.map(s => h('li.item', {}, h('label.check', {}, h('input', {type: 'checkbox', checked: !!s.watch, onchange: act(async e => { await send('sources/' + s.id, 'PUT', {watch: e.target.checked}); await reload(); })}), s.title),
        info.has(s.id) && h('p.small', {class: info.get(s.id).check_error ? 'small bad' : 'small soft'}, info.get(s.id).check_error || (info.get(s.id).checked ? 'Checked ' + ago(info.get(s.id).checked) : 'Not checked yet'))))) : h('p.item', {}, 'Add a channel in your ', h('a', {href: '#/'}, 'library'), ' first.')));
}

/** Topics other channels cover, against the person's own. */
async function compareView(box, reload, sources) {
  const d = await get('research/compare'), mine = sources.find(s => s.mine);
  const picker = h('label', {}, 'Which collection is your channel?', h('select#mine', {onchange: async e => {
    try { for (const s of sources) if (!!s.mine !== (String(s.id) === e.target.value)) await send('sources/' + s.id, 'PUT', {mine: !s.mine}); await reload(); } catch (err) { toast(err.message); }
  }}, h('option', {value: ''}, 'Choose…'), sources.map(s => h('option', {value: String(s.id), selected: s === mine}, s.title))));
  const list = (title, note, topics, none) => h('section', {}, h('h2', {}, title), h('p.small.soft', {}, note), topics.length ? topicBars(topics) : h('p.item', {}, none));
  fill(box, h('div.wide', {style: 'display:grid;gap:10px;justify-items:start'}, picker,
      !mine ? h('p.soft', {}, 'Collect your own channel and at least one other in the library, then choose yours here.')
        : !d.others ? h('p.soft', {}, 'Now collect another channel in your library to compare with.')
        : h('p.soft', {}, `Your ${many(d.transcripts, 'transcript')} against ${many(d.others, 'video')} from others. A topic counts as covered if any of your collected transcripts mentions it.`)),
    mine && d.others > 0 && [list('You haven’t covered', 'Topics at least two of their videos return to, best performing first.', d.gaps, 'Nothing stands out. Collect more of their videos for a fuller picture.'),
      list('You both cover', 'Their results on topics you already mention.', d.shared, 'No shared topics yet.')]);
}

async function researchPage(params) {
  const view = VIEWS[params?.get('view')] ? params.get('view') : '';
  let [sources, projects] = await Promise.all([get('sources'), get('projects')]);
  if (!sources.some(s => String(s.id) === scope.source)) scope.source = '';
  const q = h('input.grow#question', {required: true, minlength: 3, maxlength: 500, placeholder: 'What do you want to find out?', 'aria-label': 'Research question'});
  const form = h('form.import', {onsubmit: act(() => startProject(q.value))}, h('h1', {}, 'Ask a question across all your videos'),
    h('div.row.ask', {}, q, h('button.main', {type: 'submit'}, 'Start research')));
  const board = h('div.patterns');
  const list = projects.length ? h('section', {style: 'margin-bottom:48px'}, h('h2', {}, 'Your research'), h('ul', {}, projects.map(p => h('li.item', {}, h('a', {href: '#/research/' + p.id}, h('h3', {}, p.question)),
    h('p.small.soft', {}, [p.evidence ? `${many(p.evidence, 'piece')} of evidence from ${many(p.videos, 'video')}` : 'No evidence yet', p.has_brief && 'brief written'].filter(Boolean).join(' · ')))))) : null;
  const load = async () => {
    summary.textContent = '';
    const other = {audience: audienceView, watchlist: watchlistView, compare: compareView}[view];
    if (other) return other(board, async () => { sources = await get('sources'); await load(); }, sources);
    const d = await get('research/patterns' + (scope.source ? '?source=' + scope.source : ''));
    summary.textContent = `${many(d.transcripts, 'transcript')} from ${many(d.videos, 'video')}`;
    const explore = text => h('button.plain', {onclick: act(() => startProject(text))}, 'Research this');
    const row = (r, body) => h('li.item', {}, body, h('p.small.soft', {}, lift(r.lift), ' ', h('a', {href: at(r)}, r.title)), h('div.row', {}, h('button.plain', {onclick: () => copy(r.text)}, 'Copy'), explore(r.text.slice(0, 500))));
    const block = (title, note, items, none) => h('section', {}, h('h2', {}, title), h('p.small.soft', {}, note), items.length ? h('ul', {}, items.slice(0, 6), items.length > 6 && h('li', {style: 'padding-top:10px'}, h('button', {onclick: e => { const ul = e.target.closest('ul'); e.target.closest('li').remove(); ul.append(...items.slice(6)); }}, `Show ${items.length - 6} more`))) : h('p.item', {}, none));
    if (!d.transcripts) return fill(board, h('div.empty', {}, h('h2', {}, 'Nothing to compare yet'), h('p', {}, 'Collect a channel or playlist and its patterns will appear here.'), h('a.btn', {href: '#/'}, 'Add videos')));
    fill(board,
      block('Videos that beat the channel’s usual', 'Views against the channel’s other videos from around the same time, when dates are known.', d.standouts.map(v => h('li.stand', {}, lift(v.lift), h('div', {}, h('a', {href: '#/v/' + v.id}, h('h3', {}, v.title)), h('p.small.soft', {}, `${compact.format(v.views)} views`)))),
        d.comparable ? 'No video is far above the usual here.' : 'Collect at least 5 videos from one channel to compare views.'),
      h('section', {}, h('h2', {}, 'Topics that keep coming up'), h('p.small.soft', {}, 'How many videos repeat each one, and their typical views where there’s enough to compare.'),
        d.topics.length ? topicBars(d.topics) : h('p.item', {}, 'No topic repeats across two videos yet.')),
      block('How the strongest videos open', 'First words, best-performing videos first.', d.openings.map(r => row(r, h('p', {lang: r.lang}, r.text))), 'No openings yet.'),
      block('Questions asked', 'Each one could be a video or post of your own.', d.questions.map(r => row(r, h('p', {lang: r.lang}, h('span.hl.question', {}, r.text)))), 'No questions found.'),
      block('Numbers to check', 'Verify these before you repeat them.', d.numbers.map(r => row(r, h('p', {lang: r.lang}, h('span.hl.number', {}, r.text)))), 'No numbers found.'));
  };
  const summary = h('span.soft');
  main.replaceChildren(h('div', {}, form, list, h('nav.tabs', {'aria-label': 'Research views', style: 'margin-bottom:22px'}, Object.entries(VIEWS).map(([k, t]) => h('a', {href: '#/research' + (k && '?view=' + k), 'aria-current': k === view ? 'page' : null}, t))),
    !['watchlist', 'compare'].includes(view) && h('div.row', {style: 'margin-bottom:24px'}, h('span', {}, 'Showing'), scopePicker(sources, scope.source, act(async v => { scope.source = $('#scope').value; await load(); })), summary), board));
  await load();
}

/** Draft text with [3] turned into links to the moment cited. */
function cited(text, refs) {
  return h('div.draft', {}, text.split(/(\[\d{1,3}\])/).map(part => {
    const r = /^\[\d+\]$/.test(part) && refs[+part.slice(1, -1) - 1];
    return r ? h('a.cite', {href: at(r), title: `${r.title}${r.start != null ? ', ' + clock(r.start) : ''}`}, part) : part;
  }));
}

async function projectPage(id) {
  const [p, sources, settings] = await Promise.all([get('projects/' + id), get('sources'), get('settings')]);
  const pinned = new Map(p.evidence.map(e => [e.video_id + e.text, e.id]));
  const results = h('div'), evidence = h('div'), brief = h('div', {style: 'display:grid;gap:12px'});
  const count = h('span.soft');

  // Find
  const q = h('input.grow#find', {type: 'search', value: p.question, 'aria-label': 'Find evidence'});
  const kind = h('select#kind', {'aria-label': 'Where to look', onchange: () => look().catch(e => toast(e.message))}, h('option', {value: 'transcript'}, 'In transcripts'), h('option', {value: 'comment'}, 'In comments'));
  const look = async () => {
    const r = await get(`research/find?kind=${kind.value}&q=${encodeURIComponent(q.value)}${p.source_id ? '&source=' + p.source_id : ''}`);
    const words = r.terms.filter(t => t.length > 1).map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const split = words.length ? new RegExp(`(?<![\\p{L}\\p{M}\\p{N}])((?:${words.join('|')})[\\p{L}\\p{M}]*)`, 'giu') : null;
    fill(results, h('p.small.soft', {style: 'margin-top:10px'}, r.results.length ? `${many(r.results.length, kind.value === 'comment' ? 'comment' : 'passage')} matching ${r.meaning ? 'your words or their meaning' : r.terms.slice(0, 8).join(', ')}` : kind.value === 'comment' ? 'No collected comments match. Collect more under Research, Audience.' : 'Nothing matches. Try the words a speaker would use.'),
      h('ul', {}, r.results.map(x => {
        const key = x.video_id + x.text, has = () => pinned.has(key);
        const pin = h('button', {onclick: act(async () => {
          if (has()) await send('evidence/' + pinned.get(key), 'DELETE'); else await send(`projects/${id}/evidence`, 'POST', {video_id: x.video_id, lang: x.lang, start: x.start, text: x.text, kind: x.kind});
          await reload();
        })});
        pin.dataset.key = key;
        return h('li.item', {}, h('p.small.soft', {}, h('a', {href: at(x)}, x.title), x.start != null && ' · ' + clock(x.start), x.likes > 0 && ' · ' + many(x.likes, 'like')), h('p', {lang: x.lang}, split ? x.text.split(split).map((s, i) => i % 2 ? h('mark', {}, s) : s) : x.text), h('div', {}, pin));
      })));
    label();
  };
  const label = () => { for (const b of results.querySelectorAll('[data-key]')) b.textContent = pinned.has(b.dataset.key) ? 'Remove from evidence' : 'Add to evidence'; };

  // Evidence
  const drawEvidence = () => {
    count.textContent = p.evidence.length ? `${p.evidence.length} from ${many(new Set(p.evidence.map(e => e.video_id)).size, 'video')}` : '';
    fill(evidence, p.evidence.length ? h('ul', {}, p.evidence.map(e => h('li.item', {}, h('p.small.soft', {}, h('a', {href: at(e)}, e.video_title), e.start != null && ' · ' + clock(e.start), e.kind === 'comment' && ' · viewer comment'), h('p', {lang: e.lang}, e.text),
      h('textarea', {id: 'note' + e.id, rows: 1, 'aria-label': 'Your note', placeholder: 'Why does this matter?', value: e.note, onchange: ev => send('evidence/' + e.id, 'PUT', {note: ev.target.value}).then(() => { e.note = ev.target.value; }, err => toast(err.message))}),
      h('div.row', {}, h('button.plain', {onclick: () => copy(e.text)}, 'Copy'), h('button.plain', {onclick: act(async () => { if (!e.note || await ask('Remove this evidence?', 'Your note on it will be deleted too.', 'Remove')) { await send('evidence/' + e.id, 'DELETE'); await reload(); } })}, 'Remove'))))) : h('p.soft', {style: 'padding-block:10px'}, 'Add passages that help answer your question. You can also send lines here from any video page.'));
  };
  const reload = async () => {
    p.evidence = (await get('projects/' + id)).evidence;
    pinned.clear(); p.evidence.forEach(e => pinned.set(e.video_id + e.text, e.id));
    drawEvidence(); label();
  };

  // Brief
  const lang = h('select#brieflang', {'aria-label': 'Brief language'}, [['en', 'In English'], ['hi', 'In Hindi'], ['hinglish', 'In Hinglish']].map(([a, b]) => h('option', {value: a}, b)));
  const copyPrompt = h('button', {class: settings.ai_ready ? '' : 'main', onclick: act(async () => copy((await send(`projects/${id}/prompt`, 'POST', {language: lang.value})).text, 'Prompt and evidence copied. Paste them into any AI chat.'))}, 'Copy prompt');
  const out = h('div', {style: 'display:grid;gap:10px'});
  const showBrief = () => p.brief && fill(out, cited(p.brief, p.refs), h('div', {}, h('button', {onclick: () => copy(p.brief)}, 'Copy brief')));
  const write = settings.ai_ready && h('button.main', {onclick: act(async () => {
    if (p.brief && !await ask('Write a new brief?', 'It replaces the current one when it’s finished.', 'Write new')) return;
    const {ok} = await writeInto(out, `projects/${id}/brief`, {language: lang.value}, 'Saved');
    if (ok) { const n = await get('projects/' + id); p.brief = n.brief; p.refs = n.refs; write.textContent = 'Write again'; showBrief(); }
  })}, p.brief ? 'Write again' : 'Write with Claude');
  fill(brief, h('p.soft', {}, 'Uses your evidence first, then the best matching passages, with a link behind every citation.'), h('div.row', {}, write, copyPrompt, lang),
    !settings.ai_ready && h('p.small.soft', {}, 'The prompt works in any AI chat for free. To write briefs here, ', h('a', {href: '#/settings'}, 'add an Anthropic API key'), '.'), out);
  showBrief();

  const title = h('textarea.question#title', {rows: 1, value: p.question, maxlength: 500, 'aria-label': 'Research question',
    oninput: e => fit(e.target), onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); } },
    onchange: async e => { const t = e.target.value.trim(); if (t.length < 3) { e.target.value = p.question; fit(e.target); return toast('A question needs at least 3 characters.'); } try { await send('projects/' + id, 'PUT', {question: t}); p.question = t; } catch (err) { toast(err.message); } }});
  const fit = el => { el.style.height = 'auto'; el.style.height = el.scrollHeight + 2 + 'px'; };
  drawEvidence();
  main.replaceChildren(h('div', {}, h('a.soft', {href: '#/research'}, 'All research'), title,
    h('div.row', {style: 'margin-bottom:28px'}, scopePicker(sources, p.source_id, async v => { try { await send('projects/' + id, 'PUT', {source_id: v ? +v : null}); p.source_id = v ? +v : null; await look(); } catch (e) { toast(e.message); } }),
      h('a.btn', {href: `/api/projects/${id}/export`}, 'Download as Markdown'),
      h('button.plain', {onclick: act(async () => { if (await ask('Delete this research?', 'Its evidence, notes and brief will be deleted. Videos stay in your library.', 'Delete')) { await send('projects/' + id, 'DELETE'); location.hash = '#/research'; } })}, 'Delete')),
    h('div.console', {}, h('section', {}, h('h2', {}, 'Find evidence'), h('form', {style: 'margin-top:10px', onsubmit: act(look)}, h('div.row', {}, q, kind, h('button', {type: 'submit'}, 'Find'))), results),
      h('div.bench', {}, h('section', {}, h('div.row', {}, h('h2', {}, 'Evidence'), count), evidence),
        h('section', {}, h('h2', {style: 'margin-bottom:10px'}, 'Notes'), h('textarea#notes', {rows: 5, 'aria-label': 'Notes', placeholder: 'What you’re thinking so far', value: p.notes, oninput: debounce(e => send('projects/' + id, 'PUT', {notes: e.target.value}).catch(err => toast(err.message)), 500)})),
        h('section', {}, h('h2', {style: 'margin-bottom:10px'}, 'Brief'), brief)))));
  fit(title);
  await look();
}

// ---- search ----------------------------------------------------------------

async function searchPage(params) {
  const results = h('div'), q = params.get('q') || '';
  const box = h('input#q', {type: 'search', value: q, 'aria-label': 'Search every transcript', placeholder: 'A word or exact phrase, in any language'});
  main.replaceChildren(h('div.stack', {}, h('h1', {}, 'Search every transcript'),
    h('form', {onsubmit: e => { e.preventDefault(); location.hash = '#/search?q=' + encodeURIComponent(box.value.trim()); }}, h('div.row', {}, h('div.grow', {}, box), h('button.main', {}, 'Search'))), results));
  if (!q) { box.focus(); return; }
  const found = await get('search?q=' + encodeURIComponent(q));
  if (!found.length) return results.append(h('p.soft', {}, `Nobody says “${q}” in your library. Try a shorter phrase.`));
  results.append(h('p.soft', {}, `Found in ${many(found.length, 'transcript')}${found.length === 60 ? ' (first 60 shown)' : ''}`),
    ...found.map(v => h('section.hit', {}, h('h2', {}, h('a', {href: `#/v/${v.id}?lang=${v.lang}`}, v.title)), h('p.small.soft', {}, [v.channel, many(v.count, 'mention')].filter(Boolean).join(' · ')),
      v.hits.map(m => h('a.line', {href: `#/v/${v.id}?lang=${v.lang}${m.start != null ? '&t=' + m.start : ''}`}, h('span.soft.small', {}, clock(m.start)), h('span', {lang: v.lang}, m.before, h('mark', {}, m.match), m.after))))));
}

// ---- saved -----------------------------------------------------------------

async function savedPage() {
  const [items, formats] = await Promise.all([get('saved'), get('formats')]);
  const name = Object.fromEntries(formats.map(f => [f.id, f.name]));
  const item = s => {
    const text = h('div', {class: s.kind === 'draft' ? 'draft' : 'desc'}, s.text);
    const edit = h('button.plain', {onclick: act(async () => {
      const editing = text.contentEditable === 'plaintext-only';
      if (editing) {
        const t = text.innerText.trim();
        if (!t) throw new Error('Write something, or delete the item instead.');
        await send('saved/' + s.id, 'PUT', {text: t}); s.text = t; toast('Changes saved');
      }
      text.contentEditable = editing ? 'false' : 'plaintext-only';
      edit.textContent = editing ? 'Edit' : 'Save changes';
      if (!editing) text.focus();
    })}, 'Edit');
    const li = h('li.item', {}, h('p.small.soft', {}, s.kind === 'draft' ? h('b', {}, name[s.format] || 'Draft') : h('b', {}, 'Line'), ' from ', h('a', {href: `#/v/${s.video_id}${s.start != null ? '?t=' + s.start : ''}`}, s.video_title)), text,
      h('div.row', {}, h('button.plain', {onclick: () => copy(s.text)}, 'Copy'), edit, h('button.plain', {onclick: act(async () => { if (s.kind !== 'draft' || await ask('Delete this draft?', 'You can’t undo this.', 'Delete')) { await send('saved/' + s.id, 'DELETE'); li.remove(); toast('Deleted'); } })}, 'Delete')));
    return li;
  };
  main.replaceChildren(h('h1', {style: 'margin-bottom:24px'}, 'Saved'), items.length ? h('ul.lists', {}, items.map(item))
    : h('div.empty', {}, h('h2', {}, 'Nothing saved yet'), h('p', {}, 'Open a video and press Save on any line or clip you like. Drafts written with Claude land here too.')));
}

// ---- settings --------------------------------------------------------------

async function settingsPage() {
  const s = await get('settings');
  const secret = (id, label, note, has, placeholder) => {
    const input = h('input', {id, type: 'password', autocomplete: 'off', placeholder: has ? 'Saved. Type to replace it.' : placeholder});
    return h('div', {style: 'display:grid;gap:6px'}, h('label', {}, label, h('span.soft.small', {}, note), input),
      has && h('button.plain.small', {type: 'button', style: 'justify-self:start;margin-left:-10px', onclick: act(async () => { await send('settings', 'PUT', {[id]: ''}); toast('Removed'); settingsPage(); })}, 'Remove saved value'));
  };
  const form = h('form', {onsubmit: act(async () => {
    const f = form.elements, body = {languages: f.languages.value.split(','), delay: +f.delay.value, voice: f.voice.value, model: f.model.value};
    if (s.meaning.installed) body.meaning = f.meaning.checked;
    for (const k of ['anthropic_api_key', 'proxy_url']) if (f[k].value.trim()) body[k] = f[k].value.trim();
    await send('settings', 'PUT', body);
    toast('Settings saved');
    settingsPage();
  })},
    h('h2', {}, 'Content'),
    h('label', {}, 'Your voice', h('span.soft.small', {}, 'Who you make content for and how you sound. Added to every prompt.'), h('textarea#voice', {rows: 4, value: s.voice, placeholder: 'For example: I teach productivity to students in India. Friendly, direct, short sentences.'})),
    secret('anthropic_api_key', 'Anthropic API key', 'Only needed to write drafts inside this app. Usage is billed by Anthropic. The key stays on this computer.', s.has_key, 'sk-ant-…'),
    h('label', {}, 'Claude model', h('select#model', {}, Object.entries(s.models).map(([k, t]) => h('option', {value: k, selected: k === s.model}, t)))),
    h('h2', {style: 'margin-top:12px'}, 'Research'),
    h('div', {style: 'display:grid;gap:6px'}, h('label.check', {}, h('input#meaning', {type: 'checkbox', checked: s.meaning.enabled, disabled: !s.meaning.installed}), 'Search by meaning'),
      h('p.small.soft', {}, 'Finds the same idea in different words, and across Hindi and English. Runs on this computer after a one-time 240 MB download.'),
      !s.meaning.installed ? h('p.small', {}, 'To add it, run ', h('code', {}, 'pip install -r requirements-meaning.txt'), ' and restart Transcraper.')
        : s.meaning.error ? h('p.small.bad', {}, s.meaning.error)
        : s.meaning.enabled && h('p.small', {}, s.meaning.done < s.meaning.total ? `Preparing your library: ${num.format(s.meaning.done)} of ${num.format(s.meaning.total)} passages ready. Reopen this page to update.` : `Ready for ${many(s.meaning.total, 'passage')}.`)),
    h('h2', {style: 'margin-top:12px'}, 'Transcripts'),
    h('label', {}, 'Languages to collect', h('span.soft.small', {}, 'Codes in order of preference, such as en, hi, ta, es. If a video has none of them, you get its original language.'), h('input#languages', {value: s.languages.join(', ')})),
    h('label', {}, 'Seconds between videos', h('span.soft.small', {}, 'YouTube blocks fast downloading. Use 5 or more for very large channels.'), h('input#delay', {type: 'number', min: 1, max: 60, step: .5, value: String(s.delay), style: 'width:120px'})),
    secret('proxy_url', 'Proxy', 'Optional. Helps when YouTube blocks your network.', s.has_proxy, 'http://user:password@host:port'),
    h('div', {}, h('button.main', {type: 'submit'}, 'Save settings')));
  main.replaceChildren(h('div.stack', {}, h('h1', {}, 'Settings'), form));
}

// ---- routing ---------------------------------------------------------------

async function route() {
  cleanup?.(); cleanup = null; onProgress = null;
  const [path, qs] = (location.hash.slice(1) || '/').split('?'), params = new URLSearchParams(qs);
  const section = path.startsWith('/v/') ? '/' : path.startsWith('/research/') ? '/research' : path;
  for (const a of document.querySelectorAll('.top nav a')) a.hash === '#' + section ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  document.title = {'/research': 'Research', '/search': 'Search', '/saved': 'Saved', '/settings': 'Settings'}[path]?.concat(' · Transcraper') || 'Transcraper';
  scrollTo(0, 0);
  try {
    if (path.startsWith('/v/')) { await videoPage(path.slice(3), params); document.title = ($('h1')?.textContent || 'Video') + ' · Transcraper'; }
    else if (path.startsWith('/research/')) { await projectPage(path.slice(10)); document.title = 'Research · Transcraper'; }
    else await ({'/research': researchPage, '/search': searchPage, '/saved': savedPage, '/settings': settingsPage}[path] || library)(params);
  } catch (e) {
    main.replaceChildren(h('div.empty', {}, h('h2', {}, 'This page couldn’t open'), h('p', {}, e.message), h('a.btn', {href: '#/'}, 'Back to the library')));
  }
}
addEventListener('hashchange', route);
route();
pollQueue();
