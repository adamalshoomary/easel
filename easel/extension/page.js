// easel's page: find Canvas once, take this semester's units, choose a folder, copy.
import {get, set, channel, answer, keep, BROWSER} from './store.js';

const $ = (id) => document.getElementById(id);
const PARTS = ['find', 'connect', 'signin', 'blocked', 'ready', 'running'];
const tell = async (name, more) => { const r = await chrome.runtime.sendMessage({to: 'background', name, ...more}); if (r && r.error) throw new Error(r.error); return r && r.value; };
const VIEWER = 'https://*.instructure.com/*';        // Canvas's document viewer, which holds marked feedback
const sites = (canvas) => ({origins: [canvas + '/*', VIEWER]});

let S = (await get('settings')) || {canvas: null, units: [], auto: true};
let folder = await get('folder') || null, good = await get('good') || null, problem = null;
let courses = [], all = false;
let asked = null;          // the update that an agent or a terminal asked for, until it starts
let mine = null, next = null;          // the one that this page started for them, and one that waits for another update to end
const paints = (await get('paint')) || {};
const bus = channel();
const save = async () => { await set('settings', S); bus.postMessage({kind: 'settings'}); };          // another easel page takes it over

const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const ago = (t) => { const d = new Date(t), today = new Date().toDateString() === d.toDateString(); return (today ? 'today' : 'on ' + d.toLocaleDateString(undefined, {weekday: 'long', day: 'numeric', month: 'long'})) + ' at ' + d.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}); };
for (const x of document.querySelectorAll('.browser')) x.textContent = BROWSER;
for (const x of document.querySelectorAll('.chrome')) x.append($('toolbar').content.cloneNode(true));

function show(part, title, ...lead) {
  const moved = part && $(part).hidden;
  for (const x of PARTS) $(x).hidden = x !== part;
  $('title').textContent = title; $('lead').replaceChildren(...lead); $('lead').hidden = !lead.length;
  document.title = title === 'easel' ? title : `${title} · easel`;
  if (moved) (part === 'find' ? $('school') : $('title')).focus({preventScroll: true});
}

// ---- the student's units

// A unit is known by its code, such as IFB240. A course with no such code goes by its own Canvas code.
const UNIT = /\b([A-Z]{2,5})[ -]?(\d{3,5}[A-Z]?)(?![0-9])/;
const unitCode = (c) => { const m = ((c.course_code || '') + ' ' + (c.name || '')).match(UNIT); return m && m[1] + m[2]; };
const codeOf = (c) => unitCode(c) || (c.course_code || c.name || '').replace(/[^A-Za-z0-9]/g, '').slice(0, 14).toUpperCase();
const nameOf = (c, code) => (c.name || '').replace(/^[A-Z]{2,5}[ -]?\d{3,5}\S*\s*[:|-]?\s*/, '') || c.name || code;

/** The courses of this semester. Canvas gives each semester a first and a last day; student services and training have none. */
function present(list, now = Date.now()) {
  const day = (x) => x ? Date.parse(x) : NaN, term = (c) => c.term || {};
  const dated = list.filter(c => day(term(c).start_at) && day(term(c).end_at));
  const on = dated.filter(c => day(term(c).start_at) <= now && now <= day(term(c).end_at));
  if (on.length) {
    // A year-long term can run beside the semester. Without a unit code, its courses are not units.
    const units = on.filter(unitCode);
    return units.length ? units : on;
  }
  // Between two semesters: the one that starts within a month, else the one that ended last.
  const starts = [...new Set(dated.map(c => day(term(c).start_at)))].filter(t => t <= now + 31 * 864e5).sort((a, b) => b - a);
  if (starts.length) return dated.filter(c => day(term(c).start_at) === starts[0]);
  const units = list.filter(unitCode);           // a site that gives its semesters no days
  return units.length <= 8 ? units : [];
}

async function list(state) {
  let out = [], next = `${S.canvas}/api/v1/courses?${state}per_page=100&include[]=term`;
  while (next) {
    const r = await fetch(next, {credentials: 'include', headers: {Accept: 'application/json'}});
    if (r.status === 401) return null;
    if (!r.ok) throw new Error('HTTP ' + r.status);
    out = out.concat(await r.json());
    next = ((r.headers.get('Link') || '').match(/<([^>]+)>;\s*rel="next"/) || [])[1];
  }
  return out.filter(c => c.id && c.name).sort((a, b) => codeOf(a).localeCompare(codeOf(b)) || b.id - a.id);
}

const add = (c) => { const code = codeOf(c); S.units = [...S.units.filter(u => u.code !== code), {code, course_id: c.id, name: nameOf(c, code)}]; };
async function tickPresent() {
  const now = present(courses), first = !S.known, known = new Set(S.known || []);
  // A unit that the student unticked stays unticked. A unit of a new semester gets its tick.
  if (!first || !S.units.length) for (const c of now) if (!known.has(c.id)) add(c);
  S.known = [...new Set([...known, ...now.map(c => c.id)])];
  S.units.sort((a, b) => a.code.localeCompare(b.code));
  await save();
}

const PAINTS = 8;
function paint(code) {
  if (!(code in paints)) { const used = Object.values(paints); paints[code] = [...Array(PAINTS).keys()].find(i => !used.includes(i)) ?? used.length % PAINTS; set('paint', paints); }
  return paints[code];
}
const square = (row, i, size) => `url(paint.webp) -${i * size}px -${row * size}px / ${13 * size}px ${PAINTS * size}px`;
const TICK = '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M9.5 16.4l4.4 4.4L22.6 11.6" fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';

/** What the last update did to one unit, in a word or two and in one line. */
function news(u) {
  if (!u) return {};
  if (!u.ok) return {side: 'Not copied', bad: true, line: u.error};
  const bits = (u.summary || '').split('\n').slice(1), first = bits.find(b => b.startsWith('first run'));
  if (u.incomplete && u.incomplete.length) return {side: 'Not complete', bad: true, line: 'Canvas did not answer everything. Your saved notes are whole. The next update tries again.'};
  if (first) return {side: first.replace('first run: ', '')};
  const lines = bits.filter(b => !/^(no changes on Canvas|average on marked work)/.test(b))
    .map(b => b.replace(/^changed: (.*)$/, '$1 changed').replace(/^marks released: /, 'New mark: ').replace(/^annotated feedback saved for /, 'New feedback: ').replace(/^updated: /, 'Updated: '));
  if (lines.length) return {side: 'Updated', line: lines.join('. ')};
  const days = u.news ? Math.round((new Date().setHours(0, 0, 0, 0) - new Date(u.news.at).setHours(0, 0, 0, 0)) / 864e5) : 7, past = days < 7 && news({ok: true, summary: u.news.summary}).line;
  return {side: 'No change', line: past ? `${past} (${days < 1 ? 'earlier today' : days < 2 ? 'yesterday' : new Date(u.news.at).toLocaleDateString('en', {weekday: 'long'})})` : ''};
}

function row(c, code, name, chosen) {
  const box = el('input', {type: 'checkbox', checked: chosen}), tick = el('span', {className: 'tick', innerHTML: TICK});
  const n = chosen && good ? news(good.units[code]) : {};
  if (chosen) tick.style.background = square(paint(code), 3, 32);
  box.onchange = async () => {
    if (box.checked) add(c); else S.units = S.units.filter(u => u.code !== code);
    S.units.sort((a, b) => a.code.localeCompare(b.code));
    await save(); drawUnits();
    if (good && folder) keep(folder, S.units.map(u => u.code));          // the easel command asks for these units
    $('units').querySelector(`[data-id="${c.id}"] input`)?.focus();
  };
  const side = el('span', {className: 'side' + (n.bad ? ' bad' : '')}, n.side || (chosen ? '' : (c.term && c.term.start_at && c.term.name) || ''));
  const text = el('span', {className: 'name' + (n.bad ? ' bad' : '')}, el('span', {}, name));
  if (n.line) text.append(el('small', {}, n.line));
  const li = el('li', {className: chosen ? '' : 'off'}, el('label', {className: UNIT.test(code) ? '' : 'plainly'}, box, tick, ...(UNIT.test(code) ? [el('b', {}, code)] : []), text, side));
  li.dataset.id = c.id;
  return li;
}

function drawUnits() {
  const chosen = new Map(S.units.map(u => [u.course_id, u])), now = new Set(present(courses).map(c => c.id)), here = new Set(courses.map(c => c.id));
  const old = S.units.filter(u => !here.has(u.course_id)).map(u => ({id: u.course_id, name: u.name, course_code: u.code}));       // ticked, and gone from Canvas's list
  const near = [...courses.filter(c => chosen.has(c.id) || now.has(c.id)), ...old];
  const far = all ? courses.filter(c => !chosen.has(c.id) && !now.has(c.id)).sort((a, b) => (Date.parse(b.term?.start_at) || 0) - (Date.parse(a.term?.start_at) || 0)) : [];
  $('units').replaceChildren(...[...near, ...far].map(c => { const code = codeOf(c); return row(c, code, nameOf(c, code), chosen.has(c.id)); }));
  $('more').hidden = all;
  const n = S.units.length;
  $('place').hidden = !folder;
  $('folder').textContent = folder ? folder.name : '';
  $('folder-note').hidden = !!folder;
  $('copy').disabled = !n;
  $('copy').textContent = !n ? 'Tick a unit first' : !folder ? 'Choose a folder and copy' : problem ? 'Try again' : good ? 'Update now' : `Copy ${plural(n, 'unit')}`;
  $('daily').hidden = !folder;
  $('auto').checked = S.auto;
  $('full').hidden = !good;
  const ask = !!(good && good.scale && !S.scale) && !problem;
  $('scale').hidden = !ask;
  for (const x of ask ? ['place', 'copy', 'daily', 'full'] : []) $(x).hidden = true;
  if (!ask) $('copy').hidden = false;
}

function drawReady() {
  const n = S.units.length;
  drawUnits();
  if (problem) return show('ready', problem.title, problem.text);
  if (good) {
    const units = S.units.map(u => good.units[u.code]).filter(Boolean), bad = units.filter(u => !u.ok).length;
    if (bad) return show('ready', `${plural(bad, 'unit')} ${bad === 1 ? 'was' : 'were'} not copied`, 'Your other notes are up to date. Try again in a few minutes.');
    if (good.first) return show('ready', 'Your notes are ready', 'Open the folder ', el('b', {}, folder ? folder.name : ''), ' to read them.');
    return show('ready', 'Your notes are up to date', `Updated ${ago(good.at)}.`);
  }
  show('ready', n ? `Your ${n === 1 ? 'unit' : n + ' units'}, as notes` : 'Choose your units', n ? 'easel copies each one into a folder on your computer.' : 'easel found no units for this semester. Tick the ones that you want.');
}

async function toolbarHint() {
  const on = await chrome.action.getUserSettings().then(s => s.isOnToolbar, () => true);
  $('pin').hidden = on || !good;
}

// ---- which page to show

let opening = null;
function open() { opening = (opening || Promise.resolve()).then(draw, draw); return opening; }
async function draw() {
  if (!window.showDirectoryPicker) {
    if (navigator.brave) return show('blocked', 'Brave blocks folders', 'easel saves your notes in a folder. Brave turns this off. Turn it on once, or use Chrome or Edge.');
    $('steps').hidden = $('open-flag').hidden = true;
    return show('blocked', 'Use Chrome or Edge', 'easel saves your notes in a folder, and this browser does not allow that.');
  }
  if (S.canvas && !(await chrome.permissions.contains(sites(S.canvas)))) S.canvas = null;
  if (!S.canvas) return askCanvas(await get('seen'));
  const at = await tell('running') && await chrome.runtime.sendMessage({to: 'engine', name: 'now'}).catch(() => null);
  if (at) return progress(at);
  const read = async () => list(all ? '' : 'enrollment_state=active&');
  let got;
  try {
    got = await read();
    if (!got) {
      // Canvas forgets a session when Chrome closes. Chrome often still holds the university's sign-in, and then this needs no typing.
      if ($('signin').hidden) { show(null, 'Opening Canvas', 'This takes a few seconds.'); if (await tell('renew', {canvas: S.canvas})) got = await read(); }
      if (!got) { if (asked) await answer(folder, {id: asked.id, state: 'waiting', step: `Sign in to Canvas on the easel page in ${BROWSER}. The update then starts by itself.`}); return show('signin', 'Sign in to Canvas', 'Canvas has signed you out.'); }
    }
    courses = got;
    if (!courses.length && !all) { all = true; courses = await read() || []; }
  } catch (e) {
    if (asked) { await answer(folder, {id: asked.id, state: 'done', ok: false, why: 'network', summary: ''}); asked = null; }
    problem = {why: 'network', title: 'Canvas did not answer', text: 'Check the internet connection, then try again. Your notes stay as they are.'}; drawReady(); return;
  }
  // Canvas answers now, so an earlier trouble with the sign-in or the connection is over.
  if (problem && (problem.why === 'signin' || problem.why === 'network')) problem = null;
  if (problem && problem.why === 'folder' && folder && await folder.queryPermission({mode: 'readwrite'}) === 'granted') problem = null;
  if (!all) await tickPresent();
  drawReady();
  toolbarHint();
  if (asked && Date.now() - asked.at > 10 * 60000) asked = null;          // nobody waits for it any more
  if (asked) await begin();
}

// ---- find the university

function askCanvas(seen) {
  if (seen) { $('go').dataset.site = seen; return show('connect', 'Connect to your Canvas', new URL(seen).host); }
  hits('');
  show('find', 'Where do you study?', 'Type a few letters of its name.');
}
// Canvas's own list of universities, the one that its phone app searches. Test sites and parent sites are left out.
let typing = 0;
async function hits(text) {
  const t = text.trim(), mine = ++typing, box = $('hits');
  const hit = (name, host) => { const b = el('button', {type: 'button'}, name, el('span', {}, host)); b.onclick = () => connect('https://' + host); return el('li', {}, b); };
  const asked = t.replace(/^https?:\/\//, '').split('/')[0].toLowerCase();
  const typed = /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(asked) ? [hit('Connect to this address', asked)] : [];
  if (t.length < 3) return box.replaceChildren();
  if (typed.length) return box.replaceChildren(...typed);
  await new Promise(r => setTimeout(r, 200));
  if (mine !== typing) return;
  let found = null;
  try { found = await (await fetch('https://canvas.instructure.com/api/v1/accounts/search?per_page=50&search_term=' + encodeURIComponent(t))).json(); } catch { /* no connection, or no such list */ }
  if (mine !== typing) return;
  const sitesBy = new Map();
  for (const x of Array.isArray(found) ? found : []) {
    if (!x.domain || !x.name || /\b(uat|test|testing|beta|sandbox|staging|dev|parents?|observers?)\b/i.test(x.name) || /[-.](uat|test|beta|sandbox|staging|dev)\b/i.test(x.domain)) continue;
    const old = sitesBy.get(x.domain);
    if (!old || x.name.trim().length > old.length) sitesBy.set(x.domain, x.name.trim());
  }
  // A university's own address comes before a site such as name.instructure.com.
  const order = [...sitesBy].sort((a, b) => /\.instructure\.com$/.test(a[0]) - /\.instructure\.com$/.test(b[0])).slice(0, 5);
  box.replaceChildren(...(order.length ? order.map(([host, name]) => hit(name, host))
    : [el('li', {}, el('p', {}, found ? 'No match. Try its full name, or paste the address that you see on Canvas.' : 'The list did not load. Paste the address that you see on Canvas.'))]));
}
$('school').oninput = () => hits($('school').value);
$('school').onkeydown = (e) => { if (e.key === 'Enter') $('hits').querySelector('button')?.click(); };
$('other-school').onclick = async () => { await set('seen', null); askCanvas(null); };
$('go').onclick = () => connect($('go').dataset.site);

async function connect(origin) {
  const no = (t) => { $('lead').replaceChildren(t); $('lead').hidden = false; };
  if (!(await chrome.permissions.request(sites(origin)).catch(() => false))) return no('easel cannot read Canvas without that permission. Click again, then choose Allow.');
  // Check that this address is a Canvas site before it is kept.
  const r = await fetch(origin + '/api/v1/users/self', {credentials: 'include', headers: {Accept: 'application/json'}}).catch(() => null);
  if (!r || (r.status !== 200 && r.status !== 401) || !/json/.test(r.headers.get('Content-Type') || '')) return no(`${new URL(origin).host} did not answer as Canvas does. Open Canvas in a tab, and copy the address from there.`);
  if (S.canvas !== origin && S.site !== origin) { S.units = []; delete S.known; }
  S.canvas = S.site = origin; await save();
  await open();
}

// ---- sign in: the student does it on Canvas, and easel comes back when Canvas answers
$('open-canvas').onclick = async () => {
  const mine = await chrome.tabs.getCurrent();
  const tab = await chrome.tabs.create({url: S.canvas + '/', openerTabId: mine.id});
  for (let i = 0; i < 400; i++) {
    await new Promise(r => setTimeout(r, 1500));
    const t = await chrome.tabs.get(tab.id).catch(() => null);
    const ok = await fetch(S.canvas + '/api/v1/users/self', {credentials: 'include', headers: {Accept: 'application/json'}}).then(r => r.ok, () => false);
    if (ok) { await open(); await chrome.tabs.update(mine.id, {active: true}); return; }
    if (!t) return;
  }
};
$('open-flag').onclick = () => chrome.tabs.create({url: 'brave://flags/#file-system-access-api'});

// ---- copy

async function choose() {
  let h; try { h = await showDirectoryPicker({id: 'easel', mode: 'readwrite', startIn: 'documents'}); } catch (e) {
    if (e.name !== 'AbortError') { problem = {title: `${BROWSER} refused that folder`, text: 'Choose a folder inside Documents.'}; drawReady(); }
    return false;
  }
  // The folder of one unit holds .easel. The student wants the folder above it.
  if (await h.getDirectoryHandle('.easel').then(d => d.getFileHandle('manifest.json')).then(() => true, () => false)) { problem = {title: 'Choose the folder above', text: `${h.name} is the folder of one unit. Choose the folder that holds all your units.`}; drawReady(); return false; }
  if (folder && !await folder.isSameEntry(h)) await keep(folder, null);
  folder = h; problem = null; await set('folder', h);
  return true;
}
async function allowed() { return await folder.queryPermission({mode: 'readwrite'}) === 'granted' || await folder.requestPermission({mode: 'readwrite'}) === 'granted'; }
async function copy(options) {
  if (!folder && !await choose()) return;
  if (!await allowed()) { finished({why: 'folder'}); return drawReady(); }
  problem = null; all = false;
  await tell('auto', {on: S.auto});
  if (asked) { options = {...options, ...asked.options, asked: asked.id}; mine = asked.id; asked = null; }
  const only = options.only && S.units.filter(u => options.only.includes(u.code));
  progress({stage: 'start', units: Object.fromEntries((only && only.length ? only : S.units).map(u => [u.code, {stage: 'read'}]))});
  const r = await tell('start', {options});
  if (r && r.busy && options.asked) next = options;          // the daily update is on. This one starts after it.
}
/** `page.html#update=ID` starts an update with no click, when the first copy is done and Chrome still allows the folder.
 *  Otherwise the page shows the one step that is missing, and the update starts after it. No web page can open this address. */
async function begin() {
  if (!S.units.length || !folder || await folder.queryPermission({mode: 'readwrite'}) !== 'granted') { if (folder) { finished({why: 'folder'}); drawReady(); } return; }
  await copy({});
}
$('copy').onclick = () => copy({});
$('full').onclick = () => copy({full: true});
$('change').onclick = async () => { if (await choose()) { good = null; await set('good', null); drawReady(); } };
$('more').onclick = async () => { all = true; $('more').textContent = 'Loading'; await open(); $('more').textContent = 'Show other courses'; };
$('auto').onchange = async () => { S.auto = $('auto').checked; await save(); await tell('auto', {on: S.auto}); };

function progress(m) {
  const lead = m.scale ? 'Working out the marks you need.' : m.waits ? `${m.waits === 'other' ? 'easel in another browser' : 'The easel command'} is updating these notes. This update follows it.` : `You can close this tab. Keep ${BROWSER} open.`;
  if ($('running').hidden) { show('running', good ? 'Updating your notes' : 'Copying your units', lead); $('bars').replaceChildren(); } else if ($('lead').textContent !== lead) $('lead').replaceChildren(lead);
  for (const [code, u] of Object.entries(m.units)) {
    let li = $('bars').querySelector(`[data-code="${CSS.escape(code)}"]`);
    if (!li) {
      li = el('li', {}, el('b', {}, code), el('span', {className: 'bar', ariaHidden: 'true'}, ...Array.from({length: 13}, (_, i) => { const x = el('i'); x.style.setProperty('--paint', square(paint(code), i, 34)); return x; })), el('span', {className: 'side'}));
      li.dataset.code = code; $('bars').append(li);
    }
    const done = u.stage === 'done', files = u.stage === 'files', n = done ? 13 : u.stage === 'failed' ? 0 : files ? 2 + Math.floor(10 * (u.need ? Math.min(1, u.got / u.need) : 1)) : m.stage === 'start' ? 0 : 1;
    [...li.querySelectorAll('i')].forEach((x, i) => { x.className = i < n ? 'on' : i === n && u.stage !== 'failed' ? 'next' : ''; x.style.setProperty('transition-delay', '0s'); });
    li.lastChild.textContent = u.stage === 'failed' ? 'Not copied' : done ? 'Done' : files ? (u.need && u.got < u.need ? `${u.got} of ${u.need} files` : 'Writing notes') : m.stage === 'start' ? 'Starting' : 'Reading';
  }
  $('feedback').hidden = m.stage !== 'feedback';
  if (m.stage === 'feedback') $('feedback').textContent = `Collecting marked feedback: ${m.read || 0} of ${plural(m.docs, 'document')}`;
}

const WHY = {
  folder: [`${BROWSER} needs your OK`, `Click the button, then choose "Allow on every visit". ${BROWSER} does not ask again after that.`],
  signin: ['Sign in to Canvas', 'Canvas has signed you out. Your notes stay as they are.'],
  network: ['Canvas did not answer', 'Check the internet connection, then try again. Your notes stay as they are.'],
  deep: ['That folder sits too deep', 'Windows cannot save files with such a long path. Choose a folder nearer the top, such as a new one inside Documents.'],
};
/** Take in the end of an update. `good` keeps the last one that worked, so that a failure hides nothing. */
function finished(last) {
  if (!last || last.why === 'units') return;
  problem = last.why ? {why: last.why, title: (WHY[last.why] || ['The update stopped'])[0], text: (WHY[last.why] || [0, `Try again. If it stops again, choose another folder. ${BROWSER} said: ${last.error}`])[1]} : null;
  if (last.problems && last.problems.length && !last.why) problem = {title: 'Some notes wait for the next update', text: last.problems.slice(0, 3).join('. ') + (last.problems.length > 3 ? ` and ${last.problems.length - 3} more.` : '.')};
}

// ---- the grade scale, when Canvas shows none
const SCALES = (await (await fetch('scales.json')).json());
const cut = (text) => text.split(',').map(x => x.split(':'));
$('scales').replaceChildren(...SCALES.map(([, text]) => {
  const g = cut(text), pass = g.length > 5 ? g[3] : g[g.length - 2];
  const b = el('button', {type: 'button'}, el('b', {}, g.slice(0, 4).map(x => x[0]).join(', ')), el('span', {}, `${g[0][0]} from ${g[0][1]}%, ${pass[0]} from ${pass[1]}%`));
  b.onclick = () => useScale(text);
  return b;
}));
$('rows').replaceChildren(...['HD', 'D', 'C', 'P', '', '', ''].map((x, i) => el('div', {}, el('input', {type: 'text', placeholder: x || 'Grade', ariaLabel: `Grade ${i + 1}`}), el('input', {type: 'number', min: 0, max: 100, step: 'any', ariaLabel: `Lowest mark for grade ${i + 1}, per cent`}), '%')));
$('own-open').onclick = () => { $('own').hidden = false; $('own-open').hidden = true; $('rows').querySelector('input').focus(); };
$('own').onsubmit = (e) => {
  e.preventDefault();
  const g = [...$('rows').children].map(d => [...d.querySelectorAll('input')].map(x => x.value.replace(/[,:]/g, ' ').trim())).filter(([a, b]) => a && b !== '');
  if (g.length) useScale(g.sort((a, b) => b[1] - a[1]).map(x => x.join(':')).join(','));
};
$('skip').onclick = async () => { S.scale = 'skipped'; await save(); drawReady(); };
async function useScale(text) { S.scale = text; await save(); await copy({scale: text}); }

bus.onmessage = async ({data}) => {
  if (data.kind === 'progress') progress(data);
  if (data.kind === 'finished') {
    if (next) { const o = next; next = null; await tell('start', {options: o}); return; }
    good = await get('good') || null; S = (await get('settings')) || S; finished(data.last); await open();
    // An agent or a terminal opened this tab. It closes by itself when the student has nothing to do in it.
    if (mine && data.last.asked === mine && (data.last.ok ? !data.last.scale : data.last.why === 'units')) setTimeout(async () => { const t = await chrome.tabs.getCurrent(); if (t) await chrome.tabs.remove(t.id); }, 1500);
    if (mine && data.last.asked === mine) mine = null;
  }
  if (data.kind === 'seen') await open();
  if (data.kind === 'settings') { S = (await get('settings')) || S; folder = await get('folder') || folder; if (!$('ready').hidden) drawReady(); }
};
document.addEventListener('visibilitychange', () => { if (!document.hidden && !$('signin').hidden) open(); });
const ask = new URLSearchParams(location.hash.slice(1));
if (ask.has('update')) {
  const only = (ask.get('units') || '').toUpperCase().split(',').filter(Boolean);
  asked = {id: ask.get('update'), at: Date.now(), options: {...(ask.has('full') && {full: true}), ...(only.length && {only})}};
  history.replaceState(null, '', location.pathname);            // a reload must not start another one
}
finished(await get('last'));
await open();
