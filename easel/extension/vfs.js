// The student's folder, as the note writer sees it.
//
// The note writer is easel.py, which reads and writes files at once. Chrome's folder access answers later. So the
// worker lists the folder first, gives easel.py a copy in memory, and writes the differences back after each unit.
// A file's bytes are read only when easel.py asks for them, so a folder with gigabytes of slides costs no memory.
const reader = new FileReaderSync();

function lazyOps(FS, file) {
  if (lazyOps.made) return lazyOps.made;
  const node = file.node_ops, stream = file.stream_ops;
  const load = (n) => {          // a write turns the file into ordinary bytes in memory
    let data; try { data = new Uint8Array(reader.readAsArrayBuffer(n.blob)); } catch { throw new FS.ErrnoError(29); }
    n.contents = data; n.usedBytes = data.length; n.blob = null; n.node_ops = node; n.stream_ops = stream;
  };
  return lazyOps.made = {
    node: {...node,
      getattr: (n) => ({...node.getattr(n), size: n.blob.size, blocks: Math.ceil(n.blob.size / 4096)}),
      setattr: (n, a) => {
        if (a.size === 0) { n.blob = null; n.contents = new Uint8Array(0); n.usedBytes = 0; n.node_ops = node; n.stream_ops = stream; } else if (a.size !== undefined) load(n);
        const {size, ...rest} = a;
        node.setattr(n, rest);
      }},
    stream: {...stream,
      read: (s, buffer, offset, length, position) => {
        if (!s.node.blob) return stream.read(s, buffer, offset, length, position);
        const part = s.node.blob.slice(position, position + length);
        if (!part.size) return 0;
        // Chrome refuses to read a file that changed on disk after easel listed it. easel.py then sees a read error.
        let data; try { data = new Uint8Array(reader.readAsArrayBuffer(part)); } catch { throw new FS.ErrnoError(29); }
        buffer.set(data, offset);
        return part.size;
      },
      write: (s, ...a) => { if (s.node.blob) load(s.node); return stream.write(s, ...a); },
      llseek: (s, offset, whence) => {
        if (!s.node.blob) return stream.llseek(s, offset, whence);
        const p = offset + (whence === 1 ? s.position : whence === 2 ? s.node.blob.size : 0);
        if (p < 0) throw new FS.ErrnoError(28);
        return p;
      }},
  };
}

export function putBlob(FS, path, blob, mtime) {
  FS.writeFile(path, '');
  const n = FS.lookupPath(path).node, ops = lazyOps(FS, {node_ops: n.node_ops, stream_ops: n.stream_ops});
  n.blob = blob; n.node_ops = ops.node; n.stream_ops = ops.stream;
  if (mtime) n.mtime = n.ctime = mtime;
  return n;
}

const nodeBlob = (n) => n.blob || new Blob([n.contents.subarray(0, n.usedBytes)]);
async function sameBytes(a, b) {
  if (a.size !== b.size) return false;
  const [x, y] = await Promise.all([a.arrayBuffer(), b.arrayBuffer()]);
  const p = new Uint8Array(x), q = new Uint8Array(y);
  for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return false;
  return true;
}

export class Folder {
  constructor(FS, handle, mount) {
    this.FS = FS; this.handle = handle; this.mount = mount;
    this.known = new Map();      // path below the mount -> {blob, size, time}, as the folder on disk holds it
    this.dirs = new Set(['']);
    FS.mkdirTree(mount);
  }

  /**
   * Windows stops at 259 characters for a whole path, and the browser adds 7 (`.crswap`) while it writes. No page learns
   * where the student's folder is. So easel measures the longest name that can be written right in the folder: every path
   * below the folder has the same room. null: this system has no such limit (Q63).
   */
  async room() {
    if (!/^Windows$/.test(navigator.userAgentData?.platform || '')) return null;
    const MARK = 'easel measures how long a name can be ';
    for await (const n of this.handle.keys()) if (n.startsWith(MARK)) await this.handle.removeEntry(n).catch(() => {});     // the browser closed during an earlier measurement
    const fits = async (n) => {
      const name = MARK.padEnd(n, '-');
      try { await (await (await this.handle.getFileHandle(name, {create: true})).createWritable()).close(); return true; } catch { return false; } finally { await this.handle.removeEntry(name).catch(() => {}); }
    };
    let low = MARK.length, high = 249;              // one name alone stops at 255, so at 248 with the browser's ending
    while (high - low > 1) { const n = (low + high) >> 1; if (await fits(n)) low = n; else high = n; }
    return low;
  }

  async dir(path, create) {
    let d = this.handle;
    for (const part of path.split('/').filter(Boolean)) d = await d.getDirectoryHandle(part, {create});
    return d;
  }

  /** List folders below `path` for `depth` levels, and every file in the folders that `whole` accepts. */
  async scan(whole, depth = 5, skip = () => false) {
    const walk = async (h, path, left, all) => {
      const jobs = [];
      for await (const [name, k] of h.entries()) {
        const p = path ? path + '/' + name : name;
        if (k.kind === 'directory') {
          const take = all || whole(name, p);
          if (!take && (left <= 0 || name.startsWith('.') || skip(name))) continue;
          this.dirs.add(p); this.FS.mkdirTree(this.mount + '/' + p);
          jobs.push(walk(k, p, left - 1, take));
        } else if (all) jobs.push(this.load(k, p));
      }
      await Promise.all(jobs);
    };
    await walk(this.handle, '', depth, whole('', ''));
  }

  async load(k, p) {
    let f;
    try { f = await k.getFile(); } catch (e) {
      // The command writes paths of any length, and the browser on Windows cannot open the longest ones. easel.py gets
      // an empty stand-in: it sees that the file is there and leaves it alone. A note that cannot be read stops the update.
      if (!/\/Files\//.test(p)) throw e;
      const blob = new Blob([]);
      putBlob(this.FS, this.mount + '/' + p, blob);
      this.known.set(p, {blob, size: 0, time: 0, shut: true});
      return;
    }
    // Text is read now, so that a note the student saves during the update cannot stop it. Slides and PDFs wait.
    const blob = /\.(md|json|txt)$/i.test(p) && f.size < 20e6 ? new Blob([await f.arrayBuffer()]) : f;
    putBlob(this.FS, this.mount + '/' + p, blob, f.lastModified);
    this.known.set(p, {blob, size: f.size, time: f.lastModified});
  }

  /** Before easel.py reads the notes: take in what the student changed while Canvas was read. */
  async refresh(top) {
    const seen = new Set();
    const walk = async (h, path) => {
      for await (const [name, k] of h.entries()) {
        const p = path + '/' + name;
        if (k.kind === 'directory') {
          if (!this.dirs.has(p)) { this.dirs.add(p); this.FS.mkdirTree(this.mount + '/' + p); }
          await walk(k, p);
          continue;
        }
        seen.add(p);
        const old = this.known.get(p);
        if (old && old.shut) continue;
        const f = await k.getFile().catch(() => null);
        if (!f || !old || old.size !== f.size || old.time !== f.lastModified) await this.load(k, p);
      }
    };
    let h; try { h = await this.dir(top); } catch { return; }
    await walk(h, top);
    for (const p of [...this.known.keys()]) if (p.startsWith(top + '/') && !seen.has(p)) {
      this.known.delete(p);
      try { this.FS.unlink(this.mount + '/' + p); } catch { /* gone already */ }
    }
  }

  tree(top) {
    const files = new Map(), dirs = [];
    const walk = (node, path) => {
      for (const [name, n] of Object.entries(node.contents)) {
        const p = path ? path + '/' + name : name;
        if (this.FS.isDir(n.mode)) { dirs.push(p); walk(n, p); } else files.set(p, n);
      }
    };
    let root; try { root = this.FS.lookupPath(this.mount + (top ? '/' + top : '')).node; } catch { return {files, dirs}; }
    if (top) dirs.push(top);
    walk(root, top || '');
    return {files, dirs};
  }

  /** `fresh`: no file had this name, so the empty one that a failed write leaves is easel's own. */
  async put(p, blob, fresh = false) {
    const cut = p.lastIndexOf('/'), d = await this.dir(p.slice(0, Math.max(cut, 0)), true), name = p.slice(cut + 1);
    const h = await d.getFileHandle(name, {create: true});
    let w = null;
    try { w = await h.createWritable(); await w.write(blob); await w.close(); } catch (e) {
      if (w) await w.abort().catch(() => {});
      if (fresh) await h.getFile().then(f => f.size ? null : d.removeEntry(name)).catch(() => {});
      throw e;
    }
    return h.getFile();
  }
  async file(p) {
    const cut = p.lastIndexOf('/');
    try { return await (await (await this.dir(p.slice(0, Math.max(cut, 0)))).getFileHandle(p.slice(cut + 1))).getFile(); } catch { return null; }
  }
  async remove(p) { const cut = p.lastIndexOf('/'); await (await this.dir(p.slice(0, Math.max(cut, 0)))).removeEntry(p.slice(cut + 1)); }

  /** Chrome closed in the middle of the last update: finish the renames that it stopped in. Before `scan`. */
  async recover(top, moves) {
    if (!await this.file(top + '/.easel/unfinished.jsonl')) return;          // the unit is whole, or this is another folder
    const same = (f, was) => !!f && !!was && f.size === was.size && f.lastModified === was.time;
    const targets = new Set(moves.map(m => m.to)), old = new Map();
    for (const m of moves) old.set(m.from, await this.file(m.from));
    for (const m of moves) {
      const from = old.get(m.from), to = m.from.toLowerCase() === m.to.toLowerCase() ? null : await this.file(m.to);
      if (to && to.size && !same(to, m.toWas)) continue;                      // the new note is in place
      const edited = from && !targets.has(m.from) && !same(from, m.was);      // the student wrote in the note after the stop
      const blob = edited || !m.blob ? from : m.blob;
      if (!blob) continue;
      const bytes = new Blob([await blob.arrayBuffer()]);
      if (!to && from && m.from !== m.to && m.from.toLowerCase() === m.to.toLowerCase()) await this.remove(m.from).catch(() => {});
      await this.put(m.to, bytes);
      if (edited && m.from.toLowerCase() !== m.to.toLowerCase()) await this.remove(m.from).catch(() => {});
    }
    for (const m of moves) if (!targets.has(m.from) && m.from.toLowerCase() !== m.to.toLowerCase() && same(await this.file(m.from), m.was) && await this.file(m.to)) await this.remove(m.from).catch(() => {});
  }

  /** Chrome makes a new file empty, and fills it at the end. After a stop, remove the empty files that easel was filling. */
  async tidy() {
    for (const list of [...this.known.keys()].filter(p => p.endsWith('/.easel/unfinished.jsonl'))) {
      const top = list.slice(0, -'/.easel/unfinished.jsonl'.length), names = new Set(['manifest.json', 'report.txt', 'coverage.md', 'coverage.json'].map(n => top + '/.easel/' + n));
      for (const line of (await this.known.get(list).blob.text()).split('\n')) {
        let x; try { x = JSON.parse(line); } catch { continue; }
        for (const y of [x.note, x.files, x.texts, x.transcripts, x.feedback && {path: x.feedback.entry.pdf}]) if (y && y.path) names.add(top + '/' + y.path);
      }
      for (const [p, k] of [...this.known]) if ((names.has(p) && !k.size && !k.shut) || (p.endsWith('.crswap') && names.has(p.slice(0, -7)))) {
        await this.remove(p).catch(() => {});
        this.known.delete(p); this.FS.unlink(this.mount + '/' + p);
      }
    }
  }

  /**
   * Write what easel.py changed below `top`. Chrome can close at any point in here, so the order is fixed:
   * 1. easel.py's own list of what it is about to write (`journal`), which its next run reads (Q38). With renames, `mark`
   *    names this install in it: only this browser holds the texts that move, so nobody else may take over the unit.
   * 2. Renames. `keep` holds them until the end, so that `recover` can finish them.
   * 3. Files, then easel's reports, then notes, then the manifest.
   * 4. Deletions, and the list last. The manifest and the end of the list wait until every other file is in place.
   */
  async flush(top, {journal = '', renames = [], keep = async () => {}, mark = ''} = {}) {
    const {files, dirs} = this.tree(top), under = (p) => !top || p === top || p.startsWith(top + '/');
    const out = {written: 0, same: 0, deleted: 0, bytes: 0, clash: [], failed: []};
    const list = top + '/.easel/unfinished.jsonl', name = (p) => p.toLowerCase();
    const rank = (p) => /\/\.easel\/manifest\.json$/.test(p) ? 3 : /\/Files\//.test(p) ? 0 : /\/\.easel\//.test(p) ? 1 : 2;
    const todo = new Map([...files].filter(([p, n]) => { const k = this.known.get(p); return !(k && n.blob && n.blob === k.blob); }));

    const one = async (p, n, own = false) => {
      const k = this.known.get(p), blob = nodeBlob(n);
      if (k && await sameBytes(k.blob, blob).catch(() => false)) { out.same++; return; }
      try {
        const now = own ? null : await this.file(p);
        if (now && (!k || now.size !== k.size || now.lastModified !== k.time)) { out.clash.push(p); return; }     // the student saved it a moment ago
        if (k && k.shut) throw new Error('its whole path is too long for this browser');
        const f = await this.put(p, blob, !own && !now);
        const held = f.size < 20e6 ? blob : f;          // a large file is read from the folder from now on
        this.known.set(p, {blob: held, size: f.size, time: f.lastModified});
        putBlob(this.FS, this.mount + '/' + p, held, f.lastModified);
        out.written++; out.bytes += f.size;
      } catch (e) { out.failed.push(p + ': ' + (e && e.message || e)); }
    };
    const drop = async (p) => {
      const k = this.known.get(p), now = await this.file(p);
      if (now && (now.size !== k.size || now.lastModified !== k.time)) { out.clash.push(p); return false; }
      try { if (now) { await this.remove(p); out.deleted++; } } catch (e) { out.failed.push(p + ': ' + e.message); return false; }
      this.known.delete(p);
      return true;
    };

    // A note that got a new name, and a file that moved: its bytes are the ones that the old name had.
    const gone = [...this.known.keys()].filter(p => under(p) && p !== list && !files.has(p)), bytes = new Map(gone.map(p => [this.known.get(p).blob, p]));
    const moves = renames.filter(([a, c]) => this.known.has(a) && files.has(c)).map(([from, to]) => ({from, to, blob: nodeBlob(files.get(to))}));
    for (const [p, n] of files) if (n.blob && !this.known.has(p) && bytes.has(n.blob)) moves.push({from: bytes.get(n.blob), to: p, blob: null});
    // The student saved a note a moment ago, under a name that is about to change: leave the whole unit for the next run.
    for (const m of moves) { const k = this.known.get(m.from), now = await this.file(m.from); if (!now || now.size !== k.size || now.lastModified !== k.time) out.clash.push(m.from); }
    if (out.clash.length) return out;

    for (const d of dirs) if (!this.dirs.has(d)) { await this.dir(d, true); this.dirs.add(d); }
    if (journal && todo.size) {
      const lines = new Blob([journal, moves.length && mark ? JSON.stringify({extension: mark}) + '\n' : '']), f = await this.put(list, lines);
      this.known.set(list, {blob: lines, size: f.size, time: f.lastModified});
    }
    if (moves.length) {
      const was = (p) => { const k = this.known.get(p); return k ? {size: k.size, time: k.time} : null; };
      await keep(moves.map(m => ({...m, was: was(m.from), toWas: was(m.to)})));
      const stay = new Set(moves.map(m => m.to));
      for (const m of moves) {
        if (m.from !== m.to && name(m.from) === name(m.to) && !stay.has(m.from) && !await drop(m.from)) continue;     // only capitals differ
        if (todo.has(m.to)) await one(m.to, todo.get(m.to), this.known.has(m.to));
        todo.delete(m.to);
      }
    }

    const order = [...todo];
    for (const r of [0, 1, 2]) {
      const part = order.filter(([p]) => rank(p) === r);
      await Promise.all(Array.from({length: 6}, async () => { while (part.length) await one(...part.shift()); }));
    }
    // The manifest says what easel wrote. With a file missing, the list stays, and the next run works from it.
    const whole = () => !out.failed.length && !out.clash.length;
    if (whole()) for (const [p, n] of order) if (rank(p) === 3) await one(p, n);
    if (whole()) {
      for (const p of gone) if (this.known.has(p)) await drop(p);
      if (this.known.has(list) && !files.has(list) && !out.failed.length) await drop(list);
      if (!out.failed.length) await keep(null);
    }
    const left = new Set(dirs);
    for (const d of [...this.dirs].filter(d => d && under(d) && !left.has(d)).sort((a, b) => b.length - a.length)) {
      const cut = d.lastIndexOf('/');
      await this.dir(d.slice(0, Math.max(cut, 0))).then(h => h.removeEntry(d.slice(cut + 1))).catch(() => {});      // refuses a folder that holds anything
      this.dirs.delete(d);
    }
    return out;
  }
}
