"""The Chrome extension in a Chrome of its own, for tests on the fictional Canvas of fake_canvas.py."""
import base64
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "skills" / "easel" / "scripts"), str(HERE.parent / "tools")]
import build_extension  # noqa: E402
import easel  # noqa: E402

IDB = "const {get,set}=await import('/store.js');"
UNIT = "EAS101 Study Methods"
UNITS = [{"code": "EAS101", "course_id": 40123, "name": "Study Methods"}]
STOPPER = """
{ // Test copy only. Change number `stopAt` in the folder or in Chrome's storage never happens, as when Chrome is closed.
  const db = () => new Promise(ok => { const r = indexedDB.open('easel', 1); r.onsuccess = () => ok(r.result); });
  const kv = async (m, f) => { const d = await db(); return new Promise(ok => { const t = d.transaction('kv', m), q = f(t.objectStore('kv')); t.oncomplete = () => { d.close(); ok(q.result); }; }); };
  let n = 0, at = kv('readonly', s => s.get('stopAt'));
  const guard = (proto, name) => { const f = proto[name]; proto[name] = async function (...a) { const stop = await at; n++; if (stop && n >= stop) { await kv('readwrite', s => s.put(n, 'stopped')); return new Promise(() => {}); } return f.apply(this, a); }; };
  guard(FileSystemFileHandle.prototype, 'createWritable'); guard(FileSystemDirectoryHandle.prototype, 'removeEntry');
}
"""


def build(ext, pyodide, stopper=False, extra="", stuck=None, **manifest):
    """A test copy. Its manifest gives access to 127.0.0.1 from the start, because a script cannot click Chrome's own window."""
    build_extension.build(Path(ext), Path(pyodide))
    m = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
    m["host_permissions"] = ["http://127.0.0.1/*", "https://*.instructure.com/*"]
    m.update(manifest)
    m = {k: v for k, v in m.items() if v is not None}
    (ext / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    if stuck:                      # so many milliseconds without news from Canvas, in place of 15 minutes
        e = ext / "engine.js"
        t = e.read_text(encoding="utf-8")
        assert t.count("const STUCK = 15 * 60000;") == 1
        e.write_text(t.replace("const STUCK = 15 * 60000;", f"const STUCK = {stuck};"), encoding="utf-8")
    w = ext / "worker.js"
    w.write_text(w.read_text(encoding="utf-8") + (STOPPER if stopper else "") + extra, encoding="utf-8")
    return ext


class Lab:
    def __init__(s, ext, prof, visible=False, extra=()):
        s.prof = prof
        s.c = easel.Chrome(easel.find_chrome(), s.prof, visible=visible, extra=["--enable-unsafe-extension-debugging", *extra])
        s.id = s.c.call("Extensions.loadUnpacked", {"path": str(ext)})["id"]
        s.sess = {}
    def targets(s): return s.c.call("Target.getTargets", {"filter": [{}]})["targetInfos"]
    def attach(s, tid):
        if tid not in s.sess: s.sess[tid] = s.c.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        return s.sess[tid]
    def page(s, path="page.html"):
        t = s.c.call("Target.createTarget", {"url": f"chrome-extension://{s.id}/{path}"})["targetId"]
        time.sleep(.8); return s.attach(t)
    def pages(s): return [t for t in s.targets() if t["type"] == "page"]
    def js(s, ses, e, timeout=20, gesture=False):
        r = s.c.call("Runtime.evaluate", {"expression": e, "awaitPromise": True, "returnByValue": True, "userGesture": gesture}, session=ses, timeout=timeout)
        if "exceptionDetails" in r: raise RuntimeError(json.dumps(r["exceptionDetails"])[:900])
        return r["result"].get("value")
    def shot(s, ses, f, w=None, h=None):
        if w: s.c.call("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1.5, "mobile": False}, session=ses); time.sleep(.3)
        Path(f).write_bytes(base64.b64decode(s.c.call("Page.captureScreenshot", {"format": "png"}, session=ses)["data"]))
    def sw(s):
        for t in s.targets():
            if t["type"] == "service_worker" and s.id in t["url"]: return s.attach(t["targetId"])
    def put(s, p, **kv): s.js(p, "(async()=>{" + IDB + "".join(f"await set({json.dumps(k)},{json.dumps(v)});" for k, v in kv.items()) + "})()")
    def get(s, p, k): return json.loads(s.js(p, "(async()=>{" + IDB + f"return JSON.stringify((await get({json.dumps(k)}))??null)" + "})()"))
    def running(s, p): return s.js(p, "chrome.runtime.sendMessage({to:'background',name:'running'}).then(r=>r.value)")
    def start(s, p, **o):
        s.put(p, last=None, stopped=None)
        s.js(p, "chrome.runtime.sendMessage({to:'background',name:'start',options:%s});1" % json.dumps(o))
    def wait(s, p, limit=90, key="last"):
        end = time.time() + limit
        while time.time() < end:
            for k in ("last", "stopped"):
                r = s.get(p, k)
                if r:
                    if k == "last":
                        while s.running(p): time.sleep(.05)
                    return k, r
            time.sleep(.15)
        raise RuntimeError("the update did not end within %d s" % limit)
    def go(s, p, **o): s.start(p, **o); return s.wait(p)[1]
    def setup(s, p, canvas, units=UNITS, folder="notes", **kw):
        s.js(p, "(async()=>{" + IDB + "const r=await navigator.storage.getDirectory();await set('folder',await r.getDirectoryHandle('%s',{create:true}));await set('settings',%s);await set('last',null)})()" % (folder, json.dumps(dict({"canvas": canvas, "units": units, "auto": False}, **kw))))
    def pull(s, p, folder):
        r = s.js(p, """(async()=>{const out={};const walk=async(d,p)=>{for await(const [n,h] of d.entries()){if(h.kind==='directory')await walk(h,p+n+'/');else{const b=new Uint8Array(await (await h.getFile()).arrayBuffer());let s='';for(let i=0;i<b.length;i+=8192)s+=String.fromCharCode(...b.subarray(i,i+8192));out[p+n]=btoa(s)}}};
const r=await navigator.storage.getDirectory();await walk(await r.getDirectoryHandle('%s',{create:true}),'');return JSON.stringify(out)})()""" % folder, timeout=60)
        return {k: base64.b64decode(v) for k, v in json.loads(r).items()}
    def push(s, p, folder, files):
        s.js(p, """(async()=>{const m=%s,root=await navigator.storage.getDirectory();try{await root.removeEntry('%s',{recursive:true})}catch{}const r=await root.getDirectoryHandle('%s',{create:true});for(const [k,v] of Object.entries(m)){const c=k.split('/');let d=r;for(const x of c.slice(0,-1))d=await d.getDirectoryHandle(x,{create:true});const w=await (await d.getFileHandle(c.at(-1),{create:true})).createWritable();await w.write(Uint8Array.from(atob(v),c=>c.charCodeAt(0)));await w.close()}})()""" % (json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}), folder, folder), timeout=60)
    def close(s, keep=False):
        s.c.close()
        if not keep: shutil.rmtree(s.prof, ignore_errors=True)

