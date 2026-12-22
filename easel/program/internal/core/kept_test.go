package core

import (
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

// ---- a failed Canvas read keeps the last good data and says so

func failedSubmissions(t *testing.T) *Map {
	b := data(t, "unit")
	b.Set("api_status", obj(`{"submissions": 503}`))
	for _, a := range b.Ms("assignments") {
		a.Set("submission", nil)
	}
	b.Set("feedback_candidates", []any{})
	b.M("files").Del("601")
	b.M("files").Del("602")
	return b
}

func TestFailedSubmissionsKeepMarks(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	l.save(data(t, "unit"))
	a1 := l.path("2 Assessments", "Assignment 1*.md")
	u := l.run(failedSubmissions(t))
	l.has(l.read(a1), "> [!success] 15 / 20 (75%)\n", "Expand section 2.", "**✓ High Distinction**")
	l.has(l.read(l.path("2 Assessments", "Grades.md")), "80%")
	l.has(u.Summary, "INCOMPLETE", "your submissions and marks (HTTP 503): kept from")
	l.has(u.Report, "INCOMPLETE:")
	l.there(l.path("Files", stem(a1), "Your submission", "my report.pdf"), true)
	r := l.rows()[rowKey{"submission", "your submissions"}]
	l.equal(r.S("outcome"), "copied")
	l.has(r.S("detail"), "kept from")
	l.has(summaryText([]*Unit{u}, 10, false), "INCOMPLETE", "the update is incomplete, run easel again later")
	l.linksWork()
}

func TestFailedSubmissionsWithNothingEarlierFreezeNotes(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit")) // no saved data: as on a new computer
	before := l.notes()
	a1 := l.path("2 Assessments", "Assignment 1*.md")
	u := l.run(failedSubmissions(t))
	for _, n := range []string{"2 Assessments/" + base(a1), "2 Assessments/Grades.md", "INDEX.md"} {
		l.equal(l.notes()[n], before[n])
		l.contains(u.result.frozen, base(n))
	}
	l.has(u.Summary, "nothing earlier to keep")
	for _, n := range l.manifest().Ms("notes") {
		l.equal(n.T("sha"), true)
	}
	u = l.run(data(t, "unit")) // the next good run writes them again
	l.none(u.incomplete)
	l.none(u.result.written)
}

// homePage is QUT's shape: Canvas refuses the page list, and the course home page is the one page outside the modules.
func homePage(t *testing.T, there bool, pages, front int) *Map {
	b := data(t, "unit")
	if there {
		b.Set("extra_pages", js(`[{"page_url": "homepage", "title": "Homepage", "updated_at": "2026-07-01T00:00:00Z", "front_page": true,
			"body_md": "Welcome to the unit. See [the template](FILE:501).", "locked": false, "lock_explanation": null}]`))
	}
	b.Set("api_status", newMap("pages", int64(pages), "front_page", int64(front)))
	return b
}

func TestFailedHomePageKeepsItsNote(t *testing.T) {
	l := newLab(t)
	good := homePage(t, true, 404, 200)
	l.run(good)
	l.save(good)
	note := l.path("1 Course Info", "Pages not in any module.md")
	before := l.read(note)
	l.has(before, "Welcome to the unit.")
	u := l.run(homePage(t, false, 0, 0))
	l.equal(l.read(note), before)
	l.has(u.Summary, "the course home page (the network failed): kept from")
	l.lacks(u.Summary, "the page list") // Canvas refused the list last time: nothing to keep
	l.equal(u.bundle.M("api_status").Get("pages"), int64(404))
	l.none(u.result.removed)
	b := homePage(t, true, 404, 200) // a page that failed on its own keeps its last good copy too
	b.L("extra_pages")[0] = obj(`{"page_url": "homepage", "title": "Homepage", "status": 503, "locked": true}`)
	u = l.run(b)
	l.equal(l.read(note), before)
	l.has(u.Summary, "1 item did not load today: kept from")
}

func TestNoteWithNothingEarlierIsNeverRemoved(t *testing.T) {
	l := newLab(t)
	l.run(homePage(t, true, 404, 200))
	note := l.path("1 Course Info", "Pages not in any module.md")
	before := l.read(note)
	u := l.run(homePage(t, false, 0, 0))
	l.equal(l.read(note), before)
	l.contains(u.result.frozen, base(note))
	l.has(u.Summary, "nothing earlier to keep")
	l.has(toJSON(l.manifest().Get("notes"), -1, false), "1 Course Info/Pages not in any module.md")
	u = l.run(homePage(t, true, 404, 200))
	l.none(u.incomplete)
	l.equal(l.read(note), before)
	u = l.run(homePage(t, false, 404, 404)) // a home page that Canvas no longer has removes the note
	l.there(note, false)
	l.contains(u.result.removed, base(note))
}

func TestFailedPageAndCutOffList(t *testing.T) {
	l := newLab(t)
	l.run(data(t, "unit"))
	l.save(data(t, "unit"))
	b := data(t, "unit")
	b.Ms("modules")[0].L("items")[0] = obj(`{"id": 11, "type": "Page", "title": "Welcome", "page_url": "welcome", "html_url": "https://canvas.example.edu/courses/9/pages/welcome", "status": 503, "locked": true}`)
	b.Set("announcements", []any{})
	b.Set("api_status", obj(`{"announcements": "incomplete", "pages": 403}`))
	u := l.run(b)
	l.has(l.read(l.path(week1)), "Hello. Slides:")
	l.lacks(l.read(l.path(week1)), "HTTP 503")
	l.has(l.read(l.path("1 Course Info", "Announcements.md")), "Hi all.")
	l.has(u.Summary, "the announcements (the list was cut off): kept from", "1 item did not load today: kept from")
	l.lacks(u.Summary, "page list") // 403 is Canvas's answer, not a failure
	rows := l.rows()
	l.equal(rows[rowKey{"page", "Welcome"}].S("outcome"), "copied")
	l.has(rows[rowKey{"page", "Welcome"}].S("detail"), "kept from")
	l.equal(rows[rowKey{"page", "page list"}].S("outcome"), "refused")
	l.none(u.result.written)
	must(disk.Remove(bundlePath("ABC101"))) // no saved data and a failed page: the week note stays as it was
	u = l.run(b)
	l.has(l.read(l.path(week1)), "Hello. Slides:")
	l.contains(u.result.frozen, base(week1))
}

// ---- repeat runs read only what changed

// changedRead is what the browser sends for the same Canvas when some pages kept their times: no text, no links and no
// word count for them, and the video that it did not ask about again.
func changedRead(full *Map, unchanged ...string) *Map {
	b := clone(full)
	by := b.M("coverage").M("by")
	for _, m := range b.Ms("modules") {
		for i, it := range m.Ms("items") {
			if slug := it.S("page_url"); slug != "" && has(unchanged, slug) {
				m.L("items")[i] = newMap("id", it.Get("id"), "type", "Page", "title", it.Get("title"), "page_url", slug, "html_url", it.Get("html_url"), "reused", true)
				b.M("refs").Del(site + "/courses/9/pages/" + slug)
				by.Del(site + "/courses/9/pages/" + slug)
			}
		}
	}
	for _, k := range b.M("media").Keys() {
		b.M("media").Set(k, newMap("reused", true, "title", b.M("media").M(k).Get("title")))
	}
	b.Set("check", obj(`{"mode": "changed", "reason": null}`))
	return b
}

func fullRead(t *testing.T, name string) *Map {
	b := data(t, name)
	b.Set("scraped_at", ago(2*time.Hour))
	return b
}

func TestUnchangedPagesComeFromTheLastRun(t *testing.T) {
	a := fullRead(t, "full-read")
	b := clone(a) // Canvas later: one page edited, one new page in Week 2, a mark for Assignment 2
	update(item(b, 2, 0), `{"body_md": "Weights are on the Grades tab. The exam is now 40%.", "updated_at": "2026-10-19T05:00:00Z"}`)
	b.Ms("modules")[1].push("items", pageItem(22, "Extra reading", "Read chapter 3."))
	b.Ms("assignments")[1].Set("submission", obj(`{"id": 7002, "workflow_state": "graded", "submitted_at": "2026-10-10T00:00:00Z", "score": 30, "grade": "30", "files": [], "comments": []}`))
	b.Set("scraped_at", ago(time.Hour))
	by := b.M("coverage").M("by")
	by.Set(site+"/courses/9/pages/extra-reading", js(`[3, 0]`))
	run := func(second *Map) (*lab, *Unit, *Map) {
		l := newLab(t)
		_, cfg := l.live(a, false)
		l.equal(cfg.S("full"), "first")
		u, cfg := l.live(second, false)
		return l, u, cfg
	}
	lb, ub, _ := run(b)
	want := lb.notes()
	l, u, cfg := run(changedRead(b, "welcome", "my-notes"))
	l.equal(cfg.Has("full"), false)
	l.equal(toJSON(cfg.M("prev").Get("page:welcome"), -1, false), `{"s": "2026-07-01T00:00:00Z", "f": ["502"], "m": [["att:77", "Lecture 1.mp4"]], "t": []}`)
	l.equal(cfg.M("prev").Keys(), []string{"page:my-notes", "page:overview", "page:welcome"})
	l.equal(cfg.L("media_done"), []any{"att:77"})
	l.equal(l.notes(), want) // the same notes as a full read
	l.equal(sortedCopy(u.result.written), sortedCopy(ub.result.written))
	l.contains(u.result.written, base(week2))
	l.equal(has(u.result.written, base(week1)), false)
	l.equal(toJSON(u.bundle.M("check").Get("reused"), -1, false), `{"page": 2, "transcript": 1}`)
	l.equal(u.bundle.M("check").Get("full_read_at"), a.Get("scraped_at"))
	l.equal(num(u.bundle.M("coverage").Get("words")), num(by.L(site + "/courses/9/pages/welcome")[0])+num(by.L(site + "/courses/9/pages/my-notes")[0])+num(by.L(site + "/courses/9/pages/overview")[0])+3)
	l.has(u.Report, "from the last run, unchanged on Canvas: 2 pages, 1 subtitle track")
	saved := lastBundle("ABC101") // whole again, so the next run starts from complete texts
	l.equal(item(saved, 0, 0).Get("body_md"), item(b, 0, 0).Get("body_md"))
	l.lacks(toJSON(saved.Get("modules"), -1, false), "reused")
	l.linksWork()
}

func TestWhenToReadEverything(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "full-read")
	_, cfg := l.live(a, false)
	l.equal(cfg.S("full"), "first") // no earlier times
	_, cfg = l.live(a, true)
	l.equal(cfg.S("full"), "asked") // --full
	l.equal(l.unit().fullReason(), "")
	l.equal(l.unit().config().M("prev").Has("page:welcome"), true)
	Now = Now.Add(25 * time.Hour)
	l.equal(l.unit().fullReason(), "daily")
	Now = Now.Add(-25 * time.Hour)
	a.Set("check", obj(`{"mode": "full", "reason": "no change times"}`))
	a.Set("stamps", newMap())
	u, _ := l.live(a, false)
	l.has(u.Report, "check: full read (Canvas gave no change times)")
	l.equal(l.unit().fullReason(), "first") // no times to compare with next time either
}

func TestTextsThatWereNotWholeAreReadAgain(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "full-read")
	item(a, 0, 0).Set("kept_from", "18 Oct 2026") // kept after a failed read
	item(a, 1, 0).Set("locked", true)             // locked for the student
	a.M("stamps").Del("page:overview")            // no time recorded
	l.live(a, false)
	l.equal(l.unit().config().M("prev").Len(), 0)
}

func TestSummaryNamesTheCheck(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "full-read")
	u1, _ := l.live(a, false)
	u2, _ := l.live(changedRead(a, "welcome", "my-notes", "overview"), false)
	l.none(u2.result.written)
	line := func(us ...*Unit) []string { return strings.Split(summaryText(us, 12, false), "\n") }
	how := "checked by last-changed times, last full read " + str(fmtTime(a.Get("scraped_at")))
	l.equal(line(u2)[0], "easel "+Version+": 1 of 1 unit updated in 12 s, "+how+".")
	l.equal(line(u1)[0], "easel "+Version+": 1 of 1 unit updated in 12 s, full read.")
	mixed := line(u1, u2)
	l.equal(strings.HasSuffix(mixed[0], "updated in 12 s."), true)
	l.equal(strings.HasSuffix(mixed[1], "; full read."), true)
	l.has(mixed[3], "; "+how)
	stopped := &Unit{Code: "XYZ202", Stopped: "you pressed Ctrl-C"}
	l.has(summaryText([]*Unit{stopped, {Code: "DEF303", Err: "planning failed: x\ntrace"}}, 1, true),
		"0 of 2 units", "- XYZ202: not updated: you pressed Ctrl-C.", "- DEF303: FAILED: planning failed: x\n", "annotated feedback was not received")
}

// ---- locked files

const unlock = "2099-10-23T07:00:00Z"

var dashboard = "<!DOCTYPE html>\n<html dir=\"ltr\">\n<head><title>Dashboard</title></head>" + strings.Repeat(" ", 40000)

// exam adds a module that holds one PDF. Canvas locks the PDF until the module opens.
func exam(t *testing.T, locked bool, size int, updated string) *Map {
	b := data(t, "unit")
	b.push("modules", module(4, "Practice Exam", obj(`{"id": 41, "type": "File", "title": "Practice exam.pdf", "content_id": 504, "file_id": "504"}`)))
	meta := newMap("id", "504", "display_name", "Practice exam.pdf", "size", int64(size), "content_type", "application/pdf", "updated_at", or(updated, "2026-10-18T08:21:32Z"), "locked", locked)
	if locked {
		meta.Set("lock_explanation", "This file is locked until 23 Oct at 17:00.")
		meta.Set("unlock_at", unlock)
	}
	b.M("files").Set("504", meta)
	return b
}

var examFile = rowKey{"file", "Practice exam.pdf"}

const examLink = "[Practice exam.pdf](../Files/02%20Practice%20Exam/Practice%20exam.pdf)"

func (l *lab) examNote() string { return l.read(l.path("2 Assessments", "*Practice Exam.md")) }

func TestLockedFileIsACanvasLinkUntilItUnlocks(t *testing.T) {
	l := newLab(t)
	u := l.run(exam(t, true, 10, ""))
	until := "locked on Canvas until " + fmtDay(unlock)
	l.equal(has(u.plan.need(), "504"), false)
	l.has(l.examNote(), "[Practice exam.pdf]("+site+"/courses/9/files/504) ("+until+")")
	l.equal(l.rows()[examFile].S("outcome"), "refused")
	l.equal(l.rows()[examFile].S("detail"), until)
	l.equal(l.file("504") == nil, true)
	l.lacks(u.Summary, "INCOMPLETE")
	l.has(u.Report, "locked on Canvas: Practice exam.pdf")
	l.run(exam(t, false, 10, "")) // the module opens
	l.has(l.examNote(), examLink)
	l.equal(l.rows()[examFile].S("outcome"), "file")
	l.equal(lockText(obj(`{"lock_explanation": "This file is part of the module <b>Week 9</b> and hasn't been unlocked yet."}`)),
		"locked on Canvas: This file is part of the module Week 9 and hasn't been unlocked yet")
	l.equal(lockText(obj(`{"unlock_at": "2020-01-01T00:00:00Z"}`)), "locked on Canvas")
}

func TestCopySavedBeforeTheLockStaysLinked(t *testing.T) {
	l := newLab(t)
	l.run(exam(t, false, 10, ""))
	u := l.run(exam(t, true, 10, "2026-10-20T00:00:00Z")) // locked, and Canvas holds a newer version
	l.equal(u.plan.files.byID["504"].action, "locked")
	l.has(l.examNote(), examLink)
	l.lacks(l.examNote(), "locked on Canvas")
	l.equal(l.file("504").S("updated_at"), "2026-10-18T08:21:32Z") // so the next run asks again
	u = l.run(exam(t, false, 10, "2026-10-20T00:00:00Z"))
	l.equal(u.got("504") && u.plan.files.byID["504"].replace, true)
}

func TestWebPageSavedInPlaceOfAFile(t *testing.T) {
	const size = 116717
	realFile := "%PDF-1.4\n" + strings.Repeat("x", size-9)
	l := newLab(t)
	l.blobs["504"] = []byte(dashboard)
	l.run(exam(t, false, size, "")) // what 4.5.0 saved for a locked file
	f := l.path("Files", "02 Practice Exam", "Practice exam.pdf")
	l.equal(l.read(f), dashboard)
	u := l.run(exam(t, true, size, ""))
	l.there(filepath.Dir(f), false) // its folder held nothing else
	l.has(l.examNote(), "/courses/9/files/504) (locked on Canvas until")
	l.has(u.Report, "removed copies of a Canvas web page that an earlier run saved in place of a file: Files/02 Practice Exam/Practice exam.pdf")
	l.equal(l.file("504") == nil, true)
	l.linksWork()
	l.blobs["504"] = []byte(realFile) // it unlocks: the real file, same name
	l.run(exam(t, false, size, ""))
	l.equal(l.read(f) == realFile, true)

	l = newLab(t) // the real file takes the place of the web page
	l.blobs["504"] = []byte(dashboard)
	l.run(exam(t, false, size, ""))
	l.blobs["504"] = []byte(realFile)
	l.run(exam(t, false, size, ""))
	f = l.path("Files", "02 Practice Exam", "Practice exam.pdf")
	l.equal(l.read(f) == realFile, true)
	l.equal(len(list(filepath.Dir(f))), 1)

	l = newLab(t) // a web page that the student changed stays
	l.blobs["504"] = []byte(dashboard)
	l.run(exam(t, false, size, ""))
	f = l.path("Files", "02 Practice Exam", "Practice exam.pdf")
	l.write(f, dashboard+"<!-- mine -->")
	l.run(exam(t, true, size, ""))
	l.equal(l.read(f), dashboard+"<!-- mine -->")
}

func TestFailedDownloads(t *testing.T) {
	for status, want := range map[string][2]string{
		"403":      {"download failed: HTTP 403", ""},
		"no link":  {"download failed: Canvas gave no download link", ""},
		"web page": {"download failed: Canvas sent a web page in place of the file", "1 file did not download (Canvas sent a web page in place of the file): 1 linked to Canvas"},
		"0":        {"download failed: the network failed", "1 file did not download (the network failed): 1 linked to Canvas"},
	} {
		l := newLab(t)
		u := l.unit()
		need, _ := u.planUnit(exam(t, false, 10, ""))
		for _, fid := range need {
			if fid != "504" {
				l.deliver(u, []string{fid})
			}
		}
		u.failed.Set("504", status)
		u.finalize(false)
		l.equal(l.rows()[examFile].S("detail"), want[0])
		if want[1] == "" {
			l.lacks(u.Summary, "INCOMPLETE")
		} else {
			l.has(u.Summary, "INCOMPLETE", want[1])
		}
	}
}

// ---- notes kept from the last good data keep their local files, transcripts and coverage rows

func TestFailedListsKeepLinksTranscriptsAndCoverage(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "announcement")
	l.live(a, true)
	before, rows := l.notes(), l.rows()
	l.has(before["1 Course Info/Announcements.md"], "[the brief](../Files/Announcements/brief.pdf)")
	l.has(before["1 Course Info/00 Course Info.md"], "Classes run on [Zoom](https://zoom.us/j/1).")
	b := clone(a) // the browser read none of the texts, so it has no details for their files, videos and links
	update(b, `{"modules": [], "announcements": [], "syllabus_md": "", "api_status": {"modules": 0, "announcements": 0, "course": 0}, "media": {}, "refs": {}, "stamps": {}}`)
	for _, f := range []string{"502", "503", "504", "505"} {
		b.M("files").Del(f)
	}
	b.M("coverage").Set("by", newMap())
	for range 2 { // twice: the second run starts from the first run's kept data
		u, _ := l.live(b, false)
		l.has(u.Summary, "the module list (the network failed): kept from", "the course details (the network failed): kept from")
		after := l.notes()
		for name, s := range before {
			if name != "INDEX.md" && !strings.Contains(name, "coverage") {
				l.equal(after[name], s)
			}
		}
		now := l.rows()
		for k, r := range rows {
			if r.S("found_in") != "whole unit" && !reflect.DeepEqual(now[k], r) {
				l.Errorf("the row for %v changed", k)
			}
		}
		l.none(u.result.written)
	}
}

// ---- text that Canvas locked later

func TestLockedTextStaysThroughManyRuns(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "lockable")
	l.live(a, true)
	before, was := l.notes(), l.rows()
	day := fmtDate(a.Get("scraped_at"))
	b := data(t, "locked")
	var then map[string]string
	for n := 2; n < 5; n++ {
		b.Set("scraped_at", ago(-time.Duration(n)*24*time.Hour)) // a later date must not replace the first one
		u, _ := l.live(b, true)
		after := l.notes()
		for name, s := range before {
			if strings.HasSuffix(name, ".md") && name != "INDEX.md" && !strings.Contains(name, "coverage") {
				lines := set(strings.Split(after[name], "\n")...)
				for _, line := range strings.Split(s, "\n") {
					if !lines[line] {
						l.Errorf("run %d: %s lost %q", n, name, line)
					}
				}
			}
		}
		kept := "easel kept the text below from " + day + ".*\n\n"
		l.has(after[week1], "*Locked on Canvas: This page was locked 13 Nov at 23:59. "+kept+"Hello. Slides:")
		l.has(after[week2], "*Locked on Canvas: This quiz was locked 13 Nov at 23:59. "+kept+"Try the [practice sheet](../Files/", kept+"Share one example of recursion.",
			"What is a stack?", "Russian dolls.", "forum.pdf")
		l.lacks(after[week2], "Visit the modules page.\n[")
		l.has(after["1 Course Info/Pages not in any module.md"], "*Locked on Canvas: not available (HTTP 403). "+kept+"Read chapter seven.")
		l.has(after["1 Course Info/Discussions not in any module.md"], kept+"Post exam questions here.")
		l.has(l.read(l.path("2 Assessments", "Assignment 2*.md")), kept+"Build it.")
		rows := l.rows()
		l.equal(len(rows), len(was)) // links, videos and files keep their rows
		for _, k := range []rowKey{{"page", "Welcome"}, {"quiz", "Week 2 quiz"}, {"discussion", "Week 2 forum"}, {"page", "Reading list"},
			{"discussion", "Exam questions"}, {"assignment", "ABC101 Assignment 2: Build"}} {
			l.equal(rows[k].S("outcome"), "copied")
			l.has(rows[k].S("detail"), "kept from "+day)
		}
		l.lacks(u.Summary, "INCOMPLETE")
		l.lacks(after["INDEX.md"], "Locked:")
		if then != nil {
			l.none(u.result.written)
		}
		then = after
	}
	l.has(l.read(l.path(".easel", "report.txt")), "text kept from an earlier run: Welcome (")
	l.refresh() // notes written again from the saved data alone
	for name, s := range l.notes() {
		if strings.HasSuffix(name, ".md") && name != "INDEX.md" && !strings.Contains(name, "coverage") {
			l.equal(s, then[name])
		}
	}
}

func TestUnlockedTextFollowsCanvasAgain(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "lockable")
	l.live(a, true)
	l.live(data(t, "locked"), true)
	keys := reusableKeys(lastBundle("ABC101"))
	l.equal([]bool{keys["page:welcome"], keys["disc:400"]}, []bool{false, false}) // locked texts are read again
	c := clone(a)
	item(c, 0, 0).Set("body_md", "New text.")
	item(c, 1, 1).Set("body_md", "") // the teacher removed this one
	l.live(c, true)
	after := l.notes()
	l.has(after[week1], "New text.")
	l.lacks(after[week1], "Hello. Slides:")
	l.lacks(after[week2], "practice sheet")
	for _, s := range after {
		l.lacks(s, "easel kept the text")
	}
}

func TestTextLockedBeforeTheFirstRun(t *testing.T) {
	l := newLab(t)
	for range 2 {
		l.live(data(t, "locked"), true)
		after := l.notes()
		l.lacks(after[week1]+after[week2], "easel kept the text")
		l.has(after[week1], "## Welcome\n\n*Locked on Canvas: This page was locked 13 Nov at 23:59.*")
		l.equal(strings.Count(after[week2], "Visit the modules page."), 1) // the reason stands once
		l.equal(l.rows()[rowKey{"page", "Welcome"}].S("outcome"), "refused")
	}
	l = newLab(t)
	a := data(t, "lockable") // a discussion closed to replies: Canvas still sends its text
	update(item(a, 1, 2), `{"locked": true, "lock_explanation": "This topic is closed for comments."}`)
	l.live(a, true)
	l.has(l.read(l.path(week2)), "*Locked on Canvas: This topic is closed for comments.*\n\nShare one example of recursion.")
	l.equal(l.rows()[rowKey{"discussion", "Week 2 forum"}].S("outcome"), "copied")
}

func TestFailedReadAfterTheLockKeepsTheTextAndItsDate(t *testing.T) {
	l := newLab(t)
	l.live(fullRead(t, "lockable"), true)
	l.live(data(t, "locked"), true)
	before := l.read(l.path(week1))
	c := data(t, "locked")
	p := item(c, 0, 0)
	for _, k := range []string{"body_md", "updated_at", "lock_explanation"} {
		p.Del(k)
	}
	p.Set("status", int64(503))
	l.live(c, true)
	l.equal(l.read(l.path(week1)), before)
	l.live(data(t, "locked"), true)
	l.equal(l.read(l.path(week1)), before)
}
