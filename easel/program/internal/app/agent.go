package app

import (
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// ---- runs that an agent follows
// An agent's command stops after a few minutes, and the agent sees its output only at the end. With --background, an
// update runs as a program of its own, and the command prints its lines as they come. The command returns when the update
// ends, when the student has to click the bookmark, or after 9 minutes. `wait --run ID` prints the lines that came since.

const (
	followMax      = 540 // seconds: under the 10 minutes that Claude Code allows one command
	backgroundName = "EASEL_BACKGROUND"
)

func backgroundDir(id string) string { return state("background", id) }

func startBackground() int {
	old, _ := os.ReadDir(state("background"))
	for _, e := range old {
		if st, err := e.Info(); err == nil && e.IsDir() && time.Since(st.ModTime()) > 7*24*time.Hour {
			_ = os.RemoveAll(backgroundDir(e.Name()))
		}
	}
	id := newID()
	dir := backgroundDir(id)
	if err := os.MkdirAll(dir, 0o777); err != nil {
		refuse(err)
	}
	out, err := os.Create(filepath.Join(dir, "output.txt"))
	if err != nil {
		refuse(err)
	}
	defer out.Close()
	cmd := exec.Command(self(), append(append([]string{}, os.Args[1:]...), "--no-update", "--run", id)...)
	cmd.Env = append(os.Environ(), backgroundName+"="+id)
	cmd.Stdout, cmd.Stderr = out, out
	detach(cmd)
	if err := cmd.Start(); err != nil {
		quit(exitFailed, "easel could not start: %s", err)
	}
	_ = writeFile(filepath.Join(dir, "pid"), []byte(strconv.Itoa(cmd.Process.Pid)))
	ended := make(chan struct{})
	go func() { _ = cmd.Wait(); close(ended) }()
	return follow(id, followMax*time.Second, ended)
}

func readNumber(p string) (int, bool) {
	b, err := os.ReadFile(p)
	n, e := strconv.Atoi(strings.TrimSpace(string(b)))
	return n, err == nil && e == nil
}

// follow prints the run's new lines. It gives its exit code when it has ended, else 0 after a STILL_RUNNING line.
func follow(id string, limit time.Duration, ended <-chan struct{}) int {
	dir := backgroundDir(id)
	offset, _ := readNumber(filepath.Join(dir, "offset"))
	pid, _ := readNumber(filepath.Join(dir, "pid"))
	began, back := time.Now(), time.Time{}
	for {
		// Look for the end first, so that no line written before it is missed.
		over := isFile(filepath.Join(dir, "end"))
		if ended == nil {
			over = over || !alive(pid)
		} else {
			select {
			case <-ended:
				over = true
			default:
			}
		}
		b, _ := os.ReadFile(filepath.Join(dir, "output.txt"))
		b = b[min(offset, len(b)):]
		if !over {
			b = b[:strings.LastIndexByte(string(b), '\n')+1] // whole lines only while the run goes on
		}
		if len(b) > 0 {
			offset += len(b)
			_ = writeFile(filepath.Join(dir, "offset"), []byte(strconv.Itoa(offset)))
			for _, l := range strings.Split(strings.TrimRight(string(b), "\n"), "\n") {
				say(strings.TrimRight(l, "\r"))
				if strings.HasPrefix(l, "BOOKMARK_CLICK:") { // the agent passes it to the student at once
					back = time.Now().Add(1500 * time.Millisecond) // a second line can follow, such as the Save box
				}
			}
		}
		if over {
			if code, ok := readNumber(filepath.Join(dir, "end")); ok {
				return code
			}
			say("easel stopped without a summary. Its output is in %s. Run easel again.", shortPath(filepath.Join(dir, "output.txt")))
			return exitFailed
		}
		if !back.IsZero() && time.Now().After(back) || time.Since(began) > limit {
			say("STILL_RUNNING: easel goes on in the background. Run %s --run %s to follow it.", command("wait"), id)
			return 0
		}
		time.Sleep(250 * time.Millisecond)
	}
}

// ---- the Claude in Chrome route: start opens the helper as a program of its own, and wait reports on it

func cmdStart(o *options) int {
	news := ""
	if !o.noUpdate {
		var again bool
		if news, again = checkUpdate(); again {
			say(news)
			return runAgain()
		}
	}
	clearStaging()
	places := prepare(o, false)
	id := newID()
	rec := newRecord(id)
	if err := writeFile(state("last"), []byte(id)); err != nil {
		refuse(err)
	}
	log, err := os.Create(filepath.Join(rec.dir, "server.log"))
	if err != nil {
		refuse(err)
	}
	defer log.Close()
	args := append(append([]string{"_serve"}, o.words...), "--root", o.root, "--port", strconv.Itoa(o.port), "--canvas", o.canvas, "--run", id)
	cmd := exec.Command(self(), append(args, o.pass()...)...)
	cmd.Stdout, cmd.Stderr = log, log
	detach(cmd)
	failed := "The helper did not start. See " + filepath.Join(rec.dir, "server.log")
	if cmd.Start() != nil {
		quit(exitFailed, failed)
	}
	ended := make(chan struct{})
	go func() { _ = cmd.Wait(); close(ended) }()
	port := 0
	for end := time.Now().Add(time.Minute); port == 0; time.Sleep(50 * time.Millisecond) {
		select {
		case <-ended:
			quit(exitFailed, failed)
		default:
		}
		if time.Now().After(end) {
			quit(exitFailed, failed)
		}
		if p := rec.status().Port; p > 0 && healthy(p) {
			port = p
		}
	}
	printPlan(o, places, news)
	// Two runs can share one computer. The agent passes this id to wait, so each wait reports its own run.
	say("RUN: " + id)
	say("LOADER: " + loader(port, id, o.canvas))
	return 0
}

func healthy(port int) bool {
	c := http.Client{Timeout: time.Second}
	r, err := c.Get("http://127.0.0.1:" + strconv.Itoa(port) + "/health")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	_, _ = io.Copy(io.Discard, r.Body)
	return r.StatusCode == 200
}

func cmdServe(o *options) int {
	dirs, _ := downloadFolders()
	h, err := startHelper(o, o.run, o.port, false, dirs, func(string) {})
	if err != nil {
		quit(exitFailed, "%s", err)
	}
	<-h.finished
	return 0
}

func viewerScript() string { return compact(kit.Viewer()) }

func cmdWait(o *options) int {
	id := o.run
	if id == "" {
		b, _ := os.ReadFile(state("last"))
		id = strings.TrimSpace(string(b))
	}
	if id != "" && isDir(backgroundDir(id)) {
		return follow(id, time.Duration(o.max)*time.Second, nil)
	}
	if id == "" || !filepath.IsLocal(id) || !isDir(state("runs", id)) {
		say("NO_RUN: easel has no run with the id '%s'. Use the id from the RUN line that start printed.", id)
		return 0
	}
	rec := newRecord(id)
	again := "wait --run " + id
	for began := time.Now(); time.Since(began) < time.Duration(o.max)*time.Second; time.Sleep(500 * time.Millisecond) {
		st := rec.status()
		switch {
		case st.State == "finished":
			say(st.Summary)
			return 0
		case st.State == "login":
			say("LOGIN: Canvas says the browser is not signed in. Ask the user to sign in to Canvas in the Chrome tab. "+
				"When the tab shows Canvas again, run the LOADER again, then run %s.", again)
			return 0
		case st.State == "viewer" && !st.ViewerTold:
			rec.set(func(s *status) { s.ViewerTold = true })
			say("VIEWER: the Canvas tab is moving to Canvas's document viewer to collect annotated feedback for %d file(s).", st.Viewer)
			say("Run the script below in that tab with javascript_tool. If it returns NOT_READY, wait 3 seconds and run it again.")
			if _, asks := downloadFolders(); asks {
				say("The browser asks where to save downloads: tell the user to click Save when the dialog appears.")
			}
			say("Then run %s.\nVIEWER_JS:", again)
			say("%s", viewerScript())
			return 0
		case !st.Connected && seconds(time.Now())-st.Started > 90 && time.Since(began) > 20*time.Second:
			say("NOT_CONNECTED: the Canvas tab has not reached the helper. Check the LOADER result: " +
				"PERMISSION_PROMPT means the user must click Allow in Chrome's box; PERMISSION_DENIED means the user must allow " +
				"'Apps on device' (or 'Local network access') in the site settings for Canvas, then you run the LOADER again.")
			return 0
		}
	}
	say("STILL_RUNNING: run %s again.", again)
	return 0
}

func cmdScale(o *options) int {
	if o.canvas == "" {
		o.canvas = core.Config().Canvas
	}
	if o.canvas == "" {
		quit(exitNeeds, "Give the Canvas address with --canvas https://<your canvas site>")
	}
	kept := core.SaveScale(canvasSite(o.canvas), o.set, o.title)
	if kept == "" {
		quit(exitFailed, `Give the scale as names and minimum percentages, for example: --set "%s"`, scaleExample)
	}
	say(kept)
	return 0
}
