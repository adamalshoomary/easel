package app

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// Updates come from the latest published release. A release holds one program for each system, and SHA256SUMS with the
// hash of each. EASEL_FROM points at another copy of the release files, for tests.

const releases = "https://github.com/adamalshoomary/easel/releases/latest/download"

func releaseFile(name string) string {
	from := os.Getenv("EASEL_FROM")
	if from == "" {
		from = releases
	}
	return strings.TrimRight(from, "/") + "/" + name
}

// ProgramName is the name of a system's program in a release, such as easel-darwin-arm64.
func ProgramName(system, processor string) string {
	return "easel-" + system + "-" + processor + when(system == "windows", ".exe")
}

func fetch(name string, limit time.Duration, into io.Writer) error {
	c := http.Client{Timeout: limit}
	r, err := c.Get(releaseFile(name))
	if err != nil {
		return errors.New("no answer from the download site")
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return fmt.Errorf("%s: HTTP %d", name, r.StatusCode)
	}
	n, err := io.Copy(into, r.Body)
	if err != nil || r.ContentLength >= 0 && n != r.ContentLength {
		return errors.New(name + " arrived cut off")
	}
	return nil
}

var numberRe = regexp.MustCompile(`\d+`)

// newer compares two versions, such as 5.2.0 and 5.10.0.
func newer(a, b string) bool {
	x, y := numberRe.FindAllString(a, 3), numberRe.FindAllString(b, 3)
	for i := range 3 {
		at := func(l []string) int {
			if i >= len(l) {
				return 0
			}
			n, _ := strconv.Atoi(l[i])
			return n
		}
		if at(x) != at(y) {
			return at(x) > at(y)
		}
	}
	return false
}

// checkUpdate installs a newer published release when one exists. news is a line for the student, or "". again is true
// when a new program is in place, and the command must run again from it.
func checkUpdate() (news string, again bool) {
	if os.Getenv("EASEL_NO_UPDATE") != "" || !isInstalled() {
		return "", false // a program in another place, such as a build from the source, stays as it is
	}
	clearOldProgram(programPath())
	var b strings.Builder
	if fetch("VERSION", 4*time.Second, &b) != nil {
		return "Couldn't check for updates, carrying on with what you have.", false
	}
	words := strings.Fields(b.String())
	if len(words) == 0 || !newer(words[0], core.Version) {
		_ = writeSkill() // repairs a skill folder that lost a file
		return "", false
	}
	want := words[0]
	if err := update(want); err != nil {
		return fmt.Sprintf("easel %s is out, but it did not install (%s). Carrying on with %s.", want, err, core.Version), false
	}
	return fmt.Sprintf("easel updated from %s to %s.", core.Version, want), true
}

// update downloads the new program, checks it, tries it, and only then puts it in place.
func update(want string) error {
	name := ProgramName(runtime.GOOS, runtime.GOARCH)
	var sums strings.Builder
	if err := fetch("SHA256SUMS", 20*time.Second, &sums); err != nil {
		return err
	}
	hash := ""
	for _, l := range strings.Split(sums.String(), "\n") {
		if f := strings.Fields(l); len(f) == 2 && strings.TrimPrefix(f[1], "*") == name {
			hash = f[0]
		}
	}
	if hash == "" {
		return errors.New("the release has no program for this system")
	}
	f, err := os.CreateTemp(binDir(), ".update-*"+filepath.Ext(name)) // beside the old program, so that no step crosses a disk
	if err != nil {
		return errors.New("easel could not write in " + shortPath(binDir()))
	}
	fresh := f.Name()
	defer os.Remove(fresh)
	h := sha256.New()
	err = fetch(name, 10*time.Minute, io.MultiWriter(f, h))
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	if hex.EncodeToString(h.Sum(nil)) != hash {
		return errors.New("the download does not match its hash")
	}
	if err := os.Chmod(fresh, 0o755); err != nil {
		return err
	}
	out, err := exec.Command(fresh, "version").Output()
	if got := strings.TrimSpace(string(out)); err != nil || got != want {
		return errors.New("the new program does not run on this computer")
	}
	if err := replaceProgram(fresh, programPath()); err != nil {
		return err
	}
	cmd := exec.Command(programPath(), "_skill") // the new program writes its own skill files
	if err := cmd.Run(); err != nil {
		return nil // the next run writes them
	}
	return nil
}

// runAgain runs the same command with the new program. It gets the same Ctrl-C and ends the run itself.
func runAgain() int {
	cmd := exec.Command(programPath(), os.Args[1:]...)
	cmd.Env = append(os.Environ(), "EASEL_NO_UPDATE=1")
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	c := make(chan os.Signal, 4)
	signal.Notify(c, os.Interrupt)
	defer signal.Stop(c)
	err := cmd.Run()
	var ended *exec.ExitError
	if errors.As(err, &ended) {
		return max(ended.ExitCode(), 1)
	}
	if err != nil {
		say("easel could not start again: %s", err)
		return exitFailed
	}
	return 0
}

func cmdUpdate() int {
	os.Unsetenv("EASEL_NO_UPDATE")
	if !isInstalled() {
		say("This easel is not the installed one, so it does not update itself.")
		return 0
	}
	news, _ := checkUpdate()
	if news == "" {
		news = "easel " + core.Version + " is up to date."
	}
	say(news)
	return 0
}
