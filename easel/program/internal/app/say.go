// Package app is the easel command: the update, the sign-in, the bookmark, the install and the commands that agents use.
package app

import (
	"bufio"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"time"

	"golang.org/x/term"

	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

const (
	isWindows = runtime.GOOS == "windows"
	isMac     = runtime.GOOS == "darwin"
	isLinux   = runtime.GOOS == "linux"
)

func say(format string, a ...any) {
	if len(a) > 0 {
		format = fmt.Sprintf(format, a...)
	}
	if isWindows && !term.IsTerminal(int(os.Stdout.Fd())) {
		// Windows PowerShell 5.1 reads captured output in the computer's old code page, where "…" shows as "ΓÇª".
		format = strings.ReplaceAll(format, "…", "...")
	}
	fmt.Println(format) // a closed terminal is no reason to stop: the run still ends cleanly
}

// stop ends the program with a code, from any depth. Main turns it into the exit code.
type stop struct{ code int }

// quit says a line and ends the program with a code.
func quit(code int, format string, a ...any) {
	if format != "" {
		say(format, a...)
	}
	panic(stop{code})
}

func when(ok bool, s string) string {
	if ok {
		return s
	}
	return ""
}

func plural(n int) string { return when(n != 1, "s") }

func home() string { h, _ := os.UserHomeDir(); return h }

func state(parts ...string) string { return filepath.Join(append([]string{core.State()}, parts...)...) }

// shortPath writes a path in the home folder with a ~.
func shortPath(p string) string {
	if r, err := filepath.Rel(real(home()), real(p)); err == nil && filepath.IsLocal(r) {
		return "~/" + filepath.ToSlash(r)
	}
	return p
}

// real follows links, also in the part of a path that exists.
func real(p string) string {
	if r, err := filepath.EvalSymlinks(p); err == nil {
		return r
	}
	d, f := filepath.Split(filepath.Clean(p))
	if d == "" || f == "" || d == p {
		return p
	}
	return filepath.Join(real(filepath.Clean(d)), f)
}

func isDir(p string) bool {
	st, err := os.Stat(p)
	return err == nil && st.IsDir()
}

func isFile(p string) bool {
	st, err := os.Stat(p)
	return err == nil && st.Mode().IsRegular()
}

// ---- who is asking

// Agents whose shell can look like a terminal. An agent gets SIGNIN_NEEDED and the other NEEDED lines, and no window opens.
var agentNames = []string{"CLAUDECODE", "GEMINI_CLI", "CODEX_SANDBOX", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT"}

// atTerminal is true when a student typed the command in a terminal and can answer it there.
func atTerminal(agent bool) bool {
	if agent {
		return false
	}
	for _, n := range agentNames {
		if os.Getenv(n) != "" {
			return false
		}
	}
	return isTerminal(os.Stdin) && isTerminal(os.Stdout)
}

func isTerminal(f *os.File) bool { return term.IsTerminal(int(f.Fd())) || isGitBash(f) }

// Codex runs an agent's commands in a sandbox unless the student gives it full access. The sandbox blocks the network
// and Chrome, and refuses writes outside the agent's folder. Codex sets CODEX_SANDBOX only inside the sandbox.
const sandboxName = "CODEX_SANDBOX"

func sandboxed(why string, nothingRead bool) string {
	return "SANDBOXED: " + why + " easel needs Chrome, the network and its folder " + shortPath(state()) + ". " + when(nothingRead, "Nothing was read. ") +
		"Run the same command again outside the sandbox, with the user's approval."
}

// ---- cancelling

var (
	cancelled  = make(chan struct{}) // closed when the student stops the command
	errStopped = errors.New("you cancelled the run")
)

// watchCancel makes Ctrl-C, a stop from another program and a closed terminal end the run in the same way: Chrome closes
// and the notes stay whole. A second Ctrl-C changes nothing, because a unit may be writing its notes.
func watchCancel() {
	c := make(chan os.Signal, 4)
	signal.Notify(c, os.Interrupt, syscall.SIGTERM, syscall.SIGHUP)
	go func() {
		var once sync.Once
		for range c {
			once.Do(func() { close(cancelled) })
		}
	}()
}

func isCancelled() bool {
	select {
	case <-cancelled:
		return true
	default:
		return false
	}
}

// pause waits. It is false when the student stops the command meanwhile.
func pause(d time.Duration) bool {
	select {
	case <-cancelled:
		return false
	case <-time.After(d):
		return true
	}
}

// ---- questions in the terminal

var typed = struct {
	once  sync.Once
	lines chan string
}{lines: make(chan string)}

// ask gives one typed answer. ok is false when nobody can type one.
func ask(question string) (answer string, ok bool) {
	fmt.Print(question)
	typed.once.Do(func() {
		go func() {
			r := bufio.NewReader(os.Stdin)
			for {
				s, err := r.ReadString('\n')
				if s != "" {
					typed.lines <- strings.TrimSpace(s)
				}
				if err != nil {
					close(typed.lines)
					return
				}
			}
		}()
	})
	select {
	case s, open := <-typed.lines:
		if !open {
			say("")
		}
		return s, open
	case <-cancelled:
		say("")
		return "", false
	}
}

// must is ask for an answer that easel cannot run without.
func must(question, why string) string {
	s, ok := ask(question)
	if isCancelled() {
		quit(exitCancelled, "Cancelled. Nothing was read.")
	}
	if !ok {
		quit(exitNeeds, why)
	}
	return s
}

func saidNo(s string) bool { return strings.HasPrefix(strings.ToLower(s), "n") }

// ---- the command as the student types it

// self is the path of this program.
func self() string {
	p, err := os.Executable()
	if err != nil {
		return os.Args[0]
	}
	return p
}

// command is what the student types for an easel command: `easel` when easel's folder is on the command path, else the
// program's path. An update needs the unit codes alone, so its command has no name.
func command(sub string) string {
	name := "easel"
	if p, err := exec.LookPath("easel"); err != nil || real(p) != real(self()) {
		name = typedPath(self())
	}
	return strings.TrimSpace(name + " " + sub)
}

// typedPath is a path in a form that every shell on this system runs. PowerShell refuses a quoted command with words
// after it, so Windows gets the short form of a path that holds a space.
func typedPath(p string) string { return asTyped(noSpaces(p), isWindows) }

// asTyped is for a drive that keeps no short names: PowerShell and cmd.exe both run cmd /c "path".
func asTyped(p string, windows bool) string {
	switch {
	case !strings.Contains(p, " "):
		return p
	case windows:
		return `cmd /c "` + p + `"`
	}
	return `"` + p + `"`
}
