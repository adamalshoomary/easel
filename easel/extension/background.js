// Opens easel's page, starts updates, and keeps the engine (engine.html) alive while one runs.
import {get, set, channel} from './store.js';

const AUTO = 'easel-auto';
const say = (m) => { const c = channel(); c.postMessage(m); c.close(); };

// A Canvas site has the word in its address, or one of Canvas's own paths.
const canvasLike = (u) => /canvas|instructure/i.test(u.hostname) || /^\/(courses\/\d+|conversations|calendar|grades|profile)\b/.test(u.pathname);

// The first page after the install. Chrome hides a new button behind the puzzle piece, so nothing else would open.
chrome.runtime.onInstalled.addListener(async ({reason}) => {
  if (reason === 'install') await chrome.tabs.create({url: chrome.runtime.getURL('page.html')});
  await alarm();
});
chrome.runtime.onStartup.addListener(() => alarm());
async function alarm() {
  const s = await get('settings');
  if (s && s.auto && await get('folder') && !(await chrome.alarms.get(AUTO))) await chrome.alarms.create(AUTO, {delayInMinutes: 1, periodInMinutes: 30});
}

chrome.action.onClicked.addListener(async (tab) => {
  // The click lets easel read this one tab's address. On a Canvas page, that is the student's Canvas site.
  let seen = null;
  try { const u = new URL(tab.url); if (/^https?:$/.test(u.protocol) && canvasLike(u)) seen = u.origin; } catch { /* a browser page */ }
  await set('seen', seen);
  const url = chrome.runtime.getURL('page.html');
  const [open] = await chrome.runtime.getContexts({contextTypes: ['TAB'], documentUrls: [url]});
  if (open) { await chrome.tabs.update(open.tabId, {active: true}); await chrome.windows.update(open.windowId, {focused: true}); say({kind: 'seen'}); }
  else await chrome.tabs.create({url});
});

const engineOpen = async () => (await chrome.runtime.getContexts({contextTypes: ['OFFSCREEN_DOCUMENT']})).length > 0;
let opening = null;
async function start(options) {
  if (await engineOpen()) return {busy: true};
  opening = opening || chrome.offscreen.createDocument({url: 'engine.html', reasons: ['WORKERS', 'DOM_PARSER'],
    justification: 'Reads Canvas pages and writes them as Markdown notes into the folder the student chose.'});
  try { await opening; } finally { opening = null; }
  return chrome.runtime.sendMessage({to: 'engine', name: 'run', options});
}

// Canvas forgets a session when Chrome closes. A visit to Canvas in a background tab signs in again through the
// university's own page, when Chrome still holds that sign-in. The tab closes by itself.
async function renew(canvas) {
  const tab = await chrome.tabs.create({url: canvas + '/', active: false});
  let ok = false, away = 0;
  try {
    // 5 seconds on another site's finished page: the university wants the student to type.
    for (let i = 0; i < 40 && !ok && away < 10; i++) {
      await new Promise(r => setTimeout(r, 500));
      const t = await chrome.tabs.get(tab.id).catch(() => null);
      if (!t) break;
      ok = t.status === 'complete' && !!t.url && new URL(t.url).origin === canvas && !/^\/login\b/.test(new URL(t.url).pathname);
      away = t.status === 'complete' && !ok ? away + 1 : 0;
    }
  } finally { await chrome.tabs.remove(tab.id).catch(() => {}); }
  return ok;
}

const answers = {
  start: ({options}) => start(options),
  running: async () => engineOpen(),
  csrf: async ({canvas}) => (await chrome.cookies.get({url: canvas + '/', name: '_csrf_token'}))?.value || '',
  renew: ({canvas}) => renew(canvas),
  auto: async ({on}) => { if (on) await chrome.alarms.create(AUTO, {delayInMinutes: 1, periodInMinutes: 30}); else await chrome.alarms.clear(AUTO); return on; },
  finished: async ({last}) => {
    if (!last.why && last.units) {
      const old = await get('good'), was = (old && old.units) || {};
      // easel updates by itself every day. An update with nothing new keeps the last news of a unit, so the student still sees a new mark (Q69).
      const told = (u) => ({...u, news: u.ok && !/^(no changes on Canvas$|first run)/m.test(u.summary || '') ? {at: last.at, summary: u.summary} : (was[u.code] || {}).news});
      await set('good', last.scaled ? {...old, scale: false} : {at: last.at, first: !old, scale: last.scale, units: {...was, ...Object.fromEntries(last.units.map(u => [u.code, told(u)]))}});
    }
    await chrome.offscreen.closeDocument().catch(() => {});
    say({kind: 'finished', last});
    await chrome.action.setBadgeBackgroundColor({color: '#b5532e'});
    await chrome.action.setBadgeText({text: last.ok || last.why === 'units' ? '' : '!'});
  },
};
chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (m.to !== 'background' || !answers[m.name]) return;
  Promise.resolve(answers[m.name](m)).then(value => reply({value}), e => reply({error: String(e && e.message || e)}));
  return true;
});

// An update starts by itself once a day, while Chrome is open.
chrome.alarms.onAlarm.addListener(async (a) => {
  if (a.name !== AUTO) return;
  const s = await get('settings'), last = await get('last'), offline = !!last && last.why === 'network';
  // A day after the last update of every ticked unit. An update of some units, which an agent can ask for, does not count.
  // No connection: try again at the next alarm.
  const whole = await get('whole') ?? (last && !offline ? last.at : 0), day = (s && s.everyMinutes) || 24 * 60;
  if (!s || !s.auto || Date.now() - whole < day * 60000 || (offline && Date.now() - last.at < 25 * 60000)) return;
  await start({auto: true});
});
