package core

import (
	"os"
	"path/filepath"
	"strings"
)

// Rebuild writes the notes of one unit from a saved bundle, with no browser.
func Rebuild(bundlePath, target, canvas string, tidy, resetEdited bool) (out string, err error) {
	err = guard(func() {
		b, e := readJSON(bundlePath)
		must(e)
		target, _ = filepath.Abs(target)
		at := target
		if !exists(at) {
			at = ""
		}
		u := newUnit(str(b.At("unit")), at, filepath.Dir(target))
		if at == "" {
			mkdir(target)
			u.Target = target
		}
		u.tidy, u.resetEdited = tidy, resetEdited
		setOrigin(or(canvas, or(u.old.S("canvas"), b.S("origin"))), u)
		need := u.offline(b, "offline")
		out = u.Report + "\n(offline rebuild: " + str(len(need)) + " files would have been downloaded)"
	})
	return
}

func (u *Unit) offline(b *Map, why string) []string {
	need, _ := u.planUnit(b)
	for _, fid := range need {
		u.failed.Set(fid, why)
	}
	u.viewerKeys = nil
	u.finalize(false)
	return need
}

// Refresh writes notes again from the last Canvas data on this computer, with no browser. It serves --reset-edited and
// a new grade scale.
func Refresh(codes []string, root string, resetEdited bool) (out string, err error) {
	var lines []string
	err = guard(func() {
		cfg := loadConfig()
		if root == "" {
			root = or(cfg.S("root"), ".")
		} else if home, e := os.UserHomeDir(); e == nil && (root == "~" || strings.HasPrefix(root, "~/")) {
			root = home + root[1:]
		}
		root = disk.Real(root)
		for _, code := range codes {
			target := findTarget(root, code, hostOf(cfg.S("canvas")))
			u := newUnit(code, target, root)
			setOrigin(cfg.S("canvas"), u)
			b := lastBundle(code)
			if b.Len() == 0 || target == "" {
				lines = append(lines, u.Code+": no earlier run found under "+root+" for "+hostOf(origin)+"; run start instead")
				continue
			}
			u.resetEdited = resetEdited
			u.offline(b, "not downloaded yet")
			n := len(u.result.reset)
			lines = append(lines, u.Code+": notes rewritten from the last Canvas data ("+str(len(u.result.written))+" changed"+
				when(n > 0, "; replaced "+str(n)+" edited note(s), copies in .easel/backups")+")")
		}
	})
	return strings.Join(lines, "\n"), err
}

// endingDisk ends the program right after its change number at, as a closed terminal window does.
type endingDisk struct {
	realDisk
	at, n int
}

func (d *endingDisk) done(err error) error {
	if d.n++; d.n == d.at {
		os.Exit(9)
	}
	return err
}

func (d *endingDisk) Write(p string, b []byte) error  { return d.done(d.realDisk.Write(p, b)) }
func (d *endingDisk) Append(p string, b []byte) error { return d.done(d.realDisk.Append(p, b)) }
func (d *endingDisk) Rename(from, to string) error    { return d.done(d.realDisk.Rename(from, to)) }
func (d *endingDisk) Remove(p string) error           { return d.done(d.realDisk.Remove(p)) }

// Trial runs one unit from a spec, as the helper server does, for the comparison tool. The spec names the unit code, the
// notes folder (root), the bundle, the downloads (received: id to path), the failed downloads and the feedback.
func Trial(specPath string) (out string, err error) {
	debugPanics = os.Getenv("EASEL_TEST_PANIC") != ""
	Version = or(os.Getenv("EASEL_TEST_VERSION"), Version)
	if n := int(num(os.Getenv("EASEL_TEST_STOP"))); n > 0 {
		SetDisk(&endingDisk{at: n})
	}
	err = guard(func() {
		spec, e := readJSON(specPath)
		must(e)
		b, e := readJSON(spec.S("bundle"))
		must(e)
		root := spec.S("root")
		setOrigin(or(b.S("origin"), "https://canvas.example.edu"), nil)
		u := newUnit(str(b.At("unit")), findTarget(root, str(b.At("unit")), ""), root)
		u.tidy, u.resetEdited, u.media = spec.T("tidy"), spec.T("reset_edited"), spec.T("media")
		need, keys := u.planUnit(b)
		for _, fid := range need {
			if p := spec.M("received").S(fid); p != "" && isWebPage(p, b.M("files").M(fid)) {
				u.failed.Set(fid, "web page")
			} else if p != "" {
				u.receive(fid, p)
			} else {
				u.failed.Set(fid, or(spec.M("failed").S(fid), "500"))
			}
		}
		u.finalize(false)
		if f := spec.M("feedback"); f != nil {
			u.viewerKeys = keys
			applyFeedback([]*Unit{u}, f)
		}
		if spec.T("save") {
			writeText(bundlePath(u.Code), u.bundleJSON)
		}
		out = u.Summary
	})
	return
}
