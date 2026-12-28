"""A fictional Canvas site for the whole-command test (Q28). Standard library only.

Every name, text and file here is made up, because the repository is public. The answers follow the shape of
the QUT answers that easel recorded: the page list answers 404 and the Files area 403, the home page is the
only page outside the modules, module items link through /modules/items/<id>, and a tool link carries a
lookup id. The document viewer is left out.

Run it alone to look at the site in a browser:

    python3 easel/tests/fake_canvas.py 8800
"""
import io
import json
import re
import sys
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class QuickHTTPServer(ThreadingHTTPServer):
    """No name lookup at bind: on GitHub's macOS machines it took over 10 s."""

    def server_bind(self):
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

UNIT = "EAS101"
CID = 40123
NAME = "EAS101_26se2 Study Methods"
FOLDER = "EAS101 Study Methods"        # the unit folder that easel makes from the course name


# ---------------------------------------------------------------- made-up files
def pdf(title):
    return ("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
            "%% " + title + "\ntrailer<</Root 1 0 R>>\n%%EOF\n").encode("ascii")


def _zip(parts):
    """A zip file with the same bytes on every run and every system: fixed times, no compression."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for name, data in parts:
            info = zipfile.ZipInfo(name, date_time=(2026, 7, 1, 9, 0, 0))
            info.create_system = 3      # Python writes 0 on Windows and 3 elsewhere
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()


A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def pptx():
    """Three slides, one with speaker notes and one with a table."""
    def sp(*paras):
        return f'<p:sp xmlns:p="{P}" xmlns:a="{A}"><p:txBody>' + "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras) + "</p:txBody></p:sp>"

    def slide(body):
        return f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>{body}</p:spTree></p:cSld></p:sld>'

    def row(*cells):
        return "<a:tr>" + "".join(f"<a:tc><a:txBody><a:p><a:r><a:t>{c}</a:t></a:r></a:p></a:txBody></a:tc>" for c in cells) + "</a:tr>"
    table = f'<p:graphicFrame xmlns:p="{P}" xmlns:a="{A}"><a:graphic><a:graphicData><a:tbl>{row("Day", "Task")}{row("Monday", "Plan the week")}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
    return _zip([
        ("ppt/presentation.xml", f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst><p:sldId id="256" r:id="rId1"/>'
                                 f'<p:sldId id="257" r:id="rId2"/><p:sldId id="258" r:id="rId3"/></p:sldIdLst></p:presentation>'),
        ("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Target="slides/slide1.xml"/>'
                                            f'<Relationship Id="rId2" Target="slides/slide2.xml"/><Relationship Id="rId3" Target="slides/slide3.xml"/></Relationships>'),
        ("ppt/slides/slide1.xml", slide(sp("Week 1: Study routines") + sp("EAS101 Study Methods"))),
        ("ppt/slides/slide2.xml", slide(sp("Plan your week") + sp("Block out class times first", "Add two review slots"))),
        ("ppt/slides/_rels/slide2.xml.rels", f'<Relationships xmlns="{REL}"><Relationship Id="rId7" Target="../notesSlides/notesSlide1.xml"/></Relationships>'),
        ("ppt/notesSlides/notesSlide1.xml", slide(sp("Ask who already uses a calendar.") + sp("2"))),
        ("ppt/slides/slide3.xml", slide(sp("Your week") + table)),
    ])


def docx():
    def para(t, style=None):
        return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else "<w:p>") + f"<w:r><w:t>{t}</w:t></w:r></w:p>"
    body = para("Cornell note template", "Heading1") + para("Cues go in the left column.") + para("Notes go in the right column.")
    return _zip([("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')])


VTT = ("WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\nWelcome to EAS101. This week is about routines.\n\n"
       "2\n00:00:04.000 --> 00:00:08.000\nA routine is a plan that you can keep when the week gets busy.\n\n"
       "3\n00:00:20.000 --> 00:00:24.000\nStart with the fixed times: classes, work and travel.\n")

FILES = {
    # id: (name, content type, bytes, last changed)
    "70001": ("EAS101 Unit outline.pdf", "application/pdf", pdf("EAS101 Unit outline"), "2026-07-06T09:00:00+10:00"),
    "70002": ("Week 1 slides.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", pptx(), "2026-07-10T09:00:00+10:00"),
    "70003": ("Cornell note template.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", docx(), "2026-07-17T09:00:00+10:00"),
    "71001": ("study-plan.pdf", "application/pdf", pdf("Jordan Student study plan"), "2026-08-20T09:12:00Z"),
}
LOCKED = "70004"        # Practice exam.pdf: locked until 2099, so Canvas gives no download link


# ---------------------------------------------------------------- made-up Canvas answers
def answers(o):
    """Canvas's answers for the site at origin o, keyed by path. A value of None is built per request."""
    c = f"/courses/{CID}"
    item = lambda i: f"{o}{c}/modules/items/{i}"
    course = {"id": CID, "name": NAME, "course_code": "EAS101_26se2", "workflow_state": "available", "time_zone": "Australia/Brisbane",
              "start_at": "2026-07-13T00:00:00Z", "end_at": "2026-11-20T00:00:00Z", "term": {"id": 7, "name": "2026 Semester 2"},
              "teachers": [{"id": 1200, "display_name": "Robin Vale"}], "public_syllabus": False, "hide_final_grades": True,
              "apply_assignment_group_weights": True,
              "syllabus_body": "<p>Classes run in weeks 1 to 13. Ask the teaching team through the Inbox.</p>"}
    tool = (f"{o}{c}/external_tools/retrieve?display=borderless&url=https%3A%2F%2Fmediahub.example.edu%2Flti"
            "&lookup_uuid=6c8e2b1a-0f3d-4e7a-9b1c-2d4e6f8a0b1c")
    pages = {
        "01-|-welcome-to-eas101": {
            "title": "01 | Welcome to EAS101", "updated_at": "2026-07-10T09:00:00+10:00",
            "body": (f'<h2>Welcome</h2><p>This week you set up a study routine. Read the <a class="instructure_file_link" '
                     f'href="{o}{c}/files/70001?wrap=1">unit outline</a> first.</p>'
                     f'<p><iframe title="Week 1 lecture" src="{o}/media_attachments_iframe/60001?type=video&amp;embedded=true"></iframe></p>'
                     "<h3>This week</h3><ul><li>Watch the lecture.</li><li>Read the slides.</li></ul>"
                     "<table><tbody><tr><th>Day</th><th>Task</th></tr><tr><td>Monday</td><td>Plan the week</td></tr>"
                     "<tr><td>Friday</td><td>Review your notes</td></tr></tbody></table>"
                     f'<p><img src="{o}{c}/files/70009/preview" alt="logo"></p>')},
        "02-|-note-taking-methods": {
            "title": "02 | Note-taking methods", "updated_at": "2026-07-17T09:00:00+10:00",
            "body": (f'<p>Try the Cornell method this week. The <a href="{o}{c}/files/70003/download?wrap=1">note template</a> has the layout.</p>'
                     f'<p><a href="{tool.replace("&", "&amp;")}">Watch the recording on MediaHub</a></p>'
                     '<p><iframe title="Cornell notes explained" src="https://www.youtube.com/embed/abcDEF12345"></iframe></p>')},
    }
    home = {"url": "home", "title": "Home", "front_page": True, "published": True, "updated_at": "2026-07-06T09:00:00+10:00",
            "body": "<h2>EAS101 Study Methods</h2><p>Start with Week 1 in the modules.</p>"}
    modules = [
        {"id": 501, "name": "Week 1: Getting started", "position": 1, "state": "started", "items_count": 4, "items": [
            {"id": 900101, "type": "SubHeader", "title": "Learn", "indent": 0, "position": 1},
            {"id": 900102, "type": "Page", "title": "01 | Welcome to EAS101", "indent": 0, "page_url": "01-|-welcome-to-eas101",
             "html_url": item(900102), "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900103, "type": "File", "title": "Week 1 slides.pptx", "indent": 0, "content_id": 70002, "html_url": item(900103),
             "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900104, "type": "ExternalUrl", "title": "Library study guide", "indent": 1, "external_url": "https://library.example.edu/guides/study",
             "html_url": item(900104), "published": True}]},
        {"id": 502, "name": "Week 2: Taking notes", "position": 2, "state": "started", "items_count": 4, "items": [
            {"id": 900201, "type": "Page", "title": "02 | Note-taking methods", "indent": 0, "page_url": "02-|-note-taking-methods",
             "html_url": item(900201), "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900202, "type": "Quiz", "title": "Week 2 practice quiz", "indent": 0, "content_id": 3001, "html_url": item(900202),
             "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900203, "type": "Discussion", "title": "Introduce yourself", "indent": 0, "content_id": 8001, "html_url": item(900203),
             "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900204, "type": "ExternalTool", "title": "Lecture recording", "indent": 0, "external_url": tool, "html_url": item(900204),
             "published": True}]},
        {"id": 503, "name": "Assessment", "position": 3, "state": "started", "items_count": 3, "items": [
            {"id": 900301, "type": "Assignment", "title": "Assessment 1: Study plan (40%)", "indent": 0, "content_id": 2001,
             "html_url": item(900301), "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900302, "type": "Assignment", "title": "Assessment 2: Final exam (60%)", "indent": 0, "content_id": 2002,
             "html_url": item(900302), "published": True, "content_details": {"locked_for_user": False}},
            {"id": 900303, "type": "File", "title": "Practice exam.pdf", "indent": 0, "content_id": int(LOCKED), "html_url": item(900303),
             "published": True, "content_details": {"locked_for_user": True}}]},
    ]
    rating = lambda i, d, ld, p: {"id": i, "description": d, "long_description": ld, "points": p}
    assignments = [
        {"id": 2001, "name": "EAS101 Assessment 1: Study plan (40%)", "due_at": "2026-08-21T13:59:00Z", "unlock_at": None, "lock_at": None,
         "points_possible": 20, "grading_type": "points", "submission_types": ["online_upload"], "allowed_attempts": -1,
         "html_url": f"{o}{c}/assignments/2001", "updated_at": "2026-07-20T00:00:00Z", "position": 1, "assignment_group_id": 11,
         "published": True, "omit_from_final_grade": False, "locked_for_user": False,
         "description": (f'<p>Write a four-week study plan for this unit. Use the <a href="{o}{c}/files/70003?wrap=1">note template</a> '
                         "for your weekly notes.</p><h3>Submission</h3><p>Upload one PDF.</p>"),
         "rubric": [
             {"id": "_4101", "description": "Goals", "long_description": "Goals are specific and fit the unit.", "points": 10,
              "criterion_use_range": False, "ratings": [rating("_r11", "Excellent", "Specific, realistic goals for every week.", 10),
                                                        rating("_r12", "Good", "Specific goals for most weeks.", 8),
                                                        rating("_r13", "Needs work", "Goals are vague.", 4)]},
             {"id": "_4102", "description": "Schedule", "long_description": "The plan fits a real week.", "points": 10,
              "criterion_use_range": False, "ratings": [rating("_r21", "Excellent", "Every task has a time.", 10),
                                                        rating("_r22", "Good", "Most tasks have a time.", 8),
                                                        rating("_r23", "Needs work", "Few tasks have a time.", 4)]}],
         "rubric_settings": {"id": 77, "title": "Study plan rubric", "points_possible": 20, "free_form_criterion_comments": False,
                             "hide_score_total": False, "hide_points": False},
         "score_statistics": {"min": 9.0, "max": 20.0, "mean": 15.4, "upper_q": 18.0, "median": 16.0, "lower_q": 13.0}},
        {"id": 2002, "name": "EAS101 Assessment 2: Final exam (60%)", "due_at": "2099-11-06T03:00:00Z", "unlock_at": None, "lock_at": None,
         "points_possible": 100, "grading_type": "points", "submission_types": ["on_paper"], "allowed_attempts": -1,
         "html_url": f"{o}{c}/assignments/2002", "updated_at": "2026-07-20T00:00:00Z", "position": 2, "assignment_group_id": 12,
         "published": True, "omit_from_final_grade": False, "locked_for_user": False,
         "description": (f'<p>A two-hour exam in the exam period. The <a href="{o}{c}/files/{LOCKED}/download">practice exam</a> '
                         "opens before the exam.</p>")},
    ]
    own = lambda fid: {"id": int(fid), "display_name": FILES[fid][0], "filename": FILES[fid][0], "size": len(FILES[fid][2]),
                       "content-type": FILES[fid][1], "updated_at": FILES[fid][3], "url": f"{o}/files/{fid}/download?download_frd=1&verifier=v{fid}"}
    submissions = [
        {"id": 610001, "assignment_id": 2001, "user_id": 1001, "workflow_state": "graded", "attempt": 1,
         "submitted_at": "2026-08-20T09:12:00Z", "graded_at": "2026-09-02T01:30:00Z", "posted_at": "2026-09-02T01:30:00Z",
         "score": 16, "grade": "16", "late": False, "missing": False, "excused": False, "seconds_late": 0, "submission_type": "online_upload",
         "attachments": [own("71001")],
         "submission_comments": [{"id": 5501, "author_id": 1201, "author_name": "Sam Tutor", "created_at": "2026-09-02T01:31:00Z", "attempt": 1,
                                  "comment": "Clear plan.\nAdd a weekly review slot.", "attachments": []}],
         "rubric_assessment": {"_4101": {"rating_id": "_r12", "comments": "Most goals are specific.", "points": 8},
                               "_4102": {"rating_id": "_r22", "comments": "", "points": 8}},
         "submission_history": [{"attempt": 1, "submitted_at": "2026-08-20T09:12:00Z", "attachments": [own("71001")]}]},
        {"id": 610002, "assignment_id": 2002, "user_id": 1001, "workflow_state": "unsubmitted", "attempt": None, "submitted_at": None,
         "score": None, "grade": None, "late": False, "missing": False, "excused": False, "attachments": [], "submission_comments": [],
         "submission_history": []},
    ]
    discussion = {"id": 8001, "title": "Introduce yourself", "message": "<p>Tell us one study habit that you want to change.</p>",
                  "posted_at": "2026-07-13T00:00:00Z", "last_reply_at": "2026-07-15T02:00:00Z", "discussion_subentry_count": 2,
                  "author": {"display_name": "Robin Vale"}, "html_url": f"{o}{c}/discussion_topics/8001", "attachments": [],
                  "locked_for_user": False, "assignment_id": None}
    locked = {"id": int(LOCKED), "display_name": "Practice exam.pdf", "filename": "Practice+exam.pdf", "size": 52311,
              "content-type": "application/pdf", "updated_at": "2026-10-01T00:00:00Z", "url": "", "locked_for_user": True,
              "lock_explanation": "This file is locked until 6 Nov 2099 at 13:00.",
              "lock_info": {"unlock_at": "2099-11-06T03:00:00Z", "context_module": {"id": 503, "name": "Assessment"}}}
    not_found = {"errors": [{"message": "The specified resource does not exist."}]}
    return {
        "/api/v1/users/self": {"id": 1001, "name": "Jordan Student", "short_name": "Jordan", "locale": "en-AU", "effective_locale": "en-AU"},
        "/api/v1/users/self/groups": [{"id": 9901, "name": "Study group 4", "course_id": CID}],
        "/api/v1/groups/9901/users": [{"id": 1001, "name": "Jordan Student"}, {"id": 1300, "name": "Casey Peer"}],
        "/api/v1/courses": [course, {"id": 40999, "name": "XYZ200_26se2 Another Unit", "course_code": "XYZ200_26se2"}],
        f"/api/v1{c}": course,
        f"/api/v1{c}/tabs": [
            {"id": "home", "html_url": c, "label": "Home", "type": "internal"},
            {"id": "modules", "html_url": f"{c}/modules", "label": "Modules", "type": "internal"},
            {"id": "grades", "html_url": f"{c}/grades", "label": "Grades", "type": "internal"},
            {"id": "files", "html_url": f"{c}/files", "label": "Files", "type": "internal", "hidden": True},
            {"id": "context_external_tool_88", "html_url": f"{c}/external_tools/88", "label": "Lecture Recordings", "type": "external"}],
        f"/api/v1{c}/modules": modules,
        f"/api/v1{c}/assignments": assignments,
        f"/api/v1{c}/assignment_groups": [{"id": 11, "name": "Assessment 1", "position": 1, "group_weight": 40, "rules": {}},
                                          {"id": 12, "name": "Final exam", "position": 2, "group_weight": 60, "rules": {}}],
        f"/api/v1{c}/students/submissions": submissions,
        f"/api/v1{c}/pages": (404, not_found),
        f"/api/v1{c}/files": (403, {"status": "unauthorized", "errors": [{"message": "user not authorized to perform that action"}]}),
        f"/api/v1{c}/front_page": home,
        **{f"/api/v1{c}/pages/{slug}": dict(p, url=slug, published=True, front_page=False) for slug, p in pages.items()},
        f"/api/v1{c}/users": [
            {"id": 1200, "name": "Robin Vale", "sortable_name": "Vale, Robin", "enrollments": [{"course_id": CID, "type": "TeacherEnrollment", "role": "Unit Coordinator"}]},
            {"id": 1201, "name": "Sam Tutor", "sortable_name": "Tutor, Sam", "enrollments": [{"course_id": CID, "type": "TaEnrollment", "role": "Tutor"}]}],
        "/api/v1/conversations": None,
        "/api/v1/conversations/7701": {
            "id": 7701, "subject": "Extension request", "last_message_at": "2026-08-18T02:00:00Z",
            "participants": [{"id": 1001, "name": "Jordan Student"}, {"id": 1201, "name": "Sam Tutor"}],
            "messages": [{"id": 2, "author_id": 1201, "created_at": "2026-08-18T02:00:00Z", "body": "Approved until Monday.", "attachments": []},
                         {"id": 1, "author_id": 1001, "created_at": "2026-08-17T23:00:00Z", "body": "Could I have two more days?", "attachments": []}]},
        "/api/v1/calendar_events": [
            {"id": 33001, "title": "Exam review session", "start_at": "2026-10-28T00:00:00Z", "end_at": "2026-10-28T02:00:00Z", "all_day": False,
             "location_name": "Room B101", "description": "<p>Bring your questions.</p>",
             "html_url": f"{o}/calendar?event_id=33001&include_contexts=course_{CID}"}],
        f"/api/v1{c}/discussion_topics": None,
        f"/api/v1{c}/discussion_topics/8001/view": {
            "participants": [{"id": 1001, "display_name": "Jordan Student"}, {"id": 1300, "display_name": "Casey Peer"}],
            "view": [{"id": 1, "user_id": 1300, "message": "<p>I want to stop cramming the night before.</p>", "created_at": "2026-07-14T03:00:00Z",
                      "replies": [{"id": 2, "user_id": 1001, "message": "<p>Same here. I will try two review slots.</p>", "created_at": "2026-07-15T02:00:00Z"}]}]},
        "announcements": [{"id": 8101, "title": "Welcome to EAS101", "message": "<p>Welcome. The Week 1 lecture is in the modules.</p>",
                           "posted_at": "2026-07-13T00:00:00Z", "author": {"display_name": "Robin Vale"},
                           "html_url": f"{o}{c}/discussion_topics/8101", "attachments": []}],
        "discussions": [discussion],
        f"/api/v1{c}/quizzes/3001": {"id": 3001, "title": "Week 2 practice quiz", "description": "<p>Two questions on the Cornell method.</p>",
                                     "quiz_type": "practice_quiz", "question_count": 2, "points_possible": 2, "allowed_attempts": -1,
                                     "time_limit": None, "show_correct_answers": True, "updated_at": "2026-07-17T09:00:00+10:00",
                                     "locked_for_user": False},
        f"/api/v1{c}/quizzes/3001/submissions": {"quiz_submissions": [
            {"id": 4401, "attempt": 1, "workflow_state": "complete", "finished_at": "2026-07-25T05:00:00Z", "score": 1, "kept_score": 1,
             "quiz_points_possible": 2}]},
        "/api/v1/quiz_submissions/4401/questions": {"quiz_submission_questions": [
            {"id": 1, "question_name": "Question 1", "question_type": "multiple_choice_question", "points_possible": 1, "correct": True,
             "question_text": "<p>Which column holds the cues?</p>", "answers": [{"id": 11, "text": "The left column"}, {"id": 12, "text": "The right column"}]},
            {"id": 2, "question_name": "Question 2", "question_type": "true_false_question", "points_possible": 1, "correct": False,
             "question_text": "<p>You write the summary before the lecture.</p>", "answers": [{"id": 21, "text": "True"}, {"id": 22, "text": "False"}]}]},
        "/api/v1/media_attachments/60001/media_tracks": [{"id": 5, "kind": "subtitles", "locale": "en", "content": VTT}],
        f"/api/v1{c}/files/{LOCKED}": locked,
        f"/api/v1/files/{LOCKED}": locked,
        f"{c}/external_tools/retrieve": None,
        "change_times": {"900102": pages["01-|-welcome-to-eas101"]["updated_at"], "900201": pages["02-|-note-taking-methods"]["updated_at"],
                         "900202": "2026-07-17T09:00:00+10:00"},
        "scheme": {"title": "7-Point Scale", "data": [{"letterGrade": g, "baseValue": v} for g, v in
                                                      (("7", 0.85), ("6", 0.75), ("5", 0.65), ("4", 0.5), ("3", 0.4), ("2", 0.25), ("1", 0.0))]},
    }


DASHBOARD = b"<!DOCTYPE html><html lang=\"en-AU\"><head><title>Dashboard</title></head><body><h1>Dashboard</h1></body></html>"
LOGIN = b"<!DOCTYPE html><html><head><title>Log in to Canvas</title></head><body><form action=\"/login/canvas\" method=\"post\"></form></body></html>"
TOOL = b'<!DOCTYPE html><html><body><form action="https://mediahub.example.edu/lti/launch" method="post"><input type="hidden" name="id_token" value="x"></form></body></html>'


class Viewer(BaseHTTPRequestHandler):
    """A made-up document viewer: /doc/<name> opens a marked document. Chrome sends each name that ends in .localhost here."""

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


class FakeCanvas:
    """The site, on 127.0.0.1 and a free port. The test changes what it answers:

    signed_in   False sends the browser to the sign-in page and answers 401
    fail        {path: status}: answer that path with an error, and Retry-After: 0.01 so that easel's retries are quick
    hold(path)  hold the answer to that path until release(); `held` is set when the request arrives
    requests    every request, as (method, path with query)
    """

    def __init__(self, port=0):
        self.signed_in = True
        self.fail = {}
        self.trap = None
        self.held = threading.Event()
        self.released = threading.Event()
        self.requests = []
        self.lock = threading.Lock()
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, status, body=b"", ctype="application/json; charset=utf-8", headers=()):
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def handle_one_request(self):
                try:
                    super().handle_one_request()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass        # the browser closed: Chrome was stopped during the run

            def do_GET(self):
                site.answer(self, "GET")

            def do_POST(self):
                site.answer(self, "POST")

        self.httpd = QuickHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.origin = "http://127.0.0.1:%d" % self.httpd.server_port
        self.data = answers(self.origin)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.release()
        self.httpd.shutdown()
        self.httpd.server_close()

    def hold(self, path):
        self.held.clear()
        self.released.clear()
        self.trap = path

    def release(self):
        self.trap = None
        self.released.set()

    def paths(self, prefix=""):
        with self.lock:
            return [p for _, p in self.requests if p.startswith(prefix)]

    def answer(self, h, method):
        url = urllib.parse.urlsplit(h.path)
        path, q = urllib.parse.unquote(url.path), urllib.parse.parse_qs(url.query)
        with self.lock:
            self.requests.append((method, h.path))
        if self.trap and path == self.trap:
            self.held.set()
            self.released.wait(120)
        for p, status in self.fail.items():
            if path == p:
                return h.send(status, {"errors": [{"message": "made-up failure"}]}, headers=[("Retry-After", "0.01")])
        if not self.signed_in:
            if path.startswith("/api/"):
                return h.send(401, {"status": "unauthenticated", "errors": [{"message": "user authorization required"}]})
            if path.startswith("/login"):
                return h.send(200, LOGIN, "text/html; charset=utf-8")
            return h.send(302, b"", headers=[("Location", "/login/canvas")])
        if method == "POST":
            if path == "/api/graphql":
                n = int(h.headers.get("Content-Length") or 0)
                return h.send(200, self.graphql(json.loads(h.rfile.read(n) or b"{}").get("query") or ""))
            return h.send(405, {"errors": [{"message": "the test site takes reads only"}]})
        d = self.data
        m = re.fullmatch(r"/files/(\d+)/download", path)
        if m and m.group(1) in FILES:
            name, ctype, body, _ = FILES[m.group(1)]
            return h.send(200, body, ctype, [("Content-Disposition", 'attachment; filename="%s"' % name)])
        if path == f"/courses/{CID}/external_tools/retrieve":
            return h.send(200, TOOL, "text/html; charset=utf-8")
        if path == f"/api/v1/courses/{CID}/discussion_topics":
            return h.send(200, d["announcements"] if q.get("only_announcements") == ["true"] else d["discussions"])
        if path == "/api/v1/conversations":
            return h.send(200, [{"id": 7701, "subject": "Extension request", "last_message_at": "2026-08-18T02:00:00Z"}]
                          if q.get("scope") == ["inbox"] else [])
        if path in d and path.startswith("/api/"):
            v = d[path]
            return h.send(*v) if isinstance(v, tuple) else h.send(200, v)
        if path.startswith("/api/"):
            return h.send(404, {"errors": [{"message": "The specified resource does not exist."}]})
        if path in ("/", "/courses", f"/courses/{CID}"):
            return h.send(200, DASHBOARD, "text/html; charset=utf-8")
        return h.send(404, b"<html><body>Page not found</body></html>", "text/html; charset=utf-8")

    def graphql(self, query):
        d = self.data
        if "modulesConnection" in query:
            out = {}
            for alias, cid in re.findall(r'(c\d+): course\(id: "(\d+)"\)', query):
                if cid == str(CID):
                    items = [{"_id": i, "content": {"updatedAt": t}} for i, t in d["change_times"].items()]
                    out[alias] = {"modulesConnection": {"pageInfo": {"hasNextPage": False}, "nodes": [{"moduleItems": items}]}}
                else:
                    out[alias] = None
            return {"data": out}
        if "gradingStandard" in query:
            return {"data": {"course": {"gradingStandard": d["scheme"]}}}
        if "legacyNode" in query:
            out = {}
            for alias, fid in re.findall(r'(f\d+): legacyNode\(type: File, _id: "(\d+)"\)', query):
                f = FILES.get(fid)
                out[alias] = {"displayName": f[0], "contentType": f[1], "sizeBytes": len(f[2]), "updatedAt": f[3],
                              "url": f"{self.origin}/files/{fid}/download?download_frd=1&verifier=v{fid}"} if f else None
            return {"data": out}
        return {"data": None, "errors": [{"message": "the test site does not know this query"}]}


if __name__ == "__main__":
    site = FakeCanvas(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(f"Fictional Canvas at {site.origin}. Unit {UNIT}. Ctrl-C stops it.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        site.close()
