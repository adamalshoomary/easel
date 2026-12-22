package app

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// easel is one program, in ~/.easel/bin. It carries the skill for coding agents, and writes it into the two folders
// where agents look: Claude Code reads ~/.claude/skills, and most other agents read ~/.agents/skills.

func binDir() string { return state("bin") }

func programPath() string {
	if isWindows {
		return filepath.Join(binDir(), "easel.exe")
	}
	return filepath.Join(binDir(), "easel")
}

func isInstalled() bool { return real(self()) == real(programPath()) }

func skillFolders() []string {
	return []string{filepath.Join(home(), ".claude", "skills", "easel"), filepath.Join(home(), ".agents", "skills", "easel")}
}

// writeSkill puts this version's skill files in place where they differ, and removes easel's files from before 6.0.0.
func writeSkill() error {
	for _, dir := range skillFolders() {
		for _, f := range kit.SkillFiles() {
			p := filepath.Join(dir, f[0])
			if b, err := os.ReadFile(p); err == nil && string(b) == f[1] {
				continue
			}
			if err := writeFile(p, []byte(f[1])); err != nil {
				return err
			}
		}
		if os.Getenv(bridgeName) != "" {
			continue // the old helper started this program, and its files are in use
		}
		for _, old := range []string{"scripts/easel.py", "scripts/scrape.js", "scripts/viewer.js", ".installed.json"} {
			_ = os.Remove(filepath.Join(dir, filepath.FromSlash(old)))
		}
		_ = os.RemoveAll(filepath.Join(dir, "scripts", "__pycache__")) // Python made it from easel.py
		_ = os.Remove(filepath.Join(dir, "scripts"))                   // refuses a folder that holds anything else
	}
	return nil
}

// The helper from before 6.0.0 sets this when it hands a command over to the program.
const bridgeName = "EASEL_BRIDGE"

// putProgram copies this program to its place, when it runs from anywhere else.
func putProgram() error {
	to := programPath()
	clearOldProgram(to)
	if !isInstalled() {
		if err := os.MkdirAll(binDir(), 0o777); err != nil {
			return err
		}
		if !sameFile(self(), to) {
			if err := copyProgram(self(), to+".new"); err != nil {
				return err
			}
			if err := replaceProgram(to+".new", to); err != nil {
				return err
			}
		}
	}
	if isWindows && os.Getenv(bridgeName) == "" { // the two launchers of the old helper
		_ = os.Remove(filepath.Join(binDir(), "easel"))
		_ = os.Remove(filepath.Join(binDir(), "easel.cmd"))
	}
	return nil
}

func sameFile(a, b string) bool {
	x, err := os.ReadFile(a)
	if err != nil {
		return false
	}
	y, err := os.ReadFile(b)
	return err == nil && bytes.Equal(x, y)
}

func copyProgram(from, to string) error {
	in, err := os.Open(from)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(to, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o755)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if e := out.Close(); err == nil {
		err = e
	}
	if err == nil {
		err = os.Chmod(to, 0o755)
	}
	return err
}

// ---- the command path

const pathMark = "# added by easel"

var shellSpecial = regexp.MustCompile("[\"\\\\`]")

// shellSettings is the settings file that gets the command-path line on macOS and Linux, and the line itself.
func shellSettings() (file, line string) {
	dir := binDir()
	if r, err := filepath.Rel(real(home()), real(dir)); err == nil && filepath.IsLocal(r) {
		dir = "$HOME/" + r
	}
	dir = shellSpecial.ReplaceAllString(dir, `\$0`)
	line = `export PATH="` + dir + `:$PATH"  ` + pathMark
	in := func(parts ...string) string { return filepath.Join(append([]string{home()}, parts...)...) }
	switch filepath.Base(os.Getenv("SHELL")) {
	case "fish": // fish reads every file in conf.d, so easel writes a file of its own
		return in(".config", "fish", "conf.d", "easel.fish"), `fish_add_path -g "` + dir + `"  ` + pathMark
	case "zsh":
		if d := os.Getenv("ZDOTDIR"); d != "" {
			return filepath.Join(d, ".zshrc"), line
		}
		return in(".zshrc"), line
	case "bash":
		if !isMac {
			return in(".bashrc"), line
		}
		// A login shell reads the first of these that exists. A new .bash_profile would hide the student's .profile.
		for _, n := range []string{".bash_profile", ".bash_login", ".profile"} {
			if isFile(in(n)) {
				return in(n), line
			}
		}
		return in(".bash_profile"), line
	}
	return in(".profile"), line
}

// onPath says where easel's folder is on the command path already, or "".
func onPath() string {
	for _, p := range filepath.SplitList(os.Getenv("PATH")) {
		if strings.HasPrefix(p, "~/") {
			p = home() + p[1:]
		}
		if p != "" && (filepath.Clean(p) == filepath.Clean(binDir()) || isWindows && strings.EqualFold(filepath.Clean(p), filepath.Clean(binDir()))) {
			return "this terminal's command path"
		}
	}
	if isWindows {
		return when(onWindowsPath(binDir()), "your Windows user setting")
	}
	file, _ := shellSettings()
	if b, err := os.ReadFile(file); err == nil && strings.Contains(string(b), pathMark) {
		return shortPath(file)
	}
	return ""
}

// addToPath puts easel's folder on the command path: one line in the shell settings file, or the Windows user setting.
// This is the one change that easel makes outside its own files, after the student says yes (owner, 2026-10-19).
func addToPath() (where string, err error) {
	if isWindows {
		return "your Windows user setting", addToWindowsPath(binDir())
	}
	file, line := shellSettings()
	if err := os.MkdirAll(filepath.Dir(file), 0o777); err != nil {
		return "", err
	}
	old, _ := os.ReadFile(file)
	f, err := os.OpenFile(file, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return "", err
	}
	defer f.Close()
	_, err = f.WriteString(when(len(old) > 0 && old[len(old)-1] != '\n', "\n") + line + "\n")
	return shortPath(file), err
}

func pathUnanswered() bool { return isInstalled() && core.Config().Path == "" && onPath() == "" }

// pathQuestion asks an agent to put the question to the student. It comes after each run until the student answers.
func pathQuestion() string {
	return "PATH_QUESTION: ask the student once whether easel may add " + shortPath(binDir()) + " to the command path, so that " +
		"typing easel works in any new terminal. Then run this easel command again with: install --path yes, or install --path no."
}

// cmdInstall puts the program and the skill in place and, after a yes, puts easel's folder on the command path. The
// installers run it. It asks the student once. A later install changes the command path only with --path yes.
func cmdInstall(o *options) int {
	watchCancel()
	err := putProgram()
	if err == nil {
		err = writeSkill()
	}
	if err != nil {
		if os.IsPermission(err) {
			refuse(err)
		}
		say("easel could not put its files in place (%s). Close other easel windows, then try again.", err)
		return exitFailed
	}
	where, answer := onPath(), o.path
	if answer == "" && where != "" {
		answer = "yes"
	} else if answer == "" && core.Config().Path == "" && atTerminal(o.agent) {
		if s, ok := ask("Add easel to your command path, so that you can type easel in any terminal? [Y/n] "); ok {
			answer = "yes"
			if saidNo(s) {
				answer = "no"
			}
		}
	}
	added := ""
	if answer == "yes" && where == "" {
		if added, err = addToPath(); err != nil {
			say("easel could not change the command path (%s).", err)
			return exitFailed
		}
	}
	if answer != "" {
		core.Remember(func(s *core.Settings) { s.Path = answer })
	}
	full := programPath()
	if isWindows {
		full = typedPath(full)
	} else if full = shortPath(full); strings.Contains(full, " ") {
		full = `"` + programPath() + `"`
	}
	say("easel %s is installed.", core.Version)
	switch {
	case added != "":
		say("easel added its folder to the command path in %s. Open a new terminal, then type easel and your unit codes, for example: easel IFB201 IFB220", added)
	case where != "":
		say("To update your notes, type easel and your unit codes, for example: easel IFB201 IFB220")
	default:
		say("To update your notes, type %s and your unit codes, for example: %s IFB201 IFB220", full, full)
		if core.Config().Path == "" {
			say(pathQuestion())
		} else {
			say("To type easel alone, run: %s install --path yes", full)
		}
	}
	say("In Claude Code, type /easel and your unit codes. In Codex, type $easel and your unit codes. " +
		"In Antigravity CLI, start agy in your home folder, then type /easel and your unit codes.")
	return 0
}
