package app

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

func newID() string {
	b := make([]byte, 2)
	_, _ = rand.Read(b)
	return time.Now().Format("20060102-150405") + "-" + hex.EncodeToString(b)
}

func askFolder(usual string) string {
	const why = "easel needs a notes folder. Nothing was read."
	for range 3 {
		s := must("Notes folder, the folder that holds or will hold your unit folders ["+usual+"]: ", why)
		p := usual
		if s != "" {
			p = folder(strings.Trim(s, `'"`))
		}
		if isDir(p) {
			return p
		}
		say("That folder does not exist: %s", p)
	}
	quit(exitNeeds, why)
	return ""
}

func askCanvas() string {
	const why = "easel needs the Canvas address. Nothing was read."
	s := must("Your Canvas address, for example https://canvas.qut.edu.au: ", why)
	if s == "" {
		quit(exitNeeds, why)
	}
	return s
}

// folder reads a path that a person typed: ~ is the home folder.
func folder(p string) string {
	if p == "~" || strings.HasPrefix(p, "~/") || strings.HasPrefix(p, `~\`) {
		p = home() + p[1:]
	}
	if a, err := filepath.Abs(p); err == nil {
		p = a
	}
	return real(p)
}

// canvasSite cleans a Canvas address to its site, such as https://canvas.example.edu. It stops on a text that is no address.
func canvasSite(s string) string {
	s = strings.TrimRight(strings.TrimSpace(s), "/")
	if !strings.HasPrefix(s, "http") {
		s = "https://" + s
	}
	u, err := url.Parse(s)
	if err != nil || u.Host == "" || strings.ContainsAny(u.Host, " \t") {
		quit(2, "%s is no Canvas address. An address looks like https://canvas.qut.edu.au. Nothing was read.", s)
	}
	return u.Scheme + "://" + strings.ToLower(u.Host)
}

// prepare finds the notes folder, the Canvas site and each unit's folder, and fills them in o. With atTerm it asks the
// student for a missing value. Without it, it prints a NEEDED line for the agent and stops.
func prepare(o *options, atTerm bool) []core.Place {
	cfg := core.Config()
	here, _ := os.Getwd()
	here = real(here)
	// A new terminal, and an agent started there, open in the home folder. A search of it reaches Desktop, Mail and other
	// apps' data, and macOS stops easel with a permission box. easel never searches the home folder.
	atHome := here == real(home())
	known := cfg.Root != "" && isDir(cfg.Root)
	switch {
	case o.root != "":
		o.root = folder(o.root)
	case !atHome && (core.AnyFolder(here, o.words) || !atTerm && cfg.Root == ""):
		o.root = here
	case known:
		o.root = cfg.Root
	case atTerm:
		o.root = askFolder(here)
	default:
		quit(2, "ROOT_NEEDED: ask the user which folder holds (or should hold) the unit folders, then run start again with --root.")
	}
	if !isDir(o.root) {
		quit(2, "ROOT_NEEDED: the notes folder does not exist: %s. Ask the user for the right folder.", o.root)
	}
	if o.target != "" {
		o.target = folder(o.target)
	}
	if o.canvas == "" {
		o.canvas = cfg.Canvas
	}
	if o.canvas == "" {
		o.canvas = core.FolderSite(o.root, o.target, o.words)
	}
	if o.canvas == "" {
		if !atTerm {
			quit(2, "CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run start again with --canvas.")
		}
		o.canvas = askCanvas()
	}
	o.canvas = canvasSite(o.canvas)
	places, err := core.Places(o.canvas, o.root, o.target, o.words)
	if err != nil {
		quit(2, "WRONG_SITE: %s. Nothing was read or written. Give the right --canvas address, or another --root for this site's notes.", err)
	}
	core.Remember(func(c *core.Settings) { c.Canvas, c.Root = o.canvas, o.root })
	return places
}

func printPlan(o *options, places []core.Place, news string) {
	if news != "" {
		say(news)
	}
	say("easel %s | Canvas %s | notes folder %s", core.Version, o.canvas, o.root)
	for _, p := range places {
		switch {
		case p.Folder == "":
			say("%s: new folder in %s, named after the course", p.Code, o.root)
		case p.Old:
			say("%s: %s -> %s (v3 folder: backup, then migrate)", p.Code, p.Mode, p.Folder)
		default:
			say("%s: %s -> %s", p.Code, p.Mode, p.Folder)
		}
	}
}

// ---- one run at a time

const busy = "BUSY: another easel run is going on this computer. Nothing was read. Run easel again when it has finished."

// takeLock lets one update or sign-in run at a time on this computer. Chrome lets one program use a profile, and two
// bookmark runs would wait for one click. The lock ends with the program that holds it, also after a crash.
func takeLock() func() {
	_ = os.MkdirAll(state(), 0o777)
	f, err := os.OpenFile(state("chrome.lock"), os.O_CREATE|os.O_RDWR, 0o666)
	if err != nil {
		refuse(err)
	}
	if lockFile(f) != nil {
		f.Close()
		quit(2, busy)
	}
	return func() { f.Close() }
}

// refuse ends the program on a write that the system refused.
func refuse(err error) {
	if !atTerminal(false) && errors.Is(err, os.ErrPermission) {
		quit(2, sandboxed("easel could not write ("+err.Error()+"). If the agent runs commands in a sandbox, the sandbox stopped easel.", false))
	}
	quit(1, "easel could not write its files: %s", err)
}

var stagingName = regexp.MustCompile(`^easel-[A-Z0-9_]+-[a-z0-9_]+$`)

// clearStaging removes the empty download folders that a stopped run left in the system's temporary folder: only
// folders that easel named, that are empty, and that are more than a day old.
func clearStaging() {
	entries, _ := os.ReadDir(os.TempDir())
	for _, e := range entries {
		if st, err := e.Info(); err == nil && e.IsDir() && stagingName.MatchString(e.Name()) && time.Since(st.ModTime()) > 24*time.Hour {
			_ = os.Remove(filepath.Join(os.TempDir(), e.Name())) // refuses a folder that holds anything
		}
	}
}
