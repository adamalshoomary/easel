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

// ---- two small files in .easel in the notes folder, for the easel command and for agents (Q56)
const allowed = async (folder) => !!folder && await folder.queryPermission({mode: 'readwrite'}) === 'granted';
async function note(folder, name, words) {
  const d = await folder.getDirectoryHandle('.easel', {create: true}), w = await (await d.getFileHandle(name, {create: true})).createWritable();
  await w.write(JSON.stringify(words, null, 1) + '\n'); await w.close();
}
/** This install of easel, by a name that says nothing about the student. */
async function install() { let k = await get('install'); if (!k) await set('install', k = crypto.randomUUID()); return k; }
/** An agent or a terminal asked for this update. It reads the answer from .easel/last-update.json. */
export async function answer(folder, words) {
  // Windows refuses a write while the easel command reads the file, so a refused write gets more tries.
  for (let i = 0; i < 5; i++) {
    try { if (await allowed(folder)) await note(folder, 'last-update.json', {...words, install: await install()}); return; } catch { await new Promise(r => setTimeout(r, 150)); }
  }
}
/** extension.json says that easel's extension keeps this folder, and for which units. A synced folder can have easel on
 *  several computers, so each install has a line of its own. `units` null: the student chose another folder. */
export async function keep(folder, units) {
  try {
    if (!await allowed(folder)) return;
    let installs = {};
    try { installs = JSON.parse(await (await (await (await folder.getDirectoryHandle('.easel')).getFileHandle('extension.json')).getFile()).text()).installs || {}; } catch { /* the first one */ }
    const me = await install();
    if (units) installs[me] = {id: chrome.runtime.id, browser: BROWSER, units, updated: new Date().toISOString()}; else delete installs[me];
    await note(folder, 'extension.json', {installs});
  } catch { /* the notes do not need it */ }
}
export const channel = () => new BroadcastChannel('easel');
