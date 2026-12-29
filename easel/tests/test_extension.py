"""Q57: the Chrome extension on the fictional Canvas, in a Chrome of its own. CI runs it on macOS, Windows and Linux.

The page is used by clicks. Two parts of a student's first use cannot run here: Chrome's own permission window, and its
folder window. The test copy holds the permission from the start, and the folder is in Chrome's private storage.

The extension carries Python for the browser. `npm install` in easel/tests/browser puts it there. Without it, or without
Google Chrome, the test is skipped, unless EASEL_NEED_CHROME is set, as in CI.
"""
import base64
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import extension_lab as lab
import fake_canvas
import test_whole_command as whole

easel = lab.easel
PYODIDE = Path(os.environ.get("EASEL_PYODIDE") or lab.HERE / "browser" / "node_modules" / "pyodide")
WEEK1, WEEK2 = "3 Weeks/Week 01 - Getting started.md", "3 Weeks/Week 02 - Taking notes.md"
PAGE1 = f"/api/v1/courses/{fake_canvas.CID}/pages/01-|-welcome-to-eas101"
HISTORY = ("INDEX.md",)          # it holds one line for each run
LONG = ("Group 12 final submission for the collaborative project with all appendices, the signed cover sheet and the "
        "statement of who wrote which part of the report")
HOSTS = ["http://127.0.0.1/*", "http://canvadocs.localhost/*", "https://*.instructure.com/*"]
WINDOWS = """
{ // Test copy only. Windows stops at 259 characters for a whole path, and this notes folder has a path of `deep`.
  Object.defineProperty(navigator, 'userAgentData', {value: {platform: 'Windows'}});
  const deep = %d, root = navigator.storage.getDirectory().then(r => r.getDirectoryHandle('Uni notes', {create: true}));
  const limit = (name, more) => { const f = FileSystemFileHandle.prototype[name]; FileSystemFileHandle.prototype[name] = async function (...a) {
    const at = await (await root).resolve(this);
    if (at && deep + 1 + at.join('/').length + more > 259) throw new DOMException('A requested file or directory could not be found at the time an operation was processed.', 'NotFoundError');
    return f.apply(this, a); }; };
  limit('createWritable', 7); limit('getFile', 0);
}
"""
REFUSE = """
{ // Test copy only. The disk refuses the student's file and its marked-up copy.
  const f = FileSystemFileHandle.prototype.createWritable;
  FileSystemFileHandle.prototype.createWritable = async function (...a) { if (/^Group 12.*[.]pdf$/.test(this.name)) throw new DOMException('refused', 'NotFoundError'); return f.apply(this, a); };
}
"""


class StorePackage(unittest.TestCase):
    def test_the_package_for_the_store(self):
        """Google wants the manifest at the top, and a reason for each site that easel may ask for."""
        if not (PYODIDE / "pyodide.mjs").exists():
            self.skipTest("pyodide is not in easel/tests/browser: run npm install there")
        top = Path(tempfile.mkdtemp(prefix="easel-q58-"))
        self.addCleanup(shutil.rmtree, top, True)
        lab.build_extension.build(top / "extension", PYODIDE)
        lab.build_extension.pack(top / "extension", top / "store.zip")
        with zipfile.ZipFile(top / "store.zip") as z:
            names = z.namelist()
            m = json.loads(z.read("manifest.json"))
            self.assertEqual(z.read("easel.py"), (lab.HERE.parent / "skills" / "easel" / "scripts" / "easel.py").read_bytes())
        self.assertEqual(sorted(names), sorted(f.relative_to(top / "extension").as_posix() for f in (top / "extension").rglob("*") if f.is_file()))
        self.assertEqual(m["optional_host_permissions"], ["https://*/*"])
        self.assertNotIn("host_permissions", m)
        for icon in m["icons"].values():
            self.assertIn(icon, names)
        self.assertNotIn("key", m)
        lab.build_extension.build(top / "local", PYODIDE, local=True)
        key = base64.b64decode(json.loads((top / "local" / "manifest.json").read_text(encoding="utf-8"))["key"])
        ident = "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(key).hexdigest()[:32])
        self.assertTrue(easel.EXTENSION_STORE.endswith("/" + ident), "a local copy has the ID that the command and the skill name")


class Extension(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        for missing, what in ((not easel.find_chrome(), "Google Chrome is not installed"), (not (PYODIDE / "pyodide.mjs").exists(), "pyodide is not in easel/tests/browser: run npm install there")):
            if missing:
                if os.environ.get("EASEL_NEED_CHROME"):
                    self.fail(what + ", and EASEL_NEED_CHROME is set")
                self.skipTest(what)
        env = mock.patch.dict(os.environ, {"TZ": "UTC0"})       # the notes show times in the computer's time zone
        env.start()
        self.addCleanup(env.stop)
        self.top = Path(tempfile.mkdtemp(prefix="easel-q57-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.site = fake_canvas.FakeCanvas()
        self.addCleanup(self.site.close)
        self.lab = None
        self.addCleanup(self.end)

    def end(self):
        if self.lab:
            self.lab.c.close()
            self.lab = None

    def begin(self, name="extension", **kw):
        ext = self.top / name
        if not ext.exists():
            lab.build(ext, PYODIDE, **kw)
        self.lab = lab.Lab(ext, self.top / ("chrome-" + name))
        return self.lab

    # ---- the page
    def view(self):
        try:
            return self.lab.js(self.page, "[...document.querySelectorAll('section')].filter(s=>!s.hidden).map(s=>s.id).join()") or ""
        except RuntimeError:
            return ""           # the page is loading

    def until(self, part, limit=90):
        end = time.time() + limit
        while time.time() < end:
            if self.view() == part:
                return
            time.sleep(.1)
        self.fail(f"the page shows {self.view()!r}, not {part!r}: " + str(self.lab.js(self.page, "document.body.innerText"))[:800])

    def reload(self):
        """Load the page again and wait for the new one. The old one still answers for a moment."""
        self.lab.js(self.page, "window.before=true;setTimeout(()=>location.reload(),0);1")
        end = time.time() + 30
        while time.time() < end:
            try:
                if not self.lab.js(self.page, "!!window.before"):
                    return self.until("ready", 30)
            except RuntimeError:
                pass            # the page is loading
            time.sleep(.05)
        self.fail("the page did not load again")

    def click(self, sel):
        self.assertTrue(self.lab.js(self.page, "(()=>{const b=document.querySelector(%s);if(!b||b.disabled||!b.offsetParent)return false;b.click();return true})()" % json.dumps(sel), gesture=True), f"{sel} cannot be clicked")

    def title(self):
        return self.lab.js(self.page, "document.getElementById('title').textContent")

    def update(self):
        self.click("#copy")
        self.until("running", 20)
        self.until("ready")

    # ---- the notes
    def notes(self):
        files = {k: v for k, v in self.lab.pull(self.page, "Uni notes").items() if not k.startswith(".easel/")}       # for the easel command (Q56)
        self.assertTrue(files and all(k.startswith(lab.UNIT + "/") for k in files), sorted(files)[:3])
        return {k[len(lab.UNIT) + 1:]: v for k, v in files.items() if "/.easel/" not in k}

    def masked(self, files):
        return whole.WholeCommand.masked(self, files)

    def assertSame(self, want, got, skip=()):
        want, got = ({k: v for k, v in x.items() if k not in skip} for x in (want, got))
        self.assertEqual(sorted(want), sorted(got))
        self.assertEqual([k for k in want if want[k] != got[k]], [])

    def test_first_use_then_updates(self):
        L = self.begin()
        own, end = [], time.time() + 20
        while not own and time.time() < end:
            own = [t for t in L.pages() if L.id in t["url"]]
            time.sleep(.1)
        self.assertEqual(len(own), 1, "easel's page opens by itself after the install")
        self.page = L.attach(own[0]["targetId"])
        self.until("find", 20)
        L.put(self.page, seen=self.site.origin)              # as after a click on easel's button in a Canvas tab
        L.js(self.page, "location.reload()")
        self.until("connect", 20)
        L.js(self.page, "window.showDirectoryPicker=async()=>(await navigator.storage.getDirectory()).getDirectoryHandle('Uni notes',{create:true})")
        term = lambda i, a, b: {"id": i, "name": f"Term {i}", "start_at": a, "end_at": b}
        now, last = term(1, "2020-01-01T00:00:00Z", "2099-01-01T00:00:00Z"), term(2, "2019-01-01T00:00:00Z", "2019-06-01T00:00:00Z")
        a, b = self.site.data["/api/v1/courses"]
        self.site.data["/api/v1/courses"] = [dict(a, term=now), dict(b, term=last), {"id": 5, "name": "Respect and Safety", "course_code": "SSS_Safety", "term": term(3, None, None)}]
        self.click("#go")
        self.until("ready", 20)
        self.assertEqual(L.js(self.page, "[...document.querySelectorAll('#units li')].map(x=>x.className+x.querySelector('b').textContent)"), ["EAS101"], "this semester's unit is ticked, and nothing else shows")
        self.update()
        self.assertEqual(self.title(), "Your notes are ready")
        first = self.notes()
        self.assertSame(whole.WholeCommand.expected(self), self.masked(first))

        self.update()
        self.assertEqual(self.title(), "Your notes are up to date")
        self.assertSame(first, self.notes(), HISTORY)

        # The student's own text stays, and the Canvas change arrives.
        files = L.pull(self.page, "Uni notes")
        files[f"{lab.UNIT}/{WEEK1}"] += b"\nmy own line\n"
        files[f"{lab.UNIT}/{WEEK2}"] = files[f"{lab.UNIT}/{WEEK2}"].replace(b"Two questions on", b"EDITED BY ME")
        files[f"{lab.UNIT}/mine.md"] = b"my file"
        L.push(self.page, "Uni notes", files)
        p = self.site.data[PAGE1]
        self.site.data[PAGE1] = dict(p, body=p["body"] + "<p>NEW CANVAS TEXT</p>", updated_at="2026-12-20T09:00:00+10:00")
        self.site.data["change_times"]["900102"] = "2026-12-20T09:00:00+10:00"
        self.click("#full")
        self.until("running", 20)
        self.until("ready")
        got = self.notes()
        self.assertIn(b"my own line", got[WEEK1])
        self.assertIn(b"NEW CANVAS TEXT", got[WEEK1])
        self.assertIn(b"EDITED BY ME", got[WEEK2])
        self.assertEqual(got["mine.md"], b"my file")

        # What was new stays on the page and in INDEX.md after an update that finds nothing (Q69).
        row = "(()=>{const l=document.querySelector('#units li');return [l.querySelector('.side').textContent,(l.querySelector('small')||{}).textContent]})()"
        side, new = L.js(self.page, row)
        self.assertEqual((side, "Week 1 changed" in new), ("Updated", True), new)
        self.update()
        self.assertEqual(L.js(self.page, row), ["No change", new + " (earlier today)"])
        got = self.notes()
        last = got["INDEX.md"].split(b"## Last update")[1].decode("utf-8")
        self.assertRegex(last, r"\n- \S+: no changes on Canvas\n- \S+: changed: Week 1")

        # Signed out of Canvas and of the university: the page asks, and every note stays.
        self.site.signed_in = False
        self.click("#copy")
        self.until("signin", 60)
        self.assertSame(got, self.notes())

    def test_an_update_that_chrome_ends(self):
        L = self.begin(stopper=True)
        self.page = p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        self.assertTrue(L.go(p)["ok"])
        U = lab.UNIT + "/"
        base, home = L.pull(p, "Uni notes"), L.pull(p, "easel")
        # Two notes whose names easel has to swap back, each with a line of the student.
        base[U + WEEK1], base[U + WEEK2] = base[U + WEEK2] + b"\nMine, week two.\n", base[U + WEEK1] + b"\nMine, week one.\n"
        record = U + ".easel/manifest.json"
        m = json.loads(base[record].decode("utf-8"))
        for n in m["notes"]:
            n["path"] = {WEEK1: WEEK2, WEEK2: WEEK1}.get(n["path"], n["path"])
        base[record] = json.dumps(m).encode("utf-8")
        modules = f"/api/v1/courses/{fake_canvas.CID}/modules"
        two = self.site.data[modules][1]
        self.site.data[modules] = self.site.data[modules] + [dict(two, id=504, name="Week 3: New", position=4, items=[dict(two["items"][0], id=900401)])]

        def fresh():
            L.push(p, "Uni notes", base)
            L.push(p, "easel", home)
            L.put(p, moves=None, stopAt=0)

        def seen():
            files = L.pull(p, "Uni notes")
            m = json.loads(files[record].decode("utf-8"))
            self.assertFalse([k for k in files if k.endswith("unfinished.jsonl")])
            notes = self.notes()
            notes["INDEX.md"] = notes["INDEX.md"].split(b"## Last update")[0]
            return notes, {n["path"]: bool(n.get("edited")) for n in m["notes"]}
        fresh()
        self.assertTrue(L.go(p)["ok"] and L.go(p)["ok"])
        want = seen()
        self.assertIn(b"Mine, week one.", want[0][WEEK1])
        self.assertIn(b"Mine, week two.", want[0][WEEK2])
        self.assertIn("3 Weeks/Week 03 - New.md", want[0])
        at = 1
        while True:
            fresh()
            L.put(p, stopAt=at)
            L.start(p)
            if L.wait(p)[0] == "last":
                break
            L.js(p, "chrome.runtime.sendMessage({to:'background',name:'finished',last:{ok:false,why:'stopped',at:0}}).then(()=>1)")
            # The texts of notes that change names wait in this browser. The folder says so, and the command keeps out of the unit.
            list_ = L.pull(p, "Uni notes").get(U + ".easel/unfinished.jsonl", b"").decode("utf-8")
            if L.get(p, "moves") and list_:
                self.assertEqual(json.loads(list_.strip().split("\n")[-1]), {"extension": L.get(p, "install")})
            L.put(p, stopAt=0)
            with self.subTest(change=at):
                self.assertTrue(L.go(p)["ok"])
                got = seen()
                self.assertSame(want[0], got[0])
                self.assertEqual(want[1], got[1])
            at += 1
        self.assertGreater(at, 8)

        # Chrome itself ends while Canvas is read. The next Chrome finds the notes whole, and finishes.
        fresh()
        self.site.hold(f"/api/v1/courses/{fake_canvas.CID}/assignment_groups")
        L.start(p)
        self.assertTrue(self.site.held.wait(60))
        L.c.proc.kill()
        L.c.proc.wait(30)
        self.site.release()
        self.end()
        time.sleep(1)
        L = self.begin()
        self.page = p = L.page()
        self.assertTrue(L.go(p)["ok"])
        self.assertSame(want[0], dict(self.notes(), **{"INDEX.md": want[0]["INDEX.md"]}))

    # ---- the easel command and agents
    def small(self, p, name, folder="Uni notes"):
        """One of the small files in .easel in the notes folder."""
        s = self.lab.js(p, "(async()=>{try{const r=await navigator.storage.getDirectory();return await (await (await (await (await r.getDirectoryHandle(%s)).getDirectoryHandle('.easel')).getFileHandle(%s)).getFile()).text()}catch{return ''}})()" % (json.dumps(folder), json.dumps(name)))
        return json.loads(s) if s else {}

    def ask(self, ref, more=""):
        """What the command does: it opens one address of the extension. Returns the new tab."""
        return self.lab.c.call("Target.createTarget", {"url": f"chrome-extension://{self.lab.id}/page.html#update={ref}{more}"})["targetId"]

    def answer(self, p, ref, state, limit=60):
        end, seen = time.time() + limit, []
        while time.time() < end:
            a = self.small(p, "last-update.json")
            if a.get("id") == ref:
                seen.append(a)
                if a["state"] == state:
                    return a, seen
            time.sleep(.05)
        self.fail(f"no {state!r} for {ref}: {seen[-1:]}")

    def test_the_command_asks_for_an_update(self):
        """Q56: no click, an answer in the notes folder, and a tab that closes by itself."""
        L = self.begin()
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        self.assertTrue(L.go(p)["ok"])
        lines = self.small(p, "extension.json")["installs"]
        (me, line), = lines.items()
        self.assertEqual({k: line[k] for k in ("id", "browser", "units")}, {"id": L.id, "browser": "Chrome", "units": ["EAS101"]})

        tab = self.ask("one", "&units=EAS101&full")
        done, seen = self.answer(p, "one", "done")
        self.assertTrue(done["ok"] and "full read" in done["summary"], done)
        self.assertEqual(done["install"], me)
        self.assertTrue(any(a["state"] == "running" and "EAS101" in a["units"] for a in seen), seen)
        end = time.time() + 10
        while any(x["targetId"] == tab for x in L.pages()) and time.time() < end:
            time.sleep(.1)
        self.assertFalse(any(x["targetId"] == tab for x in L.pages()), "the tab closes by itself")

        # The daily update is on when the command asks. Its own update follows.
        self.site.hold(f"/api/v1/courses/{fake_canvas.CID}/assignment_groups")
        L.start(p)
        self.assertTrue(self.site.held.wait(30))
        self.ask("two", "&units=EAS101")
        time.sleep(1.5)
        self.assertNotEqual(self.small(p, "last-update.json")["id"], "two")
        self.site.release()
        self.assertTrue(self.answer(p, "two", "done")[0]["ok"])

        # Signed out: one step for the student, and then it goes on by itself.
        self.site.signed_in = False
        tab = self.ask("three", "&units=EAS101")
        self.assertIn("Sign in to Canvas", self.answer(p, "three", "waiting")[0]["step"])
        self.site.signed_in = True
        L.js(L.attach(tab), "document.dispatchEvent(new Event('visibilitychange'));1")
        self.assertTrue(self.answer(p, "three", "done")[0]["ok"])

        # The next update can start before the command has read its answer: the last three stay in the file.
        self.assertEqual([(k, v["ok"]) for k, v in self.small(p, "last-update.json")["done"].items()], [("one", True), ("two", True), ("three", True)])

        # Another folder: the old one no longer says that easel keeps it.
        self.page = p
        self.reload()
        L.js(p, "window.showDirectoryPicker=async()=>(await navigator.storage.getDirectory()).getDirectoryHandle('New notes',{create:true})")
        self.click("#change")
        end = time.time() + 10
        while self.small(p, "extension.json")["installs"] and time.time() < end:
            time.sleep(.1)
        self.assertEqual(self.small(p, "extension.json")["installs"], {})
        self.update()
        self.assertEqual(list(self.small(p, "extension.json", "New notes")["installs"]), [me])

    def write(self, p, name, words, folder="Uni notes"):
        """What the easel command leaves in .easel in the notes folder."""
        self.lab.js(p, "(async()=>{const r=await navigator.storage.getDirectory(),d=await (await r.getDirectoryHandle(%s,{create:true})).getDirectoryHandle('.easel',{create:true}),w=await (await d.getFileHandle(%s,{create:true})).createWritable();await w.write(%s);await w.close()})()"
                    % (json.dumps(folder), json.dumps(name), words))

    def asked(self):
        """The requests to Canvas for a unit's own data."""
        return sum(1 for _, x in self.site.requests if f"/courses/{fake_canvas.CID}/assignment_groups" in x)

    def test_one_update_at_a_time(self):
        """The easel command updates the folder itself. The extension waits for it, and a word that is old stops nobody."""
        L = self.begin()
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        self.assertTrue(L.go(p)["ok"])
        n, word = self.asked(), "JSON.stringify({at:Date.now()})"
        self.write(p, "command.json", word)
        L.start(p)
        for _ in range(4):
            time.sleep(1)
            self.write(p, "command.json", word)
        self.assertEqual(self.asked(), n, "easel reads nothing while the command is at work")
        self.assertEqual(self.small(p, "last-update.json")["state"], "running", "and the command hears that easel waits")
        self.write(p, "command.json", "JSON.stringify({at:Date.now()-60000})")
        self.assertTrue(L.wait(p)[1]["ok"])
        self.assertGreater(self.asked(), n)
        self.assertEqual((self.small(p, "last-update.json")["state"], self.small(p, "last-update.json")["id"]), ("done", None))

        # easel in another browser, or on another computer that shares the folder, is at work.
        n, word = self.asked(), "JSON.stringify({state:'running',install:'another',at:Date.now()})"
        self.write(p, "last-update.json", word)
        L.start(p)
        for _ in range(4):
            time.sleep(1)
            self.assertEqual(self.small(p, "last-update.json")["install"], "another", "easel does not write over the other one's word")
            self.write(p, "last-update.json", word)
        self.assertEqual(self.asked(), n)
        self.write(p, "last-update.json", "JSON.stringify({state:'done',install:'another',at:Date.now()})")
        self.assertTrue(L.wait(p)[1]["ok"])
        self.assertGreater(self.asked(), n)

    def test_the_daily_update_after_an_update_of_one_unit(self):
        """An agent asks for one unit of two. The next daily update still comes a day after the last one of both."""
        L = self.begin()
        p = L.page()
        old = {"code": "OLD200", "course_id": 5, "name": "Old Unit"}
        L.setup(p, self.site.origin, folder="Uni notes", units=lab.UNITS + [old], auto=True)
        L.go(p)
        day = L.get(p, "whole")
        self.assertTrue(day)
        time.sleep(.05)
        L.go(p, only=["EAS101"])
        self.assertEqual(L.get(p, "whole"), day)
        alarm = "chrome.alarms.onAlarm.dispatch({name:'easel-auto'});1"
        L.js(L.sw(), alarm)
        time.sleep(1.5)
        self.assertFalse(L.running(p), "a day has not passed")
        L.put(p, last=None, whole=int((time.time() - 25 * 3600) * 1000))
        L.js(L.sw(), alarm)
        self.assertTrue(L.wait(p)[1]["auto"])
        self.assertGreater(L.get(p, "whole"), day)

        # A unit that the student unticked: the command hears it, and the tab closes by itself.
        tab = self.ask("gone", "&units=NEW300")
        a = self.answer(p, "gone", "done")[0]
        self.assertEqual((a["ok"], a["why"], a["summary"]), (False, "units", "NEW300"))
        end = time.time() + 10
        while any(x["targetId"] == tab for x in L.pages()) and time.time() < end:
            time.sleep(.1)
        self.assertFalse(any(x["targetId"] == tab for x in L.pages()))

    def test_canvas_that_never_answers(self):
        L = self.begin(stuck=18000)
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        self.assertTrue(L.go(p)["ok"])
        self.site.hold(f"/api/v1/courses/{fake_canvas.CID}/assignment_groups")
        L.start(p)
        self.assertTrue(self.site.held.wait(30))
        self.assertEqual(L.wait(p, 60)[1]["why"], "network")
        self.assertFalse(L.running(p), "the next update can start")
        self.site.release()
        self.site.close()                                  # no connection at all
        self.ask("offline", "&units=EAS101")
        self.assertEqual(self.answer(p, "offline", "done")[0]["why"], "network")

    # ---- Windows
    def long_names(self):
        """A course with a long name on a slide deck, on the student's file and on its marked-up PDF."""
        files = {fid: (LONG + easel.os.path.splitext(fake_canvas.FILES[fid][0])[1],) + fake_canvas.FILES[fid][1:] for fid in ("70002", "71001")}
        p = mock.patch.dict(fake_canvas.FILES, files)
        p.start()
        self.addCleanup(p.stop)
        self.site.close()
        self.site = fake_canvas.FakeCanvas()
        self.addCleanup(self.site.close)
        viewer = fake_canvas.QuickHTTPServer(("127.0.0.1", 0), fake_canvas.Viewer)
        threading.Thread(target=viewer.serve_forever, daemon=True).start()
        self.addCleanup(viewer.server_close)
        self.addCleanup(viewer.shutdown)
        self.site.data["/api/v1/canvadoc_session"] = (302, b"", "text/html", [("Location", f"http://canvadocs.localhost:{viewer.server_port}/doc/marked")])

        def mark(x):
            if isinstance(x, dict):
                if x.get("id") == 71001:
                    x["preview_url"] = "/api/v1/canvadoc_session?blob=made-up"
                x = list(x.values())
            if isinstance(x, (list, tuple)):
                for y in x:
                    mark(y)
        mark(list(self.site.data.values()))

    def copied(self, L, p):
        """The notes folder on this computer's disk, with every link checked."""
        files = L.pull(p, "Uni notes")
        top = easel.Path(tempfile.mkdtemp(prefix="easel-q63-"))          # on Windows it takes a path of any length
        self.addCleanup(shutil.rmtree, easel.long_form(str(top)) if os.name == "nt" else top, True)
        for k, v in files.items():
            f = top / k
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(v)
        ok, bad, broken, leftovers, orphans = easel.check_links(top / lab.UNIT)
        self.assertEqual((bad, leftovers), (0, []), broken)
        self.assertEqual([k for k, v in files.items() if not v], [], "no empty file")
        self.assertEqual([k for k in files if "easel measures" in k], [])
        return files

    def test_long_paths_on_windows(self):
        """Q63: three files of one unit did not save on a Windows PC, because their paths were too long."""
        self.long_names()
        L = self.begin("plain", host_permissions=HOSTS)
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        r = L.go(p)
        self.assertTrue(r["ok"], r)
        full, home = self.copied(L, p), L.pull(p, "easel")
        self.assertGreater(max(map(easel.units16, full)), 212)
        self.end()

        L = self.begin("windows", extra=WINDOWS % 39, host_permissions=HOSTS)
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        for turn in ("first copy", "repeat"):
            r = L.go(p)
            self.assertTrue(r["ok"], (turn, r))
            got = self.copied(L, p)
            self.assertEqual([k for k in got if 39 + 1 + easel.units16(k) + len(".crswap") > 259], [], turn)
            self.assertEqual(len(got), len(full), turn)
        self.assertEqual(len([k for k in got if "(annotated)" in k]), 1)

        # The folder that the command filled, with paths that this browser cannot open. Nothing is lost or copied twice.
        L.push(p, "Uni notes", full)
        L.push(p, "easel", home)
        r = L.go(p)
        self.assertTrue(r["ok"], r)
        after = self.copied(L, p)
        self.assertEqual(sorted(after), sorted(full))
        self.assertEqual([k for k in full if "/Files/" in k and after[k] != full[k]], [])

    def test_a_file_that_cannot_be_saved(self):
        """Q63: the page names each file that did not save, a marked-up PDF too, and leaves no empty file behind."""
        self.long_names()
        L = self.begin(extra=REFUSE, host_permissions=HOSTS)
        p = L.page()
        L.setup(p, self.site.origin, folder="Uni notes")
        r = L.go(p)
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["problems"]), 2, r["problems"])
        self.assertEqual(sum("(annotated)" in x for x in r["problems"]), 1, r["problems"])
        self.assertEqual([k for k in L.pull(p, "Uni notes") if k.endswith(".pdf") and LONG[:40] in k], [])


if __name__ == "__main__":
    unittest.main()
