package core

import (
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"
)

// The tests use made-up Canvas data in testdata/. Each one gets its own notes folder and its own easel folder.

const site = "https://canvas.example.edu"

var pdf = []byte("%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")

type lab struct {
	*testing.T
	root  string
	blobs map[string][]byte
	reset bool
}

func newLab(t *testing.T) *lab {
	t.Helper()
	debugPanics = true
	t.Setenv("EASEL_HOME", t.TempDir())
	now := Now
	t.Cleanup(func() { Now = now })
	setOrigin(site, nil)
	return &lab{T: t, root: t.TempDir(), blobs: map[string][]byte{}}
}

func data(t *testing.T, name string) *Map {
	t.Helper()
	m, err := readJSON(filepath.Join("testdata", name+".json"))
	if err != nil {
		t.Fatal(err)
	}
	return m
}

func blob(t *testing.T, name string) []byte {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("testdata", name))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func js(s string) any {
	v, err := parseJSON(s)
	if err != nil {
		panic(err)
	}
	return v
}

func obj(s string) *Map { return js(s).(*Map) }

func clone(m *Map) *Map { return obj(toJSON(m, -1, false)) }

// item gives module i's item j.
func item(b *Map, i, j int) *Map { return b.Ms("modules")[i].Ms("items")[j] }

func update(m *Map, s string) {
	o := obj(s)
	for _, k := range o.Keys() {
		m.Set(k, o.Get(k))
	}
}

func (l *lab) unit() *Unit { return newUnit("ABC101", findTarget(l.root, "ABC101", ""), l.root) }

// deliver puts a made-up download in place of each file that the plan asks for.
func (l *lab) deliver(u *Unit, need []string) {
	for _, fid := range need {
		b := l.blobs[fid]
		if b == nil {
			b = []byte("xxxxxxxxxx")
			if fid == "601" {
				b = pdf
			}
		}
		p := filepath.Join(u.stagingDir(), fid)
		l.write(p, string(b))
		u.receive(fid, p)
	}
}

// run plans and writes one unit as the helper does.
func (l *lab) run(b *Map) *Unit {
	l.Helper()
	u := l.unit()
	u.resetEdited = l.reset
	need, _ := u.planUnit(clone(b))
	l.deliver(u, need)
	u.finalize(false)
	return u
}

// live is run with the saved data: the settings for the browser first, then the plan, then the saved data.
func (l *lab) live(b *Map, full bool) (*Unit, *Map) {
	l.Helper()
	u := l.unit()
	u.fullAsked = full
	cfg := u.config()
	need, _ := u.planUnit(clone(b))
	writeText(bundlePath(u.Code), u.bundleJSON)
	l.deliver(u, need)
	u.finalize(false)
	return u, cfg
}

// feedback is run with an answer from the document viewer.
func (l *lab) feedback(b, answer *Map) *Unit {
	l.Helper()
	u := l.unit()
	need, keys := u.planUnit(clone(b))
	l.deliver(u, need)
	u.finalize(false)
	u.viewerKeys = keys
	applyFeedback([]*Unit{u}, answer)
	return u
}

func (l *lab) save(b *Map) { writeText(bundlePath("ABC101"), toJSON(b, -1, false)) }

// path finds one path in the unit folder. The last part may hold a *.
func (l *lab) path(parts ...string) string {
	l.Helper()
	dir := findTarget(l.root, "ABC101", "")
	p := filepath.Join(append([]string{dir}, parts...)...)
	if len(parts) == 0 || !strings.Contains(parts[len(parts)-1], "*") {
		return p
	}
	l.equal(len(parts), 2)
	mark := strings.Split(parts[1], "*")
	for _, f := range walk(filepath.Join(dir, parts[0])) {
		if strings.HasPrefix(base(f), mark[0]) && strings.HasSuffix(f, mark[1]) {
			return f
		}
	}
	l.Fatalf("no %v in the unit folder", parts)
	return ""
}

func (l *lab) read(p string) string {
	l.Helper()
	b, err := os.ReadFile(p)
	if err != nil {
		l.Fatal(err)
	}
	return string(b)
}

func (l *lab) write(p, s string) {
	l.Helper()
	os.MkdirAll(filepath.Dir(p), 0o777)
	if err := os.WriteFile(p, []byte(s), 0o666); err != nil {
		l.Fatal(err)
	}
}

func (l *lab) edit(p string, pairs ...string) string {
	l.Helper()
	s := l.read(p)
	for i := 0; i < len(pairs); i += 2 {
		if !strings.Contains(s, pairs[i]) {
			l.Fatalf("%q is not in %s:\n%s", pairs[i], base(p), s)
		}
		s = strings.Replace(s, pairs[i], pairs[i+1], 1)
	}
	l.write(p, s)
	return s
}

func (l *lab) manifest() *Map { return obj(l.read(l.path(".easel", "manifest.json"))) }

func (l *lab) setManifest(change func(m *Map)) {
	m := l.manifest()
	change(m)
	l.write(l.path(".easel", "manifest.json"), toJSON(m, 1, false))
}

func (l *lab) entry(key string) *Map {
	for _, n := range l.manifest().Ms("notes") {
		if n.S("key") == key {
			return n
		}
	}
	return nil
}

func (l *lab) file(fid string) *Map {
	for _, f := range l.manifest().Ms("files") {
		if f.S("id") == fid {
			return f
		}
	}
	return nil
}

type rowKey struct{ kind, title string }

func (l *lab) rows() map[rowKey]*Map {
	out := map[rowKey]*Map{}
	for _, r := range obj(l.read(l.path(".easel", "coverage.json"))).Ms("rows") {
		out[rowKey{r.S("kind"), r.S("title")}] = r
	}
	return out
}

// notes gives the text of every Markdown file in the unit folder, and the coverage data.
func (l *lab) notes() map[string]string {
	dir, out := l.path(), map[string]string{}
	for _, f := range walk(dir) {
		if r := rel(dir, f); strings.HasSuffix(f, ".md") && !strings.HasPrefix(r, ".easel/backups") {
			out[r] = l.read(f)
		}
	}
	out["coverage.json"] = l.read(filepath.Join(dir, ".easel", "coverage.json"))
	return out
}

func (l *lab) has(s string, parts ...string) {
	l.Helper()
	for _, p := range parts {
		if !strings.Contains(s, p) {
			l.Errorf("%q is not in:\n%s", p, s)
		}
	}
}

func (l *lab) lacks(s string, parts ...string) {
	l.Helper()
	for _, p := range parts {
		if strings.Contains(s, p) {
			l.Errorf("%q is in:\n%s", p, s)
		}
	}
}

func (l *lab) equal(got, want any) { l.Helper(); equal(l.T, got, want) }

func equal(t *testing.T, got, want any) {
	t.Helper()
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got  %#v\nwant %#v", got, want)
	}
}

func (l *lab) there(p string, want bool) {
	l.Helper()
	if exists(p) != want {
		l.Errorf("%s: exists is %v", p, !want)
	}
}

func (l *lab) linksWork() {
	l.Helper()
	c := checkLinks(l.path())
	if c.bad != 0 || len(c.leftovers) != 0 {
		l.Errorf("broken links %v, placeholders left in %v", c.broken, c.leftovers)
	}
}

func (l *lab) none(list []string) {
	l.Helper()
	if len(list) != 0 {
		l.Errorf("not empty: %v", list)
	}
}

func (l *lab) contains(list []string, s string) {
	l.Helper()
	if !has(list, s) {
		l.Errorf("%q is not in %v", s, list)
	}
}

func near(t *testing.T, got, want float64) {
	t.Helper()
	if d := got - want; d > 1e-4 || d < -1e-4 {
		t.Errorf("got %v, want %v", got, want)
	}
}

func ago(d time.Duration) string { return Now.Add(-d).UTC().Format("2006-01-02T15:04:05Z") }

func sortedCopy(l []string) []string {
	c := append([]string(nil), l...)
	sort.Strings(c)
	return c
}
