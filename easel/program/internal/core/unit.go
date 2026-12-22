package core

import (
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Version is the version of easel that the records and reports name.
var Version = "5.1.0"

var origin = "https://canvas.example.edu" // the Canvas site of this run

// ---- easel's own folder

// State is easel's own folder, ~/.easel. EASEL_HOME moves it, for tests.
func State() string {
	if h := os.Getenv("EASEL_HOME"); h != "" {
		return h
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".easel")
}

func loadConfig() *Map {
	if m, err := readJSON(filepath.Join(State(), "config.json")); err == nil {
		return m
	}
	return newMap()
}

func saveConfig(cfg *Map) {
	writeText(filepath.Join(State(), "config.json"), toJSON(cfg, 1, false))
}

// setOrigin names the Canvas site: the given address, or the one in the unit folder's record.
func setOrigin(url string, u *Unit) {
	if url == "" && u != nil {
		url = u.old.S("canvas")
	}
	url = strings.TrimRight(strip(url), "/")
	if url == "" {
		fail("Usage", "Give the Canvas address with --canvas https://<your canvas site>")
	}
	if !strings.HasPrefix(url, "http") {
		url = "https://" + url
	}
	a, _ := parseURL(url)
	origin = a.scheme + "://" + a.netloc
}

// bundlePath is where the last Canvas data for a unit stays, one folder per Canvas site.
func bundlePath(code string) string {
	// A host with a port, such as 127.0.0.1:8080, has a colon, which Windows refuses in a folder name.
	return filepath.Join(State(), "bundles", strings.ReplaceAll(hostOf(origin), ":", "_"), upper(code)+".json")
}

// lastBundle is the last Canvas data for this unit on this site, or nil.
func lastBundle(code string) *Map {
	p := bundlePath(code)
	if !exists(p) {
		p = filepath.Join(State(), "bundles", upper(code)+".json") // before 4.5.0, one file per unit for every site
	}
	b, err := readJSON(p)
	if err != nil || b.T("origin") && hostOf(b.S("origin")) != hostOf(origin) {
		return nil
	}
	return b
}

// ---- the unit folder

var unitCodeRe = rx(`^[A-Z]{2,5}\d{3,5}`)

// findTarget looks for a folder whose name starts with the unit code: the root itself, up to 4 levels below it, then
// beside it when the root is another unit's folder. It prefers a folder whose record names this Canvas site, then any
// folder with a record. It returns "" when there is none.
func findTarget(root, unit, host string) string {
	code := upper(unit)
	is := func(p string) bool { return strings.HasPrefix(upper(base(p)), code) }
	if is(root) {
		return root
	}
	type place struct {
		dir   string
		depth int
	}
	var hits []string
	for stack := []place{{root, 0}}; len(stack) > 0; {
		at := stack[len(stack)-1]
		stack = stack[:len(stack)-1]
		for _, k := range list(at.dir) {
			switch {
			case strings.HasPrefix(base(k), ".") || !isDir(k):
			case is(k):
				hits = append(hits, k)
			case at.depth < 4 && !has(managed, base(k)):
				stack = append(stack, place{k, at.depth + 1})
			}
		}
	}
	if len(hits) == 0 && unitCodeRe.MatchString(upper(base(root))) {
		for _, d := range list(filepath.Dir(root)) {
			if is(d) && isDir(d) {
				hits = append(hits, d)
			}
		}
	}
	if len(hits) == 0 {
		return ""
	}
	type ranked struct {
		dir          string
		same, record bool
		changed      time.Time
	}
	rs := make([]ranked, len(hits))
	for i, d := range hits {
		m, _, format := loadManifest(d)
		rs[i] = ranked{d, host != "" && m.T("canvas") && hostOf(m.S("canvas")) == host, format > 0, stat(d).ModTime()}
	}
	sort.SliceStable(rs, func(i, j int) bool {
		a, b := rs[i], rs[j]
		if a.same != b.same {
			return a.same
		}
		if a.record != b.record {
			return a.record
		}
		return a.changed.After(b.changed)
	})
	return rs[0].dir
}

// loadManifest reads the record that easel keeps in a unit folder. Its format is 4, 3 for a folder that easel's
// predecessor made, or 0 when there is none.
func loadManifest(target string) (m *Map, changed time.Time, format int) {
	for _, x := range []struct {
		path   string
		format int
	}{{filepath.Join(target, ".easel", "manifest.json"), 4}, {filepath.Join(target, ".canvas-manifest.json"), 3}} {
		st := stat(x.path)
		if st == nil {
			continue
		}
		m, err := readJSON(x.path)
		if err != nil {
			return newMap(), time.Time{}, x.format
		}
		for _, k := range []string{"notes", "files"} {
			for _, r := range m.Ms(k) {
				if p, ok := r.Get("path").(string); ok {
					r.Set("path", strings.ReplaceAll(p, `\`, "/"))
				}
			}
		}
		return m, st.ModTime(), x.format
	}
	return newMap(), time.Time{}, 0
}

// Unit is one unit of study in one run.
type Unit struct {
	Code, Root, Target string // Target is "" until the unit has a folder

	old            *Map // the record from the last run
	oldChanged     time.Time
	oldFormat      int
	full           bool // no notes here yet
	firstRun       bool // no run of this unit has finished yet
	noted          bool // this run has a line in unfinished.jsonl
	bundle         *Map
	bundleJSON     string
	plan           *Planner
	received       map[string]string // file id: where the download waits
	arrived        []string          // the ids in the order of arrival
	failed         *Map              // file id: why it did not download
	media          bool
	tidy           bool
	noFeedback     bool
	refreshAll     bool // check every marked file for annotations again
	resetEdited    bool
	fullAsked      bool
	feedbackFor    map[any]bool
	viewerKeys     []string
	result         *result
	ledger         *ledger
	index          *note // the index as this run wrote it
	coverageLine   string
	incomplete     []string
	frozen         map[string]bool // note kinds and keys that stay as they are
	rawStatus      *Map
	before         map[string]fileMark
	checks         checks
	filesBegan     time.Time
	filesS, buildS float64 // filesS is below 0 until the downloads have ended
	last           *Map
	lastRead       bool

	mu      sync.Mutex
	staging string

	Done    bool
	Err     string
	Stopped string
	Report  string
	Summary string
}

type checks struct{ linksOK, linksBad, leftovers, userChanged, orphans, personal int }

// result is what happened to the unit's notes and files in this run.
type result struct {
	moved, renamed                                      int
	removed, keptRemoved, written, fresh, edited        []string
	renames, renameFailed, frozen, reset, freed         []string
	personal, feedbackSaved, feedbackProblems, webPages []string
	backup, removedBackup                               string
	whole, clash                                        namedLists
	transcripts, texts                                  *generated
	ownIndex                                            bool
}

// generated counts the transcript or text files of a run.
type generated struct {
	fresh, written, edited, missing []string
	unchanged                       int
}

// namedLists keeps a list for each note, in the order in which the notes came.
type namedLists struct {
	names []string
	lists map[string][]string
}

func (n *namedLists) set(name string, l []string) {
	if n.lists == nil {
		n.lists = map[string][]string{}
	}
	if _, ok := n.lists[name]; !ok {
		n.names = append(n.names, name)
	}
	n.lists[name] = l
}

func (n *namedLists) has(name string) bool { _, ok := n.lists[name]; return ok }

func newUnit(code, target, root string) *Unit {
	u := &Unit{Code: upper(code), Root: root, Target: target, old: newMap(), full: true, failed: newMap(),
		received: map[string]string{}, result: &result{}, rawStatus: newMap(), filesS: -1}
	if target != "" {
		u.old, u.oldChanged, u.oldFormat = loadManifest(target)
		u.full = !(isDir(filepath.Join(target, managed[0])) && isDir(filepath.Join(target, managed[1])) && isDir(filepath.Join(target, managed[2])))
	}
	u.firstRun = u.old.Len() == 0
	return u
}

// receive records a file that arrived. The notes step puts it in its place.
func (u *Unit) receive(fid, path string) {
	if _, ok := u.received[fid]; !ok {
		u.arrived = append(u.arrived, fid)
	}
	u.received[fid] = path
}

func (u *Unit) got(fid string) bool { _, ok := u.received[fid]; return ok }

// stagingDir is the temporary folder for this run's downloads. It is made when the first file arrives.
func (u *Unit) stagingDir() string {
	u.mu.Lock()
	defer u.mu.Unlock()
	if u.staging == "" {
		u.staging = disk.Temp("easel-" + u.Code + "-")
	}
	return u.staging
}

func (u *Unit) dropStaging() {
	u.mu.Lock()
	defer u.mu.Unlock()
	if u.staging != "" {
		disk.DropTemp(u.staging)
		u.staging = ""
	}
}

// lastData is the last Canvas data for this unit, read once per run, before this run saves its own.
func (u *Unit) lastData() *Map {
	if !u.lastRead {
		u.last, u.lastRead = lastBundle(u.Code), true
	}
	return u.last
}

// fullReason says why this run reads everything again, or "" when it reads only what changed.
func (u *Unit) fullReason() string {
	if u.fullAsked {
		return "asked"
	}
	last := u.lastData()
	at, ok := parseTime(last.M("check").Get("full_read_at"))
	if last.Len() == 0 || !last.T("stamps") || !ok {
		return "first"
	}
	if u.old.T("course_id") && str(u.old.Get("course_id")) != str(last.M("course").At("id")) {
		return "first"
	}
	if Now.Sub(at) > 24*time.Hour {
		return "daily"
	}
	return ""
}

// fileMark is a file's size and time of last change. It shows whether a file of the student's changed during a run.
type fileMark struct{ size, changed int64 }

func snapshot(paths []string) map[string]fileMark {
	out := map[string]fileMark{}
	for _, root := range paths {
		files := []string{root}
		if !isFile(root) {
			files = walk(root)
		}
		for _, f := range files {
			if st := stat(f); st != nil && st.Mode().IsRegular() {
				out[f] = fileMark{st.Size(), seconds(st)}
			}
		}
	}
	return out
}

func round1(x float64) float64 {
	r, _ := strconv.ParseFloat(fixed(x, 1), 64)
	return r
}

// originMismatch is the folder's Canvas site when it is another one than this run reads. A course id means nothing
// across sites.
func originMismatch(u *Unit) string {
	if c := u.old.S("canvas"); c != "" && hostOf(c) != hostOf(origin) {
		return hostOf(c)
	}
	return ""
}

func checkIdentity(u *Unit, b *Map) {
	host := hostOf(origin)
	if site := originMismatch(u); site != "" {
		fail("RuntimeError", "the unit folder belongs to Canvas at %s, but this run reads %s", site, host)
	}
	if o := b.S("origin"); o != "" && hostOf(o) != host {
		fail("RuntimeError", "the Canvas data came from %s, but this run reads %s", hostOf(o), host)
	}
	was, is := u.old.Get("course_id"), b.M("course").At("id")
	if truthy(was) && num(was) != num(is) {
		fail("RuntimeError", "the unit folder belongs to Canvas course %s, but Canvas returned course %s", str(was), str(is))
	}
}
