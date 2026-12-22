package core

import (
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Session is one run over one or more units. The helper server and the browser extension both drive it: the browser
// script sends Canvas data in, and the session writes the notes.
type Session struct {
	Units    []*Unit
	Run      string
	began    time.Time
	expected int // marked files that the browser opens in the document viewer
	answered bool
}

// Options are the choices for a run.
type Options struct {
	Canvas, Root, Target                                             string
	Codes                                                            []string
	Media, Tidy, NoFeedback, RefreshFeedback, ResetEdited, FullAsked bool
}

// NewSession finds each unit's folder and its last record. It fails when a folder belongs to another Canvas site.
func NewSession(run string, o Options) (s *Session, err error) {
	s = &Session{Run: run, began: clock()}
	err = guard(func() {
		var from *Unit
		for _, code := range o.Codes {
			target := o.Target
			if target == "" {
				target = findTarget(o.Root, code, hostOf(o.Canvas))
			}
			u := newUnit(code, target, o.Root)
			u.media, u.tidy, u.noFeedback, u.refreshAll, u.resetEdited, u.fullAsked = o.Media, o.Tidy, o.NoFeedback, o.RefreshFeedback, o.ResetEdited, o.FullAsked
			s.Units = append(s.Units, u)
			if from == nil && u.old.T("canvas") {
				from = u
			}
		}
		setOrigin(o.Canvas, from)
		for _, u := range s.Units {
			if site := originMismatch(u); site != "" {
				fail("WrongSite", "the folder %s holds %s from %s, but this run reads %s", u.Target, u.Code, site, hostOf(origin))
			}
		}
	})
	return
}

// Origin is the Canvas site of the run, such as https://canvas.example.edu.
func (s *Session) Origin() string { return origin }

// Config is the JSON that the browser script starts with.
func (s *Session) Config(server string) string {
	units := []any{}
	for _, u := range s.Units {
		units = append(units, u.config())
	}
	return toJSON(newMap("server", server, "run", s.Run, "version", Version, "units", units), -1, true)
}

// Unit gives the unit with this code, or nil.
func (s *Session) Unit(code string) *Unit {
	for _, u := range s.Units {
		if u.Code == upper(code) {
			return u
		}
	}
	return nil
}

// Bundle takes the Canvas data of one unit and plans its notes. The answer names the files to download and the marked
// files to open in the document viewer. files is the number of files to download.
func (u *Unit) Bundle(data string) (answer string, files int) {
	var need, keys []string
	err := guard(func() {
		v, err := parseJSON(data)
		b := asMap(v)
		if err != nil || b == nil {
			fail("ValueError", "the Canvas data arrived damaged")
		}
		need, keys = u.planUnit(b)
		// Saved after planning: a failed read keeps the last good data, and data from the wrong course is never saved.
		writeText(bundlePath(u.Code), u.bundleJSON)
	})
	if err != nil {
		u.Err = "planning failed: " + err.Error()
		return toJSON(newMap("error", err.Error()), -1, true), 0
	}
	u.filesBegan = clock()
	return toJSON(newMap("need", anys(need), "feedback", anys(keys)), -1, true), len(need)
}

// Wants is true for a file that the plan asks for.
func (u *Unit) Wants(fid string) bool {
	return u.plan != nil && u.plan.files.byID[fid] != nil && u.plan.files.byID[fid].action == "download"
}

// Staging is the path where the download of a file waits.
func (u *Unit) Staging(fid string) (p string, err error) {
	err = guard(func() { p = filepath.Join(u.stagingDir(), fid) })
	return
}

// Arrived takes a download that waits at its Staging path. It is false when the file is a Canvas web page in place of the real file.
func (u *Unit) Arrived(fid string) bool {
	p, err := u.Staging(fid)
	if err != nil {
		u.Failed(fid, "no temporary folder")
		return false
	}
	if isWebPage(p, u.bundle.M("files").M(fid)) {
		_ = disk.Remove(p)
		u.Failed(fid, "web page")
		return false
	}
	u.mu.Lock()
	defer u.mu.Unlock()
	u.receive(fid, p)
	return true
}

// Failed records why a file did not download.
func (u *Unit) Failed(fid, why string) {
	u.mu.Lock()
	defer u.mu.Unlock()
	u.failed.Set(fid, or(why, "?"))
}

// Write writes the notes of a planned unit.
func (u *Unit) Write() {
	if u.plan == nil {
		u.Err = or(u.Err, "no Canvas data arrived")
		return
	}
	u.filesS = round1(clock().Sub(u.filesBegan).Seconds())
	if err := guard(func() { u.finalize(false) }); err != nil {
		u.Err = "writing notes failed: " + kindOf(err) + ": " + err.Error()
	}
}

func kindOf(err error) string {
	if f, ok := err.(Failure); ok {
		return f.Kind
	}
	return "error"
}

// Expect says how many marked files the browser opens in the document viewer.
func (s *Session) Expect(n int) { s.expected = n }

// Feedback takes the answer of the document viewer step and writes the affected assessment notes again.
func (s *Session) Feedback(data string) error {
	return guard(func() {
		v, err := parseJSON(data)
		if err != nil || asMap(v) == nil {
			fail("ValueError", "the marked feedback arrived damaged")
		}
		applyFeedback(s.Units, asMap(v))
		s.answered = true
	})
}

// Finished is true when each unit has its notes or a reason why not.
func (s *Session) Finished() bool {
	for _, u := range s.Units {
		if !u.Done && u.Err == "" {
			return false
		}
	}
	return true
}

// Summary is the text for the chat or the terminal.
func (s *Session) Summary(since time.Time) string {
	if since.IsZero() {
		since = s.began
	}
	return summaryText(s.Units, clock().Sub(since).Seconds(), s.expected > 0 && !s.answered)
}

// Reports joins the full reports of all units.
func (s *Session) Reports() string {
	var out []string
	for _, u := range s.Units {
		out = append(out, or(u.Report, "== "+u.Code+" | FAILED\n"+or(u.Err, "did not finish")))
	}
	return strings.Join(out, "\n\n")
}

// Close removes the temporary folders.
func (s *Session) Close() {
	var wg sync.WaitGroup
	for _, u := range s.Units {
		wg.Add(1)
		go func() { defer wg.Done(); u.dropStaging() }()
	}
	wg.Wait()
}
