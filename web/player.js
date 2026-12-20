'use strict';
/* The Music page and the player bar. Plays the user's own files (library.py, musicapi.py) through the browser's
   audio element and Web Audio: equalizer, level bars, volume. The bar and the <audio> live outside #view, so the
   music goes on while the rest of the page is redrawn. Tags come from files and are untrusted text, like
   everything else: only textContent, through el(). Uses el, t, api, toast, tip, store, S, songs, clock of app.js. */

// --- Pixel icons: one path per icon, every # is a square -----------------------------------------------

const ART = {
  play: ['#........', '###......', '#####....', '#######..', '#########', '#######..', '#####....', '###......', '#........'],
  pause: ['###...###', '###...###', '###...###', '###...###', '###...###', '###...###', '###...###', '###...###', '###...###'],
  next: ['#......##', '###....##', '#####..##', '#########', '#########', '#########', '#####..##', '###....##', '#......##'],
  shuffle: ['.........#.', '###....####', '...#..#..#.', '....##.....', '....##.....', '...#..#..#.', '###....####', '.........#.'],
  repeat: ['......#....', '......##...', '.########..', '#.....##..#', '#.....#...#', '#...#.....#', '#..##.....#', '..########.', '...##......', '....#......'],
  heart: ['..##...##..', '.####.####.', '###########', '###########', '.#########.', '..#######..', '...#####...', '....###....', '.....#.....'],
  heartOff: ['..##...##..', '.#..#.#..#.', '#....#....#', '#.........#', '.#.......#.', '..#.....#..', '...#...#...', '....#.#....', '.....#.....'],
  lyrics: ['###########', '...........', '#######....', '...........', '##########.', '...........', '#####......', '...........', '########...'],
  queue: ['#....######', '##.........', '###..######', '##.........', '#....######', '...........', '.....######', '...........', '.....######'],
  sliders: ['.#...#...#.', '.#...#...#.', '###..#...#.', '.#...#..###', '.#..###..#.', '.#...#...#.', '.#...#...#.', '.#...#...#.', '.#...#...#.'],
  loud: ['....#......', '...##...#..', '#####.#..#.', '#####..#.#.', '#####..#.#.', '#####.#..#.', '...##...#..', '....#......'],
  mute: ['....#......', '...##......', '#####.#...#', '#####..###.', '#####..###.', '#####.#...#', '...##......', '....#......'],
  more: ['##..##..##', '##..##..##'],
  close: ['##...##', '.##.##.', '..###..', '..###..', '.##.##.', '##...##'],
  device: ['########', '#......#', '#.####.#', '#.####.#', '#......#', '#..##..#', '#.#..#.#', '#..##..#', '#......#', '########'],
  note: ['...######', '...######', '...#....#', '...#....#', '...#....#', '.###..###', '####.####', '####.####', '.##...##.'],
};

function icon(name, scale = 2) {
  const flip = name === 'prev', rows = ART[flip ? 'next' : name], wide = rows[0].length;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', rows.map((row, y) => [...row].map((cell, x) =>
    cell === '#' ? `M${flip ? wide - 1 - x : x} ${y}h1v1h-1z` : '').join('')).join(''));
  for (const [key, value] of Object.entries({ viewBox: `0 0 ${wide} ${rows.length}`, width: wide * scale,
    height: rows.length * scale, fill: 'currentColor', 'shape-rendering': 'crispEdges', 'aria-hidden': 'true' })) svg.setAttribute(key, value);
  svg.append(path);
  return svg;
}
const iconButton = (name, text, onclick, extra) => el('button', { class: 'ico', type: 'button', title: text, 'aria-label': text,
  onclick, ...extra }, icon(name));

// --- State -----------------------------------------------------------------------------------------

const BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
const PRESETS = [['eqFlat', [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]], ['eqBass', [6, 6, 4, 2, 0, 0, 0, 0, 0, 0]],
  ['eqTreble', [0, 0, 0, 0, 0, 1, 2, 4, 6, 6]], ['eqVoice', [-3, -2, 0, 2, 4, 4, 3, 2, 0, -1]],
  ['eqRock', [5, 4, 2, 0, -1, 0, 2, 3, 4, 4]], ['eqDance', [6, 5, 2, 0, -2, -1, 1, 3, 4, 3]],
  ['eqQuiet', [5, 4, 2, 0, 0, 0, 0, 2, 4, 5]]];
const saved = (() => { try { return JSON.parse(store.get('player')) || {}; } catch { return {}; } })();
const P = {
  data: null, byId: new Map(), ready: null,
  // queue = the order of playing; plain = the same entries in the list's own order, for switching shuffle off
  queue: [], plain: [], place: -1, failed: 0,
  shuffle: saved.shuffle === true, repeat: ['off', 'all', 'one'].includes(saved.repeat) ? saved.repeat : 'off',
  volume: saved.volume >= 0 && saved.volume <= 1 ? saved.volume : 0.8, muted: false,
  eq: { on: !!(saved.eq && saved.eq.on), gains: BANDS.map((_, i) => {
    const gain = Number(saved.eq && saved.eq.gains && saved.eq.gains[i]);
    return Number.isFinite(gain) ? Math.max(-12, Math.min(12, gain)) : 0;
  }) },
  sheet: null, lyrics: null, search: '', sort: 'artist', graph: null, device: null,
  from: '', here: '',   // where the queue was started, and the open page: 'artist/…', 'album/…', 'list/…', 'mix/…' or ''
  at: 0, heard: 0,      // seconds of this song that really sounded; -1 = this play is already counted
};
const audio = new Audio();
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const current = () => P.byId.get(P.queue[P.place]?.id);
const coverUrl = song => `/cover/${song.id}?k=${P.data.key}`;

function keep() {
  if (S.state && S.state.demo) return;   // the demo leaves the user's own queue and volume alone
  store.set('player', JSON.stringify({ shuffle: P.shuffle, repeat: P.repeat, volume: P.volume, eq: P.eq, time: audio.currentTime || 0, from: P.from,
    // shortcut: a queue longer than 2,000 songs is not remembered after closing the page
    ...(P.queue.length <= 2000 && { queue: P.queue.map(entry => entry.id), place: P.place,
      ...(P.shuffle && { plain: order() }) }) }));
}
/* The order before shuffling, as places in the queue: the same song may be there twice. */
function order() {
  const places = new Map(P.queue.map((entry, i) => [entry, i]));
  return P.plain.map(entry => places.get(entry));
}
addEventListener('pagehide', keep);

function loadMusic() {
  const mine = P.loading = readMusic(() => P.loading === mine);
  return mine;
}
async function readMusic(newest) {
  const found = await api('music');
  if (!newest()) return P.loading;   // asked again meanwhile (the demo was started): that answer counts, not this one
  P.data = found;
  P.byId = new Map(P.data.tracks.map(song => [song.id, song]));
  // Songs that left the library leave the queue too; when it was the one playing, the next one waits in its place.
  const now = P.queue[P.place], before = P.place, here = entry => P.byId.has(entry.id);
  if (P.queue.every(here)) return;
  P.queue = P.queue.filter(here); P.plain = P.plain.filter(here);
  P.place = P.queue.indexOf(now);
  if (now && P.place < 0) { audio.pause(); load(Math.min(before, P.queue.length - 1)); }
}

// --- Sound -----------------------------------------------------------------------------------------

/* file -> room for the boost -> ten bands -> level meter -> volume -> speakers. Built at the first press of
   Play: browsers keep an audio context silent until the user does something. */
function wires() {
  if (P.graph) { if (P.graph.context.state !== 'running') P.graph.context.resume(); return; }
  const context = new AudioContext();
  const room = context.createGain(), meter = context.createAnalyser(), volume = context.createGain();
  const bands = BANDS.map((frequency, i) => {
    const band = context.createBiquadFilter();
    band.type = i === 0 ? 'lowshelf' : i === BANDS.length - 1 ? 'highshelf' : 'peaking';
    band.frequency.value = frequency;
    band.Q.value = 1.4;   // one octave wide
    return band;
  });
  meter.fftSize = 4096;
  meter.smoothingTimeConstant = 0.75;
  [context.createMediaElementSource(audio), room, ...bands, meter, volume, context.destination]
    .reduce((from, to) => { from.connect(to); return to; });
  P.graph = { context, room, bands, meter, volume };
  setVolume();
  setEqualizer();
  context.resume();
}

function setVolume() {
  if (!P.graph) return;
  const level = P.muted ? 0 : P.volume ** 2;   // squared: the ear hears the lower half of a straight scale as loud
  P.graph.volume.gain.setTargetAtTime(level, P.graph.context.currentTime, 0.02);
}

function setEqualizer() {
  if (!P.graph) return;
  const { context, bands, room } = P.graph;
  bands.forEach((band, i) => { band.gain.value = P.eq.on ? P.eq.gains[i] : 0; });
  // Boosted bands overlap: take the highest point of the whole curve off the input, or loud songs crackle.
  const at = Float32Array.from({ length: 96 }, (_, i) => 20 * 1000 ** (i / 95)), total = new Float32Array(96).fill(1);
  const size = new Float32Array(96), phase = new Float32Array(96);
  for (const band of bands) {
    band.getFrequencyResponse(at, size, phase);
    size.forEach((value, i) => { if (Number.isFinite(value)) total[i] *= value; });
  }
  room.gain.setTargetAtTime(1 / Math.max(1, ...total), context.currentTime, 0.02);
}

// --- Queue -----------------------------------------------------------------------------------------

function mix(list) {   // Fisher-Yates
  for (let i = list.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [list[i], list[j]] = [list[j], list[i]];
  }
  return list;
}

/* Play these songs from `start`; start null = from the beginning, or from anywhere when shuffle is on. */
function playList(ids, start, from = '') {
  P.plain = ids.map(id => ({ id }));
  if (!P.plain.length) return;
  P.from = from;
  P.failed = 0;
  const first = P.plain[start ?? (P.shuffle ? Math.floor(Math.random() * ids.length) : 0)];
  P.queue = P.shuffle ? [first, ...mix(P.plain.filter(entry => entry !== first))] : [...P.plain];
  playAt(P.queue.indexOf(first));
}

function load(place) {
  P.place = place;
  const song = current();
  P.lyrics = null; P.at = P.heard = 0;
  if (song) audio.src = `/media/${song.id}?k=${P.data.key}`;
  drawBar();
  return song;
}

function playAt(place) {
  if (!load(place)) return;
  wires();
  audio.play().catch(() => { /* a newer press won, or the file cannot play: the error event says it */ });
  keep();
}

function toggle() {
  if (!current()) return;
  if (!audio.paused) { audio.pause(); return; }
  wires();
  audio.play().catch(() => {});
}

function step(direction, ended) {
  if (ended && P.repeat === 'one') { audio.currentTime = P.at = P.heard = 0; audio.play().catch(() => {}); return; }
  if (direction < 0 && (audio.currentTime > 3 || P.place === 0)) { audio.currentTime = 0; return; }
  if (P.queue[P.place + direction]) { playAt(P.place + direction); return; }
  if (P.repeat !== 'off' && P.queue.length) {
    if (P.shuffle) mix(P.queue);
    playAt(0);
  } else if (ended) { load(0); keep(); }   // the end of the list: ready to start again, silent
}

function setShuffle() {
  const now = P.queue[P.place];
  P.shuffle = !P.shuffle;
  P.queue = P.shuffle ? [...P.queue.slice(0, P.place + 1), ...mix(P.queue.slice(P.place + 1))] : [...P.plain];
  P.place = P.queue.indexOf(now);
  keep(); drawBar();
}

function enqueue(id, next) {
  if (!P.queue.length) { playList([id], 0); return; }
  const entry = { id };
  if (next) {
    P.plain.splice(P.plain.indexOf(P.queue[P.place]) + 1, 0, entry);
    P.queue.splice(P.place + 1, 0, entry);
  } else { P.plain.push(entry); P.queue.push(entry); }
  keep(); drawBar();
  toast(next ? t('plNextDone') : t('plQueued'));
}

function dequeue(entry) {
  const place = P.queue.indexOf(entry);
  P.queue.splice(place, 1);
  P.plain.splice(P.plain.indexOf(entry), 1);
  if (place < P.place) P.place -= 1;
  keep(); drawBar();
}

/* A play counts once 30 seconds of the song have sounded, or half of a song shorter than a minute. */
function hear() {
  const passed = audio.currentTime - P.at, song = current();
  P.at = audio.currentTime;
  if (!song || audio.paused || P.heard < 0) return;
  if (passed > 0 && passed < 2) P.heard += passed;   // a bigger step is a jump to another place
  if (P.heard < Math.min(30, (size(song) || 60) / 2)) return;
  P.heard = -1;
  // never worth a message: the music goes on, only this one play is missing from the history
  api('music/played', { song: song.id, from: P.from }).then(history => {
    const first = !P.data.history.recent.length;
    P.data.history = history;
    if (first && document.querySelector('.home-tiles')) drawMusic();   // Home was waiting for the first song
  }, () => {});
}

audio.addEventListener('ended', () => step(1, true));
audio.addEventListener('playing', () => { P.failed = 0; });
audio.addEventListener('error', () => {
  const song = current();
  if (!song) return;
  toast(t('plCannot', { title: song.title }), true);
  P.failed += 1;
  if (P.failed >= Math.min(P.queue.length, 20)) return;   // never round in circles
  if (P.queue[P.place + 1]) playAt(P.place + 1); else if (P.repeat !== 'off') playAt(0);
});
for (const event of ['play', 'pause']) audio.addEventListener(event, () => { drawPlaying(); bars(); });
audio.addEventListener('timeupdate', () => { hear(); drawTime(); followLyrics(); });
audio.addEventListener('durationchange', drawTime);
setInterval(() => { if (!audio.paused) keep(); }, 5000);

if ('mediaSession' in navigator) {   // the keyboard's media keys, headphones, the lock screen
  for (const [name, act] of [['play', toggle], ['pause', toggle], ['nexttrack', () => step(1)], ['previoustrack', () => step(-1)],
    ['seekto', event => { audio.currentTime = event.seekTime; }]]) {
    try { navigator.mediaSession.setActionHandler(name, act); } catch { /* an action this browser does not know */ }
  }
}

// --- Player bar ------------------------------------------------------------------------------------

const size = song => Number.isFinite(audio.duration) && audio.duration ? audio.duration : song ? song.seconds : 0;
function paint(range) {   // the filled part of a slider
  range.style.setProperty('--at', `${100 * (range.value - range.min) / (range.max - range.min || 1)}%`);
}
const coverBox = (song, kind) => el('span', { class: 'cover ' + kind },
  song && song.cover ? el('img', { src: coverUrl(song), alt: '', loading: 'lazy', onerror() { this.replaceWith(icon('note')); } }) : icon('note'));
const isLiked = id => P.data.playlists.some(list => list.id === 'liked' && list.ids.includes(id));
const REPEAT = { off: ['all', 'plRepeatOff'], all: ['one', 'plRepeatAll'], one: ['off', 'plRepeatOne'] };
const repeatText = () => P.repeat === 'off' ? t('plRepeatOff') : P.repeat === 'all' ? t('plRepeatAll') : t('plRepeatOne');

const modeButtons = () => [
  iconButton('shuffle', t('plShuffle'), setShuffle, { 'aria-pressed': String(P.shuffle) }),
  iconButton('repeat', repeatText(), () => { P.repeat = REPEAT[P.repeat][0]; keep(); drawBar(); },
    { 'aria-pressed': String(P.repeat !== 'off'), 'data-one': P.repeat === 'one' ? '1' : null })];
function volumeBox() {
  const range = el('input', { type: 'range', class: 'slider', min: 0, max: 100, value: Math.round(P.volume * 100), 'aria-label': t('plVolume'),
    oninput() { P.volume = range.value / 100; P.muted = false; setVolume(); paint(range); button.replaceChildren(icon('loud')); }, onchange: keep });
  const button = iconButton(P.muted ? 'mute' : 'loud', t('plMute'), () => {
    P.muted = !P.muted; setVolume(); button.replaceChildren(icon(P.muted ? 'mute' : 'loud'));
  });
  paint(range);
  return el('span', { class: 'volume' }, button, range);
}

function drawBar() {
  const bar = document.getElementById('player'), song = current();
  const held = bar.contains(document.activeElement) && document.activeElement.getAttribute('aria-label');
  bar.hidden = !song;
  document.body.classList.toggle('has-player', !!song);
  if (!song) { P.sheet = null; drawSheet(); return; }
  const seek = el('input', { type: 'range', class: 'slider', id: 'seek', min: 0, max: 1, value: 0, step: 1, 'aria-label': t('plSeek'),
    oninput() { seek.dataset.held = '1'; paint(seek); document.getElementById('time-now').textContent = clock(Number(seek.value)); },
    onchange() { delete seek.dataset.held; audio.currentTime = Number(seek.value); } });
  const tab = (name, art, text) => iconButton(art, text, () => { P.sheet = P.sheet === name ? null : name; drawBar(); },
    { 'aria-pressed': String(P.sheet === name) });
  bar.setAttribute('aria-label', t('player'));
  bar.replaceChildren(
    el('div', { class: 'now' },
      el('button', { class: 'now-song', type: 'button', title: t('plOpen'), onclick() { P.sheet = P.sheet ? null : 'lyrics'; drawBar(); } },
        coverBox(song, 'small'), el('span', { class: 'song-text' }, el('b', { text: song.title }), el('i', { text: song.artist || t('plUnknown') }))),
      heart(song)),
    el('div', { class: 'deck' },
      el('div', { class: 'keys' }, el('span', { class: 'modes' }, modeButtons()[0]), iconButton('prev', t('plPrev'), () => step(-1)),
        iconButton('play', t('plPlay'), toggle, { id: 'play' }), iconButton('next', t('plNext'), () => step(1)),
        el('span', { class: 'modes' }, modeButtons()[1])),
      el('div', { class: 'seek' }, el('span', { id: 'time-now' }), seek, el('span', { id: 'time-all' }))),
    el('div', { class: 'tools' }, tab('lyrics', 'lyrics', t('plLyrics')), tab('queue', 'queue', t('plQueue')),
      tab('equalizer', 'sliders', t('plEqualizer')), volumeBox()));
  if (held) [...bar.querySelectorAll('[aria-label]')].find(node => node.getAttribute('aria-label') === held)?.focus();
  if ('mediaSession' in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: song.title, artist: song.artist, album: song.album,
      artwork: song.cover ? [{ src: location.origin + coverUrl(song) }] : [] });
  }
  drawTime(); drawPlaying(); drawSheet();
}

function heart(song) {
  const on = isLiked(song.id);
  return iconButton(on ? 'heart' : 'heartOff', on ? t('plUnlike') : t('plLike'), async event => {
    const held = event.currentTarget, liked = P.data.playlists.find(list => list.id === 'liked');
    if (!await changeList('liked', on ? { remove: liked.ids.indexOf(song.id), song: song.id } : { add: [song.id] })) return;
    document.querySelectorAll(`[data-heart="${song.id}"]`).forEach(old => {   // in the bar and in every list on the page
      const fresh = heart(song);
      old.replaceWith(fresh);
      if (old === held) fresh.focus();
    });
  }, { class: 'ico heart', 'data-heart': song.id, 'aria-pressed': String(on) });
}

function drawTime() {
  const seek = document.getElementById('seek'), song = current();
  if (!seek || seek.dataset.held) return;
  seek.max = Math.max(1, Math.floor(size(song)));
  seek.value = Math.floor(audio.currentTime || 0);
  seek.setAttribute('aria-valuetext', clock(audio.currentTime || 0));
  paint(seek);
  document.getElementById('time-now').textContent = clock(Math.floor(audio.currentTime || 0));
  document.getElementById('time-all').textContent = clock(Math.floor(size(song)));
}

function drawPlaying() {   // the play button, and the mark on the playing song in any list on the page
  const button = document.getElementById('play');
  if (button) {
    button.replaceChildren(icon(audio.paused ? 'play' : 'pause'));
    button.title = audio.paused ? t('plPlay') : t('plPause');
    button.setAttribute('aria-label', button.title);
  }
  const id = current()?.id;
  document.querySelectorAll('[data-song]').forEach(row => {
    row.classList.toggle('now-playing', row.dataset.song === id);
    row.classList.toggle('moving', row.dataset.song === id && !audio.paused);
  });
  document.querySelectorAll('[data-from]').forEach(box => {
    const on = !!id && box.dataset.from === P.from, go = box.querySelector('.go');
    box.classList.toggle('now-playing', on);
    box.classList.toggle('moving', on && !audio.paused);
    go.replaceChildren(icon(on && !audio.paused ? 'pause' : 'play'));
    go.title = `${on && !audio.paused ? t('plPause') : t('plPlay')}: ${go.dataset.name}`;
    go.setAttribute('aria-label', go.title);
  });
}

// --- The sheet over the page: lyrics, queue, equalizer ------------------------------------------------

function drawSheet() {
  const box = document.getElementById('sheet'), song = current();
  document.body.classList.toggle('has-sheet', !!P.sheet);
  if (!P.sheet || !song) { box.hidden = true; box.replaceChildren(); return; }
  const tabs = [['lyrics', t('plLyrics')], ['queue', t('plQueue')], ['equalizer', t('plEqualizer')]];
  const body = el('div', { class: 'sheet-body', id: 'sheet-body' });
  const scroll = box.dataset.tab === P.sheet ? document.getElementById('sheet-body')?.scrollTop : 0;
  box.dataset.tab = P.sheet;
  box.hidden = false;
  box.setAttribute('aria-label', t('player'));
  box.replaceChildren(
    el('div', { class: 'sheet-side' }, coverBox(song, 'large'),
      el('canvas', { class: 'bars', id: 'bars', width: 264, height: 96, 'aria-hidden': 'true' }),
      el('span', { class: 'song-text' }, el('b', { text: song.title }), el('i', { text: [song.artist, song.album].filter(Boolean).join(' · ') })),
      el('div', { class: 'phone-only' }, modeButtons(), volumeBox())),
    el('div', { class: 'sheet-main' },
      el('div', { class: 'sheet-tabs' }, tabs.map(([name, text]) => el('button', { class: 'chip', type: 'button', text,
        'aria-pressed': String(P.sheet === name), onclick() { P.sheet = name; drawBar(); } })),
        iconButton('close', t('plClose'), () => { P.sheet = null; drawBar(); })),
      body));
  if (P.sheet === 'lyrics') drawLyrics(body); else if (P.sheet === 'queue') drawQueue(body); else drawEqualizer(body);
  if (scroll) body.scrollTop = scroll;
  bars();
}
document.addEventListener('keydown', event => {
  if (document.querySelector('dialog[open]')) return;
  if (event.key === 'Escape' && P.sheet) { P.sheet = null; drawBar(); }
  if (event.key === ' ' && current() && !event.target.closest('input, textarea, button, a, select, summary')) { event.preventDefault(); toggle(); }
});

/* Level bars: 24 columns of squares, low sounds on the left. Drawn only while they can be seen and something plays. */
function bars() {
  const canvas = document.getElementById('bars');
  if (!canvas || calm.matches || bars.running) return;
  const brush = canvas.getContext('2d'), style = getComputedStyle(canvas);
  const colours = [style.getPropertyValue('--violet'), style.getPropertyValue('--orange'), style.getPropertyValue('--pink')];
  const levels = P.graph && new Uint8Array(P.graph.meter.frequencyBinCount);
  const heights = new Array(24).fill(0);
  bars.running = true;
  (function frame() {
    let alive = !audio.paused;
    if (!canvas.isConnected) { bars.running = false; bars(); return; }   // the sheet was redrawn: go on in the new one
    if (levels) P.graph.meter.getByteFrequencyData(levels);
    brush.clearRect(0, 0, canvas.width, canvas.height);
    for (let i = 0; i < 24; i += 1) {
      const bin = value => Math.round(value / (P.graph ? P.graph.context.sampleRate / P.graph.meter.fftSize : 1));
      const from = 40 * 400 ** (i / 24), to = 40 * 400 ** ((i + 1) / 24);   // 40 Hz to 16 kHz in equal musical steps
      const loud = levels ? Math.max(...levels.subarray(bin(from), Math.max(bin(from) + 1, bin(to)))) : 0;
      const wanted = audio.paused ? 0 : Math.round(loud / 255 * 12);
      heights[i] = Math.max(wanted, heights[i] - 1);
      alive ||= heights[i] > 0;
      for (let y = 0; y < Math.max(1, heights[i]); y += 1) {
        brush.fillStyle = colours[y < 6 ? 0 : y < 10 ? 1 : 2];
        brush.fillRect(i * 11, canvas.height - (y + 1) * 8, 9, 6);
      }
    }
    if (alive) setTimeout(() => requestAnimationFrame(frame), 33); else bars.running = false;   // 30 pictures a second are enough
  }());
}

async function drawLyrics(box) {
  const song = current();
  const online = el('label', { class: 'songbase-switch' }, el('input', { type: 'checkbox', checked: P.data.online, async onchange() {
    try {
      P.data.online = (await api('music/settings', { lyrics: this.checked })).online;
      P.lyrics = null; drawSheet();
    } catch (error) { this.checked = P.data.online; toast(error.message, true); }
  } }), ' ', t('lyOnline'));
  const foot = el('div', { class: 'lyrics-foot' }, online, el('p', { class: 'hint', text: t('lyOnlineHint') }));
  if (!P.lyrics || P.lyrics.id !== song.id) {
    box.replaceChildren(el('p', { class: 'hint', text: t('loading') }));
    let found;
    try { found = await api('music/lyrics/' + song.id); } catch (error) { found = { lines: [], from: '', error: error.message }; }
    if (!box.isConnected || current()?.id !== song.id) return;
    P.lyrics = { id: song.id, ...found };
  }
  const { lines, from, error } = P.lyrics;
  if (!lines.length) {
    box.replaceChildren(tip('shrug', error || t('lyNone'), error || t('lyNone')), foot);
    return;
  }
  box.replaceChildren(el('div', { class: 'lyrics', id: 'lyrics' }, lines.map(({ at, text }) => at == null ? el('p', { text: text || '\u00a0' })
    : el('button', { type: 'button', 'data-at': at, text: text || '♪', onclick() { audio.currentTime = at; if (audio.paused) toggle(); } }))),
    el('p', { class: 'hint', text: from === 'lrclib' ? t('lyFromSite') : t('lyFromFile') }), foot);
  box.onwheel = box.ontouchmove = () => { P.handScroll = Date.now(); };
  followLyrics(true);
}

function followLyrics(jump) {
  const box = document.getElementById('lyrics');
  if (!box || !box.firstElementChild?.dataset.at) return;
  const lines = [...box.children];
  const now = lines.findLastIndex(line => Number(line.dataset.at) <= audio.currentTime + 0.2);
  if (lines[now]?.classList.contains('now') && jump !== true) return;
  lines.forEach((line, i) => { line.classList.toggle('now', i === now); line.classList.toggle('past', i < now); });
  if (now < 0 || Date.now() - (P.handScroll || 0) < 4000) return;   // the user is reading another place
  const body = document.getElementById('sheet-body');
  body.scrollTo({ top: lines[now].offsetTop - body.clientHeight / 3, behavior: calm.matches || jump === true ? 'auto' : 'smooth' });
}

function drawQueue(box) {
  const first = Math.max(0, P.place), shown = P.queue.slice(first, first + 200);
  box.replaceChildren(el('div', { class: 'queue' }, shown.map((entry, i) => {
    const song = P.byId.get(entry.id);
    return song && el('div', { class: 'song', 'data-song': i ? null : song.id },
      el('button', { class: 'song-main', type: 'button', onclick: () => playAt(P.queue.indexOf(entry)) }, coverBox(song, 'small'),
        el('span', { class: 'song-text' }, el('b', { text: song.title }), el('i', { text: song.artist || t('plUnknown') }))),
      i > 0 && iconButton('close', t('plRemoveQueue'), () => dequeue(entry)));
  }).filter(Boolean)),
  el('p', { class: 'hint', text: t('plQueueLeft', { songs: songs(Math.max(0, P.queue.length - first - 1)) }) }));
  drawPlaying();
}

function drawEqualizer(box) {
  const changed = () => { setEqualizer(); keep(); };
  const same = gains => gains.every((gain, i) => gain === P.eq.gains[i]);
  const chips = PRESETS.map(([name, gains]) => el('button', { class: 'chip', type: 'button', text: t(name), 'aria-pressed': String(same(gains)),
    onclick() { P.eq.gains = [...gains]; P.eq.on = true; changed(); drawSheet(); } }));
  const sliders = BANDS.map((frequency, i) => {
    const name = frequency < 1000 ? String(frequency) : `${frequency / 1000}k`;
    const value = el('output', { text: String(P.eq.gains[i]) });
    const range = el('input', { type: 'range', class: 'slider tall', min: -12, max: 12, step: 1, value: P.eq.gains[i],
      'aria-label': t('eqBand', { band: frequency }), oninput() {
        P.eq.gains[i] = Number(range.value); P.eq.on = box.querySelector('.eq-on').checked = true;
        value.textContent = range.value; paint(range); setEqualizer();
        chips.forEach((chip, n) => chip.setAttribute('aria-pressed', String(same(PRESETS[n][1]))));
      }, onchange: keep });
    paint(range);
    return el('label', { class: 'band' }, value, range, el('span', { text: name }));
  });
  box.replaceChildren(el('div', { class: 'equalizer' },
    el('label', { class: 'songbase-switch' }, el('input', { type: 'checkbox', class: 'eq-on', checked: P.eq.on,
      onchange() { P.eq.on = this.checked; changed(); } }), ' ', t('eqOn')),
    el('div', { class: 'chips' }, chips), el('div', { class: 'bands' }, sliders), el('p', { class: 'hint', text: t('eqHint') })));
}

// --- The Music page ----------------------------------------------------------------------------------

const plain = text => String(text).normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
const collator = () => new Intl.Collator(lang, { numeric: true, sensitivity: 'base' });
const lead = song => song.album_artist || song.artist;
const albumKey = song => `${song.album}\n${lead(song)}`;
const listName = list => list.id === 'liked' ? t('likedSongs') : list.name;
const inAlbum = (a, b) => a.disc - b.disc || a.number - b.number || collator().compare(a.title, b.title);
function longTime(list) {
  const minutes = Math.round(list.reduce((sum, song) => sum + song.seconds, 0) / 60);
  return minutes < 60 ? t('plMinutes', { m: minutes }) : t('plHours', { h: Math.floor(minutes / 60), m: minutes % 60 });
}
function groups(key) {   // Map: key -> songs, in the order of the names
  const order = collator(), found = new Map();
  for (const song of P.data.tracks) if (key(song)) found.set(key(song), [...(found.get(key(song)) || []), song]);
  return new Map([...found].sort((a, b) => order.compare(a[0], b[0])));
}

async function changeList(id, change) {
  try {
    P.data.playlists = (await api('music/lists' + (id ? '/' + id : ''), change)).playlists;
    if (location.hash.startsWith('#/music/list')) drawMusic();
    return true;
  } catch (error) { toast(error.message, true); return false; }
}

function openDialog(...kids) {
  const dialog = document.getElementById('confirm');
  dialog.replaceChildren(...kids.flat().filter(Boolean));
  if (!dialog.open) dialog.showModal();
  return dialog;
}
const closeDialog = () => document.getElementById('confirm').close();
const dialogButton = (text, act, kind = 'ghost') => el('button', { class: 'btn ' + kind, type: 'button', text, onclick: act });

function nameDialog(title, value, done) {
  const input = el('input', { class: 'link-input', type: 'text', maxlength: 120, value, 'aria-label': t('plName') });
  openDialog(el('h2', { text: title }), el('form', { class: 'name-form', async onsubmit(event) {
    event.preventDefault();
    if (input.value.trim() && await done(input.value)) closeDialog();
  } }, input, el('div', { class: 'dialog-actions' }, dialogButton(t('cancel'), closeDialog),
    el('button', { class: 'btn primary', type: 'submit', text: t('plSave') }))));
  input.focus(); input.select();
}

function songMenu(song, list, place) {
  const act = run => () => { closeDialog(); run(); };
  openDialog(el('h3', { class: 'own-name', text: song.title }), el('div', { class: 'menu' },
    dialogButton(t('plPlayNext'), act(() => enqueue(song.id, true))), dialogButton(t('plAddQueue'), act(() => enqueue(song.id, false))),
    list && dialogButton(t('plRemoveFrom'), act(() => changeList(list.id, { remove: place, song: song.id }))),
    el('span', { class: 'field-label', text: t('plAddTo') }),
    P.data.playlists.filter(other => other.id !== 'liked' && other !== list).map(other => el('button', { class: 'chip own-name', type: 'button', text: other.name,
      onclick: act(async () => { if (await changeList(other.id, { add: [song.id] })) toast(t('plAdded', { name: other.name })); }) })),
    dialogButton(t('plNewList'), () => nameDialog(t('plNewList'), '', name => changeList('', { name, add: [song.id] })))),
  el('div', { class: 'dialog-actions' }, dialogButton(t('cancel'), closeDialog)));
}

/* Rows are added 150 at a time while the user scrolls: a library of 10,000 songs opens at once. */
function songRows(list, { playlist = null, places = null, numbers = false } = {}) {
  const box = el('div', { class: 'rows songs' }), ids = list.map(song => song.id);
  let count = 0;
  const more = (wanted = 150) => {
    box.append(...list.slice(count, count + wanted).map((song, i) => {
      const place = count + i;
      return el('div', { class: 'song', 'data-song': song.id },
        el('button', { class: 'song-main', type: 'button', onclick: () => playList(ids, place, P.here) },
          numbers ? el('span', { class: 'num', text: song.number || count + i + 1 }) : coverBox(song, 'small'),
          el('span', { class: 'level', 'aria-hidden': 'true' }, el('i'), el('i'), el('i')),
          el('span', { class: 'song-text' }, el('b', { text: song.title }), el('i', { text: song.artist || t('plUnknown') })),
          el('span', { class: 'song-album', text: numbers ? '' : song.album }), el('span', { class: 'song-time', text: song.seconds ? clock(song.seconds) : '' })),
        heart(song), iconButton('more', t('plMore'), () => songMenu(song, playlist, places ? places[place] : place)));
    }));
    count += wanted;
    drawPlaying();
    if (count < list.length) watch.observe(box.lastElementChild);
  };
  const watch = new IntersectionObserver(seen => seen.forEach(entry => {
    if (entry.isIntersecting) { watch.unobserve(entry.target); more(); }
  }), { rootMargin: '600px' });
  more(Math.max(150, P.least || 0));
  return box;
}

function listActions(list, name) {
  return el('div', { class: 'list-actions' },
    el('button', { class: 'btn primary', type: 'button', disabled: !list.length, onclick() { playList(list.map(song => song.id), null, P.here); } }, icon('play'), t('plPlay')),
    el('button', { class: 'btn ghost', type: 'button', disabled: !list.length, onclick() {
      P.shuffle = true; playList(list.map(song => song.id), null, P.here);
    } }, icon('shuffle'), t('plShuffle')),
    el('button', { class: 'btn ghost', type: 'button', disabled: !list.length, onclick: () => exportDialog(list, name) }, icon('device'), t('mpCopy')));
}

const head = (title, list, own) => el('header', { class: 'plan-head' }, el('h1', { class: own ? 'own-name' : 'pixel-name', text: title }),
  el('p', { class: 'route', text: `${songs(list.length)} · ${longTime(list)}` }));

function inPage(href, kind, ...kids) {
  const link = el('a', { class: kind, href: '#' }, kids);
  link.setAttribute('href', href);   // always a place in this page (see the calls)
  return link;
}
const card = (href, art, title, text) => inPage(href, 'music-card', art, title && el('b', { text: title }), el('i', { text }));

// --- Home: what was listened to, and mixes made from it --------------------------------------------------

/* Artists, the most played first; those never played follow, the ones with the most songs first. */
function topArtists() {
  const found = new Map();
  for (const song of P.data.tracks) {
    if (!lead(song)) continue;
    const artist = found.get(lead(song)) || { name: lead(song), list: [], plays: 0 };
    artist.list.push(song); artist.plays += P.data.history.plays[song.id] || 0;
    found.set(lead(song), artist);
  }
  return [...found.values()].sort((a, b) => b.plays - a.plays || b.list.length - a.list.length);
}

/* Up to four lists of 50 songs: the artists are dealt out like cards, the favourites first, at most ten songs of
   each. Made once a day, so a mix is the same list when it is opened, played and copied to a player. */
function mixes() {
  const made = [new Date().toDateString(), P.data.tracks.length, S.state.demo].join();
  if (P.mixes && P.mixes.made === made) return P.mixes.lists;
  let kept = null;
  try { kept = !S.state.demo && JSON.parse(store.get('mixes')); } catch { /* made again below */ }
  if (!kept || kept.made !== made) {
    const artists = topArtists(), lists = Array.from({ length: Math.min(4, Math.floor(artists.length / 2)) }, () => []);
    artists.forEach(({ list }, i) => {
      const one = lists[i % lists.length];
      if (one) one.push(...mix([...list]).slice(0, Math.min(10, 50 - one.length)));
    });
    kept = { made, lists: lists.map(mix).map(list => list.map(song => song.id)) };
    if (!S.state.demo) store.set('mixes', JSON.stringify(kept));
    if (P.from.startsWith('mix/')) P.from = '';   // the queue is yesterday's mix, not the new one with the same number
  }
  P.mixes = kept;
  return kept.lists;
}

/* What is behind 'artist/…', 'album/…', 'list/…' or 'mix/…': its name and songs, or null when there is nothing (left). */
function behind(from) {
  const kind = from.split('/', 1)[0], key = from.slice(kind.length + 1), { playlists, tracks, history } = P.data;
  const those = test => tracks.filter(test).sort(inAlbum), known = ids => ids.map(id => P.byId.get(id)).filter(Boolean);
  let name = key, list = [], ours = false;
  if (kind === 'artist') list = those(song => lead(song) === key);
  if (kind === 'album') { name = key.split('\n')[0]; list = those(song => albumKey(song) === key); }
  if (kind === 'list') {
    const found = playlists.find(one => one.id === key);
    if (found) { name = listName(found); ours = key === 'liked'; list = known(found.ids); }
  }
  if (kind === 'mix') {
    name = key === 'top' ? t('hmTop') : t('hmMix', { n: key }); ours = true;
    list = key === 'top' ? known(Object.keys(history.plays).sort((a, b) => history.plays[b] - history.plays[a])).slice(0, 50) : known(mixes()[key - 1] || []);
  }
  return list.length ? { from, kind, name, ours, list, href: `#/music/${kind}/${encodeURIComponent(key)}`, art: list.find(song => song.cover) } : null;
}

const goButton = ({ from, name }) => iconButton('play', '', () => {
  if (from === P.from && current()) toggle(); else playList(behind(from).list.map(song => song.id), null, from);
}, { class: 'ico go', 'data-name': name });

function homeTile(found) {
  return el('div', { class: 'song', 'data-from': found.from }, inPage(found.href, 'song-main',
    found.from === 'list/liked' ? el('span', { class: 'cover small' }, icon('heart')) : coverBox(found.art, 'small'),
    el('span', { class: 'song-text' }, el('b', { text: found.name })),
    el('span', { class: 'level', 'aria-hidden': 'true' }, el('i'), el('i'), el('i'))), goButton(found));
}
function homeCard(found, text) {
  const art = coverBox(found.art, 'wide');
  if (found.kind === 'mix') art.append(el('span', { class: 'mix-name', text: found.name }));
  return el('div', { class: 'home-card', 'data-from': found.from }, card(found.href, art, found.kind === 'mix' ? '' : found.name, text), goButton(found));
}

function homePage() {
  const { plays, recent } = P.data.history, artists = topArtists(), songsOf = new Set();
  const last = recent.filter(([id]) => P.byId.has(id) && !songsOf.has(id) && songsOf.add(id)).slice(0, 12).map(([id]) => P.byId.get(id));
  const tiles = [];
  // where music was started lately; a song from the whole library or a mix stands for its artist
  const artistOf = id => P.byId.has(id) && lead(P.byId.get(id)) && 'artist/' + lead(P.byId.get(id));
  for (const from of [...recent.map(([id, source]) => source || artistOf(id)), 'list/liked',
    ...artists.map(artist => 'artist/' + artist.name)]) {
    if (tiles.length === 8) break;
    const found = from && !tiles.some(tile => tile.from === from) && behind(from);
    if (found) tiles.push(found);
  }
  const made = ['1', '2', '3', '4', ...(Object.keys(plays).length >= 5 ? ['top'] : [])].map(key => behind('mix/' + key)).filter(Boolean);
  const names = list => [...new Set(list.map(lead).filter(Boolean))].slice(0, 3).join(', ');
  const row = (title, cards) => cards.length > 0 && el('section', { class: 'home-row' }, el('h2', { text: title }), el('div', { class: 'home-cards' }, cards));
  const heard = artists.filter(artist => artist.plays).slice(0, 12);
  return [el('div', { class: 'home-tiles' }, tiles.map(homeTile)),
    !last.length && tip('point_up', t('hmEmpty'), t('hmEmpty')),
    row(t('hmMixes'), made.map(found => homeCard(found, names(found.list)))),
    row(t('hmRecent'), last.map((song, i) => el('button', { class: 'music-card', type: 'button', 'data-song': song.id,
      onclick: () => playList(last.map(one => one.id), i) }, coverBox(song, 'wide'), el('b', { text: song.title }), el('i', { text: song.artist || t('plUnknown') })))),
    row(t('hmArtists'), heard.map(artist => homeCard(behind('artist/' + artist.name), songs(artist.list.length)))),
    recent.length > 0 && el('p', {}, el('button', { class: 'link', type: 'button', text: t('hmForget'), onclick: () => openDialog(
      el('h2', { text: t('hmForgetQ') }), el('p', { class: 'hint', text: t('hmForgetHint') }), el('div', { class: 'dialog-actions' },
        dialogButton(t('cancel'), closeDialog), dialogButton(t('hmForgetYes'), async () => {
          closeDialog();
          try { P.data.history = await api('music/forget', {}); drawMusic(); } catch (error) { toast(error.message, true); }
        }, 'primary'))) }))];
}

function songsPage() {
  const order = collator(), by = field => (a, b) => order.compare(a[field], b[field]);
  const sorts = { title: [by('title')], artist: [by('artist'), by('album'), inAlbum], album: [by('album'), inAlbum] };
  const words = plain(P.search).split(/\s+/).filter(Boolean);
  const list = P.data.tracks.filter(song => {
    const text = plain(`${song.title} ${song.artist} ${song.album}`);
    return words.every(word => text.includes(word));
  }).sort((a, b) => sorts[P.sort].reduce((found, compare) => found || compare(a, b), 0));
  return [listActions(list, P.search.trim() || t('plAllSongs')),
    el('div', { class: 'chips' }, [['artist', t('plByArtist')], ['title', t('plByTitle')], ['album', t('plByAlbum')]].map(([id, text]) =>
      el('button', { class: 'chip', type: 'button', text, 'aria-pressed': String(P.sort === id), onclick() { P.sort = id; drawMusic(); } }))),
    list.length ? songRows(list) : el('p', { class: 'empty-list', text: t('plNothing') })];
}

function albumsPage() {
  const found = [...groups(song => song.album && albumKey(song))];
  if (!found.length) return [el('p', { class: 'empty-list', text: t('plNoAlbums') })];
  return [el('div', { class: 'music-cards' }, found.map(([key, list]) => card('#/music/album/' + encodeURIComponent(key),
    coverBox(list.find(song => song.cover), 'wide'), list[0].album, lead(list[0]) || t('plUnknown'))))];
}

function artistsPage() {
  return [el('div', { class: 'music-cards' }, [...groups(song => lead(song))].map(([name, list]) => card('#/music/artist/' + encodeURIComponent(name),
    coverBox(list.find(song => song.cover), 'wide'), name, songs(list.length))))];
}

function listsPage() {
  return [el('div', { class: 'list-actions' }, el('button', { class: 'btn primary', type: 'button', text: t('plNewList'),
    onclick: () => nameDialog(t('plNewList'), '', name => changeList('', { name })) })),
  el('div', { class: 'music-cards' }, P.data.playlists.map(list => card('#/music/list/' + list.id,
    list.id === 'liked' ? el('span', { class: 'cover wide' }, icon('heart', 6)) : coverBox(list.ids.map(id => P.byId.get(id)).find(song => song && song.cover), 'wide'),
    listName(list), songs(list.ids.filter(id => P.byId.has(id)).length)))),
  el('p', { class: 'hint', text: t('plFromLink') })];
}

function listPage(id) {
  const playlist = P.data.playlists.find(list => list.id === id);
  if (!playlist) return [el('p', { class: 'empty-list', text: t('plNothing') })];
  // the place in the saved list: songs whose files are gone are not shown, but still count
  const kept = playlist.ids.map((key, at) => [P.byId.get(key), at]).filter(([song]) => song);
  const list = kept.map(([song]) => song), name = listName(playlist);
  return [el('a', { class: 'back', href: '#/music/lists', text: t('plAllLists') }), head(name, list, id !== 'liked'), listActions(list, name),
    list.length ? songRows(list, { playlist, places: kept.map(([, at]) => at) }) : el('p', { class: 'empty-list', text: t('plEmptyList') }),
    id !== 'liked' && el('div', { class: 'list-actions' },
      dialogButton(t('plRename'), () => nameDialog(t('plRename'), playlist.name, newName => changeList(id, { name: newName }))),
      dialogButton(t('plDelete'), () => openDialog(el('h2', { text: t('plDeleteQ') }), el('p', { class: 'own-name', text: playlist.name }),
        el('p', { class: 'hint', text: t('plDeleteHint') }), el('div', { class: 'dialog-actions' }, dialogButton(t('cancel'), closeDialog),
          dialogButton(t('plDelete'), async () => { closeDialog(); if (await changeList(id, { delete: true })) location.hash = '#/music/lists'; }, 'primary')))))];
}

function folderForm() {
  const start = async add => {
    try { S.state.job = await api('music/folders', { add }); drawMusic(); poll(); } catch (error) { toast(error.message, true); }
  };
  const input = el('input', { class: 'link-input', type: 'text', placeholder: t('plPath'), 'aria-label': t('plPath') });
  return el('form', { class: 'folder-form', onsubmit(event) { event.preventDefault(); if (input.value.trim()) start(input.value); } },
    el('div', { class: 'list-actions' },
      el('button', { class: 'btn primary', type: 'button', text: t('plChoose'), async onclick() {
        this.disabled = true;
        try { const { folder } = await api('music/pick', {}); if (folder) await start(folder); } catch (error) { toast(error.message, true); }
        this.disabled = false;
      } }),
      P.data.usual && !P.data.folders.some(folder => folder.path === P.data.usual) && dialogButton(t('plUsual'), () => start(P.data.usual))),
    el('div', { class: 'path-row' }, input, el('button', { class: 'btn ghost', type: 'submit', text: t('plAddFolder') })));
}

function foldersPage() {
  return [tip('point_up', P.data.folders.length ? t('plFoldersTip') : t('plFirstTip'), P.data.folders.length ? t('plFoldersTip') : t('plFirstTip')),
    P.data.folders.length > 0 && el('div', { class: 'conn-list' }, P.data.folders.map(folder => el('div', { class: 'conn' },
      el('span', { class: 'folder-path', text: folder.path }), !folder.there && el('span', { class: 'dot off', text: t('plFolderGone') }),
      el('button', { class: 'btn ghost small conn-setup', type: 'button', text: t('plForget'), async onclick() {
        try { S.state.job = await api('music/folders', { remove: folder.path }); drawMusic(); poll(); } catch (error) { toast(error.message, true); }
      } })))),
    folderForm(),
    P.data.folders.length > 0 && el('p', {}, el('button', { class: 'link', type: 'button', text: t('plScan'), async onclick() {
      try { S.state.job = await api('music/scan', {}); drawMusic(); poll(); } catch (error) { toast(error.message, true); }
    } })), el('p', { class: 'hint', text: t('plFormats') })];
}

function musicJobCard() {
  const job = S.state.job;
  if (!job || !['scan', 'export'].includes(job.kind) || P.hiddenJob === job.started) return null;
  const copying = job.kind === 'export', share = job.total ? Math.round(100 * job.done / job.total) : 0;
  if (job.state === 'running') {
    return el('div', { class: 'card job' }, el('h2', { text: copying ? t('mpCopying') : t('plScanning') }),
      el('div', { class: 'bar', role: 'progressbar', 'aria-valuenow': share, 'aria-valuemin': 0, 'aria-valuemax': 100 }, el('span', { style: `width:${share || 4}%` })),
      tip('jump', t('xOfY', job), el('p', { class: 'job-count', text: t('xOfY', job) })),
      copying && el('p', { class: 'hint', text: t('mpDontPull') }),
      copying && dialogButton(t('mpStop'), function () { this.disabled = true; api('music/stop', {}).catch(error => toast(error.message, true)); }));
  }
  const hide = el('button', { class: 'link', type: 'button', text: t('plClose'), onclick() { P.hiddenJob = job.started; drawMusic(); } });
  if (job.state === 'error') return el('div', { class: 'card job bad' }, el('h2', { text: copying ? t('mpStopped') : t('wrong') }), el('p', { class: 'job-error', text: job.error }), hide);
  if (!copying) return null;
  const { added, already, skipped, folder } = job.result;
  return el('div', { class: 'card done' }, el('h2', { text: t('done') }), el('p', { text: t('mpResult', { added, already, folder }) }),
    tip('celebrate', t('mpEject'), t('mpEject')),
    skipped.length > 0 && el('div', { class: 'skipped' }, el('h3', { text: t('couldNotAdd', { count: skipped.length }) }),
      el('ul', {}, skipped.map(([song, reason]) => el('li', {}, el('b', { text: song }), ' — ' + reason)))), hide);
}

// --- Copying to an MP3 player -------------------------------------------------------------------------

async function exportDialog(list, name) {
  openDialog(el('h2', { text: t('mpCopy') }), el('p', { class: 'hint', text: t('loading') }));
  let found;
  try { found = await api('music/devices'); } catch (error) { closeDialog(); toast(error.message, true); return; }
  const usable = found.devices.filter(disk => disk.writable), other = list.filter(song => song.kind !== 'mp3').length;
  if (!usable.some(disk => disk.id === P.device)) P.device = null;   // the only disk may be a backup drive: the user points at it
  const gb = bytes => (bytes / 1e9).toFixed(1);
  const convert = el('input', { type: 'checkbox', checked: other > 0 && found.ffmpeg, disabled: !found.ffmpeg });
  const go = dialogButton(t('mpCopySongs', { songs: songs(list.length) }), async () => {
    go.disabled = true;
    try {
      S.state.job = await api('music/export', { device: P.device, name, songs: list.map(song => song.id), convert: convert.checked });
      closeDialog(); drawMusic(); window.scrollTo(0, 0); poll();
    } catch (error) { go.disabled = false; toast(error.message, true); }
  }, 'primary');
  go.disabled = !P.device;
  openDialog(el('h2', { text: t('mpCopy') }),
    found.devices.length ? el('div', { class: 'menu', role: 'group', 'aria-label': t('mpWhich') }, found.devices.map(disk => el('button', {
      class: 'chip disk', type: 'button', disabled: !disk.writable, 'aria-pressed': String(P.device === disk.id), onclick(event) {
        P.device = disk.id; go.disabled = false;
        event.currentTarget.parentNode.querySelectorAll('.disk').forEach(node => node.setAttribute('aria-pressed', String(node === event.currentTarget)));
      } }, icon('device'), el('span', { class: 'song-text' }, el('b', { text: disk.name }),
      el('i', { text: disk.writable ? t('mpFree', { free: gb(disk.free), total: gb(disk.total) }) : t('mpReadOnly') })))))
      : tip('think', t('mpNone'), t('mpNone')),
    other > 0 && found.devices.length > 0 && el('label', { class: 'songbase-switch' }, convert, ' ', t('mpConvert')),
    other > 0 && found.devices.length > 0 && el('p', { class: 'hint', text: found.ffmpeg ? t('mpConvertHint', { songs: songs(other) }) : t('mpNoFfmpeg', { songs: songs(other) }) }),
    el('div', { class: 'dialog-actions' }, dialogButton(t('cancel'), closeDialog), dialogButton(t('mpAgain'), () => exportDialog(list, name)), usable.length > 0 && go));
}

// --- Drawing and routing --------------------------------------------------------------------------------

function drawNav() {
  const music = location.hash.startsWith('#/music');
  document.getElementById('nav').replaceChildren(
    el('a', { href: '#/', 'aria-current': music ? null : 'page', text: t('navTransfer') }),
    el('a', { href: '#/music', 'aria-current': music ? 'page' : null, text: t('navMusic') }));
}

function drawMusic() {
  const [, , page = '', ...rest] = location.hash.split('/'), key = decodeURIComponent(rest.join('/'));
  const inside = { album: 'albums', artist: 'artists', list: 'lists', mix: '' }[page] ?? page;
  const empty = !P.data.tracks.length && page !== 'list' && page !== 'lists';
  P.here = ['album', 'artist', 'list', 'mix'].includes(page) ? `${page}/${key}` : '';
  if (page === '' && P.drawn !== location.hash) P.search = '';   // Home opens as Home, not as the last search
  const of = () => {
    const found = behind(P.here);
    return [el('a', { class: 'back', href: `#/music/${inside}`, text: '← ' + (page === 'album' ? t('plAlbums') : page === 'mix' ? t('hmHome') : t('plArtists')) }),
      ...(found ? [head(found.name, found.list, !found.ours), listActions(found.list, found.name), songRows(found.list, { numbers: page === 'album' })]
        : [el('p', { class: 'empty-list', text: t('plNothing') })])];
  };
  const body = empty || page === 'folders' ? foldersPage : page === 'albums' ? albumsPage : page === 'artists' ? artistsPage
    : page === 'lists' ? listsPage : page === 'list' ? () => listPage(key)
    : P.here ? of : page === 'songs' ? songsPage : () => P.search.trim() ? songsPage() : homePage();
  const search = el('input', { class: 'link-input', type: 'search', placeholder: t('plSearch'), 'aria-label': t('plSearch'), value: P.search,
    oninput() { P.search = search.value; content.replaceChildren(...body().flat().filter(Boolean)); } });
  const tabs = [['', t('hmHome')], ['songs', t('plSongs')], ['albums', t('plAlbums')], ['artists', t('plArtists')], ['lists', t('plLists')], ['folders', t('plFolders')]];
  const scroll = scrollY;
  // The same page drawn again (a song removed from a long list) shows as many rows as before.
  P.least = P.drawn === location.hash ? document.querySelectorAll('.songs > .song').length : 0;
  P.drawn = location.hash;
  const content = el('div', { class: 'music-body' }, body());
  document.getElementById('view').replaceChildren(el('div', { class: 'music' }, musicJobCard(),
    el('nav', { class: 'chips', 'aria-label': t('navMusic') }, tabs.map(([id, text]) => el('a', { class: 'chip', href: `#/music/${id}`,
      'aria-current': (empty ? 'folders' : inside) === id ? 'page' : null, text }))),
    !empty && (page === '' || page === 'songs') && search, content));
  scrollTo(0, scroll);
  drawPlaying();
}

window.Player = {
  play: playList,
  pause() { audio.pause(); },
  async open() {   // the Music page; read again on every visit, a transfer may have made a playlist
    try { await loadMusic(); } catch (error) { toast(error.message, true); return; }
    if (location.hash.startsWith('#/music')) drawMusic();
  },
  async job() {   // called by poll() of app.js while this page is open
    if (S.state.job && S.state.job.state !== 'running') { await this.open(); drawBar(); } else {
      const old = document.querySelector('.music > .job'), fresh = musicJobCard();
      if (old && fresh) old.replaceWith(fresh); else if (old || fresh) drawMusic();
    }
  },
  redraw() { drawNav(); if (P.data) drawBar(); },   // another page or another language
};

document.addEventListener('DOMContentLoaded', async () => {
  new ResizeObserver(([bar]) => document.documentElement.style.setProperty('--bar', `${Math.floor(bar.target.getBoundingClientRect().height)}px`))
    .observe(document.getElementById('player'));
  try { await loadMusic(); } catch { return; }
  // the song and place from last time, silent until Play
  const ids = (Array.isArray(saved.queue) ? saved.queue : []), entries = ids.map(id => ({ id }));
  const now = entries[saved.place];
  P.from = typeof saved.from === 'string' ? saved.from : '';
  P.queue = entries.filter(entry => P.byId.has(entry.id));
  const plain = (Array.isArray(saved.plain) ? saved.plain : []).map(place => entries[place]).filter(entry => P.queue.includes(entry));
  P.plain = new Set(plain).size === P.queue.length ? plain : [...P.queue];
  if (now && P.queue.includes(now)) {
    load(P.queue.indexOf(now));
    audio.addEventListener('loadedmetadata', () => { audio.currentTime = Number(saved.time) || 0; }, { once: true });
  } else { P.queue = []; P.plain = []; }
});
