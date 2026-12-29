// One small key-value store that the page, the engine and the background script share.
const db = () => new Promise((ok, no) => {
  const r = indexedDB.open('easel', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('kv');
  r.onsuccess = () => ok(r.result);
  r.onerror = () => no(r.error);
});
async function run(mode, fn) {
  const d = await db();
  try {
    return await new Promise((ok, no) => {
      const t = d.transaction('kv', mode), q = fn(t.objectStore('kv'));
      t.oncomplete = () => ok(q.result);
      t.onerror = t.onabort = () => no(t.error);
    });
  } finally { d.close(); }
}
export const get = (key) => run('readonly', s => s.get(key));
export const set = (key, value) => run('readwrite', s => s.put(value, key));
export const BROWSER = (navigator.userAgentData?.brands || []).some(b => b.brand === 'Microsoft Edge') ? 'Edge' : 'Chrome';       // the name that the student knows

const OS = navigator.userAgentData?.platform || '';       // "macOS", "Windows", "Linux" or "Chrome OS"

// ---- small files in .easel in the notes folder, for the easel command and for agents (Q56)
const allowed = async (folder) => !!folder && await folder.queryPermission({mode: 'readwrite'}) === 'granted';
async function note(folder, name, words) {
  const d = await folder.getDirectoryHandle('.easel', {create: true}), w = await (await d.getFileHandle(name, {create: true})).createWritable();
  await w.write(JSON.stringify(words, null, 1) + '\n'); await w.close();
}
async function read(folder, name) { try { return JSON.parse(await (await (await (await folder.getDirectoryHandle('.easel')).getFileHandle(name)).getFile()).text()); } catch { return null; } }
/** This install of easel, by a name that says nothing about the student. */
export async function install() { let k = await get('install'); if (!k) await set('install', k = crypto.randomUUID()); return k; }
/** What easel is doing in this folder. The easel command reads it, to follow an update that it asked for, and to stay out of the way of any other. */
export async function answer(folder, words) {
  // The next update can start before the command has read its answer, so the last three answers stay in the file.
  let done = (await get('answers')) || {};
  if (words.id && words.state === 'done') await set('answers', done = Object.fromEntries([...Object.entries(done).filter(([k]) => k !== words.id).slice(-2), [words.id, words]]));
  // Windows refuses a write while the easel command reads the file, so a refused write gets more tries.
  for (let i = 0; i < 5; i++) {
    try { if (await allowed(folder)) await note(folder, 'last-update.json', {...words, at: Date.now(), install: await install(), done}); return; } catch { await new Promise(r => setTimeout(r, 150)); }
  }
}
/** The easel command is updating this folder itself, and says so every 4 seconds. Two updates at once would mix their notes. */
export async function commandBusy(folder) { const c = await read(folder, 'command.json'); return !!c && Math.abs(Date.now() - c.at) < 20000; }
/** easel is updating this folder in another browser, or on another computer that shares it. */
export async function othersBusy(folder) { const a = await read(folder, 'last-update.json'); return !!a && a.state === 'running' && a.install !== await install() && Math.abs(Date.now() - a.at) < 20000; }
/** extension.json says that easel's extension keeps this folder, and for which units. A synced folder can have easel on
 *  several computers, so each install has a line of its own. `units` null: the student chose another folder. */
export async function keep(folder, units) {
  try {
    if (!await allowed(folder)) return;
    const me = await install(), old = Date.now() - 90 * 864e5;        // a browser that no longer has easel leaves its line behind
    const installs = Object.fromEntries(Object.entries((await read(folder, 'extension.json'))?.installs || {}).filter(([, v]) => v && Date.parse(v.updated) > old));
    if (units) installs[me] = {id: chrome.runtime.id, browser: BROWSER, os: OS, units, updated: new Date().toISOString()}; else delete installs[me];
    await note(folder, 'extension.json', {installs});
  } catch { /* the notes do not need it */ }
}
export const channel = () => new BroadcastChannel('easel');
