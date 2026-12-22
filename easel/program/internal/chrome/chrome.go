// Package chrome controls Google Chrome over the DevTools pipe. The pipe opens no network port, so no other program on
// this computer can reach this Chrome.
package chrome

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/user"
	"strings"
	"sync"
	"time"
)

// ErrGone means that Chrome ended.
var ErrGone = errors.New("Chrome closed")

// ErrSilent means that Chrome gave no answer in time.
var ErrSilent = errors.New("Chrome gave no answer")

// ErrCancelled means that the student stopped the run.
var ErrCancelled = errors.New("you cancelled the run")

const cacheBytes = 64 << 20 // with no limit, the cache held 845 MB after 25 runs

// Chrome is one running Chrome.
type Chrome struct {
	in     io.WriteCloser
	out    io.ReadCloser
	proc   *exec.Cmd
	exited chan struct{} // closed when the program has ended
	gone   chan struct{} // closed when the pipe has ended

	writing sync.Mutex
	mu      sync.Mutex
	cancel  <-chan struct{}
	next    int
	waiting map[int]chan reply
	closed  bool
}

type reply struct {
	Result json.RawMessage
	Error  *struct{ Message string }
}

// Options are the choices for a new Chrome.
type Options struct {
	Program, Profile string
	Visible          bool
	Extra            []string
	Cancel           <-chan struct{} // ends each wait with ErrCancelled, until Close
}

// Start opens Chrome on a profile, with one blank page.
func Start(o Options) (*Chrome, error) {
	args := []string{"--remote-debugging-pipe", "--user-data-dir=" + o.Profile, "--no-first-run", "--no-default-browser-check",
		"--disable-sync", "--restore-last-session", fmt.Sprintf("--disk-cache-size=%d", cacheBytes)}
	if !o.Visible {
		args = append(args, "--headless")
		if ua := UserAgent(Version(o.Program), system); ua != "" {
			args = append(args, "--user-agent="+ua) // a hidden Chrome names itself HeadlessChrome
		}
	}
	args = append(append(args, o.Extra...), "about:blank")
	theirIn, in, err := os.Pipe()
	if err != nil {
		return nil, err
	}
	out, theirOut, err := os.Pipe()
	if err != nil {
		theirIn.Close()
		in.Close()
		return nil, err
	}
	c := &Chrome{in: in, out: out, proc: exec.Command(o.Program, args...), exited: make(chan struct{}), gone: make(chan struct{}), waiting: map[int]chan reply{}, cancel: o.Cancel}
	c.proc.Env = environment()
	err = launch(c.proc, theirIn, theirOut, c.exited)
	theirIn.Close()
	theirOut.Close()
	if err != nil {
		in.Close()
		out.Close()
		return nil, err
	}
	// Read Chrome's messages all the time. Chrome stops reading commands while its own messages wait.
	go c.read()
	return c, nil
}

// environment is this program's own, with the account's real home folder on a Mac. Chrome looks for the keychain in HOME.
// With another folder there, it finds none and offers to reset the user's keychain.
func environment() []string {
	env := os.Environ()
	if system == "darwin" {
		if u, err := user.Current(); err == nil && u.HomeDir != "" {
			env = append(env, "HOME="+u.HomeDir)
		}
	}
	return env
}

func (c *Chrome) read() {
	defer close(c.gone)
	r := bufio.NewReaderSize(c.out, 1<<20)
	for {
		raw, err := r.ReadBytes(0)
		if err != nil {
			return
		}
		var m struct {
			ID int
			reply
		}
		if json.Unmarshal(raw[:len(raw)-1], &m) != nil || m.ID == 0 {
			continue
		}
		c.mu.Lock()
		if w := c.waiting[m.ID]; w != nil {
			w <- m.reply
			delete(c.waiting, m.ID)
		}
		c.mu.Unlock()
	}
}

// Args are the values of one command.
type Args map[string]any

// Call sends one command and waits for the answer. session is "" for the browser itself.
func (c *Chrome) Call(method string, a Args, session string, limit time.Duration, answer any) error {
	if a == nil {
		a = Args{}
	}
	w := make(chan reply, 1)
	c.mu.Lock()
	c.next++
	id := c.next
	m := map[string]any{"id": id, "method": method, "params": a}
	if session != "" {
		m["sessionId"] = session
	}
	b, err := json.Marshal(m)
	if err != nil {
		c.mu.Unlock()
		return err
	}
	c.waiting[id] = w
	cancel := c.cancel
	c.mu.Unlock()
	c.writing.Lock()
	_, err = c.in.Write(append(b, 0))
	c.writing.Unlock()
	if err != nil {
		return ErrGone
	}
	timer := time.NewTimer(limit)
	defer timer.Stop()
	select {
	case r := <-w:
		if r.Error != nil {
			return fmt.Errorf("%s: %s", method, r.Error.Message)
		}
		if answer != nil {
			return json.Unmarshal(r.Result, answer)
		}
		return nil
	case <-c.gone:
		return ErrGone
	case <-cancel:
		return ErrCancelled
	case <-timer.C:
		c.mu.Lock()
		delete(c.waiting, id)
		c.mu.Unlock()
		return fmt.Errorf("%s: %w", method, ErrSilent)
	}
}

// Wait waits, unless Chrome ends or the student stops the run.
func (c *Chrome) Wait(d time.Duration) error {
	c.mu.Lock()
	cancel := c.cancel
	c.mu.Unlock()
	select {
	case <-c.gone:
		return ErrGone
	case <-cancel:
		return ErrCancelled
	case <-time.After(d):
		return nil
	}
}

// Close closes Chrome, and ends it if it does not close within 30 s.
func (c *Chrome) Close() {
	c.mu.Lock()
	was := c.closed
	c.closed, c.cancel = true, nil
	c.mu.Unlock()
	if was {
		return
	}
	_ = c.Call("Browser.close", nil, "", 10*time.Second, nil)
	if !c.ended(30 * time.Second) {
		_ = c.proc.Process.Kill()
		c.ended(10 * time.Second)
	}
	c.in.Close()
	select {
	case <-c.gone:
	case <-time.After(10 * time.Second):
	}
	c.out.Close()
}

func (c *Chrome) ended(limit time.Duration) bool {
	select {
	case <-c.exited:
		return true
	case <-time.After(limit):
		return false
	}
}

// Pid is the number of the Chrome program.
func (c *Chrome) Pid() int { return c.proc.Process.Pid }

// ---- the one page that easel uses

// Tab is a page of Chrome.
type Tab struct {
	*Chrome
	target, session string
}

type targets struct {
	TargetInfos []struct{ TargetID, Type string }
}

const usual = 30 * time.Second

// Tab takes the first page of Chrome, or opens one.
func (c *Chrome) Tab() (*Tab, error) {
	var all targets
	if err := c.Call("Target.getTargets", nil, "", usual, &all); err != nil {
		return nil, err
	}
	t := &Tab{Chrome: c}
	for _, x := range all.TargetInfos {
		if x.Type == "page" {
			t.target = x.TargetID
			break
		}
	}
	if t.target == "" {
		var made struct{ TargetID string }
		if err := c.Call("Target.createTarget", Args{"url": "about:blank"}, "", usual, &made); err != nil {
			return nil, err
		}
		t.target = made.TargetID
	}
	var on struct{ SessionID string }
	if err := c.Call("Target.attachToTarget", Args{"targetId": t.target, "flatten": true}, "", usual, &on); err != nil {
		return nil, err
	}
	t.session = on.SessionID
	return t, nil
}

// Front shows the page's window.
func (t *Tab) Front() { _ = t.Call("Page.bringToFront", nil, t.session, usual, nil) }

// Go opens an address. problem is Chrome's own error text when the address does not open.
func (t *Tab) Go(url string) (problem string, err error) {
	var r struct{ ErrorText string }
	err = t.Call("Page.navigate", Args{"url": url}, t.session, time.Minute, &r)
	return r.ErrorText, err
}

// JS runs a script in the page and waits for its value.
func (t *Tab) JS(script string, limit time.Duration, value any) error {
	return t.eval(Args{"expression": script, "awaitPromise": true, "returnByValue": true}, limit, value)
}

// Click runs a script as the student's own action, as a click on a bookmark does. It waits for nothing.
func (t *Tab) Click(script string) error {
	return t.eval(Args{"expression": script, "userGesture": true}, usual, nil)
}

func (t *Tab) eval(a Args, limit time.Duration, value any) error {
	var r struct {
		Result           struct{ Value json.RawMessage }
		ExceptionDetails *struct{ Text string }
	}
	if err := t.Call("Runtime.evaluate", a, t.session, limit, &r); err != nil {
		return err
	}
	if r.ExceptionDetails != nil {
		return errors.New("page script failed: " + r.ExceptionDetails.Text)
	}
	if value == nil || len(r.Result.Value) == 0 {
		return nil
	}
	return json.Unmarshal(r.Result.Value, value)
}

// Place is a page's address and load state.
type Place struct{ URL, State string }

// Where gives the page's place. ok is false while the page changes. err is
// set when Chrome has ended or the student stopped the run.
func (t *Tab) Where() (p Place, ok bool, err error) {
	var text string
	err = t.JS("JSON.stringify({URL: location.href, State: document.readyState})", 10*time.Second, &text)
	if errors.Is(err, ErrGone) || errors.Is(err, ErrCancelled) {
		return p, false, err
	}
	return p, err == nil && json.Unmarshal([]byte(text), &p) == nil && p.URL != "", nil
}

// Open is false when the student closed the window.
func (t *Tab) Open() bool {
	var all targets
	if t.Call("Target.getTargets", nil, "", 10*time.Second, &all) != nil {
		return false
	}
	for _, x := range all.TargetInfos {
		if x.TargetID == t.target {
			return true
		}
	}
	return false
}

// Tidy leaves one blank page, so the next start reopens no Canvas page.
func (t *Tab) Tidy() {
	_, _ = t.Go("about:blank")
	var all targets
	if t.Call("Target.getTargets", nil, "", usual, &all) != nil {
		return
	}
	for _, x := range all.TargetInfos {
		if x.Type == "page" && x.TargetID != t.target {
			_ = t.Call("Target.closeTarget", Args{"targetId": x.TargetID}, "", usual, nil)
		}
	}
}

// ---- which Chrome

// UserAgent is the user agent of a visible Chrome of this version, or "" when the version is unknown.
func UserAgent(version, system string) string {
	major, _, _ := strings.Cut(version, ".")
	if major == "" || strings.Trim(major, "0123456789") != "" {
		return ""
	}
	on := map[string]string{"darwin": "Macintosh; Intel Mac OS X 10_15_7", "windows": "Windows NT 10.0; Win64; x64"}[system]
	if on == "" {
		on = "X11; Linux x86_64"
	}
	return "Mozilla/5.0 (" + on + ") AppleWebKit/537.36 (KHTML, like Gecko) Chrome/" + major + ".0.0.0 Safari/537.36"
}

func isFile(p string) bool {
	st, err := os.Stat(p)
	return err == nil && st.Mode().IsRegular()
}

// Find gives the path of Google Chrome, or "". EASEL_CHROME names another Chrome program, for tests.
func Find() string {
	places := installed()
	if own := os.Getenv("EASEL_CHROME"); own != "" {
		places = []string{own}
	}
	for _, p := range places {
		if p != "" && isFile(p) {
			return p
		}
	}
	return ""
}
