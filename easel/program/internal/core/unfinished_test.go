package core

import (
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// ---- a run that stops halfway, such as when the student closes the terminal window, leaves no note behind

// stopDisk ends the program at one of its changes to the disk: after the change, or in the middle of it.
type stopDisk struct {
	realDisk
	at, n int
	half  bool
}

type programEnds struct{}

// change is true when the change must stop halfway.
func (d *stopDisk) change() bool { d.n++; return d.n == d.at && d.half }

func (d *stopDisk) after(err error) error {
	if d.n == d.at {
		panic(programEnds{})
	}
	return err
}

func (d *stopDisk) Write(p string, b []byte) error {
	if d.change() {
		_ = os.WriteFile(p+".easel-tmp", b[:len(b)/2], 0o666)
		return d.after(nil)
	}
	return d.after(d.realDisk.Write(p, b))
}

func (d *stopDisk) Append(p string, b []byte) error {
	if d.change() {
		b = b[:len(b)*2/3]
	}
	return d.after(d.realDisk.Append(p, b))
}

func (d *stopDisk) Rename(from, to string) error {
	d.change()
	return d.after(d.realDisk.Rename(from, to))
}

func (d *stopDisk) Remove(p string) error {
	d.change()
	return d.after(d.realDisk.Remove(p))
}

// version runs the unit at one of three times. Each time every text on Canvas is a new one, and so are two of the files.
func (l *lab) version(n int) {
	l.Helper()
	l.blobs = map[string][]byte{"502": []byte("%PDF slides " + strings.Repeat("x", n)), "505": blob(l.T, "brief.docx"), "504": blob(l.T, "deck.pptx"),
		"501": []byte("template"), "602": []byte("feedback"), "601": pdf}
	marked := base64.StdEncoding.EncodeToString([]byte("%PDF marked " + str(n)))
	l.feedback(data(l.T, "stop"+str(n)), obj(`{"results": [{"key": "7001-601", "status": "ok", "pdf": "`+marked+`",
		"annotations": [{"id": "1", "type": "point", "page": 0, "author": "Dr Tutor", "contents": "Marker's note `+str(n)+`."}]}]}`))
}

// stopAt is version(n) on a program that ends at change number at. It is false when the run has fewer changes.
func (l *lab) stopAt(n, at int, half bool) (stopped bool) {
	SetDisk(&stopDisk{at: at, half: half})
	defer func() {
		SetDisk(realDisk{})
		if r := recover(); r != nil {
			if _, ok := r.(programEnds); !ok {
				panic(r)
			}
			stopped = true
		}
	}()
	l.version(n)
	return
}

// contents is every file of the unit, with the notes that count as edited. The Last update line names what changed
// since the last finished run, so it stays out.
func (l *lab) contents() map[string]string {
	out := map[string]string{}
	T := l.path()
	for _, p := range filesBelow(T) {
		name := rel(T, p)
		if !strings.HasPrefix(name, ".easel/") {
			out[name] = l.read(p)
		} else if !has([]string{"manifest.json", "report.txt", "coverage.md", "coverage.json"}, base(p)) && !strings.Contains(name, "/backups/") {
			out[name] = "left behind"
		}
	}
	out["INDEX.md"], _, _ = strings.Cut(out["INDEX.md"], "## Last update")
	for _, n := range l.manifest().Ms("notes") {
		if n.T("edited") {
			out["edited: "+n.S("path")] = "yes"
		}
	}
	return out
}

func (l *lab) sameContents(want map[string]string, why string) {
	l.Helper()
	got := l.contents()
	for k, v := range want {
		if s, ok := got[k]; !ok {
			l.Errorf("%s: %s is missing", why, k)
		} else if s != v {
			l.Errorf("%s: %s differs:\n%.700s", why, k, s)
		}
	}
	for k := range got {
		if _, ok := want[k]; !ok {
			l.Errorf("%s: %s should not be there", why, k)
		}
	}
}

// used is a finished folder with the student's own text in it, and two weeks that easel has to rename.
func used(t *testing.T) *lab {
	l := newLab(t)
	l.version(1)
	one, two := l.path(week1), l.path(week2)
	l.write(one, l.read(one)+"\nMine, week one.\n")
	l.write(two, l.read(two)+"\nMine, week two.\n")
	l.edit(l.path("2 Assessments", "Assignment 1*.md"), "Write a report.", "Write a report. The tutor said 900 words.")
	l.move(base(one), "x")
	l.move(base(two), base(one))
	l.move("x", base(two))
	l.setManifest(func(m *Map) {
		for _, n := range m.Ms("notes") {
			switch n.S("path") {
			case week1:
				n.Set("path", week2)
			case week2:
				n.Set("path", week1)
			}
		}
	})
	return l
}

// again is a lab with a copy of this lab's folder.
func (l *lab) again() *lab {
	l.Helper()
	c := &lab{T: l.T, root: l.TempDir()}
	if err := os.CopyFS(c.root, os.DirFS(l.root)); err != nil {
		l.Fatal(err)
	}
	return c
}

func stopEverywhere(t *testing.T, start *lab, last int) {
	want := start.again()
	want.version(2)
	want.version(last)
	whole := want.contents()
	for _, half := range []bool{false, true} {
		at := 1
		for ; ; at++ {
			l := start.again()
			if !l.stopAt(2, at, half) {
				break
			}
			l.version(last)
			l.sameContents(whole, "stop at change "+str(at)+when(half, ", halfway"))
			if t.Failed() {
				return
			}
		}
		start.equal(at > 20, true)
	}
}

func TestStoppedRepeatRun(t *testing.T) { stopEverywhere(t, used(t), 3) }

func TestStoppedFirstRun(t *testing.T) { stopEverywhere(t, newLab(t), 2) }

func TestTwoStopsInARow(t *testing.T) {
	start := used(t)
	want := start.again()
	want.version(2)
	want.version(3)
	whole := want.contents()
	for one := 2; one < 90; one += 9 {
		for two := 1; two < 90; two += 11 {
			l := start.again()
			l.stopAt(2, one, two%2 == 0)
			l.stopAt(3, two, one%2 == 0)
			l.version(3)
			l.sameContents(whole, "stops at "+str(one)+" and "+str(two))
		}
	}
}

func TestAnEditAfterTheStopStays(t *testing.T) {
	start := used(t)
	for at := 20; at < 80; at += 6 {
		l := start.again()
		if !l.stopAt(2, at, false) {
			continue
		}
		a2 := l.path("2 Assessments", "Assignment 2*.md")
		if !exists(l.path(week1)) || !strings.Contains(l.read(l.path(week1)), "Hello.") {
			continue // the stop came in the middle of the renames
		}
		l.edit(a2, "Build it.", "Build it. Ask Sam first.")
		l.edit(l.path(week1), "Hello.", "Hello. I was there.")
		l.version(3)
		l.has(l.read(a2), "Ask Sam first.")
		l.has(l.read(l.path(week1)), "I was there.", "Mine, week one.")
		l.has(l.read(l.path(week2)), "Version 3.", "Mine, week two.")
		l.has(l.read(l.path("2 Assessments", "Assignment 1*.md")), "The tutor said 900 words.")
	}
}

func TestNamesFromBeforeARenameStayKnown(t *testing.T) {
	start := used(t)
	for at := 1; at < 30; at++ {
		l := start.again()
		l.stopAt(2, at, false)
		if s, err := os.ReadFile(filepath.Join(l.path(), ".easel", "unfinished.jsonl")); err != nil || !strings.Contains(string(s), `"aside"`) {
			continue
		}
		u := l.unit()
		u.pickUp()
		l.equal(sorted(set(strs(u.old.L("renamed"))...)), []string{week1, week2})
		l.contains(recordedPaths(u), week1)
		return
	}
	t.Fatal("no stop came after the renames")
}
