package app

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"html"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/chrome"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// ---- the helper's web server, as the browser script drives it

// started runs `easel start` and gives the browser's side of the run.
func (l *lab) started(code, notes string) (browser, string) {
	l.Helper()
	out, exit := l.easel("start", code, "--root", notes, "--canvas", site, "--no-update")
	m := regexp.MustCompile(`(?m)^RUN: (\S+)\nLOADER: await \(async\(\)=>\{const P=(\d+),`).FindStringSubmatch(out)
	if exit != 0 || m == nil {
		l.Fatalf("start gave %d:\n%s", exit, out)
	}
	return browser{l, "http://127.0.0.1:" + m[2], m[1]}, out
}

func staging() map[string]bool {
	found, _ := filepath.Glob(filepath.Join(os.TempDir(), "easel-*"))
	out := map[string]bool{}
	for _, f := range found {
		if stagingName.MatchString(filepath.Base(f)) {
			out[f] = true
		}
	}
	return out
}

func TestEachWaitReportsItsOwnRun(t *testing.T) {
	l := newLab(t)
	before := staging()
	other := unitData(t, "unit")
	other["unit"] = "XYZ202"
	other["course"].(map[string]any)["id"] = 10
	other["course"].(map[string]any)["name"] = "XYZ202_26se2 Other Unit"
	n1, n2 := real(t.TempDir()), real(t.TempDir())
	one, _ := l.started("ABC101", n1)
	two, _ := l.started("XYZ202", n2)
	l.equal(l.read(l.path("last")), two.run)

	code, js := one.get("/scrape.js?run=" + one.run)
	l.equal(code, 200)
	l.has(js, `"run": "`+one.run+`"`, "const CFG = {")
	code, _ = one.send("POST", "/log", "https://evil.example", []byte("x"))
	l.equal(code, 403)
	code, _ = one.get("/scrape.js?run=" + two.run)
	l.equal(code, 404)

	codes := one.deliver("ABC101", unitData(t, "unit"), nil)
	l.equal(len(codes), 4) // the picture stays on Canvas
	for _, c := range codes {
		l.equal(c, 200)
	}
	two.deliver("XYZ202", other, nil)
	one.allDone()
	two.allDone()
	a, _ := l.easel("wait", "--run", one.run, "--max", "60")
	b, _ := l.easel("wait", "--run", two.run, "--max", "60")
	l.has(a, "1 of 1 unit updated", "ABC101", n1)
	l.lacks(a, "XYZ202")
	l.has(b, "XYZ202", n2)
	l.lacks(b, "ABC101")
	last, _ := l.easel("wait", "--max", "60") // no id: the last run started
	l.equal(last, b)
	out, _ := l.easel("wait", "--run", "20000101-000000-0000")
	l.has(out, "NO_RUN")
	for d := range staging() {
		if !before[d] && !isFile(d) {
			l.until("the temporary folder to go", func() bool { return !isDir(d) })
		}
	}
}

// serve sends one unit through the helper and gives the settings for the browser, the summary and the answers to the files.
func (l *lab) serve(data map[string]any, blobs map[string]string) (cfg map[string]any, out string, codes map[string]int) {
	l.Helper()
	b, _ := l.started("ABC101", l.notes)
	_, js := b.get("/scrape.js?run=" + b.run)
	js, _, _ = strings.Cut(js[strings.Index(js, "const CFG = ")+len("const CFG = "):], ";\n")
	var c struct{ Units []map[string]any }
	if err := json.Unmarshal([]byte(js), &c); err != nil {
		l.Fatal(err)
	}
	codes = b.deliver("ABC101", data, blobs)
	b.allDone()
	out, _ = l.easel("wait", "--run", b.run, "--max", "60")
	return c.Units[0], out, codes
}

func (l *lab) note(pattern string) string {
	l.Helper()
	found, _ := filepath.Glob(filepath.Join(l.notes, "ABC101*", pattern))
	if len(found) != 1 {
		l.Fatalf("%s: %v", pattern, found)
	}
	return l.read(found[0])
}

func TestSkipThenFailedReadKeepsTheLastGoodData(t *testing.T) {
	l := newLab(t)
	a := unitData(t, "full-read")
	a["scraped_at"] = time.Now().UTC().Add(-time.Hour).Format("2006-01-02T15:04:05Z")
	cfg, out, _ := l.serve(a, nil)
	l.equal(cfg["full"], "first")
	l.has(out, "1 of 1 unit updated", "full read.")
	b := unitData(t, "full-read") // the pages kept their times, and Canvas did not answer the submissions read
	for _, m := range b["modules"].([]any) {
		items := m.(map[string]any)["items"].([]any)
		for i := range items {
			if it := items[i].(map[string]any); it["type"] == "Page" {
				items[i] = map[string]any{"id": it["id"], "type": "Page", "title": it["title"], "page_url": it["page_url"], "html_url": it["html_url"], "reused": true}
			}
		}
	}
	b["check"] = map[string]any{"mode": "changed", "reason": nil}
	b["media"] = map[string]any{"att:77": map[string]any{"reused": true, "title": "Lecture 1.mp4"}}
	for _, x := range b["assignments"].([]any) {
		x.(map[string]any)["submission"] = nil
	}
	b["api_status"] = map[string]any{"submissions": 503}
	b["feedback_candidates"] = []any{}
	delete(b["files"].(map[string]any), "601")
	delete(b["files"].(map[string]any), "602")
	cfg, out, _ = l.serve(b, nil)
	l.equal(len(cfg["prev"].(map[string]any)), 3)
	l.has(out, "checked by last-changed times, last full read", "your submissions and marks (HTTP 503): kept from")
	l.has(l.note("2 Assessments/Assignment 1*.md"), "> [!success] 15 / 20 (75%)\n")
	l.has(l.note("3 Weeks/Week 01*.md"), "Hello. Slides:")
	l.has(l.read(l.path("bundles", "canvas.example.edu", "ABC101.json")), `"score": 15`, "Hello. Slides:")
}

func TestWebPageInPlaceOfADownload(t *testing.T) {
	l := newLab(t)
	data := func(updated string) map[string]any {
		b := unitData(t, "unit")
		f := b["files"].(map[string]any)["502"].(map[string]any)
		f["size"], f["updated_at"] = 116717, updated
		return b
	}
	page := "<!DOCTYPE html>\n<html><head><title>Dashboard</title></head>" + strings.Repeat(" ", 40000)
	pdf := "%PDF-1.4\n" + strings.Repeat("x", 116708)
	_, out, codes := l.serve(data("2026-07-01T00:00:00Z"), map[string]string{"502": page}) // nothing earlier to keep, so the note links Canvas
	l.equal(codes["502"], 422)
	l.has(out, "INCOMPLETE", "1 file did not download (Canvas sent a web page in place of the file): 1 linked to Canvas", "the update is incomplete, run easel again later")
	l.has(l.note("3 Weeks/Week 01*.md"), "/courses/9/files/502)")
	_, out, _ = l.serve(data("2026-07-01T00:00:00Z"), map[string]string{"502": pdf})
	l.lacks(out, "INCOMPLETE")
	_, out, codes = l.serve(data("2026-10-20T00:00:00Z"), map[string]string{"502": page}) // a new version arrives as a web page: the last good copy stays
	l.equal(codes["502"], 422)
	l.has(out, "1 last good copy kept")
	l.equal(l.note("Files/Week 01/Week 1 slides (final).pdf"), pdf)
}

func TestCancelKeepsNotesAndSaysWhy(t *testing.T) {
	l := newLab(t)
	l.serve(unitData(t, "unit"), nil)
	was := l.note("2 Assessments/Assignment 1*.md")
	l.inside()
	h, err := startHelper(&options{root: l.notes, canvas: site, words: []string{"ABC101"}}, newID(), firstPort, false, nil, func(string) {})
	if err != nil {
		t.Fatal(err)
	}
	b := browser{l, "http://127.0.0.1:" + itoa(h.port), h.record.id}
	data := unitData(t, "unit")
	data["assignments"].([]any)[0].(map[string]any)["submission"].(map[string]any)["score"] = 18 // a change that the cancel must not write
	b.plan("ABC101", data)
	h.stop("you cancelled the run")
	<-h.finished
	sum := h.record.status().Summary
	l.has(sum, "0 of 1 unit updated", "- ABC101: not updated: you cancelled the run.")
	l.lacks(sum, "FAILED")
	l.equal(l.note("2 Assessments/Assignment 1*.md"), was)
}

func TestOldEmptyFoldersAreRemoved(t *testing.T) {
	tag := strings.ReplaceAll(newID(), "-", "")
	at := func(n string) string { return filepath.Join(os.TempDir(), n+tag) }
	empty, full, fresh, other := at("easel-ABC101-aa"), at("easel-ABC101-bb"), at("easel-ABC101-cc"), at("easel-other-x-")
	old := time.Now().Add(-48 * time.Hour)
	for _, d := range []string{empty, full, fresh, other} {
		_ = os.Mkdir(d, 0o777)
		defer os.RemoveAll(d)
	}
	_ = os.WriteFile(filepath.Join(full, "601"), []byte("x"), 0o666)
	for _, d := range []string{empty, full, other} {
		_ = os.Chtimes(d, old, old)
	}
	clearStaging()
	if isDir(empty) || !isDir(full) || !isDir(fresh) || !isDir(other) {
		t.Error("easel removed the wrong temporary folders")
	}
}

// ---- who runs the command, and what it asks for

func TestAgentGetsNeededLinesAndNoWindow(t *testing.T) {
	l := newLab(t)
	out, code := l.easel("run", "ABC101", "--canvas", site)
	l.has(out, "CHROME_NEEDED", "Nothing was read")
	l.equal(code, exitNeeds)
	l.needsRun()
	out, code = l.easel("ABC101")
	l.has(out, "CANVAS_NEEDED")
	l.equal(code, exitNeeds)
	out, code = l.easel("run", "ABC101", "--canvas", site, "--agent") // no sign-in yet: nothing is read and no Chrome starts
	l.has(out, "SIGNIN_NEEDED", " signin")
	l.equal(code, exitSignIn)
	l.equal(isDir(l.path("chrome")), false)
	l.empty(l.notes)
	out, code = l.easel("run", "ABC101", "--canvas", "not an address", "--agent")
	l.has(out, "is no Canvas address")
	l.equal(code, exitNeeds)
}

func TestWrongWordsAreNamed(t *testing.T) {
	l := newLab(t)
	for _, x := range []struct{ args, want string }{{"run", "give the unit codes"}, {"ABC101 --fast", "--fast"}, {"wait --max soon", "--max"},
		{"install --path maybe", "--path"}, {"version now", "now"}, {"ABC101 --root", "needs a value"}, {"refresh A --reset-edited=1", "takes no value"}} {
		out, code := l.easel(strings.Fields(x.args)...)
		l.has(out, "easel: ", x.want)
		l.equal(code, exitNeeds)
	}
	out, code := l.easel()
	l.has(out, "easel copies your Canvas units into Markdown notes.", "IFB201 IFB220")
	l.equal(code, 0)
	o, err := parse(strings.Fields("ifb201 --root=/a --full IFB220 --port 9000"))
	if err != nil || o.cmd != "run" || strings.Join(o.words, " ") != "ifb201 IFB220" || o.root != "/a" || !o.full || o.port != 9000 {
		t.Errorf("%+v %v", o, err)
	}
}

// quits runs f and gives the exit code that it stops with, or -1.
func quits(f func()) (code int) {
	code = -1
	defer func() {
		if s, ok := recover().(stop); ok {
			code = s.code
		}
	}()
	f()
	return
}

func TestTheHomeFolderIsNeverSearched(t *testing.T) {
	l := newLab(t)
	l.inside()
	_ = os.MkdirAll(filepath.Join(l.home, "Desktop", "ABC101 Unit"), 0o777)
	l.Chdir(l.home)
	l.equal(quits(func() { prepare(&options{canvas: site, words: []string{"ABC101"}}, false) }), exitNeeds)
	core.Remember(func(s *core.Settings) { s.Canvas, s.Root = site, l.notes })
	o := &options{words: []string{"ABC101"}}
	l.equal(quits(func() { prepare(o, false) }), -1)
	l.equal(o.root, l.notes)
	l.equal(o.canvas, site)
	l.Chdir(filepath.Join(l.home, "Desktop")) // a folder that holds the unit wins over the remembered one
	o = &options{words: []string{"ABC101"}}
	prepare(o, false)
	l.equal(o.root, filepath.Join(l.home, "Desktop"))
}

// answers makes a student type these lines.
func answers(t *testing.T, lines ...string) {
	old := typed.lines
	c := make(chan string, len(lines))
	for _, s := range lines {
		c <- s
	}
	close(c)
	typed.once.Do(func() {})
	typed.lines = c
	t.Cleanup(func() { typed.lines = old })
}

func TestTerminalAsksForTheSiteAndTheFolder(t *testing.T) {
	l := newLab(t)
	l.inside()
	l.Chdir(l.notes)
	answers(t, "", "canvas.example.edu")
	o := &options{words: []string{"ABC101"}}
	prepare(o, true)
	l.equal(o.root, l.notes)
	l.equal(o.canvas, site)
	l.equal(l.config()["root"], l.notes)
	answers(t) // nobody at the terminal
	l.equal(quits(func() { askCanvas() }), exitNeeds)
	l.equal(offerBookmark(&options{canvas: site}), exitSignIn)
	answers(t, "n")
	l.equal(offerBookmark(&options{canvas: site}), exitSignIn)
}

func TestAnAgentIsNoTerminal(t *testing.T) {
	for _, n := range agentNames {
		t.Run(n, func(t *testing.T) {
			t.Setenv(n, "1")
			if atTerminal(false) {
				t.Error("an agent counts as a student at a terminal")
			}
		})
	}
	if atTerminal(true) {
		t.Error("--agent counts as a student at a terminal")
	}
}

func TestSecondRunIsRefused(t *testing.T) {
	l := newLab(t)
	l.needsRun()
	l.inside()
	free := takeLock()
	for _, args := range [][]string{{"ABC101", "--canvas", site, "--agent"}, {"signin", "--canvas", site, "--agent"}} {
		out, code := l.easel(args...)
		l.has(out, "BUSY")
		l.equal(code, exitNeeds)
	}
	free()
	takeLock()()
}

func TestSandbox(t *testing.T) {
	l := newLab(t)
	for _, args := range []string{"IFB101 --agent --background --canvas " + site, "start IFB101 --canvas " + site, "signin --agent", "bookmark --agent"} {
		c := l.command(strings.Fields(args)...)
		c.Env = append(c.Env, "CODEX_SANDBOX=seatbelt")
		b, _ := c.CombinedOutput()
		l.has(string(b), "SANDBOXED: the agent ran easel inside its sandbox.", "Nothing was read.")
		l.equal(strings.Count(string(b), "\n"), 1)
		l.equal(c.ProcessState.ExitCode(), exitNeeds)
	}
	l.equal(isDir(l.path()), false)
	if runtime.GOOS == "windows" || os.Geteuid() == 0 {
		return // folder modes do not stop this user
	}
	_ = os.Chmod(l.home, 0o555) // another agent's sandbox refuses a write, with no variable that names it
	defer os.Chmod(l.home, 0o755)
	for _, args := range []string{"IFB101 --agent --background --canvas " + site, "bookmark --canvas " + site, "scale --canvas " + site + " --set A:50"} {
		out, code := l.easel(strings.Fields(args)...)
		l.equal(code, exitNeeds)
		l.has(out, "SANDBOXED: easel could not write", l.path(), "Run the same command again outside the sandbox")
		l.lacks(out, "goroutine")
	}
}

// ---- runs in the background

func TestBackgroundRunThatStopsAtOnce(t *testing.T) {
	l := newLab(t)
	out, code := l.easel("ABC101", "--agent", "--background")
	l.has(out, "CHROME_NEEDED")
	l.equal(code, exitNeeds)
	found, _ := filepath.Glob(l.path("background", "*", "end"))
	l.equal(len(found), 1)
	l.equal(l.read(found[0]), "2")
}

func (l *lab) backgroundBookmark() (id, out string) {
	l.Helper()
	l.write(l.path("config.json"), `{"canvas": "`+site+`", "bookmark": true}`)
	out, code := l.easel("ABC101", "--agent", "--background", "--root", l.notes)
	l.equal(code, 0)
	m := regexp.MustCompile(`(?m)^BOOKMARK_CLICK: ask the student to click .*\nSTILL_RUNNING: .* wait --run (\S+) to follow it\.$`).FindStringSubmatch(out)
	if m == nil {
		l.Fatal(out)
	}
	return m[1], out
}

func TestBackgroundBookmarkRun(t *testing.T) {
	l := newLab(t)
	id, out := l.backgroundBookmark()
	more, _ := l.easel("wait", "--run", id, "--max", "1") // the next wait prints only new lines
	l.equal(strings.TrimSpace(more), strings.TrimSpace(out[strings.LastIndex(out, "STILL_RUNNING"):]))
	pid, _ := readNumber(l.path("background", id, "pid"))
	p, _ := os.FindProcess(pid)
	_ = p.Kill() // the program ends with no summary, as when the system stops it
	l.until("the program to end", func() bool { return !alive(pid) })
	out, code := l.easel("wait", "--run", id, "--max", "10")
	l.has(out, "easel stopped without a summary")
	l.equal(code, exitFailed)
	l.empty(l.notes)
}

func TestStoppedBackgroundRunEndsTruthfully(t *testing.T) {
	if isWindows {
		t.Skip("a stop from another program is not a Windows matter")
	}
	l := newLab(t)
	id, _ := l.backgroundBookmark()
	pid, _ := readNumber(l.path("background", id, "pid"))
	p, _ := os.FindProcess(pid)
	_ = p.Signal(os.Interrupt)
	out, code := l.easel("wait", "--run", id, "--max", "60")
	l.equal(code, exitCancelled)
	l.has(out, "- ABC101: not updated: you cancelled the run.")
}

// ---- the bookmark

func TestSwitchToTheBookmark(t *testing.T) {
	l := newLab(t)
	out, code := l.easel("bookmark", "--agent")
	l.has(out, "CANVAS_NEEDED")
	l.equal(code, exitNeeds)
	out, code = l.easel("bookmark", "--canvas", site, "--agent")
	l.equal(code, 0)
	l.has(out, "BOOKMARK_ADD", "To use a saved sign-in instead", "file:///")
	l.equal(l.config()["bookmark"], true)
	page := l.read(l.path("bookmark.html"))
	href := html.UnescapeString(regexp.MustCompile(`id="bookmark" href="([^"]+)"`).FindStringSubmatch(page)[1])
	l.has(href, "javascript:void(")
	l.lacks(href, "#") // it would end the address early
	js, err := url.PathUnescape(strings.TrimPrefix(href, "javascript:"))
	if err != nil {
		t.Fatal(err)
	}
	l.has(js, `C = "`+site+`"`, "canvadocs") // the viewer step travels with the bookmark
	l.lacks(page, "__SITE__", "__ADDRESS__", "__RUN__", "__BAR__", "__MANAGER__", "__VIEWER__", "__ID__")
	_ = os.MkdirAll(l.path("chrome", "Default"), 0o777) // a saved sign-in on disk stays, and the line says where
	out, _ = l.easel("bookmark", "--agent")
	l.has(out, "saved sign-in stays in")
	// A bookmark from 5.1.0 for the same site is still the current one.
	if _, id := bookmarkScript("https://canvas.qut.edu.au"); id != "6619062a8a" {
		t.Logf("the bookmark changed: its id is %s now, so students are asked to add the new button", id)
	}
}

func (l *lab) bookmarkRun(o *options) (b browser, end func() int) {
	l.Helper()
	l.inside()
	o.root, o.canvas, o.words, o.port = l.notes, site, []string{"ABC101"}, firstPort
	code := make(chan int, 1)
	go func() { code <- bookmarkRun(o, true) }()
	return l.browser(l.path()), func() int {
		select {
		case c := <-code:
			return c
		case <-time.After(30 * time.Second):
			l.Fatal("the bookmark run did not end")
			return -1
		}
	}
}

func shorten(t *testing.T, d *time.Duration, to time.Duration) {
	old := *d
	*d = to
	t.Cleanup(func() { *d = old })
}

func TestABookmarkRunWaitsForItsOwnClick(t *testing.T) {
	l := newLab(t)
	shorten(t, &clickLimit, 3*time.Second)
	b, end := l.bookmarkRun(&options{})
	code, body := b.get("/bookmark")
	l.equal(code, 200)
	l.equal(body, `{"easel":"bookmark","run":"`+b.run+`","units":["ABC101"],"waiting":true}`)
	for path, origin := range map[string]string{"/bookmark": "https://evil.example", "/bookmark?x": "", "/scrape.js?run=another-run": site, "/scrape.js": site} {
		code, _ := b.send("GET", path, origin, nil)
		l.equal(code, 404)
	}
	_, body = b.get("/bookmark")
	l.has(body, `"waiting":true`) // a refused request does not take the run
	l.equal(end(), exitFailed)    // nobody clicks
	l.has(newRecord(b.run).status().Summary, "- ABC101: not updated: nobody clicked the easel bookmark within")
	l.empty(l.notes)
}

func TestASilentTabEndsTheRun(t *testing.T) {
	l := newLab(t)
	shorten(t, &tabSilence, time.Second)
	b, end := l.bookmarkRun(&options{})
	code, js := b.get("/scrape.js?run=" + b.run + "&bookmark=0000000000")
	l.equal(code, 200)
	l.has(js, "const CFG")
	l.equal(end(), exitFailed) // the tab says nothing more
	l.has(newRecord(b.run).status().Summary, "- ABC101: not updated: the Canvas tab closed or left Canvas during the run.")
}

// ---- install and update

func (l *lab) install(version string) {
	l.Helper()
	l.program = program(l.T, version)
	if out, code := l.easel("install", "--path", "no"); code != 0 {
		l.Fatal(out)
	}
	l.program = l.path("bin", filepath.Base(programPath()))
}

func (l *lab) skills() []string {
	return []string{filepath.Join(l.home, ".claude", "skills", "easel"), filepath.Join(l.home, ".agents", "skills", "easel")}
}

func TestInstallAsksOnceAndTheCommandRuns(t *testing.T) {
	l := newLab(t)
	l.set("PATH="+filepath.Join(l.home, "nothing"), "SHELL=/bin/zsh")
	l.program = program(t, "9.0.0")
	old := filepath.Join(l.skills()[0], "scripts") // an easel from before 6.0.0
	l.write(filepath.Join(old, "easel.py"), "x")
	l.write(filepath.Join(old, "my own.txt"), "mine")
	l.write(filepath.Join(l.skills()[1], "scripts", "scrape.js"), "x")
	out, code := l.easel("install", "--agent")
	l.equal(code, 0)
	l.has(out, "easel 9.0.0 is installed.", "PATH_QUESTION")
	l.program = l.path("bin", filepath.Base(programPath()))
	for _, d := range l.skills() {
		for _, f := range kit.SkillFiles()[:2] {
			l.equal(l.read(filepath.Join(d, f[0])), f[1])
		}
		l.equal(l.read(filepath.Join(d, "VERSION")), "9.0.0\n")
	}
	l.equal(isFile(filepath.Join(old, "easel.py")), false)
	l.equal(l.read(filepath.Join(old, "my own.txt")), "mine") // easel removes its own files only
	l.equal(isDir(filepath.Join(l.skills()[1], "scripts")), false)
	out, _ = l.easel("version")
	l.equal(strings.TrimSpace(out), "9.0.0")
	if isWindows {
		return // the rest reads a shell settings file
	}
	rc := filepath.Join(l.home, ".zshrc")
	l.equal(isFile(rc), false) // no change before a yes
	out, _ = l.easel("install", "--path", "yes")
	l.has(out, "added its folder to the command path in ~/.zshrc")
	line := `export PATH="$HOME/.easel/bin:$PATH"  # added by easel` + "\n"
	l.equal(l.read(rc), line)
	out, _ = l.easel("install", "--path", "yes") // a second yes adds nothing
	l.equal(l.read(rc), line)
	l.lacks(out, "PATH_QUESTION")
	out, _ = l.easel("bookmark", "--agent", "--canvas", site) // typed by its path, it names the path
	l.has(out, "run "+l.program+" signin.")
	l.set("PATH=" + l.path("bin"))
	out, _ = l.easel("bookmark", "--agent", "--canvas", site)
	l.has(out, "run easel signin.")
}

func TestNoMeansNoQuestionAgain(t *testing.T) {
	l := newLab(t)
	l.install("9.0.0")
	l.equal(l.config()["path"], "no")
	out, _ := l.easel("install", "--agent")
	l.has(out, "install --path yes")
	l.lacks(out, "PATH_QUESTION")
	l.equal(isFile(filepath.Join(l.home, ".zshrc")), false)
}

func TestShellSettingsFile(t *testing.T) {
	if isWindows {
		t.Skip("shell settings files are for macOS and Linux")
	}
	l := newLab(t)
	l.inside()
	for shell, want := range map[string]string{"/bin/zsh": ".zshrc", "/usr/bin/fish": ".config/fish/conf.d/easel.fish", "/bin/sh": ".profile", "": ".profile"} {
		t.Setenv("SHELL", shell)
		file, line := shellSettings()
		l.equal(file, filepath.Join(l.home, want))
		if strings.HasSuffix(want, "fish") {
			l.equal(line, `fish_add_path -g "$HOME/.easel/bin"  # added by easel`)
		}
	}
	t.Setenv("SHELL", "/bin/bash")
	want := ".bashrc"
	if isMac { // a new .bash_profile would stop bash from reading the student's .profile
		l.write(filepath.Join(l.home, ".profile"), "# the student's own\n")
		want = ".profile"
	}
	file, line := shellSettings()
	l.equal(file, filepath.Join(l.home, want))
	l.write(file, "# no new line at the end")
	if _, err := addToPath(); err != nil {
		t.Fatal(err)
	}
	l.equal(l.read(file), "# no new line at the end\n"+line+"\n")
}

// publish makes a release that holds one program, and gives its address.
func publish(t *testing.T, version, holds string) (dir, address string) {
	dir = t.TempDir()
	b, err := os.ReadFile(program(t, holds))
	if err != nil {
		t.Fatal(err)
	}
	name := ProgramName(runtime.GOOS, runtime.GOARCH)
	h := sha256.Sum256(b)
	for n, s := range map[string]string{name: string(b), "VERSION": version + "\n", "SHA256SUMS": hex.EncodeToString(h[:]) + "  " + name + "\n"} {
		if err := os.WriteFile(filepath.Join(dir, n), []byte(s), 0o666); err != nil {
			t.Fatal(err)
		}
	}
	return dir, folderServer(t, dir)
}

func TestUpdate(t *testing.T) {
	l := newLab(t)
	l.install("9.0.0")
	version := func() string { out, _ := l.easel("version"); return strings.TrimSpace(out) }
	try := func(address string) string {
		t.Helper()
		l.set("EASEL_FROM=" + address)
		out, code := l.easel("update")
		l.equal(code, 0)
		found, _ := filepath.Glob(l.path("bin", ".update-*"))
		l.equal(len(found), 0)
		return out
	}
	l.has(try("http://127.0.0.1:1"), "Couldn't check for updates")
	dir, bad := publish(t, "9.10.0", "9.10.0")
	name := ProgramName(runtime.GOOS, runtime.GOARCH)
	l.write(filepath.Join(dir, name), "a damaged download")
	l.has(try(bad), "easel 9.10.0 is out, but it did not install (the download does not match its hash). Carrying on with 9.0.0.")
	_, wrong := publish(t, "9.10.0", "9.0.0") // a release whose program is not its VERSION
	l.has(try(wrong), "the new program does not run on this computer", "Carrying on with 9.0.0")
	_ = os.Remove(filepath.Join(dir, "SHA256SUMS"))
	l.has(try(bad), "SHA256SUMS: HTTP 404")
	l.equal(version(), "9.0.0")
	_, good := publish(t, "9.10.0", "9.10.0")
	l.has(try(good), "easel updated from 9.0.0 to 9.10.0.")
	l.equal(version(), "9.10.0")
	for _, d := range l.skills() {
		l.equal(l.read(filepath.Join(d, "VERSION")), "9.10.0\n")
	}
	l.write(filepath.Join(l.skills()[1], "SKILL.md"), "damaged") // the next check repairs a skill folder
	l.has(try(good), "easel 9.10.0 is up to date.")
	l.equal(l.read(filepath.Join(l.skills()[1], "SKILL.md")), kit.SkillFiles()[0][1])
	_, older := publish(t, "9.9.9", "9.0.0")
	l.has(try(older), "is up to date") // 9.9.9 is older than 9.10.0
}

func TestARunGoesOnWithTheNewProgram(t *testing.T) {
	l := newLab(t)
	l.install("9.0.0")
	_, address := publish(t, "9.1.0", "9.1.0")
	var env []string
	for _, v := range l.env {
		if v != "EASEL_NO_UPDATE=1" {
			env = append(env, v)
		}
	}
	l.env = append(env, "EASEL_FROM="+address)
	b, _ := l.started2("ABC101")
	l.has(b, "easel updated from 9.0.0 to 9.1.0.", "easel 9.1.0 | Canvas "+site, "RUN: ")
	run := l.browser(l.path())
	run.deliver("ABC101", unitData(t, "unit"), nil)
	run.allDone()
	out, _ := l.easel("wait", "--run", run.run, "--max", "60")
	l.has(out, "easel 9.1.0: 1 of 1 unit updated")
}

func (l *lab) started2(code string) (string, int) {
	l.Helper()
	return l.easel("start", code, "--root", l.notes, "--canvas", site)
}

func TestNewer(t *testing.T) {
	for _, x := range []struct {
		a, b string
		want bool
	}{{"5.10.0", "5.9.9", true}, {"5.2.0", "5.2.0", false}, {"5.2", "5.1.9", true}, {"5.1.9", "5.2", false}, {"6.0.0 (2027-01-01)", "5.9.9", true}, {"", "5.0.0", false}} {
		if newer(x.a, x.b) != x.want {
			t.Errorf("newer(%q, %q) is %v", x.a, x.b, !x.want)
		}
	}
}

// ---- the grade scale

func TestTerminalAsksForTheScale(t *testing.T) {
	l := newLab(t)
	data := unitData(t, "unit")
	delete(data["course"].(map[string]any), "grading_scheme")
	_, out, _ := l.serve(data, nil)
	l.has(out, "SCALE_NEEDED canvas.example.edu")
	l.lacks(l.note("2 Assessments/Grades.md"), "HD")
	l.inside()
	answers(t, "")
	askScale(&options{canvas: site, root: l.notes, words: []string{"ABC101"}}) // Enter skips
	l.equal(l.config()["hosts"], nil)
	answers(t, "9:x", "2")
	askScale(&options{canvas: site, root: l.notes, words: []string{"ABC101"}})
	l.has(l.note("2 Assessments/Grades.md"), "| HD | 85% |")
	out, code := l.easel("scale", "--canvas", site, "--set", "Pass:50,Fail:0", "--title", "Pass or fail")
	l.equal(code, 0)
	l.has(out, "Saved the grade scale for canvas.example.edu: Pass from 50%, Fail from 0%")
	out, _ = l.easel("refresh", "ABC101", "--root", l.notes)
	l.has(out, "notes rewritten from the last Canvas data")
	l.has(l.note("2 Assessments/Grades.md"), "Grade scale: Pass or fail (from you).")
	out, code = l.easel("scale", "--canvas", site, "--set", "nonsense")
	l.has(out, "Give the scale as names and minimum percentages")
	l.equal(code, exitFailed)
}

// ---- Chrome

func TestHiddenChrome(t *testing.T) {
	exe := chrome.Find()
	if exe == "" {
		t.Skip("Google Chrome is not installed")
	}
	l := newLab(t)
	// Chrome never gets a home folder of the test's own: on a Mac it would offer to reset the user's keychain.
	t.Setenv("EASEL_HOME", l.path())
	var extra []string
	if isLinux {
		store := chrome.Keyring()
		if store == "" {
			t.Skip("no desktop keyring")
		}
		extra = []string{"--password-store=" + store}
	}
	in := true
	canvas := fakeSite(t, &in)
	makeProfile()
	tab, how, err := openCanvas(exe, extra, canvas, t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	l.equal(how, "in")
	var agent string
	if err := tab.JS("navigator.userAgent", time.Minute, &agent); err != nil {
		t.Error(err)
	}
	l.has(agent, "Chrome/")
	l.lacks(agent, "Headless")
	in = false
	how, err = signState(tab, canvas)
	l.equal(how, "out")
	l.equal(err, nil)
	tab.Tidy()
	pid := tab.Pid()
	tab.Close()
	l.equal(alive(pid), false)

	// A program that ends without closing Chrome leaves no Chrome.
	in = true
	if isWindows {
		return // the whole-command test checks this on Windows
	}
	l.set("EASEL_CHROME="+exe, "EASEL_HOME="+l.path(), "HOME="+os.Getenv("HOME"))
	c := l.command("ABC101", "--agent", "--canvas", canvas, "--root", l.notes)
	if err := c.Start(); err != nil {
		t.Fatal(err)
	}
	var stray int
	l.until("easel's Chrome", func() bool { stray = chromeOn(l.path("chrome")); return stray > 0 })
	_ = c.Process.Kill()
	_ = c.Wait()
	l.until("Chrome to end", func() bool { chrome.EndStray(l.path("chrome")); return !alive(stray) })
}

// Each marked document opens in Chrome as a page of its own, and all of them reach the helper's file. The pages come
// from a made-up document viewer. Chrome sends every name that ends in .localhost to this computer.
func TestMarkedDocumentsInChrome(t *testing.T) {
	exe := chrome.Find()
	if exe == "" {
		t.Skip("Google Chrome is not installed")
	}
	l := newLab(t)
	t.Setenv("EASEL_HOME", l.path())
	var extra []string
	if isLinux {
		store := chrome.Keyring()
		if store == "" {
			t.Skip("no desktop keyring")
		}
		extra = []string{"--password-store=" + store}
	}
	viewer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		part := strings.Split(r.URL.Path, "/")
		last := part[len(part)-1]
		body := `{"mergedDocumentId": "m"}`
		switch {
		case part[1] == "doc":
			w.Header().Set("Content-Type", "text/html")
			body = "<!doctype html><title>x</title><script>setTimeout(() => { window.DocViewer = {accessToken: '" + part[2] + "', documentId: '" + part[2] + "'}; }, 200)</script>"
		case part[1] == "pdf":
			body = "%PDF " + part[2]
		case last == "annotations":
			body = `{"data": [{"id": "1", "type": "point", "contents": "on ` + part[3] + `"}]}`
		case last == "is_ready":
			body = `{"ready": true}`
		case last == "single-use-download-link":
			body = `{"singleUseDownloadUrl": "/pdf/` + part[3] + `"}`
		}
		_, _ = io.WriteString(w, body)
	}))
	defer viewer.Close()
	address := strings.Replace(viewer.URL, "127.0.0.1", "canvadocs.localhost", 1)
	keys := []string{"one", "two", "three"}
	var docs []map[string]string
	for _, k := range keys {
		docs = append(docs, map[string]string{"key": k, "url": address + "/doc/" + k})
	}
	downloads, feedback := t.TempDir(), t.TempDir()
	in := true
	makeProfile()
	tab, how, err := openCanvas(exe, extra, fakeSite(t, &in), downloads)
	if err != nil {
		t.Fatal(err)
	}
	defer tab.Close()
	l.equal(how, "in")
	if _, err := tab.Go(docs[0]["url"] + "#easel=" + url.PathEscape(string(toJSON(map[string]any{"run": "r1", "docs": docs})))); err != nil {
		t.Fatal(err)
	}
	if err := viewDocuments(tab, "r1", downloads, feedback); err != nil {
		t.Fatal(err)
	}
	var got struct {
		Results []struct {
			Key, Status string
			PDF         []byte
			Annotations []struct{ Contents string }
		}
	}
	if err := json.Unmarshal([]byte(l.read(filepath.Join(feedback, "easel-feedback-r1.json"))), &got); err != nil {
		t.Fatal(err)
	}
	l.equal(len(got.Results), 3)
	for i, r := range got.Results {
		l.equal(r.Key+" "+r.Status+" "+string(r.PDF), keys[i]+" ok %PDF "+keys[i])
		l.equal(len(r.Annotations) == 1 && r.Annotations[0].Contents == "on "+keys[i], true)
	}
	left, _ := os.ReadDir(downloads)
	l.equal(len(left), 0)
}

func TestMicrosoftSigninErrorIsSpotted(t *testing.T) {
	for host, want := range map[string]bool{"login.microsoftonline.com": true, "sts.login.microsoft.com": true, "canvas.example.edu": false, "login.microsoftonline.com.evil.example": false} {
		if microsoftHost.MatchString(host) != want {
			t.Errorf("%s: %v", host, !want)
		}
	}
	if !signinCode.MatchString("Sign in\nAADSTS50020: User account does not exist in tenant.") || signinCode.MatchString("Sign in\nusername@qut.edu.au\nNext") {
		t.Error("the error code reads wrongly")
	}
	c := chrome.Place{URL: site + "/courses", State: "complete"}
	for p, want := range map[chrome.Place]bool{c: true, {URL: c.URL, State: "loading"}: false, {URL: site + "/login/saml", State: "complete"}: false, {URL: "https://other.example/", State: "complete"}: false} {
		if onCanvas(p, site) != want {
			t.Errorf("%v: %v", p, !want)
		}
	}
}

// The browser's first request and the run can write the status at the same time.
func TestThreadsShareOneStatusFile(t *testing.T) {
	l := newLab(t)
	l.inside()
	r := newRecord("r1")
	var all sync.WaitGroup
	for range 8 {
		all.Go(func() {
			for range 5 {
				r.set(func(s *status) { s.Viewer++ })
			}
		})
	}
	all.Wait()
	l.equal(r.status().Viewer, 40)
}

// The status says "waiting" before the browser can ask, so "running" is never overwritten.
func TestTheHelperIsWaitingBeforeItAnswers(t *testing.T) {
	l := newLab(t)
	l.inside()
	h, err := startHelper(&options{root: l.notes, canvas: site, words: []string{"ABC101"}}, newID(), firstPort, false, nil, func(string) {})
	if err != nil {
		t.Fatal(err)
	}
	l.equal(h.record.status().State, "waiting")
	b := browser{l, "http://127.0.0.1:" + itoa(h.port), h.record.id}
	code, _ := b.get("/scrape.js?run=" + b.run)
	l.equal(code, 200)
	l.equal(h.record.status().State, "running")
	h.stop("the test is over")
	<-h.finished
}

// Runs that start together share easel's own folder. Each gets a port, and none moves another's settings file away.
func TestRunsThatStartTogether(t *testing.T) {
	l := newLab(t)
	for range 4 {
		var all sync.WaitGroup
		out := make([]string, 6)
		for i := range out {
			root := t.TempDir()
			all.Go(func() {
				b, _ := l.command("start", "ABC101", "--root", root, "--canvas", site).CombinedOutput()
				out[i] = string(b)
			})
		}
		all.Wait()
		ports := map[string]bool{}
		for _, s := range out {
			l.has(s, "RUN: ")
			_, s, _ = strings.Cut(s, "const P=")
			s, _, _ = strings.Cut(s, ",")
			ports[s] = true
		}
		l.equal(len(ports), len(out))
		l.equal(l.config()["canvas"], site)
		found, _ := filepath.Glob(l.path("runs", "*", "status.json"))
		l.equal(len(found), len(out))
		for _, f := range found {
			var s status
			_ = json.Unmarshal([]byte(l.read(f)), &s)
			if p, err := os.FindProcess(s.Pid); err == nil && s.Pid > 0 {
				_ = p.Kill()
			}
		}
		_ = os.RemoveAll(l.path("runs"))
	}
}

// One marked document that goes wrong costs the student that document only.
func TestOneBadDocumentCostsThatDocumentOnly(t *testing.T) {
	var docs []json.RawMessage
	for _, k := range []string{"k1", "k2", "k3", "k4"} {
		docs = append(docs, json.RawMessage(`{"key": "`+k+`", "url": "https://x"}`))
	}
	collect := func(until time.Time, bad map[string]error) (string, error) {
		results, gone := collectDocuments(docs, until, func(_ int, d document) (json.RawMessage, error) {
			return d.failed("ok"), bad[d.Key]
		})
		var out []string
		for _, r := range results {
			var m map[string]string
			_ = json.Unmarshal(r, &m)
			out = append(out, m["key"]+" "+m["status"])
		}
		return strings.Join(out, ", "), gone
	}
	l, soon := &lab{T: t}, time.Now().Add(time.Hour)
	got, gone := collect(soon, map[string]error{"k2": errors.New("no answer")})
	l.equal(got, "k1 ok, k2 the document viewer gave no answer, k3 ok, k4 ok")
	l.equal(gone, nil)
	got, gone = collect(soon, map[string]error{"k3": chrome.ErrGone})
	l.equal(got, "k1 ok, k2 ok, k3 Chrome closed, k4 Chrome closed")
	l.equal(gone, chrome.ErrGone)
	_, gone = collect(soon, map[string]error{"k3": chrome.ErrCancelled})
	l.equal(gone, chrome.ErrCancelled)
	got, _ = collect(time.Now(), nil)
	l.equal(got, "k1 easel ran out of time, k2 easel ran out of time, k3 easel ran out of time, k4 easel ran out of time")
}

// Chrome closed: the helper takes the feedback that easel handed over just before the stop.
func TestFeedbackCountsAfterChromeCloses(t *testing.T) {
	l := newLab(t)
	l.inside()
	dir := t.TempDir()
	h, err := startHelper(&options{root: l.notes, canvas: site, words: []string{"ABC101"}}, newID(), firstPort, false, []string{dir}, func(string) {})
	if err != nil {
		t.Fatal(err)
	}
	b := browser{l, "http://127.0.0.1:" + itoa(h.port), h.record.id}
	b.deliver("ABC101", unitData(t, "unit"), nil)
	b.send("POST", "/all_done?run="+b.run, site, []byte(`{"lines": [], "viewer": ["7001-601"]}`))
	l.until("the viewer step", func() bool { return h.record.status().State == "viewer" })
	l.write(filepath.Join(dir, "easel-feedback-"+h.record.id+".json"), `{"easel": "feedback", "results": [{"key": "7001-601", "status": "Chrome closed"}]}`)
	h.stop("Chrome closed during the run")
	<-h.finished
	l.equal(h.record.status().FeedbackDone, true)
}

func TestACommandWithASpace(t *testing.T) {
	l := &lab{T: t}
	l.equal(asTyped(`C:\Users\sam\easel.exe`, true), `C:\Users\sam\easel.exe`)
	l.equal(asTyped(`C:\Users\Sam Lee\easel.exe`, true), `cmd /c "C:\Users\Sam Lee\easel.exe"`)
	l.equal(asTyped("/Users/Sam Lee/easel", false), `"/Users/Sam Lee/easel"`)
}
