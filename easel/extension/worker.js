// The note writer: easel.py in Python compiled to WebAssembly, on the student's folder.
import {loadPyodide} from './pyodide/pyodide.mjs';
import {Folder, putBlob} from './vfs.js';
import {get, set, install} from './store.js';

let py, g, notes, home;
const t0 = performance.now(), marks = {};

// The short name of the time zone on a day, as the student's own computer writes it: AEST, GMT, PDT.
function zone(day) {
  const min = -day.getTimezoneOffset();
  for (const l of ['en-AU', 'en-US', 'en-GB', 'en-NZ', 'en-CA', 'en-IN', 'en-ZA']) {
    const z = new Intl.DateTimeFormat(l, {timeZoneName: 'short'}).formatToParts(day).find(p => p.type === 'timeZoneName').value;
    if (/^[A-Z]{2,5}$/.test(z)) return {offset: min, zone: z};
  }
  if (!min) return {offset: 0, zone: 'UTC'};
  const a = Math.abs(min), s = (min < 0 ? '-' : '+') + String(a / 60 | 0).padStart(2, '0') + ':' + String(a % 60).padStart(2, '0');
  return {offset: min, zone: 'UTC' + s};
}
// Both names of a place with daylight saving. Today's comes last, so it wins when both have one offset.
const zones = () => { const now = new Date(), y = now.getFullYear(); return [new Date(y, 0, 15), new Date(y, 6, 15), now].map(zone); };

const api = {
  async begin({run, canvas, units, full, media}) {
    py = await loadPyodide({indexURL: new URL('./pyodide/', location.href).href, env: {HOME: '/state', EASEL_HOME: '/state', EASEL_NO_UPDATE: '1'}});
    marks.python = Math.round(performance.now() - t0);
    const FS = py.FS;
    const opfs = await navigator.storage.getDirectory();
    home = new Folder(FS, await opfs.getDirectoryHandle('easel', {create: true}), '/state');
    await home.scan(() => true);
    const picked = await get('folder');
    notes = new Folder(FS, picked, '/notes');
    for (const [top, moves] of Object.entries((await get('moves')) || {})) { await notes.recover(top, moves).catch(() => {}); await keep(top)(null); }
    const codes = units.map(u => u.code.toUpperCase());
    const managed = new Set(['1 Course Info', '2 Assessments', '3 Weeks', 'Files', 'node_modules']);
    await notes.scan((name) => codes.some(c => name.toUpperCase().startsWith(c)), 5, (n) => managed.has(n));
    await notes.tidy();
    const room = await notes.room();
    if (room !== null && room < 120) throw new Error('FOLDER_TOO_DEEP');
    marks.folder = Math.round(performance.now() - t0);
    FS.mkdirTree('/kit/scripts');
    for (const f of ['easel.py', 'glue.py']) FS.writeFile('/kit/scripts/' + f, await (await fetch(f)).text());
    py.runPython("import sys; sys.path.insert(0, '/kit/scripts'); import glue");
    g = py.globals.get('glue') || py.pyimport('glue');
    const cfg = JSON.parse(g.begin(JSON.stringify({run, canvas, units, full, media, room, zones: zones(), install: await install()})));
    marks.ready = Math.round(performance.now() - t0);
    return {cfg, marks};
  },

  async post({path, body}) {
    const q = new URLSearchParams(path.split('?')[1]), what = path.split('?')[0], unit = (q.get('unit') || '').toUpperCase();
    if (what === '/file') {
      putBlob(py.FS, g.staging(unit) + '/' + q.get('id'), body);
      return {status: g.received(unit, q.get('id')), body: ''};
    }
    if (what === '/done' || what === '/bundle') {
      const {top} = JSON.parse(g.state(unit));
      if (top) await notes.refresh(top);
    }
    const r = JSON.parse(g.post(path, typeof body === 'string' ? body : ''));
    if (what === '/bundle' || what === '/done') r.state = JSON.parse(g.state(unit));
    if (what === '/done') r.flush = await save(unit);
    return r;
  },

  async feedback({data}) {
    g.feedback(JSON.stringify(data));
    const out = {};
    for (const u of JSON.parse(g.codes())) out[u] = await save(u);
    return out;
  },

  async scale({text}) {
    g.scale(text);
    const out = {};
    for (const u of JSON.parse(g.codes())) out[u] = await save(u);
    return out;
  },

  async finish() {
    const r = JSON.parse(g.finish());
    await home.flush('');
    r.marks = marks;
    return r;
  },
};

// The renames of one unit wait in Chrome's own storage until the unit is whole.
const keep = (top) => async (moves) => {
  const all = (await get('moves')) || {};
  if (moves) all[top] = moves; else delete all[top];
  await set('moves', all);
};

async function save(unit) {
  const {top} = JSON.parse(g.state(unit));
  const r = top ? await notes.flush(top, {...JSON.parse(g.unfinished(unit)), keep: keep(top), mark: await install()}) : null;
  if (r && !r.failed.length && !r.clash.length) g.settled(unit);
  await home.flush('');
  return r;
}

// One request at a time: easel.py keeps one state.
let queue = Promise.resolve();
onmessage = ({data: {id, name, arg}}) => {
  queue = queue.then(() => api[name](arg)).then(value => postMessage({id, value}), e => postMessage({id, error: String(e && e.message || e)}));
};
