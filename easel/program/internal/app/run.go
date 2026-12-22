package app

import (
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/chrome"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// The update does everything with no agent and no click: the helper, a hidden Chrome on easel's own profile, the browser
// script, the feedback step and the summary. The student signs in once, in a Chrome window that easel opens.
// easel never opens or reads the student's everyday Chrome profile.

const (
	exitFailed    = 1
	exitNeeds     = 2 // something is missing, such as Chrome or an answer
	exitSignIn    = 3
	exitCancelled = 130

	signinMinutes = 10
	// The first answer to this says whether Canvas knows the student.
	whoScript = "(async()=>{try{const r=await fetch('/api/v1/users/self',{credentials:'same-origin'," +
		"headers:{Accept:'application/json'}});return r.status}catch(e){return 0}})()"
)

func profile() string { return state("chrome") }

func hasSignIn() bool { return isDir(filepath.Join(profile(), "Default")) }

func noSigninLine() string {
	return "To use easel with no saved sign-in, run " + command("bookmark") + "."
}

// chromeOrQuit gives Google Chrome and its extra settings, or stops with a line that says why.
func chromeOrQuit() (string, []string) {
	exe := chrome.Find()
	if exe == "" {
		quit(exitNeeds, "CHROME_NEEDED: easel opens Canvas in Google Chrome, and this computer has no Google Chrome. "+
			"Install it from https://www.google.com/chrome/, then run easel again. Nothing was read.")
	}
	if !isLinux {
		return exe, nil
	}
	store := chrome.Keyring()
	if store == "" {
		quit(exitNeeds, "NO_KEYRING: this computer has no desktop keyring, so easel keeps no Canvas sign-in here. Nothing was read. "+
			"Use easel's bookmark instead: %s shows how to add it.", command("bookmark"))
	}
	return exe, []string{"--password-store=" + store}
}

// profileSettings keep passwords and forms out of easel's profile. The sign-in lives in Chrome's encrypted cookies.
const profileSettings = `{"credentials_enable_service": false, "profile": {"password_manager_enabled": false}, ` +
	`"autofill": {"profile_enabled": false, "credit_card_enabled": false}, "session": {"restore_on_startup": 1}}`

func makeProfile() {
	p := filepath.Join(profile(), "Default", "Preferences")
	if !isFile(p) {
		if err := writeFile(p, []byte(profileSettings)); err != nil {
			refuse(err)
		}
	}
	_ = os.Chmod(profile(), 0o700)
}

// ---- Canvas in a page

func onCanvas(p chrome.Place, canvas string) bool {
	if p.State != "complete" {
		return false
	}
	u, err := url.Parse(p.URL)
	o, _ := url.Parse(canvas)
	return err == nil && u.Scheme == o.Scheme && strings.EqualFold(u.Host, o.Host) && !strings.HasPrefix(u.Path, "/login")
}

// signState opens Canvas. It gives "in" when easel's sign-in works, "out" when a sign-in page waits for the student, or
// what went wrong. A sign-in that the university renews with no page for the student counts as "in".
func signState(t *chrome.Tab, canvas string) (string, error) {
	problem, err := t.Go(canvas + "/")
	if err != nil {
		return "", err
	}
	if problem != "" && problem != "net::ERR_ABORTED" {
		return "Chrome could not open " + canvas + " (" + problem + ")", nil
	}
	const limit = 60 * time.Second
	var last chrome.Place
	began, since := time.Now(), time.Now()
	for time.Since(began) < limit {
		if err := t.Wait(500 * time.Millisecond); err != nil {
			return "", err
		}
		p, ok, err := t.Where()
		if err != nil {
			return "", err
		}
		if p != last {
			last, since = p, time.Now()
		}
		switch {
		case !ok:
		case onCanvas(p, canvas):
			var code int
			if err := t.JS(whoScript, time.Minute, &code); err != nil {
				return "", err
			}
			switch code {
			case 200:
				return "in", nil
			case 401, 403:
				return "out", nil
			case 0:
				return "Canvas did not answer", nil
			}
			return "Canvas answered HTTP " + strconv.Itoa(code), nil
		case strings.HasPrefix(p.URL, "chrome-error:"):
			return "Chrome could not open " + canvas, nil
		case p.State == "complete" && time.Since(since) > 8*time.Second:
			return "out", nil
		}
	}
	return "Canvas did not open within 60 s", nil
}

// ---- the sign-in window

const wrongAccount = "The sign-in page shows a Microsoft error. Windows or Chrome often offers an account from another " +
	"organisation, such as an old school or government account. In the Chrome window, choose \"Sign out\" " +
	"or \"Use another account\", then sign in with your university email. " +
	"If that does not work, close the window: easel then offers the bookmark, which uses your everyday Chrome."

var (
	microsoftHost = regexp.MustCompile(`(?i)^(.+\.)?(login\.microsoftonline\.com|login\.microsoft\.com|login\.live\.com|account\.live\.com)$`)
	signinCode    = regexp.MustCompile(`\bAADSTS\d{5,}`)
)

// signinError is true when the window shows a Microsoft sign-in error, such as AADSTS50020 for an account of another organisation.
func signinError(t *chrome.Tab, p chrome.Place) bool {
	u, err := url.Parse(p.URL)
	if err != nil || p.State != "complete" || !microsoftHost.MatchString(u.Hostname()) {
		return false
	}
	var s string
	return t.JS("(document.body && document.body.innerText || '').slice(0, 6000)", 10*time.Second, &s) == nil && signinCode.MatchString(s)
}

// signinWindow opens a Chrome window on easel's profile at Canvas, for the student's sign-in. It is true when Canvas
// answers as signed in. easel types nothing into the sign-in page.
func signinWindow(exe string, extra []string, canvas string, minutes int) bool {
	say("A Chrome window opens on Canvas at %s. Sign in there with your university account. "+
		"If the page offers another account, such as a school, work or government account, "+
		"choose \"Use another account\" and type your university email. "+
		"easel carries on by itself when Canvas opens.", core.Host(canvas))
	const closed = "The Chrome window closed before the sign-in finished. Nothing was read. "
	c, err := chrome.Start(chrome.Options{Program: exe, Profile: profile(), Visible: true, Extra: extra, Cancel: cancelled})
	if err != nil {
		say("Chrome did not start (%s). Nothing was read. %s", err, noSigninLine())
		return false
	}
	defer c.Close()
	in, err := waitForSignin(c, exe, canvas, minutes)
	switch {
	case err == nil && in:
		return true
	case err == nil:
		say("No sign-in after %d minutes. The window closes now. Nothing was read. %s", minutes, noSigninLine())
	case errors.Is(err, chrome.ErrCancelled):
		c.Close()
		quit(exitCancelled, "Cancelled. Nothing was read.")
	case errors.Is(err, chrome.ErrGone):
		say(closed + noSigninLine())
	default: // a Chrome that a school or work policy manages can refuse easel's control
		say("Chrome did not answer easel, so easel cannot use its own Chrome window on this computer. " +
			"A school or work setting on the computer can cause this. Nothing was read. " + noSigninLine())
	}
	return false
}

func waitForSignin(c *chrome.Chrome, exe, canvas string, minutes int) (bool, error) {
	t, err := c.Tab()
	if err != nil {
		return false, err
	}
	if _, err = t.Go(canvas + "/"); err != nil {
		return false, err
	}
	t.Front()
	warned := false
	for end := time.Now().Add(time.Duration(minutes) * time.Minute); time.Now().Before(end); {
		if err := t.Wait(2 * time.Second); err != nil {
			return false, err
		}
		p, ok, err := t.Where()
		if err != nil {
			return false, err
		}
		if !ok {
			if !t.Open() {
				return false, chrome.ErrGone
			}
			continue
		}
		if !warned && signinError(t, p) {
			warned = true
			say(wrongAccount)
		}
		if !onCanvas(p, canvas) {
			continue
		}
		var code int
		if err := t.JS(whoScript, time.Minute, &code); err != nil {
			if errors.Is(err, chrome.ErrGone) || errors.Is(err, chrome.ErrCancelled) {
				return false, err
			}
			continue // the page moved on while it answered
		}
		if code == 200 {
			t.Tidy()
			b, _ := json.MarshalIndent(map[string]string{"canvas": canvas, "signed_in": time.Now().Format(time.RFC3339), "chrome": chrome.Version(exe)}, "", " ")
			_ = writeFile(state("signin.json"), b)
			say("Signed in to Canvas. easel keeps this sign-in in its own Chrome profile, %s.", shortPath(profile()))
			return true, nil
		}
	}
	return false, nil
}

func signinNeeded() int {
	say("SIGNIN_NEEDED: easel has no working Canvas sign-in on this computer. Nothing was read. "+
		"When the student is at the computer, run: %s. Then run this command again. "+
		"For runs with no saved sign-in, the student runs %s instead.", command("signin"), command("bookmark"))
	return exitSignIn
}

// ---- the hidden Chrome

// openCanvas opens a hidden Chrome on easel's profile with Canvas in it, and says whether the sign-in works.
func openCanvas(exe string, extra []string, canvas, downloads string) (*chrome.Tab, string, error) {
	c, err := chrome.Start(chrome.Options{Program: exe, Profile: profile(), Extra: extra, Cancel: cancelled})
	if err != nil {
		return nil, "", err
	}
	// A hidden Chrome cannot show Chrome's "Apps on device" box. Allow the Canvas site to reach the helper.
	for _, name := range []string{"loopback-network", "local-network-access"} {
		_ = c.Call("Browser.setPermission", chrome.Args{"permission": chrome.Args{"name": name}, "setting": "granted", "origin": canvas}, "", 30*time.Second, nil)
	}
	// Nothing that this Chrome saves goes to the student's own Downloads folder.
	err = c.Call("Browser.setDownloadBehavior", chrome.Args{"behavior": "allow", "downloadPath": downloads, "eventsEnabled": true}, "", 30*time.Second, nil)
	if err == nil {
		var t *chrome.Tab
		if t, err = c.Tab(); err == nil {
			var how string
			if how, err = signState(t, canvas); err == nil {
				return t, how, nil
			}
		}
	}
	c.Close()
	return nil, "", err
}

func capital(s string) string { return strings.ToUpper(s[:1]) + s[1:] }

func explain(err error) string {
	if errors.Is(err, chrome.ErrGone) {
		return "Chrome closed during the run"
	}
	return "easel stopped on an error (" + err.Error() + ")"
}

func runInChrome(o *options, atTerm bool, exe string, extra []string) int {
	if !hasSignIn() {
		if !atTerm {
			return signinNeeded()
		}
		makeProfile()
		say("First run: easel signs in to Canvas once, in its own Chrome window, and keeps that sign-in for later runs. " +
			"To keep no sign-in, close the window: easel then offers the bookmark.")
		if !signinWindow(exe, extra, o.canvas, signinMinutes) {
			return offerBookmark(o)
		}
	}
	chrome.EndStray(profile())
	id := o.run
	if id == "" {
		id = newID()
	}
	rec := newRecord(id)
	downloads, feedback := filepath.Join(rec.dir, "downloads"), filepath.Join(rec.dir, "feedback")
	_ = os.MkdirAll(downloads, 0o777)
	_ = os.MkdirAll(feedback, 0o777)
	read := false
	defer func() {
		_ = os.RemoveAll(downloads)
		if !read {
			_ = os.RemoveAll(rec.dir) // no run to keep
		}
	}()

	say("Opening Canvas in easel's own Chrome.")
	t, how, err := openCanvas(exe, extra, o.canvas, downloads)
	if err == nil && how == "out" {
		t.Tidy()
		t.Close()
		if !atTerm {
			return signinNeeded()
		}
		say("easel's Canvas sign-in has ended.")
		if !signinWindow(exe, extra, o.canvas, signinMinutes) {
			return offerBookmark(o)
		}
		t, how, err = openCanvas(exe, extra, o.canvas, downloads)
	}
	switch {
	case errors.Is(err, chrome.ErrCancelled):
		say("Cancelled. Nothing was read.")
		return exitCancelled
	case err != nil:
		say(capital(explain(err)) + ". Nothing was read.")
		return exitFailed
	}
	defer t.Close()
	if how == "out" {
		say("Canvas still asks for a sign-in. Nothing was read. Run %s, then run easel again.", command("signin"))
		return exitSignIn
	}
	if how != "in" {
		say("%s. Nothing was read. Check the internet connection, then run easel again.", how)
		return exitFailed
	}
	say("Signed in to Canvas.")
	h, err := startHelper(o, id, o.port, false, []string{feedback}, func(s string) { say(s) })
	if err != nil {
		say("%s. Nothing was read.", capital(err.Error()))
		return exitFailed
	}
	read = true
	why, code := drive(t, h, downloads, feedback)
	if why == "" {
		t.Tidy()
	}
	t.Close() // first, so that nothing more reaches the helper
	finish(o, h, why, code, atTerm)
	if code == exitSignIn {
		if atTerm {
			say("Run easel again: it opens the sign-in window.")
		} else {
			signinNeeded()
		}
	}
	return code
}

// finish waits for the summary and shows it. A unit that is writing its notes finishes them first.
func finish(o *options, h *helper, why string, code int, atTerm bool) {
	if why != "" {
		if code == exitCancelled {
			say("Cancelled. A unit that is writing its notes finishes them first.")
		}
		h.stop(why)
	}
	<-h.finished
	sum := h.record.status().Summary
	if sum == "" {
		sum = h.session.Summary(h.began)
	}
	say(sum)
	if atTerm && strings.Contains(sum, "SCALE_NEEDED") && !isCancelled() {
		askScale(o)
	}
}

// drive runs the browser script in the hidden Chrome until the helper has finished. why says what stopped it early.
func drive(t *chrome.Tab, h *helper, downloads, feedback string) (why string, code int) {
	n := len(h.session.Units)
	say("Reading %d unit%s from Canvas.", n, plural(n))
	stopped := func(err error) (string, int) {
		if errors.Is(err, chrome.ErrCancelled) {
			return errStopped.Error(), exitCancelled
		}
		return explain(err), exitFailed
	}
	var how string
	if err := t.JS(strings.TrimPrefix(h.loader(), "await "), time.Minute, &how); err != nil {
		return stopped(err)
	}
	if !strings.HasPrefix(how, "PERMISSION_GRANTED") && !strings.HasPrefix(how, "PERMISSION_UNKNOWN") {
		return "Canvas could not reach easel (" + how[:min(120, len(how))] + ")", exitFailed
	}
	began, viewed := time.Now(), false
	for {
		select {
		case <-h.finished:
			return "", 0
		default:
		}
		if err := t.Wait(250 * time.Millisecond); err != nil {
			return stopped(err)
		}
		st := h.record.status()
		if st.State == "login" {
			return "Canvas asked for a new sign-in", exitSignIn
		}
		if !h.isConnected() && time.Since(began) > time.Minute {
			return "the Canvas page did not reach easel", exitFailed
		}
		if st.State == "viewer" && !viewed {
			viewed = true
			say("Collecting annotated feedback: %d document%s.", st.Viewer, plural(st.Viewer))
			if err := viewDocuments(t, h.record.id, downloads, feedback); err != nil {
				return stopped(err)
			}
		}
	}
}

// ---- marked feedback

type document struct {
	Key string `json:"key"`
	URL string `json:"url"`
	raw json.RawMessage
}

// viewerTime is how long a run collects marked documents. The helper waits longer for the file that holds them.
const viewerTime = 14 * time.Minute

// viewDocuments collects annotated feedback with each marked document open as a page of its own. Frames would need
// third-party cookies. The results go into the one file that the helper waits for.
func viewDocuments(t *chrome.Tab, id, downloads, feedback string) error {
	var cfg struct {
		Run  string
		Docs []json.RawMessage
	}
	for end := time.Now().Add(time.Minute); ; {
		if err := t.Wait(500 * time.Millisecond); err != nil {
			return err
		}
		p, _, err := t.Where()
		if err != nil {
			return err
		}
		if _, hash, ok := strings.Cut(p.URL, "#easel="); ok {
			s, err := url.PathUnescape(hash)
			if err != nil || json.Unmarshal([]byte(s), &cfg) != nil {
				return nil
			}
			break
		}
		if time.Now().After(end) {
			return nil
		}
	}
	if cfg.Run == "" {
		cfg.Run = id
	}
	until := time.Now().Add(viewerTime)
	results, gone := collectDocuments(cfg.Docs, until, func(i int, d document) (json.RawMessage, error) {
		// Each document gets a file name of its own. With one name for all, a file that Windows keeps would answer for
		// the next document.
		return viewDocument(t, d, cfg.Run+"-"+strconv.Itoa(i+1), downloads, until)
	})
	if errors.Is(gone, chrome.ErrCancelled) {
		return gone
	}
	b, err := json.Marshal(map[string]any{"easel": "feedback", "run": id, "results": results})
	if err != nil {
		return err
	}
	if err := writeFile(filepath.Join(feedback, "easel-feedback-"+id+".json"), b); err != nil {
		return err
	}
	return gone
}

// collectDocuments opens each marked document. One that goes wrong costs the student that document only, and the next
// update tries it again. gone says that Chrome closed or that the student stopped the run.
func collectDocuments(docs []json.RawMessage, until time.Time, view func(int, document) (json.RawMessage, error)) (results []json.RawMessage, gone error) {
	results = []json.RawMessage{}
	for i, raw := range docs {
		d := document{raw: raw}
		if json.Unmarshal(raw, &d) != nil {
			continue
		}
		why := ""
		switch {
		case gone != nil:
			why = "Chrome closed"
		case !time.Now().Before(until):
			why = "easel ran out of time"
		default:
			r, err := view(i, d)
			if errors.Is(err, chrome.ErrCancelled) {
				return results, err
			}
			if err == nil {
				results = append(results, r)
				continue
			}
			why = "the document viewer gave no answer"
			if errors.Is(err, chrome.ErrGone) {
				gone, why = err, "Chrome closed"
			}
		}
		results = append(results, d.failed(why))
	}
	return results, gone
}

func (d document) failed(why string) json.RawMessage {
	b, _ := json.Marshal(map[string]string{"key": d.Key, "status": why})
	return b
}

// viewDocument gives the annotations and the marked-up PDF of one document, as viewer.js reports them.
func viewDocument(t *chrome.Tab, d document, run, downloads string, until time.Time) (json.RawMessage, error) {
	one, _ := json.Marshal(map[string]any{"run": run, "docs": []json.RawMessage{d.raw}})
	for _, to := range []string{"about:blank", d.URL + "#easel=" + strings.ReplaceAll(url.QueryEscape(string(one)), "+", "%20")} {
		if _, err := t.Go(to); err != nil {
			return nil, err
		}
	}
	for end := time.Now().Add(time.Minute); time.Now().Before(end); {
		if err := t.Wait(500 * time.Millisecond); err != nil {
			return nil, err
		}
		p, _, err := t.Where()
		if err != nil {
			return nil, err
		}
		if u, err := url.Parse(p.URL); err == nil && strings.Contains(u.Host, "canvadocs") && p.State == "complete" {
			break
		}
	}
	var how string
	for range 20 {
		if err := t.JS(kit.Viewer(), time.Minute, &how); errors.Is(err, chrome.ErrGone) || errors.Is(err, chrome.ErrCancelled) {
			return nil, err
		}
		if how != "" && !strings.HasPrefix(how, "NOT_READY") {
			break
		}
		if err := t.Wait(1500 * time.Millisecond); err != nil {
			return nil, err
		}
	}
	if !strings.HasPrefix(how, "STARTED") && !strings.HasPrefix(how, "RUNNING") {
		return d.failed("the document viewer did not open"), nil
	}
	for end := time.Now().Add(4 * time.Minute); time.Now().Before(end) && time.Now().Before(until); {
		if err := t.Wait(500 * time.Millisecond); err != nil {
			return nil, err
		}
		f := filepath.Join(downloads, "easel-feedback-"+run+".json")
		if b := settled(f); b != nil { // nil while Chrome still writes it
			_ = os.Remove(f)
			var got struct{ Results []map[string]json.RawMessage }
			if json.Unmarshal(b, &got) != nil || len(got.Results) == 0 {
				return d.failed("the document viewer saved nothing"), nil
			}
			r := got.Results[0]
			r["key"], _ = json.Marshal(d.Key)
			return json.Marshal(r)
		}
	}
	return d.failed("the document viewer saved nothing"), nil
}

// ---- the commands

func cmdRun(o *options) int {
	atTerm := atTerminal(o.agent)
	news := ""
	if !o.noUpdate {
		var again bool
		if news, again = checkUpdate(); again {
			say(news)
			return runAgain()
		}
	}
	if o.background && os.Getenv(backgroundName) == "" {
		if news != "" {
			say(news)
		}
		return startBackground()
	}
	watchCancel()
	bookmark := core.Config().Bookmark
	var exe string
	var extra []string
	if !bookmark { // a bookmark run uses the student's own Chrome, so it needs neither easel's Chrome nor a keyring
		exe, extra = chromeOrQuit()
	}
	defer takeLock()()
	clearStaging()
	printPlan(o, prepare(o, atTerm), news)
	code := 0
	if bookmark {
		code = bookmarkRun(o, atTerm)
	} else {
		code = runInChrome(o, atTerm, exe, extra)
	}
	if code == 0 && !atTerm && pathUnanswered() {
		say(pathQuestion())
	}
	return code
}

func cmdSignin(o *options) int {
	watchCancel()
	exe, extra := chromeOrQuit()
	atTerm := atTerminal(o.agent)
	canvas := o.canvas
	if canvas == "" {
		canvas = core.Config().Canvas
	}
	if canvas == "" {
		if !atTerm {
			quit(exitNeeds, "CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run signin again with --canvas.")
		}
		canvas = askCanvas()
	}
	canvas = canvasSite(canvas)
	core.Remember(func(s *core.Settings) {
		if s.Canvas == "" {
			s.Canvas = canvas
		}
	})
	defer takeLock()()
	makeProfile()
	chrome.EndStray(profile())
	minutes := signinMinutes
	if !atTerm {
		minutes-- // an agent's command stops after 10 minutes, so the window closes before that
	}
	if !signinWindow(exe, extra, canvas, minutes) {
		return exitSignIn
	}
	if core.Config().Bookmark {
		core.Remember(func(s *core.Settings) { s.Bookmark = false })
		say("easel uses this saved sign-in from now on. You can remove the easel bookmark from Chrome.")
	}
	return 0
}

// ---- the grade scale

const scaleExample = "7:85,6:75,5:65,4:50,3:40,2:25,1:0"

var scales = [][2]string{{"1 to 7", scaleExample}, {"HD to F", "HD:85,D:75,C:65,P:50,F:0"}, {"A to F", "A:90,B:80,C:70,D:60,F:0"}}

// askScale asks for the grade scale in the terminal when Canvas shows none, then writes the Grades notes again.
func askScale(o *options) {
	say("Canvas shows no grade scale for %s, so the Grades notes cannot show the mark you need for each grade.", core.Host(o.canvas))
	for i, s := range scales {
		say("  %d. %s: %s", i+1, s[0], core.ScaleText(s[1]))
	}
	say("  4. Type your own, as names and lowest percentages, for example %s", scaleExample)
	for range 3 {
		s, _ := ask("Your university's grade scale, 1 to 4 or your own [Enter skips]: ")
		if s == "" {
			say("No scale saved. To add one later, run: %s --canvas %s --set \"%s\"", command("scale"), o.canvas, scaleExample)
			return
		}
		if n, err := strconv.Atoi(s); err == nil && n >= 1 && n <= len(scales) {
			s = scales[n-1][1]
		}
		if kept := core.SaveScale(o.canvas, s, ""); kept != "" {
			say(kept)
			out, err := core.Refresh(o.words, o.root, false)
			if err != nil {
				say("easel could not write the Grades notes: %s", err)
				return
			}
			say(out)
			say("The Grades notes now show the mark you need for each grade.")
			return
		}
		say("That is not a scale. Type 1, 2 or 3, or a scale such as %s.", scaleExample)
	}
}
