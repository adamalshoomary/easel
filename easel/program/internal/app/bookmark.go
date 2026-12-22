package app

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"html"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/chrome"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// A student who wants no stored sign-in runs easel with a bookmark in their everyday Chrome. The command starts the
// helper and waits. A click on a Canvas page runs the browser script there, with the student's own session. When marked
// feedback is due, the page moves to the document viewer, and a second click there runs viewer.js. The bookmark carries
// viewer.js, because the viewer page would need a second permission to reach the helper.

//go:embed page/bookmark.js
var bookmarkJS string

//go:embed page/bookmark.html
var bookmarkHTML string

const clickMinutes = 10

var ( // tests shorten these
	clickLimit = clickMinutes * time.Minute
	tabSilence = 3 * time.Minute // with no word from the Canvas tab for this long, it closed or left Canvas
)

// compact takes the comment lines and the indentation out of a script. Each statement keeps its own line.
func compact(js string) string {
	var out []string
	for _, l := range strings.Split(strings.ReplaceAll(js, "\r\n", "\n"), "\n") {
		if l = strings.TrimSpace(l); l != "" && !strings.HasPrefix(l, "//") {
			out = append(out, l)
		}
	}
	return strings.Join(out, "\n")
}

// bookmarkScript is the bookmark's script for a Canvas site, and its id. The id changes when the script or the site
// changes, so a run can tell an old bookmark.
func bookmarkScript(canvas string) (js, id string) {
	site, _ := json.Marshal(canvas)
	js = strings.NewReplacer("__CANVAS__", string(site), "__FIRST__", strconv.Itoa(firstPort), "__PORTS__", strconv.Itoa(portCount),
		"__VIEWER__", compact(kit.Viewer())).Replace(compact(bookmarkJS))
	h := sha256.Sum256([]byte(js))
	id = hex.EncodeToString(h[:])[:10]
	return strings.ReplaceAll(js, "__ID__", `"`+id+`"`), id
}

// bookmarkAddress is the bookmark as Chrome stores it: one javascript: address. void() keeps the page on screen after the click.
func bookmarkAddress(canvas string) string {
	js, _ := bookmarkScript(canvas)
	return "javascript:" + core.Quote("void("+js+")", "(){}[];,:=+'!/*?&|<>.$")
}

func keys(mac, other string) string {
	if isMac {
		return mac
	}
	return other
}

func fileURL(p string) string {
	p = filepath.ToSlash(p)
	if !strings.HasPrefix(p, "/") {
		p = "/" + p
	}
	return (&url.URL{Scheme: "file", Path: p}).String()
}

// openInChrome opens one of easel's pages in the student's everyday Chrome.
func openInChrome(page string) bool {
	exe := chrome.Find()
	var cmd *exec.Cmd
	switch {
	case isMac:
		cmd = exec.Command("open", page)
		if i := strings.Index(exe, ".app/"); i > 0 {
			cmd = exec.Command("open", "-a", exe[:i+4], page)
		}
		return cmd.Run() == nil
	case exe != "": // Chrome hands the page to the window that is already open, or starts the everyday Chrome
		cmd = exec.Command(exe, fileURL(page))
	case isWindows:
		cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", page)
	default:
		cmd = exec.Command("xdg-open", page)
	}
	detach(cmd)
	return cmd.Start() == nil
}

// cmdBookmark switches this computer to the bookmark, and shows how to add it. easel's saved sign-in stays as it is.
func cmdBookmark(o *options) int {
	atTerm := atTerminal(o.agent)
	canvas := o.canvas
	if canvas == "" {
		canvas = core.Config().Canvas
	}
	if canvas == "" {
		if !atTerm {
			quit(exitNeeds, "CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run bookmark again with --canvas.")
		}
		canvas = askCanvas()
	}
	canvas = canvasSite(canvas)
	core.Remember(func(s *core.Settings) { s.Canvas, s.Bookmark = canvas, true })
	page := state("bookmark.html")
	text := strings.NewReplacer("__ADDRESS__", html.EscapeString(bookmarkAddress(canvas)), "__SITE__", html.EscapeString(canvas),
		"__RUN__", html.EscapeString(command("")), "__BAR__", keys("⌘ Shift B", "Ctrl Shift B"), "__MANAGER__", keys("⌘ Option B", "Ctrl Shift O")).Replace(bookmarkHTML)
	if err := writeFile(page, []byte(text)); err != nil {
		refuse(err)
	}
	from := "below"
	if atTerm && openInChrome(page) {
		from = "that opened"
	}
	first := "easel uses the bookmark from now on, for " + canvas + ". easel keeps no Canvas sign-in for bookmark runs."
	if !atTerm {
		first = "BOOKMARK_ADD: " + first + " Ask the student to open the page below in Chrome and follow the steps."
	}
	last := "To use a saved sign-in instead, run " + command("signin") + "."
	if hasSignIn() {
		last = "easel's saved sign-in stays in " + shortPath(profile()) + ". To use it again, run " + command("signin") + "."
	}
	say(strings.Join([]string{first,
		"Add the bookmark to Chrome once:",
		"1. Show the bookmarks bar in Chrome: press " + keys("Cmd+Shift+B", "Ctrl+Shift+B") + ".",
		"2. Drag the easel button to the bookmarks bar, from the page " + from + ": " + fileURL(page),
		"3. To update your notes, run " + command("") + " with your unit codes, then click the bookmark on any Canvas page.",
		"When marked feedback is due, click the bookmark once more, on the document viewer page.",
		last}, "\n"))
	return 0
}

// offerBookmark offers the bookmark in the terminal after a sign-in window closed with no sign-in. The bookmark reads
// Canvas in the student's everyday Chrome, so a school or work account on the computer does not reach the sign-in.
func offerBookmark(o *options) int {
	s, ok := ask("Use the easel bookmark instead? It reads Canvas in your everyday Chrome, where you may already be signed in. [Y/n]: ")
	if !ok || saidNo(s) {
		return exitSignIn
	}
	cmdBookmark(&options{canvas: o.canvas})
	if _, ok := ask("Press Enter when the easel button is in the bookmarks bar: "); !ok {
		return exitSignIn
	}
	return bookmarkRun(o, true)
}

// bookmarkRun is the whole update with the bookmark. The student's own Chrome reads Canvas, and easel keeps no sign-in.
func bookmarkRun(o *options, atTerm bool) int {
	dirs, asks := downloadFolders()
	id := o.run
	if id == "" {
		id = newID()
	}
	h, err := startHelper(o, id, o.port, true, dirs, func(s string) { say(s) })
	if err != nil {
		say("%s. Nothing was read.", capital(err.Error()))
		return exitFailed
	}
	why := watchBookmark(h, atTerm, asks)
	code := 0
	switch {
	case isCancelled() && why != "":
		code = exitCancelled
	case why != "":
		code = exitFailed
	}
	finish(o, h, why, code, atTerm)
	if _, now := bookmarkScript(o.canvas); h.bookmarkSeen != "" && h.bookmarkSeen != now {
		say("Your easel bookmark is from an older easel. Run %s and drag the new button to the bookmarks bar.", command("bookmark"))
	}
	return code
}

// watchBookmark tells the student when to click, until the helper has finished. It returns why the run stopped early, or "".
func watchBookmark(h *helper, atTerm, asks bool) string {
	tell := func(student, agent string) {
		if atTerm {
			say(student)
		} else {
			say("BOOKMARK_CLICK: " + agent)
		}
	}
	limit, minutes := clickLimit, strconv.Itoa(clickMinutes)+" minutes"
	tell("Click the easel bookmark on any Canvas page in Chrome. easel waits up to "+minutes+".",
		"ask the student to click the easel bookmark on any Canvas page in Chrome. easel waits up to "+minutes+" for the click.")
	since := time.Now()
	reading, login, viewed, sent := false, false, false, false
	for {
		select {
		case <-h.finished:
			return ""
		case <-cancelled:
			return errStopped.Error()
		case <-h.allDone:
			sent = true
		default:
		}
		if !pause(250 * time.Millisecond) {
			return errStopped.Error()
		}
		if h.isConnected() && !reading {
			reading, login = true, false
			n := len(h.session.Units)
			say("Reading %d unit%s from Canvas.", n, plural(n))
		}
		st := h.record.status()
		if st.State == "login" && !login { // the browser script found no Canvas sign-in: the helper waits for the next click
			login, reading, since = true, false, time.Now()
			tell("Canvas says this Chrome is not signed in. Sign in to Canvas in Chrome, then click the bookmark again.",
				"Canvas says the student's Chrome is not signed in. Ask the student to sign in to Canvas, then click the easel bookmark again.")
		}
		if !reading && time.Since(since) > limit {
			return "nobody clicked the easel bookmark within " + minutes
		}
		if reading && !sent && h.silence() > tabSilence {
			return "the Canvas tab closed or left Canvas during the run"
		}
		if st.State == "viewer" && !viewed {
			viewed, since = true, time.Now()
			docs := strconv.Itoa(st.Viewer) + " marked document" + plural(st.Viewer)
			tell("Chrome now shows Canvas's document viewer. Click the easel bookmark there once more, to collect the feedback on "+docs+".",
				"ask the student to click the easel bookmark once more, on the document viewer page that Chrome now shows ("+docs+").")
			if asks && atTerm {
				say("If Chrome asks where to save a file, click Save.")
			} else if asks {
				say("If Chrome asks where to save a file, the student clicks Save.")
			}
		}
		if viewed && !st.FeedbackDone && time.Since(since) > limit {
			h.stop("nobody clicked the easel bookmark on the document viewer") // the notes are written; the next run asks for the feedback again
		}
	}
}

// downloadFolders are the folders where a browser may save the viewer step's file. asks is true when a browser asks
// where to save each file.
func downloadFolders() (dirs []string, asks bool) {
	var roots []string
	add := func(base string, names ...string) {
		for _, n := range names {
			roots = append(roots, filepath.Join(base, filepath.FromSlash(n)))
		}
	}
	switch {
	case isMac:
		add(filepath.Join(home(), "Library", "Application Support"), "Google/Chrome", "Microsoft Edge", "BraveSoftware/Brave-Browser", "Arc/User Data", "Vivaldi",
			"com.operasoftware.Opera", "Chromium")
	case isWindows:
		add(os.Getenv("LOCALAPPDATA"), "Google/Chrome/User Data", "Microsoft/Edge/User Data", "BraveSoftware/Brave-Browser/User Data", "Vivaldi/User Data", "Chromium/User Data")
		add(os.Getenv("APPDATA"), "Opera Software/Opera Stable")
	default:
		add(filepath.Join(home(), ".config"), "google-chrome", "chromium", "microsoft-edge", "BraveSoftware/Brave-Browser", "vivaldi", "opera")
	}
	seen := map[string]bool{}
	keep := func(d string) {
		if k := strings.ToLower(d); d != "" && !seen[k] && isDir(d) {
			seen[k] = true
			dirs = append(dirs, d)
		}
	}
	for _, r := range roots {
		found, _ := filepath.Glob(filepath.Join(globSafe(r), "*", "Preferences"))
		for _, p := range append(found, filepath.Join(r, "Preferences")) {
			b, err := os.ReadFile(p)
			var s struct {
				Download struct {
					Folder string `json:"default_directory"`
					Asks   bool   `json:"prompt_for_download"`
				} `json:"download"`
			}
			if err == nil && json.Unmarshal(b, &s) == nil {
				keep(s.Download.Folder)
				asks = asks || s.Download.Asks
			}
		}
	}
	keep(downloadsFolder())
	if isLinux {
		if b, err := exec.Command("xdg-user-dir", "DOWNLOAD").Output(); err == nil {
			keep(strings.TrimSpace(string(b)))
		}
	}
	keep(filepath.Join(home(), "Downloads"))
	return
}
