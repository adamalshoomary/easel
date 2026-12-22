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
/** An agent or a terminal asked for this update. It reads the answer from .easel/last-update.json in the notes folder. */
export async function answer(folder, words) {
  try {
    if (!folder || await folder.queryPermission({mode: 'readwrite'}) !== 'granted') return;
    const d = await folder.getDirectoryHandle('.easel', {create: true}), h = await d.getFileHandle('last-update.json', {create: true}), w = await h.createWritable();
    await w.write(JSON.stringify(words, null, 1) + '\n'); await w.close();
  } catch { /* the page itself shows what is wrong */ }
}
export const channel = () => new BroadcastChannel('easel');
