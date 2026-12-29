"""Q56 and Q67 tests: the easel command starts easel's extension, follows its answer, and does the work itself without it.

    python -m unittest discover -s easel/tests -v
"""
import contextlib
import io
import json
import re
import shutil
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel

easel = base.easel
ID = "iaeenpkakfppecnkokmjdkapndnbeool"
SUMMARY = "easel 6.0.0: 1 of 1 unit updated in 5 s, checked by last-changed times.\n- ABC101: 1 updated note.\nNeeds you: SCALE_NEEDED canvas.example.edu"


class StartsTheExtension(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q56-home-")).resolve()
        self.root = Path(tempfile.mkdtemp(prefix="easel-q56-notes-")).resolve()
        for d in (self.home, self.root):
            self.addCleanup(shutil.rmtree, d, True)
        self.program = self.home / "browser"
        self.program.write_bytes(b"")
        for p in (mock.patch.object(easel, "STATE", self.home), mock.patch.dict(easel.os.environ, {"EASEL_CHROME": str(self.program)}),
                  mock.patch.multiple(easel, EXTENSION_LOOK_S=0.3, EXTENSION_GIVE_UP_S=1.2, EXTENSION_SILENT_S=1.2)):
            p.start()
            self.addCleanup(p.stop)
        self.opened = []
        self.addCleanup(easel.CLAIMED.clear)

    def signed_in(self):
        """easel has a sign-in of its own, so it can do the work without the extension."""
        (self.home / "chrome" / "Default").mkdir(parents=True)

    def say(self, name, **words):
        """One of the small files in the notes folder, as the other side writes it."""
        (self.root / ".easel" / name).write_text(json.dumps(dict({"at": int(time.time() * 1000)}, **words)), encoding="utf-8")

    def keep(self, **installs):
        """What the extension leaves in a notes folder: one line for each install."""
        d = self.root / ".easel"
        d.mkdir(exist_ok=True)
        lines = {k: dict({"id": ID, "browser": "Chrome", "units": ["ABC101", "XYZ200"], "updated": "2026-12-29T00:00:00Z"}, **v) for k, v in installs.items()}
        (d / "extension.json").write_text(json.dumps({"installs": lines}), encoding="utf-8")

    def run_it(self, answers=(), units=("ABC101",), ask=False, **flags):
        """extension_run with a browser that gives these answers, each a pause and the words. Returns the code and the output."""
        args = types.SimpleNamespace(**dict(dict.fromkeys(("full", "media", "tidy", "no_feedback", "refresh_feedback", "reset_edited", "target")), units=list(units), **flags))

        def browser(exe, address):
            self.opened.append(address)
            ref = re.search(r"#update=([\w-]+)", address).group(1)

            def write():
                for pause, words in answers:
                    time.sleep(pause)
                    (self.root / ".easel" / "last-update.json").write_text(words if isinstance(words, str) else json.dumps(dict(words, id=ref)), encoding="utf-8")
            threading.Thread(target=write, daemon=True).start()
        out = io.StringIO()
        with mock.patch.object(easel, "open_address", browser), contextlib.redirect_stdout(out):
            code = easel.extension_run(args, ask, self.root)
        return code, out.getvalue()

    def test_the_whole_update(self):
        self.keep(mac={})
        code, out = self.run_it([(0.1, {"state": "running", "units": {"ABC101": "read"}}), (0.5, {"state": "running", "units": {"ABC101": "done"}}),
                                 (0.5, {"state": "done", "ok": True, "summary": SUMMARY, "scale_needed": True, "problems": [], "install": "mac"})], full=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(self.opened[0], rf"^chrome-extension://{ID}/page\.html#update=[\w-]+&units=ABC101&full$")
        self.assertIn("ABC101: read.\nABC101: notes written.\n", out)
        self.assertEqual(out.count("notes written"), 1)
        self.assertIn("1 updated note", out)
        self.assertNotIn("SCALE_NEEDED", out)
        self.assertIn("choose your grade scale on easel's page in Chrome", out)
        self.assertTrue(out.rstrip().endswith(f"Notes: {self.root}"), out)
        self.assertNotIn("EXTENSION_STEP", out)
        self.assertEqual(easel.load_config()["extension"], "mac")

    def test_a_step_for_the_student(self):
        self.keep(mac={})
        step = "Sign in to Canvas on the easel page in Chrome. The update then starts by itself."
        done = {"state": "done", "ok": True, "summary": SUMMARY, "install": "mac"}
        for ask in (False, True):
            code, out = self.run_it([(0.1, {"state": "waiting", "step": step}), (0.8, done)], ask=ask)
            self.assertEqual(code, 0, out)
            self.assertEqual(out.count(step), 1)
            self.assertEqual("EXTENSION_STEP: " + step in out, not ask)
        # The browser wants the student's OK for the folder first, so nothing answers for a while.
        code, out = self.run_it([(0.9, done)])
        self.assertEqual(code, 0, out)
        self.assertIn("EXTENSION_STEP: Look at easel's page in Chrome.", out)

    def test_a_look_while_the_browser_writes(self):
        """The command can read the file in the moment that the browser writes it. That is no reason to start a second update."""
        self.keep(mac={})
        running, done = {"state": "running", "units": {"ABC101": "read"}}, {"state": "done", "ok": True, "summary": SUMMARY, "install": "mac"}
        for first in (running, {"state": "waiting", "step": "Sign in to Canvas."}):
            code, out = self.run_it([(0.1, first), (0.6, first), (0.6, ""), (0.6, '{"id": "'), (0.5, done)])
            self.assertEqual(code, 0, out)
            self.assertNotIn("did not answer", out)
            self.assertNotIn("Look at easel's page", out)

    def test_without_an_answer_easel_does_the_work(self):
        self.keep(mac={})
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("did not answer, so nothing was updated", out)          # easel has no sign-in of its own yet
        self.signed_in()
        for opened in (2, 3, 3):                                               # after three misses, easel stops asking
            self.assertIsNone(self.run_it()[0])
            self.assertEqual(len(self.opened), opened)
        self.keep(mac={}, pc={"browser": "Edge", "updated": "2026-12-30T00:00:00Z"})
        code, out = self.run_it([(0.1, {"state": "done", "ok": True, "summary": SUMMARY, "install": "pc"})])
        self.assertEqual((code, len(self.opened)), (0, 4), "a new install gets a try")
        self.assertIn("in Edge", out)

    def test_an_extension_that_answered_before_gets_another_try(self):
        """Nobody clicked, three times. Then the extension updates the notes again, so it is there after all."""
        done = {"state": "done", "ok": True, "summary": SUMMARY, "install": "mac"}
        self.signed_in()
        self.keep(mac={})
        self.assertEqual(self.run_it([(0.1, done)])[0], 0)
        for _ in range(4):
            self.assertIsNone(self.run_it()[0])
        self.assertEqual(len(self.opened), 4)
        self.keep(mac={"updated": "2026-12-30T00:00:00Z"})
        self.assertEqual((self.run_it([(0.1, done)])[0], len(self.opened)), (0, 5))
        self.assertEqual(easel.load_config()["extension_silent"], {})

    def test_the_right_browser(self):
        """A student moves from Chrome to Edge, and a synced folder holds the line of another computer."""
        self.signed_in()
        system = {"darwin": "macOS", "win32": "Windows"}.get(easel.sys.platform, "Linux")
        other = "Windows" if system != "Windows" else "macOS"
        self.keep(chrome={"os": system, "updated": "2026-12-20T00:00:00Z"}, edge={"browser": "Edge", "os": system, "updated": "2026-12-29T00:00:00Z"},
                  pc={"browser": "Edge", "os": other, "updated": "2026-12-31T00:00:00Z"}, chromebook={"os": "Chrome OS", "updated": "2026-12-31T00:00:00Z"})
        easel.save_config({"extension": "chrome"})
        self.assertEqual([x[0] for x in easel.extension_lines(self.root)], ["edge", "chrome"])
        code, out = self.run_it()                    # neither answers, and each one counts its own miss
        self.assertIsNone(code)
        self.assertLess(out.index("in Edge"), out.index("in Chrome"))
        self.assertEqual({k: v["n"] for k, v in easel.load_config()["extension_silent"].items()}, {"edge": 1, "chrome": 1})

    # ---- one update at a time
    def test_the_daily_update_goes_first(self):
        """The extension is busy with an update of its own for longer than the command waits for an answer."""
        self.keep(mac={})
        daily = [(0.1, {"state": "running", "id": None})] + [(0.5, {"state": "running", "id": None})] * 8
        real = self.say

        def browser(exe, address):
            self.opened.append(address)
            ref = re.search(r"#update=([\w-]+)", address).group(1)

            def write():
                for pause, words in daily:
                    time.sleep(pause)
                    real("last-update.json", **words)
                time.sleep(0.3)
                real("last-update.json", id=ref, state="done", ok=True, summary=SUMMARY, install="mac")
            threading.Thread(target=write, daemon=True).start()
        args = types.SimpleNamespace(**dict(dict.fromkeys(("full", "media", "tidy", "no_feedback", "refresh_feedback", "reset_edited", "target")), units=["ABC101"]))
        out = io.StringIO()
        with mock.patch.object(easel, "open_address", browser), mock.patch.object(easel, "EXTENSION_GIVE_UP_S", 3), contextlib.redirect_stdout(out):
            code = easel.extension_run(args, False, self.root)
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(out.getvalue().count("already. This update follows it."), 1)

    def test_an_answer_that_the_next_update_follows_at_once(self):
        self.keep(mac={})
        real = self.say

        def browser(exe, address):
            ref = re.search(r"#update=([\w-]+)", address).group(1)
            mine = {"id": ref, "state": "done", "ok": True, "summary": SUMMARY, "scale_needed": False, "problems": []}
            real("last-update.json", id="another", state="running", units={}, install="mac", done={"older": {"id": "older", "state": "done", "ok": False}, ref: mine})
        args = types.SimpleNamespace(**dict(dict.fromkeys(("full", "media", "tidy", "no_feedback", "refresh_feedback", "reset_edited", "target")), units=["ABC101"]))
        out = io.StringIO()
        with mock.patch.object(easel, "open_address", browser), contextlib.redirect_stdout(out):
            code = easel.extension_run(args, False, self.root)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("ABC101: notes written.\neasel 6.0.0", out.getvalue())       # the last word on a unit can come with the answer
        self.assertIn("1 updated note", out.getvalue())
        self.assertEqual(easel.load_config()["extension"], "mac")

    def test_the_command_waits_for_its_turn(self):
        beat, word = self.root / ".easel" / "command.json", lambda: easel.fresh(easel.small_json(beat))
        easel.claim_folder(self.root)
        self.assertFalse(beat.parent.exists(), "a folder without the extension stays as it is")
        self.keep(mac={})
        self.say("last-update.json", state="running", id=None)
        out, over = io.StringIO(), []

        def claim():
            with contextlib.redirect_stdout(out):
                easel.claim_folder(self.root)
            over.append(time.time())
        t = threading.Thread(target=claim, daemon=True)
        t.start()
        time.sleep(1.5)
        self.assertFalse(over)
        self.assertFalse(beat.exists(), "the command steps back, so the extension goes on")
        self.say("last-update.json", state="done", id=None)
        t.join(10)
        self.assertTrue(over and word())
        self.assertIn("easel waits until it has finished", out.getvalue())
        self.say("last-update.json", state="running", id=None)
        easel.claim_folder(self.root)                # it has its turn already, and the extension waits
        # A word from an update that was cut short stops nobody.
        easel.CLAIMED.clear()
        self.say("last-update.json", state="running", id=None, at=int((time.time() - 60) * 1000))
        t0 = time.time()
        easel.claim_folder(self.root)
        self.assertLess(time.time() - t0, 2)

    def test_a_unit_that_the_student_unticked(self):
        self.keep(mac={})
        gone = {"state": "done", "ok": False, "why": "units", "summary": "XYZ200", "install": "mac"}
        code, out = self.run_it([(0.1, gone)], units=["XYZ200"])
        self.assertEqual(code, 1)
        self.assertIn("does not keep XYZ200 now", out)
        self.signed_in()
        self.assertIsNone(self.run_it([(0.1, gone)], units=["XYZ200"])[0], "easel updates it itself")

    def test_the_other_warnings_stay(self):
        self.keep(mac={})
        text = SUMMARY.replace("Needs you: SCALE_NEEDED", "Needs you: ABC101: the update is incomplete, run easel again later; SCALE_NEEDED")
        code, out = self.run_it([(0.1, {"state": "done", "ok": True, "summary": text, "install": "mac"})])
        self.assertEqual(code, 0)
        self.assertIn("Needs you: ABC101: the update is incomplete, run easel again later.\n", out)
        self.assertNotIn("SCALE_NEEDED", out)
        self.assertNotIn("grade scale", out, "the student chose one, or skipped it")

    def test_a_browser_that_closes(self):
        self.keep(mac={})
        code, out = self.run_it([(0.1, {"state": "running", "units": {}})])
        self.assertEqual(code, 1)
        self.assertIn("Your notes are safe", out)

    def test_what_went_wrong(self):
        self.keep(mac={})
        for why, words in (("network", "Canvas did not answer"), ("signin", "signed you out"), ("error", "it broke")):
            code, out = self.run_it([(0.1, {"state": "done", "ok": False, "why": why, "summary": "it broke", "install": "mac"})])
            self.assertEqual(code, 1)
            self.assertIn(words, out)
        code, out = self.run_it([(0.1, {"state": "done", "ok": False, "summary": SUMMARY, "problems": ["ABC101: a.pdf did not save (x)"], "install": "mac"})])
        self.assertEqual(code, 1)
        self.assertIn("Needs you: ABC101: a.pdf did not save (x)", out)

    def test_runs_that_the_extension_cannot_do(self):
        self.assertIsNone(self.run_it()[0], "no extension keeps this folder")
        self.keep(mac={})
        self.assertIsNone(self.run_it(units=["NEW300"])[0], "a unit that the student did not tick")
        self.assertIsNone(self.run_it(media=True)[0])
        self.keep(mac={"id": "https://example.com"})
        self.assertIsNone(self.run_it()[0], "a line that easel did not write")
        self.program.unlink()
        self.keep(mac={})
        self.assertIsNone(self.run_it()[0], "no browser")
        self.assertEqual(self.opened, [])

    def test_the_line_about_the_extension_comes_once(self):
        line = easel.about_extension(self.root)
        self.assertTrue(line.startswith("NEW: ") and line.endswith(ID), line)
        self.assertIsNone(easel.about_extension(self.root))
        easel.save_config({})
        self.keep(mac={})
        self.assertIsNone(easel.about_extension(self.root), "the student has it already")


if __name__ == "__main__":
    unittest.main()
