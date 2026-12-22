package app

import (
	"bytes"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// The tests start easel as a program of its own: this test program is easel when EASEL_TEST_MAIN is set.
func TestMain(m *testing.M) {
	if os.Getenv("EASEL_TEST_MAIN") != "" {
		os.Exit(Main(os.Args[1:]))
	}
	core.Version = "5.0.0"
	os.Exit(m.Run())
}

const site = "https://canvas.example.edu"

type lab struct {
	*testing.T
	home, notes string // the student's home folder and their notes folder
	program     string
	env         []string
}

func newLab(t *testing.T) *lab {
	t.Helper()
	l := &lab{T: t, home: real(t.TempDir()), notes: real(t.TempDir()), program: self()}
	clean := map[string]bool{}
	for _, n := range agentNames {
		clean[n] = true
	}
	for _, v := range os.Environ() {
		if n, _, _ := strings.Cut(v, "="); !clean[n] && !strings.HasPrefix(n, "EASEL_") && n != "ZDOTDIR" {
			l.env = append(l.env, v)
		}
	}
	l.set("EASEL_TEST_MAIN=1", "EASEL_NO_UPDATE=1", "HOME="+l.home, "USERPROFILE="+l.home, "SHELL=/bin/zsh", "EASEL_CHROME="+filepath.Join(l.home, "no-chrome"),
		`EASEL_TEST_PATH_KEY=Software\easel-test-`+newID())
	return l
}

// inside makes the test's own program use the same home folder.
func (l *lab) inside() {
	l.Setenv("HOME", l.home)
	l.Setenv("USERPROFILE", l.home)
	for _, n := range append([]string{"EASEL_HOME", "ZDOTDIR"}, agentNames...) {
		l.Setenv(n, "")
	}
}

func (l *lab) set(vars ...string) { l.env = append(l.env, vars...) }

func (l *lab) command(args ...string) *exec.Cmd {
	c := exec.Command(l.program, args...)
	c.Env, c.Dir = l.env, l.notes
	return c
}

func (l *lab) easel(args ...string) (out string, code int) {
	l.Helper()
	c := l.command(args...)
	b, err := c.CombinedOutput()
	if c.ProcessState == nil {
		l.Fatal(err)
	}
	return string(b), c.ProcessState.ExitCode()
}

func (l *lab) path(parts ...string) string {
	return filepath.Join(append([]string{l.home, ".easel"}, parts...)...)
}

func (l *lab) write(p, s string) {
	l.Helper()
	if err := writeFile(p, []byte(s)); err != nil {
		l.Fatal(err)
	}
}

func (l *lab) read(p string) string {
	l.Helper()
	b, err := os.ReadFile(p)
	if err != nil {
		l.Fatal(err)
	}
	return string(b)
}

func (l *lab) config() map[string]any {
	var m map[string]any
	_ = json.Unmarshal([]byte(l.read(l.path("config.json"))), &m)
	return m
}

func (l *lab) has(s string, parts ...string) {
	l.Helper()
	for _, p := range parts {
		if !strings.Contains(s, p) {
			l.Errorf("%q is not in:\n%.1500s", p, s)
		}
	}
}

func (l *lab) lacks(s string, parts ...string) {
	l.Helper()
	for _, p := range parts {
		if strings.Contains(s, p) {
			l.Errorf("%q is in:\n%.1500s", p, s)
		}
	}
}

func (l *lab) equal(got, want any) {
	l.Helper()
	if got != want {
		l.Errorf("got  %#v\nwant %#v", got, want)
	}
}

func (l *lab) empty(dir string) {
	l.Helper()
	if e, _ := os.ReadDir(dir); len(e) > 0 {
		l.Errorf("%s holds %v", dir, e)
	}
}

func (l *lab) until(what string, ok func() bool) {
	l.Helper()
	for end := time.Now().Add(30 * time.Second); time.Now().Before(end); time.Sleep(20 * time.Millisecond) {
		if ok() {
			return
		}
	}
	l.Fatalf("waited 30 s for %s", what)
}

// needsRun skips a test on a Linux with no keyring: an update stops there before it does anything.
func (l *lab) needsRun() {
	l.set("EASEL_CHROME=" + self())
	if isLinux {
		if out, _ := l.easel("ABC101", "--agent"); strings.HasPrefix(out, "NO_KEYRING") {
			l.Skip("no desktop keyring")
		}
	}
}

// ---- Canvas data, and the browser script's side of a run

func unitData(t *testing.T, name string) map[string]any {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("..", "core", "testdata", name+".json"))
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatal(err)
	}
	return m
}

func toJSON(v any) []byte { b, _ := json.Marshal(v); return b }

type browser struct {
	*lab
	base, run string
}

func (b browser) send(method, path, origin string, body []byte) (int, string) {
	b.Helper()
	r, _ := http.NewRequest(method, b.base+path, bytes.NewReader(body))
	if origin != "" {
		r.Header.Set("Origin", origin)
	}
	w, err := http.DefaultClient.Do(r)
	if err != nil {
		return 0, err.Error()
	}
	defer w.Body.Close()
	out, _ := io.ReadAll(w.Body)
	return w.StatusCode, string(out)
}

func (b browser) get(path string) (int, string) { b.Helper(); return b.send("GET", path, site, nil) }

func (b browser) post(path string, body []byte) (int, string) {
	b.Helper()
	return b.send("POST", path, site, body)
}

// plan sends the Canvas data of one unit and gives the ids of the files to send.
func (b browser) plan(code string, data map[string]any) []string {
	b.Helper()
	_, out := b.post("/bundle?unit="+code+"&run="+b.run, toJSON(data))
	var p struct {
		Need  []string
		Error string
	}
	if json.Unmarshal([]byte(out), &p) != nil || p.Error != "" {
		b.Fatalf("the plan failed: %s", out)
	}
	return p.Need
}

// deliver sends a unit as the browser script does, and gives the helper's answer to each file.
func (b browser) deliver(code string, data map[string]any, blobs map[string]string) map[string]int {
	b.Helper()
	codes := map[string]int{}
	var mu sync.Mutex
	var wg sync.WaitGroup
	for _, fid := range b.plan(code, data) {
		s := blobs[fid]
		if s == "" {
			s = "xxxxxxxxxx"
		}
		wg.Add(1)
		go func() { // files arrive at the same time
			defer wg.Done()
			c, _ := b.post("/file?unit="+code+"&id="+fid+"&run="+b.run, []byte(s))
			mu.Lock()
			codes[fid] = c
			mu.Unlock()
		}()
	}
	wg.Wait()
	b.post("/done?unit="+code+"&run="+b.run, []byte("{}"))
	return codes
}

func (b browser) allDone() {
	b.Helper()
	b.post("/all_done?run="+b.run, []byte(`{"lines": [], "viewer": []}`))
}

// record waits for the record of the newest run, and gives the browser's side of it.
func (l *lab) browser(home string) browser {
	l.Helper()
	var b browser
	l.until("the helper", func() bool {
		found, _ := filepath.Glob(filepath.Join(home, "runs", "*", "status.json"))
		for _, f := range found {
			var s status
			raw, _ := os.ReadFile(f)
			if json.Unmarshal(raw, &s) == nil && s.Port > 0 && s.State != "finished" {
				b = browser{l, "http://127.0.0.1:" + itoa(s.Port), filepath.Base(filepath.Dir(f))}
				return true
			}
		}
		return false
	})
	return b
}

func itoa(n int) string { return string(toJSON(n)) }

// ---- a release to update from

var built struct {
	sync.Once
	dir string
	err error
}

// program builds this computer's easel program with another version, and gives its path.
func program(t *testing.T, version string) string {
	t.Helper()
	built.Do(func() { built.dir, built.err = os.MkdirTemp("", "easel-build-") })
	p := filepath.Join(built.dir, version, ProgramName(runtime.GOOS, runtime.GOARCH))
	if isFile(p) {
		return p
	}
	c := exec.Command("go", "build", "-ldflags", "-X github.com/adamalshoomary/easel/easel.version="+version, "-o", p, "github.com/adamalshoomary/easel/easel/program")
	if out, err := c.CombinedOutput(); err != nil {
		t.Fatalf("%s\n%s", err, out)
	}
	return p
}

func folderServer(t *testing.T, dir string) string {
	s := httptest.NewServer(http.FileServer(http.Dir(dir)))
	t.Cleanup(s.Close)
	return s.URL
}

func freePort(t *testing.T) int {
	l, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port
}

// fakeSite is a Canvas that knows one student while in is true.
func fakeSite(t *testing.T, in *bool) string {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/api/v1/users/self" && *in:
			_, _ = io.WriteString(w, `{"id": 1}`)
		case strings.HasPrefix(r.URL.Path, "/api/"):
			w.WriteHeader(401)
		default:
			w.Header().Set("Content-Type", "text/html")
			_, _ = io.WriteString(w, "<title>Canvas</title>")
		}
	}))
	t.Cleanup(s.Close)
	return s.URL
}

// chromeOn gives the Chrome program that runs on a profile, or 0.
func chromeOn(profile string) int {
	if isWindows {
		return 0
	}
	link, err := os.Readlink(filepath.Join(profile, "SingletonLock"))
	if err != nil {
		return 0
	}
	n := 0
	_ = json.Unmarshal([]byte(link[strings.LastIndexByte(link, '-')+1:]), &n)
	return n
}
