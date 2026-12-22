package app

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime/debug"
	"strconv"

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

// Main runs one easel command and gives its exit code.
func Main(args []string) (code int) {
	core.Version = kit.Version()
	id := os.Getenv(backgroundName)
	defer func() { code = ended(recover(), code) }()
	o, err := parse(args)
	if err != nil {
		fmt.Fprintf(os.Stderr, "easel: %s.\n%s\n", err, usage())
		return exitNeeds
	}
	if o.background && id != "" { // tell the program that follows this run how it ended
		defer func() {
			code = ended(recover(), code)
			_ = writeFile(filepath.Join(backgroundDir(id), "end"), []byte(strconv.Itoa(code)))
		}()
	}
	switch o.cmd {
	case "run", "start", "signin", "bookmark":
		if !atTerminal(o.agent) && os.Getenv(sandboxName) != "" {
			quit(exitNeeds, sandboxed("the agent ran easel inside its sandbox.", true))
		}
	}
	return dispatch(o)
}

// ended turns what stopped the program into an exit code: a quit, a refused write or a fault in easel.
func ended(p any, code int) (out int) {
	if p == nil {
		return code
	}
	if s, ok := p.(stop); ok {
		return s.code
	}
	err, ok := p.(core.Failure)
	if !ok {
		fmt.Printf("easel stopped on an error: %v\n%s", p, debug.Stack())
		return exitFailed
	}
	defer func() { out = ended(recover(), exitFailed) }()
	refuse(err)
	return exitFailed
}

func dispatch(o *options) int {
	show := func(out string, err error) int {
		if out != "" {
			say(out)
		}
		if err == nil {
			return 0
		}
		if errors.Is(err, os.ErrPermission) {
			refuse(err)
		}
		fmt.Fprintln(os.Stderr, "easel:", err)
		return exitFailed
	}
	switch o.cmd {
	case "run":
		return cmdRun(o)
	case "start":
		return cmdStart(o)
	case "_serve":
		return cmdServe(o)
	case "_skill":
		_ = putProgram()
		return show("", writeSkill())
	case "signin":
		return cmdSignin(o)
	case "bookmark":
		return cmdBookmark(o)
	case "install":
		return cmdInstall(o)
	case "wait":
		return cmdWait(o)
	case "viewer-js":
		say("%s", viewerScript())
	case "scale":
		return cmdScale(o)
	case "refresh":
		return show(core.Refresh(o.words, o.root, o.resetEdited))
	case "rebuild":
		if len(o.words) != 1 || o.target == "" {
			quit(exitNeeds, "easel rebuild needs one bundle and --target DIR")
		}
		return show(core.Rebuild(o.words[0], o.target, o.canvas, o.tidy, o.resetEdited))
	case "update":
		return cmdUpdate()
	case "version":
		say(core.Version)
	default:
		say(usage())
	}
	return 0
}
