//go:build js && wasm

package main

import (
	"bytes"
	"io"
	"io/fs"
	"path"
	"sort"
	"strings"
	"syscall/js"
	"time"
)

// memory holds the student's folder. The page gives a small file as bytes. For a large one it gives a function, and
// easel calls it only when a rule needs the file, so a folder with gigabytes of slides costs no memory.
type memory struct {
	files map[string]*node
	dirs  map[string]bool
	gone  map[string]bool // files of the student's folder that easel moved or removed
	temps int
}

type node struct {
	data []byte
	load js.Value // a function of the page that returns the bytes
	size int64
	time time.Time
	old  bool   // the same as in the student's folder
	from string // the path in the student's folder, for a file that easel moved
}

// moved is true for a large file that easel moved: the page copies it inside the student's folder.
func (n *node) moved() bool { return n.from != "" && n.data == nil }

func newMemory() *memory {
	return &memory{files: map[string]*node{}, dirs: map[string]bool{"/": true}, gone: map[string]bool{}}
}

func (n *node) bytes() []byte {
	if n.data == nil && n.load.Type() == js.TypeFunction {
		return bytesOf(n.load.Invoke())
	}
	return n.data
}

func (m *memory) put(p string, n *node) {
	if n.load.Type() != js.TypeFunction {
		n.size = int64(len(n.data))
	}
	m.files[p] = n
	if n.old {
		delete(m.gone, p)
	}
	_ = m.MkdirAll(path.Dir(p))
}

func missing(op, p string) error { return &fs.PathError{Op: op, Path: p, Err: fs.ErrNotExist} }

type info struct {
	name string
	n    *node
}

func (i info) Name() string { return i.name }
func (i info) IsDir() bool  { return i.n == nil }
func (i info) Sys() any     { return nil }
func (i info) Size() int64 {
	if i.n == nil {
		return 0
	}
	return i.n.size
}
func (i info) Mode() fs.FileMode {
	if i.n == nil {
		return fs.ModeDir | 0o755
	}
	return 0o644
}
func (i info) ModTime() time.Time {
	if i.n == nil {
		return time.Time{}
	}
	return i.n.time
}

func (m *memory) Stat(p string) (fs.FileInfo, error) {
	if n := m.files[p]; n != nil {
		return info{path.Base(p), n}, nil
	}
	if m.dirs[p] {
		return info{path.Base(p), nil}, nil
	}
	return nil, missing("stat", p)
}

func (m *memory) List(p string) ([]string, error) {
	if !m.dirs[p] {
		return nil, missing("open", p)
	}
	names := map[string]bool{}
	for f := range m.files {
		if path.Dir(f) == p {
			names[path.Base(f)] = true
		}
	}
	for d := range m.dirs {
		if d != "/" && path.Dir(d) == p {
			names[path.Base(d)] = true
		}
	}
	out := make([]string, 0, len(names))
	for n := range names {
		out = append(out, n)
	}
	sort.Strings(out)
	return out, nil
}

func (m *memory) Open(p string) (io.ReadCloser, error) {
	n := m.files[p]
	if n == nil {
		return nil, missing("open", p)
	}
	return io.NopCloser(bytes.NewReader(n.bytes())), nil
}

func (m *memory) Write(p string, data []byte) error {
	m.put(p, &node{data: append([]byte{}, data...), time: time.Now()})
	return nil
}

func (m *memory) Append(p string, data []byte) error {
	if n := m.files[p]; n != nil {
		data = append(append([]byte{}, n.bytes()...), data...)
	}
	return m.Write(p, data)
}

func (m *memory) Rename(from, to string) error {
	n := m.files[from]
	if n == nil {
		return missing("rename", from)
	}
	delete(m.files, from)
	if n.old {
		m.gone[from] = true
		n = &node{data: n.data, load: n.load, size: n.size, time: n.time, from: from}
	}
	delete(m.gone, to)
	m.files[to] = n
	return m.MkdirAll(path.Dir(to))
}

func (m *memory) Remove(p string) error {
	if n := m.files[p]; n != nil {
		delete(m.files, p)
		m.gone[p] = m.gone[p] || n.old
	} else if names, _ := m.List(p); len(names) == 0 {
		delete(m.dirs, p)
	}
	return nil
}

func (m *memory) MkdirAll(p string) error {
	for ; !m.dirs[p]; p = path.Dir(p) {
		m.dirs[p] = true
	}
	return nil
}

func (m *memory) Copy(from, to string) error {
	n := m.files[from]
	if n == nil {
		return missing("open", from)
	}
	m.put(to, &node{data: append([]byte{}, n.bytes()...), time: n.time})
	return nil
}

func (m *memory) Real(p string) string { return path.Clean(p) }

func (m *memory) Temp(prefix string) string {
	m.temps++
	p := "/temp/" + prefix + string(rune('a'+m.temps%26))
	_ = m.MkdirAll(p)
	return p
}

func (m *memory) DropTemp(p string) {
	for f := range m.files {
		if strings.HasPrefix(f, p+"/") {
			delete(m.files, f)
		}
	}
	delete(m.dirs, p)
}

// changes gives what the page must write to the student's folder, then forgets it. Moved files come first, then new files,
// then notes, then easel's own record, then what goes away: a page that stops halfway leaves a folder that the next run can finish.
func (m *memory) changes() any {
	rank := func(p string) int {
		switch {
		case m.files[p].moved():
			return -1 // before anything writes over the place it comes from
		case strings.HasSuffix(p, "/.easel/manifest.json"):
			return 3
		case strings.Contains(p, "/.easel/"):
			return 1
		case strings.Contains(p, "/Files/"):
			return 0
		}
		return 2
	}
	var ps []string
	for p, n := range m.files {
		if !n.old && !strings.HasPrefix(p, "/temp/") {
			ps = append(ps, p)
		}
	}
	sort.Slice(ps, func(i, j int) bool {
		if a, b := rank(ps[i]), rank(ps[j]); a != b {
			return a < b
		}
		return ps[i] < ps[j]
	})
	out := []any{}
	for _, p := range ps {
		n := m.files[p]
		c := map[string]any{"path": p}
		if n.moved() {
			c["from"] = n.from
		} else {
			a := js.Global().Get("Uint8Array").New(len(n.data))
			js.CopyBytesToJS(a, n.data)
			c["bytes"] = a
		}
		n.old, n.from = true, ""
		out = append(out, c)
	}
	var gone []string
	for p, was := range m.gone {
		if was && m.files[p] == nil {
			gone = append(gone, p)
		}
	}
	sort.Strings(gone)
	for _, p := range gone {
		out = append(out, map[string]any{"path": p, "gone": true})
	}
	m.gone = map[string]bool{}
	return out
}
