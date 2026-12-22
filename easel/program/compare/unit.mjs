// Runs one trial with the browser build of the Go program, for compare.py --wasm. It stands where the extension stands:
// it puts the folder into memory, sends the Canvas data and the downloads, and writes the changes back.
//
//     node unit.mjs WASM_EXEC_JS EASEL_WASM SPEC
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const [execJs, wasm, specPath] = process.argv.slice(2);
globalThis.require ??= undefined;
vm.runInThisContext(fs.readFileSync(execJs, 'utf8'));
const go = new Go();
go.env = {EASEL_HOME: process.env.EASEL_HOME, EASEL_TEST_NOW: process.env.EASEL_TEST_NOW, EASEL_TEST_VERSION: process.env.EASEL_TEST_VERSION};
const ready = new Promise(r => { globalThis.easelReady = r; });
const {instance} = await WebAssembly.instantiate(fs.readFileSync(wasm), go.importObject);
go.run(instance);
await ready;

const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const e = easelOpen(), home = process.env.EASEL_HOME;
const fail = why => { console.log('FAILED ' + why); };
const check = x => { if (x && x.error) throw new Error(x.error); return x; };
const load = dir => {
  for (const d of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, d.name);
    if (d.isDirectory()) { load(p); continue; }
    const st = fs.statSync(p);
    // A large file waits on disk, as it does in the extension.
    check(e.disk.put(p, st.size, st.mtimeMs, st.size > 100000 ? () => new Uint8Array(fs.readFileSync(p)) : new Uint8Array(fs.readFileSync(p))));
  }
};
load(spec.root); load(home);
const save = () => {
  for (const c of check(e.disk.changes())) {
    if (c.path.startsWith(home) && !spec.save) continue;
    if (c.gone) {
      fs.rmSync(c.path, {force: true});
      if (!fs.readdirSync(path.dirname(c.path)).length) fs.rmdirSync(path.dirname(c.path));
      continue;
    }
    fs.mkdirSync(path.dirname(c.path), {recursive: true});
    fs.writeFileSync(c.path, c.from ? fs.readFileSync(c.from) : c.bytes);
  }
};
const text = fs.readFileSync(spec.bundle, 'utf8'), b = JSON.parse(text), code = b.unit;
try {
  check(e.open({canvas: b.origin || 'https://canvas.example.edu', root: spec.root, run: 'trial', units: [code], media: spec.media, tidy: spec.tidy, resetEdited: spec.reset_edited}));
  const {need, feedback} = check(e.bundle(code, text));
  for (const id of need) {
    const p = (spec.received || {})[id];
    if (p) check(e.file(code, id, new Uint8Array(fs.readFileSync(p)))); else check(e.failed(code, id, (spec.failed || {})[id] || '500'));
  }
  check(e.write(code));
  if (spec.feedback && Object.keys(spec.feedback).length) check(e.feedback(JSON.stringify(spec.feedback)));
  console.log(e.finish().units[0].summary);
} catch (x) { fail(x.message); }
save();
process.exit(0);
