"""Q38 tests: a run that stops halfway, such as when the student closes the terminal window, leaves no note behind.

    python -m unittest discover -s easel/tests -v
"""
import copy
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel

easel = base.easel
ONE, TWO = "Week 01 - Basics.md", "Week 02 - More.md"


DECK, HANDOUT = base.make_pptx(), base.make_docx()      # made once: a zip holds the time it was made


class Stop(BaseException):
    """The program ends here. No handler of easel's own may catch it."""


def canvas(n):
    """The unit at three times. Each time, every text on Canvas is a new one, and so are two of the files."""
    b = copy.deepcopy(base.make_bundle())
    if n > 1:
        for m in b["modules"]:
            for it in m["items"]:
                if it.get("body_md"):
                    it["body_md"] += f" Version {n}."
        for a in b["assignments"]:
            a["description_md"] += f"\n\nVersion {n}."
        b["announcements"][0]["message_md"] += f" Version {n}."
        b["modules"].append({"id": 7, "name": "Week 3: New", "position": 7, "items": [
            {"id": 71, "type": "Page", "title": "New", "page_url": "new", "html_url": f"{base.ORIGIN}/courses/9/pages/new",
             "body_md": f"A new week. Version {n}. [Deck](FILE:504)", "updated_at": f"2026-07-0{n}T00:00:00Z"}]})
    for x in (b["feedback_candidates"][0], b["assignments"][0]["submission"]):         # marked again, so each run collects the feedback
        x["graded_at"] = x["posted_at"] = f"2026-09-0{n}T03:00:00Z"
    b["modules"][0]["items"].append({"id": 15, "type": "File", "title": "Handout.docx", "content_id": 505, "file_id": "505"})
    b["files"]["502"]["updated_at"] = f"2026-07-0{n}T00:00:00Z"
    blobs = {"502": b"%PDF slides " + b"x" * n, "505": HANDOUT, "504": DECK, "501": b"template", "602": b"feedback", "601": base.PDF}
    for fid, name in (("504", "Deck.pptx"), ("505", "Handout.docx")):
        b["files"][fid] = {"id": fid, "display_name": name, "content_type": "application/octet-stream", "updated_at": "2026-07-01T00:00:00Z"}
    for fid, blob in blobs.items():
        b["files"][fid]["size"] = len(blob)
    if n < 2:
        del b["files"]["504"]
    return b, blobs


def feedback(n):
    import base64
    return {"results": [{"key": "7001-601", "status": "ok", "pdf": base64.b64encode(b"%PDF marked " + str(n).encode()).decode(),
                         "annotations": [{"id": "1", "type": "point", "page": 0, "author": "Dr Tutor", "contents": f"Marker's note {n}."}]}]}


def run(root, n):
    b, blobs = canvas(n)
    return base.run_unit(b, root, blobs=blobs, feedback=feedback(n))


def stopped_run(root, n, at, after):
    """A run that ends at its change number `at` on the disk, just before the change or just after it.
    Returns False when the run has fewer changes."""
    count = [0]

    def guarded(f):
        def g(*a, **kw):
            count[0] += 1
            if count[0] == at and not after:
                raise Stop()
            out = f(*a, **kw)
            if count[0] == at:
                raise Stop()
            return out
        return g
    try:
        with mock.patch.object(easel, "replace_file", guarded(easel.replace_file)), mock.patch.object(easel, "remove_file", guarded(easel.remove_file)), \
                mock.patch.object(easel, "note_down", guarded(easel.note_down)), mock.patch.object(easel.os, "rename", guarded(os.rename)):
            run(root, n)
    except Stop:
        return True
    return False


def contents(root):
    T = next(Path(root).glob("ABC101*"))
    files = {p.relative_to(T).as_posix(): p.read_bytes() for p in T.rglob("*") if p.is_file() and ".easel" not in p.parts}
    m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
    index = files["INDEX.md"].decode("utf-8")
    files["INDEX.md"] = index.split("## Last update")[0]           # it names what changed since the last finished run
    left = [p.name for p in (T / ".easel").iterdir() if p.name not in ("manifest.json", "report.txt", "coverage.md", "coverage.json", "backups")]
    return files, {n["path"]: bool(n.get("edited")) for n in m["notes"]}, left


class StoppedRun(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.top = Path(tempfile.mkdtemp(prefix="easel-q38-"))

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)
        shutil.rmtree(Path(base.TMP_HOME) / "bundles", ignore_errors=True)

    def used_folder(self):
        """A finished folder with the student's own text in it, and two weeks that easel has to rename."""
        root = self.top / "used"
        root.mkdir()
        run(root, 1)
        T = next(root.glob("ABC101*"))
        weeks = T / "3 Weeks"
        for p, line in ((weeks / ONE, "Mine, week one."), (weeks / TWO, "Mine, week two.")):
            p.write_text(p.read_text(encoding="utf-8") + "\n" + line + "\n", encoding="utf-8")
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        text = a1.read_text(encoding="utf-8")
        self.assertIn("Write a report.", text)
        a1.write_text(text.replace("Write a report.", "Write a report. The tutor said 900 words."), encoding="utf-8")
        (weeks / ONE).rename(weeks / "x")
        (weeks / TWO).rename(weeks / ONE)
        (weeks / "x").rename(weeks / TWO)
        p = T / ".easel" / "manifest.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        for n in m["notes"]:
            n["path"] = {"3 Weeks/" + ONE: "3 Weeks/" + TWO, "3 Weeks/" + TWO: "3 Weeks/" + ONE}.get(n["path"], n["path"])
        p.write_text(json.dumps(m), encoding="utf-8")
        return root

    def stop_everywhere(self, start, last):
        """Stop the second run at each change it makes. The run after it must leave what a run with no stop leaves."""
        want_root = self.top / "want"
        shutil.copytree(start, want_root)
        run(want_root, 2)
        run(want_root, last)
        want = contents(want_root)
        self.assertEqual(want[2], [])
        at = 1
        while True:         # stopping before change 2 leaves the same disk as stopping after change 1
            root = self.top / f"stop-{at}"
            shutil.copytree(start, root)
            with self.subTest(change=at):
                if not stopped_run(root, 2, at, True):
                    break
                record = easel.unfinished_path(next(root.glob("ABC101*")))
                if record.exists() and at % 2:
                    with open(record, "a", encoding="utf-8") as f:
                        f.write('{"note": {"key": "Week 0')              # the run stopped in the middle of a line
                run(root, last)
                got = contents(root)
                self.assertEqual(sorted(got[0]), sorted(want[0]))
                self.assertEqual([k for k in want[0] if got[0][k] != want[0][k]], [])
                self.assertEqual(got[1:], want[1:])
            shutil.rmtree(root, ignore_errors=True)
            at += 1
        self.assertGreater(at, 20)

    def test_two_stops_in_a_row(self):
        start = self.used_folder()
        want_root = self.top / "want"
        shutil.copytree(start, want_root)
        run(want_root, 2)
        run(want_root, 3)
        want = contents(want_root)
        for first in range(2, 40, 5):
            for second in range(1, 40, 6):
                root = self.top / f"stop-{first}-{second}"
                shutil.copytree(start, root)
                with self.subTest(first=first, second=second):
                    stopped_run(root, 2, first, True)
                    stopped_run(root, 3, second, second % 4 == 1)
                    run(root, 3)
                    got = contents(root)
                    self.assertEqual([k for k in set(want[0]) | set(got[0]) if got[0].get(k) != want[0].get(k)], [])
                    self.assertEqual(got[1:], want[1:])
                shutil.rmtree(root, ignore_errors=True)

    def test_an_edit_after_the_stop_stays(self):
        """The student changes notes after the stop: one that the run had written, and one that it had not reached."""
        for at in (24, 30, 36):
            root = self.top / f"edit-{at}"
            shutil.copytree(self.used_folder() if not (self.top / "used").exists() else self.top / "used", root)
            self.assertTrue(stopped_run(root, 2, at, True))
            T = next(root.glob("ABC101*"))
            for p, old, new in ((next((T / "2 Assessments").glob("Assignment 2*.md")), "Build it.", "Build it. Ask Sam first."),
                                (T / "3 Weeks" / ONE, "Hello.", "Hello. I was there.")):
                text = p.read_text(encoding="utf-8")
                self.assertIn(old, text, p.name)
                p.write_text(text.replace(old, new), encoding="utf-8")
            run(root, 3)
            with self.subTest(at=at):
                self.assertIn("Ask Sam first.", next((T / "2 Assessments").glob("Assignment 2*.md")).read_text(encoding="utf-8"))
                self.assertIn("I was there.", (T / "3 Weeks" / ONE).read_text(encoding="utf-8"))
                self.assertIn("Mine, week one.", (T / "3 Weeks" / ONE).read_text(encoding="utf-8"))
                self.assertIn("Version 3.", (T / "3 Weeks" / TWO).read_text(encoding="utf-8"))
                self.assertIn("The tutor said 900 words.", next((T / "2 Assessments").glob("Assignment 1*.md")).read_text(encoding="utf-8"))

    def test_a_stop_in_the_browser_waits_for_the_browser(self):
        """The extension keeps the texts of notes that change names in Chrome's own storage. The command cannot see them,
        and one of them was lost when it took over the unit."""
        root, late = self.top / "browser", self.top / "late"
        shutil.copytree(self.used_folder(), root)
        self.assertTrue(stopped_run(root, 2, 30, True))
        T = next(root.glob("ABC101*"))
        with open(T / ".easel" / "unfinished.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"extension": "mac"}) + "\n")
        shutil.copytree(root, late)
        files = lambda: {x.relative_to(T).as_posix(): x.read_bytes() for x in T.rglob("*") if x.is_file()}
        before = files()
        for install in (None, "pc"):                       # the command, and easel in another browser
            with mock.patch.object(easel, "INSTALL", install), self.assertRaises(easel.StoppedInBrowser) as e:
                run(root, 3)
            self.assertIn("click Update now", str(e.exception))
            self.assertEqual(files(), before, "nothing changes in the unit")
        with mock.patch.object(easel, "INSTALL", "mac"):
            run(root, 3)
        self.assertFalse((T / ".easel" / "unfinished.jsonl").exists())
        # After a week, that browser is not coming back.
        old = next(late.glob("ABC101*")) / ".easel" / "unfinished.jsonl"
        os.utime(old, (time.time() - 8 * 86400,) * 2)
        run(late, 3)
        self.assertFalse(old.exists())

    def test_a_stop_while_a_marked_pdf_is_written(self):
        """The PDF went straight to its final name. Half a PDF then stayed there, and the next run saved a second one."""
        start = self.used_folder()
        want_root, root = self.top / "want", self.top / "stop"
        shutil.copytree(start, want_root)
        shutil.copytree(start, root)
        run(want_root, 2)
        real = easel.replace_file

        def stop_at_pdf(src, dst, *a):
            if str(dst).endswith("(annotated).pdf"):
                raise Stop()
            real(src, dst, *a)
        with mock.patch.object(easel, "replace_file", stop_at_pdf), self.assertRaises(Stop):
            run(root, 2)
        pdf = next(root.rglob("*(annotated).pdf"))
        self.assertEqual(pdf.read_bytes(), b"%PDF marked 1", "the last good copy is whole")
        run(root, 2)
        self.assertEqual(contents(root), contents(want_root))
        self.assertEqual(list(root.rglob("*.easel-tmp")), [])

    def test_names_from_before_a_rename_stay_known(self):
        """A note that the run had not reached links the weeks by their old names. easel still knows them as its own links."""
        root = self.used_folder()
        T = next(root.glob("ABC101*"))
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        weeks = {n["path"] for n in m["notes"] if n["path"].startswith("3 Weeks/")}
        self.assertTrue(stopped_run(root, 2, 7, True))            # after both renames, before the first note
        u = easel.Unit("ABC101", easel.Path(T), easel.Path(root))
        easel.pick_up(u)
        self.assertEqual(sorted(u.old["renamed"]), sorted(weeks))
        self.assertLessEqual(weeks, set(easel.recorded_paths(u)))

    def test_a_run_that_only_renames(self):
        """No text changes, so no line names the two weeks. The run stops after its manifest, before it removes its list (Q57)."""
        start = self.used_folder()
        want_root = self.top / "want"
        shutil.copytree(start, want_root)
        run(want_root, 1)
        run(want_root, 1)
        want, at = contents(want_root), 1
        while True:
            root = self.top / f"stop-{at}"
            shutil.copytree(start, root)
            if not stopped_run(root, 1, at, True):
                break
            run(root, 1)
            with self.subTest(change=at):
                self.assertEqual(contents(root), want)
            shutil.rmtree(root, ignore_errors=True)
            at += 1
        self.assertGreater(at, 5)

    def test_a_repeat_run(self):
        self.stop_everywhere(self.used_folder(), 3)

    def test_a_first_run(self):
        (self.top / "empty").mkdir()
        self.stop_everywhere(self.top / "empty", 2)


if __name__ == "__main__":
    unittest.main()
