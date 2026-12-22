package app

import (
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
	"time"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// ---- the record of one run, in ~/.easel/runs/<id>. The commands start and wait are programs of their own: they meet here.

type status struct {
	State        string  `json:"state,omitempty"` // waiting, running, login, viewer or finished
	Port         int     `json:"port,omitempty"`
	Pid          int     `json:"pid,omitempty"`
	Started      float64 `json:"started,omitempty"`
	Connected    bool    `json:"connected,omitempty"`
	ConnectedAt  float64 `json:"connected_at,omitempty"`
	Viewer       int     `json:"viewer,omitempty"`
	ViewerTold   bool    `json:"viewer_told,omitempty"`
	FeedbackDone bool    `json:"feedback_done,omitempty"`
	Summary      string  `json:"summary,omitempty"`
}

type runRecord struct {
	id, dir string
	mu      sync.Mutex
}

func newRecord(id string) *runRecord {
	r := &runRecord{id: id, dir: state("runs", id)}
	_ = os.MkdirAll(r.dir, 0o777)
	return r
}

func (r *runRecord) status() (s status) {
	b, _ := os.ReadFile(filepath.Join(r.dir, "status.json"))
	_ = json.Unmarshal(b, &s)
	return
}

func (r *runRecord) set(change func(s *status)) {
	r.mu.Lock()
	defer r.mu.Unlock()
	s := r.status()
	change(&s)
	b, _ := json.MarshalIndent(s, "", " ")
	_ = writeFile(filepath.Join(r.dir, "status.json"), b)
}

// writeFile writes a file in full or not at all. Two runs at once can write the same file, so the temporary name holds
// the process id.
func writeFile(p string, b []byte) error {
	if err := os.MkdirAll(filepath.Dir(p), 0o777); err != nil {
		return err
	}
	tmp := p + "." + strconv.Itoa(os.Getpid()) + ".easel-tmp"
	if err := patiently(func() error { return os.WriteFile(tmp, b, 0o666) }); err != nil {
		return err
	}
	return patiently(func() error { return os.Rename(tmp, p) })
}

// patiently tries again for 3 seconds on Windows, which refuses for a moment while antivirus or another program holds
// the file.
func patiently(f func() error) error {
	for end := time.Now().Add(3 * time.Second); ; time.Sleep(100 * time.Millisecond) {
		if err := f(); err == nil || !isWindows || time.Now().After(end) {
			return err
		}
	}
}

func seconds(t time.Time) float64 { return float64(t.UnixNano()) / 1e9 }

// ---- the helper: the web server on this computer that the browser script talks to

type helper struct {
	session  *core.Session
	record   *runRecord
	port     int
	bookmark bool // a bookmark run answers the bookmark's question on /bookmark
	tell     func(line string)
	stopping chan struct{} // closed to end the run early
	why      string        // why it ended early
	stopOnce sync.Once
	allDone  chan struct{} // closed when the browser script has sent everything
	doneOnce sync.Once
	finished chan struct{} // closed when the summary is written
	writing  sync.WaitGroup
	server   *http.Server
	began    time.Time

	mu           sync.Mutex
	heard        time.Time // the last word from the browser
	connected    bool
	bookmarkSeen string // the id of the bookmark that started the run, to tell an old bookmark
	viewer       int
	logs         []string
}

const (
	firstPort = 8765
	portCount = 20 // a run takes the first free port of these; the bookmark asks each of them
)

// startHelper opens the web server. dirs are the folders where the feedback file can arrive.
func startHelper(o *options, id string, from int, bookmark bool, dirs []string, tell func(string)) (*helper, error) {
	s, err := core.NewSession(id, core.Options{Canvas: o.canvas, Root: o.root, Target: o.target, Codes: o.words, Media: o.media, Tidy: o.tidy,
		NoFeedback: o.noFeedback, RefreshFeedback: o.refreshFeedback, ResetEdited: o.resetEdited, FullAsked: o.full})
	if err != nil {
		return nil, err
	}
	var l net.Listener
	for p := from; p < from+portCount && l == nil; p++ {
		l, err = net.Listen("tcp4", "127.0.0.1:"+strconv.Itoa(p))
	}
	if l == nil {
		return nil, errors.New("no free port between " + strconv.Itoa(from) + " and " + strconv.Itoa(from+portCount-1))
	}
	h := &helper{session: s, record: newRecord(id), port: l.Addr().(*net.TCPAddr).Port, bookmark: bookmark, tell: tell, began: time.Now(), heard: time.Now(),
		stopping: make(chan struct{}), allDone: make(chan struct{}), finished: make(chan struct{})}
	h.server = &http.Server{Handler: h}
	h.record.set(func(s *status) {
		s.State, s.Port, s.Started, s.Pid = "waiting", h.port, seconds(h.began), os.Getpid()
	})
	go func() { _ = h.server.Serve(l) }()
	go h.follow(dirs)
	return h, nil
}

// stop ends the run early. A unit that is writing its notes finishes them. Every other unit keeps its notes as they were.
func (h *helper) stop(why string) {
	h.stopOnce.Do(func() {
		h.why = why
		close(h.stopping)
	})
}

func (h *helper) stopped() bool {
	select {
	case <-h.stopping:
		return true
	default:
		return false
	}
}

func (h *helper) isConnected() bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	return h.connected
}

// silence is the time since the last word from the browser.
func (h *helper) silence() time.Duration {
	h.mu.Lock()
	defer h.mu.Unlock()
	return time.Since(h.heard)
}

func (h *helper) log(line string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.logs = append(h.logs, line)
}

func (h *helper) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	h.mu.Lock()
	h.heard = time.Now()
	h.mu.Unlock()
	from, origin, q := r.Header.Get("Origin"), h.session.Origin(), r.URL.Query()
	if from == origin {
		for k, v := range map[string]string{"Origin": origin, "Private-Network": "true", "Local-Network": "true", "Headers": "Content-Type", "Methods": "GET, POST, OPTIONS"} {
			w.Header().Set("Access-Control-Allow-"+k, v)
		}
		w.Header().Set("Vary", "Origin")
	}
	reply := func(code int, kind, body string) {
		w.Header().Set("Content-Type", kind)
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Length", strconv.Itoa(len(body)))
		w.WriteHeader(code)
		_, _ = io.WriteString(w, body)
	}
	defer func() {
		if p := recover(); p != nil {
			h.log("the helper failed on " + r.URL.Path + ": " + string(debug.Stack()))
			reply(500, "text/plain", "easel stopped on an error")
		}
	}()
	switch r.Method {
	case http.MethodOptions:
		w.WriteHeader(204)
	case http.MethodGet:
		h.get(r.URL.Path, from, q, reply)
	case http.MethodPost:
		if from != origin {
			reply(403, "text/plain", "")
			return
		}
		h.post(r, q, reply)
	default:
		reply(405, "text/plain", "")
	}
}

type answer func(code int, kind, body string)

func (h *helper) get(path, from string, q url.Values, reply answer) {
	origin := h.session.Origin()
	switch {
	case path == "/health":
		reply(200, "text/plain", "ok")
	case path == "/bookmark" && h.bookmark && from == origin:
		// The bookmark asks every port. Only a bookmark run answers, so a click never starts another kind of run.
		codes := []string{}
		for _, u := range h.session.Units {
			codes = append(codes, u.Code)
		}
		b, _ := json.Marshal(map[string]any{"easel": "bookmark", "run": h.session.Run, "units": codes, "waiting": !h.isConnected()})
		reply(200, "application/json", string(b))
	case path == "/scrape.js" && (from == origin || from == ""):
		// The run id comes from the loader or the bookmark. A request for another run gets nothing.
		if q.Get("run") != h.session.Run {
			reply(404, "text/plain", "not this run")
			return
		}
		h.mu.Lock()
		was := h.connected
		h.connected = true
		if !was {
			h.bookmarkSeen = q.Get("bookmark")
		}
		h.mu.Unlock()
		if was {
			reply(200, "text/javascript", "'easel is already running in this tab'")
			return
		}
		h.record.set(func(s *status) { s.State, s.Connected, s.ConnectedAt = "running", true, seconds(time.Now()) })
		reply(200, "text/javascript", strings.ReplaceAll(kit.Scrape(), "__CFG__", h.session.Config("http://127.0.0.1:"+strconv.Itoa(h.port))))
	default:
		reply(404, "text/plain", "")
	}
}

func (h *helper) post(r *http.Request, q url.Values, reply answer) {
	u := h.session.Unit(q.Get("unit"))
	needUnit := map[string]bool{"/bundle": true, "/file": true, "/file_failed": true, "/done": true}
	if u == nil && needUnit[r.URL.Path] {
		reply(400, "text/plain", "no such unit in this run")
		return
	}
	if r.URL.Path == "/file" {
		h.file(u, q.Get("id"), r.Body, reply)
		return
	}
	b, err := io.ReadAll(r.Body)
	if err != nil {
		reply(400, "text/plain", "the data arrived cut off")
		return
	}
	body := string(b)
	switch r.URL.Path {
	case "/log":
		h.log(body)
	case "/login":
		h.mu.Lock()
		h.connected = false
		h.mu.Unlock()
		h.record.set(func(s *status) { s.State, s.Connected = "login", false })
	case "/bundle":
		out, need := u.Bundle(body)
		if u.Err != "" {
			h.tell(u.Code + ": failed.")
		} else {
			h.tell(u.Code + ": read" + when(need > 0, ", downloading "+strconv.Itoa(need)+" file"+plural(need)) + ".")
		}
		reply(200, "application/json", out)
		return
	case "/file_failed":
		u.Failed(q.Get("id"), q.Get("status"))
	case "/done":
		h.writing.Add(1)
		defer h.writing.Done()
		if h.stopped() {
			break // the run has ended: this unit keeps its notes as they were
		}
		failed := u.Err != ""
		u.Write()
		if u.Done {
			h.tell(u.Code + ": notes written.")
		} else if !failed {
			h.tell(u.Code + ": failed.")
		}
	case "/error":
		if u != nil && !u.Done {
			u.Err = body
			h.tell(u.Code + ": failed.")
		}
	case "/all_done":
		var d struct{ Viewer []any }
		_ = json.Unmarshal(b, &d)
		h.mu.Lock()
		h.viewer = len(d.Viewer)
		h.mu.Unlock()
		reply(200, "text/plain", "")
		h.doneOnce.Do(func() { close(h.allDone) })
		return
	default:
		reply(404, "text/plain", "")
		return
	}
	reply(200, "text/plain", "")
}

func (h *helper) file(u *core.Unit, fid string, body io.Reader, reply answer) {
	if !u.Wants(fid) {
		reply(400, "text/plain", "the plan does not ask for this file")
		return
	}
	p, err := u.Staging(fid)
	if err == nil {
		var f *os.File
		if f, err = os.Create(p); err == nil {
			_, err = io.Copy(f, body)
			if e := f.Close(); err == nil {
				err = e
			}
		}
	}
	if err != nil {
		_ = os.Remove(p)
		reply(500, "text/plain", err.Error())
		return
	}
	if !u.Arrived(fid) {
		reply(422, "text/plain", "web page")
		return
	}
	reply(200, "text/plain", "")
}

// follow waits for the browser script, then for the marked feedback, and writes the summary.
func (h *helper) follow(dirs []string) {
	defer close(h.finished)
	s := h.session
	for waiting := true; waiting; {
		select {
		case <-h.allDone:
			waiting = false
		case <-h.stopping:
			waiting = false
		case <-time.After(time.Second):
			age := time.Since(h.began)
			if on := h.isConnected(); !on && age > 30*time.Minute || on && h.silence() > 15*time.Minute {
				h.stop("timed out: the Canvas tab closed or never connected")
			}
		}
	}
	h.writing.Wait() // units write their notes as their /done arrives
	if h.stopped() {
		time.Sleep(200 * time.Millisecond) // a /done that arrived with the stop
		h.writing.Wait()
		for _, u := range s.Units {
			if !u.Done && u.Err == "" {
				u.Stopped = h.why
				u.Err = "not updated: " + h.why
			}
		}
	}
	if h.viewer > 0 {
		s.Expect(h.viewer)
		if !h.stopped() {
			h.record.set(func(s *status) { s.State, s.Viewer = "viewer", h.viewer })
			h.collect(dirs)
		}
	}
	rep := s.Reports()
	h.mu.Lock()
	if n := len(h.logs); n > 0 {
		rep += "\n\nlog:\n" + strings.Join(h.logs[max(0, n-15):], "\n")
	}
	h.mu.Unlock()
	_ = writeFile(filepath.Join(h.record.dir, "report.txt"), []byte(rep+"\n"))
	since := h.began
	if at := h.record.status().ConnectedAt; h.bookmark && at > 0 {
		since = time.Unix(0, int64(at*1e9)) // the time before the click is the student's
	}
	sum := s.Summary(since)
	h.record.set(func(s *status) { s.State, s.Summary = "finished", sum })
	s.Close()
	_ = h.server.Close()
}

// collect waits for the file that the document viewer script saves, and puts the feedback in the notes.
func (h *helper) collect(dirs []string) {
	name := "easel-feedback-" + h.record.id
	end, last := time.Now().Add(viewerTime+5*time.Minute), false
	for !last {
		last = h.stopped() || time.Now().After(end) // look once more after a stop: Chrome closed, and easel handed over what it has
		for _, d := range dirs {
			found, _ := filepath.Glob(filepath.Join(globSafe(d), name+"*.json"))
			for _, f := range found {
				b := settled(f)
				if b == nil {
					continue
				}
				if err := h.session.Feedback(string(b)); err != nil {
					h.log("feedback: " + err.Error())
				} else {
					h.record.set(func(s *status) { s.FeedbackDone = true })
					_ = os.Remove(f)
				}
				return
			}
		}
		if last {
			return
		}
		select {
		case <-h.stopping:
		case <-time.After(700 * time.Millisecond):
		}
	}
}

// globSafe marks the characters of a folder's own name that a pattern would read as its own.
func globSafe(p string) string {
	if isWindows {
		return strings.ReplaceAll(p, "[", "[[]")
	}
	return strings.NewReplacer(`\`, `\\`, "[", `\[`, "*", `\*`, "?", `\?`).Replace(p)
}

// settled reads a file that the browser has finished writing, or gives nil.
func settled(p string) []byte {
	a, err := os.Stat(p)
	if err != nil || a.Size() == 0 {
		return nil
	}
	time.Sleep(500 * time.Millisecond)
	b, err := os.ReadFile(p)
	if err != nil || int64(len(b)) != a.Size() || !json.Valid(b) {
		return nil
	}
	return b
}

func (h *helper) loader() string { return loader(h.port, h.session.Run, h.session.Origin()) }

// loader is the script that starts the browser script in a Canvas page.
func loader(port int, run, canvas string) string {
	return "await (async()=>{const P=" + strconv.Itoa(port) + ",R='" + run + "',C='" + canvas + "';" +
		"if(location.origin!==C)return 'WRONG_PAGE: open '+C+' in this tab first. This tab shows '+location.origin;" +
		"let s='unknown';for(const n of['loopback-network','local-network-access']){try{s=(await navigator.permissions.query({name:n})).state;break}catch(e){}}" +
		"window.__easel=fetch('http://127.0.0.1:'+P+'/scrape.js?run='+R).then(r=>r.text()).then(t=>(0,eval)(t)).catch(e=>'ERR '+e);" +
		"return 'PERMISSION_'+s.toUpperCase()})()"
}
