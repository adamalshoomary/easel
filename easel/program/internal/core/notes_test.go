package core

import (
	"archive/zip"
	"encoding/base64"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

const (
	week1 = "3 Weeks/Week 01 - Basics.md"
	week2 = "3 Weeks/Week 02 - More.md"
)

func TestFirstRun(t *testing.T) {
	l := newLab(t)
	u := l.run(data(t, "unit"))
	l.linksWork()
	for _, r := range []string{"INDEX.md", "2 Assessments/Grades.md", "1 Course Info/Inbox.md", "1 Course Info/00 Course Info.md", week1, week2} {
		l.there(l.path(r), true)
	}
	a1 := l.path("2 Assessments", "Assignment 1*.md")
	l.has(l.read(a1), "**✓ High Distinction**", "**✓ Good**", "Expand section 2.", "Your submission") // by rating id, and by points: 5 sits in "7 to >3"
	l.there(l.path("Files", stem(a1), "Your submission", "my report.pdf"), true)
	l.there(l.path("Files", stem(a1), "Feedback", "feedback.docx"), true)
	w2 := l.read(l.path(week2))
	l.has(w2, "## My notes (Canvas)")
	l.equal(strings.Count(w2, "\n## My notes\n"), 1)
	l.has(l.read(l.path("2 Assessments", "Grades.md")), "What you need", "hides the unit total")
	l.there(l.path("Files", "Week 01", "diagram.png"), false) // images stay on Canvas
	l.equal(u.Done, true)

	before := l.notes()
	u = l.run(data(t, "unit"))
	l.none(u.result.written)
	l.none(u.result.fresh)
	for name, s := range l.notes() {
		if name != "INDEX.md" && !strings.Contains(name, "coverage") {
			l.equal(s, before[name])
		}
	}
}

func TestNoteLayout(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	allowed := set("easel", "due", "status", "score", "updated")
	for name, s := range l.notes() {
		if strings.HasPrefix(name, "Files/") || strings.Contains(name, "coverage") {
			continue
		}
		fm, body := splitFrontmatter(s)
		for _, p := range properties(fm) {
			if !allowed[p.name] {
				l.Errorf("%s has the property %s", name, p.name)
			}
		}
		l.lacks(body, "\n---\n", "View on Canvas", "In this week")
		l.equal(strings.HasPrefix(strings.TrimSpace(body), "# "), name == "INDEX.md")
	}
	l.has(l.read(l.path(week1)), "\n## On Canvas\n\n- [Welcome](https://canvas.example.edu/courses/9/pages/welcome)\n")
	l.has(l.read(l.path(".easel", "report.txt")), "does not read grading periods")

	b := data(t, "unit")
	long := "Assignment 1: " + strings.TrimSpace(strings.Repeat("A very long name for one report ", 4))
	b.Ms("assignments")[0].Set("name", long)
	l2 := newLab(t)
	l2.run(b)
	l2.has(l2.read(l2.path("2 Assessments", "Assignment 1*.md")), "**"+long+"**")
}

func TestPersonalTextSurvives(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	w := l.path(week1)
	l.write(w, l.edit(w, "updated:", "tags: [exam]\nupdated:")+"\nMy summary line.\n")
	b := data(t, "unit")
	update(item(b, 0, 0), `{"body_md": "Hello again, updated on Canvas.", "updated_at": "2026-10-01T00:00:00Z"}`)
	l.run(b)
	l.has(l.read(w), "Hello again, updated on Canvas.", "My summary line.", "tags: [exam]")
}

func TestEditedNoteIsKeptAndNotMentioned(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	w := l.path("2 Assessments", "*Assessment information.md")
	edited := l.edit(w, "Weights are on the Grades tab.", "Gen AI is allowed in Assignment 2 (email from the coordinator).")
	b := data(t, "unit")
	item(b, 2, 0).Set("body_md", "Weights changed on Canvas.")
	u := l.run(b)
	l.equal(l.read(w), edited)
	l.contains(u.result.edited, base(w))
	chat, _, _ := strings.Cut(summaryText([]*Unit{u}, 10, false), "\nNotes: ")
	l.lacks(strings.ToLower(chat), "edit")
	l.reset = true
	u = l.run(b)
	l.has(l.read(w), "Weights changed on Canvas.")
	l.has(l.read(l.path(".easel", "backups", "edited-"+today(), "2 Assessments", base(w))), "Gen AI is allowed")
	l.contains(u.result.reset, base(w))
}

func withVideos(b *Map, text string) *Map {
	item(b, 0, 0).Set("body_md", strings.ReplaceAll(text, "SITE", site))
	b.Set("student_locale", "en-AU")
	b.Set("media", newMap(
		"att:77", obj(`{"kind": "attachment", "id": "77", "title": "Lecture 1.mp4", "status": 200, "tracks": [{"id": 1, "kind": "subtitles", "locale": "en-GB"}]}`),
		"att:78", obj(`{"kind": "attachment", "id": "78", "title": "Silent clip.mp4", "status": 200, "tracks": []}`)))
	return b
}

func TestTranscripts(t *testing.T) {
	l := newLab(t)
	b := withVideos(data(t, "unit"), "Watch this.\n\n[Lecture 1.mp4](SITE/media_attachments_iframe/77?embedded=true&type=video)\n\nTRANSCRIPT:att:77\n\n"+
		"- In a list:\n  [Silent clip.mp4](SITE/media_attachments_iframe/78?embedded=true&type=video)\n  TRANSCRIPT:att:78\n"+
		"- Also listed:\n  [Lecture 1.mp4](SITE/media_attachments_iframe/77?embedded=true&type=video)\n  TRANSCRIPT:att:77\n\nThe end.")
	b.M("media").M("att:77").Ms("tracks")[0].Set("content", string(blob(t, "captions.vtt")))
	u := l.run(b)
	tr := l.path("Files", "Week 01", "Transcripts", "Lecture 1.md")
	l.has(l.read(tr), "easel: transcript", "**[0:00:01]** Welcome to week one.")
	w := l.read(l.path(week1))
	link := "Transcript: [Lecture 1](../Files/Week%2001/Transcripts/Lecture%201.md)"
	l.has(w, "\n\n"+link, "\n  "+link) // indented inside a list item
	l.lacks(w, "TRANSCRIPT:")
	l.there(l.path("Files", "Week 01", "Transcripts", "Silent clip.md"), false)
	l.has(u.Report, "no transcript on Canvas: Silent clip")
	l.has(u.Summary, "1 transcript saved")
	l.linksWork()
	l.equal(has(checkLinks(l.path()).orphans, "Files/Week 01/Transcripts/Lecture 1.md"), false)
	u = l.run(b)
	l.equal(u.result.transcripts.unchanged, 1)
	l.none(u.result.written)
	l.write(tr, l.read(tr)+"\nMy own line.\n")
	u = l.run(b)
	l.equal(u.result.transcripts.edited, []string{"Lecture 1.md"})
	l.has(l.read(tr), "My own line.")
}

func TestCoverage(t *testing.T) {
	l := newLab(t)
	b := withVideos(data(t, "unit"), "Hello. Slides: [slides](FILE:502). Figure: [image: a diagram]\n\n"+
		"[Lecture 1.mp4](SITE/media_attachments_iframe/77?type=video)\n\nTRANSCRIPT:att:77\n\n[Silent clip.mp4](SITE/media_attachments_iframe/78?type=video)\n\nTRANSCRIPT:att:78\n\n"+
		"[Lecture recording](https://echo360.net.au/lesson/1)\n\n[Quiz tool](SITE/courses/9/external_tools/retrieve?url=https%3A%2F%2Fh5p.com%2Fx)\n\nRead [the docs](https://www.python.org/doc/).")
	b.M("media").M("att:77").Ms("tracks")[0].Set("content", string(blob(t, "captions.vtt")))
	b.Set("refs", newMap(site+"/courses/9/pages/welcome", js(strings.ReplaceAll(`[
		{"kind": "file", "id": "502", "title": "slides"},
		{"kind": "image", "id": "503", "title": "a diagram", "image": "alt text", "host": ""},
		{"kind": "image", "id": "SITE/files/900/preview", "title": "", "image": "no alt text", "host": ""},
		{"kind": "image", "id": "SITE/files/901/preview", "title": "logo", "image": "decorative", "host": ""},
		{"kind": "image", "id": "SITE/equation_images/x", "title": "x^2", "image": "equation"},
		{"kind": "media", "id": "att:77", "title": "Lecture 1.mp4"},
		{"kind": "media", "id": "att:78", "title": "Silent clip.mp4"},
		{"kind": "external", "id": "https://echo360.net.au/lesson/1", "title": "Lecture recording"},
		{"kind": "lti", "id": "SITE/courses/9/external_tools/retrieve?url=https%3A%2F%2Fh5p.com%2Fx", "title": "Quiz tool"},
		{"kind": "external", "id": "https://www.python.org/doc/", "title": "the docs"}]`, "SITE", site))))
	b.Set("inbox_skipped", js(`[{"id": 12, "subject": "Group chat", "reason": "no message from teaching staff"}]`))
	b.Set("api_status", obj(`{"files": 403}`))
	b.Ms("modules")[1].push("items", obj(`{"id": 22, "type": "ExternalUrl", "title": "Padlet board", "external_url": "https://padlet.com/x/y"}`))
	u := l.run(b)
	line := "ABC101: 10 items copied, 1 transcript, 4 files, 4 links (Echo360 1, H5P 1, Padlet 1), 1 refused, 1 unsupported, 4 images and 1 Inbox thread skipped"
	l.equal(u.coverageLine, line)
	rows := l.rows()
	for k, want := range map[rowKey]string{{"image", "x^2"}: "copied", {"conversation", "Group chat"}: "skipped", {"file", "diagram.png"}: "skipped"} {
		l.equal(rows[k].S("outcome"), want)
	}
	l.has(rows[rowKey{"image", "logo"}].S("detail"), "decorative")
	l.equal(rows[rowKey{"image", "a diagram"}].S("found_in"), "Week 01 - Basics")
	l.equal(rows[rowKey{"media", "Silent clip"}].S("detail"), "no transcript on Canvas")
	l.equal(rows[rowKey{"file", "file list"}].S("detail"), "HTTP 403")
	l.equal(toJSON(u.ledger.service, -1, false), `{"Echo360": 1, "H5P": 1, "python.org": 1, "Padlet": 1}`)
	md := l.read(l.path(".easel", "coverage.md"))
	l.equal(strings.HasPrefix(md, "# Coverage: ABC101\n\n"+line+"."), true)
	l.has(md, "### Week 01 - Basics")
	l.has(u.Report, "coverage: 10 items copied")
	l.has(summaryText([]*Unit{u}, 10, false), "\n  "+line)
	was := l.read(l.path(".easel", "coverage.json"))
	l.run(b)
	l.equal(l.read(l.path(".easel", "coverage.json")), was)
}

func TestToolsQuizzesAndDates(t *testing.T) {
	l := newLab(t)
	b := data(t, "unit")
	tool := site + "/courses/9/external_tools/retrieve?display=in_rce&resource_link_lookup_uuid=abc"
	item(b, 0, 0).Set("body_md", "Watch [Embedded iframe]("+tool+") and [Lecture 3](https://echo360.net.au/lesson/9) and [the docs](https://www.python.org/).")
	b.Set("tools", newMap(tool, obj(`{"status": 200, "host": "mediahub.canvas.qut.edu.au"}`)))
	b.Set("refs", newMap(site+"/courses/9/pages/welcome", []any{newMap("kind", "lti", "id", tool, "title", "Embedded iframe")}))
	b.Ms("assignments")[0].Set("score_statistics", obj(`{"min": 8, "max": 20, "mean": 14.5}`))
	b.Ms("assignments")[1].Set("is_quiz_lti", true)
	b.Set("extra_discussions", js(`[{"id": 77, "title": "Week 3 debate", "html_url": "https://canvas.example.edu/courses/9/discussion_topics/77", "posted_at": "2026-08-01T00:00:00Z",
		"author": "Dr Tutor", "assignment_id": 104, "body_md": "Argue a side.", "attachments": [], "replies": {"status": 200, "entries": [
		{"depth": 0, "author": "Ann", "created_at": "2026-08-02T00:00:00Z", "message_md": "I say yes."}]}}]`))
	b.push("assignments", obj(`{"id": 104, "name": "Debate post", "due_at": "2026-08-10T13:59:00Z", "points_possible": 10, "grading_type": "points",
		"published": true, "submission_types": ["discussion_topic"], "html_url": "https://canvas.example.edu/courses/9/assignments/104",
		"assignment_group_id": 1, "rubric": [], "description_md": "Post once.", "discussion_id": 77, "submission": null}`))
	b.Ms("modules")[1].push("items", obj(`{"id": 23, "type": "Quiz", "title": "Week 2 quiz", "content_id": 500, "html_url": "https://canvas.example.edu/courses/9/quizzes/500",
		"quiz": {"question_count": 2, "points_possible": 2, "allowed_attempts": -1, "time_limit": null, "assignment_id": null, "quiz_type": "practice_quiz"},
		"body_md": "Try it.", "attempts": {"status": 200, "attempts": [{"id": 1, "attempt": 1, "score": 1, "points_possible": 2, "finished_at": "2026-08-05T00:00:00Z",
		"questions_status": 200, "questions": [{"name": "Q1", "text_md": "<span>Bits are binary.</span>", "answers": ["True", "False"], "correct": true},
		{"name": "Q2", "text_md": "A byte has", "answers": ["4 bits", "8 bits"], "correct": false}]}]}}`))
	b.Set("events", js(`[{"id": 5, "title": "Guest lecture", "start_at": "2026-09-10T04:00:00Z", "location": "Room 101", "description_md": "Bring questions.", "html_url": "https://canvas.example.edu/calendar?event_id=5"}]`))
	b.Set("staff", []any{})
	b.Set("api_status", obj(`{"staff": 403}`))
	l.run(b)
	l.has(l.read(l.path(week1)), "[MediaHub]("+tool+")", "[Lecture 3 (Echo360)](https://echo360.net.au/lesson/9)", "[the docs](https://www.python.org/)")
	l.has(l.read(l.path("2 Assessments", "Assignment 1*.md")), "> - Class average 14.5, from 8 to 20\n")
	l.has(l.read(l.path("2 Assessments", "Assignment 2*.md")), "New Quiz: Canvas does not let students read the questions")
	l.has(l.read(l.path("2 Assessments", "Debate post*.md")), "[Read the thread and replies](../1%20Course%20Info/Discussions%20not%20in%20any%20module.md)")
	l.has(l.read(l.path("1 Course Info", "Discussions not in any module.md")), "I say yes.", "[Assessment note](../2%20Assessments/Debate%20post")
	l.has(l.read(l.path(week2)), "### Your attempts", "**Attempt 1** · 1 / 2", "1. Bits are binary. ✓", "2. A byte has ✗", "Options: 4 bits; 8 bits", "unlimited attempts · no time limit")
	l.has(l.read(l.path("1 Course Info", "00 Course Info.md")), "## Dates", "[Guest lecture](", "Room 101", "Canvas refused the staff list (HTTP 403)")
	rows := l.rows()
	l.equal(rows[rowKey{"lti", "Embedded iframe"}].S("detail"), "MediaHub")
	l.equal(rows[rowKey{"event", "Guest lecture"}].S("outcome"), "copied")
	l.equal(rows[rowKey{"quiz", "Week 2 quiz"}].S("detail"), "description, settings and 1 attempt")
	l.has(rows[rowKey{"discussion", "Week 3 debate"}].S("detail"), "graded discussion")
	l.linksWork()
	l.none(l.run(b).result.written)
}

func TestFileText(t *testing.T) {
	l := newLab(t)
	b := data(t, "unit")
	l.blobs = map[string][]byte{"504": blob(t, "deck.pptx"), "505": blob(t, "brief.docx"), "506": []byte("bad")}
	for fid, name := range map[string]string{"504": "Week 1 lecture.pptx", "505": "Brief.docx", "506": "Broken.pptx"} {
		b.M("files").Set(fid, newMap("id", fid, "display_name", name, "size", int64(len(l.blobs[fid])), "content_type", "application/x", "updated_at", "2026-07-01T00:00:00Z"))
	}
	item(b, 0, 0).Set("body_md", "Slides: [deck](FILE:504). Brief: [brief](FILE:505). Old: [old](FILE:506).")
	u := l.run(b)
	deck := l.path("Files", "Week 01", "Slides text", "Week 1 lecture.md")
	l.has(l.read(deck), "easel: slides", "slides: 3", "## Slide 1: Welcome to IFB102")
	l.has(l.read(l.path("Files", "Week 01", "Document text", "Brief.md")), "## Assessment brief")
	l.has(l.read(l.path(week1)), "[deck](../Files/Week%2001/Week%201%20lecture.pptx) · [slide text](../Files/Week%2001/Slides%20text/Week%201%20lecture.md)",
		"[brief](../Files/Week%2001/Brief.docx) · [text](../Files/Week%2001/Document%20text/Brief.md)", "[old](../Files/Week%2001/Broken.pptx).")
	l.has(u.Report, "unreadable: Broken.pptx (BadZipFile: File is not a zip file)")
	l.has(u.Summary, "2 decks or documents as text")
	l.has(l.rows()[rowKey{"file", "Week 1 lecture.pptx"}].S("detail"), "saved; slide text saved, ")
	l.has(l.rows()[rowKey{"file", "Broken.pptx"}].S("detail"), "saved; text unreadable: BadZipFile")
	l.linksWork()
	u = l.run(b)
	l.equal(u.result.texts.unchanged, 2)
	l.none(u.result.written)
	l.write(deck, l.read(deck)+"\nMy own line.\n")
	l.equal(l.run(b).result.texts.edited, []string{"Week 1 lecture.md"})
}

func answer(status, annotations string, withPDF bool) *Map {
	r := newMap("key", "7001-601", "status", status)
	if annotations != "" {
		r.Set("annotations", js(annotations))
	}
	if withPDF {
		r.Set("pdf", base64.StdEncoding.EncodeToString(pdf))
	}
	return newMap("results", []any{r})
}

func TestFeedback(t *testing.T) {
	l := newLab(t)
	cite := `[{"id": "a1", "type": "text", "page": 0, "author": "Dr Tutor", "contents": "Cite this."}, {"id": "a2", "type": "commentReply", "page": 0, "contents": "And this.", "inreplyto": "a1"}]`
	good := answer("ok", cite, true)
	l.feedback(data(t, "unit"), good)
	a1 := l.path("2 Assessments", "Assignment 1*.md")
	l.has(l.read(a1), `Page 1 · comment by Dr Tutor: "Cite this." / "And this."`)
	l.equal(l.read(l.path("Files", stem(a1), "Feedback", "my report (annotated).pdf")), string(pdf))
	l.linksWork()

	keys := func() []string { _, k := l.unit().planUnit(data(t, "unit")); return k }
	record := func(set func(e *Map)) {
		l.setManifest(func(m *Map) { set(m.M("feedback").M("7001-601")) })
	}
	Now = time.Date(2026, 12, 22, 5, 30, 0, 0, time.UTC).In(time.Local) // the mark is old, so the timed recheck does not apply
	l.none(keys())
	record(func(e *Map) { e.Set("attempted_at", ago(25*time.Hour)); e.Set("status", "merge timed out") })
	l.equal(keys(), []string{"7001-601"}) // a check that failed a day ago is tried again, whatever the age of the mark
	u := l.feedback(data(t, "unit"), answer("annotations HTTP 503", "", false))
	l.has(l.read(a1), "Cite this.") // the last good copy stays
	l.has(u.Summary, "annotated feedback for Assignment 1: Report [Individual] (annotations HTTP 503): the last good copy is kept")
	e := l.manifest().M("feedback").M("7001-601")
	l.equal(e.S("status"), "annotations HTTP 503")
	l.equal(len(e.L("annotations")), 2)
	l.none(keys()) // just tried: not again within 20 hours
	record(func(e *Map) { e.Set("attempted_at", ago(25*time.Hour)) })
	u = l.feedback(data(t, "unit"), good) // a good check a day later clears the failure
	l.equal(l.manifest().M("feedback").M("7001-601").S("status"), "ok")
	l.none(u.incomplete)
}

// ---- folders from easel's predecessor

func oldFolder(l *lab, files map[string]string, manifest *Map) string {
	T := filepath.Join(l.root, "ABC101 Test Unit")
	for _, d := range managed {
		os.MkdirAll(filepath.Join(T, d), 0o777)
	}
	for name, s := range files {
		l.write(filepath.Join(T, name), s)
	}
	l.write(filepath.Join(T, ".canvas-manifest.json"), toJSON(manifest, -1, false))
	return T
}

const oldWeek = "---\nsource_folder: Week 1: Basics\npages: 1\nscraped: 2026-10-01\n---\n\n# Week 01 - Basics\n\nold text\n"

func TestOldFolderMigratesWithBackup(t *testing.T) {
	l := newLab(t)
	list := "---\nsource_folder: Assignments\npages: 1\nscraped: 2026-10-01\n---\n\n# Assignments\n\nold\n"
	m := obj(`{"version": 3, "canvas": "https://canvas.example.edu", "course_id": 9, "scraped": "2026-10-01",
		"notes": [{"key": "Week 01", "path": "3 Weeks/Week 01 - Basics.md", "module_ids": [1]}, {"key": "assignments", "path": "2 Assessments/Assignments.md", "module_ids": []}],
		"files": [{"id": "502", "name": "Week 1 slides (final).pdf", "path": "Files/Week 01/Week 1 slides (final).pdf", "size": 12}],
		"assignments": [{"id": 101, "name": "A1", "graded": false}], "announcements": []}`)
	m.Ms("notes")[0].Set("sha", rawSHA(oldWeek))
	m.Ms("notes")[1].Set("sha", rawSHA(list))
	T := oldFolder(l, map[string]string{week1: oldWeek, "2 Assessments/Assignments.md": list, "Files/Week 01/Week 1 slides (final).pdf": "yyyyyyyyyyyy", "my own note.md": "mine"}, m)
	u := l.run(data(t, "unit"))
	l.has(u.result.backup, "v3-notes-")
	l.there(filepath.Join(T, "2 Assessments", "Assignments.md"), false)
	l.there(filepath.Join(T, ".canvas-manifest.json"), false)
	l.there(filepath.Join(T, ".easel", "manifest.json"), true)
	l.has(l.read(filepath.Join(T, week1)), "Hello.")
	l.equal(l.read(filepath.Join(T, "my own note.md")), "mine")
	l.has(u.Summary, "marks released")
}

func TestOldEditSurvivesRepeatRuns(t *testing.T) {
	l := newLab(t)
	edited := strings.Replace(oldWeek, "old text", "old text\n\n> [!warning] Gen AI\n> Gen AI is allowed in Assignment 2.", 1)
	m := obj(`{"version": 3, "canvas": "https://canvas.example.edu", "course_id": 9, "notes": [{"key": "Week 01", "path": "3 Weeks/Week 01 - Basics.md", "module_ids": [1]}], "files": []}`)
	m.Ms("notes")[0].Set("sha", rawSHA(oldWeek))
	T := oldFolder(l, map[string]string{week1: edited}, m)
	day := time.Now().Add(-24 * time.Hour)
	os.Chtimes(filepath.Join(T, week1), day, day)
	for range 3 {
		u := l.run(data(t, "unit"))
		l.equal(l.read(filepath.Join(T, week1)), edited)
		l.contains(u.result.edited, base(week1))
	}
	l.equal(l.entry("Week 01").T("edited"), true)
}

// ---- what easel never touches

func TestRemovedModuleKeepsPersonalNotes(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	w1, w2 := l.path(week1), l.path(week2)
	l.write(w1, l.read(w1)+"\nMy own week 1 thoughts.\n")
	old := time.Now().Add(-240 * time.Hour)
	os.Chtimes(w2, old, old) // an old time of last change proves nothing either way
	b := data(t, "unit")
	b.Set("modules", b.L("modules")[2:]) // both week modules leave Canvas
	u := l.run(b)
	l.has(l.read(w1), "My own week 1 thoughts.")
	l.contains(u.result.keptRemoved, base(w1))
	l.there(w2, false) // exactly what easel wrote: removed after a verified backup
	l.contains(u.result.removed, base(w2))
	z, err := zip.OpenReader(u.result.removedBackup)
	if err != nil {
		t.Fatal(err)
	}
	defer z.Close()
	l.equal(len(z.File), 1)
	l.equal(z.File[0].Name, week2)
	f, _ := z.File[0].Open()
	s, _ := io.ReadAll(f)
	l.has(string(s), "A Canvas page called My notes.")
	l.has(u.Report, "notes left in place", "removed-notes")
	l.run(data(t, "unit")) // a note with a property of the student's own also stays
	l.edit(w2, "updated:", "tags: [keep]\nupdated:")
	u = l.run(b)
	l.there(w2, true)
	l.contains(u.result.keptRemoved, base(w2))
	l.equal(u.checks.personal, 0)
}

func marked2(b *Map) *Map {
	b.Ms("assignments")[1].Set("submission", obj(`{"id": 7002, "workflow_state": "graded", "score": 30, "files": [], "comments": []}`))
	return b
}

func TestStudentsOwnIndex(t *testing.T) {
	l := newLab(t)
	T := filepath.Join(l.root, "ABC101 Test Unit")
	own := "# My own index\n\nMine.\n"
	l.write(filepath.Join(T, "INDEX.md"), own)
	u := l.run(data(t, "unit"))
	idx := filepath.Join(T, "easel INDEX.md")
	l.equal(l.read(filepath.Join(T, "INDEX.md")), own)
	l.equal(u.result.ownIndex, true)
	l.has(u.Report, "easel INDEX.md")
	l.linksWork()
	l.equal(u.checks.userChanged, 0)
	l.write(idx, l.edit(idx, "updated:", "cssclasses: [wide]\nupdated:")+"\nIndex thoughts.\n")
	b := marked2(data(t, "unit"))
	l.run(b)
	l.has(l.read(idx), "Index thoughts.", "cssclasses: [wide]", "30 / 40")
	l.equal(l.read(filepath.Join(T, "INDEX.md")), own)
	l.edit(idx, "30 / 40", "30 / 40 (checked)") // an index that the student edited outside My notes stays theirs
	u = l.run(b)
	l.has(l.read(idx), "30 / 40 (checked)")
	l.contains(u.result.edited, "easel INDEX.md")
}

func TestIndexWithNoRecordIsStillEasels(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	l.setManifest(func(m *Map) { // as 4.4.0 left it
		var keep []any
		for _, n := range m.Ms("notes") {
			if n.S("key") != "index" {
				keep = append(keep, n)
			}
		}
		m.Set("notes", keep)
	})
	l.run(marked2(data(t, "unit")))
	l.has(l.read(l.path("INDEX.md")), "30 / 40")
	l.there(l.path("easel INDEX.md"), false)
}

func TestChangedFileWithTheSameSize(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	f := l.path("Files", "Week 01", "Week 1 slides (final).pdf")
	b := data(t, "unit")
	meta := b.M("files").M("502")
	meta.Set("updated_at", "2026-09-01T00:00:00Z") // same size, new revision
	l.blobs["502"] = []byte("yyyyyyyyyy")
	u := l.run(b)
	l.equal(l.read(f), "yyyyyyyyyy")
	l.has(u.Report, "file changed on Canvas, replaced")
	l.equal(l.file("502").S("sha"), fileSHA(f))
	l.equal(l.file("502").S("updated_at"), "2026-09-01T00:00:00Z")
	mine := "my notes in the margin" // the same revision again: nothing downloads, the student's edit is theirs
	l.write(f, mine)
	u = l.run(b)
	l.equal(l.read(f), mine)
	l.equal(u.plan.files.byID["502"].action, "reuse")
	meta.Set("updated_at", "2026-10-01T00:00:00Z") // a new revision while the local copy is edited: it lands beside it
	l.blobs["502"] = []byte("zzzzzzzzzz")
	u = l.run(b)
	l.equal(l.read(f), mine)
	l.equal(l.read(l.path("Files", "Week 01", "Week 1 slides (final) (Canvas "+today()+").pdf")), "zzzzzzzzzz")
	link := "%28Canvas%20" + today() + "%29.pdf"
	l.has(l.read(l.path(week1)), link)
	l.has(u.Report, "your edited copy is kept")
	l.linksWork()
	meta.Set("updated_at", "2026-10-05T00:00:00Z") // a failed download leaves the old copy linked and the record ready to retry
	u = l.unit()
	need, _ := u.planUnit(clone(b))
	l.equal(need, []string{"502"})
	u.failed.Set("502", "503")
	u.finalize(false)
	l.has(l.read(l.path(week1)), link)
	l.has(u.Report, "did not download; the old copy stays linked")
	l.equal(l.file("502").S("updated_at"), "2026-10-01T00:00:00Z")
}

func TestOpenedOwnFilesAreNotDownloadedAgain(t *testing.T) {
	l := newLab(t)
	b := data(t, "unit")
	b.M("files").Set("603", obj(`{"id": "603", "display_name": "extension form.pdf", "size": 10, "content_type": "application/pdf", "updated_at": "2026-09-02T00:00:00Z", "role": "inbox"}`))
	b.Ms("inbox")[0].Ms("messages")[0].Set("attachments", []any{"603"})
	l.run(b)
	for _, fid := range []string{"601", "602", "603", "502"} { // the document viewer opened three; a course file got a new revision
		b.M("files").M(fid).Set("updated_at", "2026-10-19T08:39:02Z")
	}
	l.blobs["502"] = []byte("yyyyyyyyyy")
	u := l.run(b)
	l.equal(u.plan.need(), []string{"502"})
	l.equal(strings.Count(u.Report, "file changed on Canvas"), 1)
	l.none(l.run(b).plan.need())
	b.M("files").M("601").Set("size", int64(len(pdf)+1)) // a different size is still a new file, whatever its kind
	l.blobs["601"] = append(append([]byte{}, pdf...), '\n')
	l.equal(l.run(b).plan.need(), []string{"601"})
	l.linksWork()
}

func TestCourseIdentityNeedsSiteAndID(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	T := l.path()
	other := data(t, "unit")
	other.Set("origin", "https://canvas.other.edu")
	refused := func() {
		l.Helper()
		if guard(func() { newUnit("ABC101", T, l.root).planUnit(clone(other)) }) == nil {
			l.Error("easel took data from another Canvas site")
		}
	}
	setOrigin("https://canvas.other.edu", nil)
	l.equal(originMismatch(newUnit("ABC101", T, l.root)), "canvas.example.edu")
	refused()
	setOrigin(site, nil)
	refused() // data from another site, same course id
	T2 := filepath.Join(l.root, "other", "ABC101 Other Site")
	l.write(filepath.Join(T2, ".easel", "manifest.json"), `{"version": 4, "canvas": "https://canvas.other.edu", "course_id": 9, "notes": [], "files": []}`)
	l.equal(findTarget(l.root, "ABC101", "canvas.other.edu"), T2)
	l.equal(findTarget(l.root, "ABC101", "canvas.example.edu"), T)
	setOrigin("127.0.0.1:8080/x", nil)
	l.equal(base(filepath.Dir(bundlePath("abc101"))), "127.0.0.1_8080") // Windows refuses a colon in a folder name
}

// ---- week names, and edits by section

const (
	w11     = "Week 11 - Application Programming Interfaces I.md"
	w12     = "Week 12 - Application Programming Interface II.md"
	w12Copy = "Week 12 - Application Programming Interface II (2).md"
)

func pageItem(n int, title, body string) *Map {
	slug := strings.ReplaceAll(strings.ToLower(title), " ", "-")
	return newMap("id", int64(n), "type", "Page", "title", title, "page_url", slug, "html_url", site+"/courses/9/pages/"+slug, "body_md", body, "updated_at", "2026-07-01T00:00:00Z")
}

func module(n int, name string, items ...any) *Map {
	return newMap("id", int64(n), "name", name, "position", int64(n), "items", items)
}

// apiWeeks holds two weeks whose names are 0.949 alike.
func apiWeeks(t *testing.T, eleven bool) *Map {
	b := data(t, "unit")
	if eleven {
		b.push("modules", module(11, "Week 11: Application Programming Interfaces I", pageItem(1101, "APIs part one", "REST basics.")))
	}
	b.push("modules", module(12, "Week 12 - Application Programming Interface II", pageItem(1201, "APIs part two", "GraphQL basics.")))
	return b
}

func threePages(t *testing.T, name, a, b, c string) *Map {
	u := data(t, "unit")
	u.L("modules")[0] = module(1, name, pageItem(11, "Alpha", a), pageItem(12, "Beta", b), pageItem(13, "Gamma", c))
	return u
}

func (l *lab) addNotes(p, line, prop string) {
	if prop != "" {
		l.edit(p, "updated:", prop+"\nupdated:")
	}
	l.write(p, strings.TrimRight(l.read(p), "\n")+"\n\n"+line+"\n")
}

func (l *lab) move(from, to string) {
	l.Helper()
	if err := os.Rename(l.path("3 Weeks", from), l.path("3 Weeks", to)); err != nil {
		l.Fatal(err)
	}
}

func (l *lab) refresh() {
	l.Helper()
	if _, err := Refresh([]string{"ABC101"}, l.root, false); err != nil {
		l.Fatal(err)
	}
}

func TestNewWeekTakesItsOwnName(t *testing.T) {
	l := newLab(t)
	l.run(apiWeeks(t, false))
	l.addNotes(l.path("3 Weeks", w12), "Week 12 notes.", "")
	u := l.run(apiWeeks(t, true))
	l.has(l.read(l.path("3 Weeks", w11)), "REST basics.")
	l.has(l.read(l.path("3 Weeks", w12)), "GraphQL basics.", "Week 12 notes.")
	l.there(l.path("3 Weeks", w12Copy), false)
	l.equal(l.entry("Week 12").S("path"), "3 Weeks/"+w12)
	l.equal(l.entry("Week 11").S("path"), "3 Weeks/"+w11)
	l.equal(u.checks.linksBad, 0)
}

// swapped leaves Week 11 in the Week 12 file and Week 12 in "(2)", as an earlier version did.
func swapped(l *lab, also func(eleven, twelve *Map)) {
	l.move(w12, w12Copy)
	l.move(w11, w12)
	l.setManifest(func(m *Map) {
		var e, z *Map
		for _, n := range m.Ms("notes") {
			switch n.S("key") {
			case "Week 11":
				n.Set("path", "3 Weeks/"+w12)
				e = n
			case "Week 12":
				n.Set("path", "3 Weeks/"+w12Copy)
				z = n
			}
		}
		also(e, z)
	})
}

func TestSwappedWeeksHealAtRefresh(t *testing.T) {
	l := newLab(t)
	l.run(apiWeeks(t, true))
	l.save(apiWeeks(t, true))
	swapped(l, func(_, _ *Map) {})
	l.addNotes(l.path("3 Weeks", w12), "REST notes.", "tags: [w11]")
	l.addNotes(l.path("3 Weeks", w12Copy), "GraphQL notes.", "tags: [w12]")
	l.refresh()
	l.has(l.read(l.path("3 Weeks", w11)), "REST basics.", "REST notes.", "tags: [w11]")
	l.has(l.read(l.path("3 Weeks", w12)), "GraphQL basics.", "GraphQL notes.", "tags: [w12]")
	l.there(l.path("3 Weeks", w12Copy), false)
	l.equal(l.entry("Week 11").S("path"), "3 Weeks/"+w11)
	l.has(l.read(l.path(".easel", "report.txt")), "notes renamed:", " ok / 0 broken")
	before := l.notes()
	l.refresh()
	l.equal(l.notes()["3 Weeks/"+w11], before["3 Weeks/"+w11])
	l.equal(l.notes()["3 Weeks/"+w12], before["3 Weeks/"+w12])
}

func TestTwoNotesSwapNames(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	one, two := base(week1), base(week2)
	l.addNotes(l.path(week1), "Notes for week one.", "")
	l.addNotes(l.path(week2), "Notes for week two.", "")
	l.move(one, "swap.tmp")
	l.move(two, one)
	l.move("swap.tmp", two)
	l.setManifest(func(m *Map) {
		for _, n := range m.Ms("notes") {
			if n.S("key") == "Week 01" {
				n.Set("path", week2)
			} else if n.S("key") == "Week 02" {
				n.Set("path", week1)
			}
		}
	})
	u := l.run(data(t, "unit"))
	l.has(l.read(l.path(week1)), "Notes for week one.", "Hello.")
	l.has(l.read(l.path(week2)), "Notes for week two.", "A Canvas page called My notes.")
	l.equal(len(list(l.path("3 Weeks"))), 2)
	l.equal(u.result.renamed, 2)
}

func TestRenamedEditedNoteStaysEdited(t *testing.T) {
	l := newLab(t)
	l.run(apiWeeks(t, true))
	l.save(apiWeeks(t, true))
	var was any
	swapped(l, func(eleven, twelve *Map) { // Week 12 was edited before easel kept a record for each section
		eleven.Set("edited", true)
		twelve.Set("edited", true)
		twelve.Del("parts")
		was = twelve.Get("sha")
	})
	eleven := l.edit(l.path("3 Weeks", w12), "REST basics.", "REST basics. Exam: know the verbs.")
	twelve := l.edit(l.path("3 Weeks", w12Copy), "GraphQL basics.", "GraphQL, as the tutor said.")
	l.refresh()
	l.equal(l.read(l.path("3 Weeks", w11)), eleven)
	l.equal(l.read(l.path("3 Weeks", w12)), twelve)
	e, z := l.entry("Week 11"), l.entry("Week 12")
	l.equal([]any{e.T("edited"), e.T("parts"), z.T("edited"), z.Has("parts"), z.Get("sha")}, []any{true, true, true, false, was})
}

func sectionOf(s, heading string) string {
	at := strings.Index(s, heading+"\n")
	if next := strings.Index(s[at+1:], "\n## "); next >= 0 {
		return s[at : at+next+2]
	}
	return s[at:]
}

func TestSectionsUpdateAroundAnEdit(t *testing.T) {
	l := newLab(t)
	l.run(threePages(t, "Week 1: Basics", "Alpha text.", "Beta text.", "Gamma text."))
	w := l.path(week1)
	top := "\nRead before the tutorial.\n\n## Alpha\n"
	s := l.edit(w, "\n## Alpha\n", top, "Beta text.", "Beta text.\n\n> [!warning] Gen AI\n> Allowed in A2 (email from the coordinator).", "updated:", "tags: [exam]\nupdated:")
	b := threePages(t, "Week 1: Basics", "Alpha changed on Canvas.", "Beta changed on Canvas.", "Gamma text.")
	u := l.run(b)
	out := l.read(w)
	l.has(out, "Alpha changed on Canvas.", top, "tags: [exam]")
	l.lacks(out, "Beta changed on Canvas.")
	l.equal(sectionOf(out, "## Beta"), sectionOf(s, "## Beta"))
	l.contains(u.result.edited, base(w))
	l.equal(u.result.clash.lists, map[string][]string{base(w): {"Beta"}})
	l.has(u.Report, "sections you edited that also changed on Canvas", "  "+base(w)+": Beta")
	l.lacks(strings.ToLower(u.Summary), "edit")
	u = l.run(b) // the same Canvas data again changes nothing and names no section
	l.equal(l.read(w), out)
	l.equal(len(u.result.clash.names), 0)
	l.equal(l.entry("Week 01").T("edited"), true)
}

func TestEditsAroundSections(t *testing.T) {
	l := newLab(t)
	name := "Week 1: Basics"
	l.run(threePages(t, name, "Alpha text.", "Beta text.", "Gamma text."))
	w := l.path(week1)
	first := l.read(w)
	l.edit(w, "## Alpha\n", "My summary of the week.\n\n## Alpha\n")
	u := l.run(threePages(t, "Week 1: Basics renamed", "Alpha text.", "Beta text.", "Gamma changed on Canvas."))
	l.has(l.read(w), "---\n\nMy summary of the week.\n\n## Alpha\n", "Gamma changed on Canvas.")
	l.lacks(l.read(w), "Basics renamed")
	l.equal(u.result.clash.lists, map[string][]string{base(w): {"the text before the first heading"}})

	// a section that the student removed stays away, and one that they added stays in its place
	l = newLab(t)
	l.run(threePages(t, name, "Alpha text.", "Beta text.", "Gamma text."))
	w = l.path(week1)
	l.edit(w, sectionOf(first, "## Gamma"), "", "Alpha text.", "Alpha text.\n\n## My own heading\n\nMy own text.")
	b := threePages(t, name, "Alpha text.", "Beta changed on Canvas.", "Gamma text.")
	b.Ms("modules")[0].push("items", pageItem(14, "Delta", "Delta is new."))
	l.run(b)
	out := l.read(w)
	l.lacks(out, "Gamma text.")
	l.has(out, "Beta changed on Canvas.", "Delta is new.", "## My own heading\n\nMy own text.\n")
	l.equal(strings.Index(out, "## My own heading") < strings.Index(out, "## Beta"), true)

	// a property of the student's own never freezes a section
	l = newLab(t)
	l.run(threePages(t, name, "Alpha text.", "Beta text.", "Gamma text."))
	w = l.path(week1)
	l.edit(w, "updated:", "status_mine: reading\nupdated:")
	u = l.run(threePages(t, name, "Alpha changed on Canvas.", "Beta changed on Canvas.", "Gamma text."))
	l.has(l.read(w), "Alpha changed on Canvas.", "Beta changed on Canvas.", "status_mine: reading")
	l.none(u.result.edited)
}

// noSections takes the section records out, as a version before 5.1.0 left the record.
func (l *lab) noSections(edited string) {
	l.setManifest(func(m *Map) {
		for _, n := range m.Ms("notes") {
			n.Del("parts")
			if n.S("key") == edited {
				n.Set("edited", true)
			}
		}
	})
}

func TestNoteEditedBeforeSectionRecordsStaysWhole(t *testing.T) {
	l := newLab(t)
	l.run(threePages(t, "Week 1: Basics", "Alpha text.", "Beta text.", "Gamma text."))
	w := l.path(week1)
	edited := l.edit(w, "Beta text.", "Beta text, with my correction.")
	l.noSections("Week 01")
	b := threePages(t, "Week 1: Basics", "Alpha changed on Canvas.", "Beta text.", "Gamma text.")
	u := l.run(b)
	l.equal(l.read(w), edited)
	l.equal(u.result.whole.lists, map[string][]string{base(w): {"Alpha", "Beta"}})
	l.has(u.Report, "kept whole as you edited them", "  "+base(w)+" differs from Canvas in: Alpha; Beta")
	l.equal(l.entry("Week 01").Has("parts"), false)
	l.reset = true // --reset-edited writes the Canvas version and starts the section record
	l.run(b)
	l.has(l.read(w), "Beta text.")
	l.equal([]bool{l.entry("Week 01").T("parts"), l.entry("Week 01").T("edited")}, []bool{true, false})
}

func TestRewrittenLinksAreNoEdit(t *testing.T) {
	l := newLab(t)
	b := data(t, "unit")
	l.run(b)
	w := l.path(week1)
	first := l.read(w)
	// Obsidian moved the folder and wrote each link as the bare file name.
	moved := regexp.MustCompile(`\]\(\.\./Files/(?:[^)/]+/)*([^)/]+)\)`).ReplaceAllString(first, "](${1})")
	l.equal(moved != first, true)
	l.write(w, moved)
	l.noSections("Week 01")
	for range 2 {
		u := l.run(b)
		l.equal(l.read(w), first)
		l.none(u.result.edited)
		l.equal(l.entry("Week 01").T("parts"), true)
		l.write(w, moved)
	}
	mine := strings.Replace(moved, "Hello.", "Hello. My tutor says this is examinable.", 1)
	l.write(w, mine)
	l.noSections("")
	u := l.run(b)
	l.equal(l.read(w), mine)
	l.equal(u.result.whole.has(base(w)), true)
}

func TestOldLayoutUpdatesAroundAnEdit(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	w := l.path(week1)
	link := "*[View on Canvas](https://canvas.example.edu/courses/9/pages/welcome)*"
	old := "# Week 01 - Basics\n\n> [!abstract] In this week\n> - Welcome\n\n## Welcome\n" + link + "\n\n---\n\nOld text.\n\n---\n\n## Gone\n\nOld item.\n"
	for _, mine := range []string{"Old text.", "Old text.\n\nMy own line."} {
		l.setManifest(func(m *Map) {
			for _, n := range m.Ms("notes") {
				if n.S("path") == week1 {
					n.Set("sha", sha(old))
					n.Set("parts", sectionRecord(old))
					n.Del("edited")
				}
			}
		})
		l.write(w, "---\neasel: week\nunit: ABC101\nweek: 1\nupdated: 2026-01-01\nmood: good\n---\n\n"+strings.Replace(old, "Old text.", mine, 1)+"\n"+myNotes+"\n\nKeep me.\n")
		l.run(data(t, "unit"))
		out := l.read(w)
		l.has(out, "Keep me.", "mood: good", "## On Canvas")
		l.lacks(out, "week: 1", "In this week", "Old item.")
		l.equal(strings.Contains(out, "## Welcome\n"+link+"\n\n---\n\n"+mine), mine != "Old text.")
	}
}

func TestLastUpdateLineAfterFeedback(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	good := answer("ok", `[{"id": "a1", "type": "text", "page": 0, "author": "Dr Tutor", "contents": "Cite this."}]`, true)
	u := l.feedback(data(t, "unit"), good) // the run writes the index twice, and its first write is no student's edit
	idx := l.path("INDEX.md")
	l.has(l.read(idx), today()+": annotated feedback saved for Assignment 1: Report [Individual]")
	l.none(u.result.edited)
	l.equal(l.entry("index").T("edited"), false)
	// 5.1.0 left such a line behind as an edit: easel repairs it once, after a copy.
	stuck := "- 2026-11-01: no changes on Canvas\n"
	s := l.read(idx)
	at := strings.Index(s, "- "+today())
	l.write(idx, s[:at]+stuck+s[at+strings.IndexByte(s[at:], '\n')+1:])
	l.setManifest(func(m *Map) {
		m.Set("easel", "5.1.0")
		for _, n := range m.Ms("notes") {
			if n.S("key") == "index" {
				n.Set("edited", true)
			}
		}
	})
	u = l.run(data(t, "unit"))
	l.lacks(l.read(idx), stuck)
	l.none(u.result.edited)
	l.has(l.read(l.path(".easel", "backups", "edited-"+today(), "INDEX.md")), stuck)
	mine := l.edit(idx, "## Last update\n\n", "## Last update\n\nMy own line.\n\n") // a real edit stays
	u = l.feedback(data(t, "unit"), good)
	l.equal(l.read(idx), mine)
	l.contains(u.result.edited, "INDEX.md")
}
