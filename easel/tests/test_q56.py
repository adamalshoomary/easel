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
        (self.home / "chrome" / "Default").mkdir(parents=True)
        for opened in (2, 3, 3):                                               # after three misses, easel stops asking
            self.assertIsNone(self.run_it()[0])
            self.assertEqual(len(self.opened), opened)
        self.keep(mac={}, pc={"browser": "Edge", "updated": "2026-12-30T00:00:00Z"})
        code, out = self.run_it([(0.1, {"state": "done", "ok": True, "summary": SUMMARY, "install": "pc"})])
        self.assertEqual((code, len(self.opened)), (0, 4), "a new install gets a try")
        self.assertIn("in Edge", out)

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
