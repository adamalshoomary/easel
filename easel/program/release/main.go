// Command release makes the files of an easel release in one folder: a program for each system, their hashes, the
// installers, and the files that a copy of easel from before 6.0.0 downloads when it updates.
//
//	go run ./program/release [-only darwin/arm64] [-version 9.9.9] [-serve 8765] OUT_DIR
//
// -serve answers the way GitHub releases do, for the tests of the installers: a redirect, then the file.
package main

import (
	"crypto/sha256"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/app"
)

var systems = []string{"darwin/arm64", "darwin/amd64", "windows/amd64", "windows/arm64", "linux/amd64", "linux/arm64"}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "release:", err)
		os.Exit(1)
	}
}

// helper is the last Python helper with the bridge to the program in it, for copies of easel from before 6.0.0.
func helper(module, want string) string {
	b, err := os.ReadFile(filepath.Join(module, "skills", "easel", "scripts", "easel.py"))
	check(err)
	bridge, err := os.ReadFile(filepath.Join(module, "program", "release", "bridge.py"))
	check(err)
	s := regexp.MustCompile(`(?m)^VERSION = "[^"]+"$`).ReplaceAllString(string(b), `VERSION = "`+want+`"`)
	const last = "if __name__ == \"__main__\":\n"
	at := strings.LastIndex(s, last)
	if at < 0 || !strings.Contains(s, `VERSION = "`+want+`"`) {
		check(errors.New("easel.py has changed: the bridge has no place in it"))
	}
	return s[:at] + string(bridge) + "\n\n" + s[at:]
}

func main() {
	only := flag.String("only", "", "build for one system, such as darwin/arm64")
	version := flag.String("version", "", "name another version, for tests")
	serve := flag.Int("serve", 0, "serve the files on this port")
	flag.Parse()
	if flag.NArg() != 1 {
		flag.Usage()
		os.Exit(2)
	}
	out, err := filepath.Abs(flag.Arg(0))
	check(err)
	check(os.MkdirAll(out, 0o755))
	where, err := exec.Command("go", "list", "-m", "-f", "{{.Dir}}").Output()
	check(err)
	module := strings.TrimSpace(string(where))
	if *only != "" {
		systems = []string{*only}
	}
	flags := "-s -w"
	want := kit.Version()
	if *version != "" {
		want = *version
		flags += " -X github.com/adamalshoomary/easel/easel.version=" + want
	}
	var wg sync.WaitGroup
	errs := make([]error, len(systems))
	for i, s := range systems {
		system, processor, _ := strings.Cut(s, "/")
		cmd := exec.Command("go", "build", "-trimpath", "-buildvcs=false", "-ldflags", flags, "-o", filepath.Join(out, app.ProgramName(system, processor)), "./program")
		cmd.Dir = module
		cmd.Env = append(os.Environ(), "CGO_ENABLED=0", "GOOS="+system, "GOARCH="+processor)
		cmd.Stderr = os.Stderr
		wg.Add(1)
		go func() { defer wg.Done(); errs[i] = cmd.Run() }()
	}
	wg.Wait()
	for _, err := range errs {
		check(err)
	}
	put := func(name, text string) { check(os.WriteFile(filepath.Join(out, name), []byte(text), 0o644)) }
	copyOf := func(name, from string) {
		b, err := os.ReadFile(filepath.Join(module, filepath.FromSlash(from)))
		check(err)
		put(name, string(b))
	}
	copyOf("install.sh", "program/release/install.sh")
	copyOf("install.ps1", "program/release/install.ps1")
	for _, f := range kit.SkillFiles() {
		put(f[0], f[1])
	}
	put("VERSION", want+"\n")
	put("scrape.js", kit.Scrape())
	put("viewer.js", kit.Viewer())
	put("easel.py", helper(module, want))

	names, err := filepath.Glob(filepath.Join(out, "easel-*"))
	check(err)
	sort.Strings(names)
	sums := ""
	for _, n := range names {
		b, err := os.ReadFile(n)
		check(err)
		sums += fmt.Sprintf("%x  %s\n", sha256.Sum256(b), filepath.Base(n))
	}
	put("SHA256SUMS", sums)
	fmt.Printf("easel %s: %d programs in %s\n", want, len(names), out)
	if *serve == 0 {
		return
	}
	fmt.Printf("serving on http://127.0.0.1:%d/latest/download\n", *serve)
	check(http.ListenAndServe(fmt.Sprintf("127.0.0.1:%d", *serve), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if name, ok := strings.CutPrefix(r.URL.Path, "/latest/download/"); ok {
			http.Redirect(w, r, "/assets/"+name, http.StatusFound)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		http.ServeFile(w, r, filepath.Join(out, filepath.Base(r.URL.Path)))
	})))
}
