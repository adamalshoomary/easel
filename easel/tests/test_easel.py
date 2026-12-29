"""Offline tests for the easel helper. They use made-up Canvas data and run on macOS, Windows and Linux.

    python -m unittest discover -s easel/tests -v
"""
import atexit
import base64
import copy
import html
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
import urllib.error
import urllib.request
from datetime import timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "skills" / "easel" / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ["EASEL_NO_UPDATE"] = "1"
TMP_HOME = tempfile.mkdtemp(prefix="easel-test-home-")
os.environ["EASEL_HOME"] = TMP_HOME
atexit.register(shutil.rmtree, TMP_HOME, True)
import easel  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import release_files  # noqa: E402

ORIGIN = "https://canvas.example.edu"
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def make_bundle(weighted=True):
    """A small unit: two weeks, three assessments, one empty exam group, files, staff, groups and an Inbox thread."""
    rubric = [
        {"id": "_c1", "description": "Analysis", "long_description": "Depth of analysis.", "points": 10, "use_range": False,
         "ratings": [{"id": "r1a", "description": "High Distinction", "long_description": "Deep.", "points": 10},
                     {"id": "r1b", "description": "Credit", "long_description": "Sound.", "points": 6},
                     {"id": "r1c", "description": "Fail", "long_description": "Missing.", "points": 0}]},
        {"id": "_c2", "description": "Writing [clarity]", "long_description": "Clear writing.", "points": 10, "use_range": True,
         "ratings": [{"id": "r2a", "description": "Excellent", "long_description": "", "points": 10},
                     {"id": "r2b", "description": "Good", "long_description": "", "points": 7},
                     {"id": "r2c", "description": "Poor", "long_description": "", "points": 3}]},
    ]
    asg1 = {"id": 101, "name": "ABC101 Assignment 1: Report [Individual] (20%)", "due_at": "2026-08-20T13:59:00Z",
            "points_possible": 20, "grading_type": "points", "omit_from_final_grade": False, "published": True,
            "submission_types": ["online_upload"], "html_url": f"{ORIGIN}/courses/9/assignments/101", "assignment_group_id": 1,
            "rubric": rubric, "rubric_settings": {"title": "Report rubric", "points_possible": 20},
            "description_md": "Write a report. See [the template](FILE:501).",
            "submission": {"id": 7001, "workflow_state": "graded", "attempt": 1, "submitted_at": "2026-08-19T10:00:00Z",
                           "graded_at": "2026-09-01T03:00:00Z", "posted_at": "2026-09-01T03:00:00Z", "score": 15, "grade": "15",
                           "late": False, "missing": False, "excused": False, "files": ["601"],
                           "comments": [{"id": 1, "author": "Dr Tutor", "author_id": 50, "staff": True, "created_at": "2026-09-01T03:00:00Z",
                                         "comment": "Good work.\nExpand section 2.", "attachments": ["602"]}],
                           "rubric_assessment": {"_c1": {"rating_id": "r1a", "points": 10, "comments": "Strong analysis."},
                                                 "_c2": {"points": 5, "comments": ""}}}}
    asg2 = {"id": 102, "name": "ABC101 Assignment 2: Build", "due_at": "2026-10-30T13:59:00Z", "points_possible": 40,
            "grading_type": "points", "published": True, "submission_types": ["online_upload"],
            "html_url": f"{ORIGIN}/courses/9/assignments/102", "assignment_group_id": 2, "rubric": [], "description_md": "Build it.",
            "submission": None}
    quiz1 = {"id": 103, "name": "Weekly quiz 1", "due_at": "2026-08-01T13:59:00Z", "points_possible": 5, "grading_type": "points",
             "published": True, "submission_types": ["online_quiz"], "html_url": f"{ORIGIN}/courses/9/assignments/103",
             "assignment_group_id": 1, "rubric": [], "description_md": "",
             "submission": {"id": 7003, "workflow_state": "graded", "submitted_at": "2026-07-30T00:00:00Z", "score": 5, "files": [], "comments": []}}
    files = {
        "501": {"id": "501", "display_name": "Report template.docx", "size": 10, "content_type": "application/vnd.openxmlformats", "updated_at": "2026-07-01T00:00:00Z"},
        "502": {"id": "502", "display_name": "Week 1 slides (final).pdf", "size": 12, "content_type": "application/pdf", "updated_at": "2026-07-01T00:00:00Z"},
        "503": {"id": "503", "display_name": "diagram.png", "size": 5, "content_type": "image/png", "updated_at": "2026-07-01T00:00:00Z"},
        "601": {"id": "601", "display_name": "my report.pdf", "size": len(PDF), "content_type": "application/pdf", "updated_at": "2026-08-19T10:00:00Z",
                "role": "submission", "assignment_id": 101},
        "602": {"id": "602", "display_name": "feedback.docx", "size": 8, "content_type": "application/vnd.openxmlformats", "updated_at": "2026-09-01T03:00:00Z",
                "role": "feedback", "assignment_id": 101},
    }
    return {
        "easel": "4.0.0", "format": 4, "unit": "ABC101", "origin": ORIGIN, "scraped_at": "2026-10-07T00:00:00Z",
        "course": {"id": 9, "name": "ABC101_26se2 Test Unit", "course_code": "ABC101_26se2", "term": "2026 SEM-2", "teachers": ["Dr Tutor"],
                   "hide_final_grades": True, "apply_group_weights": weighted,
                   "grading_scheme": {"title": "7-Point Scale", "data": [["7", 0.85], ["6", 0.75], ["5", 0.65], ["4", 0.5], ["3", 0.4], ["2", 0.25], ["1", 0]]},
                   "tabs": [{"label": "Echo360", "type": "external", "html_url": f"{ORIGIN}/courses/9/external_tools/1"}]},
        "staff": [{"id": 50, "name": "Dr Tutor", "sortable_name": "Tutor, Dr", "roles": ["Coordinator"]}],
        "groups": [{"id": 3, "name": "Group 7", "members": ["Ann", "Ben"]}],
        "inbox": [{"id": 11, "subject": "Extension", "last_at": "2026-09-02T00:00:00Z",
                   "messages": [{"author": "Dr Tutor", "author_id": 50, "staff": True, "created_at": "2026-09-02T00:00:00Z", "body": "Approved.", "attachments": []}]}],
        "modules": [
            {"id": 1, "name": "Week 1: Basics", "position": 1, "items": [
                {"id": 11, "type": "Page", "title": "Welcome", "page_url": "welcome", "html_url": f"{ORIGIN}/courses/9/pages/welcome",
                 "body_md": "Hello. Slides: [slides](FILE:502). Figure: [image: a diagram]", "updated_at": "2026-07-01T00:00:00Z"},
                {"id": 12, "type": "Assignment", "title": "Assignment 1: Report [Individual] (20%)", "content_id": 101, "assignment_id": 101,
                 "html_url": f"{ORIGIN}/courses/9/assignments/101"},
                {"id": 13, "type": "File", "title": "diagram.png", "content_id": 503, "file_id": "503"}]},
            {"id": 2, "name": "Week 2: More", "position": 2, "items": [
                {"id": 21, "type": "Page", "title": "My notes", "page_url": "my-notes", "html_url": f"{ORIGIN}/courses/9/pages/my-notes",
                 "body_md": "A Canvas page called My notes.", "updated_at": "2026-07-02T00:00:00Z"}]},
            {"id": 3, "name": "Assessment information", "position": 3, "items": [
                {"id": 31, "type": "Page", "title": "Overview", "page_url": "overview", "html_url": f"{ORIGIN}/courses/9/pages/overview",
                 "body_md": "Weights are on the Grades tab.", "updated_at": "2026-07-03T00:00:00Z"}]},
        ],
        "assignments": [asg1, asg2, quiz1],
        "announcements": [{"id": 900, "title": "Welcome", "posted_at": "2026-07-01T00:00:00Z", "author": "Dr Tutor",
                           "html_url": f"{ORIGIN}/courses/9/discussion_topics/900", "message_md": "Hi all.", "attachments": []}],
        "syllabus_md": "",
        "assignment_groups": [{"id": 1, "name": "Assignments", "position": 1, "group_weight": 50, "rules": {}},
                              {"id": 2, "name": "Project", "position": 2, "group_weight": 20, "rules": {}},
                              {"id": 4, "name": "Final exam", "position": 3, "group_weight": 30, "rules": {}}],
        "group_weights": weighted, "extra_pages": [], "extra_discussions": [], "extra_files": [], "files": files,
        "feedback_candidates": [{"key": "7001-601", "assignment_id": 101, "file_id": "601", "graded_at": "2026-09-01T03:00:00Z",
                                 "posted_at": "2026-09-01T03:00:00Z"}],
        "api_status": {}, "fetch_ms": 1000, "coverage": {"words": 100, "missing": 0, "pages": []},
    }


def run_unit(bundle, root, received=None, reset_edited=False, feedback=None, blobs=None, cache=False):
    """Plan and write one unit the way the server does, with fake downloads. cache=True also keeps the
    Canvas data the way the server does, so a later run can fall back on it."""
    easel.set_origin(ORIGIN)
    u = easel.Unit(bundle["unit"], easel.find_target(Path(root), bundle["unit"]), Path(root))
    u.reset_edited = reset_edited
    if cache:
        easel.write_text(easel.bundle_path(bundle["unit"]), json.dumps(bundle))
    need, keys = easel.plan_unit(u, copy.deepcopy(bundle))
    for fid in need:
        p = u.staging / fid
        p.write_bytes((blobs or {}).get(fid) or (PDF if fid == "601" else b"x" * 10))
        u.received[fid] = p
    easel.finalize(u)
    if feedback is not None:
        u.viewer_keys = keys
        easel.apply_feedback({u.code: u}, feedback)
    return u


A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_ = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _zip(parts):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


def make_pptx():
    """Three slides: a title slide, a slide with speaker notes, a slide with a table. Slide 3 comes first in the file list."""
    def sp(*paras):
        return f'<p:sp xmlns:p="{P_}" xmlns:a="{A}"><p:txBody>' + "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras) + "</p:txBody></p:sp>"
    slide = lambda body: f'<p:sld xmlns:p="{P_}" xmlns:a="{A}"><p:cSld><p:spTree>{body}</p:spTree></p:cSld></p:sld>'
    tbl = (f'<p:graphicFrame xmlns:p="{P_}" xmlns:a="{A}"><a:graphic><a:graphicData><a:tbl>'
           '<a:tr><a:tc><a:txBody><a:p><a:r><a:t>Layer</a:t></a:r></a:p></a:txBody></a:tc><a:tc><a:txBody><a:p><a:r><a:t>Example</a:t></a:r></a:p></a:txBody></a:tc></a:tr>'
           '<a:tr><a:tc><a:txBody><a:p><a:r><a:t>Link</a:t></a:r></a:p></a:txBody></a:tc><a:tc><a:txBody><a:p><a:r><a:t>Ethernet</a:t></a:r></a:p></a:txBody></a:tc></a:tr>'
           '</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
    return _zip({
        "ppt/presentation.xml": f'<p:presentation xmlns:p="{P_}" xmlns:r="{R}"><p:sldIdLst><p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId3"/><p:sldId id="258" r:id="rId1"/></p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Target="slides/slide1.xml"/><Relationship Id="rId2" Target="slides/slide2.xml"/><Relationship Id="rId3" Target="slides/slide3.xml"/></Relationships>',
        "ppt/slides/slide2.xml": slide(sp("Welcome to IFB102") + sp("Bits and bytes", "Why they matter")),
        "ppt/slides/slide3.xml": slide(sp("Networks") + sp("Layers of the stack")),
        "ppt/slides/_rels/slide3.xml.rels": f'<Relationships xmlns="{REL}"><Relationship Id="rId9" Target="../notesSlides/notesSlide1.xml"/></Relationships>',
        "ppt/notesSlides/notesSlide1.xml": slide(sp("Remind them about the quiz.") + sp("2")),
        "ppt/slides/slide1.xml": slide(tbl),
    })


def make_docx():
    para = lambda t, style=None, num=False: (f'<w:p><w:pPr>{f"<w:pStyle w:val={chr(34)}{style}{chr(34)}/>" if style else ""}{"<w:numPr/>" if num else ""}</w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>')
    cell_ = lambda t: f"<w:tc>{para(t)}</w:tc>"
    body = (para("Assessment brief", "Heading1") + para("Write a report on one computer system.") + para("Write 500 words.", num=True) +
            f"<w:tbl><w:tr>{cell_('Criterion')}{cell_('Marks')}</w:tr><w:tr>{cell_('Analysis')}{cell_('10')}</w:tr></w:tbl>")
    return _zip({"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'})


VTT = 'WEBVTT\n\nNOTE made up for the tests\n\n1\n00:00:01.000 --> 00:00:03.000\n<v Lecturer>Welcome to week one.</v>\n\n2\n00:00:03.000 --> 00:00:05.000\nWelcome to week one. Today we cover\n\n3\n00:00:05.000 --> 00:00:07.000\nToday we cover networks &amp; graphs.\n\n4\n00:00:12.000 --> 00:00:14.000\nAfter a long pause, we continue\n\n5\n00:00:14.500 --> 00:01:15.000\nwith a second paragraph that runs past a minute and has no sentence end yet\n\n6\n00:01:15.000 --> 00:01:17.000\nuntil here.\n\n7\n00:01:17.500 --> 00:01:19.000\nA third paragraph starts.\n'
SRT = '1\n00:00:01,000 --> 00:00:02,500\nFirst line.\n\n2\n00:00:02,500 --> 00:00:04,000\nSecond line.\n'


class Helpers(unittest.TestCase):
    def test_vtt_to_paragraphs(self):
        cues = easel.merge_rolling(easel.parse_cues(VTT))
        paras = easel.paragraphs(cues)
        self.assertEqual(paras[0][2], "Welcome to week one. Today we cover networks & graphs.")   # rolling repeats merged, tags and entities gone
        self.assertEqual([easel.fmt_hms(s) for s, _, _ in paras], ["0:00:01", "0:00:12", "0:01:17"])
        self.assertTrue(paras[1][2].endswith("until here."))                                # the 60 s rule waits for a sentence end
        zoom = [(0, 2, "Ann Lee: Hello all."), (2, 4, "Ann Lee: Today is week two."), (4, 6, "Bob Ray: Can you hear me?"), (6, 8, "Ann Lee: Yes.")]
        paras = easel.paragraphs(zoom)
        self.assertEqual([(w, x) for _, w, x in paras], [("Ann Lee", "Hello all. Today is week two."), ("Bob Ray", "Can you hear me?"), ("Ann Lee", "Yes.")])
        self.assertEqual(easel.fmt_duration(3905), "1 h 05 min")
        self.assertEqual(easel.fmt_duration(600), "10 min")

    def test_srt_cues(self):
        cues = easel.parse_cues(SRT)
        self.assertEqual(cues, [(1.0, 2.5, "First line."), (2.5, 4.0, "Second line.")])
        self.assertIsNone(easel.choose_track([{"locale": "en", "content": ""}], "en-AU"))
        picked = easel.choose_track([{"locale": "fr", "content": "a"}, {"locale": "en-GB", "content": "b"}], "en-AU")
        self.assertEqual(picked["locale"], "en-GB")

    def test_split_my_notes(self):
        body = "# T\n\ntext\n\n## My notes\n\n" + easel.MY_NOTES_HINT + "\n\nmine\n"
        gen, mine = easel.split_my_notes(body)
        self.assertEqual(mine, "mine")
        self.assertTrue(gen.endswith("text\n\n"))
        self.assertEqual(easel.split_my_notes("# T\n\nno section\n"), ("# T\n\nno section\n", None))

    def test_names(self):
        self.assertEqual(easel.clean_name('a/b: c*?"<>|'), "a-b - c")
        self.assertEqual(easel.clean_name("CON"), "CON note")
        self.assertEqual(easel.UNIT_PREFIX.sub("", "IFB102_PRAC 1: Set up"), "PRAC 1: Set up")
        self.assertEqual(easel.UNIT_PREFIX.sub("", "IFB220_26se2 Week 3"), "Week 3")
        self.assertEqual(easel.short_title("IFB240 Assessment Task 2 - Part A submission link (5%)"), "Assessment Task 2 - Part A")

    def test_versions_agree(self):
        v = (ROOT / "skills" / "easel" / "VERSION").read_text(encoding="utf-8").split()[0]
        self.assertEqual(v, easel.VERSION)

    def test_yaml(self):
        self.assertEqual(easel.yaml_val("marked"), "marked")
        self.assertEqual(easel.yaml_val("2026 SEM-2"), '"2026 SEM-2"')
        self.assertEqual(easel.yaml_val("https://x.y/z"), '"https://x.y/z"')
        self.assertEqual(easel.yaml_val(6.0), "6")


class Grades(unittest.TestCase):
    def test_weighted_with_empty_exam(self):
        g = easel.Grades(make_bundle(weighted=True))
        # Assignments group: 15/20 and 5/5 = 20/25 = 0.8. Project unmarked. Exam has no Canvas assessment yet.
        self.assertAlmostEqual(g.total(), 0.8)
        self.assertAlmostEqual(g.total(fill=0.0, empty_fill=0.0), 0.5 * 0.8)
        self.assertAlmostEqual(g.total(fill=1.0, empty_fill=1.0), 0.5 * 0.8 + 0.2 + 0.3)
        need = g.need(0.85)
        self.assertAlmostEqual(need, (0.85 - 0.4) / 0.5, places=4)
        self.assertEqual(g.need(0.3), "secured")

    def test_points_and_drop_lowest(self):
        b = make_bundle(weighted=False)
        b["assignment_groups"][0]["rules"] = {"drop_lowest": 1}
        g = easel.Grades(b)
        # Drop lowest of 15/20 (0.75) and 5/5 (1.0): keeps 5/5. Exam group has no assessments and no weight in points mode.
        self.assertAlmostEqual(g.total(), 1.0)

    @staticmethod
    def grades(scores, weighted=False, rules=None, weight=100, groups=None):
        """A unit from (score, points) pairs in one group, or several groups as {name: ([(score, points)...], weight, rules)}."""
        b = make_bundle(weighted=weighted)
        b["assignments"], b["assignment_groups"] = [], []
        spec = groups or {"G": (scores, weight, rules or {})}
        n = 0
        for gi, (name, (pairs, w, r)) in enumerate(spec.items(), 1):
            b["assignment_groups"].append({"id": gi, "name": name, "position": gi, "group_weight": w, "rules": r})
            for score, points in pairs:
                n += 1
                sub = None if score is None else {"id": 7000 + n, "workflow_state": "graded", "score": score, "files": [], "comments": []}
                if score == "excused":
                    sub = {"id": 7000 + n, "excused": True, "files": [], "comments": []}
                b["assignments"].append({"id": n, "name": f"Task {n}", "points_possible": points, "grading_type": "points", "published": True,
                                         "submission_types": ["online_upload"], "html_url": f"{ORIGIN}/courses/9/assignments/{n}",
                                         "assignment_group_id": gi, "rubric": [], "description_md": "", "submission": sub})
        return easel.Grades(b)

    def test_drop_lowest_matches_canvas(self):
        # The review case: Canvas drops the assessment whose removal gives the best group total.
        g = self.grades([(1, 10), (20, 100), (90, 100)], rules={"drop_lowest": 1})
        self.assertAlmostEqual(g.total(), 91 / 110)
        self.assertEqual(g.dropped(g.groups[0]), {2})
        # Equal point values: the lowest score goes.
        g = self.grades([(5, 10), (9, 10), (7, 10)], rules={"drop_lowest": 1})
        self.assertAlmostEqual(g.total(), 16 / 20)
        # Two drops with unequal values keep the best pair: 90/100 and 50/50.
        g = self.grades([(1, 10), (20, 100), (90, 100), (50, 50)], rules={"drop_lowest": 2})
        self.assertAlmostEqual(g.total(), 140 / 150)
        # Lowest and highest together.
        g = self.grades([(5, 10), (9, 10), (7, 10)], rules={"drop_lowest": 1, "drop_highest": 1})
        self.assertAlmostEqual(g.total(), 7 / 10)
        # A protected assessment is never dropped, so the next lowest goes.
        g = self.grades([(5, 10), (9, 10), (7, 10)], rules={"drop_lowest": 1, "never_drop": [1]})
        self.assertAlmostEqual(g.total(), 14 / 20)
        self.assertEqual(g.dropped(g.groups[0]), {3})
        # More drops than marks: Canvas keeps at least one.
        g = self.grades([(5, 10), (9, 10)], rules={"drop_lowest": 3})
        self.assertAlmostEqual(g.total(), 9 / 10)
        # Unmarked work is not dropped today, and counts at the fill when forecasting.
        g = self.grades([(5, 10), (9, 10), (None, 10)], rules={"drop_lowest": 1})
        self.assertAlmostEqual(g.total(), 9 / 10)
        self.assertAlmostEqual(g.total(fill=0.0), 14 / 20)      # the zero is dropped
        self.assertAlmostEqual(g.total(fill=1.0), 19 / 20)      # the 5 is dropped
        # Excused work is out of the calculation entirely.
        g = self.grades([(5, 10), ("excused", 10), (9, 10)], rules={"drop_lowest": 1})
        self.assertAlmostEqual(g.total(), 9 / 10)

    def test_extra_credit(self):
        # Unweighted: 90/100 plus 5/0 is 95%.
        g = self.grades([(90, 100), (5, 0)])
        self.assertAlmostEqual(g.total(), 0.95)
        # Weighted: the extra credit lifts its group.
        g = self.grades(None, weighted=True, groups={"A": ([(90, 100), (5, 0)], 60, {}), "B": ([(40, 50)], 40, {})})
        self.assertAlmostEqual(g.total(), 0.6 * 0.95 + 0.4 * 0.8)
        # A weighted group with only extra credit has no possible points and is left out.
        g = self.grades(None, weighted=True, groups={"A": ([(5, 0)], 60, {}), "B": ([(40, 50)], 40, {})})
        self.assertAlmostEqual(g.total(), 0.8)
        # Weights that add to less than 100 are scaled up, as Canvas does.
        g = self.grades(None, weighted=True, groups={"A": ([(90, 100)], 30, {}), "B": ([(40, 50)], 20, {})})
        self.assertAlmostEqual(g.total(), (0.3 * 0.9 + 0.2 * 0.8) / 0.5)
        # An unknown rule is reported, and the figures carry a warning.
        g = self.grades([(5, 10)], rules={"drop_lowest": 0, "keep_highest": 2})
        self.assertEqual(g.unsupported, ["G: rule keep_highest"])

    def test_band(self):
        s = easel.scheme_of(make_bundle())
        self.assertEqual(easel.band_of(s, 0.8), "6")
        self.assertEqual(easel.band_of(s, 0.85), "7")


class Notes(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-test-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def unit_dir(self):
        return next(self.root.glob("ABC101*"))

    def test_first_run_links_and_layout(self):
        u = run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)
        self.assertEqual(leftovers, [])
        for rel in ["INDEX.md", "2 Assessments/Grades.md", "1 Course Info/Inbox.md", "1 Course Info/00 Course Info.md",
                    "3 Weeks/Week 01 - Basics.md", "3 Weeks/Week 02 - More.md"]:
            self.assertTrue((T / rel).exists(), rel)
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        text = a1.read_text(encoding="utf-8")
        self.assertIn("**✓ High Distinction**", text)  # level found by rating id
        self.assertIn("**✓ Good**", text)              # level found by points range: 5 sits in "7 to >3"
        self.assertIn("Expand section 2.", text)
        self.assertIn("Your submission", text)
        self.assertTrue((T / "Files" / a1.stem / "Your submission" / "my report.pdf").exists())
        self.assertTrue((T / "Files" / a1.stem / "Feedback" / "feedback.docx").exists())
        week2 = (T / "3 Weeks" / "Week 02 - More.md").read_text(encoding="utf-8")
        self.assertIn("## My notes (Canvas)", week2)
        self.assertEqual(week2.count("\n## My notes\n"), 1)
        grades = (T / "2 Assessments" / "Grades.md").read_text(encoding="utf-8")
        self.assertIn("What you need", grades)
        self.assertIn("hides the unit total", grades)
        self.assertFalse((T / "Files" / "Week 01" / "diagram.png").exists())   # images stay on Canvas
        self.assertTrue(u.done)

    def test_second_run_changes_nothing(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        before = {p: p.read_bytes() for p in T.rglob("*.md")}
        u = run_unit(make_bundle(), self.root)
        self.assertEqual(u.result["written"], [])
        self.assertEqual(u.result["new"], [])
        for p, data in before.items():
            if p.name != "INDEX.md":
                self.assertEqual(p.read_bytes(), data, p.name)

    def test_my_notes_and_properties_survive(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        w = T / "3 Weeks" / "Week 01 - Basics.md"
        text = w.read_text(encoding="utf-8").replace("updated:", "tags: [exam]\nupdated:", 1) + "\nMy summary line.\n"
        w.write_text(text, encoding="utf-8")
        b = make_bundle()
        b["modules"][0]["items"][0]["body_md"] = "Hello again, updated on Canvas."
        b["modules"][0]["items"][0]["updated_at"] = "2026-10-01T00:00:00Z"
        run_unit(b, self.root)
        out = w.read_text(encoding="utf-8")
        self.assertIn("Hello again, updated on Canvas.", out)
        self.assertIn("My summary line.", out)
        self.assertIn("tags: [exam]", out)

    def test_edited_note_is_kept_and_not_mentioned(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        w = T / "1 Course Info" / "02 Assessment information.md"
        if not w.exists():
            w = next((T / "2 Assessments").glob("*Assessment information.md"))
        edited = w.read_text(encoding="utf-8").replace("Weights are on the Grades tab.", "Gen AI is allowed in Assignment 2 (email from the coordinator). [plan](gone.pdf)")
        w.write_text(edited, encoding="utf-8")
        (T / "2 Assessments" / "My plan.md").write_text("See [the brief](old/brief.pdf).", encoding="utf-8")
        week = next((T / "3 Weeks").glob("*.md"))
        week.write_bytes((week.read_text(encoding="utf-8") + "\n[my summary](lost.md)\n").replace("\n", "\r\n").encode("utf-8"))       # as an editor on Windows saves it
        b = make_bundle()
        b["modules"][2]["items"][0]["body_md"] = "Weights changed on Canvas."
        u = run_unit(b, self.root)
        self.assertEqual(w.read_text(encoding="utf-8"), edited)
        self.assertIn(w.name, u.result["edited"])

        class Srv:
            units = {u.code: u}
            viewer_expected = []

            class run:
                @staticmethod
                def status():
                    return {}
        said = easel.summary_text(Srv, 10).lower()
        self.assertNotIn("edit", said)
        self.assertEqual(u.checks["links_bad"], 3, u.report)
        self.assertNotIn("broken", said, "the student owns the notes that hold these links")
        linked = next(p for p in (T / "Files").rglob("*") if p.is_file() and easel.urllib.parse.quote(p.name) in "".join(n.read_text(encoding="utf-8") for n in (T / "3 Weeks").glob("*.md")))
        linked.rename(linked.with_name("moved"))
        easel.full_report(u, {})
        self.assertIn("broken link(s)", easel.summary_text(Srv, 10), "a note of easel's own lost its file")
        linked.with_name("moved").rename(linked)
        u2 = run_unit(b, self.root, reset_edited=True)
        self.assertIn("Weights changed on Canvas.", w.read_text(encoding="utf-8"))
        self.assertTrue(list((T / ".easel" / "backups").rglob(w.name)))
        self.assertIn(w.name, u2.result["reset"])

    def test_transcripts_written_and_linked(self):
        b = make_bundle()
        page = b["modules"][0]["items"][0]
        page["body_md"] = ("Watch this.\n\n[Lecture 1.mp4](%s/media_attachments_iframe/77?embedded=true&type=video)\n\nTRANSCRIPT:att:77\n\n"
                           "- In a list:\n  [Silent clip.mp4](%s/media_attachments_iframe/78?embedded=true&type=video)\n  TRANSCRIPT:att:78\n"
                           "- Also listed:\n  [Lecture 1.mp4](%s/media_attachments_iframe/77?embedded=true&type=video)\n  TRANSCRIPT:att:77\n\nThe end.") % (ORIGIN, ORIGIN, ORIGIN)
        b["student_locale"] = "en-AU"
        b["media"] = {"att:77": {"kind": "attachment", "id": "77", "title": "Lecture 1.mp4", "status": 200,
                                 "tracks": [{"id": 1, "kind": "subtitles", "locale": "en-GB", "content": VTT}]},
                      "att:78": {"kind": "attachment", "id": "78", "title": "Silent clip.mp4", "status": 200, "tracks": []}}
        u = run_unit(b, self.root)
        T = self.unit_dir()
        tr = T / "Files" / "Week 01" / "Transcripts" / "Lecture 1.md"
        self.assertTrue(tr.exists())
        text = tr.read_text(encoding="utf-8")
        self.assertIn("easel: transcript", text)
        self.assertIn("**[0:00:01]** Welcome to week one.", text)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn("\n\nTranscript: [Lecture 1](../Files/Week%2001/Transcripts/Lecture%201.md)", week)
        self.assertIn("\n  Transcript: [Lecture 1](../Files/Week%2001/Transcripts/Lecture%201.md)", week)   # indented inside a list item
        self.assertNotIn("TRANSCRIPT:", week)
        self.assertFalse((T / "Files" / "Week 01" / "Transcripts" / "Silent clip.md").exists())
        self.assertIn("no transcript on Canvas: Silent clip", u.report)
        self.assertIn("1 transcript saved", u.summary)
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual((bad, leftovers), (0, []), broken)
        self.assertNotIn("Files/Week 01/Transcripts/Lecture 1.md", orphans)
        # a second run changes nothing
        u2 = run_unit(b, self.root)
        self.assertEqual(u2.result["transcripts"]["unchanged"], 1)
        self.assertEqual(u2.result["written"], [])
        # the student's edit survives
        tr.write_text(text + "\nMy own line.\n", encoding="utf-8")
        u3 = run_unit(b, self.root)
        self.assertEqual(u3.result["transcripts"]["edited"], ["Lecture 1.md"])
        self.assertIn("My own line.", tr.read_text(encoding="utf-8"))

    def test_coverage_ledger(self):
        b = make_bundle()
        page = b["modules"][0]["items"][0]
        url = f"{ORIGIN}/courses/9/pages/welcome"
        page["body_md"] = ("Hello. Slides: [slides](FILE:502). Figure: [image: a diagram]\n\n"
                           "[Lecture 1.mp4](%s/media_attachments_iframe/77?type=video)\n\nTRANSCRIPT:att:77\n\n"
                           "[Silent clip.mp4](%s/media_attachments_iframe/78?type=video)\n\nTRANSCRIPT:att:78\n\n"
                           "[Lecture recording](https://echo360.net.au/lesson/1)\n\n[Quiz tool](%s/courses/9/external_tools/retrieve?url=https%%3A%%2F%%2Fh5p.com%%2Fx)\n\n"
                           "Read [the docs](https://www.python.org/doc/).") % (ORIGIN, ORIGIN, ORIGIN)
        b["refs"] = {url: [
            {"kind": "file", "id": "502", "title": "slides"},
            {"kind": "image", "id": "503", "title": "a diagram", "image": "alt text", "host": ""},
            {"kind": "image", "id": f"{ORIGIN}/files/900/preview", "title": "", "image": "no alt text", "host": ""},
            {"kind": "image", "id": f"{ORIGIN}/files/901/preview", "title": "logo", "image": "decorative", "host": ""},
            {"kind": "image", "id": f"{ORIGIN}/equation_images/x", "title": "x^2", "image": "equation"},
            {"kind": "media", "id": "att:77", "title": "Lecture 1.mp4"},
            {"kind": "media", "id": "att:78", "title": "Silent clip.mp4"},
            {"kind": "external", "id": "https://echo360.net.au/lesson/1", "title": "Lecture recording"},
            {"kind": "lti", "id": f"{ORIGIN}/courses/9/external_tools/retrieve?url=https%3A%2F%2Fh5p.com%2Fx", "title": "Quiz tool"},
            {"kind": "external", "id": "https://www.python.org/doc/", "title": "the docs"},
        ]}
        b["student_locale"] = "en-AU"
        b["media"] = {"att:77": {"kind": "attachment", "id": "77", "title": "Lecture 1.mp4", "status": 200,
                                 "tracks": [{"id": 1, "kind": "subtitles", "locale": "en-GB", "content": VTT}]},
                      "att:78": {"kind": "attachment", "id": "78", "title": "Silent clip.mp4", "status": 200, "tracks": []}}
        b["inbox_skipped"] = [{"id": 12, "subject": "Group chat", "reason": "no message from teaching staff"}]
        b["api_status"] = {"files": 403}
        b["modules"][1]["items"].append({"id": 22, "type": "ExternalUrl", "title": "Padlet board", "external_url": "https://padlet.com/x/y"})
        u = run_unit(b, self.root)
        T = self.unit_dir()
        data = json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))
        rows = data["rows"]
        # copied: Welcome page, the equation image, the Assignment 1 card, the My notes page, the Overview page, 3 assessment notes,
        # 1 announcement, 1 Inbox thread. Then 1 transcript, 1 video without one, 3 links on the page plus the Padlet item,
        # 3 images and diagram.png and 1 Inbox thread skipped, 4 files saved, and the refused file list.
        expect = {"copied": 1 + 1 + 1 + 1 + 1 + 3 + 1 + 1, "transcript": 1, "unsupported": 1, "link": 3 + 1, "skipped": 3 + 1 + 1, "file": 4, "refused": 1}
        self.assertEqual(data["totals"]["outcome"], expect, json.dumps(rows, indent=1))
        self.assertEqual(len(rows), sum(expect.values()))
        self.assertEqual(data["totals"]["service"], {"Echo360": 1, "H5P": 1, "python.org": 1, "Padlet": 1})
        by = {(r["kind"], r["title"]): r for r in rows}
        self.assertEqual(by[("image", "x^2")]["outcome"], "copied")
        self.assertIn("decorative", by[("image", "logo")]["detail"])
        self.assertEqual(by[("image", "a diagram")]["found_in"], "Week 01 - Basics")
        self.assertEqual(by[("media", "Silent clip")]["detail"], "no transcript on Canvas")
        self.assertEqual(by[("conversation", "Group chat")]["outcome"], "skipped")
        self.assertEqual(by[("file", "file list")]["detail"], "HTTP 403")
        self.assertEqual(by[("file", "diagram.png")]["outcome"], "skipped")
        self.assertEqual(u.coverage_line, "ABC101: 10 items copied, 1 transcript, 4 files, 4 links (Echo360 1, H5P 1, Padlet 1), 1 refused, 1 unsupported, 4 images and 1 Inbox thread skipped")
        md = (T / ".easel" / "coverage.md").read_text(encoding="utf-8")
        self.assertTrue(md.startswith("# Coverage: ABC101\n\n" + u.coverage_line + "."))
        self.assertIn("### Week 01 - Basics", md)
        self.assertIn("coverage: 10 items copied", u.report)

        class Srv:
            units = {u.code: u}
            viewer_expected = []

            class run:
                @staticmethod
                def status():
                    return {}
        self.assertIn("\n  " + u.coverage_line, easel.summary_text(Srv, 10))
        # the second run writes the same ledger
        run_unit(b, self.root)
        self.assertEqual(json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"], rows)
        self.assertEqual((T / ".easel" / "coverage.md").read_text(encoding="utf-8"), md)

    def test_q15_content(self):
        """Tool names, class statistics, dates, quiz attempts, a graded discussion outside modules, the staff fallback."""
        b = make_bundle()
        tool = f"{ORIGIN}/courses/9/external_tools/retrieve?display=in_rce&resource_link_lookup_uuid=abc"
        page = b["modules"][0]["items"][0]
        page["body_md"] = f"Watch [Embedded iframe]({tool}) and [Lecture 3](https://echo360.net.au/lesson/9) and [the docs](https://www.python.org/)."
        b["tools"] = {tool: {"status": 200, "host": "mediahub.canvas.qut.edu.au"}}
        b["refs"] = {f"{ORIGIN}/courses/9/pages/welcome": [{"kind": "lti", "id": tool, "title": "Embedded iframe"},
                                                             {"kind": "external", "id": "https://echo360.net.au/lesson/9", "title": "Lecture 3"},
                                                             {"kind": "external", "id": "https://www.python.org/", "title": "the docs"}]}
        b["assignments"][0]["score_statistics"] = {"min": 8, "max": 20, "mean": 14.5, "median": 15}
        b["assignments"][1]["is_quiz_lti"] = True
        disc = {"id": 77, "title": "Week 3 debate", "html_url": f"{ORIGIN}/courses/9/discussion_topics/77", "posted_at": "2026-08-01T00:00:00Z",
                "author": "Dr Tutor", "assignment_id": 104, "body_md": "Argue a side.", "attachments": [], "replies": {"status": 200, "entries": [
                    {"depth": 0, "author": "Ann", "created_at": "2026-08-02T00:00:00Z", "message_md": "I say yes."}]}}
        b["extra_discussions"] = [disc]
        b["assignments"].append({"id": 104, "name": "Debate post", "due_at": "2026-08-10T13:59:00Z", "points_possible": 10, "grading_type": "points",
                                 "published": True, "submission_types": ["discussion_topic"], "html_url": f"{ORIGIN}/courses/9/assignments/104",
                                 "assignment_group_id": 1, "rubric": [], "description_md": "Post once.", "discussion_id": 77, "submission": None})
        b["modules"][1]["items"].append({"id": 23, "type": "Quiz", "title": "Week 2 quiz", "content_id": 500, "html_url": f"{ORIGIN}/courses/9/quizzes/500",
            "quiz": {"question_count": 2, "points_possible": 2, "allowed_attempts": -1, "time_limit": None, "assignment_id": None, "quiz_type": "practice_quiz"},
            "body_md": "Try it.", "attempts": {"status": 200, "attempts": [{"id": 1, "attempt": 1, "score": 1, "kept_score": 1, "points_possible": 2,
            "finished_at": "2026-08-05T00:00:00Z", "questions_status": 200, "questions": [
                {"name": "Q1", "type": "true_false_question", "text_md": "<span>Bits are binary.</span>", "points": 1, "answers": ["True", "False"], "correct": True},
                {"name": "Q2", "type": "multiple_choice_question", "text_md": "A byte has", "points": 1, "answers": ["4 bits", "8 bits"], "correct": False}]}]}})
        b["events"] = [{"id": 5, "title": "Guest lecture", "start_at": "2026-09-10T04:00:00Z", "end_at": None, "all_day": False, "location": "Room 101",
                        "description_md": "Bring questions.", "html_url": f"{ORIGIN}/calendar?event_id=5"}]
        b["staff"] = []
        b["api_status"] = {"staff": 403}
        u = run_unit(b, self.root)
        T = self.unit_dir()
        week1 = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn(f"[MediaHub]({tool})", week1)                       # a generic label becomes the tool's name
        self.assertIn("[Lecture 3 (Echo360)](https://echo360.net.au/lesson/9)", week1)
        self.assertIn("[the docs](https://www.python.org/)", week1)        # an ordinary website keeps its label
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md")).read_text(encoding="utf-8")
        self.assertIn("> - Class average 14.5, from 8 to 20\n", a1)
        a2 = next((T / "2 Assessments").glob("Assignment 2*.md")).read_text(encoding="utf-8")
        self.assertIn("New Quiz: Canvas does not let students read the questions", a2)
        debate = next((T / "2 Assessments").glob("Debate post*.md")).read_text(encoding="utf-8")
        self.assertIn("[Read the thread and replies](../1%20Course%20Info/Discussions%20not%20in%20any%20module.md)", debate)
        other = (T / "1 Course Info" / "Discussions not in any module.md").read_text(encoding="utf-8")
        self.assertIn("I say yes.", other)
        self.assertIn("[Assessment note](../2%20Assessments/Debate%20post", other)
        week2 = (T / "3 Weeks" / "Week 02 - More.md").read_text(encoding="utf-8")
        self.assertIn("### Your attempts", week2)
        self.assertIn("**Attempt 1** · 1 / 2", week2)
        self.assertIn("1. Bits are binary. ✓", week2)
        self.assertIn("2. A byte has ✗", week2)
        self.assertIn("Options: 4 bits; 8 bits", week2)
        info = (T / "1 Course Info" / "00 Course Info.md").read_text(encoding="utf-8")
        self.assertIn("## Dates", info)
        self.assertIn("[Guest lecture](", info)
        self.assertIn("Room 101", info)
        self.assertIn("Canvas refused the staff list (HTTP 403)", info)
        rows = json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]
        by = {(r["kind"], r["title"]): r for r in rows}
        self.assertEqual(by[("lti", "Embedded iframe")]["detail"], "MediaHub")
        self.assertEqual(by[("event", "Guest lecture")]["outcome"], "copied")
        self.assertEqual(by[("quiz", "Week 2 quiz")]["detail"], "description, settings and 1 attempt")
        self.assertIn("graded discussion", by[("discussion", "Week 3 debate")]["detail"])
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual((bad, leftovers), (0, []), broken)
        u2 = run_unit(b, self.root)
        self.assertEqual(u2.result["written"], [])

    def test_q20_file_text(self):
        """A deck and a Word file get a text file beside them, linked from the note; a broken deck is reported."""
        b = make_bundle()
        b["files"]["504"] = {"id": "504", "display_name": "Week 1 lecture.pptx", "size": 0, "content_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "updated_at": "2026-07-01T00:00:00Z"}
        b["files"]["505"] = {"id": "505", "display_name": "Brief.docx", "size": 0, "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "updated_at": "2026-07-01T00:00:00Z"}
        b["files"]["506"] = {"id": "506", "display_name": "Broken.pptx", "size": 0, "content_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "updated_at": "2026-07-01T00:00:00Z"}
        b["modules"][0]["items"][0]["body_md"] = "Slides: [deck](FILE:504). Brief: [brief](FILE:505). Old: [old](FILE:506)."
        pptx, docx = make_pptx(), make_docx()
        b["files"]["504"]["size"], b["files"]["505"]["size"], b["files"]["506"]["size"] = len(pptx), len(docx), 3
        u = run_unit(b, self.root, blobs={"504": pptx, "505": docx, "506": b"bad"})
        T = self.unit_dir()
        deck = T / "Files" / "Week 01" / "Slides text" / "Week 1 lecture.md"
        self.assertTrue(deck.exists())
        text = deck.read_text(encoding="utf-8")
        self.assertIn("easel: slides", text)
        self.assertIn("slides: 3", text)
        self.assertIn("## Slide 1: Welcome to IFB102", text)
        self.assertIn("Bits and bytes", text)
        self.assertIn("## Slide 2: Networks", text)
        self.assertIn("**Speaker notes**\n\nRemind them about the quiz.", text)
        self.assertIn("## Slide 3", text)
        self.assertIn("| Layer | Example |", text)
        brief = T / "Files" / "Week 01" / "Document text" / "Brief.md"
        self.assertTrue(brief.exists())
        bt = brief.read_text(encoding="utf-8")
        self.assertIn("## Assessment brief", bt)
        self.assertIn("- Write 500 words.", bt)
        self.assertIn("| Criterion | Marks |", bt)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn("[deck](../Files/Week%2001/Week%201%20lecture.pptx) · [slide text](../Files/Week%2001/Slides%20text/Week%201%20lecture.md)", week)
        self.assertIn("[brief](../Files/Week%2001/Brief.docx) · [text](../Files/Week%2001/Document%20text/Brief.md)", week)
        self.assertIn("[old](../Files/Week%2001/Broken.pptx).", week)
        self.assertIn("unreadable: Broken.pptx (BadZipFile", u.report)
        self.assertIn("2 decks or documents as text", u.summary)
        rows = json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]
        by = {(r["kind"], r["title"]): r for r in rows}
        self.assertTrue(by[("file", "Week 1 lecture.pptx")]["detail"].startswith("saved; slide text saved, "))
        self.assertTrue(by[("file", "Broken.pptx")]["detail"].startswith("saved; text unreadable: BadZipFile"))
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual((bad, leftovers), (0, []), broken)
        self.assertNotIn("Files/Week 01/Slides text/Week 1 lecture.md", orphans)
        u2 = run_unit(b, self.root, blobs={"504": pptx, "505": docx, "506": b"bad"})
        self.assertEqual(u2.result["texts"]["unchanged"], 2)
        self.assertEqual(u2.result["written"], [])
        deck.write_text(text + "\nMy own line.\n", encoding="utf-8")
        u3 = run_unit(b, self.root, blobs={"504": pptx, "505": docx, "506": b"bad"})
        self.assertEqual(u3.result["texts"]["edited"], ["Week 1 lecture.md"])

    def test_slide_table_is_markdown_table(self):
        """A slide table becomes one Markdown table with a header row. A slide that holds only a table gets no title."""
        deck = self.root / "deck.pptx"
        deck.write_bytes(make_pptx())
        text, n_slides, n_words = easel.pptx_text(deck)
        self.assertEqual(text[text.index("## Slide 3"):], "## Slide 3\n\n| Layer | Example |\n| --- | --- |\n| Link | Ethernet |\n")
        self.assertEqual((n_slides, n_words), (3, 25))

    def test_long_first_line_keeps_every_word(self):
        """A first line over 80 characters gets a heading cut after a whole word, and the full line stays under it."""
        line80 = "Select Add comment to ask a question about your mark before the end of the week."
        line100 = "Select Add comment. Comments can only be added after you have submitted your assignment to the unit."
        line130 = "Select Add comment. Comments can only be added after you have submitted your assignment, and your marker reads each one on Canvas."
        self.assertEqual([len(x) for x in (line80, line100, line130)], [80, 100, 130])
        sp = lambda t: f'<p:sp xmlns:p="{P_}" xmlns:a="{A}"><p:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:txBody></p:sp>'
        slide = lambda t: f'<p:sld xmlns:p="{P_}" xmlns:a="{A}"><p:cSld><p:spTree>{sp(t)}</p:spTree></p:cSld></p:sld>'
        ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{i}"/>' for i in (1, 2, 3))
        rels = "".join(f'<Relationship Id="rId{i}" Target="slides/slide{i}.xml"/>' for i in (1, 2, 3))
        deck = self.root / "long.pptx"
        deck.write_bytes(_zip({
            "ppt/presentation.xml": f'<p:presentation xmlns:p="{P_}" xmlns:r="{R}"><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>',
            "ppt/_rels/presentation.xml.rels": f'<Relationships xmlns="{REL}">{rels}</Relationships>',
            **{f"ppt/slides/slide{i}.xml": slide(t) for i, t in enumerate((line80, line100, line130), 1)}}))
        text, n_slides, n_words = easel.pptx_text(deck)
        cut = "Select Add comment. Comments can only be added after you have submitted your…"
        self.assertEqual(text, f"## Slide 1: {line80}\n\n## Slide 2: {cut}\n\n{line100}\n\n## Slide 3: {cut}\n\n{line130}\n")
        self.assertEqual((n_slides, n_words), (3, sum(easel.words(x) for x in (line80, line100, line130))))

    def test_annotated_feedback(self):
        fb = {"results": [{"key": "7001-601", "status": "ok", "pdf": base64.b64encode(PDF).decode(),
                           "annotations": [{"id": "a1", "type": "text", "page": 0, "author": "Dr Tutor", "role": "teacher", "contents": "Cite this."},
                                           {"id": "a2", "type": "commentReply", "page": 0, "author": "Dr Tutor", "contents": "And this.", "inreplyto": "a1"}]}]}
        run_unit(make_bundle(), self.root, feedback=fb)
        T = self.unit_dir()
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        text = a1.read_text(encoding="utf-8")
        self.assertIn('Page 1 · comment by Dr Tutor: "Cite this." / "And this."', text)
        pdfs = list((T / "Files").rglob("*(annotated).pdf"))
        self.assertEqual(len(pdfs), 1)
        self.assertEqual(pdfs[0].read_bytes(), PDF)
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)

    def test_v3_folder_migrates_with_backup(self):
        T = self.root / "ABC101 Test Unit"
        for d in ("1 Course Info", "2 Assessments", "3 Weeks", "Files/Week 01"):
            (T / d).mkdir(parents=True)
        v3_week = "---\nsource_folder: Week 1: Basics\npages: 1\nscraped: 2026-10-01\n---\n\n# Week 01 - Basics\n\nold text\n"
        (T / "3 Weeks" / "Week 01 - Basics.md").write_text(v3_week, encoding="utf-8")
        old_asg = "---\nsource_folder: Assignments\npages: 1\nscraped: 2026-10-01\n---\n\n# Assignments\n\nold\n"
        (T / "2 Assessments" / "Assignments.md").write_text(old_asg, encoding="utf-8")
        (T / "Files" / "Week 01" / "Week 1 slides (final).pdf").write_bytes(b"y" * 12)
        (T / "my own note.md").write_text("mine", encoding="utf-8")
        sha = lambda s: easel.raw_sha(s)  # noqa: E731
        (T / ".canvas-manifest.json").write_text(json.dumps({
            "version": 3, "canvas": ORIGIN, "course_id": 9, "scraped": "2026-10-01",
            "notes": [{"key": "Week 01", "path": "3 Weeks/Week 01 - Basics.md", "module_ids": [1], "sha": sha(v3_week)},
                      {"key": "assignments", "path": "2 Assessments/Assignments.md", "module_ids": [], "sha": sha(old_asg)}],
            "files": [{"id": "502", "name": "Week 1 slides (final).pdf", "path": "Files/Week 01/Week 1 slides (final).pdf", "size": 12}],
            "assignments": [{"id": 101, "name": "A1", "graded": False}], "announcements": []}), encoding="utf-8")
        u = run_unit(make_bundle(), self.root)
        self.assertTrue(list((T / ".easel" / "backups").glob("v3-notes-*.zip")))
        self.assertFalse((T / "2 Assessments" / "Assignments.md").exists())
        self.assertFalse((T / ".canvas-manifest.json").exists())
        self.assertTrue((T / ".easel" / "manifest.json").exists())
        self.assertIn("Hello.", (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8"))
        self.assertEqual((T / "my own note.md").read_text(encoding="utf-8"), "mine")
        self.assertTrue(any("marks released" in x for x in u.summary.split("\n")))


class Layout(unittest.TestCase):
    """Q43: how the notes look. Every Canvas word stays, in order."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q43-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_tidy(self):
        t = easel.tidy
        self.assertEqual(t("---\n\n#### Overview\n\n---\n\nText.\n\n###### Deep\n\n#\n\n-\n"), "### Overview\n\nText.\n\n#### Deep")
        self.assertEqual(t("Text\n---\nMore"), "Text\n\nMore")
        code = "```\n# not a heading\n---\n<b>**x **\n|  |\n```"
        self.assertEqual(t(code), code)
        self.assertEqual(t("1. Step\n\n   ```\n   ---\n   ```"), "1. Step\n\n   ```\n   ---\n   ```")
        self.assertEqual(t(""), "")
        self.assertEqual(t(None), "")

    def test_tidy_tables(self):
        t = easel.tidy
        self.assertEqual(t("A\n\n|  |  |\n| --- | --- |\n|  | <br> |\n\nB"), "A\n\nB")
        self.assertEqual(t("|  |  |\n| --- | --- |\n| Mon | 9 |\n|  |  |\n| Tue |  |"), "| Mon | 9 |\n| --- | --- |\n| Tue |  |")
        self.assertEqual(t("|  | Rules:<br>- one<br>- a \\| b |\n| --- | --- |\n|  | End |"), "Rules:\n\n- one\n- a | b\n\nEnd")
        full = "| A | B |\n| --- | --- |\n| 1 | x \\| y |"
        self.assertEqual(t(full), full)
        self.assertEqual(t("- item\n\n  | A | B |\n  | --- | --- |\n  | 1 | 2 |"), "- item\n\n  | A | B |\n  | --- | --- |\n  | 1 | 2 |")

    def test_tidy_bold_and_tags(self):
        t = easel.tidy
        self.assertEqual(t("Press **Save ** now"), "Press **Save** now")
        self.assertEqual(t("**one****two** and **a** **b**"), "**onetwo** and **a b**")
        for same in ("**a** b **c**", "x ** y", "***both*** **a **", "`**kwargs` **a **"):
            self.assertEqual(t(same), same)
        # Markdown reads a bare <word> as an HTML tag and hides it.
        self.assertEqual(t("Replace <StudentNumber> in `<file>`, see <https://a.b/c>.<br>1 < 2"),
                         "Replace \\<StudentNumber> in `<file>`, see <https://a.b/c>.<br>1 < 2")

    def test_note_layout(self):
        run_unit(make_bundle(), self.root)
        T = next(self.root.glob("ABC101*"))
        for f in list(T.glob("[123] */*.md")) + [T / "INDEX.md"]:
            text = f.read_text(encoding="utf-8")
            fm, body = easel.split_frontmatter(text)
            self.assertLessEqual({k for k, _ in easel.fm_blocks(fm)}, {"easel", "due", "status", "score", "updated"}, f.name)
            self.assertNotIn("\n---\n", body, f.name)
            self.assertNotIn("View on Canvas", body, f.name)
            if f.name != "INDEX.md":
                self.assertFalse(body.lstrip().startswith("# "), f.name)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn("\n## On Canvas\n\n- [Welcome](https://canvas.example.edu/courses/9/pages/welcome)\n", week)
        self.assertNotIn("In this week", week)
        self.assertIn("does not read grading periods", (T / ".easel" / "report.txt").read_text(encoding="utf-8"))

    def test_long_canvas_name_stays(self):
        b = make_bundle()
        b["assignments"][0]["name"] = "Assignment 1: " + "A very long name for one report " * 4
        run_unit(b, self.root)
        note = next(next(self.root.glob("ABC101*")).glob("2 Assessments/Assignment 1*.md"))
        self.assertIn("**" + b["assignments"][0]["name"].strip() + "**", note.read_text(encoding="utf-8"))

    def test_old_layout_updates_around_an_edit(self):
        """A note in the 5.1.0 layout takes the new layout. A section the student changed stays as they left it."""
        run_unit(make_bundle(), self.root)
        T = next(self.root.glob("ABC101*"))
        note = T / "3 Weeks" / "Week 01 - Basics.md"
        link = "*[View on Canvas](https://canvas.example.edu/courses/9/pages/welcome)*"
        old = f"# Week 01 - Basics\n\n> [!abstract] In this week\n> - Welcome\n\n## Welcome\n{link}\n\n---\n\nOld text.\n\n---\n\n## Gone\n\nOld item.\n"
        for mine in (None, "Old text.\n\nMy own line."):
            m = T / ".easel" / "manifest.json"
            man = json.loads(m.read_text(encoding="utf-8"))
            for n in man["notes"]:
                if n["path"].endswith(note.name):
                    n.update({"sha": easel.sha(old), "parts": easel.section_record(old), "edited": False})
            m.write_text(json.dumps(man), encoding="utf-8")
            body = old.replace("Old text.", mine) if mine else old
            note.write_text(f"---\neasel: week\nunit: ABC101\nweek: 1\nupdated: 2026-01-01\nmood: good\n---\n\n{body}\n{easel.MY_NOTES}\n\nKeep me.\n", encoding="utf-8")
            run_unit(make_bundle(), self.root)
            out = note.read_text(encoding="utf-8")
            self.assertIn("Keep me.", out)
            self.assertIn("mood: good", out)
            self.assertNotIn("week: 1", out)
            self.assertNotIn("In this week", out)
            self.assertNotIn("Old item.", out)
            self.assertIn("## On Canvas", out)
            self.assertEqual(f"## Welcome\n{link}\n\n---\n\nOld text.\n\nMy own line." in out, bool(mine))
            self.assertEqual("Old text." in out, bool(mine))


class Protection(unittest.TestCase):
    """Q11: personal text, the index, files and course identity survive updates."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q11-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def unit_dir(self):
        return next(self.root.glob("ABC101*"))

    def test_removed_module_keeps_personal_notes(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        w1, w2 = T / "3 Weeks" / "Week 01 - Basics.md", T / "3 Weeks" / "Week 02 - More.md"
        w1.write_text(w1.read_text(encoding="utf-8") + "\nMy own week 1 thoughts.\n", encoding="utf-8")
        old = time.time() - 10 * 86400
        os.utime(w2, (old, old))            # an old modification time proves nothing either way
        b = make_bundle()
        b["modules"] = [b["modules"][2]]    # both week modules leave Canvas
        u = run_unit(b, self.root)
        self.assertTrue(w1.exists())
        self.assertIn("My own week 1 thoughts.", w1.read_text(encoding="utf-8"))
        self.assertIn(w1.name, u.result["kept_removed"])
        self.assertFalse(w2.exists())       # exactly what easel wrote: removed after a verified backup
        self.assertIn(w2.name, u.result["removed"])
        z = Path(u.result["removed_backup"])
        self.assertTrue(z.exists())
        import zipfile
        with zipfile.ZipFile(z) as zf:
            self.assertIn("3 Weeks/Week 02 - More.md", zf.namelist())
            self.assertIn("A Canvas page called My notes.", zf.read("3 Weeks/Week 02 - More.md").decode("utf-8"))
        self.assertIn("notes left in place", u.report)
        self.assertIn("removed-notes", u.report)
        # a note with a property of the student's own also stays
        run_unit(make_bundle(), self.root)
        w2.write_text(w2.read_text(encoding="utf-8").replace("updated:", "tags: [keep]\nupdated:", 1), encoding="utf-8")
        u = run_unit(b, self.root)
        self.assertTrue(w2.exists())
        self.assertIn(w2.name, u.result["kept_removed"])
        self.assertEqual(u.checks["personal_changed"], 0)

    def test_index_ownership_and_personal_text(self):
        T = self.root / "ABC101 Test Unit"
        T.mkdir()
        (T / "INDEX.md").write_text("# My own index\n\nMine.\n", encoding="utf-8")
        u = run_unit(make_bundle(), self.root)
        self.assertEqual((T / "INDEX.md").read_text(encoding="utf-8"), "# My own index\n\nMine.\n")
        self.assertTrue((T / "easel INDEX.md").exists())
        self.assertTrue(u.result.get("own_index"))
        self.assertIn("easel INDEX.md", u.report)
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)
        self.assertEqual(u.checks["user_changed"], 0)
        # personal text and properties in easel's index survive
        idx = T / "easel INDEX.md"
        text = idx.read_text(encoding="utf-8")
        self.assertIn("## My notes", text)
        idx.write_text(text.replace("updated:", "cssclasses: [wide]\nupdated:", 1) + "\nIndex thoughts.\n", encoding="utf-8")
        b = make_bundle()
        b["assignments"][1]["submission"] = {"id": 7002, "workflow_state": "graded", "score": 30, "files": [], "comments": []}
        u = run_unit(b, self.root)
        out = idx.read_text(encoding="utf-8")
        self.assertIn("Index thoughts.", out)
        self.assertIn("cssclasses: [wide]", out)
        self.assertIn("30 / 40", out)
        self.assertEqual((T / "INDEX.md").read_text(encoding="utf-8"), "# My own index\n\nMine.\n")
        # an index the student edited outside My notes stays theirs
        idx.write_text(out.replace("30 / 40", "30 / 40 (checked)"), encoding="utf-8")
        u = run_unit(b, self.root)
        self.assertIn("30 / 40 (checked)", idx.read_text(encoding="utf-8"))
        self.assertIn("easel INDEX.md", u.result["edited"])

    def test_index_without_record_is_still_ours(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        m["notes"] = [n for n in m["notes"] if n["key"] != "index"]       # a 4.4.0 manifest
        (T / ".easel" / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        b = make_bundle()
        b["assignments"][1]["submission"] = {"id": 7002, "workflow_state": "graded", "score": 30, "files": [], "comments": []}
        u = run_unit(b, self.root)
        self.assertIn("30 / 40", (T / "INDEX.md").read_text(encoding="utf-8"))
        self.assertFalse((T / "easel INDEX.md").exists())

    def test_changed_file_same_size(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        f = T / "Files" / "Week 01" / "Week 1 slides (final).pdf"
        self.assertEqual(f.read_bytes(), b"x" * 10)
        b = make_bundle()
        b["files"]["502"]["updated_at"] = "2026-09-01T00:00:00Z"        # same size, new revision
        u = run_unit(b, self.root, blobs={"502": b"y" * 10})
        self.assertEqual(f.read_bytes(), b"y" * 10)                       # replaced in place
        self.assertIn("file changed on Canvas, replaced", u.report)
        rec = next(x for x in json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["files"] if x["id"] == "502")
        self.assertEqual(rec["sha"], easel.file_sha(f))
        self.assertEqual(rec["updated_at"], "2026-09-01T00:00:00Z")
        # the same revision again: nothing downloads, the student's edit is theirs
        f.write_bytes(b"my notes in the margin")
        u = run_unit(b, self.root)
        self.assertEqual(f.read_bytes(), b"my notes in the margin")
        self.assertEqual(u.plan.fplan["502"]["action"], "reuse")
        # a new revision while the local copy is edited: the new file lands beside it and the note links to it
        b["files"]["502"]["updated_at"] = "2026-10-01T00:00:00Z"
        u = run_unit(b, self.root, blobs={"502": b"z" * 10})
        self.assertEqual(f.read_bytes(), b"my notes in the margin")
        new = T / "Files" / "Week 01" / f"Week 1 slides (final) (Canvas {easel.TODAY}).pdf"
        self.assertEqual(new.read_bytes(), b"z" * 10)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn(f"%28Canvas%20{easel.TODAY}%29.pdf", week)
        self.assertIn("your edited copy is kept", u.report)
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)
        # a failed download of a newer version leaves the old copy linked and the record ready to retry
        b["files"]["502"]["updated_at"] = "2026-10-05T00:00:00Z"
        easel.set_origin(ORIGIN)
        u = easel.Unit("ABC101", easel.find_target(self.root, "ABC101"), self.root)
        need, _ = easel.plan_unit(u, copy.deepcopy(b))
        self.assertIn("502", need)
        u.failed["502"] = "503"
        easel.finalize(u)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn(f"%28Canvas%20{easel.TODAY}%29.pdf", week)
        self.assertIn("did not download; the old copy stays linked", u.report)
        rec = next(x for x in json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["files"] if x["id"] == "502")
        self.assertEqual(rec["updated_at"], "2026-10-01T00:00:00Z")

    def test_opened_own_files_are_not_downloaded_again(self):
        """Q21: Canvas moves updated_at when anyone opens a submission, feedback or Inbox file in its viewer.
        Canvas cannot replace those files, so only a new size counts. Course files keep the 4.5.0 rule."""
        b = make_bundle()
        b["files"]["603"] = {"id": "603", "display_name": "extension form.pdf", "size": 10, "content_type": "application/pdf",
                             "updated_at": "2026-09-02T00:00:00Z", "role": "inbox"}
        b["inbox"][0]["messages"][0]["attachments"] = ["603"]
        u = run_unit(b, self.root)
        self.assertEqual({fid: u.plan.fplan[fid]["action"] for fid in ("601", "602", "603")},
                         {"601": "download", "602": "download", "603": "download"})
        T = self.unit_dir()
        # the feedback step opened all three; a course file got a real new revision on the same morning
        for fid in ("601", "602", "603", "502"):
            b["files"][fid]["updated_at"] = "2026-10-19T08:39:02Z"
        u = run_unit(b, self.root, blobs={"502": b"y" * 10})
        self.assertEqual(u.plan.need(), ["502"])
        self.assertEqual({fid: u.plan.fplan[fid]["action"] for fid in ("601", "602", "603")},
                         {"601": "reuse", "602": "reuse", "603": "reuse"})
        changed = [line for line in u.report.splitlines() if "file changed on Canvas" in line]
        self.assertEqual(len(changed), 1, changed)
        self.assertIn("Week 1 slides (final).pdf", changed[0])
        self.assertEqual((T / "Files" / "Week 01" / "Week 1 slides (final).pdf").read_bytes(), b"y" * 10)
        # the next run, with nothing changed, downloads nothing
        u = run_unit(b, self.root)
        self.assertEqual(u.plan.need(), [])
        # a different size is still a new file, whatever its kind
        b["files"]["601"]["size"] = len(PDF) + 1
        u = run_unit(b, self.root, blobs={"601": PDF + b"\n"})
        self.assertEqual(u.plan.need(), ["601"])
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)

    def test_course_identity_needs_origin_and_id(self):
        run_unit(make_bundle(), self.root)
        T = self.unit_dir()
        other = make_bundle()
        other["origin"] = "https://canvas.other.edu"
        easel.set_origin("https://canvas.other.edu")
        u = easel.Unit("ABC101", T, self.root)
        self.assertEqual(easel.origin_mismatch(u), "canvas.example.edu")
        with self.assertRaises(RuntimeError):
            easel.plan_unit(u, copy.deepcopy(other))
        self.assertNotEqual(easel.bundle_path("ABC101"), easel.STATE / "bundles" / "ABC101.json")
        easel.set_origin(ORIGIN)
        u = easel.Unit("ABC101", T, self.root)
        with self.assertRaises(RuntimeError):
            easel.plan_unit(u, copy.deepcopy(other))      # data from another site, same numeric course id
        # a sibling folder for the other site is found by its own manifest
        T2 = self.root / "other" / "ABC101 Other Site"
        (T2 / ".easel").mkdir(parents=True)
        (T2 / ".easel" / "manifest.json").write_text(json.dumps({"version": 4, "canvas": "https://canvas.other.edu", "course_id": 9, "notes": [], "files": []}), encoding="utf-8")
        self.assertEqual(easel.find_target(self.root, "ABC101", "canvas.other.edu"), T2)
        self.assertEqual(easel.find_target(self.root, "ABC101", "canvas.example.edu"), T)
        self.assertEqual((T / "INDEX.md").exists(), True)


class FailedReads(unittest.TestCase):
    """Q12: a failed Canvas read keeps the last good data and says so."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q12-"))
        p = easel.bundle_path("ABC101")
        if p.exists():
            p.unlink()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def unit_dir(self):
        return next(self.root.glob("ABC101*"))

    @staticmethod
    def failed_submissions():
        b = make_bundle()
        b["api_status"] = {"submissions": 503}
        for a in b["assignments"]:
            a["submission"] = None
        b["feedback_candidates"] = []
        for fid in ("601", "602"):
            del b["files"][fid]
        return b

    def test_failed_submissions_keep_marks(self):
        run_unit(make_bundle(), self.root, cache=True)
        T = self.unit_dir()
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        u = run_unit(self.failed_submissions(), self.root)
        text = a1.read_text(encoding="utf-8")
        self.assertIn("> [!success] 15 / 20 (75%)\n", text)
        self.assertIn("Expand section 2.", text)
        self.assertIn("**✓ High Distinction**", text)
        self.assertIn("80%", (T / "2 Assessments" / "Grades.md").read_text(encoding="utf-8"))
        self.assertIn("INCOMPLETE", u.summary)
        self.assertIn("your submissions and marks (HTTP 503): kept from", u.summary)
        self.assertIn("INCOMPLETE:", u.report)
        self.assertTrue((T / "Files" / a1.stem / "Your submission" / "my report.pdf").exists())
        rows = json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]
        by = {(r["kind"], r["title"]): r for r in rows}
        self.assertEqual(by[("submission", "your submissions")]["outcome"], "copied")
        self.assertIn("kept from", by[("submission", "your submissions")]["detail"])

        class Srv:
            units = {u.code: u}
            viewer_expected = []

            class run:
                @staticmethod
                def status():
                    return {}
        out = easel.summary_text(Srv, 10)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("the update is incomplete, run easel again later", out)
        ok, bad, broken, leftovers, orphans = easel.check_links(T)
        self.assertEqual(bad, 0, broken)

    def test_failed_submissions_without_earlier_data_freeze_notes(self):
        run_unit(make_bundle(), self.root)          # no cache: as on a new computer
        T = self.unit_dir()
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        before = {p: p.read_bytes() for p in [a1, T / "2 Assessments" / "Grades.md", T / "INDEX.md"]}
        u = run_unit(self.failed_submissions(), self.root)
        for p, data in before.items():
            self.assertEqual(p.read_bytes(), data, p.name)
        self.assertIn(a1.name, u.result["frozen"])
        self.assertIn("Grades.md", u.result["frozen"])
        self.assertIn("INDEX.md", u.result["frozen"])
        self.assertIn("nothing earlier to keep", u.summary)
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(all(n["sha"] for n in m["notes"]))
        # the next good run writes them again
        u = run_unit(make_bundle(), self.root)
        self.assertEqual(u.incomplete, [])
        self.assertEqual(u.result["written"], [])

    @staticmethod
    def with_home_page():
        """QUT's shape: the page list is refused, and the course home page is the one page outside the modules."""
        b = make_bundle()
        b["extra_pages"] = [{"page_url": "homepage", "title": "Homepage", "updated_at": "2026-07-01T00:00:00Z", "front_page": True,
                             "body_md": "Welcome to the unit. See [the template](FILE:501).", "locked": False, "lock_explanation": None}]
        b["api_status"] = {"pages": 404, "front_page": 200}
        return b

    def test_failed_home_page_keeps_its_note(self):
        """Q27 t11: the home page read failed during a live run, and the note of pages outside the modules was removed."""
        run_unit(self.with_home_page(), self.root, cache=True)
        T = self.unit_dir()
        note = T / "1 Course Info" / "Pages not in any module.md"
        before = note.read_bytes()
        self.assertIn("Welcome to the unit.", before.decode("utf-8"))
        b = self.with_home_page()
        b["extra_pages"] = []
        b["api_status"] = {"pages": 0, "front_page": 0}
        u = run_unit(b, self.root)
        self.assertEqual(note.read_bytes(), before)
        self.assertIn("the course home page (the network failed): kept from", u.summary)
        self.assertNotIn("the page list", u.summary)          # Canvas refused the list last time: nothing to keep
        self.assertEqual(u.bundle["api_status"]["pages"], 404)
        self.assertEqual(u.result.get("removed") or [], [])
        # A page outside the modules that failed on its own keeps its last good copy too.
        b = self.with_home_page()
        b["extra_pages"][0] = {"page_url": "homepage", "title": "Homepage", "status": 503, "locked": True}
        u = run_unit(b, self.root)
        self.assertEqual(note.read_bytes(), before)
        self.assertIn("1 item did not load today: kept from", u.summary)

    def test_note_without_earlier_data_is_never_removed(self):
        """A note whose read failed with nothing earlier to keep stays, even when today's plan has no place for it."""
        run_unit(self.with_home_page(), self.root)          # no cache: as on a new computer
        T = self.unit_dir()
        note = T / "1 Course Info" / "Pages not in any module.md"
        before = note.read_bytes()
        b = self.with_home_page()
        b["extra_pages"] = []
        b["api_status"] = {"pages": 0, "front_page": 0}
        u = run_unit(b, self.root)
        self.assertEqual(note.read_bytes(), before)
        self.assertIn(note.name, u.result["frozen"])
        self.assertIn("nothing earlier to keep", u.summary)
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("1 Course Info/Pages not in any module.md", [n["path"] for n in m["notes"]])
        # The next complete run writes it again, and a home page that Canvas no longer has removes it.
        u = run_unit(self.with_home_page(), self.root)
        self.assertEqual(u.incomplete, [])
        self.assertEqual(note.read_bytes(), before)
        b = self.with_home_page()
        b["extra_pages"] = []
        b["api_status"] = {"pages": 404, "front_page": 404}
        u = run_unit(b, self.root)
        self.assertFalse(note.exists())
        self.assertIn(note.name, u.result["removed"])

    def test_failed_page_and_cut_off_list(self):
        run_unit(make_bundle(), self.root, cache=True)
        T = self.unit_dir()
        b = make_bundle()
        page = b["modules"][0]["items"][0]
        page.clear()
        page.update({"id": 11, "type": "Page", "title": "Welcome", "page_url": "welcome", "html_url": f"{ORIGIN}/courses/9/pages/welcome", "status": 503, "locked": True})
        b["announcements"] = []
        b["api_status"] = {"announcements": "incomplete", "pages": 403}
        u = run_unit(b, self.root)
        week = (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8")
        self.assertIn("Hello. Slides:", week)
        self.assertNotIn("HTTP 503", week)
        self.assertIn("Hi all.", (T / "1 Course Info" / "Announcements.md").read_text(encoding="utf-8"))
        self.assertIn("the announcements (the list was cut off): kept from", u.summary)
        self.assertIn("1 item did not load today: kept from", u.summary)
        self.assertNotIn("page list", u.summary)           # 403 is Canvas's answer, not a failure
        rows = json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]
        by = {(r["kind"], r["title"]): r for r in rows}
        self.assertEqual(by[("page", "Welcome")]["outcome"], "copied")
        self.assertIn("kept from", by[("page", "Welcome")]["detail"])
        self.assertEqual(by[("page", "page list")]["outcome"], "refused")
        self.assertEqual(u.result["written"], [])
        # no cache, a failed page: the week note stays as it was
        easel.bundle_path("ABC101").unlink()
        u = run_unit(b, self.root)
        self.assertIn("Hello. Slides:", (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8"))
        self.assertIn("Week 01 - Basics.md", u.result["frozen"])

    def test_feedback_failure_keeps_annotations_and_retries(self):
        fb_ok = {"results": [{"key": "7001-601", "status": "ok", "pdf": base64.b64encode(PDF).decode(),
                              "annotations": [{"id": "a1", "type": "text", "page": 0, "author": "Dr Tutor", "contents": "Cite this."}]}]}
        run_unit(make_bundle(), self.root, feedback=fb_ok)
        T = self.unit_dir()
        a1 = next((T / "2 Assessments").glob("Assignment 1*.md"))
        self.assertIn("Cite this.", a1.read_text(encoding="utf-8"))
        # the mark is 47 days old, so the ordinary timed recheck does not apply
        fb_bad = {"results": [{"key": "7001-601", "status": "annotations HTTP 503"}]}
        easel.set_origin(ORIGIN)
        u = easel.Unit("ABC101", T, self.root)
        need, keys = easel.plan_unit(u, make_bundle())
        self.assertEqual(keys, [])                                   # checked and fine: nothing to do
        # a check that failed a day ago is tried again, whatever the age of the mark
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        m["feedback"]["7001-601"]["attempted_at"] = (easel.NOW - easel.timedelta(hours=25)).isoformat()
        m["feedback"]["7001-601"]["status"] = "merge timed out"
        (T / ".easel" / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        u = easel.Unit("ABC101", T, self.root)
        need, keys = easel.plan_unit(u, make_bundle())
        self.assertEqual(keys, ["7001-601"])
        u = run_unit(make_bundle(), self.root, feedback=fb_bad)
        self.assertIn("Cite this.", a1.read_text(encoding="utf-8"))   # the last good copy stays
        self.assertEqual(len(list((T / "Files").rglob("*(annotated).pdf"))), 1)
        self.assertIn("annotated feedback for Assignment 1: Report [Individual] (annotations HTTP 503): the last good copy is kept", u.summary)
        entry = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["feedback"]["7001-601"]
        self.assertEqual(entry["status"], "annotations HTTP 503")
        self.assertEqual(len(entry["annotations"]), 1)
        # just tried: not again within 20 hours
        u = easel.Unit("ABC101", T, self.root)
        need, keys = easel.plan_unit(u, make_bundle())
        self.assertEqual(keys, [])
        # a good check a day later clears the failure
        m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        m["feedback"]["7001-601"]["attempted_at"] = (easel.NOW - easel.timedelta(hours=25)).isoformat()
        (T / ".easel" / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        u = run_unit(make_bundle(), self.root, feedback=fb_ok)
        entry = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["feedback"]["7001-601"]
        self.assertEqual(entry["status"], "ok")
        self.assertEqual(u.incomplete, [])


class EditedStaysEdited(unittest.TestCase):
    """A note the student edited stays theirs on the first v4 run and on every run after it."""

    def test_v3_edit_survives_repeat_runs(self):
        root = Path(tempfile.mkdtemp(prefix="easel-edit-"))
        try:
            T = root / "ABC101 Test Unit"
            for d in ("1 Course Info", "2 Assessments", "3 Weeks", "Files"):
                (T / d).mkdir(parents=True)
            written = "---\nsource_folder: Week 1: Basics\npages: 1\nscraped: 2026-10-01\n---\n\n# Week 01 - Basics\n\nold text\n"
            edited = written.replace("old text", "old text\n\n> [!warning] Gen AI\n> Gen AI is allowed in Assignment 2.")
            note = T / "3 Weeks" / "Week 01 - Basics.md"
            note.write_text(edited, encoding="utf-8")
            manifest = T / ".canvas-manifest.json"
            manifest.write_text(json.dumps({"version": 3, "canvas": ORIGIN, "course_id": 9, "scraped": "2026-10-01",
                                            "notes": [{"key": "Week 01", "path": "3 Weeks/Week 01 - Basics.md", "module_ids": [1],
                                                       "sha": easel.raw_sha(written)}], "files": [], "assignments": [], "announcements": []}),
                                encoding="utf-8")
            old = time.time() - 86400
            os.utime(note, (old, old))
            for _ in range(3):
                u = run_unit(make_bundle(), root)
                self.assertEqual(note.read_text(encoding="utf-8"), edited)
                self.assertIn(note.name, u.result["edited"])
            entry = next(n for n in json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["notes"] if n["key"] == "Week 01")
            self.assertTrue(entry.get("edited"))
        finally:
            shutil.rmtree(root, ignore_errors=True)


PAGE_BASE = f"{ORIGIN}/courses/9/pages/"


def utc_stamp(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Q36: the full-read times sit a few hours before the test run. A fixed date made a run more than a day later read in full.
FULL_READ_AT = utc_stamp(easel.NOW - timedelta(hours=2))
LATER_FULL_READ_AT = utc_stamp(easel.NOW - timedelta(hours=1))


def as_full_read(b, at=FULL_READ_AT):
    """The bundle the Q23 browser sends from a full read: a time for each page, the texts' links and word counts."""
    b = copy.deepcopy(b)
    welcome = b["modules"][0]["items"][0]
    welcome["body_md"] = ("Hello. Slides: [slides](FILE:502). Board: [Class board](https://padlet.com/abc/board).\n\n"
                          "[Lecture 1.mp4](%s/media_attachments_iframe/77?embedded=true&type=video)\n\nTRANSCRIPT:att:77\n\nThe end." % ORIGIN)
    b["media"] = {"att:77": {"kind": "attachment", "id": "77", "title": "Lecture 1.mp4", "status": 200,
                             "tracks": [{"id": 1, "kind": "subtitles", "locale": "en-GB", "content": VTT}]}}
    b["refs"], b["stamps"], by = {}, {}, {}
    for m in b["modules"]:
        for it in m["items"]:
            if it["type"] == "Page":
                base = PAGE_BASE + it["page_url"]
                b["stamps"]["page:" + it["page_url"]] = {"s": it["updated_at"], "b": [base]}
                by[base] = [len(it["body_md"].split()), 0]
    b["refs"][PAGE_BASE + "welcome"] = [{"kind": "file", "id": "502", "title": "slides"}, {"kind": "external", "id": "https://padlet.com/abc/board", "title": "Class board"},
                                        {"kind": "media", "id": "att:77", "title": "Lecture 1.mp4"}]
    b["coverage"] = {"words": sum(v[0] for v in by.values()), "missing": 0, "pages": [], "by": by}
    b["check"] = {"mode": "full", "reason": "first"}
    b["scraped_at"] = at
    return b


def as_changed_read(full, unchanged):
    """What the browser sends for the same Canvas when the pages in `unchanged` kept their times: no body, no
    links and no word count for them, and the video it did not ask about again."""
    b = copy.deepcopy(full)
    for m in b["modules"]:
        for i, it in enumerate(m["items"]):
            if it.get("page_url") in unchanged:
                m["items"][i] = {k: it[k] for k in ("id", "type", "title", "page_url", "html_url") if k in it}
                m["items"][i]["reused"] = True
                b["refs"].pop(PAGE_BASE + it["page_url"], None)
                b["coverage"]["by"].pop(PAGE_BASE + it["page_url"], None)
    b["media"] = {k: {"reused": True, "title": v["title"]} for k, v in b["media"].items()}
    b["coverage"]["words"] = sum(v[0] for v in b["coverage"]["by"].values())
    b["check"] = {"mode": "changed", "reason": None}
    return b


def run_live(bundle, root, full=False):
    """One unit the way the server runs it: the settings for the browser first, then the plan, then the saved data."""
    easel.set_origin(ORIGIN)
    u = easel.Unit(bundle["unit"], easel.find_target(Path(root), bundle["unit"]), Path(root))
    u.full_asked = full
    cfg = u.cfg()
    need, keys = easel.plan_unit(u, copy.deepcopy(bundle))
    easel.write_text(easel.bundle_path(u.code), u.bundle_json)
    for fid in need:
        p = u.staging / fid
        p.write_bytes(PDF if fid == "601" else b"x" * 10)
        u.received[fid] = p
    easel.finalize(u)
    return u, cfg


def notes_of(root):
    T = next(Path(root).glob("ABC101*"))
    out = {p.relative_to(T).as_posix(): p.read_text(encoding="utf-8") for p in T.rglob("*.md") if ".easel" not in p.parts or p.name == "coverage.md"}
    out["coverage.json"] = (T / ".easel" / "coverage.json").read_text(encoding="utf-8")
    return out


class RepeatRuns(unittest.TestCase):
    """Q23: a repeat run reads only what changed on Canvas. The helper fills in the rest from the last run's data."""

    def setUp(self):
        self.roots = [Path(tempfile.mkdtemp(prefix="easel-q23-")) for _ in range(2)]
        easel.bundle_path("ABC101").unlink(missing_ok=True)
        self.now = easel.NOW

    def tearDown(self):
        easel.NOW = self.now
        easel.bundle_path("ABC101").unlink(missing_ok=True)
        for r in self.roots:
            shutil.rmtree(r, ignore_errors=True)

    def edited(self, a):
        """Canvas a day later: one page edited, one new page in Week 2, a mark for Assignment 2."""
        b = copy.deepcopy(a)
        ov = b["modules"][2]["items"][0]
        ov["body_md"], ov["updated_at"] = "Weights are on the Grades tab. The exam is now 40%.", "2026-10-19T05:00:00Z"
        b["modules"][1]["items"].append({"id": 22, "type": "Page", "title": "Extra reading", "page_url": "extra-reading",
                                         "html_url": PAGE_BASE + "extra-reading", "body_md": "Read chapter 3.", "updated_at": "2026-10-19T05:00:00Z"})
        b["assignments"][1]["submission"] = {"id": 7002, "workflow_state": "graded", "attempt": 1, "submitted_at": "2026-10-10T00:00:00Z",
                                             "graded_at": "2026-10-19T04:00:00Z", "posted_at": "2026-10-19T04:00:00Z", "score": 30, "grade": "30",
                                             "files": [], "comments": []}
        b = as_full_read(b, at=LATER_FULL_READ_AT)
        return b

    def test_unchanged_pages_come_from_the_last_run_with_the_same_notes(self):
        a = as_full_read(make_bundle())
        b = self.edited(a)
        fast = as_changed_read(b, {"welcome", "my-notes"})
        out = []
        for root, second in zip(self.roots, (fast, b)):
            easel.bundle_path("ABC101").unlink(missing_ok=True)
            u1, cfg1 = run_live(a, root)
            self.assertEqual(cfg1.get("full"), "first")
            u2, cfg2 = run_live(second, root)
            out.append((u2, cfg2, notes_of(root)))
        (uf, cfg, fast_notes), (ub, _, full_notes) = out
        # the browser was told what it may skip: the time, the file and the video in each whole page
        self.assertNotIn("full", cfg)
        self.assertEqual(cfg["prev"]["page:welcome"], {"s": "2026-07-01T00:00:00Z", "f": ["502"], "m": [["att:77", "Lecture 1.mp4"]], "t": []})
        self.assertEqual(set(cfg["prev"]), {"page:welcome", "page:my-notes", "page:overview"})
        self.assertEqual(cfg["media_done"], ["att:77"])
        # the same notes as a full read, and only the changed ones written
        self.assertIn("Padlet", fast_notes["coverage.json"])
        self.assertEqual(fast_notes, full_notes)
        self.assertEqual(sorted(uf.result["written"]), sorted(ub.result["written"]))
        self.assertTrue(uf.result["written"])
        self.assertNotIn("Week 01 - Basics.md", uf.result["written"])
        self.assertIn("Week 02 - More.md", uf.result["written"])
        self.assertTrue(any(w.startswith("Assignment 2") for w in uf.result["written"]), uf.result["written"])
        self.assertEqual(uf.bundle["check"]["reused"], {"page": 2, "transcript": 1})
        self.assertEqual(uf.bundle["check"]["full_read_at"], FULL_READ_AT)
        self.assertEqual(uf.bundle["coverage"]["words"], ub.bundle["coverage"]["words"])
        self.assertIn("from the last run, unchanged on Canvas: 2 pages, 1 subtitle track", uf.report)
        # the saved data is whole again, so the next run starts from complete texts
        saved = json.loads(easel.bundle_path("ABC101").read_text(encoding="utf-8"))
        self.assertEqual(saved["modules"][0]["items"][0]["body_md"], b["modules"][0]["items"][0]["body_md"])
        self.assertNotIn("reused", json.dumps(saved["modules"]))
        ok, bad, broken, leftovers, orphans = easel.check_links(next(self.roots[0].glob("ABC101*")))
        self.assertEqual((bad, leftovers), (0, []), broken)

    def test_when_to_read_everything(self):
        a = as_full_read(make_bundle(), at=easel.NOW.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        u, cfg = run_live(a, self.roots[0])
        self.assertEqual(cfg["full"], "first")                      # no earlier times
        u, cfg = run_live(a, self.roots[0], full=True)
        self.assertEqual(cfg["full"], "asked")                      # --full
        u = easel.Unit("ABC101", easel.find_target(self.roots[0], "ABC101"), self.roots[0])
        self.assertIsNone(u.full_reason())
        self.assertIn("page:welcome", u.cfg()["prev"])
        easel.NOW = self.now + timedelta(hours=25)            # the last full read is more than a day old
        u = easel.Unit("ABC101", easel.find_target(self.roots[0], "ABC101"), self.roots[0])
        self.assertEqual(u.full_reason(), "daily")
        easel.NOW = self.now

    def test_texts_that_were_not_whole_are_read_again(self):
        a = as_full_read(make_bundle())
        a["modules"][0]["items"][0]["kept_from"] = "18 Oct 2026"           # kept after a failed read
        a["modules"][1]["items"][0]["locked"] = True                        # locked for the student
        a["stamps"].pop("page:overview")                                    # no time recorded
        run_live(a, self.roots[0])
        u = easel.Unit("ABC101", easel.find_target(self.roots[0], "ABC101"), self.roots[0])
        self.assertEqual(u.cfg()["prev"], {})

    def test_summary_names_the_check(self):
        a = as_full_read(make_bundle())
        u1, _ = run_live(a, self.roots[0])
        easel.bundle_path("ABC101").unlink()
        run_live(a, self.roots[1])
        u2, _ = run_live(as_changed_read(a, {"welcome", "my-notes", "overview"}), self.roots[1])
        self.assertEqual(u2.result["written"], [])

        def summary(*units):
            class Srv:
                pass
            Srv.units = {f"U{i}": x for i, x in enumerate(units)}
            Srv.viewer_expected = []

            class run:
                @staticmethod
                def status():
                    return {}
            Srv.run = run
            return easel.summary_text(Srv, 12)
        first = summary(u2).split("\n")[0]
        self.assertEqual(first, f"easel {easel.VERSION}: 1 of 1 unit updated in 12 s, checked by last-changed times, last full read "
                                f"{easel.fmt_dt(FULL_READ_AT)}.")
        self.assertTrue(summary(u1).split("\n")[0].endswith("updated in 12 s, full read."))
        u2.code = "XYZ202"                                           # two units, one read in full
        mixed = summary(u1, u2).split("\n")
        self.assertTrue(mixed[0].endswith("updated in 12 s."))
        self.assertTrue(mixed[1].endswith("; full read."), mixed[1])
        self.assertIn("; checked by last-changed times, last full read", mixed[3])

    def test_failed_change_check_reads_everything(self):
        a = as_full_read(make_bundle())
        a["check"] = {"mode": "full", "reason": "no change times"}
        a["stamps"] = {}
        u, _ = run_live(a, self.roots[0])
        self.assertIn("check: full read (Canvas gave no change times)", u.report)
        u = easel.Unit("ABC101", easel.find_target(self.roots[0], "ABC101"), self.roots[0])
        self.assertEqual(u.full_reason(), "first")                   # no times to compare with next time either


class Server(unittest.TestCase):
    """The helper's HTTP flow, as the browser script drives it."""

    def test_bundle_files_done(self):
        root = Path(tempfile.mkdtemp(prefix="easel-srv-"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        run_id = "test-" + str(int(time.time()))
        env = dict(os.environ, EASEL_HOME=TMP_HOME, EASEL_NO_UPDATE="1")
        proc = subprocess.Popen([sys.executable, str(SCRIPTS / "easel.py"), "_serve", "ABC101", "--root", str(root), "--port", str(port),
                                 "--canvas", ORIGIN, "--run", run_id], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
                    break
                except Exception:
                    time.sleep(0.1)

            def post(path, data, ctype="application/json"):
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST",
                                             headers={"Origin": ORIGIN, "Content-Type": ctype})
                return urllib.request.urlopen(req, timeout=30).read()
            js = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/scrape.js?run={run_id}", headers={"Origin": ORIGIN})).read().decode()
            self.assertIn('"run": "%s"' % run_id, js)
            plan = json.loads(post(f"/bundle?unit=ABC101&run={run_id}", json.dumps(make_bundle()).encode()))
            self.assertIn("601", plan["need"])
            self.assertEqual(plan["feedback"], ["7001-601"])
            for fid in plan["need"]:
                post(f"/file?unit=ABC101&id={fid}&run={run_id}", PDF if fid == "601" else b"x" * 10, "application/octet-stream")
            post(f"/done?unit=ABC101&run={run_id}", b"{}")
            post(f"/all_done?run={run_id}", json.dumps({"lines": [], "viewer": []}).encode())
            out = subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), "wait", "--run", run_id, "--max", "60"], env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=90).stdout
            self.assertIn("1 of 1 unit updated", out, out)
            self.assertIn("ABC101", out)
            forbidden = urllib.request.Request(f"http://127.0.0.1:{port}/log", data=b"x", method="POST", headers={"Origin": "https://evil.example"})
            with self.assertRaises(Exception):
                urllib.request.urlopen(forbidden, timeout=5)
        finally:
            proc.wait(timeout=30) if proc.poll() is None else None
            shutil.rmtree(root, ignore_errors=True)


class ShortBreaks(unittest.TestCase):
    """A short break in the network fails every request of that moment. The page then sends its message again, and easel
    may have the first one already."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-breaks-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.u = easel.Unit("ABC101", None, self.root)
        easel.set_origin(ORIGIN, [self.u])
        self.S = easel.Server([self.u], 0, easel.Run("breaks-" + os.urandom(3).hex()))

    def ask(self, method, path, body=b"", length=None):
        H = self.S.handler()
        h = H.__new__(H)
        h.path, h.rfile, got = path + ("&" if "?" in path else "?") + "run=" + self.S.run.id, io.BytesIO(body), {}
        h.headers = {"Origin": easel.ORIGIN, "Content-Length": str(len(body) if length is None else length)}
        h.reply = lambda code, body=b"", ctype="text/plain": got.update(status=code, body=body if isinstance(body, str) else body.decode("utf-8"))
        getattr(h, "do_" + method)()
        return got

    def test_the_script_comes_again(self):
        first = self.ask("GET", "/scrape.js")["body"]
        self.assertIn("__EASEL_RUN", first)
        self.assertIn("already running", self.ask("GET", "/scrape.js")["body"])
        self.assertEqual(self.ask("GET", "/scrape.js?again=2")["body"], first)

    def test_a_message_that_comes_twice(self):
        from unittest import mock
        data = json.dumps(make_bundle()).encode()
        first = self.ask("POST", "/bundle?unit=ABC101", data)
        plan, need = self.u.plan, json.loads(first["body"])["need"]
        self.assertEqual((self.ask("POST", "/bundle?unit=ABC101", data), self.u.plan), (first, plan))
        self.assertIn("601", need)
        self.assertEqual(self.ask("POST", "/file?unit=ABC101&id=601", PDF[:9], len(PDF)), {}, "the connection broke in the middle of the file")
        self.assertEqual((self.u.received, [p for p in self.u.staging.iterdir()]), ({}, []), "half a file is no file")
        for fid in need:
            self.assertEqual(self.ask("POST", f"/file?unit=ABC101&id={fid}", PDF if fid == "601" else b"x" * 10)["status"], 200)
        self.assertEqual(self.u.received["601"].read_bytes(), PDF)
        with mock.patch.object(easel, "replace_file", side_effect=easel.replace_file) as held:       # antivirus can hold a new file for a moment
            self.ask("POST", "/file?unit=ABC101&id=601", PDF)
        self.assertEqual(held.call_count, 1)
        with mock.patch.object(easel, "finalize", wraps=easel.finalize) as once:
            for _ in range(2):
                self.assertEqual(self.ask("POST", "/done?unit=ABC101", b"{}")["status"], 200)
        self.assertEqual(once.call_count, 1)
        self.assertTrue(self.u.done, self.u.error)
        self.assertIn("first run", self.u.summary)


def serve_once(home, root, bundle, blobs=None):
    """One unit through the helper's HTTP flow, as the browser script drives it. Returns the browser settings, the
    summary that wait prints, and the helper's reply code to each file."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run_id = "srv-" + os.urandom(3).hex()
    env = dict(os.environ, EASEL_HOME=str(home), EASEL_NO_UPDATE="1")
    proc = subprocess.Popen([sys.executable, str(SCRIPTS / "easel.py"), "_serve", "ABC101", "--root", str(root), "--port", str(port),
                             "--canvas", ORIGIN, "--run", run_id], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        def post(path, data, ctype="application/json"):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST", headers={"Origin": ORIGIN, "Content-Type": ctype})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        js = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/scrape.js?run={run_id}", headers={"Origin": ORIGIN})).read().decode()
        cfg = json.loads(js.split("const CFG = ", 1)[1].split(";\n", 1)[0])["units"][0]
        plan = json.loads(post(f"/bundle?unit=ABC101&run={run_id}", json.dumps(bundle).encode())[1])
        codes = {}
        for fid in plan["need"]:
            data = (blobs or {}).get(fid) or (PDF if fid == "601" else b"x" * 10)
            codes[fid] = post(f"/file?unit=ABC101&id={fid}&run={run_id}", data, "application/octet-stream")[0]
        post(f"/done?unit=ABC101&run={run_id}", b"{}")
        post(f"/all_done?run={run_id}", json.dumps({"lines": [], "viewer": []}).encode())
        out = subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), "wait", "--run", run_id, "--max", "60"], env=env,
                             capture_output=True, text=True, encoding="utf-8", timeout=90).stdout
        return cfg, out, codes
    finally:
        proc.wait(timeout=30) if proc.poll() is None else None


class RepeatThroughServer(unittest.TestCase):
    """Q23 and Q12 through the helper's HTTP flow: the browser is told what it may skip, and a failed read in a live
    run keeps the last good data, because the helper saves the data after it has filled in what was kept."""

    def serve(self, home, root, bundle):
        cfg, out, _ = serve_once(home, root, bundle)
        return cfg, out

    def test_skip_then_failed_read_keeps_the_last_good_data(self):
        home, root = Path(tempfile.mkdtemp(prefix="easel-q23-home-")), Path(tempfile.mkdtemp(prefix="easel-q23-srv-"))
        try:
            a = as_full_read(make_bundle())
            cfg, out = self.serve(home, root, a)
            self.assertEqual(cfg["full"], "first")
            self.assertIn("1 of 1 unit updated", out)
            self.assertIn("full read.", out.splitlines()[0])
            b = as_changed_read(a, {"welcome", "my-notes", "overview"})
            for x in b["assignments"]:
                x["submission"] = None                    # Canvas did not answer the submissions read
            b["api_status"] = {"submissions": 503}
            b["feedback_candidates"] = []
            for fid in ("601", "602"):
                del b["files"][fid]
            cfg, out = self.serve(home, root, b)
            self.assertEqual(sorted(cfg["prev"]), ["page:my-notes", "page:overview", "page:welcome"])
            self.assertIn("checked by last-changed times, last full read", out.splitlines()[0])
            self.assertIn("your submissions and marks (HTTP 503): kept from", out)
            T = next(root.glob("ABC101*"))
            a1 = next((T / "2 Assessments").glob("Assignment 1*.md")).read_text(encoding="utf-8")
            self.assertIn("> [!success] 15 / 20 (75%)\n", a1)
            self.assertIn("Hello. Slides:", (T / "3 Weeks" / "Week 01 - Basics.md").read_text(encoding="utf-8"))
            saved = json.loads((home / "bundles" / "canvas.example.edu" / "ABC101.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["assignments"][0]["submission"]["score"], 15)
            self.assertEqual(saved["modules"][0]["items"][0]["body_md"], a["modules"][0]["items"][0]["body_md"])
        finally:
            shutil.rmtree(home, ignore_errors=True)
            shutil.rmtree(root, ignore_errors=True)


class TwoRuns(unittest.TestCase):
    """Q22: two helpers started in turn on one computer. Each wait reports the run it names."""

    def test_each_wait_reports_its_own_run(self):
        home = Path(tempfile.mkdtemp(prefix="easel-q22-home-"))
        roots = [Path(tempfile.mkdtemp(prefix="easel-q22-")) for _ in range(2)]
        env = dict(os.environ, EASEL_HOME=str(home), EASEL_NO_UPDATE="1")
        helper = [sys.executable, str(SCRIPTS / "easel.py")]
        other = make_bundle()
        other.update(unit="XYZ202", course=dict(other["course"], id=10, name="XYZ202_26se2 Other Unit", course_code="XYZ202_26se2"))
        runs = []
        folders = staging_folders()
        try:
            for code, root, bundle in (("ABC101", roots[0], make_bundle()), ("XYZ202", roots[1], other)):
                out = subprocess.run(helper + ["start", code, "--root", str(root), "--canvas", ORIGIN, "--no-update"], env=env,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
                run_id = next(line[5:] for line in out.splitlines() if line.startswith("RUN: "))
                self.assertTrue(out.rstrip().splitlines()[-1].startswith("LOADER: "), out)
                port = int(out.split("const P=")[1].split(",")[0])
                runs.append((code, run_id, port, bundle))
            self.assertNotEqual(runs[0][1], runs[1][1])
            self.assertEqual((home / "last").read_text(encoding="utf-8").strip(), runs[1][1])
            for code, run_id, port, bundle in runs:
                def post(path, data, ctype="application/json"):
                    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST",
                                                 headers={"Origin": ORIGIN, "Content-Type": ctype})
                    return urllib.request.urlopen(req, timeout=30).read()
                plan = json.loads(post(f"/bundle?unit={code}&run={run_id}", json.dumps(bundle).encode()))
                for fid in plan["need"]:
                    post(f"/file?unit={code}&id={fid}&run={run_id}", PDF if fid == "601" else b"x" * 10, "application/octet-stream")
                post(f"/done?unit={code}&run={run_id}", b"{}")
                post(f"/all_done?run={run_id}", json.dumps({"lines": [], "viewer": []}).encode())

            def wait(*extra):
                return subprocess.run(helper + ["wait", "--max", "60", *extra], env=env, capture_output=True, text=True,
                                      encoding="utf-8", timeout=90).stdout
            first, second = wait("--run", runs[0][1]), wait("--run", runs[1][1])
            self.assertIn("1 of 1 unit updated", first, first)
            self.assertIn("ABC101", first)
            self.assertNotIn("XYZ202", first)
            self.assertIn(str(roots[0].resolve()), first)
            self.assertIn("XYZ202", second)
            self.assertNotIn("ABC101", second)
            self.assertIn(str(roots[1].resolve()), second)
            self.assertEqual(wait(), second)                       # no id: the last run started
            self.assertTrue(wait("--run", "20000101-000000-0000").startswith("NO_RUN"))
            self.assertEqual(staging_folders() - folders, set())   # Q24: start and the runs leave no temporary folder
        finally:
            for status in (home / "runs").glob("*/status.json"):     # a helper that has not finished stops now, not 30 minutes later
                try:
                    st = json.loads(status.read_text(encoding="utf-8"))
                    if st.get("state") != "finished":
                        os.kill(st["pid"], signal.SIGTERM)
                except (OSError, ValueError, KeyError):
                    pass
            for d in roots + [home]:
                shutil.rmtree(d, ignore_errors=True)


class SameUnitTwice(unittest.TestCase):
    """Q54: two starts through Claude in Chrome on one unit wrote the same notes at the same moment."""

    def setUp(self):
        self.home, self.root = Path(tempfile.mkdtemp(prefix="easel-q54-home-")), Path(tempfile.mkdtemp(prefix="easel-q54-"))
        self.env = dict(os.environ, EASEL_HOME=str(self.home), EASEL_NO_UPDATE="1")

    def tearDown(self):
        for f in (self.home / "locks").glob("*.json"):
            try:
                os.kill(json.loads(f.read_text(encoding="utf-8"))["pid"], signal.SIGTERM)
            except OSError:
                pass
        time.sleep(0.3)
        for d in (self.home, self.root):
            shutil.rmtree(str(d), ignore_errors=True)

    def start(self, code):
        p = subprocess.run([sys.executable, str(Path(easel.__file__)), "start", code, "--canvas", ORIGIN, "--root", str(self.root)],
                           env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
        run = re.search(r"^RUN: (\S+)", p.stdout, re.M)
        return p.returncode, p.stdout, run and run.group(1)

    def status(self, run):
        return json.loads((self.home / "runs" / run / "status.json").read_text(encoding="utf-8"))

    def ask(self, run, path, data=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.status(run)['port']}{path}", data=data, headers={"Origin": ORIGIN})
        return urllib.request.urlopen(req, timeout=30).read().decode("utf-8")

    def test_the_second_start_is_refused_and_the_first_finishes(self):
        code, out, first = self.start("ABC101")
        self.assertEqual(code, 0, out)
        self.ask(first, f"/scrape.js?run={first}")
        need = json.loads(self.ask(first, "/bundle?unit=ABC101", json.dumps(make_bundle()).encode()))["need"]
        code, out, second = self.start("abc101")
        self.assertEqual((code, second), (2, None))
        self.assertIn("BUSY:", out)
        code, out, other = self.start("XYZ200")
        self.assertEqual(code, 0, out)               # another unit still starts
        for fid in need:
            self.ask(first, f"/file?unit=ABC101&id={fid}", PDF if fid == "601" else b"x" * 10)
        self.ask(first, "/done?unit=ABC101", b"{}")
        self.assertTrue(list(self.root.glob("ABC101*/INDEX.md")))

    def test_a_start_that_no_canvas_tab_reached_gives_way(self):
        _, out, first = self.start("ABC101")
        self.assertEqual(self.status(first)["state"], "waiting", out)
        code, out, second = self.start("ABC101")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(first, second)


class PortTaken(unittest.TestCase):
    """Q51: a run opens its port in the same step that finds it free. Before, another run could take it in between."""

    def test_a_run_finishes_on_the_next_port(self):
        from unittest import mock
        home, root = Path(tempfile.mkdtemp(prefix="easel-q51-home-")), Path(tempfile.mkdtemp(prefix="easel-q51-"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            first = min(s.getsockname()[1], 65000)
        other, asked = [], []

        class OtherRunFirst(easel.LocalHTTPServer):
            """Another run opens the port at the last moment, just before this run does."""

            def server_bind(self):
                asked.append(self.server_address[1])
                if not other:
                    other.append(socket.socket())
                    other[0].bind(("127.0.0.1", asked[0]))
                    other[0].listen(1)
                super().server_bind()
        args = types.SimpleNamespace(units=["ABC101"], root=str(root), target=None, port=first, canvas=ORIGIN, media=False, tidy=False,
                                     no_feedback=False, refresh_feedback=False, reset_edited=False, full=False, run="q51")
        box = {}
        helper = threading.Thread(target=easel.serve_in_thread, args=(args, box, threading.Event(), []), daemon=True)
        try:
            with mock.patch.object(easel, "LocalHTTPServer", OtherRunFirst), mock.patch.object(easel, "STATE", home):
                helper.start()
                deadline = time.time() + 30
                while "srv" not in box and helper.is_alive() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertIn("srv", box, box.get("error"))
                port = box["srv"].port
                self.assertEqual(asked[0], first)
                self.assertEqual(port, asked[-1])
                self.assertGreater(port, first)
                self.assertEqual(easel.Run("q51").status()["port"], port)      # the loader and `start` read this one
                at = f"http://127.0.0.1:{port}"

                def ask(path, data=None):
                    req = urllib.request.Request(at + path, data=data, headers={"Origin": ORIGIN})
                    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
                self.assertIn(f'"server": "{at}"', ask("/scrape.js?run=q51"))   # the browser script sends its data here
                for fid in json.loads(ask("/bundle?unit=ABC101", json.dumps(make_bundle()).encode()))["need"]:
                    ask(f"/file?unit=ABC101&id={fid}", PDF if fid == "601" else b"x" * 10)
                ask("/done?unit=ABC101", b"{}")
                ask("/all_done", json.dumps({"viewer": []}).encode())
                helper.join(timeout=30)
                self.assertFalse(helper.is_alive())
                self.assertIn("1 of 1 unit updated", easel.Run("q51").status()["summary"])
        finally:
            for s in other:
                s.close()
            shutil.rmtree(home, ignore_errors=True)
            shutil.rmtree(root, ignore_errors=True)

    def test_runs_that_start_together_get_a_port_each(self):
        home = Path(tempfile.mkdtemp(prefix="easel-q51-home-"))
        roots = [Path(tempfile.mkdtemp(prefix="easel-q51-")) for _ in range(4)]
        env = dict(os.environ, EASEL_HOME=str(home), EASEL_NO_UPDATE="1")
        try:
            runs = [subprocess.Popen([sys.executable, str(SCRIPTS / "easel.py"), "start", "ABC101", "--root", str(r), "--canvas", ORIGIN, "--no-update"],
                                     env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8") for r in roots]
            seen = {}
            for out in [p.communicate(timeout=90)[0] for p in runs]:
                self.assertIn("RUN: ", out, out)
                seen[int(out.split("const P=")[1].split(",")[0])] = next(x[5:] for x in out.splitlines() if x.startswith("RUN: "))
            self.assertEqual(len(seen), 4, seen)
            for port, run_id in seen.items():       # each loader reaches its own run
                req = urllib.request.Request(f"http://127.0.0.1:{port}/scrape.js?run={run_id}", headers={"Origin": ORIGIN})
                self.assertIn(f'"run": "{run_id}"', urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
        finally:
            for status in (home / "runs").glob("*/status.json"):
                try:
                    os.kill(json.loads(status.read_text(encoding="utf-8"))["pid"], signal.SIGTERM)
                except (OSError, ValueError, KeyError):
                    pass
            for d in roots + [home]:
                shutil.rmtree(d, ignore_errors=True)

    def test_two_runs_save_the_settings_at_once(self):
        """Both wrote config.json.easel-tmp, so the first run moved it away and the second one stopped."""
        from unittest import mock
        home = Path(tempfile.mkdtemp(prefix="easel-q51-home-"))
        real, calls = easel.replace_file, []

        def other_run_first(src, dst, seconds=3):
            if not calls:
                calls.append(1)
                subprocess.run([sys.executable, "-c", "import easel; easel.save_config({'canvas': 'other'})"], cwd=str(SCRIPTS),
                               env=dict(os.environ, EASEL_HOME=str(home)), check=True, timeout=60)
            real(src, dst, seconds)
        try:
            with mock.patch.object(easel, "STATE", home), mock.patch.object(easel, "replace_file", other_run_first):
                easel.save_config({"canvas": "this"})
            self.assertEqual([p.name for p in home.iterdir()], ["config.json"])
            self.assertEqual(json.loads((home / "config.json").read_text(encoding="utf-8")), {"canvas": "this"})
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_one_port_opens_once(self):
        """Python's own servers open a port that is in use on Windows, and a request then reaches either program."""
        a = easel.LocalHTTPServer(("127.0.0.1", 0), easel.BaseHTTPRequestHandler)
        try:
            with self.assertRaises(OSError):
                easel.LocalHTTPServer(("127.0.0.1", a.server_port), easel.BaseHTTPRequestHandler)
        finally:
            a.server_close()


class LongWindowsPaths(unittest.TestCase):
    """Q38: with long paths off, Windows reads a path of 260 characters as missing. easel then downloaded a file again on
    every run, and wrote a note without the text under My notes."""

    def test_notes_past_the_limit(self):
        """The same tests again, 200 characters deep, with every file call held to the Windows limit."""
        names = ["test_easel.LastUpdate", "test_easel.StoppedNotes", "test_easel.KeptNotes", "test_easel.LockedFiles", "test_q35.Q35"]
        r = subprocess.run([sys.executable, str(HERE / "short_paths.py"), *names], capture_output=True, universal_newlines=True, encoding="utf-8", timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-6000:])
        self.assertNotIn("easel.py:", r.stdout)         # no file call of easel's own went past the limit

    def test_the_long_form(self):
        import ntpath
        from unittest import mock
        with mock.patch.object(easel.os, "path", ntpath):
            for plain, long in ((r"C:\Users\Zo\Uni/3 Weeks\..\Files", r"\\?\C:\Users\Zo\Uni\Files"),
                                (r"\\uni.example.edu\home\n1\Uni", r"\\?\UNC\uni.example.edu\home\n1\Uni")):   # a network drive
                self.assertEqual(easel.long_form(plain), long)
                self.assertEqual(easel.long_form(long), long)
                self.assertEqual(easel.plain_form(long), ntpath.normpath(plain))
                self.assertEqual(easel.plain_form(plain), plain)


# ---------------------------------------------------------------- Q24
DASHBOARD = b'<!DOCTYPE html>\n<html dir="ltr" lang="en-GB">\n<head><title>Dashboard</title></head>\n<body>' + b"Dashboard " * 4000 + b"</body></html>\n"
UNLOCK = (easel.NOW + timedelta(days=4)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def with_exam(locked, size=10, updated="2026-10-18T08:21:32Z"):
    """make_bundle() with a Practice Exam module that holds one PDF. Canvas locks the PDF until the module opens."""
    b = make_bundle()
    b["modules"].append({"id": 4, "name": "Practice Exam", "position": 4, "unlock_at": UNLOCK, "state": "locked" if locked else "unlocked", "items": [
        {"id": 41, "type": "File", "title": "Practice exam.pdf", "content_id": 504, "html_url": f"{ORIGIN}/courses/9/modules/items/41", "file_id": "504"}]})
    meta = {"id": "504", "display_name": "Practice exam.pdf", "filename": "Practice-exam.pdf", "size": size, "content_type": "application/pdf",
            "updated_at": updated, "locked": locked}
    if locked:
        meta.update(lock_explanation="This file is locked until 23 Oct at 17:00.", unlock_at=UNLOCK)
    b["files"]["504"] = meta
    return b


class LockedFiles(unittest.TestCase):
    """Q24: Canvas sends no download link for a locked file. easel links it to Canvas and downloads it once it unlocks."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q24-"))
        p = easel.bundle_path("ABC101")
        if p.exists():
            p.unlink()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def unit_dir(self):
        return next(self.root.glob("ABC101*"))

    def exam_note(self):
        return next((self.unit_dir() / "2 Assessments").glob("*Practice Exam.md")).read_text(encoding="utf-8")

    def rows(self):
        rows = json.loads((self.unit_dir() / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]
        return {(r["kind"], r["title"]): r for r in rows}

    def records(self):
        m = json.loads((self.unit_dir() / ".easel" / "manifest.json").read_text(encoding="utf-8"))
        return {f["id"]: f for f in m["files"]}

    def test_locked_file_is_a_canvas_link_until_it_unlocks(self):
        u = run_unit(with_exam(True), self.root)
        self.assertEqual(u.plan.fplan["504"]["action"], "locked")
        self.assertNotIn("504", u.plan.need())
        self.assertIn(f"[Practice exam.pdf]({ORIGIN}/courses/9/files/504) (locked on Canvas until {easel.fmt_day(UNLOCK)})", self.exam_note())
        self.assertEqual(list((self.unit_dir() / "Files").rglob("Practice exam*")), [])
        row = self.rows()[("file", "Practice exam.pdf")]
        self.assertEqual((row["outcome"], row["detail"]), ("refused", f"locked on Canvas until {easel.fmt_day(UNLOCK)}"))
        self.assertNotIn("504", self.records())
        self.assertNotIn("INCOMPLETE", u.summary)
        self.assertIn("locked on Canvas: Practice exam.pdf", u.report)
        u = run_unit(with_exam(False), self.root)                  # the module opens
        self.assertIn("504", u.received)
        self.assertIn("[Practice exam.pdf](../Files/02%20Practice%20Exam/Practice%20exam.pdf)", self.exam_note())
        self.assertEqual(self.rows()[("file", "Practice exam.pdf")]["outcome"], "file")

    def test_lock_text_without_a_future_unlock_time(self):
        self.assertEqual(easel.lock_text({"lock_explanation": "This file is part of the module <b>Week 9</b> and hasn't been unlocked yet."}),
                         "locked on Canvas: This file is part of the module Week 9 and hasn't been unlocked yet")
        self.assertEqual(easel.lock_text({"unlock_at": "2020-01-01T00:00:00Z"}), "locked on Canvas")

    def test_copy_saved_before_the_lock_stays_linked(self):
        run_unit(with_exam(False), self.root)
        u = run_unit(with_exam(True, updated="2026-10-20T00:00:00Z"), self.root)    # locked, and Canvas holds a newer version
        self.assertEqual(u.plan.fplan["504"]["action"], "locked")
        note = self.exam_note()
        self.assertIn("[Practice exam.pdf](../Files/02%20Practice%20Exam/Practice%20exam.pdf)", note)
        self.assertNotIn("locked on Canvas", note)
        self.assertEqual(self.records()["504"]["updated_at"], "2026-10-18T08:21:32Z")    # so the next run asks again
        u = run_unit(with_exam(False, updated="2026-10-20T00:00:00Z"), self.root)
        self.assertIn("504", u.received)
        self.assertTrue(u.plan.fplan["504"].get("replace"))

    def test_web_page_saved_by_an_earlier_version_is_removed(self):
        run_unit(with_exam(False, size=116717), self.root, blobs={"504": DASHBOARD})    # what 4.5.0 saved for a locked file
        f = self.unit_dir() / "Files" / "02 Practice Exam" / "Practice exam.pdf"
        self.assertEqual(f.read_bytes(), DASHBOARD)
        u = run_unit(with_exam(True, size=116717), self.root)
        self.assertFalse(f.exists())
        self.assertFalse(f.parent.exists())                                              # its folder held nothing else
        self.assertIn(f"({ORIGIN}/courses/9/files/504) (locked on Canvas until", self.exam_note())
        self.assertIn("removed copies of a Canvas web page that an earlier run saved in place of a file: Files/02 Practice Exam/Practice exam.pdf", u.report)
        self.assertNotIn("504", self.records())
        self.assertEqual(easel.check_links(self.unit_dir())[1], 0)
        real = b"%PDF-1.4\n" + b"x" * (116717 - 9)
        u = run_unit(with_exam(False, size=116717), self.root, blobs={"504": real})     # it unlocks: the real file, same name
        self.assertEqual(f.read_bytes(), real)
        self.assertEqual(self.records()["504"]["path"], "Files/02 Practice Exam/Practice exam.pdf")

    def test_web_page_is_replaced_when_the_file_is_open(self):
        run_unit(with_exam(False, size=116717), self.root, blobs={"504": DASHBOARD})
        f = self.unit_dir() / "Files" / "02 Practice Exam" / "Practice exam.pdf"
        real = b"%PDF-1.4\n" + b"x" * (116717 - 9)
        u = run_unit(with_exam(False, size=116717), self.root, blobs={"504": real})
        self.assertIn("504", u.received)
        self.assertEqual(f.read_bytes(), real)
        self.assertEqual(list(f.parent.glob("Practice exam-504*")), [])

    def test_web_page_the_student_changed_stays(self):
        run_unit(with_exam(False, size=116717), self.root, blobs={"504": DASHBOARD})
        f = self.unit_dir() / "Files" / "02 Practice Exam" / "Practice exam.pdf"
        f.write_bytes(DASHBOARD + b"<!-- mine -->")
        run_unit(with_exam(True, size=116717), self.root)
        self.assertEqual(f.read_bytes(), DASHBOARD + b"<!-- mine -->")

    def test_web_page_in_place_of_a_download(self):
        home, root = Path(tempfile.mkdtemp(prefix="easel-q24-home-")), Path(tempfile.mkdtemp(prefix="easel-q24-srv-"))
        try:
            # a new file: nothing earlier to keep, so the note links Canvas
            _, out, codes = serve_once(home, root, with_exam(False, size=116717), blobs={"504": DASHBOARD})
            self.assertEqual(codes["504"], 422)
            self.assertIn("INCOMPLETE", out)
            self.assertIn("1 file did not download (Canvas sent a web page in place of the file): 1 linked to Canvas", out)
            self.assertIn("the update is incomplete, run easel again later", out)
            T = next(root.glob("ABC101*"))
            f = T / "Files" / "02 Practice Exam" / "Practice exam.pdf"
            self.assertFalse(f.exists())
            note = next((T / "2 Assessments").glob("*Practice Exam.md")).read_text(encoding="utf-8")
            self.assertIn(f"[Practice exam.pdf]({ORIGIN}/courses/9/files/504)", note)
            rows = {(r["kind"], r["title"]): r for r in json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"]}
            self.assertEqual(rows[("file", "Practice exam.pdf")]["detail"], "download failed: Canvas sent a web page in place of the file")
            # the real file arrives, then Canvas changes it and sends a web page for the new version: the last good copy stays
            real = b"%PDF-1.4\n" + b"x" * (116717 - 9)
            _, out, codes = serve_once(home, root, with_exam(False, size=116717), blobs={"504": real})
            self.assertEqual(codes["504"], 200)
            self.assertNotIn("INCOMPLETE", out)
            _, out, codes = serve_once(home, root, with_exam(False, size=116717, updated="2026-10-20T00:00:00Z"), blobs={"504": DASHBOARD})
            self.assertEqual(codes["504"], 422)
            self.assertIn("1 file did not download (Canvas sent a web page in place of the file): 1 last good copy kept", out)
            self.assertEqual(f.read_bytes(), real)
            note = next((T / "2 Assessments").glob("*Practice Exam.md")).read_text(encoding="utf-8")
            self.assertIn("[Practice exam.pdf](../Files/02%20Practice%20Exam/Practice%20exam.pdf)", note)
            m = json.loads((T / ".easel" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(next(x for x in m["files"] if x["id"] == "504")["updated_at"], "2026-10-18T08:21:32Z")
        finally:
            shutil.rmtree(home, ignore_errors=True)
            shutil.rmtree(root, ignore_errors=True)

    def test_refused_download_is_not_incomplete(self):
        easel.set_origin(ORIGIN)
        u = easel.Unit("ABC101", None, self.root)
        easel.plan_unit(u, with_exam(False))
        u.failed["504"] = "403"
        easel.finalize(u)
        self.assertNotIn("INCOMPLETE", u.summary)
        self.assertEqual(self.rows()[("file", "Practice exam.pdf")]["detail"], "download failed: HTTP 403")


def with_announcement(b):
    """An announcement with a linked file, an attachment, a Canvas video and a Padlet link."""
    url = f"{ORIGIN}/courses/9/discussion_topics/900"
    b["announcements"][0].update({"message_md": f"Read [the brief](FILE:504) and watch [Lecture]({ORIGIN}/media_objects_iframe/m-1)\n\n"
                                                "TRANSCRIPT:obj:m-1\n\nand post on [Padlet](https://padlet.com/x).", "attachments": ["505"]})
    for fid, name in (("504", "brief.pdf"), ("505", "notes.pdf")):
        b["files"][fid] = {"id": fid, "display_name": name, "size": 10, "content_type": "application/pdf", "updated_at": "2026-07-01T00:00:00Z"}
    b["media"]["obj:m-1"] = {"kind": "object", "id": "m-1", "title": "Lecture", "status": 200, "tracks": [{"id": 1, "kind": "subtitles", "locale": "en", "content": VTT}]}
    b["refs"][url] = [{"kind": "file", "id": "504", "title": "the brief"}, {"kind": "media", "id": "obj:m-1", "title": "Lecture"},
                      {"kind": "external", "id": "https://padlet.com/x", "title": "Padlet"}]
    b["coverage"]["by"][url] = [12, 0]
    syllabus = f"{ORIGIN}/courses/9/assignments/syllabus"
    b["syllabus_md"] = "Classes run on [Zoom](https://zoom.us/j/1)."
    b["refs"][syllabus] = [{"kind": "external", "id": "https://zoom.us/j/1", "title": "Zoom"}]
    b["coverage"]["by"][syllabus] = [4, 0]
    return b


class KeptNotes(unittest.TestCase):
    """Q24: a note kept from the last good data after a failed read keeps its local files, transcripts and coverage rows."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q24k-"))
        p = easel.bundle_path("ABC101")
        if p.exists():
            p.unlink()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def failed(a):
        """The same Canvas when the module list and the announcements do not answer: the browser read none of their
        texts, so it has no details for their files, videos and links."""
        b = copy.deepcopy(a)
        b["modules"], b["announcements"], b["syllabus_md"] = [], [], ""
        b["api_status"] = {"modules": 0, "announcements": 0, "course": 0}
        for fid in ("502", "503", "504", "505"):
            del b["files"][fid]
        b["media"], b["refs"], b["stamps"] = {}, {}, {}
        b["coverage"]["by"] = {}
        return b

    def test_failed_lists_keep_links_transcripts_and_coverage(self):
        a = with_announcement(as_full_read(make_bundle()))
        run_live(a, self.root, full=True)
        T = next(self.root.glob("ABC101*"))
        before = notes_of(self.root)
        rows = lambda: [r for r in json.loads((T / ".easel" / "coverage.json").read_text(encoding="utf-8"))["rows"] if r["found_in"] != "whole unit"]
        rows_before = rows()
        self.assertIn("[the brief](../Files/Announcements/brief.pdf)", before["1 Course Info/Announcements.md"])
        self.assertIn("Classes run on [Zoom](https://zoom.us/j/1).", before["1 Course Info/00 Course Info.md"])
        for n in range(2):                                    # twice: the second run starts from the first run's kept data
            u, _ = run_live(self.failed(a), self.root)
            self.assertIn("the module list (the network failed): kept from", u.summary)
            self.assertIn("the course details (the network failed): kept from", u.summary)
            after = notes_of(self.root)
            for k, text in before.items():
                if k not in ("coverage.json", "INDEX.md", ".easel/coverage.md"):
                    self.assertEqual(after.get(k), text, f"run {n + 2}: {k}")
            self.assertEqual(rows(), rows_before)
            self.assertEqual(u.result["written"], [])


def with_lockable(b):
    """One of each kind that Canvas can lock: a page, a quiz and a discussion in a module, a page and a discussion
    outside the modules, and an assessment. The page links a file, a Canvas video and a Padlet board."""
    b = as_full_read(b)
    topic = f"{ORIGIN}/courses/9/discussion_topics/"
    b["modules"][1]["items"] += [
        {"id": 22, "type": "Quiz", "title": "Week 2 quiz", "content_id": 300, "html_url": f"{ORIGIN}/courses/9/modules/items/22",
         "updated_at": "2026-07-02T00:00:00Z", "quiz": {"question_count": 5, "points_possible": 0, "quiz_type": "practice_quiz"},
         "body_md": "Try the [practice sheet](FILE:506) first.", "locked": False,
         "attempts": {"status": 200, "attempts": [{"id": 1, "attempt": 1, "score": 4, "points_possible": 5, "questions_status": 200,
                                                   "questions": [{"name": "Q1", "text_md": "What is a stack?", "answers": ["A list"], "correct": True}]}]}},
        {"id": 23, "type": "Discussion", "title": "Week 2 forum", "content_id": 400, "html_url": f"{ORIGIN}/courses/9/modules/items/23",
         "posted_at": "2026-07-02T00:00:00Z", "author": "Dr Tutor", "body_md": "Share one example of recursion.", "locked": False, "attachments": ["507"],
         "replies": {"status": 200, "entries": [{"depth": 0, "author": "Ann", "created_at": "2026-07-03T00:00:00Z", "message_md": "Russian dolls."}]}}]
    b["extra_pages"] = [{"page_url": "reading-list", "title": "Reading list", "updated_at": "2026-07-01T00:00:00Z", "body_md": "Read chapter seven.", "locked": False}]
    b["extra_discussions"] = [{"id": 401, "title": "Exam questions", "html_url": topic + "401", "posted_at": "2026-07-04T00:00:00Z", "author": "Dr Tutor",
                               "body_md": "Post exam questions here.", "locked": False, "attachments": [], "replies": {"status": 200, "entries": []}}]
    for fid, name in (("506", "practice.pdf"), ("507", "forum.pdf")):
        b["files"][fid] = {"id": fid, "display_name": name, "size": 10, "content_type": "application/pdf", "updated_at": "2026-07-01T00:00:00Z"}
    b["refs"][f"{ORIGIN}/courses/9/modules/items/22"] = [{"kind": "file", "id": "506", "title": "practice sheet"}]
    return b


def lock_all(b):
    """The same unit after the teacher locked every item, as Canvas sends it (canvas-lms, read 2026-12-22): a page, a
    quiz and an assessment come with no text, and a discussion comes with the reason for the lock as its text."""
    b = copy.deepcopy(b)
    b["scraped_at"] = LATER_FULL_READ_AT
    why = lambda what: f"This {what} was locked 13 Nov at 23:59."
    page = b["modules"][0]["items"][0]
    page.update({"body_md": "", "locked": True, "lock_explanation": why("page")})
    quiz, forum = b["modules"][1]["items"][1:3]
    quiz.update({"body_md": "", "locked": True, "lock_explanation": why("quiz")})
    quiz["attempts"]["attempts"][0].update({"questions": [], "questions_status": 403})
    module_lock = 'This topic is part of the module <b>Week 2</b> and hasn&#39;t been unlocked yet.<br/><a href="/courses/9/modules">Visit the modules page.</a>'
    forum.update({"body_md": f"This topic is part of the module **Week 2** and hasn't been unlocked yet.\n[Visit the modules page.]({ORIGIN}/courses/9/modules)",
                  "locked": True, "lock_explanation": module_lock, "attachments": [], "replies": {"status": 403, "entries": []}})
    b["extra_pages"][0] = {"page_url": "reading-list", "title": "Reading list", "status": 403, "locked": True}
    b["extra_discussions"][0].update({"body_md": why("topic"), "locked": True, "lock_explanation": why("topic"), "replies": {"status": 403, "entries": []}})
    b["assignments"][1].update({"description_md": "", "locked": True, "lock_explanation": why("assignment")})
    for fid in ("502", "506", "507"):
        del b["files"][fid]
    b["media"], b["refs"] = {}, {}
    return b


class LockedLater(unittest.TestCase):
    """Q45: a text that easel read before Canvas locked it stays in the notes, with the lock line above it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q45-"))
        p = easel.bundle_path("ABC101")
        if p.exists():
            p.unlink()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def rows(self):
        return {(r["kind"], r["title"]): r for r in json.loads(notes_of(self.root)["coverage.json"])["rows"]}

    def test_every_kind_keeps_its_text_through_many_runs(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        before, rows_before = notes_of(self.root), self.rows()
        day = easel.fmt_date(a["scraped_at"])
        b = lock_all(a)
        first = None
        for n in (2, 3, 4):
            b["scraped_at"] = utc_stamp(easel.NOW + timedelta(days=n))        # a later copy date must not replace the first one
            u, _ = run_live(b, self.root, full=True)
            after = notes_of(self.root)
            for name in before:
                if not name.endswith(".md") or name in ("INDEX.md", ".easel/coverage.md"):
                    continue
                lost = [x for x in before[name].splitlines() if x not in after[name].splitlines()]
                self.assertEqual(lost, [], f"run {n}: {name}")
            week1, week2 = after["3 Weeks/Week 01 - Basics.md"], after["3 Weeks/Week 02 - More.md"]
            kept = f"easel kept the text below from {day}.*\n\n"
            self.assertIn(f"*Locked on Canvas: This page was locked 13 Nov at 23:59. {kept}Hello. Slides:", week1)
            self.assertIn(f"*Locked on Canvas: This quiz was locked 13 Nov at 23:59. {kept}Try the [practice sheet](../Files/", week2)
            self.assertIn(f"{kept}Share one example of recursion.", week2)
            self.assertNotIn("Visit the modules page.\n[", week2)
            for text in ("What is a stack?", "Russian dolls.", "forum.pdf"):
                self.assertIn(text, week2)
            self.assertIn(f"*Locked on Canvas: not available (HTTP 403). {kept}Read chapter seven.", after["1 Course Info/Pages not in any module.md"])
            self.assertIn(f"{kept}Post exam questions here.", after["1 Course Info/Discussions not in any module.md"])
            self.assertIn(f"{kept}Build it.", next(t for k, t in after.items() if "Assignment 2" in k))
            rows = self.rows()
            self.assertEqual(set(rows), set(rows_before))                     # links, videos and files keep their rows
            for key in (("page", "Welcome"), ("quiz", "Week 2 quiz"), ("discussion", "Week 2 forum"), ("page", "Reading list"),
                        ("discussion", "Exam questions"), ("assignment", "ABC101 Assignment 2: Build")):
                self.assertEqual(rows[key]["outcome"], "copied", key)
                self.assertIn(f"kept from {day}", rows[key]["detail"], key)
            self.assertNotIn("INCOMPLETE", u.summary)
            self.assertNotIn("Locked:", after["INDEX.md"])
            if first is None:
                first = after
            else:
                self.assertEqual(u.result["written"], [], f"run {n}")
        T = next(self.root.glob("ABC101*"))
        self.assertIn("text kept from an earlier run: Welcome (", (T / ".easel" / "report.txt").read_text(encoding="utf-8"))
        easel.refresh_units(["ABC101"], self.root)                            # notes rewritten from the saved data alone
        again = notes_of(self.root)
        for name in first:
            if name.endswith(".md") and name not in ("INDEX.md", ".easel/coverage.md"):
                self.assertEqual(again[name], first[name], name)

    def test_unlocked_text_follows_canvas_again(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        run_live(lock_all(a), self.root, full=True)
        cfg = easel.reuse_cfg(easel.last_bundle("ABC101"))
        self.assertNotIn("page:welcome", cfg["prev"])                         # locked texts are read again
        self.assertNotIn("disc:400", easel.reusable_keys(easel.last_bundle("ABC101")))
        c = copy.deepcopy(a)
        c["modules"][0]["items"][0]["body_md"] = "New text."
        c["modules"][1]["items"][1]["body_md"] = ""                           # the teacher removed this one
        run_live(c, self.root, full=True)
        after = notes_of(self.root)
        self.assertIn("New text.", after["3 Weeks/Week 01 - Basics.md"])
        self.assertNotIn("Hello. Slides:", after["3 Weeks/Week 01 - Basics.md"])
        self.assertNotIn("practice sheet", after["3 Weeks/Week 02 - More.md"])
        self.assertNotIn("easel kept the text", "".join(after.values()))

    def test_text_locked_before_the_first_run(self):
        a = lock_all(with_lockable(make_bundle()))
        for _ in range(2):
            run_live(a, self.root, full=True)
            after = notes_of(self.root)
            self.assertNotIn("easel kept the text", "".join(after.values()))
            self.assertIn("## Welcome\n\n"
                          "*Locked on Canvas: This page was locked 13 Nov at 23:59.*", after["3 Weeks/Week 01 - Basics.md"])
            self.assertEqual(after["3 Weeks/Week 02 - More.md"].count("Visit the modules page."), 1)      # the reason stands once
            self.assertEqual(self.rows()[("page", "Welcome")]["outcome"], "refused")

    def test_closed_discussion_shows_the_text_canvas_still_sends(self):
        a = with_lockable(make_bundle())
        a["modules"][1]["items"][2].update({"locked": True, "lock_explanation": "This topic is closed for comments."})
        run_live(a, self.root, full=True)
        week2 = notes_of(self.root)["3 Weeks/Week 02 - More.md"]
        self.assertIn("*Locked on Canvas: This topic is closed for comments.*\n\nShare one example of recursion.", week2)
        self.assertEqual(self.rows()[("discussion", "Week 2 forum")]["outcome"], "copied")

    def test_failed_read_after_the_lock_keeps_the_text_and_its_date(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        run_live(lock_all(a), self.root, full=True)
        before = notes_of(self.root)["3 Weeks/Week 01 - Basics.md"]
        c = lock_all(a)
        page = c["modules"][0]["items"][0]
        for k in ("body_md", "updated_at", "lock_explanation"):
            page.pop(k, None)
        page.update({"status": 503, "locked": True})
        run_live(c, self.root, full=True)
        self.assertEqual(notes_of(self.root)["3 Weeks/Week 01 - Basics.md"], before)
        run_live(lock_all(a), self.root, full=True)
        self.assertEqual(notes_of(self.root)["3 Weeks/Week 01 - Basics.md"], before)


class LockedOnAnotherComputer(unittest.TestCase):
    """Q46: the notes hold a text that Canvas locked since, and this computer's data does not."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q46-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.forget()

    @staticmethod
    def forget():
        easel.bundle_path("ABC101").unlink(missing_ok=True)

    def same_text(self, before, after, why):
        for name in before:
            if name.endswith(".md") and name not in ("INDEX.md", ".easel/coverage.md"):
                lost = [x for x in before[name].splitlines() if x not in after[name].splitlines() and not x.startswith("updated:")]
                self.assertEqual(lost, [], f"{why}: {name}")

    def test_every_kind_keeps_its_text_with_no_data(self):
        a = with_lockable(make_bundle())
        a["modules"][1]["items"].insert(3, {"id": 24, "type": "SubHeader", "title": "Practice"})
        run_live(a, self.root, full=True)
        before, first = notes_of(self.root), None
        for n in range(4):
            if n != 1:                                  # run 1 starts from the data that run 0 saved
                self.forget()
            u, _ = run_live(lock_all(a), self.root, full=True)
            after = notes_of(self.root)
            self.same_text(before, after, f"run {n}")
            if first is None:
                first = after
            else:
                self.assertEqual(u.result["written"], [], f"run {n}")
        self.assertEqual(u.checks["links_bad"], 0)
        week2, day = first["3 Weeks/Week 02 - More.md"], easel.fmt_date(easel.TODAY)
        self.assertIn(f"easel kept the text below from {day}.*\n\nTry the [practice sheet](../Files/", week2)
        for once in ("What is a stack?", "Russian dolls.", "### Replies (1)", "### Your attempts", "> **Practice**", "forum.pdf"):
            self.assertEqual(week2.count(once), before["3 Weeks/Week 02 - More.md"].count(once), once)
        rows = {(x["kind"], x["title"]): x for x in json.loads(first["coverage.json"])["rows"]}
        self.assertEqual(rows[("page", "Welcome")]["outcome"], "copied")
        easel.refresh_units(["ABC101"], self.root)
        self.same_text(first, notes_of(self.root), "refresh")

    def test_data_from_after_the_lock(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        before = notes_of(self.root)
        b = lock_all(a)
        easel.write_text(easel.bundle_path("ABC101"), json.dumps(b))
        run_live(b, self.root, full=True)
        self.same_text(before, notes_of(self.root), "locked data")

    def test_newer_notes_win_over_older_data(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        old = easel.bundle_path("ABC101").read_text(encoding="utf-8")
        c = copy.deepcopy(a)
        c["scraped_at"] = LATER_FULL_READ_AT
        c["modules"][0]["items"][0]["body_md"] = "The newer text."
        run_live(c, self.root, full=True)                       # the other computer
        easel.write_text(easel.bundle_path("ABC101"), old)
        run_live(lock_all(a), self.root, full=True)
        week1 = notes_of(self.root)["3 Weeks/Week 01 - Basics.md"]
        self.assertIn("The newer text.", week1)
        self.assertNotIn("Hello. Slides:", week1)

    def test_an_unlocked_item_follows_canvas_again(self):
        a = with_lockable(make_bundle())
        run_live(a, self.root, full=True)
        self.forget()
        run_live(lock_all(a), self.root, full=True)
        c = copy.deepcopy(a)
        c["modules"][0]["items"][0]["body_md"] = "New text."
        run_live(c, self.root, full=True)
        after = notes_of(self.root)
        self.assertIn("New text.", after["3 Weeks/Week 01 - Basics.md"])
        self.assertNotIn("Hello. Slides:", after["3 Weeks/Week 01 - Basics.md"])
        self.assertNotIn("easel kept the text", "".join(after.values()))

    def test_no_text_is_made_up(self):
        a = lock_all(with_lockable(make_bundle()))
        for _ in range(3):
            self.forget()
            run_live(a, self.root, full=True)
            after = notes_of(self.root)
            self.assertNotIn("easel kept the text", "".join(after.values()))
            self.assertEqual(after["3 Weeks/Week 02 - More.md"].count("Visit the modules page."), 1)


def staging_folders():
    return {d.name for d in Path(tempfile.gettempdir()).iterdir() if easel.STAGING_RE.match(d.name)}


class TempFolders(unittest.TestCase):
    """Q24: a run makes a temporary folder only for files that arrive and removes it, and start clears old empty ones."""

    def test_folder_only_while_files_arrive(self):
        root = Path(tempfile.mkdtemp(prefix="easel-q24t-"))
        try:
            before = staging_folders()
            easel.set_origin(ORIGIN)
            easel.Unit("ABC101", None, root)
            self.assertEqual(staging_folders() - before, set())
            u = run_unit(make_bundle(), root)
            self.assertTrue(u.received)
            self.assertEqual(staging_folders() - before, set())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_files_that_arrive_together_share_one_folder(self):
        """Q28: three downloads arrive at once. Before the fix, each could make a folder, and the extra ones stayed behind."""
        from unittest import mock
        root = Path(tempfile.mkdtemp(prefix="easel-q28t-"))
        real = tempfile.mkdtemp

        def slow(*a, **k):
            time.sleep(0.05)
            return real(*a, **k)
        try:
            before = staging_folders()
            u = easel.Unit("ABC101", None, root)
            gate = threading.Barrier(3)
            got = []

            def arrive():
                gate.wait()
                got.append(u.staging)
            with mock.patch.object(easel.tempfile, "mkdtemp", side_effect=slow):
                threads = [threading.Thread(target=arrive) for _ in range(3)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            self.assertEqual(len(set(got)), 1)
            self.assertEqual(len(staging_folders() - before), 1)
            u.drop_staging()
            self.assertEqual(staging_folders() - before, set())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_old_empty_folders_are_removed(self):
        tmp, tag = Path(tempfile.gettempdir()), os.urandom(3).hex()
        old_empty, old_full, new_empty = (tmp / f"easel-ABC101-{k}{tag}" for k in ("aa", "bb", "cc"))
        other = tmp / f"easel-q24-other-{tag}"
        day_ago = time.time() - 2 * 86400
        try:
            for d in (old_empty, old_full, new_empty, other):
                d.mkdir()
            (old_full / "601").write_bytes(b"x")
            for d in (old_empty, old_full, other):
                os.utime(d, (day_ago, day_ago))
            easel.clear_old_staging()
            self.assertFalse(old_empty.exists())
            self.assertTrue(old_full.exists() and new_empty.exists() and other.exists())
        finally:
            for d in (old_empty, old_full, new_empty, other):
                shutil.rmtree(d, ignore_errors=True)


class BrowserScripts(unittest.TestCase):
    """scrape.js, viewer.js and the bookmark against fake Canvas replies, under Node with jsdom (easel/tests/browser)."""

    def test_scripts_under_jsdom(self):
        here = ROOT / "tests" / "browser"
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed; run: cd easel/tests/browser && npm install && npm test")
        if not (here / "node_modules" / "jsdom").is_dir():
            self.skipTest("jsdom is not installed; run: cd easel/tests/browser && npm install && npm test")
        r = subprocess.run([node, "test_scripts.mjs"], cwd=str(here), capture_output=True, text=True, encoding="utf-8", timeout=120,
                           env=dict(os.environ, PYTHON=sys.executable))      # the bookmark tests ask the helper for the bookmark
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("browser-script tests passed", r.stdout)


class Updates(unittest.TestCase):
    """The helper updates itself from the latest release, served here the way GitHub serves it."""

    def run_update(self, kit, base, **env_extra):
        env = {k: v for k, v in os.environ.items() if k != "EASEL_NO_UPDATE"}
        env.update(EASEL_HOME=TMP_HOME, EASEL_FROM=base, **env_extra)
        return subprocess.run([sys.executable, str(kit / "scripts" / "easel.py"), "update"], env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=60).stdout

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="easel-update-test-"))
        self.kit = self.tmp / "kit"
        shutil.copytree(ROOT / "skills" / "easel", self.kit, ignore=shutil.ignore_patterns("__pycache__"))
        self.release = release_files.stage(self.tmp / "release")
        self.httpd = release_files.server(self.release, 0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/latest/download"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def publish(self, version="9.9.9"):
        """Make the served release a new version: VERSION and the helper's own constant agree, as a real release does."""
        (self.release / "VERSION").write_text(f"{version} (test)\n", encoding="utf-8")
        helper = (self.release / "easel.py").read_text(encoding="utf-8")
        (self.release / "easel.py").write_text(helper.replace(f'VERSION = "{easel.VERSION}"', f'# updated in test\nVERSION = "{version}"', 1), encoding="utf-8")

    def files(self, kit):
        return {rel: (kit / rel).read_bytes() for rel in easel.KIT_FILES.values()}

    def release_files(self):
        return {rel: (self.release / name).read_bytes() for name, rel in easel.KIT_FILES.items()}

    def leftovers(self, kit):
        return sorted(p.name for p in kit.iterdir() if p.name.startswith((".update-", ".rollback-")))

    def test_update_from_newer_release(self):
        self.publish()
        out = self.run_update(self.kit, self.base)
        self.assertIn(f"easel updated from {easel.VERSION} to 9.9.9 in ", out, out)
        self.assertEqual(self.files(self.kit), self.release_files())
        self.assertEqual(self.leftovers(self.kit), [])
        rec = json.loads((self.kit / easel.INSTALLED).read_text(encoding="utf-8"))
        self.assertEqual((rec["version"], rec["state"]), ("9.9.9", "ok"))
        self.assertEqual(easel.kit_problems(self.kit), [])
        self.assertIn("is up to date", self.run_update(self.kit, self.base))

    def test_missing_release_changes_nothing(self):
        before = {p: p.read_bytes() for p in self.kit.rglob("*") if p.is_file()}
        out = self.run_update(self.kit, self.base + "/missing")
        self.assertIn("Couldn't check for updates", out, out)
        self.assertEqual({p: p.read_bytes() for p in self.kit.rglob("*") if p.is_file()}, before)

    def test_incomplete_download_changes_nothing(self):
        """A release whose helper does not match its VERSION is refused before any file moves."""
        (self.release / "VERSION").write_text("9.9.9 (test)\n", encoding="utf-8")
        before = self.files(self.kit)
        out = self.run_update(self.kit, self.base)
        self.assertIn("could not be downloaded", out, out)
        self.assertIn(f"Carrying on with {easel.VERSION}", out)
        self.assertEqual(self.files(self.kit), before)
        self.assertEqual(self.leftovers(self.kit), [])
        self.assertFalse((self.kit / easel.INSTALLED).exists())

    def test_failed_replacement_puts_old_files_back(self):
        """A folder where viewer.js should be makes the replacement fail after easel.py and scrape.js were replaced."""
        self.publish()
        before = self.files(self.kit)
        (self.kit / "scripts" / "viewer.js").unlink()
        (self.kit / "scripts" / "viewer.js").mkdir()
        (self.kit / "scripts" / "viewer.js" / "in the way.txt").write_text("x", encoding="utf-8")
        out = self.run_update(self.kit, self.base)
        self.assertIn("failed to install", out, out)
        self.assertIn(f"The {easel.VERSION} files were put back", out)
        self.assertIn(f"Carrying on with {easel.VERSION}", out)
        for rel in ("VERSION", "SKILL.md", "scripts/easel.py", "scripts/scrape.js"):
            self.assertEqual((self.kit / rel).read_bytes(), before[rel], rel)
        self.assertEqual(self.leftovers(self.kit), [])
        self.assertFalse((self.kit / easel.INSTALLED).exists())
        # Once the obstacle is gone, the next run installs the release.
        shutil.rmtree(self.kit / "scripts" / "viewer.js")
        (self.kit / "scripts" / "viewer.js").write_bytes(before["scripts/viewer.js"])
        out = self.run_update(self.kit, self.base)
        self.assertIn(f"easel updated from {easel.VERSION} to 9.9.9", out, out)
        self.assertEqual(self.files(self.kit), self.release_files())

    def test_mixed_files_are_repaired(self):
        """VERSION already says the new version, but the helper and scrape.js are older files. The next run repairs them."""
        self.publish()
        (self.kit / "VERSION").write_text("9.9.9 (test)\n", encoding="utf-8")
        (self.kit / "scripts" / "scrape.js").write_text("// a stale file\n", encoding="utf-8")
        self.assertTrue(easel.kit_problems(self.kit))
        out = self.run_update(self.kit, self.base)
        self.assertIn("easel repaired its 9.9.9 files in ", out, out)
        self.assertEqual(self.files(self.kit), self.release_files())
        self.assertEqual(easel.kit_problems(self.kit), [])
        self.assertIn("is up to date", self.run_update(self.kit, self.base))
        # A file that changes after a good update is found through the recorded hashes.
        (self.kit / "scripts" / "viewer.js").write_text("// damaged later\n", encoding="utf-8")
        self.assertEqual(easel.kit_problems(self.kit), ["scripts/viewer.js is not the 9.9.9 file"])
        self.assertIn("easel repaired", self.run_update(self.kit, self.base))
        self.assertEqual(self.files(self.kit), self.release_files())

    def test_second_copy_is_updated_too(self):
        """A copy in ~/.claude/skills/easel also updates ~/.agents/skills/easel when it exists."""
        self.publish()
        home = self.tmp / "home"
        first, second = home / ".claude" / "skills" / "easel", home / ".agents" / "skills" / "easel"
        shutil.copytree(self.kit, first)
        shutil.copytree(self.kit, second)
        (second / "VERSION").write_text("1.0.0 (old)\n", encoding="utf-8")
        env = {"HOME": str(home), "USERPROFILE": str(home)}
        out = self.run_update(first, self.base, **env)
        self.assertIn("easel updated from", out, out)
        self.assertIn("~/.claude/skills/easel and ~/.agents/skills/easel", out)
        self.assertEqual(self.files(first), self.release_files())
        self.assertEqual(self.files(second), self.release_files())
        self.assertIn("is up to date", self.run_update(first, self.base, **env))
        # A copy outside those two folders updates only itself.
        self.assertNotIn("~/.agents", self.run_update(self.kit, self.base, **env))


# ---------------------------------------------------------------- Q27
class FakeCanvas:
    """A local site that answers like Canvas for the sign-in check: signed in, or sent to its sign-in page."""

    def __init__(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.signed_in = True
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/api/v1/users/self"):
                    self.send_response(200 if site.signed_in else 401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b"{}")
                elif self.path == "/" and not site.signed_in:
                    self.send_response(302)
                    self.send_header("Location", "/login/canvas")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"<html><body>Dashboard</body></html>")
        self.httpd = easel.LocalHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.origin = "http://127.0.0.1:%d" % self.httpd.server_port

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class SavedSignIn(unittest.TestCase):
    """Q27: `run` does the whole update in easel's own Chrome. These cases need no Canvas account."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q27-home-"))
        self.root = Path(tempfile.mkdtemp(prefix="easel-q27-notes-"))

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def helper(self, *args, chrome=None, **env_extra):
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV}
        env.update(EASEL_HOME=str(self.home), EASEL_NO_UPDATE="1", EASEL_CHROME=chrome or sys.executable, **env_extra)
        return subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.root))

    def test_user_agent_names_a_visible_chrome(self):
        self.assertEqual(easel.user_agent("155.0.8059.84", "darwin"),
                         "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36")
        self.assertIn("(Windows NT 10.0; Win64; x64)", easel.user_agent("155.0.1.2", "win32"))
        self.assertIn("(X11; Linux x86_64)", easel.user_agent("155.0.1.2", "linux"))
        self.assertIsNone(easel.user_agent(""))

    def test_linux_keyring(self):
        from unittest import mock
        found = 'method return\n   array [\n      string "org.freedesktop.DBus"\n      string "org.freedesktop.secrets"\n   ]\n'
        kde = "(['org.freedesktop.DBus', 'org.kde.kwalletd6'],)\n"
        none = 'method return\n   array [\n      string "org.freedesktop.DBus"\n   ]\n'
        for out, want in ((found, "gnome-libsecret"), (kde, "kwallet6"), (none, None), ("", None)):
            with mock.patch.object(easel.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, out, "")):
                self.assertEqual(easel.linux_password_store(), want, out)
        with mock.patch.object(easel.subprocess, "run", side_effect=FileNotFoundError("dbus-send")):
            self.assertIsNone(easel.linux_password_store())

    def test_agent_or_terminal(self):
        import types
        from unittest import mock
        for name in ("CLAUDECODE", "ANTIGRAVITY_AGENT"):
            with mock.patch.dict(os.environ, {name: "1", "EASEL_TERMINAL": "1"}):
                self.assertFalse(easel.interactive(types.SimpleNamespace(agent=False)), name)
        self.assertFalse(easel.interactive(types.SimpleNamespace(agent=True)))

    def test_terminal_asks_for_the_site_and_folder(self):
        import types
        from unittest import mock
        args = types.SimpleNamespace(units=["ABC101"], root=None, canvas=None, target=None)
        old = Path.cwd()
        os.chdir(self.root)
        try:
            with mock.patch.dict(os.environ, {"EASEL_HOME": str(self.home)}), mock.patch.object(easel, "STATE", self.home), \
                    mock.patch("builtins.input", side_effect=["", "canvas.example.edu"]) as asked:
                root, units = easel.setup_run(args, ask=True)
            self.assertEqual(asked.call_count, 2)
            self.assertIn("Notes folder", asked.call_args_list[0][0][0])
            self.assertEqual(root, self.root.resolve())
            self.assertEqual(easel.ORIGIN, ORIGIN)
            cfg = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
            self.assertEqual((cfg["canvas"], cfg["root"]), (ORIGIN, str(self.root.resolve())))
        finally:
            os.chdir(old)

    def test_the_home_folder_is_never_searched(self):
        """Q34: a search of the home folder reaches folders that macOS protects, and easel waits on a permission box."""
        import io
        import types
        from unittest import mock
        args = types.SimpleNamespace(units=["ABC101"], root=None, canvas=ORIGIN, target=None)
        old = Path.cwd()
        os.chdir(self.root)
        try:
            with mock.patch.dict(os.environ, {"EASEL_HOME": str(self.home)}), mock.patch.object(easel, "STATE", self.home), \
                    mock.patch.object(easel.Path, "home", return_value=self.root), \
                    mock.patch.object(easel, "find_target", wraps=easel.find_target) as search:
                with self.assertRaises(SystemExit), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                    easel.setup_run(args, ask=False)
                self.assertTrue(out.getvalue().startswith("ROOT_NEEDED"), out.getvalue())
                self.assertFalse(any(c.args[0] == self.root.resolve() for c in search.call_args_list))
                notes = self.root / "notes"
                notes.mkdir()
                easel.save_config({"canvas": ORIGIN, "root": str(notes)})
                root, units = easel.setup_run(args, ask=False)
                self.assertEqual(root, notes)
                self.assertFalse(any(c.args[0] == self.root.resolve() for c in search.call_args_list))
        finally:
            os.chdir(old)

    def test_a_unit_folder_is_not_the_notes_folder(self):
        """Q65: a run inside a unit's folder saved that folder, and the next new unit was made inside the old one."""
        import types
        from unittest import mock
        root = self.root.resolve()
        T = run_unit(make_bundle(), root).target
        other = copy.deepcopy(make_bundle())
        other["unit"], other["course"]["name"] = "XYZ200", "XYZ200_26se2 Other Unit"

        def setup(cwd, code, saved=None, given=None, home=None):
            (self.home / "config.json").unlink() if (self.home / "config.json").exists() else None
            old = Path.cwd()
            os.chdir(cwd)
            try:
                with mock.patch.dict(os.environ, {"EASEL_HOME": str(self.home)}), mock.patch.object(easel, "STATE", self.home), \
                        mock.patch.object(easel.Path, "home", return_value=home or self.home):
                    if saved:
                        easel.save_config({"canvas": ORIGIN, "root": str(saved)})
                    args = types.SimpleNamespace(units=[code], root=given, canvas=ORIGIN, target=None)
                    found, units = easel.setup_run(args, ask=False)
                    cfg = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
                    if units[0].target is None:
                        easel.plan_unit(units[0], copy.deepcopy(other))
                    return found, Path(cfg["root"]), units[0].target
            finally:
                os.chdir(old)
        for cwd in (T, T / "3 Weeks"):
            self.assertEqual(setup(cwd, "ABC101"), (root, root, T), cwd)
            self.assertEqual(setup(cwd, "ABC101", given=str(T)), (root, root, T), cwd)
        # The wrong folder is saved already: the next run corrects it, from any place.
        self.assertEqual(setup(self.home, "ABC101", saved=T), (root, root, T))
        self.assertEqual(setup(self.home, "XYZ200", saved=T), (root, root, root / "XYZ200 Other Unit"))
        shutil.rmtree(root / "XYZ200 Other Unit")
        # Units that sit right in the home folder: easel does not search it, and a new unit still goes beside the others.
        found, saved, target = setup(T, "XYZ200", home=root)
        self.assertEqual((found, saved, target), (T, T, root / "XYZ200 Other Unit"))

    def test_agent_gets_needed_lines_and_no_window(self):
        if sys.platform.startswith("linux") and easel.linux_password_store() is None:
            r = self.helper("run", "ABC101")
            self.assertTrue(r.stdout.startswith("NO_KEYRING"), r.stdout)
            self.assertIn("Nothing was read", r.stdout)
            self.assertEqual(r.returncode, 2)
            return
        r = self.helper("run", "ABC101", CLAUDECODE="1")
        self.assertTrue(r.stdout.startswith("CANVAS_NEEDED"), r.stdout + r.stderr)
        self.assertEqual(r.returncode, 2)
        # No sign-in yet: the agent is told, nothing is read and no Chrome starts (EASEL_CHROME is Python here).
        r = self.helper("run", "ABC101", "--canvas", ORIGIN, "--agent")
        self.assertIn("SIGNIN_NEEDED", r.stdout, r.stdout + r.stderr)
        self.assertIn(" signin", r.stdout)
        self.assertEqual(r.returncode, 3)
        self.assertFalse((self.home / "chrome").exists())
        self.assertFalse(list(self.root.iterdir()))

    def test_no_chrome(self):
        r = self.helper("run", "ABC101", "--canvas", ORIGIN, chrome=str(self.home / "no-chrome"))
        self.assertTrue(r.stdout.startswith("CHROME_NEEDED"), r.stdout + r.stderr)
        self.assertIn("Nothing was read", r.stdout)
        self.assertEqual(r.returncode, 2)

    def test_edge_does_the_work_without_chrome(self):
        """Q64: every Windows PC has Edge, and some have no Chrome."""
        from unittest import mock
        chrome, edge = self.home / "chrome.exe", self.home / "msedge.exe"
        env = {k: v for k, v in os.environ.items() if k != "EASEL_CHROME"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(easel, "STATE", self.home), \
                mock.patch.object(easel, "browser_places", lambda: ([chrome], [edge])):
            self.assertIsNone(easel.find_chrome())
            edge.write_bytes(b"")
            self.assertEqual((easel.find_chrome(), easel.chrome_profile()), (edge, self.home / "edge"))
            chrome.write_bytes(b"")
            self.assertEqual((easel.find_chrome(), easel.chrome_profile()), (chrome, self.home / "chrome"))
            # A student who signed in with Edge installs Chrome later: the sign-in goes on.
            (self.home / "edge" / "Default").mkdir(parents=True)
            self.assertEqual(easel.find_chrome(), edge)
            (self.home / "chrome" / "Default").mkdir(parents=True)
            self.assertEqual(easel.find_chrome(), chrome)
        self.assertTrue(easel.user_agent("159.0.1.2", "win32", edge=True).endswith(" Safari/537.36 Edg/159.0.0.0"))
        self.assertTrue(easel.user_agent("159.0.1.2", "win32").endswith(" Safari/537.36"))
        names = [{p.name.lower() for p in places} for places in easel.browser_places()]
        self.assertTrue(names[0] and names[1] and not any(easel.is_edge(n) for n in names[0]) and all(easel.is_edge(n) for n in names[1]), names)

    def test_second_run_is_refused(self):
        from unittest import mock
        if sys.platform.startswith("linux") and easel.linux_password_store() is None:
            self.skipTest("no desktop keyring: run stops before the lock")
        with mock.patch.object(easel, "STATE", self.home):
            lock = easel.RunLock()
            self.assertTrue(lock.take())
            try:
                r = self.helper("run", "ABC101", "--canvas", ORIGIN, "--agent")
                self.assertTrue(r.stdout.startswith("BUSY"), r.stdout + r.stderr)
                self.assertEqual(r.returncode, 2)
                self.assertTrue(self.helper("signin", "--canvas", ORIGIN, "--agent").stdout.startswith("BUSY"))
            finally:
                lock.release()
            again = easel.RunLock()
            self.assertTrue(again.take())
            again.release()

    def test_cancel_keeps_notes_and_says_why(self):
        """A run stopped before a unit wrote its notes says so, and leaves that unit's notes as they were."""
        import types
        from unittest import mock
        run_unit(make_bundle(), self.root)
        T = next(self.root.glob("ABC101*"))
        before = {p: p.read_bytes() for p in T.rglob("*") if p.is_file() and ".easel" not in p.parts}
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        run_id = "q27-" + os.urandom(3).hex()
        args = types.SimpleNamespace(units=["ABC101"], root=str(self.root), target=None, port=port, canvas=ORIGIN, media=False, tidy=False,
                                     no_feedback=False, refresh_feedback=False, reset_edited=False, full=False, run=run_id)
        stop, box = threading.Event(), {}
        stop.reason = "you cancelled the run"
        folders = staging_folders()
        with mock.patch.object(easel, "STATE", self.home):
            t = threading.Thread(target=easel.serve_in_thread, args=(args, box, stop, [self.home]), daemon=True)
            t.start()
            for _ in range(100):
                if "srv" in box:
                    break
                time.sleep(0.05)

            def post(path, data, ctype="application/json"):
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST", headers={"Origin": ORIGIN, "Content-Type": ctype})
                return urllib.request.urlopen(req, timeout=30).read()
            b = make_bundle()
            b["assignments"][0]["submission"]["score"] = 18          # a change that the cancel must not write
            plan = json.loads(post(f"/bundle?unit=ABC101&run={run_id}", json.dumps(b).encode()))
            for fid in plan["need"][:1]:
                post(f"/file?unit=ABC101&id={fid}&run={run_id}", b"x" * 10, "application/octet-stream")
            stop.set()
            t.join(timeout=60)
            self.assertFalse(t.is_alive())
            summary = easel.Run(run_id).status()["summary"]
        self.assertIn("0 of 1 unit updated", summary)
        self.assertIn("- ABC101: not updated: you cancelled the run.", summary)
        self.assertNotIn("FAILED", summary)
        after = {p: p.read_bytes() for p in T.rglob("*") if p.is_file() and ".easel" not in p.parts}
        self.assertEqual(after, before)
        self.assertEqual(staging_folders() - folders, set())
        self.assertNotIn("error", box)

    def test_hidden_chrome(self):
        """Chrome over the pipe: the sign-in check, the user agent, and no Chrome left after a close or a crash."""
        exe = easel.find_chrome()
        if not exe:
            self.skipTest("Google Chrome is not installed")
        site = FakeCanvas()
        profile = self.home / "chrome"
        easel.set_origin(site.origin)
        try:
            easel.make_profile(profile)
            chrome = easel.Chrome(exe, profile)
            try:
                tab = easel.Tab(chrome)
                self.assertEqual(easel.canvas_state(tab), "in")
                ua = tab.js("navigator.userAgent")
                self.assertNotIn("Headless", ua)
                site.signed_in = False
                self.assertEqual(easel.canvas_state(tab), "out")
                easel.grant_helper(chrome)
                tab.tidy()
            finally:
                chrome.close()
            self.assertIsNotNone(chrome.proc.poll())
            # A program that ends without closing Chrome leaves no Chrome: it stops when its pipe closes, or on Linux when its parent ends.
            code = ("import sys, time; sys.path.insert(0, %r); import easel; from pathlib import Path; "
                    "c = easel.Chrome(Path(%r), Path(%r)); easel.Tab(c); print(c.proc.pid, flush=True); time.sleep(120)"
                    % (str(SCRIPTS), str(exe), str(profile)))
            p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=dict(os.environ, EASEL_HOME=str(self.home)))
            pid = int(p.stdout.readline())
            p.kill()
            p.wait(timeout=30)
            p.stdout.close()
            gone = False
            for _ in range(100):
                if not pid_alive(pid):
                    gone = True
                    break
                time.sleep(0.2)
            self.assertTrue(gone, "Chrome %d still runs after its program ended: %s" % (pid, "" if os.name == "nt" else process_line(pid)))
        finally:
            easel.set_origin(ORIGIN)
            site.close()


class Bookmark(unittest.TestCase):
    """Q29: runs with the bookmark, clicked in the student's own Chrome. easel keeps no sign-in for them."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q29-home-"))
        self.root = Path(tempfile.mkdtemp(prefix="easel-q29-notes-"))

    def tearDown(self):
        easel.set_origin(ORIGIN)
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def env(self):
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV}
        # No Chrome at that path: a bookmark run must not need easel's Chrome.
        env.update(EASEL_HOME=str(self.home), EASEL_NO_UPDATE="1", EASEL_CHROME=str(self.home / "no-chrome"))
        return env

    def helper(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), *args], env=self.env(), capture_output=True, text=True,
                              encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.root))

    def config(self):
        return json.loads((self.home / "config.json").read_text(encoding="utf-8"))

    def args(self):
        import types
        return types.SimpleNamespace(units=["ABC101"], root=str(self.root), target=None, port=easel.DEFAULT_PORT, canvas=ORIGIN, media=False,
                                     tidy=False, no_feedback=False, refresh_feedback=False, reset_edited=False, full=False)

    def test_switch_to_the_bookmark_and_back(self):
        import types
        import urllib.parse
        from unittest import mock
        r = self.helper("bookmark", "--agent")
        self.assertTrue(r.stdout.startswith("CANVAS_NEEDED"), r.stdout + r.stderr)
        self.assertEqual(r.returncode, 2)
        r = self.helper("bookmark", "--canvas", ORIGIN, "--agent")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("BOOKMARK_ADD"), r.stdout)
        self.assertIn("To use a saved sign-in instead", r.stdout)
        self.assertEqual((self.config()["canvas"], self.config()["bookmark"]), (ORIGIN, True))
        page = (self.home / "bookmark.html").read_text(encoding="utf-8")
        href = html.unescape(page.split('id="bookmark" href="', 1)[1].split('"', 1)[0])
        self.assertTrue(href.startswith("javascript:void("), href[:40])
        code = urllib.parse.unquote(href[len("javascript:"):])
        self.assertIn('C = "%s"' % ORIGIN, code)
        self.assertIn("canvadocs", code)                 # the viewer step travels with the bookmark
        self.assertNotIn("#", href, "a # in the address would end it early")
        # A saved sign-in on disk stays, and the line says where.
        (self.home / "chrome" / "Default").mkdir(parents=True)
        r = self.helper("bookmark", "--agent")
        self.assertIn("saved sign-in stays in", r.stdout)
        # A finished sign-in switches back to the saved sign-in.
        said = []
        with mock.patch.object(easel, "STATE", self.home), mock.patch.object(easel, "chrome_or_stop", return_value=(Path("chrome"), [])), \
                mock.patch.object(easel, "signin_window", return_value=True), mock.patch.object(easel, "end_stray_chrome"), \
                mock.patch.object(easel, "say", side_effect=said.append):
            self.assertEqual(easel.cmd_signin(types.SimpleNamespace(canvas=None, agent=True)), 0)
        self.assertNotIn("bookmark", self.config())
        self.assertIn("easel uses this saved sign-in from now on", " ".join(said))

    def test_a_bookmark_run_waits_for_its_own_click(self):
        (self.home / "config.json").write_text(json.dumps({"canvas": ORIGIN, "bookmark": True}), encoding="utf-8")
        p = subprocess.Popen([sys.executable, str(SCRIPTS / "easel.py"), "run", "ABC101", "--agent", "--root", str(self.root)], env=self.env(),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        try:
            lines = []
            for line in p.stdout:
                lines.append(line)
                if line.startswith("BOOKMARK_CLICK"):
                    break
            out = "".join(lines)
            self.assertIn("BOOKMARK_CLICK: ask the student to click the easel bookmark", out)
            self.assertNotIn("CHROME_NEEDED", out)
            self.assertNotIn("NO_KEYRING", out)
            status = next((self.home / "runs").glob("*/status.json"))
            st = json.loads(status.read_text(encoding="utf-8"))
            base = f"http://127.0.0.1:{st['port']}"

            def get(path, origin=ORIGIN):
                req = urllib.request.Request(base + path, headers={"Origin": origin} if origin else {})
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return r.status, r.read().decode()
                except urllib.error.HTTPError as e:
                    return e.code, ""
            code, body = get("/bookmark")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body), {"easel": "bookmark", "run": status.parent.name, "units": ["ABC101"], "waiting": True})
            self.assertEqual(get("/bookmark", "https://evil.example")[0], 404)
            self.assertEqual(get("/bookmark", None)[0], 404)
            self.assertEqual(get("/scrape.js?run=another-run")[0], 404, "a click for another run gets nothing")
            self.assertEqual(get("/scrape.js")[0], 404)
            self.assertEqual(json.loads(get("/bookmark")[1])["waiting"], True, "a refused request does not take the run")
        finally:
            p.kill()
            p.wait(timeout=30)
            p.stdout.close()

    def test_nobody_clicks(self):
        from unittest import mock
        said = []
        easel.set_origin(ORIGIN)
        with mock.patch.object(easel, "STATE", self.home), mock.patch.object(easel, "BOOKMARK_MINUTES", 0.02), \
                mock.patch.object(easel, "say", side_effect=said.append):
            code = easel.bookmark_run(self.args(), True, self.root)
        out = "\n".join(said)
        self.assertEqual(code, 1, out)
        self.assertIn("Click the easel bookmark on any Canvas page.", out)
        self.assertIn("- ABC101: not updated: nobody clicked the easel bookmark within", out)
        self.assertFalse(list(self.root.iterdir()), "nothing written")

    def test_a_silent_tab_ends_the_run_and_an_old_bookmark_is_named(self):
        from unittest import mock
        said, box = [], {}
        easel.set_origin(ORIGIN)
        with mock.patch.object(easel, "STATE", self.home), mock.patch.object(easel, "BOOKMARK_SILENT", 1), \
                mock.patch.object(easel, "say", side_effect=said.append):
            t = threading.Thread(target=lambda: box.update(code=easel.bookmark_run(self.args(), True, self.root)), daemon=True)
            t.start()
            for _ in range(100):
                found = list((self.home / "runs").glob("*/status.json"))
                if found and json.loads(found[0].read_text(encoding="utf-8")).get("port"):
                    break
                time.sleep(0.1)
            st = json.loads(found[0].read_text(encoding="utf-8"))
            run_id = found[0].parent.name
            req = urllib.request.Request(f"http://127.0.0.1:{st['port']}/scrape.js?run={run_id}&bookmark=0000000000", headers={"Origin": ORIGIN})
            self.assertIn("const CFG", urllib.request.urlopen(req, timeout=10).read().decode())
            t.join(timeout=60)                  # the tab says nothing more
        out = "\n".join(said)
        self.assertEqual(box.get("code"), 1, out)
        self.assertIn("Reading 1 unit from Canvas.", out)
        self.assertIn("- ABC101: not updated: the Canvas tab closed or left Canvas during the run.", out)
        self.assertIn("Your easel bookmark is from an older easel", out)


# ---------------------------------------------------------------- Q30
class Command(unittest.TestCase):
    """Q30: the easel command. The helper writes a launcher in ~/.easel/bin and asks once about the command path."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q30-home-"))
        self.kit = self.home / ".claude" / "skills" / "easel"
        shutil.copytree(ROOT / "skills" / "easel", self.kit, ignore=shutil.ignore_patterns("__pycache__"))
        self.bin = self.home / ".easel" / "bin"
        self.key = None
        if os.name == "nt":
            self.key = "Software\\easel-test-%s\\Environment" % os.urandom(3).hex()

    def tearDown(self):
        if self.key:
            import winreg
            for k in (self.key, self.key.rsplit("\\", 1)[0]):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
                except OSError:
                    pass
        shutil.rmtree(self.home, ignore_errors=True)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV and not k.startswith("EASEL_")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), EASEL_HOME=str(self.home / ".easel"), EASEL_NO_UPDATE="1",
                   SHELL="/bin/zsh", PYTHONIOENCODING="utf-8")
        env.pop("ZDOTDIR", None)
        if self.key:
            env["EASEL_TEST_PATH_KEY"] = self.key
        env.update(extra)
        return env

    def helper(self, *args, **extra):
        return subprocess.run([sys.executable, str(self.kit / "scripts" / "easel.py"), *args], env=self.env(**extra), capture_output=True,
                              text=True, encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.home))

    def easel_command(self, *args, on_path=False, **extra):
        """Run the launcher the way a student's terminal runs it: by name when its folder is on the command path."""
        env = self.env(**extra)
        if on_path:
            env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
            cmd = ["cmd", "/c", "easel"] if os.name == "nt" else ["sh", "-c", 'exec easel "$@"', "easel"]
        else:
            cmd = ["cmd", "/c", str(self.bin / "easel.cmd")] if os.name == "nt" else [str(self.bin / "easel")]
        return subprocess.run(cmd + list(args), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.home))

    def path_entries(self):
        if os.name == "nt":
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key) as k:
                    value = winreg.QueryValueEx(k, "Path")[0]
            except OSError:
                return 0
            return sum(1 for p in value.split(";") if os.path.normcase(p) == os.path.normcase(str(self.bin)))
        rc = self.home / ".zshrc"
        return rc.read_text(encoding="utf-8").count(easel.PATH_MARK) if rc.exists() else 0

    def test_install_asks_once_and_the_command_runs(self):
        # An agent's shell: the command is written, and the agent is asked to put the question to the student.
        r = self.helper("install", "--agent")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PATH_QUESTION", r.stdout)
        self.assertEqual(self.path_entries(), 0, "no change before a yes")
        names = {"easel.cmd", "easel"} if os.name == "nt" else {"easel"}
        self.assertEqual({p.name for p in self.bin.iterdir()}, names)
        for name, data in easel.launchers().items():
            self.assertEqual((self.bin / name).read_bytes(), data, name)
        if os.name != "nt":
            self.assertTrue(os.access(self.bin / "easel", os.X_OK))
        want = (self.kit / "VERSION").read_text(encoding="utf-8").split()[0]
        r = self.easel_command("version")
        self.assertEqual(r.stdout.strip(), want, r.stdout + r.stderr)
        # Words that name no command are unit codes. With no Chrome, the run stops before it reads anything.
        r = self.easel_command("ABC101", "--agent", EASEL_CHROME=str(self.home / "no-chrome"))
        self.assertTrue(r.stdout.startswith("CHROME_NEEDED"), r.stdout + r.stderr)
        self.assertEqual(r.returncode, 2)
        # The student says yes: one line, or one entry in the Windows user setting. A second yes adds nothing.
        r = self.easel_command("install", "--path", "yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("added its folder to the command path", r.stdout)
        self.assertEqual(self.path_entries(), 1)
        r = self.easel_command("install", "--path", "yes")
        self.assertEqual(self.path_entries(), 1, r.stdout)
        self.assertNotIn("PATH_QUESTION", self.helper("install", "--agent").stdout)
        if os.name != "nt":
            line = next(x for x in (self.home / ".zshrc").read_text(encoding="utf-8").splitlines() if easel.PATH_MARK in x)
            self.assertEqual(line, 'export PATH="$HOME/.easel/bin:$PATH"  ' + easel.PATH_MARK)
        # Typed by name, the command names its other commands the same way. Typed by its path, it names the path.
        r = self.easel_command("bookmark", "--agent", "--canvas", ORIGIN, on_path=True)
        self.assertIn("run easel signin.", r.stdout, r.stdout + r.stderr)
        r = self.easel_command("bookmark", "--agent", "--canvas", ORIGIN)
        # Windows names the short form of the path, which has no space.
        named = easel.windows_short_path(self.bin / "easel.cmd") if os.name == "nt" else str(self.bin / "easel")
        self.assertIn(named + " signin", r.stdout, r.stdout + r.stderr)

    def test_the_launcher_tells_the_helper_about_a_terminal(self):
        """Git Bash's window gives a Windows Python pipes. The launcher's shell sees the terminal and says so."""
        import types
        from unittest import mock
        clean = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV and k != "EASEL_TERMINAL"}
        with mock.patch.dict(os.environ, clean, clear=True), mock.patch.object(sys.stdin, "isatty", return_value=False):
            self.assertFalse(easel.interactive(types.SimpleNamespace(agent=False)))
            os.environ["EASEL_TERMINAL"] = "1"
            self.assertTrue(easel.interactive(types.SimpleNamespace(agent=False)))
            self.assertFalse(easel.interactive(types.SimpleNamespace(agent=True)))
            os.environ["CLAUDECODE"] = "1"
            self.assertFalse(easel.interactive(types.SimpleNamespace(agent=False)), "an agent wins over the terminal")
        self.assertIn('[ -t 0 ] && [ -t 1 ]; then EASEL_TERMINAL=1', easel.LAUNCHER_SH)

    @unittest.skipIf(os.name == "nt", "a made-up cygpath stands in for Git Bash")
    def test_git_bash_with_another_home(self):
        """A university points HOME at a network drive. Git Bash then looked for easel there and did not find it (Q38)."""
        tools, drive = self.home / "tools", self.home / "network drive"
        tools.mkdir()
        drive.mkdir()
        (tools / "cygpath").write_text('#!/bin/sh\nprintf "%s\\n" "$2" | sed "s,^X:,,"\n', encoding="utf-8")
        (tools / "cygpath").chmod(0o755)
        env = dict(HOME=str(drive), USERPROFILE="X:" + str(self.home), PATH=str(tools) + os.pathsep + os.environ["PATH"])
        self.helper("version")
        r = self.easel_command("version", **env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, easel.VERSION), r.stderr)
        shutil.rmtree(self.kit)
        r = subprocess.run(["sh", str(ROOT / "install.sh")], env=self.env(EASEL_PATH="no", **env), capture_output=True, text=True,
                           encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.home))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.kit / "scripts" / "easel.py").is_file())
        self.assertEqual(list(drive.iterdir()), [], "nothing on the network drive")

    def test_a_command_path_with_a_space(self):
        """Some drives keep no short names. The printed command must work in cmd.exe and in PowerShell (Q38)."""
        self.assertEqual(easel.as_typed("easel"), "easel")
        self.assertEqual(easel.as_typed(r"C:\Users\JANEDO~1\easel.cmd"), r"C:\Users\JANEDO~1\easel.cmd")
        self.assertEqual(easel.as_typed("/Users/Jane Doe/.easel/bin/easel"), '"/Users/Jane Doe/.easel/bin/easel"')
        line = easel.as_typed(r"C:\Users\Jane Doe\easel.cmd")
        self.assertEqual(line, r'cmd /c "C:\Users\Jane Doe\easel.cmd"')
        if os.name == "nt":
            d = self.home / "Jane Doe"
            d.mkdir()
            (d / "easel.cmd").write_text("@echo off\r\necho got %1 %2\r\nexit /b 3\r\n", encoding="ascii")
            line = easel.as_typed(str(d / "easel.cmd")) + " signin --agent"
            for shell in (["powershell", "-NoProfile", "-Command", line + "; exit $LASTEXITCODE"], "cmd /c " + line):
                r = subprocess.run(shell, capture_output=True, text=True, timeout=60)
                self.assertEqual((r.returncode, r.stdout.strip()), (3, "got signin --agent"), str(shell) + r.stderr)

    def test_captured_output_on_windows(self):
        """Windows PowerShell 5.1 shows a captured "…" as three wrong letters (Q38)."""
        import io
        from unittest import mock
        for system, want in (("nt", "Report on a long...\n"), ("posix", "Report on a long…\n")):
            with mock.patch.object(sys, "stdout", io.StringIO()) as out, mock.patch.object(easel.os, "name", system):
                easel.say("Report on a long…")
                self.assertEqual(out.getvalue(), want)

    def test_no_means_no_question_again(self):
        r = self.helper("install", "--path", "no")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("install --path yes", r.stdout)
        self.assertNotIn("PATH_QUESTION", self.helper("install", "--agent").stdout)
        self.assertEqual(self.path_entries(), 0)

    def test_a_copy_outside_the_skill_folders_writes_no_command(self):
        r = subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), "version"], env=self.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.bin.exists())
        self.helper("version")
        self.assertTrue((self.bin / ("easel.cmd" if os.name == "nt" else "easel")).is_file())

    @unittest.skipIf(os.name == "nt", "shell settings files are for macOS and Linux")
    def test_shell_settings_file(self):
        from unittest import mock
        home = self.home
        cases = [("/bin/zsh", ".zshrc"), ("/usr/bin/fish", ".config/fish/conf.d/easel.fish"), ("/bin/sh", ".profile")]
        for shell, rel in cases:
            with mock.patch.dict(os.environ, {"HOME": str(home), "SHELL": shell}), mock.patch.object(easel, "STATE", home / ".easel"):
                os.environ.pop("ZDOTDIR", None)
                self.assertEqual(easel.shell_settings()[0], home / rel, shell)
        with mock.patch.dict(os.environ, {"HOME": str(home), "SHELL": "/bin/bash"}), mock.patch.object(easel, "STATE", home / ".easel"):
            if sys.platform == "darwin":
                self.assertEqual(easel.shell_settings()[0], home / ".bash_profile")
                (home / ".profile").write_text("# the student's own\n", encoding="utf-8")
                # A new .bash_profile would stop bash from reading the student's .profile.
                self.assertEqual(easel.shell_settings()[0], home / ".profile")
            else:
                self.assertEqual(easel.shell_settings()[0], home / ".bashrc")
            rc, line = easel.shell_settings()
            rc.write_text("# no new line at the end", encoding="utf-8")
            easel.add_to_command_path()
            self.assertEqual(rc.read_text(encoding="utf-8"), "# no new line at the end\n" + line + "\n")
        with mock.patch.dict(os.environ, {"HOME": str(home), "SHELL": "/usr/bin/fish"}), mock.patch.object(easel, "STATE", home / ".easel"):
            self.assertEqual(easel.shell_settings()[1], 'fish_add_path -g "$HOME/.easel/bin"  ' + easel.PATH_MARK)

    def test_update_writes_the_new_command(self):
        """A self-update replaces the launcher with the new helper's launcher."""
        self.helper("install", "--path", "no")
        release = release_files.stage(self.home / "release")
        helper = (release / "easel.py").read_text(encoding="utf-8")
        helper = helper.replace(f'VERSION = "{easel.VERSION}"', 'VERSION = "9.9.9"', 1)
        helper = helper.replace("easel writes this file again after each update", "easel 9.9.9 writes this file again after each update")
        (release / "easel.py").write_text(helper, encoding="utf-8")
        (release / "VERSION").write_text("9.9.9 (test)\n", encoding="utf-8")
        httpd = release_files.server(release, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            env = {"EASEL_FROM": f"http://127.0.0.1:{httpd.server_address[1]}/latest/download"}
            r = subprocess.run([sys.executable, str(self.kit / "scripts" / "easel.py"), "update"], env={**self.env(), **env},
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertIn("easel updated from", r.stdout, r.stdout + r.stderr)
        for name in easel.launchers():
            self.assertIn("easel 9.9.9 writes this file again", (self.bin / name).read_bytes().decode("utf-8"), name)
        self.assertEqual((self.kit / "claude-in-chrome.md").read_bytes(), (release / "claude-in-chrome.md").read_bytes())


class Sandbox(unittest.TestCase):
    """Q31: Codex runs an agent's commands in a sandbox that blocks Chrome, the network and easel's folder. The agent gets
    one SANDBOXED line, runs the command again outside the sandbox, and the student approves that once."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="easel-q31-"))

    def tearDown(self):
        for d in self.tmp.rglob("*"):
            if d.is_dir():
                d.chmod(0o755)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def helper(self, *args, home, **extra):
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV and not k.startswith("EASEL_")}
        env.update(EASEL_HOME=str(home), EASEL_NO_UPDATE="1", EASEL_CHROME=str(self.tmp / "no-chrome"), PYTHONIOENCODING="utf-8")
        env.update(extra)
        return subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.tmp))

    def test_codex_sandbox_gets_one_line_and_nothing_is_written(self):
        home = self.tmp / "home"
        for args in (["IFB101", "--agent", "--background", "--canvas", "https://canvas.example.edu"],
                     ["start", "IFB101", "--canvas", "https://canvas.example.edu"], ["signin", "--agent"], ["bookmark", "--agent"]):
            r = self.helper(*args, home=home, CODEX_SANDBOX="seatbelt", CODEX_THREAD_ID="t1")
            self.assertEqual(r.returncode, 2, args)
            self.assertTrue(r.stdout.startswith("SANDBOXED: the agent ran easel inside its sandbox."), r.stdout + r.stderr)
            self.assertIn("Nothing was read.", r.stdout)
            self.assertEqual(r.stderr, "", args)
        self.assertFalse(home.exists())
        # The version check works inside the sandbox, so the agent learns that easel is installed.
        r = self.helper("version", home=home, CODEX_SANDBOX="seatbelt")
        self.assertEqual(r.stdout.strip(), easel.VERSION)

    @unittest.skipUnless(sys.platform == "darwin", "a sandbox of macOS")
    def test_a_sandbox_with_no_name(self):
        """Antigravity CLI 1.6 runs commands in a sandbox by default and sets no variable for it. easel then waited two
        minutes for a browser that it could not reach, and asked for a sign-in."""
        home = self.tmp / "home"
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV and not k.startswith("EASEL_")}
        env.update(EASEL_HOME=str(home), EASEL_NO_UPDATE="1", EASEL_CHROME=str(self.tmp / "no-chrome"))
        run = [sys.executable, str(SCRIPTS / "easel.py"), "IFB101", "--canvas", "https://canvas.example.edu", "--root", str(self.tmp)]
        for cage, agent, want in ((["sandbox-exec", "-p", "(version 1)(allow default)"], {"ANTIGRAVITY_AGENT": "1"}, True), ([], {"ANTIGRAVITY_AGENT": "1"}, False)):
            r = subprocess.run(cage + run, env=dict(env, **agent), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.tmp))
            self.assertEqual(r.stdout.startswith("SANDBOXED: the agent ran easel inside its sandbox."), want, r.stdout + r.stderr)
            if want:
                self.assertEqual(r.returncode, 2)
                self.assertFalse(home.exists())

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "folder modes do not stop this user")
    def test_a_refused_write_names_the_folder_with_no_traceback(self):
        # Another agent's sandbox refuses a write with no variable that names it.
        locked = self.tmp / "locked"
        locked.mkdir()
        locked.chmod(0o555)
        home = locked / "home"
        r = self.helper("IFB101", "--agent", "--background", "--canvas", "https://canvas.example.edu", home=home)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith(f"SANDBOXED: easel could not write {home}"), r.stdout)
        self.assertIn("Run the same command again outside the sandbox", r.stdout)
        self.assertNotIn("Traceback", r.stderr)


class Background(unittest.TestCase):
    """Q30: an agent's run goes on in a program of its own. The command returns when the student must act or the run ends."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q30-bg-"))
        self.root = Path(tempfile.mkdtemp(prefix="easel-q30-notes-"))

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def helper(self, *args, timeout=120):
        env = {k: v for k, v in os.environ.items() if k not in easel.AGENT_ENV}
        env.update(EASEL_HOME=str(self.home), EASEL_NO_UPDATE="1", EASEL_CHROME=str(self.home / "no-chrome"), EASEL_COMMAND="easel")
        return subprocess.run([sys.executable, str(SCRIPTS / "easel.py"), *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL, cwd=str(self.root))

    def test_a_run_that_stops_at_once(self):
        r = self.helper("ABC101", "--agent", "--background")
        self.assertTrue(r.stdout.startswith("CHROME_NEEDED"), r.stdout + r.stderr)
        self.assertEqual(r.returncode, 2)
        (d,) = list((self.home / "background").iterdir())
        self.assertEqual((d / "end").read_text(encoding="utf-8"), "2")

    def test_a_bookmark_run_hands_back_at_the_click(self):
        (self.home / "config.json").write_text(json.dumps({"canvas": ORIGIN, "bookmark": True}), encoding="utf-8")
        t0 = time.time()
        r = self.helper("ABC101", "--agent", "--background", "--root", str(self.root))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.time() - t0, 60)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[-2].startswith("BOOKMARK_CLICK: ask the student to click the easel bookmark"), r.stdout)
        self.assertTrue(lines[-1].startswith("STILL_RUNNING: easel goes on in the background. Run easel wait --run "), r.stdout)
        run_id = lines[-1].split("--run ")[1].split()[0]
        # The next wait prints only new lines.
        r = self.helper("wait", "--run", run_id, "--max", "1")
        self.assertEqual(r.stdout.splitlines(), [lines[-1]], r.stdout)
        # The run's program ends with no summary, as when the system stops it. The next wait says so.
        pid = int((self.home / "background" / run_id / "pid").read_text(encoding="utf-8"))
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=60)
        else:
            os.kill(pid, signal.SIGKILL)
        for _ in range(100):
            if not pid_alive(pid):
                break
            time.sleep(0.1)
        r = self.helper("wait", "--run", run_id, "--max", "10")
        self.assertIn("easel stopped without a summary", r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(list(self.root.iterdir()), "nothing written")

    @unittest.skipIf(os.name == "nt", "a stop from another program is a POSIX signal")
    def test_a_stopped_bookmark_run_ends_truthfully(self):
        (self.home / "config.json").write_text(json.dumps({"canvas": ORIGIN, "bookmark": True}), encoding="utf-8")
        r = self.helper("ABC101", "--agent", "--background", "--root", str(self.root))
        run_id = r.stdout.splitlines()[-1].split("--run ")[1].split()[0]
        os.kill(int((self.home / "background" / run_id / "pid").read_text(encoding="utf-8")), signal.SIGTERM)
        r = self.helper("wait", "--run", run_id, "--max", "60")
        self.assertEqual(r.returncode, 130, r.stdout)
        self.assertIn("- ABC101: not updated: you cancelled the run.", r.stdout)


class GradeScale(unittest.TestCase):
    """Q30: a terminal run asks for the grade scale when Canvas shows none (owner, 2026-10-19)."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="easel-q30-scale-"))
        self.root = Path(tempfile.mkdtemp(prefix="easel-q30-notes-"))

    def tearDown(self):
        easel.set_origin(ORIGIN)
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.root, ignore_errors=True)

    def test_terminal_asks_for_the_scale(self):
        from unittest import mock
        bundle = make_bundle()
        del bundle["course"]["grading_scheme"]
        said = []
        with mock.patch.object(easel, "STATE", self.home):
            easel.save_config({"canvas": ORIGIN, "root": str(self.root)})
            run_unit(bundle, self.root, cache=True)
            grades = next(self.root.glob("ABC101*")) / "2 Assessments" / "Grades.md"
            self.assertNotIn("HD", grades.read_text(encoding="utf-8"))
            with mock.patch("builtins.input", side_effect=["9:x", "2"]) as asked, mock.patch.object(easel, "say", side_effect=said.append):
                easel.ask_scale(["ABC101"], self.root)
            self.assertEqual(asked.call_count, 2)
            self.assertEqual(easel.load_config()["hosts"]["canvas.example.edu"]["scale"][0], ["HD", 0.85])
        out = "\n".join(said)
        self.assertIn("  2. HD to F: HD from 85%", out)
        self.assertIn("That is not a scale.", out)
        self.assertIn("The Grades notes now show the mark you need for each grade.", out)
        self.assertIn("HD", grades.read_text(encoding="utf-8"))

    def test_enter_skips(self):
        from unittest import mock
        said = []
        with mock.patch.object(easel, "STATE", self.home), mock.patch("builtins.input", side_effect=[""]), \
                mock.patch.object(easel, "say", side_effect=said.append):
            easel.ask_scale(["ABC101"], self.root)
            self.assertNotIn("hosts", easel.load_config())
        self.assertIn("No scale saved.", "\n".join(said))


def pid_alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    # An ended program whose parent has not collected it yet (state Z) still answers a signal. It no longer runs.
    state = process_line(pid)
    return bool(state) and not state.startswith("Z")


def process_line(pid):
    """The state, parent and command of a process on macOS and Linux, or an empty text when it is gone."""
    return subprocess.run(["ps", "-ww", "-o", "stat=,ppid=,command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()



class Release510(unittest.TestCase):
    """Faults found on 2026-11-05 in 5.0.0: CI on three systems and a Windows sign-in."""

    def test_a_microsoft_sign_in_error_is_spotted(self):
        class FakeTab:
            def __init__(self, text):
                self.text = text

            def js(self, expression, timeout=60):
                return self.text
        ms = "https://login.microsoftonline.com/dc0b52a3/oauth2/v2.0/authorize?client_id=1"
        error = FakeTab("Sign in\nAADSTS50020: User account 'student@eq.edu.au' from identity provider does not exist in tenant.")
        self.assertTrue(easel.sign_in_error(error, [ms, "complete"]))
        self.assertFalse(easel.sign_in_error(error, [ms, "loading"]), "a page that still loads")
        self.assertFalse(easel.sign_in_error(FakeTab("Sign in\nusername@qut.edu.au\nNext"), [ms, "complete"]))
        self.assertFalse(easel.sign_in_error(error, ["https://canvas.example.edu/courses", "complete"]), "a Canvas page")
        self.assertFalse(easel.sign_in_error(error, None))
        self.assertIn("Use another account", easel.WRONG_ACCOUNT)

    def test_the_guide_names_the_site_and_the_account(self):
        old = easel.ORIGIN
        try:
            easel.set_origin("https://canvas.qut.edu.au")
            text = easel.signin_guide()
        finally:
            easel.ORIGIN = old
        self.assertIn("canvas.qut.edu.au", text)
        self.assertIn("university account", text)
        self.assertIn("Use another account", text)

    def test_a_no_to_the_bookmark_reads_nothing(self):
        old = easel.ask_line
        try:
            easel.ask_line = lambda q: "n"
            self.assertEqual(easel.offer_bookmark(None, None), 3)
            easel.ask_line = lambda q: None            # nobody at the terminal
            self.assertEqual(easel.offer_bookmark(None, None), 3)
        finally:
            easel.ask_line = old

    def test_a_site_with_a_port_keeps_its_data_in_a_windows_folder_name(self):
        old = easel.ORIGIN
        try:
            easel.set_origin("http://127.0.0.1:58689")
            folder = easel.bundle_path("ABC101").parent.name
        finally:
            easel.ORIGIN = old
        self.assertEqual(folder, "127.0.0.1_58689")
        self.assertFalse(set(folder) & set('<>:"/\\|?*'))

    def test_the_windows_command_passes_the_helper_exit_code(self):
        cmd = easel.LAUNCHER_CMD
        runs = [line for line in cmd.splitlines() if '"%EASEL_HELPER%" %*' in line]
        self.assertEqual(len(runs), 4)
        for line in runs:
            self.assertTrue(line.endswith("& goto done"), line)
        self.assertIn(":done\nexit /b %ERRORLEVEL%\n", cmd)
        self.assertNotIn("& exit /b\n", cmd)

    def test_the_helper_starts_without_a_name_lookup(self):
        real = socket.getfqdn

        def no_lookup(name=""):
            raise AssertionError("getfqdn was called")
        socket.getfqdn = no_lookup
        try:
            srv = easel.LocalHTTPServer(("127.0.0.1", 0), easel.BaseHTTPRequestHandler)
            self.assertEqual(srv.server_name, "127.0.0.1")
            srv.server_close()
        finally:
            socket.getfqdn = real

    def test_a_file_moves_to_another_drive(self):
        d = Path(tempfile.mkdtemp(prefix="easel-510-"))
        try:
            src, dst = d / "new.pdf", d / "Week 1 slides.pdf"
            src.write_bytes(b"new")
            dst.write_bytes(b"old")
            real, calls = os.replace, []

            def other_drive(a, b):
                calls.append(a)
                if len(calls) == 1:
                    raise OSError(18, "Invalid cross-device link")     # EXDEV, as WinError 17 is on Windows
                return real(a, b)
            easel.os.replace = other_drive
            try:
                easel.replace_file(src, dst)
            finally:
                easel.os.replace = real
            self.assertEqual(dst.read_bytes(), b"new")
            self.assertFalse(src.exists())
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["Week 1 slides.pdf"])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_threads_share_one_status_file(self):
        """The browser's first request and the run wrote the status at the same time. On Windows the run then hung (5.1.1)."""
        d = Path(tempfile.mkdtemp(prefix="easel-511-"))
        real, easel.STATE = easel.STATE, d
        try:
            run, failed = easel.Run("r1"), []

            def write(i):
                try:
                    for j in range(5):
                        run.set(**{f"k{i}_{j}": i})
                except Exception as e:
                    failed.append(repr(e))
            threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
            for x in threads:
                x.start()
            for x in threads:
                x.join()
            self.assertEqual(failed, [])
            self.assertEqual(len(run.status()), 40)
        finally:
            easel.STATE = real
            shutil.rmtree(d, ignore_errors=True)

    def test_the_helper_is_waiting_before_it_answers(self):
        """The status says "waiting" before the browser can ask, so "running" is never overwritten (5.1.1)."""
        d = Path(tempfile.mkdtemp(prefix="easel-511-"))
        real, easel.STATE = easel.STATE, d
        stop, seen = threading.Event(), []

        def ready(srv):
            seen.append(srv.run.status().get("state"))
            stop.set()
        try:
            with socket.create_server(("127.0.0.1", 0)) as s:
                port = s.getsockname()[1]
            args = types.SimpleNamespace(root=str(d), units=["EAS101"], target=None, canvas="https://canvas.example.edu", media=False, tidy=False,
                                         no_feedback=True, refresh_feedback=False, reset_edited=False, full=False, run="r2", port=port)
            easel.serve(args, ready=ready, stop=stop)
            self.assertEqual(seen, ["waiting"])
        finally:
            easel.STATE = real
            shutil.rmtree(d, ignore_errors=True)

    def test_each_marked_document_is_collected(self):
        """Each document's file had the same name, so easel read the first and waited 4 minutes for each later one (5.1.2)."""
        d = Path(tempfile.mkdtemp(prefix="easel-512-"))
        downloads, feedback = d / "downloads", d / "feedback"
        docs = [{"key": f"k{i}", "url": f"https://canvadocs.example.com/{i}"} for i in range(1, 12)]
        start = "https://canvadocs.example.com/1#easel=" + urllib.parse.quote(json.dumps({"run": "r1", "docs": docs}))

        class FakeChrome:
            waits = 0

            def wait(self, seconds):
                self.waits += 1
                if self.waits > 100:
                    raise AssertionError("easel still waits for a document that Chrome saved")

        class FakeTab:
            url = start

            def go(self, url):
                self.url = url

            def wait_for(self, test, seconds):
                w = [self.url, "complete"]
                return w if test(w) else None

            def js(self, script):
                """What viewer.js does: one file, named after the run in the address."""
                cfg = json.loads(urllib.parse.unquote(self.url.split("#easel=", 1)[1]))
                results = [{"key": x["key"], "status": "ok", "pdf": x["key"]} for x in cfg["docs"]]
                (downloads / f"easel-feedback-{cfg['run']}.json").write_text(json.dumps({"results": results}), encoding="utf-8")
                return "STARTED"
        try:
            downloads.mkdir()
            feedback.mkdir()
            easel.viewer_pages(FakeChrome(), FakeTab(), types.SimpleNamespace(id="r1"), downloads, feedback)
            got = json.loads((feedback / "easel-feedback-r1.json").read_text(encoding="utf-8"))["results"]
            self.assertEqual([(x["key"], x.get("pdf")) for x in got], [(x["key"], x["key"]) for x in docs])
            self.assertEqual(list(downloads.iterdir()), [])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def viewer_run(self, how):
        """Collect six marked documents on a clock that easel's waits move. `how` names the ones that go wrong."""
        from unittest import mock
        d = Path(tempfile.mkdtemp(prefix="easel-q52-"))
        downloads, feedback = d / "downloads", d / "feedback"
        docs = [{"key": f"k{i}", "url": f"https://canvadocs.example.com/{i}"} for i in range(1, 7)]
        start = "https://canvadocs.example.com/1#easel=" + urllib.parse.quote(json.dumps({"run": "r1", "docs": docs}))
        clock = [1000.0]

        class FakeChrome:
            def wait(self, seconds):
                clock[0] += seconds

        class FakeTab:
            url = start

            def go(self, url):
                self.url = url

            def wait_for(self, test, seconds):
                w = [self.url, "complete"]
                return w if test(w) else None

            def js(self, script):
                cfg = json.loads(urllib.parse.unquote(self.url.split("#easel=", 1)[1]))
                key = cfg["docs"][0]["key"]
                fault = how.get(key)
                if isinstance(fault, Exception):
                    clock[0] += 60
                    raise fault
                if fault != "never saves":
                    (downloads / f"easel-feedback-{cfg['run']}.json").write_text(json.dumps({"results": [{"key": key, "status": "ok", "pdf": key}]}), encoding="utf-8")
                return "STARTED"
        gone = None
        try:
            downloads.mkdir()
            feedback.mkdir()
            with mock.patch.object(easel.time, "time", lambda: clock[0]):
                try:
                    easel.viewer_pages(FakeChrome(), FakeTab(), types.SimpleNamespace(id="r1"), downloads, feedback)
                except easel.ChromeGone as e:
                    gone = e
            got = json.loads((feedback / "easel-feedback-r1.json").read_text(encoding="utf-8"))["results"]
            self.assertEqual([x["key"] for x in got], [x["key"] for x in docs])
            return {x["key"] for x in got if x["status"] == "ok"}, clock[0] - 1000, gone
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_one_bad_document_costs_that_document_only(self):
        """Q52: Chrome's silence on one marked document, or a document that never saved, cost the student all the others."""
        never = "never saves"
        ok, seconds, _ = self.viewer_run({"k1": TimeoutError("no answer"), "k2": never, "k3": never, "k5": never})
        self.assertEqual(ok, {"k4", "k6"})
        self.assertLess(seconds, easel.VIEWER_S + 300)          # the helper still waits for the file
        ok, seconds, _ = self.viewer_run({k: never for k in ("k2", "k3", "k4", "k5", "k6")})
        self.assertEqual(ok, {"k1"})
        self.assertLess(seconds, easel.VIEWER_S + 60)
        ok, _, gone = self.viewer_run({"k3": easel.ChromeGone("Chrome closed")})
        self.assertEqual(ok, {"k1", "k2"})
        self.assertIsNotNone(gone, "the run still learns that Chrome closed")

    def test_a_missing_file_counts_as_removed(self):
        d = Path(tempfile.mkdtemp(prefix="easel-510-"))
        try:
            f = d / "easel-feedback-1.json"
            f.write_text("{}", encoding="utf-8")
            self.assertTrue(easel.remove_file(f))
            self.assertTrue(easel.remove_file(f))
            self.assertFalse(f.exists())
        finally:
            shutil.rmtree(d, ignore_errors=True)


class LastUpdate(unittest.TestCase):
    """Q49: a run that also saves marked feedback writes INDEX.md twice. Its own first text is no edit by the student."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q49-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        run_unit(make_bundle(), self.root)
        self.T = next(p for p in self.root.iterdir() if p.is_dir())
        self.index = self.T / "INDEX.md"

    def feedback(self, status="ok"):
        """A repeat run in which the marked feedback arrives."""
        fb = {"results": [{"key": "7001-601", "status": status, "pdf": base64.b64encode(PDF).decode() if status == "ok" else None,
                           "annotations": [{"id": "a1", "type": "text", "page": 0, "author": "Dr Tutor", "contents": "Cite this."}]}]}
        return run_unit(make_bundle(), self.root, feedback=fb)

    def record(self):
        return next(n for n in json.loads((self.T / ".easel" / "manifest.json").read_text(encoding="utf-8"))["notes"] if n["key"] == "index")

    def last(self):
        return self.index.read_text(encoding="utf-8").split("## Last update\n\n")[1].split("\n\n")[0].strip()

    def test_the_line_names_the_feedback(self):
        u = self.feedback()
        self.assertIn("annotated feedback saved for Assignment 1", self.last())
        self.assertNotIn("INDEX.md", u.result["edited"])
        self.assertNotIn("edited", self.record())
        run_unit(make_bundle(), self.root)
        quiet, news = self.last().split("\n")
        self.assertTrue(quiet.endswith(": no changes on Canvas"), quiet)
        self.assertIn("annotated feedback saved for Assignment 1", news)

    def test_the_last_news_stays(self):
        """Q69: easel updates by itself every day. "No changes" replaced a new mark before the student had seen it."""
        def lines(bundle):
            u = run_unit(bundle, self.root)
            self.assertNotIn("INDEX.md", u.result["edited"])
            return [x.split(": ", 1)[1] for x in self.last().split("\n")]
        self.assertEqual(lines(make_bundle()), ["no changes on Canvas"], "the first run is no news")
        a = make_bundle()
        a["modules"][1]["items"][0]["body_md"] = "Changed on Canvas."
        (first,) = lines(a)
        self.assertTrue(first.startswith("updated: Week "), first)
        for _ in range(3):
            self.assertEqual(lines(a), ["no changes on Canvas", first])
        b = copy.deepcopy(a)
        b["announcements"].append(dict(b["announcements"][0], id=990, title="Exam room"))
        self.assertEqual(lines(b), ["1 new announcement", first])
        self.assertEqual(lines(b), ["no changes on Canvas", "1 new announcement"])
        # A folder from 5.1.4 has its one line in the index only.
        from unittest import mock
        c = copy.deepcopy(b)
        c["announcements"].append(dict(b["announcements"][0], id=991, title="Bring a pencil"))
        with mock.patch.object(easel, "last_updates", lambda unit, bits: [f"{easel.TODAY}: " + bits[0]]):
            self.assertEqual(lines(c), ["1 new announcement"])
        f = self.T / ".easel" / "manifest.json"
        m = json.loads(f.read_text(encoding="utf-8"))
        del m["news"]
        f.write_text(json.dumps(m), encoding="utf-8")
        self.assertEqual(lines(c), ["no changes on Canvas", "1 new announcement"])

    def test_the_same_news_stands_once(self):
        """A folder from 5.1.4, in a run that also saves marked feedback, so the index is written twice."""
        f = self.T / ".easel" / "manifest.json"
        m = json.loads(f.read_text(encoding="utf-8"))
        del m["news"]
        f.write_text(json.dumps(m), encoding="utf-8")
        self.feedback()
        self.assertEqual(self.last().count("annotated feedback saved"), 1, self.last())

    def test_incomplete_is_no_news(self):
        a = make_bundle()
        a["announcements"].append(dict(a["announcements"][0], id=990, title="Exam room"))
        with unittest.mock.patch.object(easel, "summary_for", side_effect=lambda u, c: ["ABC101: x.", "INCOMPLETE, Canvas did not answer everything: pages; files", "1 new announcement", "average on marked work 80%"]):
            run_unit(a, self.root)
        self.assertIn("INCOMPLETE", self.last())
        run_unit(a, self.root)
        self.assertEqual([x.split(": ", 1)[1] for x in self.last().split("\n")], ["no changes on Canvas", "1 new announcement"])

    def test_a_real_edit_stays(self):
        text = self.index.read_text(encoding="utf-8")
        self.index.write_text(text.replace("## Assessments\n", "## Assessments\n\nStart early!\n", 1), encoding="utf-8")
        for u in (self.feedback(), run_unit(make_bundle(), self.root)):
            self.assertIn("Start early!", self.index.read_text(encoding="utf-8"))
            self.assertEqual(u.result["edited"].count("INDEX.md"), 1)
        self.assertTrue(self.last().split("\n")[0].endswith(": no changes on Canvas"), self.last())

    def stale(self, line):
        """INDEX.md as 5.1.0 left it: an older line under Last update, and a record of the newer one."""
        text = self.index.read_text(encoding="utf-8")
        self.index.write_text(text.replace(self.last(), line, 1), encoding="utf-8")
        f = self.T / ".easel" / "manifest.json"
        m = json.loads(f.read_text(encoding="utf-8"))
        m["easel"] = "5.1.0"
        next(n for n in m["notes"] if n["key"] == "index")["edited"] = True
        f.write_text(json.dumps(m), encoding="utf-8")

    def test_a_stale_line_from_510_is_repaired(self):
        self.stale("- 2026-12-20: updated: Week 01 - Basics")
        u = run_unit(make_bundle(), self.root)
        self.assertTrue(self.last().split("\n")[0].endswith(": no changes on Canvas"), self.last())
        self.assertNotIn("INDEX.md", u.result["edited"])
        copy_ = next((self.T / ".easel" / "backups").rglob("INDEX.md"))
        self.assertIn("2026-12-20: updated: Week 01 - Basics", copy_.read_text(encoding="utf-8"))

    def test_a_line_of_the_student_stays(self):
        self.stale("- 2026-12-20: updated: Week 01 - Basics\n- ask Sam about question 2")
        run_unit(make_bundle(), self.root)
        self.assertIn("ask Sam about question 2", self.last())


class DaylightSaving(unittest.TestCase):
    """Q47: a date shows the hour of its own day, on a computer in a place with daylight saving."""

    def shown(self, zone, *times):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import easel; print([easel.fmt_day(x) for x in sys.argv[2:]])"
        env = dict(os.environ, TZ=zone, EASEL_HOME=TMP_HOME)
        r = subprocess.run([sys.executable, "-c", code, str(Path(easel.__file__).parent), *times], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_january_and_july(self):
        # Windows reads only the short form of TZ, which holds for London.
        london = "GMT0BST" if os.name == "nt" else "Europe/London"
        self.assertEqual(self.shown(london, "2027-01-15T23:59:00Z", "2027-07-15T22:59:00Z"),
                         "['Fri 15 Jan 2027, 23:59', 'Thu 15 Jul 2027, 23:59']")
        if os.name != "nt":
            self.assertEqual(self.shown("Australia/Sydney", "2027-01-15T12:59:00Z", "2027-07-15T13:59:00Z"),
                             "['Fri 15 Jan 2027, 23:59', 'Thu 15 Jul 2027, 23:59']")
            self.assertEqual(self.shown("Australia/Brisbane", "2027-01-15T13:59:00Z", "2027-07-15T13:59:00Z"),
                             "['Fri 15 Jan 2027, 23:59', 'Thu 15 Jul 2027, 23:59']")


class StoppedNotes(unittest.TestCase):
    """Q48: a folder from 5.0.0 or older has no section records. Obsidian cut its links when the folder moved."""

    INDEX = """# ABC101_26se2 Test Unit

> [!info] Canvas has content up to **Week 2**.

**Average on marked work (easel's estimate):** 80%% · 6 · [Grades](Grades.md)

## Assessments

| Assessment | Due | Status | Mark |
| --- | --- | --- | --- |
| [ABC101 Assignment 1: Report](%s) | 19 Aug 2026 | Marked | 24 / 30 |

## Weeks

- [Week 01 - Basics](Week%%2001%%20-%%20Basics.md) · 3 items

## Last update

- 2026-10-07: 1 new announcement; average on marked work 80%% (6)
"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="easel-q48-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        run_unit(make_bundle(), self.root)
        self.T = next(p for p in self.root.iterdir() if p.is_dir())
        self.week, self.index = self.T / "3 Weeks" / "Week 01 - Basics.md", self.T / "INDEX.md"
        self.manifest = self.T / ".easel" / "manifest.json"
        m = json.loads(self.manifest.read_text(encoding="utf-8"))
        m["easel"] = "5.0.0"
        for n in m["notes"]:
            n.pop("parts", None)
            n["edited"] = True
            f = self.T / n["path"]
            if n["key"] == "index":
                a1 = next(x["path"] for x in m["notes"] if x["path"].startswith("2 Assessments/Assignment 1"))
                f.write_text("---\neasel: unit\n---\n\n" + self.INDEX % easel.link_path(self.T, self.T / a1) + "\n## My notes\n\nmine\n", encoding="utf-8")
                n["sha"] = "0" * 16                     # the record of an older index, as 5.0.0 left it
            else:
                f.write_text(self.cut(f.read_text(encoding="utf-8")), encoding="utf-8")
        self.manifest.write_text(json.dumps(m), encoding="utf-8")

    @staticmethod
    def cut(text):
        """Obsidian's rewrite: each local link becomes the bare file name, with its brackets as they are."""
        def bare(x):
            t = x.group(2)
            return x.group(0) if ":" in t else "](" + t.rsplit("/", 1)[-1].replace("%28", "(").replace("%29", ")") + ")"
        return re.sub(r"(\]\()([^)\s]+)\)", bare, text)

    def later(self):
        b = make_bundle()
        b["modules"][0]["items"][0]["body_md"] += " A new line from Canvas."
        return run_unit(b, self.root)

    def test_cut_links_do_not_stop_a_note(self):
        self.assertIn("](Week%201%20slides%20(final).pdf)", self.week.read_text(encoding="utf-8"))
        u = self.later()
        text = self.week.read_text(encoding="utf-8")
        self.assertIn("A new line from Canvas.", text)
        self.assertIn("](../Files/", text)
        self.assertIn(self.week.name, u.result["freed"])
        self.assertEqual(u.result["edited"], [])
        self.assertEqual(u.checks["links_bad"], 0)

    def test_an_edit_beside_cut_links_stays(self):
        text = self.week.read_text(encoding="utf-8").replace("Hello.", "Hello, this is my own line.")
        self.week.write_text(text, encoding="utf-8")
        for _ in range(2):
            u = self.later()
            self.assertEqual(self.week.read_text(encoding="utf-8"), text)
            self.assertIn(self.week.name, u.result["edited"])

    def test_a_link_the_student_changed_stays(self):
        text = self.week.read_text(encoding="utf-8").replace("](Week%201%20slides%20(final).pdf)", "](my%20summary.pdf)")
        self.week.write_text(text, encoding="utf-8")
        self.later()
        self.assertEqual(self.week.read_text(encoding="utf-8"), text)

    def test_a_stopped_index_updates(self):
        u = self.later()
        text = self.index.read_text(encoding="utf-8")
        self.assertIn("# ABC101 Test Unit", text)
        self.assertNotIn("1 new announcement", text)
        self.assertIn("## My notes", text)
        self.assertIn("\nmine\n", text)
        self.assertNotIn("INDEX.md", u.result["edited"])
        copy_ = next((self.T / ".easel" / "backups").rglob("INDEX.md"))
        self.assertIn("1 new announcement", copy_.read_text(encoding="utf-8"))

    def test_a_student_line_keeps_the_index(self):
        for old, new in (("## Weeks\n", "## Weeks\n\nAsk Sam about week 3.\n"), ("## Last update", "- [My summary](My%20summary.md)\n\n## Last update"),
                         ("# ABC101_26se2 Test Unit", "# Databases with Sam")):
            with self.subTest(new=new):
                first = self.index.read_text(encoding="utf-8")
                record = self.manifest.read_text(encoding="utf-8")
                text = first.replace(old, new, 1)
                self.index.write_text(text, encoding="utf-8")
                self.later()
                self.assertEqual(self.index.read_text(encoding="utf-8"), text)
                self.index.write_text(first, encoding="utf-8")
                self.manifest.write_text(record, encoding="utf-8")

if __name__ == "__main__":
    unittest.main()
