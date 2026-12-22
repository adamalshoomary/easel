package core

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

// ---- a path for each note: an existing note keeps its name

var numberedRe = rx(`^\d+\s+`)

func plainStem(p string) string { return numberedRe.ReplaceAllString(stem(p), "") }

var specialNames = map[string]string{"course_info": "courseinfo", "announcements": "announcements", "inbox": "inbox", "grades": "grades",
	"other_pages": "pagesnotinanymodule", "other_discussions": "discussionsnotinanymodule", "course_files": "coursefilesnotlinkedanywhere"}

// match finds a note on disk that no record names, by week number, title or the pages it links.
func (P *Planner) match(n *note) *diskNote {
	if n.kind == "assessment" {
		return nil
	}
	var ours []*diskNote
	for _, e := range P.onDisk { // a week note never takes a file whose name states a different week
		if e.ours && !e.used && !otherWeek(n, e.path) {
			ours = append(ours, e)
		}
	}
	folder := func(e *diskNote) string { return text(propertyValue(e.fm, "source_folder")) }
	switch n.kind {
	case "week":
		for _, e := range ours {
			w, _, ok := weekOf(stem(e.path))
			if !ok {
				w, _, ok = weekOf(folder(e))
			}
			if ok && e.dir == managed[2] && w == n.nums {
				return e
			}
		}
	case "special":
		for _, e := range ours {
			if e.dir == n.dir && norm(plainStem(e.path)) == specialNames[n.key] {
				return e
			}
		}
		return nil
	}
	if len(n.slugs) > 0 {
		var best *diskNote
		score := 0
		for _, e := range ours {
			s := 0
			for x := range n.slugs {
				if e.slugs[x] {
					s++
				}
			}
			if s > score {
				best, score = e, s
			}
		}
		if best != nil && score*2 >= min(len(n.slugs), max(1, len(best.slugs))) {
			return best
		}
	}
	for _, e := range ours {
		f := norm(folder(e))
		if norm(plainStem(e.path)) == norm(n.source) || f == norm(n.source) || f == norm(n.title) {
			return e
		}
	}
	and := func(s string) string { return norm(strings.ReplaceAll(s, "&", "and")) }
	for _, e := range ours {
		if e.dir == n.dir && similar(and(plainStem(e.path)), and(n.source)) >= 0.85 {
			return e
		}
	}
	return nil
}

func (P *Planner) assignPaths() {
	P.existingNotes()
	old := map[any]string{}
	for _, r := range P.u.old.Ms("notes") {
		for _, m := range r.L("module_ids") {
			old[id(m)] = r.S("path")
		}
		if r.T("key") {
			old[r.S("key")] = r.S("path")
		}
	}
	// recorded is the file that the record names for the note's module id or key.
	recorded := func(n *note) *diskNote {
		ids := n.moduleIDs
		if len(ids) == 0 {
			ids = []any{n.key}
		}
		for _, m := range ids {
			if p := old[id(m)]; p != "" {
				for _, e := range P.onDisk {
					if e.ours && !e.used && rel(P.T, e.path) == p {
						return e
					}
				}
			}
		}
		return nil
	}
	take := func(n *note, e *diskNote) {
		if e != nil {
			e.used = true
			n.from = e.path
		}
	}
	rank := map[string]int{"week": 0, "special": 1, "module": 2, "assessment": 3}
	order := append([]*note(nil), P.notes...)
	sort.SliceStable(order, func(i, j int) bool { return rank[order[i].kind] < rank[order[j].kind] })
	// Every note takes its recorded file first. The matches below get only the files left.
	for _, n := range order {
		take(n, recorded(n))
	}
	taken, users := map[string]bool{}, map[string]bool{}
	for _, e := range P.onDisk {
		if !e.ours {
			users[lower(e.path)] = true
		}
	}
	for _, n := range order {
		if n.from == "" {
			take(n, P.match(n))
		}
		n.existing = n.from != ""
		p, name := n.from, shortName(or(n.fileName, cleanName(n.title)))
		canon := filepath.Join(P.T, n.dir, name+".md")
		heal := p != "" && otherWeek(n, p) // a week note in a file named for a different week moves to its own name
		if p == "" || heal {
			for k := 2; taken[lower(canon)] || users[lower(canon)] || exists(canon) && (heal || P.byPath[canon] != nil && P.byPath[canon].used); k++ {
				extra := fmt.Sprintf(" (%d)", k)
				if n.kind == "assessment" && k == 2 {
					extra = " (" + str(n.asg) + ")"
				}
				canon = filepath.Join(P.T, n.dir, name+extra+".md")
			}
			if e := P.byPath[canon]; !heal && e != nil && e.ours && exists(canon) {
				take(n, e)
				n.existing = true
			}
		}
		if p != "" && (P.u.tidy || heal) && p != canon {
			n.renameFrom, p = p, canon
		}
		n.path = or(p, canon)
		taken[lower(n.path)] = true
	}
	P.ownWeekNames(taken, users)

	// A note that today's plan leaves out because its Canvas read failed with nothing earlier to keep stays as it is.
	frozen, keyOf := P.u.frozen, map[string]string{}
	for _, r := range P.u.old.Ms("notes") {
		keyOf[r.S("path")] = r.S("key")
	}
	for _, e := range P.onDisk {
		switch {
		case !e.ours:
			P.others = append(P.others, e.path)
		case e.used:
		case frozen[keyOf[rel(P.T, e.path)]] || e.dir == managed[2] && (frozen["week"] || frozen["module"]) || e.dir == managed[1] && frozen["assessment"]:
			P.held = append(P.held, e.path)
		default:
			P.stale = append(P.stale, e)
		}
	}
}

// ownWeekNames gives a week note named `<its own name> (n)` its own name, when no file keeps that name after this run's renames.
func (P *Planner) ownWeekNames(taken, users map[string]bool) {
	for changed := true; changed; {
		changed = false
		for _, n := range P.notes {
			if n.kind != "week" {
				continue
			}
			name := shortName(cleanName(n.title))
			canon := filepath.Join(filepath.Dir(n.path), name+".md")
			if !regexp.MustCompile(`^` + regexp.QuoteMeta(name) + ` \(\p{Nd}+\)\z`).MatchString(stem(n.path)) {
				continue
			}
			key, leaving := lower(canon), false
			for _, x := range P.notes {
				leaving = leaving || x.renameFrom != "" && lower(x.renameFrom) == key
			}
			if taken[key] || users[key] || exists(canon) && !leaving {
				continue
			}
			if n.renameFrom == "" && n.existing && exists(n.path) {
				n.renameFrom = n.path
			}
			delete(taken, lower(n.path))
			taken[key] = true
			n.path = canon
			changed = true
		}
	}
}

// similar is the share of two texts that matching pieces cover, from 0 to 1 (Ratcliff and Obershelp).
func similar(a, b string) float64 {
	x, y := []rune(a), []rune(b)
	if len(x)+len(y) == 0 {
		return 1
	}
	at := map[rune][]int{}
	for j, r := range y {
		at[r] = append(at[r], j)
	}
	if n := len(y); n >= 200 { // a letter that fills over 1% of a long text says little
		for r, l := range at {
			if len(l) > n/100+1 {
				delete(at, r)
			}
		}
	}
	var matches func(alo, ahi, blo, bhi int) int
	matches = func(alo, ahi, blo, bhi int) int {
		bi, bj, size := alo, blo, 0
		run := map[int]int{}
		for i := alo; i < ahi; i++ {
			next := map[int]int{}
			for _, j := range at[x[i]] {
				if j < blo {
					continue
				}
				if j >= bhi {
					break
				}
				k := run[j-1] + 1
				next[j] = k
				if k > size {
					bi, bj, size = i-k+1, j-k+1, k
				}
			}
			run = next
		}
		for bi > alo && bj > blo && x[bi-1] == y[bj-1] {
			bi, bj, size = bi-1, bj-1, size+1
		}
		for bi+size < ahi && bj+size < bhi && x[bi+size] == y[bj+size] {
			size++
		}
		if size == 0 {
			return 0
		}
		return size + matches(alo, bi, blo, bj) + matches(bi+size, ahi, bj+size, bhi)
	}
	return 2 * float64(matches(0, len(x), 0, len(y))) / float64(len(x)+len(y))
}

// ---- a plan for each file

// filePlan says what happens to one Canvas file.
type filePlan struct {
	fid      string
	action   string // reuse, download, locked, dead, image or media
	status   any
	size     any
	path     string
	fallback string // the last good copy
	rec      *Map   // the file's entry in the last record
	webPage  string // a Canvas web page that an earlier version saved in place of the file
	beside   bool   // the student edited the old copy, so the new one goes beside it
	replace  bool
	moveFrom string
	sha      string
}

type filePlans struct {
	order []*filePlan
	byID  map[string]*filePlan
}

func (f *filePlans) add(fid string, p *filePlan) {
	if f.byID == nil {
		f.byID = map[string]*filePlan{}
	}
	p.fid = fid
	f.byID[fid] = p
	f.order = append(f.order, p)
}

var filePlaceRe = rx(`\(FILE:(\d+)\)`)

func (P *Planner) folderOf(n *note) string {
	if n.kind == "week" {
		return n.key
	}
	return stem(n.path)
}

// isFrozen is true for a note that stays as it is, because its Canvas read failed and nothing earlier exists.
func (P *Planner) isFrozen(n *note) bool { return n.keep || P.u.frozen[n.kind] || P.u.frozen[n.key] }

func (P *Planner) planFiles() {
	files := P.b.M("files")
	root := filepath.Join(P.T, "Files")
	var order []string
	for _, n := range P.notes {
		for _, m := range filePlaceRe.FindAllStringSubmatch(n.text(), -1) {
			if P.fileNote[m[1]] == nil {
				P.fileNote[m[1]] = n
				order = append(order, m[1])
			}
		}
	}
	// A file found by name and size alone is not proof of content. That lookup serves only folders of easel's
	// predecessor and --tidy, where files may have moved. Any other folder knows its files from the record.
	type nameSize struct {
		name string
		size int64
	}
	found := map[nameSize]string{}
	if P.u.oldFormat == 3 || P.u.tidy {
		for _, f := range filesBelow(root) {
			k := nameSize{base(f), fileSize(f)}
			if _, ok := found[k]; !ok && k.name != ".DS_Store" {
				found[k] = f
			}
		}
	}
	oldPath, oldRec := map[string]string{}, map[string]*Map{}
	for _, r := range P.u.old.Ms("files") {
		p := r.S("path")
		if p == "" && r.T("name") {
			dir := r.S("folder")
			if !strings.HasPrefix(dir, "Files") {
				dir = "Files/" + dir
			}
			p = dir + "/" + r.S("name")
		}
		if p != "" {
			fid := str(r.At("id"))
			oldPath[fid], oldRec[fid] = filepath.Join(P.T, filepath.FromSlash(p)), r
		}
	}
	claimed := map[string]bool{}
	for _, fid := range order {
		meta, n := files.M(fid), P.fileNote[fid]
		role := meta.S("role")
		own := role == "submission" || role == "feedback"
		folder := filepath.Join(root, P.folderOf(n))
		switch role {
		case "submission":
			folder = filepath.Join(folder, "Your submission")
		case "feedback":
			folder = filepath.Join(folder, "Feedback")
		case "inbox":
			folder = filepath.Join(root, "Inbox")
		}
		if meta.T("status") || !meta.T("display_name") {
			P.files.add(fid, &filePlan{action: "dead", status: meta.Get("status")})
			continue
		}
		kind, size := meta.S("content_type"), meta.Get("size")
		if strings.HasPrefix(kind, "image/") && !own {
			P.files.add(fid, &filePlan{action: "image"})
			continue
		}
		if !P.u.media && !own && (strings.HasPrefix(kind, "video/") || strings.HasPrefix(kind, "audio/") || num(size) > maxBytes) {
			P.files.add(fid, &filePlan{action: "media", size: size})
			continue
		}
		sized := func(p string) bool { return exists(p) && isNum(size) && float64(fileSize(p)) == num(size) }
		name := cleanFileName(meta.S("display_name"))
		canon := filepath.Join(folder, name)
		op, rec := oldPath[fid], oldRec[fid]
		if op != "" && !exists(op) {
			op = ""
		}
		// Before 5.0.0 easel saved Canvas's web page in place of a locked file. Such a copy is removed, unless the
		// student changed it since easel wrote it. A note left as it was keeps its link.
		bad := ""
		if op != "" && !P.isFrozen(n) && isWebPage(op, meta) && (!rec.T("sha") || fileSHA(op) == rec.S("sha")) {
			bad, op, rec = op, "", nil
		}
		if meta.T("locked") {
			// Canvas gives no download link for a locked file. A copy saved before the lock stays linked.
			have := op
			if have == "" && canon != bad && sized(canon) {
				have = canon
			}
			P.files.add(fid, &filePlan{action: "locked", fallback: have, rec: rec, webPage: bad})
			continue
		}
		if op != "" {
			// Canvas's revision is its time and size. The student's edits show as a hash that differs from the one recorded
			// at download. Before 4.5.0 no hash was recorded: then a size that differs from the record is the only sign.
			// Canvas cannot replace a file attached to a submission, a comment or an Inbox message. A new attempt or reply
			// brings a new file id. The document viewer moves updated_at whenever anyone opens such a file, so for these
			// files only the size counts.
			fixed := own || role == "inbox"
			if same(rec.Get("size"), size) && (fixed || same(rec.Get("updated_at"), meta.Get("updated_at"))) {
				p := &filePlan{action: "reuse", path: op}
				if P.u.tidy {
					p = P.tidyFile(op, canon, size)
				}
				p.rec = rec
				P.files.add(fid, p)
				continue
			}
			edited := false
			if rec.T("sha") {
				edited = fileSHA(op) != rec.S("sha")
			} else {
				edited = !isNum(rec.Get("size")) || float64(fileSize(op)) != num(rec.Get("size"))
			}
			p := &filePlan{action: "download", path: op, replace: !edited, beside: edited, fallback: op, rec: rec}
			if edited {
				s, ext := splitExt(base(op))
				p.path = filepath.Join(filepath.Dir(op), s+" (Canvas "+today()+")"+ext)
				if exists(p.path) {
					p.path = filepath.Join(filepath.Dir(op), s+" (Canvas "+today()+")-"+fid+ext)
				}
			}
			P.files.add(fid, p)
			continue
		}
		if sized(canon) {
			P.files.add(fid, &filePlan{action: "reuse", path: canon})
			continue
		}
		if isNum(size) {
			hit := found[nameSize{name, int64(num(size))}]
			if hit == "" {
				hit = found[nameSize{meta.S("display_name"), int64(num(size))}]
			}
			if hit != "" {
				p := &filePlan{action: "reuse", path: hit}
				if P.u.tidy {
					p = P.tidyFile(hit, canon, size)
				}
				P.files.add(fid, p)
				continue
			}
		}
		dest := canon
		if exists(dest) && dest != bad || claimed[lower(dest)] {
			s, ext := splitExt(name)
			dest = filepath.Join(folder, s+"-"+fid+ext)
		}
		claimed[lower(dest)] = true
		P.files.add(fid, &filePlan{action: "download", path: dest, webPage: bad})
	}
}

func (P *Planner) tidyFile(cur, canon string, size any) *filePlan {
	files := disk.Real(filepath.Join(P.T, "Files"))
	stay := &filePlan{action: "reuse", path: cur}
	if cur == canon || !strings.HasPrefix(disk.Real(cur), files+string(filepath.Separator)) {
		return stay
	}
	if exists(canon) {
		if float64(fileSize(canon)) == num(size) && sameBytes(cur, canon) {
			return &filePlan{action: "reuse", path: canon}
		}
		return stay
	}
	return &filePlan{action: "reuse", path: canon, moveFrom: cur}
}

// need gives the ids of the files to download.
func (P *Planner) need() []string {
	out := []string{}
	for _, p := range P.files.order {
		if p.action == "download" {
			out = append(out, p.fid)
		}
	}
	return out
}

// isWebPage is true when the bytes at path are a web page and Canvas says the file has a different size and holds no
// text. Canvas sends a web page, such as the Dashboard or a sign-in page, when it does not send the file.
func isWebPage(path string, meta *Map) bool {
	kind, name := lower(meta.S("content_type")), lower(meta.S("display_name"))
	if strings.Contains(kind, "html") || strings.HasPrefix(kind, "text/") || strings.HasSuffix(name, ".htm") || strings.HasSuffix(name, ".html") {
		return false
	}
	if size := meta.Get("size"); isNum(size) && float64(fileSize(path)) == num(size) {
		return false
	}
	f, err := disk.Open(path)
	if err != nil {
		return false
	}
	defer f.Close()
	b := make([]byte, 1024)
	n := 0
	for n < len(b) {
		k, err := f.Read(b[n:])
		n += k
		if err != nil {
			break
		}
	}
	return webPageStart(b[:n])
}

func webPageStart(b []byte) bool {
	s := strings.ToLower(strings.TrimLeft(string(b), "\ufeff \t\r\n"))
	return strings.HasPrefix(s, "<!doctype html") || strings.HasPrefix(s, "<html")
}

// lockText says why Canvas holds a file back: "locked on Canvas until Fri 23 Oct 2026, 17:00".
func lockText(meta *Map) string {
	if t, ok := parseTime(meta.Get("unlock_at")); ok && t.After(Now) {
		return "locked on Canvas until " + fmtDay(meta.Get("unlock_at"))
	}
	why := strings.TrimRight(strip(oneSpace(noTags(meta.S("lock_explanation")))), ".")
	return "locked on Canvas" + when(why != "", ": "+why)
}

// localCopy is the file that a note links: this run's copy, or the last good copy when the new one did not arrive or
// Canvas locked the file. It is "" when the note links Canvas.
func (P *Planner) localCopy(p *filePlan) string {
	if p == nil {
		return ""
	}
	if p.action == "reuse" || p.action == "download" && P.u.got(p.fid) {
		return p.path
	}
	if p.fallback != "" && exists(p.fallback) {
		return p.fallback
	}
	return ""
}

func sameFile(a, b string) bool {
	x, y := stat(a), stat(b)
	if x == nil || y == nil {
		return false
	}
	if _, ok := disk.(realDisk); ok {
		return os.SameFile(x, y)
	}
	return a == b
}
