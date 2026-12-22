"""Q28: the whole `run` command against a fictional Canvas site, with Google Chrome over the DevTools pipe.
Q29: the same command with the bookmark, clicked in a second Chrome that stands in for the student's own.
Q30: both again as an agent's run in the background, which the command follows until it ends.

CI runs this test on macOS, Windows and Linux. On Linux it needs a desktop keyring; the test workflow starts one.
Without Google Chrome the test is skipped, unless EASEL_NEED_CHROME is set, as in CI. EASEL_CHROME names
another Chrome program. The document viewer and the first sign-in window are left out: they are tested on macOS only.

After a deliberate change to the notes, write the expected files again, then read the change in git:

    EASEL_WRITE_EXPECTED=1 python3 -m unittest discover -s easel/tests -p test_whole_command.py
"""
import base64
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import fake_canvas

HERE = Path(__file__).resolve().parent
EASEL = HERE.parent / "skills" / "easel" / "scripts" / "easel.py"
EXPECTED = HERE / "expected"
sys.path.insert(0, str(EASEL.parent))
import easel  # noqa: E402

# Windows: a student's Ctrl-C reaches easel through the console. The test gives easel a console of its own and
# turns Ctrl-C back on, because a CI runner may start the tests with Ctrl-C ignored and children inherit that.
# A second program joins that console and sends Ctrl-C to it.
WIN_RUN = ("import ctypes, runpy, sys; ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False); "
           "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
WIN_CTRL_C = ("import ctypes, sys; k = ctypes.windll.kernel32; k.FreeConsole(); "
              "ok = k.AttachConsole(int(sys.argv[1])) and k.SetConsoleCtrlHandler(None, True) and k.GenerateConsoleCtrlEvent(0, 0); "
              "sys.exit(0 if ok else 1)")
WHEN = re.compile(r"(\(|due )(today|tomorrow|yesterday|in \d+ days|\d+ days ago)\b")


class WholeCommand(unittest.TestCase):
    """The student's command, start to end: easel's own hidden Chrome reads the fictional course and the notes are written.
    Then a repeat, a failed read, a forced Chrome quit, a cancel and a signed-out site, each on the same notes folder."""

    def setUp(self):
        exe = easel.find_chrome()
        need = os.environ.get("EASEL_NEED_CHROME")
        self.exe = exe
        if not exe:
            if need:
                self.fail("Google Chrome is not installed, and EASEL_NEED_CHROME is set")
            self.skipTest("Google Chrome is not installed")
        if sys.platform.startswith("linux") and not easel.linux_password_store():
            if need:
                self.fail("no desktop keyring answers on D-Bus, and EASEL_NEED_CHROME is set")
            self.skipTest("no desktop keyring: easel keeps no sign-in on this Linux")
        self.home = Path(tempfile.mkdtemp(prefix="easel-q28-home-"))
        self.root = Path(tempfile.mkdtemp(prefix="easel-q28-notes-"))
        self.marker = self.home.name          # in every command line of this test's Chrome
        self.profile = self.home / "chrome"
        easel.make_profile(self.profile)      # the profile that a student's first sign-in leaves
        self.site = fake_canvas.FakeCanvas()
        self.unit = self.root / fake_canvas.FOLDER
        self.temp_before = self.staging()

    def tearDown(self):
        for pid, _ in self.chrome():
            self.end(pid)
        self.site.close()
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    # ---------------------------------------------------------------- running easel
    def env(self):
        e = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV and not k.startswith("EASEL_")}
        if os.environ.get("EASEL_CHROME"):
            e["EASEL_CHROME"] = os.environ["EASEL_CHROME"]
        # The notes show times in the computer's time zone. UTC0 is the same zone on every system.
        e.update(EASEL_HOME=str(self.home), EASEL_NO_UPDATE="1", TZ="UTC0", PYTHONIOENCODING="utf-8")
        return e

    def start(self, console=False, extra=()):
        cmd = [sys.executable, str(EASEL), "run", fake_canvas.UNIT, "--agent", "--canvas", self.site.origin, "--root", str(self.root), *extra]
        kw = dict(env=self.env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  universal_newlines=True, encoding="utf-8", errors="replace", cwd=str(self.root))
        if console and os.name == "nt":
            cmd = [sys.executable, "-c", WIN_RUN] + cmd[1:]
            kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        self.t0 = time.time()
        return subprocess.Popen(cmd, **kw)

    def finish(self, p, step):
        try:
            out, _ = p.communicate(timeout=300)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
            self.fail(f"{step}: easel did not end within 300 s:\n{out}")
        sys.stderr.write(f"\n  {step}: exit {p.returncode} in {time.time() - self.t0:.1f} s")
        self.assertNoChrome(step)
        return p.returncode, out

    def run_easel(self, step, extra=()):
        return self.finish(self.start(extra=extra), step)

    def during(self, step, action):
        """Run easel and hold Canvas's answer to one list. While it is held, `action` acts on the run."""
        self.site.hold(f"/api/v1/courses/{fake_canvas.CID}/assignment_groups")
        p = self.start(console=True)
        try:
            if not self.site.held.wait(120):
                p.kill()
                self.fail(f"{step}: the browser script never asked for the held list:\n{p.communicate()[0]}")
            action(p)
        finally:
            self.site.release()
        return self.finish(p, step)

    # ---------------------------------------------------------------- processes
    def chrome(self):
        """This test's Chrome processes, as (pid, is the browser process)."""
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                  "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                                  "ForEach-Object { [string]$_.ProcessId + ' ' + $_.CommandLine }"],
                                 capture_output=True, universal_newlines=True, timeout=120).stdout
        else:
            out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=", "-o", "command="], capture_output=True, universal_newlines=True, timeout=60).stdout
        found = []
        for line in out.splitlines():
            pid, _, cmd = line.strip().partition(" ")
            if pid.isdigit() and self.marker in cmd and "user-data-dir" in cmd:
                found.append((int(pid), "--type=" not in cmd))
        return found

    def end(self, pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=60)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def assertNoChrome(self, step):
        for _ in range(30):
            left = self.chrome()
            if not left:
                return
            time.sleep(1)
        self.fail(f"{step}: Chrome still runs after easel ended: {left}")

    def kill_chrome(self, p):
        """A forced quit of easel's Chrome, as when the student or the system ends it."""
        main = [pid for pid, browser in self.chrome() if browser]
        self.assertEqual(len(main), 1, "one Chrome browser process")
        self.end(main[0])

    def cancel(self, p):
        """Ctrl-C, as the student presses it in the terminal."""
        if os.name == "nt":
            r = subprocess.run([sys.executable, "-c", WIN_CTRL_C, str(p.pid)], capture_output=True, universal_newlines=True,
                               timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(r.returncode, 0, "Ctrl-C could not be sent: " + r.stdout + r.stderr)
        else:
            os.kill(p.pid, signal.SIGINT)
        # easel looks for the cancel twice a second. Canvas's answer stays held meanwhile, or a fast run finishes first.
        time.sleep(2)

    # ---------------------------------------------------------------- notes
    def notes(self):
        """Every file in the unit folder that the student sees, outside easel's own records."""
        if not self.unit.is_dir():
            return {}
        return {p.relative_to(self.unit).as_posix(): p.read_bytes() for p in sorted(self.unit.rglob("*"))
                if p.is_file() and ".easel" not in p.relative_to(self.unit).parts}

    def masked(self, files):
        """The notes with the parts that change from run to run made fixed: the test site's port, today's date and "in 12 days"."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out = {}
        for rel, data in files.items():
            if rel.endswith((".md", ".txt")):
                t = data.decode("utf-8").replace(self.site.origin, "http://127.0.0.1:PORT").replace(today, "YYYY-MM-DD")
                data = WHEN.sub(r"\1WHEN", t).encode("utf-8")
            out[rel] = data
        return out

    def expected(self):
        return {p.relative_to(EXPECTED).as_posix(): p.read_bytes() for p in sorted(EXPECTED.rglob("*")) if p.is_file()}

    def assertNotes(self, want, got, step, skip=()):
        want = {k: v for k, v in want.items() if k not in skip}
        got = {k: v for k, v in got.items() if k not in skip}
        self.assertEqual(sorted(got), sorted(want), f"{step}: the files in the unit folder")
        for rel in want:
            if got[rel] != want[rel]:
                if rel.endswith((".md", ".txt")):
                    self.assertEqual(got[rel].decode("utf-8"), want[rel].decode("utf-8"), f"{step}: {rel}")
                self.fail(f"{step}: {rel} differs ({len(got[rel])} bytes, expected {len(want[rel])})")

    def staging(self):
        return {d.name for d in Path(tempfile.gettempdir()).iterdir() if easel.STAGING_RE.match(d.name)}

    def run_lines(self):
        """The requests that the last run sent, from the first request of that run."""
        return [p for _, p in self.site.requests[self.mark:]]

    def begin(self):
        self.mark = len(self.site.requests)

    # ---------------------------------------------------------------- the test
    def test_run_command(self):
        site, cid = self.site, fake_canvas.CID
        index = "INDEX.md"

        # 1. Signed out: the agent is told, and nothing is read.
        site.signed_in = False
        self.begin()
        code, out = self.run_easel("signed out")
        self.assertEqual(code, 3, out)
        self.assertIn("SIGNIN_NEEDED", out)
        self.assertFalse(self.unit.exists(), out)
        self.assertFalse([p for p in self.run_lines() if p.startswith("/api/v1/courses")], "a signed-out run reads no course")
        site.signed_in = True

        # 2. First run: the whole course, full read.
        self.begin()
        code, out = self.run_easel("first run")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 unit updated", out)
        self.assertIn("full read", out)
        self.assertNotIn("Needs you", out)
        sent = self.run_lines()
        for fid in ("70001", "70002", "70003", "71001"):
            self.assertEqual(sum(1 for p in sent if p.startswith(f"/files/{fid}/download")), 1, f"file {fid} downloaded once")
        self.assertFalse([p for p in sent if p.startswith(f"/files/{fake_canvas.LOCKED}/")], "the locked file is never fetched")
        self.assertEqual({m for m, p in site.requests if not (m == "GET" or p == "/api/graphql")}, set(), "reads only")
        first = self.notes()
        if os.environ.get("EASEL_WRITE_EXPECTED"):
            shutil.rmtree(EXPECTED, ignore_errors=True)
            for rel, data in self.masked(first).items():
                (EXPECTED / rel).parent.mkdir(parents=True, exist_ok=True)
                (EXPECTED / rel).write_bytes(data)
        self.assertNotes(self.expected(), self.masked(first), "first run")

        # 3. A repeat with no change on Canvas reads by last-changed times and downloads nothing.
        self.begin()
        code, out = self.run_easel("repeat")
        self.assertEqual(code, 0, out)
        self.assertIn("checked by last-changed times", out)
        self.assertIn("no changes on Canvas", out)
        self.assertFalse([p for p in self.run_lines() if p.startswith(("/files/", f"/api/v1/courses/{cid}/pages/"))], "nothing read again")
        self.assertNotes(first, self.notes(), "repeat", skip=(index,))

        # 4. A failed read: Canvas fails the marks for the whole run. The notes keep the last good marks.
        site.fail = {f"/api/v1/courses/{cid}/students/submissions": 503}
        code, out = self.run_easel("failed read")
        site.fail = {}
        self.assertEqual(code, 0, out)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("the update is incomplete", out)
        self.assertNotes(first, self.notes(), "failed read", skip=(index,))

        # 5. Chrome is forced to quit during the run. The unit keeps its notes and the run says why.
        code, out = self.during("forced Chrome quit", self.kill_chrome)
        self.assertEqual(code, 1, out)
        self.assertIn("not updated: Chrome closed during the run", out)
        self.assertNotes(first, self.notes(), "forced Chrome quit", skip=(index,))

        # 6. The student cancels with Ctrl-C during the run.
        code, out = self.during("cancel", self.cancel)
        self.assertEqual(code, 130, out)
        self.assertIn("Cancelled.", out)
        self.assertIn("not updated: you cancelled the run", out)
        self.assertNotes(first, self.notes(), "cancel", skip=(index,))

        # 7. The next run finishes, and the notes are the expected notes again.
        code, out = self.run_easel("run after the failures")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 unit updated", out)
        self.assertNotIn("INCOMPLETE", out)
        self.assertNotes(self.expected(), self.masked(self.notes()), "run after the failures", skip=(index,))

        # 8. An agent's run in the background (Q30): the command returns with the same summary, and Chrome has closed.
        self.begin()
        code, out = self.run_easel("background run", extra=("--background",))
        self.assertEqual(code, 0, out)
        self.assertIn("no changes on Canvas", out)
        self.assertNotIn("STILL_RUNNING", out)
        (bg,) = list((self.home / "background").iterdir())
        self.assertEqual((bg / "end").read_text(encoding="utf-8"), "0")
        self.assertNotes(first, self.notes(), "background run", skip=(index,))

        # Nothing stays behind: no temporary folder, no downloads folder of a run.
        self.assertEqual(self.staging() - self.temp_before, set())
        self.assertEqual([d for d in (self.home / "runs").glob("*/downloads")], [])
        sys.stderr.write("\n")

    def test_marked_documents(self):
        """Q50: each marked document opens in Chrome as a page of its own, and all of them reach the notes. The pages come
        from a made-up document viewer. Chrome sends every name that ends in .localhost to this computer."""
        import types
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Viewer(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, body, ctype="application/json"):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                part = urllib.parse.urlsplit(self.path).path.split("/")
                if part[1] == "doc":
                    page = f"<!doctype html><title>x</title><script>setTimeout(() => {{ window.DocViewer = {{accessToken: '{part[2]}', documentId: '{part[2]}'}}; }}, 200)</script>"
                    return self.answer(page.encode(), "text/html")
                if part[-1] == "annotations":
                    return self.answer(json.dumps({"data": [{"id": "1", "type": "point", "contents": "on " + part[3]}]}).encode())
                if part[-1] == "is_ready":
                    return self.answer(b'{"ready": true}')
                if part[1] == "pdf":
                    return self.answer(b"%PDF " + part[2].encode(), "application/pdf")
                self.send_error(404)

            def do_POST(self):
                link = self.path.endswith("single-use-download-link")
                self.answer(json.dumps({"singleUseDownloadUrl": "/pdf/" + self.path.split("/")[3]} if link else {"mergedDocumentId": "m"}).encode())
        site = ThreadingHTTPServer(("127.0.0.1", 0), Viewer)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        docs = [{"key": k, "url": f"http://canvadocs.localhost:{site.server_port}/doc/{k}"} for k in ("one", "two", "three")]
        downloads, feedback = self.home / "downloads", self.home / "feedback"
        downloads.mkdir()
        feedback.mkdir()
        exe, extra = easel.chrome_or_stop()
        chrome = easel.Chrome(exe, self.profile, extra=extra)
        try:
            chrome.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads), "eventsEnabled": True})
            tab = easel.Tab(chrome)
            tab.go(docs[0]["url"] + "#easel=" + urllib.parse.quote(json.dumps({"run": "r1", "docs": docs})))
            easel.viewer_pages(chrome, tab, types.SimpleNamespace(id="r1"), downloads, feedback)
        finally:
            chrome.close()
            site.shutdown()
            site.server_close()
        got = json.loads((feedback / "easel-feedback-r1.json").read_text(encoding="utf-8"))["results"]
        self.assertEqual([(x["key"], x["status"], x["annotations"][0]["contents"]) for x in got], [(k, "ok", "on " + k) for k in ("one", "two", "three")])
        self.assertEqual([base64.b64decode(x["pdf"]) for x in got], [b"%PDF one", b"%PDF two", b"%PDF three"])
        self.assertEqual(list(downloads.iterdir()), [])
        self.assertNoChrome("marked documents")

    def test_a_forced_stop_leaves_no_chrome(self):
        """Q38: easel ends at once while Chrome hangs, as when a terminal window closes. Windows and Linux end Chrome
        with easel. On macOS the next run ends it: a Chrome that stayed would hold easel's profile."""
        self.site.hold(f"/api/v1/courses/{fake_canvas.CID}/assignment_groups")
        p = self.start(console=True)
        try:
            self.assertTrue(self.site.held.wait(120), "the browser script never asked for the held list")
            main = [pid for pid, browser in self.chrome() if browser]
            self.assertEqual(len(main), 1, "one Chrome browser process")
            if os.name != "nt":
                os.kill(main[0], signal.SIGSTOP)            # it answers nothing, and no polite request ends it
            p.kill()
            p.communicate()
        finally:
            self.site.release()
        if sys.platform != "darwin":
            self.assertNoChrome("forced stop")
        code, out = self.run_easel("run after a forced stop")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 unit updated", out)
        self.assertNotes(self.expected(), self.masked(self.notes()), "run after a forced stop", skip=("INDEX.md",))

    # ---------------------------------------------------------------- the bookmark (Q29)
    def run_with_bookmark(self, home=None, root=None, console=False):
        """Start a bookmark run, as an agent would. Returns the program and its output lines, once it waits for the click."""
        env = self.env()
        env["EASEL_HOME"] = str(home or self.home)
        cmd = [sys.executable, str(EASEL), "run", fake_canvas.UNIT, "--agent", "--canvas", self.site.origin, "--root", str(root or self.root)]
        kw = dict(env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  universal_newlines=True, encoding="utf-8", errors="replace", cwd=str(self.root))
        if console and os.name == "nt":
            cmd = [sys.executable, "-c", WIN_RUN] + cmd[1:]
            kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        self.t0 = time.time()
        p = subprocess.Popen(cmd, **kw)
        lines = []
        p.reader = threading.Thread(target=lambda: lines.extend(line.rstrip("\n") for line in p.stdout), daemon=True)
        p.reader.start()
        for _ in range(240):
            if any(line.startswith("BOOKMARK_CLICK") for line in list(lines)) or p.poll() is not None:
                break
            time.sleep(0.25)
        self.assertTrue(any(line.startswith("BOOKMARK_CLICK") for line in list(lines)), "\n".join(lines))
        return p, lines

    def bookmark_end(self, p, lines, step):
        try:
            p.wait(timeout=300)
        except subprocess.TimeoutExpired:
            p.kill()
            self.fail(f"{step}: easel did not end within 300 s:\n" + "\n".join(lines))
        p.reader.join(timeout=30)     # the last lines
        p.stdout.close()
        sys.stderr.write(f"\n  {step}: exit {p.returncode} in {time.time() - self.t0:.1f} s")
        self.assertNoChrome(step)
        return p.returncode, "\n".join(lines)

    def student_chrome(self):
        """A second Chrome with its own profile: the student's everyday Chrome, where the bookmark is clicked."""
        d = Path(tempfile.mkdtemp(prefix="easel-q29-student-"))
        self.addCleanup(shutil.rmtree, d, True)
        chrome = easel.Chrome(self.exe, d)
        self.addCleanup(chrome.close)
        return easel.Tab(chrome)

    def click(self, tab, code, url=None):
        """Open a page, then click the bookmark there: Chrome runs the bookmark's code in the page as a user action.
        Returns the line that the bookmark shows at the foot of the page."""
        # The mark tells the old page from the new one: right after the navigation starts, the old page still answers.
        try:
            tab.js("window.__easelOldPage = true", timeout=10)
        except (RuntimeError, TimeoutError):
            pass
        tab.go(url or self.site.origin + "/")
        for _ in range(120):
            try:
                if tab.js("document.readyState === 'complete' && !window.__easelOldPage", timeout=10) is True:
                    break
            except (RuntimeError, TimeoutError):
                pass
            time.sleep(0.25)
        else:
            self.fail("the page did not load")
        t = time.time()
        tab.chrome.call("Runtime.evaluate", {"expression": code, "userGesture": True}, session=tab.session)
        said = ""
        for _ in range(120):
            said = tab.js("(document.getElementById('easel-note') || {}).textContent || ''") or ""
            if said and not said.startswith("easel: looking"):
                break
            time.sleep(0.25)
        if os.environ.get("EASEL_DEBUG_CLICKS"):
            sys.stderr.write(f"\n    click {time.time() - t:.1f} s: {said[:60]}")
        return said

    def assertReached(self, said, lines):
        """The click reached the run: the page says easel reads Canvas, or has read it already."""
        self.assertTrue(said.startswith(("easel: reading EAS101", "easel: finished reading Canvas")), said + "\n" + "\n".join(lines))

    def waiting_note(self, tab, start, seconds=60):
        for _ in range(seconds * 4):
            said = tab.js("(document.getElementById('easel-note') || {}).textContent || ''") or ""
            if not said.startswith(start):
                return said
            time.sleep(0.25)
        return said

    def test_bookmark_command(self):
        site = self.site
        index = "INDEX.md"

        # 1. The student switches to the bookmark. easel writes the page with the button to drag.
        r = subprocess.run([sys.executable, str(EASEL), "bookmark", "--agent", "--canvas", site.origin], env=self.env(),
                           capture_output=True, universal_newlines=True, encoding="utf-8", timeout=60, cwd=str(self.root))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("BOOKMARK_ADD"), r.stdout)
        self.assertTrue(json.loads((self.home / "config.json").read_text(encoding="utf-8"))["bookmark"])
        page = (self.home / "bookmark.html").read_text(encoding="utf-8")
        href = html.unescape(re.search(r'id="bookmark" href="([^"]+)"', page).group(1))
        self.assertTrue(href.startswith("javascript:void("), href[:40])
        code = urllib.parse.unquote(href[len("javascript:"):])
        tab = self.student_chrome()

        # 2. A click with no run waiting, and a click on a page outside Canvas: nothing is read, and the page says why.
        self.begin()
        self.assertIn("no easel run is waiting", self.click(tab, code))
        self.assertIn("open " + site.origin, self.click(tab, code, "data:text/html,<p>Another site</p>"))
        self.assertFalse([x for x in self.run_lines() if x.startswith("/api/")], "nothing read")

        # 3. Signed out of Canvas in the student's Chrome: the run says so, and waits for the next click.
        site.signed_in = False
        p, lines = self.run_with_bookmark()
        said = self.click(tab, code)
        if said.startswith("easel: reading"):
            said = self.waiting_note(tab, "easel: reading")
        self.assertIn("not signed in", said)
        for _ in range(80):
            if any("not signed in" in line for line in list(lines)):
                break
            time.sleep(0.25)
        self.assertTrue(any(line.startswith("BOOKMARK_CLICK: Canvas says") for line in list(lines)), "\n".join(lines))

        # 4. The student signs in and clicks again: the first run of the course, full read, no stored sign-in.
        site.signed_in = True
        self.begin()
        self.assertReached(self.click(tab, code), lines)
        code_, out = self.bookmark_end(p, lines, "bookmark first run")
        self.assertEqual(code_, 0, out)
        self.assertIn("1 of 1 unit updated", out)
        self.assertIn("full read", out)
        self.assertIn("finished reading Canvas", self.waiting_note(tab, "easel: reading"))
        self.assertEqual({m for m, path in site.requests if not (m == "GET" or path == "/api/graphql")}, set(), "reads only")
        self.assertFalse((self.home / "chrome" / "Default" / "Cookies").exists(), "a bookmark run keeps no sign-in")
        first = self.notes()
        self.assertNotes(self.expected(), self.masked(first), "bookmark first run")

        # 5. A bookmark run and an agent's Claude in Chrome run wait at once (Q8 t4). The click reaches the bookmark run.
        home2 = Path(tempfile.mkdtemp(prefix="easel-q29-home2-"))
        root2 = Path(tempfile.mkdtemp(prefix="easel-q29-notes2-"))
        self.addCleanup(shutil.rmtree, home2, True)
        self.addCleanup(shutil.rmtree, root2, True)
        env2 = self.env()
        env2["EASEL_HOME"] = str(home2)
        r = subprocess.run([sys.executable, str(EASEL), "start", fake_canvas.UNIT, "--canvas", site.origin, "--root", str(root2), "--no-update"],
                           env=env2, capture_output=True, universal_newlines=True, encoding="utf-8", timeout=60, cwd=str(root2))
        other = re.search(r"^RUN: (\S+)", r.stdout, re.M).group(1)
        other_status = home2 / "runs" / other / "status.json"
        try:
            p, lines = self.run_with_bookmark()
            self.assertReached(self.click(tab, code), lines)
            code_, out = self.bookmark_end(p, lines, "bookmark beside a Claude in Chrome run")
            self.assertEqual(code_, 0, out)
            self.assertIn("no changes on Canvas", out)
            self.assertNotes(first, self.notes(), "bookmark beside a Claude in Chrome run", skip=(index,))
            self.assertFalse(json.loads(other_status.read_text(encoding="utf-8")).get("connected"), "the other run got no click")
            self.assertFalse(list(root2.iterdir()), "the other run wrote nothing")
        finally:
            pid = json.loads(other_status.read_text(encoding="utf-8")).get("pid")
            if pid:
                self.end(int(pid))

        # 6. Two bookmark runs wait at once, from two easel homes: the click reaches neither, and the page names both.
        home3 = Path(tempfile.mkdtemp(prefix="easel-q29-home3-"))
        root3 = Path(tempfile.mkdtemp(prefix="easel-q29-notes3-"))
        self.addCleanup(shutil.rmtree, home3, True)
        self.addCleanup(shutil.rmtree, root3, True)
        (home3 / "config.json").write_text(json.dumps({"canvas": site.origin, "bookmark": True}), encoding="utf-8")
        p, lines = self.run_with_bookmark()
        p3, lines3 = self.run_with_bookmark(home3, root3, console=True)
        self.begin()
        said = self.click(tab, code)
        self.assertIn("2 easel runs wait for this click (EAS101; EAS101). Nothing was read.", said)
        self.assertFalse([x for x in self.run_lines() if x.startswith("/api/")], "nothing read")
        # The student stops one with Ctrl-C. It ends truthfully, and the next click reaches the other.
        self.cancel(p3)
        code_, out = self.bookmark_end(p3, lines3, "bookmark cancel")
        self.assertEqual(code_, 130, out)
        self.assertIn("not updated: you cancelled the run", out)
        self.assertFalse(list(root3.iterdir()), "the cancelled run wrote nothing")
        self.assertReached(self.click(tab, code), lines)
        code_, out = self.bookmark_end(p, lines, "bookmark after the cancel")
        self.assertEqual(code_, 0, out)
        self.assertNotes(first, self.notes(), "bookmark after the cancel", skip=(index,))

        # 7. A bookmark from an older easel still runs, and the run asks for the new one.
        old = re.sub(r'V = "[0-9a-f]{10}"', 'V = "0000000000"', code)
        self.assertNotEqual(old, code)
        p, lines = self.run_with_bookmark()
        self.assertReached(self.click(tab, old), lines)
        code_, out = self.bookmark_end(p, lines, "bookmark from an older easel")
        self.assertEqual(code_, 0, out)
        self.assertIn("Your easel bookmark is from an older easel", out)

        # 8. An agent's bookmark run in the background (Q30): the command returns at the click, and wait follows the rest.
        self.t0 = time.time()
        r = subprocess.run([sys.executable, str(EASEL), fake_canvas.UNIT, "--agent", "--background", "--canvas", site.origin, "--root", str(self.root)],
                           env=self.env(), capture_output=True, universal_newlines=True, encoding="utf-8", timeout=120, cwd=str(self.root))
        lines = r.stdout.splitlines()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(lines[-2].startswith("BOOKMARK_CLICK: ask the student"), r.stdout)
        self.assertTrue(lines[-1].startswith("STILL_RUNNING:"), r.stdout)
        run_id = lines[-1].split("--run ")[1].split()[0]
        self.assertReached(self.click(tab, code), lines)
        r = subprocess.run([sys.executable, str(EASEL), "wait", "--run", run_id], env=self.env(), capture_output=True,
                           universal_newlines=True, encoding="utf-8", timeout=300, cwd=str(self.root))
        sys.stderr.write(f"\n  bookmark in the background: exit {r.returncode} in {time.time() - self.t0:.1f} s")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no changes on Canvas", r.stdout)
        self.assertNotes(first, self.notes(), "bookmark in the background", skip=(index,))
        self.assertEqual(self.staging() - self.temp_before, set())
        sys.stderr.write("\n")


if __name__ == "__main__":
    unittest.main()
