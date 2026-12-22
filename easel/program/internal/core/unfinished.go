package core

import (
	"path/filepath"
	"strings"
)

// ---- a run that stops halfway
//
// The manifest records what easel wrote, and a run writes it last. A run can stop before that: the terminal window
// closes, the computer turns off, or a file is open in another program. The next run would then take easel's own new
// text for the student's edits, and those notes would stop updating. So a run writes one line here just before it changes
// a file. The next run compares each line with the file on disk, and trusts only the lines that match.
// easel.py writes the same lines, so either program can finish what the other one started.

func unfinishedPath(target string) string { return filepath.Join(target, ".easel", "unfinished.jsonl") }

// noteDown adds one line to the record of this run.
func (u *Unit) noteDown(kv ...any) {
	line := toJSON(newMap(kv...), -1, false) + "\n"
	p := unfinishedPath(u.Target)
	if !u.noted {
		c := u.bundle.M("course")
		first := newMap("canvas", origin, "course_id", c.At("id"), "course_name", c.At("name"), "easel", Version)
		line = "\n" + toJSON(first, -1, false) + "\n" + line // an earlier run can have stopped in the middle of its last line
		mkdir(filepath.Dir(p))
	}
	must(disk.Append(p, []byte(line)))
	u.noted = true
}

// dropRecord ends the record of this run: the manifest holds it all now.
func (u *Unit) dropRecord() {
	_ = disk.Remove(unfinishedPath(u.Target))
	u.noted = false
}

// ownPart is the part of a note that easel writes: no properties, and nothing under My notes.
func ownPart(s string) string {
	_, body := splitFrontmatter(s)
	gen, _, _ := splitMyNotes(body)
	return gen
}

func textSHA(p string) string { return sha(readText(p)) }

// finishRenames finishes the renames that a run stopped in, or takes them back when it had not moved every note aside yet.
func finishRenames(at func(string) string, moves [][3]string, aside bool) {
	for _, m := range moves {
		to := at(m[0])
		if aside {
			to = at(m[2])
		}
		if exists(at(m[1])) && !exists(to) {
			rename(at(m[1]), to)
		}
	}
}

// pickUp takes over what a stopped run wrote: u.old becomes the record of the files as they are on disk.
func (u *Unit) pickUp() {
	p := unfinishedPath(u.Target)
	if u.Target == "" || !exists(p) {
		return
	}
	var lines []*Map
	for _, s := range strings.Split(readText(p), "\n") {
		if v, err := parseJSON(s); err == nil { // the line that the run stopped in does not read
			if m := asMap(v); m != nil {
				lines = append(lines, m)
			}
		}
	}
	at := func(s string) string { return filepath.Join(u.Target, filepath.FromSlash(s)) }
	old := u.old
	if u.oldFormat == 0 && len(lines) > 0 {
		old, u.oldFormat = lines[0].Copy(), 4 // the first run of this unit never finished
	}
	for _, x := range lines {
		half := []string{x.M("feedback").M("entry").S("pdf")}
		for _, k := range []string{"note", "files", "texts", "transcripts"} {
			half = append(half, x.M(k).S("path"))
		}
		for _, s := range half {
			if s != "" && exists(at(s)+".easel-tmp") {
				_ = disk.Remove(at(s) + ".easel-tmp") // the new text of a file, not put in place yet
			}
		}
	}

	type written struct {
		note *Map
		sha  string
		was  any
	}
	notes := old.Ms("notes")
	order, wrote := []string{}, map[string][]written{}
	var moves [][3]string
	aside := false
	for _, x := range append(lines, newMap()) {
		if moves != nil && !x.Has("aside") { // the line before was the last word on these renames
			finishRenames(at, moves, aside)
			if aside {
				to := map[string]string{}
				known := old.L("renamed")
				for _, m := range moves {
					if _, ok := to[m[0]]; !ok {
						known = append(known, m[0])
					}
					to[m[0]] = m[2]
				}
				// The links in notes that this run had not reached yet still hold the names from before.
				old.Set("renamed", known)
				name := func(s string) string {
					if t, ok := to[s]; ok {
						return t
					}
					return s
				}
				for _, n := range notes {
					if s, ok := n.Get("path").(string); ok {
						n.Set("path", name(s))
					}
				}
				now := map[string][]written{}
				var names []string
				for _, k := range order {
					t := name(k)
					if _, ok := now[t]; !ok {
						names = append(names, t)
					}
					for i := range wrote[k] {
						wrote[k][i].note = wrote[k][i].note.With("path", t)
					}
					now[t] = wrote[k]
				}
				order, wrote = names, now
			}
			moves, aside = nil, false
		}
		if x.Has("renames") {
			moves, aside = [][3]string{}, x.T("aside")
			for _, m := range x.L("renames") {
				if l := strs(asList(m)); len(l) == 3 {
					moves = append(moves, [3]string{l[0], l[1], l[2]})
				}
			}
		} else if n := x.M("note"); n != nil {
			k := n.S("path")
			if _, ok := wrote[k]; !ok {
				order = append(order, k)
			}
			wrote[k] = append(wrote[k], written{n, x.S("wrote"), x.Get("was")})
		}
	}

	records := newMap()
	for _, n := range notes {
		records.Set(str(n.Get("path")), n)
	}
	for _, path := range order {
		xs := wrote[path]
		if !exists(at(path)) {
			continue
		}
		own := ownPart(readText(at(path)))
		now, rec := sha(own), records.M(path)
		var hit *Map
		for i := len(xs) - 1; i >= 0 && hit == nil; i-- {
			if xs[i].sha == now {
				hit = xs[i].note
			}
		}
		if hit == nil && xs[0].was != now && rec.Get("sha") != now {
			// The student changed the note after the run stopped. Take the record that explains most of its sections.
			onDisk, most := sectionRecord(own), -1
			known := func(n *Map) {
				k := 0
				for _, s := range n.M("parts").Keys() {
					if onDisk.Has(s) && same(onDisk.Get(s), n.M("parts").Get(s)) {
						k++
					}
				}
				if k > most {
					hit, most = n, k
				}
			}
			for i := len(xs) - 1; i >= 0; i-- {
				known(xs[i].note)
			}
			if rec != nil {
				known(rec)
			}
		}
		if hit != nil {
			records.Set(path, hit)
		}
	}
	put := func(kind string, recs *Map) {
		l := []any{}
		for _, k := range recs.Keys() {
			l = append(l, recs.Get(k))
		}
		old.Set(kind, l)
	}
	put("notes", records)
	for _, x := range []struct {
		kind, key string
		sha       func(string) string
	}{{"files", "id", fileSHA}, {"texts", "key", textSHA}, {"transcripts", "key", textSHA}} {
		recs := newMap()
		for _, y := range old.Ms(x.kind) {
			recs.Set(str(y.Get(x.key)), y)
		}
		for _, l := range lines {
			if y := l.M(x.kind); y.T("path") && exists(at(y.S("path"))) && x.sha(at(y.S("path"))) == y.S("sha") {
				recs.Set(str(y.Get(x.key)), y)
			}
		}
		put(x.kind, recs)
	}
	for _, l := range lines {
		y := l.M("feedback")
		if e := y.M("entry"); e.T("pdf") && exists(at(e.S("pdf"))) && fileSHA(at(e.S("pdf"))) == e.S("pdf_sha") {
			old.Set("feedback", old.M("feedback").With(y.S("key"), e))
		}
	}
	u.old = old
}
