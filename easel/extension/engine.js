// One update, out of sight: reads Canvas with scrape.js, gives the data to the note writer (worker.js), and tells the page.
import {get, set, channel, answer, keep, commandBusy, othersBusy} from './store.js';
import {scrape} from './scrape.gen.js';
import {view} from './viewer.gen.js';

const page = channel();
const ask = async (name, more) => { const r = await chrome.runtime.sendMessage({to: 'background', name, ...more}); if (r.error) throw new Error(r.error); return r.value; };

function writer() {
  const w = new Worker('worker.js', {type: 'module'}), wait = new Map();
  let id = 0;
  w.onmessage = ({data}) => { const [ok, no] = wait.get(data.id); wait.delete(data.id); 'error' in data ? no(new Error(data.error)) : ok(data.value); };
  w.onerror = (e) => { for (const [, no] of wait.values()) no(new Error('the note writer stopped: ' + e.message)); wait.clear(); };
  return {call: (name, arg) => new Promise((ok, no) => { wait.set(++id, [ok, no]); w.postMessage({id, name, arg}); }), end: () => w.terminate()};
}

async function signedIn(canvas) {
  const me = () => fetch(canvas + '/api/v1/users/self', {credentials: 'include', headers: {Accept: 'application/json'}}).then(r => r.status, (e) => String(e));
  let s = await me();
  if (s === 401 && await ask('renew', {canvas})) s = await me();
  return s;
}

// scrape.js and viewer.js were written for a page. They get a page's names here, so both files stay as they are.
async function read(canvas, cfg, w, tell) {
  const csrf = await ask('csrf', {canvas});
  const viewer = {};
  const at = {origin: canvas, host: new URL(canvas).host, set href(u) { viewer.address = u; }, get href() { return canvas + '/'; }};
  const doc = {cookie: '_csrf_token=' + csrf};
  const net = async (url, init) => {
    if (typeof url !== 'string' || !url.startsWith('easel:')) return fetch(url, init);
    const path = url.slice(6), q = new URLSearchParams(path.split('?')[1]), unit = q.get('unit');
    const r = await w.call('post', {path, body: init.body || ''});
    if (path.startsWith('/log')) tell(null, {log: init.body});
    if (path.startsWith('/bundle') && r.state) tell(unit, {stage: 'files', need: r.state.need || 0});
    if (path.startsWith('/file')) tell(unit, {got: 1});
    if (path.startsWith('/done')) tell(unit, {stage: 'done', flush: r.flush});
    if (path.startsWith('/error')) tell(unit, {stage: 'failed'});
    return new Response(r.body || '', {status: r.status || 200});
  };
  const win = {};
  scrape(cfg, at, doc, net, win);
  await win.__EASEL_RUN;
  await new Promise(r => setTimeout(r, 400));       // scrape.js names the marked documents 300 ms after it ends
  return {docs: viewer.address ? JSON.parse(decodeURIComponent(viewer.address.split('#easel=')[1])).docs : []};
}

// Marked feedback: Canvas sends a preview address on to its document viewer. The viewer writes a second session token
// into the page, on the first opening only. The token in the address reads the comments, but the marked-up PDF
// answers HTTP 500 to it (QUT, 2026-12-22).
async function marked(doc, run) {
  try {
    const r = await fetch(doc.url, {credentials: 'include'});
    const u = new URL(r.url), html = await r.text();
    const of = (name) => (html.match(new RegExp(name + ':\\s*["\']([^"\']+)["\']')) || [])[1];
    const token = of('accessToken'), documentId = of('documentId');
    if (!token || !documentId) return {key: doc.key, status: 'the document viewer did not open (HTTP ' + r.status + ')'};
    const saved = await new Promise((ok) => {
      const net = (url, init) => fetch(new URL(url, u.origin), init);
      const win = {DocViewer: {accessToken: token, documentId}};
      let blob = null;
      const doc1 = {createElement: () => ({click() { ok(blob); }, remove() {}}), body: {appendChild() {}}};
      const at = {host: 'canvadocs', hash: '#easel=' + encodeURIComponent(JSON.stringify({run, docs: [doc]}))};
      view(at, doc1, net, win, {createObjectURL: (b) => { blob = b; return ''; }});
    });
    return {...JSON.parse(await saved.text()).results[0], key: doc.key};
  } catch (e) { return {key: doc.key, status: 'error ' + String(e).slice(0, 160)}; }
}

const STUCK = 15 * 60000;        // no news for so long: a request to Canvas hangs, and the next update starts afresh
let now = null;
async function run(options) {
  const t0 = performance.now(), secs = () => Math.round((performance.now() - t0) / 100) / 10;
  const settings = await get('settings'), folder = await get('folder');
  const id = new Date().toISOString().replace(/\D/g, '').slice(0, 14);
  now = {kind: 'progress', scale: !!options.scale, run: id, auto: !!options.auto, stage: 'start', units: {}};
  const units = options.only ? settings.units.filter(u => options.only.includes(u.code)) : settings.units, whole = units.length === settings.units.length;
  const gone = (options.only || []).filter(c => !units.some(u => u.code === c));       // the student unticked it since
  for (const u of units) now.units[u.code] = {stage: 'read', name: u.name, need: 0, got: 0};
  let w = null, beat = 0, dog = 0, moved = performance.now(), ended = false, said = Promise.resolve();
  const tell = (unit, m) => {
    moved = performance.now();
    if (m.log) return;
    const x = unit ? now.units[unit] : now;
    for (const [k, v] of Object.entries(m)) x[k] = k === 'got' ? (x.got || 0) + v : v;
    page.postMessage(now);
  };
  // Every update says every few seconds that it is on. Who asked for it knows then that the browser is still open, and the
  // easel command stays out of the folder.
  const running = () => { said = said.then(() => answer(folder, {id: options.asked || null, state: 'running', units: Object.fromEntries(Object.entries(now.units).map(([c, u]) => [c, u.stage]))})); return said; };
  const end = async (r) => {
    if (ended) return;
    ended = true;
    const last = {at: Date.now(), run: id, auto: !!options.auto, asked: options.asked || null, seconds: secs(), ...r};
    clearInterval(beat); clearInterval(dog); await said;
    if (r.why !== 'units') await set('last', last);
    if (whole && !options.scale && r.why !== 'network') await set('whole', last.at);       // the daily update counts from here
    await answer(folder, {id: options.asked || null, state: 'done', ok: !!r.ok, why: r.why || null, summary: r.text || r.error || '', scale_needed: !!r.scale, problems: r.problems || []});
    await set('history', [last, ...((await get('history')) || [])].slice(0, 30));
    if (w) w.end();
    await ask('finished', {last});         // the background script closes this page, then tells easel's page
  };
  try {
    if (gone.length) return await end({ok: false, why: 'units', error: gone.join(', ')});
    const free = !!folder && await folder.queryPermission({mode: 'readwrite'}) === 'granted', pause = (ms) => new Promise(r => setTimeout(r, ms));
    dog = setInterval(() => { if (performance.now() - moved > STUCK) end({ok: false, why: 'network'}); }, 5000);
    tell(null, {stage: 'start'});
    if (!free) return await end({ok: false, why: 'folder'});
    // One update at a time. When two start together, the later word stays in the file, and the other one waits.
    do {
      while (await othersBusy(folder)) { tell(null, {waits: 'other'}); await pause(1500); }
      await running(); await pause(500);
    } while (await othersBusy(folder));
    beat = setInterval(running, 4000);
    while (await commandBusy(folder)) { tell(null, {waits: 'command'}); await pause(1500); }
    tell(null, {waits: ''});
    w = writer();
    if (options.scale) {
      // The scale changes the Grades notes only. They come from the data of the last update, so Canvas is not asked.
      await w.call('begin', {run: id, canvas: settings.canvas, units: settings.units});
      const r = await w.call('scale', {text: options.scale}), wrong = Object.values(r).flatMap(f => f ? [...f.clash, ...f.failed] : []);
      return await end({ok: !wrong.length, scaled: true, units: [], problems: wrong});
    }
    const began = w.call('begin', {run: id, canvas: settings.canvas, units, full: options.full, media: settings.media});
    began.catch(() => {});
    const s = await signedIn(settings.canvas);
    if (s !== 200) return await end({ok: false, why: s === 401 ? 'signin' : 'network', status: s});
    const {cfg} = await began, times = {ready: secs()};
    tell(null, {stage: 'read'});
    const {docs} = await read(settings.canvas, cfg, w, tell);
    times.read = secs();
    if (docs.length) {
      tell(null, {stage: 'feedback', docs: docs.length});
      const results = [];
      for (const d of docs) { results.push(await marked(d, id)); tell(null, {read: results.length}); }
      // The marked feedback writes each unit once more, with what the first time left. So the last word on a unit is here.
      const late = await w.call('feedback', {data: {easel: 'feedback', run: id, results}});
      for (const [c, f] of Object.entries(late)) if (f && now.units[c]) now.units[c].flush = f;
      times.feedback = secs();
    }
    const problems = [];
    for (const [c, u] of Object.entries(now.units)) if (u.flush) for (const k of ['clash', 'failed']) for (const p of u.flush[k]) {
      const [path, ...why] = p.split(': '), file = path.split('/').pop();
      problems.push(k === 'clash' ? `${c}: you saved ${file} during the update, so easel left it` : `${c}: ${file} did not save (${why.join(': ')})`);
    }
    const r = await w.call('finish', {});
    if (r.units.some(u => u.ok)) await keep(folder, settings.units.map(u => u.code));
    await end({ok: r.units.every(u => u.ok) && !problems.length, scale: /SCALE_NEEDED/.test(r.text) && !settings.scale, text: r.text, units: r.units, logs: r.logs, problems, times, marks: r.marks,
      flush: Object.fromEntries(Object.entries(now.units).map(([c, u]) => [c, u.flush && {...u.flush}]))});
  } catch (e) {
    const error = String(e && e.message || e);
    await end({ok: false, why: error === 'FOLDER_TOO_DEEP' ? 'deep' : 'error', error});
  }
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (m.to !== 'engine') return;
  if (m.name === 'now') { reply(now); return; }
  run(m.options || {});
  reply({started: true});
});
