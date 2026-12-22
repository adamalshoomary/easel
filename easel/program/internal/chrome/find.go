package chrome

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"
)

const system = runtime.GOOS

func installed() []string {
	home, _ := os.UserHomeDir()
	switch system {
	case "darwin":
		const app = "Google Chrome.app/Contents/MacOS/Google Chrome"
		return []string{filepath.Join("/Applications", app), filepath.Join(home, "Applications", app)}
	case "windows":
		var out []string
		for _, v := range []string{"PROGRAMFILES", "ProgramW6432", "PROGRAMFILES(X86)", "LOCALAPPDATA"} {
			if d := os.Getenv(v); d != "" {
				out = append(out, filepath.Join(d, "Google", "Chrome", "Application", "chrome.exe"))
			}
		}
		return out
	}
	a, _ := exec.LookPath("google-chrome")
	b, _ := exec.LookPath("google-chrome-stable")
	return []string{a, b, "/opt/google/chrome/chrome"}
}

var (
	versionRe = regexp.MustCompile(`\d+\.\d+\.\d+\.\d+`)
	plistRe   = regexp.MustCompile(`<key>CFBundleShortVersionString</key>\s*<string>([^<]*)</string>`)
)

// Version is Chrome's version, such as 155.0.8059.84, or "". It comes from files where that is possible: on Windows,
// `chrome.exe --version` opens a window.
func Version(program string) string {
	switch {
	case system == "darwin" && filepath.Base(filepath.Dir(program)) == "MacOS":
		b, err := os.ReadFile(filepath.Join(filepath.Dir(filepath.Dir(program)), "Info.plist"))
		if m := plistRe.FindSubmatch(b); err == nil && m != nil {
			return string(m[1])
		}
	case system == "windows":
		best := ""
		entries, _ := os.ReadDir(filepath.Dir(program))
		for _, e := range entries {
			if n := e.Name(); e.IsDir() && versionRe.FindString(n) == n && newer(n, best) {
				best = n
			}
		}
		return best
	}
	return versionRe.FindString(output(30*time.Second, program, "--version"))
}

func newer(a, b string) bool {
	x, y := strings.Split(a, "."), strings.Split(b, ".")
	if len(y) != len(x) {
		return true
	}
	for i := range x {
		m, _ := strconv.Atoi(x[i])
		n, _ := strconv.Atoi(y[i])
		if m != n {
			return m > n
		}
	}
	return false
}

func output(limit time.Duration, name string, args ...string) string {
	ctx, stop := context.WithTimeout(context.Background(), limit)
	defer stop()
	b, _ := exec.CommandContext(ctx, name, args...).Output()
	return string(b)
}

// Keyring names the Chrome password store of this Linux desktop's keyring, or "" when no keyring answers. Without a
// keyring, Chromium keeps its keys in a store that its documentation calls plain text, so easel keeps no sign-in there.
func Keyring() string {
	names := ""
	for _, tool := range [][]string{
		{"dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus"},
		{"gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus", "--method"},
	} {
		for _, method := range []string{"org.freedesktop.DBus.ListNames", "org.freedesktop.DBus.ListActivatableNames"} {
			names += output(5*time.Second, tool[0], append(append([]string{}, tool[1:]...), method)...)
		}
		if names != "" {
			break
		}
	}
	return keyringIn(names)
}

func keyringIn(names string) string {
	for _, k := range [][2]string{{"org.freedesktop.secrets", "gnome-libsecret"}, {"org.kde.kwalletd6", "kwallet6"}, {"org.kde.kwalletd5", "kwallet5"}} {
		if strings.Contains(names, `"`+k[0]+`"`) || strings.Contains(names, "'"+k[0]+"'") {
			return k[1]
		}
	}
	return ""
}
