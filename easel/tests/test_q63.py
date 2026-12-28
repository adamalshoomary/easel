"""Q63 tests: a browser on Windows cannot write a long path, so easel cuts a file name when its whole path has no room.

    python -m unittest discover -s easel/tests -v
"""
import base64
import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel

easel = base.easel
Path = easel.Path             # on Windows it reads a path of any length, and these tests make long ones
LONG = ("Group 12 final submission for the collaborative project with all appendices, the signed cover sheet and the "
        "statement of who wrote which part of the report")
VTT = "WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\nWelcome to the lecture.\n"
MARKED = {"results": [{"key": "7001-601", "status": "ok", "annotations": [], "pdf": base64.b64encode(base.PDF).decode()}]}


def long_names():
    """The small unit, with a long name for each kind of file that easel writes."""
    b = copy.deepcopy(base.make_bundle())
    names = {"501": f"Template {LONG}.docx", "502": f"Slides {LONG}.pdf", "504": f"Deck {LONG} A.pptx", "505": f"Deck {LONG} B.pptx",
             "601": f"{LONG}.pdf", "602": f"Feedback {LONG}.docx"}
    kind = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    for fid in ("504", "505"):
        b["files"][fid] = {"id": fid, "size": 10, "content_type": kind, "updated_at": "2026-07-01T00:00:00Z"}
    for fid, name in names.items():
        b["files"][fid]["display_name"] = name
    page = b["modules"][0]["items"][0]
    page["body_md"] += (" [Deck A](FILE:504) [Deck B](FILE:505)\n\n[Lecture.mp4](%s/media_attachments_iframe/77?embedded=true&type=video)\n\nTRANSCRIPT:att:77\n" % base.ORIGIN)
    b["media"] = {"att:77": {"kind": "attachment", "id": "77", "title": f"Lecture {LONG}.mp4", "status": 200,
                             "tracks": [{"id": 1, "locale": "en", "kind": "subtitles", "content": VTT}]}}
    b["assignments"][0]["name"] = "ABC101 Assignment 1: A collaborative report on systems, people and the ways in which they meet"
    return b


def wipe(folder, quiet=False):
    """Windows deletes a file with a long path only when the folder's own path starts with the long prefix."""
    shutil.rmtree(easel.long_form(str(folder)) if os.name == "nt" else folder, quiet)


class Room(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q63-"))
        self.addCleanup(wipe, self.root, True)
        p = mock.patch.object(base, "Path", Path)
        p.start()
        self.addCleanup(p.stop)

    def run_unit(self, room, bundle=None):
        deck = base.make_pptx()
        with mock.patch.object(easel, "ROOM", room):
            u = base.run_unit(bundle or long_names(), self.root, feedback=copy.deepcopy(MARKED), blobs={"504": deck, "505": deck + b" "})
        return u, sorted(f.relative_to(self.root).as_posix() for f in self.root.rglob("*") if f.is_file())

    def assertWhole(self, u):
        ok, bad, broken, leftovers, orphans = easel.check_links(u.target)
        self.assertEqual((bad, leftovers, orphans), (0, [], []), broken)
        return ok

    def test_every_path_fits(self):
        """The room in a folder inside Documents, in a OneDrive folder with a long name, and the least that easel accepts."""
        want = None
        for room in (212, 166, 120):
            with self.subTest(room=room):
                wipe(self.root)
                self.root.mkdir()
                u, files = self.run_unit(room)
                self.assertEqual([f for f in files if easel.units16(f) > room], [])
                self.assertGreater(max(map(easel.units16, files)), room - 12, "a name is cut no more than it has to be")
                ok = self.assertWhole(u)
                want = want or (len(files), ok)
                self.assertEqual((len(files), ok), want, "no file and no link is missing")
                self.assertEqual(len([f for f in files if "(annotated)" in f]), 1)
                self.assertEqual(len([f for f in files if f.endswith(".pptx")]), 2, "two long names that differ at the end stay two files")
                self.assertEqual(self.run_unit(room)[1], files, "a repeat makes the same names")

    def test_nothing_changes_with_room(self):
        """The command has no limit, and a browser with enough room makes the command's names."""
        names = self.run_unit(None)[1]
        self.assertTrue([f for f in names if f.endswith(f"/Your submission/{LONG}.pdf")], names)
        self.assertGreater(max(map(len, names)), 212)
        wipe(self.root)
        self.root.mkdir()
        self.assertEqual(self.run_unit(max(map(len, names)))[1], names)

    def test_a_file_that_is_there_keeps_its_name(self):
        """A folder that the command filled: the browser leaves each file where it is and downloads none."""
        files = self.run_unit(None)[1]
        with mock.patch.object(easel, "ROOM", 166):
            u = easel.Unit("ABC101", easel.find_target(self.root, "ABC101"), self.root)
            need, _ = easel.plan_unit(u, long_names())
        self.assertEqual(need, [])
        self.assertEqual({p["action"] for f, p in u.plan.fplan.items() if f != "503"}, {"reuse"})
        u, after = self.run_unit(166)
        self.assertEqual([f for f in files if f not in after], [])
        self.assertEqual(easel.check_links(u.target)[1], 0)

    def test_letters_that_windows_counts_twice(self):
        root = Path("/notes")
        with mock.patch.object(easel, "ROOM", 60):
            p = easel.fit(root, root / "Unit" / "Files", "🎨" * 60, ".pdf")
        self.assertLessEqual(easel.units16(p.relative_to(root).as_posix()), 60)
        self.assertRegex(p.name, "^(🎨)+\\.pdf$")


if __name__ == "__main__":
    unittest.main()
