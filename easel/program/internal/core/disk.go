package core

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Disk is where the notes live: the computer's own files, or a copy in memory inside a browser.
type Disk interface {
	Stat(path string) (fs.FileInfo, error)
	List(path string) ([]string, error) // names in the order the disk gives them
	Open(path string) (io.ReadCloser, error)
	Write(path string, data []byte) error // in full or not at all
	Append(path string, data []byte) error
	Rename(from, to string) error
	Remove(path string) error
	MkdirAll(path string) error
	Copy(from, to string) error // with the time of last change
	Real(path string) string    // with links followed
	Temp(prefix string) string  // a new folder for downloads that wait
	DropTemp(path string)
}

var disk Disk = realDisk{}

// SetDisk puts the notes on another disk, such as one in memory.
func SetDisk(d Disk) { disk = d }

type realDisk struct{}

func (realDisk) Stat(p string) (fs.FileInfo, error)   { return os.Stat(p) }
func (realDisk) Open(p string) (io.ReadCloser, error) { return os.Open(p) }
func (realDisk) MkdirAll(p string) error              { return os.MkdirAll(p, 0o777) }

func (realDisk) DropTemp(p string) { _ = os.RemoveAll(p) }

func (realDisk) Temp(prefix string) string {
	d, err := os.MkdirTemp("", prefix)
	must(err)
	return d
}

func (realDisk) List(p string) ([]string, error) {
	f, err := os.Open(p)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return f.Readdirnames(-1)
}

func (d realDisk) Write(p string, data []byte) error {
	tmp := p + ".easel-tmp"
	if strings.HasPrefix(p, State()+string(filepath.Separator)) {
		// Two runs at once share easel's own folder, and must not move each other's file away. Notes keep the short name,
		// so a run that is killed leaves at most one file beside a note.
		tmp = p + "." + strconv.Itoa(os.Getpid()) + ".easel-tmp"
	}
	for end := time.Now().Add(patience); ; time.Sleep(200 * time.Millisecond) {
		err := os.WriteFile(tmp, data, 0o666)
		if err == nil {
			break
		}
		if !heldOpen(err) || time.Now().After(end) {
			return err
		}
	}
	return d.Rename(tmp, p)
}

func (realDisk) Append(p string, data []byte) error {
	for end := time.Now().Add(patience); ; time.Sleep(100 * time.Millisecond) {
		f, err := os.OpenFile(p, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o666)
		if err == nil {
			_, err = f.Write(data)
			if e := f.Close(); err == nil {
				err = e
			}
			return err
		}
		if !heldOpen(err) || time.Now().After(end) {
			return err
		}
	}
}

const patience = 3 * time.Second

// Rename replaces the target, as on every system. Windows refuses while another program holds a file open, such as
// slides open in PowerPoint or a file that antivirus reads for a moment, so it tries again for a few seconds.
// No system can rename a file onto another drive, such as notes on D: with downloads on C:, so it copies the file first.
func (d realDisk) Rename(from, to string) error {
	for end := time.Now().Add(patience); ; time.Sleep(200 * time.Millisecond) {
		err := os.Rename(from, to)
		switch {
		case err == nil:
			return nil
		case otherDrive(err):
			near := to + ".easel-tmp"
			if err := d.Copy(from, near); err != nil {
				return err
			}
			if err := d.Rename(near, to); err != nil {
				return err
			}
			return d.Remove(from)
		case !heldOpen(err):
			return err
		case time.Now().After(end):
			return errors.New("close " + filepath.Base(to) + " in any program that has it open, then run easel again")
		}
	}
}

func (realDisk) Remove(p string) error {
	for end := time.Now().Add(patience); ; time.Sleep(200 * time.Millisecond) {
		err := os.Remove(p)
		if err == nil || errors.Is(err, fs.ErrNotExist) {
			return nil
		}
		if !heldOpen(err) || time.Now().After(end) {
			return err
		}
	}
}

func (realDisk) Copy(from, to string) error {
	in, err := os.Open(from)
	if err != nil {
		return err
	}
	defer in.Close()
	st, err := in.Stat()
	if err != nil {
		return err
	}
	out, err := os.OpenFile(to, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, st.Mode().Perm())
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if e := out.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Chtimes(to, st.ModTime(), st.ModTime())
}

func (realDisk) Real(p string) string {
	if r, err := filepath.EvalSymlinks(p); err == nil {
		if a, err := filepath.Abs(r); err == nil {
			return a
		}
	}
	a, _ := filepath.Abs(p)
	return a
}

// ---- what the rest of the package uses

func stat(p string) fs.FileInfo {
	st, err := disk.Stat(p)
	if err != nil {
		return nil
	}
	return st
}

func exists(p string) bool { return stat(p) != nil }

func isDir(p string) bool {
	st := stat(p)
	return st != nil && st.IsDir()
}

func isFile(p string) bool {
	st := stat(p)
	return st != nil && st.Mode().IsRegular()
}

func fileSize(p string) int64 {
	if st := stat(p); st != nil {
		return st.Size()
	}
	return -1
}

func readBytes(p string) ([]byte, error) {
	f, err := disk.Open(p)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(f)
}

func readText(p string) string {
	b, err := readBytes(p)
	must(err)
	return decode(b)
}

func readJSON(p string) (*Map, error) {
	b, err := readBytes(p)
	if err != nil {
		return nil, err
	}
	v, err := parseJSON(string(b))
	if err != nil {
		return nil, err
	}
	m := asMap(v)
	if m == nil {
		return nil, errors.New("no JSON object in " + p)
	}
	return m, nil
}

func mkdir(p string) { must(disk.MkdirAll(p)) }

func writeBytes(p string, b []byte) {
	mkdir(filepath.Dir(p))
	must(disk.Write(p, b))
}

func writeText(p, s string) { writeBytes(p, []byte(s)) }

func rename(from, to string) {
	mkdir(filepath.Dir(to))
	must(disk.Rename(from, to))
}

func hexSum(b []byte) string {
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])[:16]
}

// fileSHA is "" when the file cannot be read.
func fileSHA(p string) string {
	f, err := disk.Open(p)
	if err != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return ""
	}
	return hex.EncodeToString(h.Sum(nil))[:16]
}

func sameBytes(a, b string) bool {
	x := fileSHA(a)
	return x != "" && x == fileSHA(b)
}

// list gives the full paths of everything in a folder.
func list(dir string) []string {
	names, err := disk.List(dir)
	if err != nil {
		return nil
	}
	for i, n := range names {
		names[i] = filepath.Join(dir, n)
	}
	return names
}

// walk gives everything below a folder, in order of name, so that two runs report the same list.
func walk(dir string) []string {
	var out []string
	var visit func(dir string)
	visit = func(dir string) {
		for _, p := range list(dir) {
			out = append(out, p)
			if isDir(p) && !isLink(p) {
				visit(p)
			}
		}
	}
	visit(dir)
	key := func(p string) string { return strings.ReplaceAll(p, string(filepath.Separator), "\x00") }
	sort.Slice(out, func(i, j int) bool { return key(out[i]) < key(out[j]) })
	return out
}

func isLink(p string) bool {
	if _, ok := disk.(realDisk); !ok {
		return false
	}
	st, err := os.Lstat(p)
	return err == nil && st.Mode()&fs.ModeSymlink != 0
}

func filesBelow(dir string) []string {
	out := []string{}
	for _, p := range walk(dir) {
		if isFile(p) {
			out = append(out, p)
		}
	}
	return out
}

func markdownIn(paths []string) []string {
	out := []string{}
	for _, p := range paths {
		if strings.HasSuffix(p, ".md") {
			out = append(out, p)
		}
	}
	return out
}

// rel gives a path inside the unit folder with forward slashes, as the records hold it.
func rel(dir, p string) string {
	r, err := filepath.Rel(dir, p)
	if err != nil {
		return filepath.ToSlash(p)
	}
	return filepath.ToSlash(r)
}

func base(p string) string { return filepath.Base(p) }

// stem is a file's name without its extension.
func stem(p string) string { s, _ := pathParts(p); return s }

func suffix(p string) string { _, s := pathParts(p); return s }

func pathParts(p string) (string, string) {
	n := base(p)
	if i := strings.LastIndexByte(n, '.'); i > 0 && i < len(n)-1 {
		return n[:i], n[i:]
	}
	return n, ""
}

func linkPath(fromDir, target string) string {
	return strings.NewReplacer("(", "%28", ")", "%29").Replace(quote(rel(fromDir, target), "/"))
}

// seconds is a file's time of last change, in whole seconds.
func seconds(st fs.FileInfo) int64 { return st.ModTime().Unix() }
