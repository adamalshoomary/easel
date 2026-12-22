package core

import (
	"archive/zip"
	"bytes"
	"io"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// ---- links

// services are the hosts that Canvas embeds or links to. The key is part of the host name. An unknown host shows as itself.
var services = [][2]string{{"echo360", "Echo360"}, {"h5p", "H5P"}, {"padlet", "Padlet"}, {"miro", "Miro"}, {"youtube", "YouTube"}, {"youtu.be", "YouTube"},
	{"vimeo", "Vimeo"}, {"zoom", "Zoom"}, {"instructuremedia", "Canvas Studio"}, {"panopto", "Panopto"}, {"kaltura", "Kaltura"},
	{"turnitin", "Turnitin"}, {"gradescope", "Gradescope"}, {"feedbackfruits", "FeedbackFruits"}, {"cogniti", "Cogniti"}, {"mediahub", "MediaHub"}, {"clickview", "ClickView"},
	{"m365.cloud.microsoft", "Microsoft 365"}, {"forms.cloud.microsoft", "Microsoft Forms"}, {"forms.office.com", "Microsoft Forms"},
	{"teams.microsoft.com", "Microsoft Teams"}, {"sharepoint.com", "SharePoint"}, {"onedrive", "OneDrive"}, {"docs.google.com", "Google Docs"},
	{"drive.google.com", "Google Drive"}, {"github.com", "GitHub"}, {"linkedin.com", "LinkedIn"}, {"wikipedia.org", "Wikipedia"}}

// serviceName is the service behind a link: a name from the table above, or the host itself. A Canvas tool link names
// its tool through the launch host that the browser script read (tools).
func serviceName(url string, tools *Map) string {
	a, ok := parseURL(url)
	if !ok {
		return "unknown"
	}
	if strings.Contains(a.path, "external_tools") {
		if inner := a.queryValue("url"); inner != "" {
			return serviceName(inner, nil)
		}
		if h := tools.M(url).S("host"); h != "" {
			return serviceName("https://"+h, nil)
		}
		return "Canvas tool"
	}
	host := a.hostname()
	if host == "" {
		return "unknown"
	}
	for _, s := range services {
		if strings.Contains(host, s[0]) {
			return s[1]
		}
	}
	return strings.TrimPrefix(host, "www.")
}

var knownServices = func() map[string]bool {
	m := map[string]bool{}
	for _, s := range services {
		m[s[1]] = true
	}
	return m
}()

var (
	genericRe  = rx(`(?i)^(Embedded (iframe|video|audio|embed)|Video on Canvas|Open on Canvas)\z`)
	webLinkRe  = rx(`\[([^\]\n]*)\]\((https?://[^)\s]+)\)`)
	fileLinkRe = rx(`\[((?:[^\]\\]|\\.)*)\]\(FILE:(\d+)\)`)
	noteLinkRe = rx(`\[([^\]]*)\]\(NOTE:([^)]+)\)`)
	pathLinkRe = rx(`\[([^\]]*)\]\(PATH:([^)]+)\)`)
)

// nameLinks puts the service name into links that leave Canvas or open a Canvas tool: [Lecture 3 (Echo360)](...).
func nameLinks(s string, tools *Map) string {
	return sub(webLinkRe, s, func(g []string) string {
		label, url := g[1], g[2]
		low, known := lower(url), strings.Contains(url, "external_tools")
		for _, s := range services {
			known = known || strings.Contains(low, s[0])
		}
		if !known {
			return g[0]
		}
		name := serviceName(url, tools)
		if !knownServices[name] || strings.Contains(lower(label), lower(name)) {
			return g[0]
		}
		if genericRe.MatchString(strip(label)) {
			return "[" + name + "](" + url + ")"
		}
		return "[" + label + " (" + name + ")](" + url + ")"
	})
}

// resolve turns the placeholders of a note into links from the folder dir.
func (P *Planner) resolve(s, dir string) string {
	files := P.b.M("files")
	s = nameLinks(s, P.tools)
	s = sub(fileLinkRe, s, func(g []string) string {
		fid := g[2]
		meta, p := files.M(fid), P.files.byID[fid]
		label := strings.ReplaceAll(brackets.Replace(or(g[1], or(meta.S("display_name"), "file "+fid))), "\n", " ")
		if path := P.localCopy(p); path != "" {
			extra := ""
			if x := P.texts.byKey[fid]; x != nil && !x.missing {
				what := "text"
				if x.kind == "slides" {
					what = "slide text"
				}
				extra = " · [" + what + "](" + linkPath(dir, x.path) + ")"
			}
			return "[" + label + "](" + linkPath(dir, path) + ")" + extra
		}
		return "[" + label + "](" + P.course("/files/"+fid) + ")" + when(p != nil && p.action == "locked", " ("+lockText(meta)+")")
	})
	s = sub(noteLinkRe, s, func(g []string) string {
		for _, n := range P.notes {
			if n.key == g[2] {
				return "[" + g[1] + "](" + linkPath(dir, n.path) + ")"
			}
		}
		return g[1]
	})
	s = sub(pathLinkRe, s, func(g []string) string {
		return "[" + g[1] + "](" + linkPath(dir, filepath.Join(P.T, filepath.FromSlash(unquote(g[2])))) + ")"
	})
	s = sub(transcriptRe, s, func(g []string) string {
		p := P.transcripts.byKey[g[2]+":"+g[3]]
		if p == nil || p.missing {
			return ""
		}
		return g[1] + "Transcript: [" + brackets.Replace(p.title) + "](" + linkPath(dir, p.path) + ") · " + comma(p.words) + " words · " + p.duration
	})
	return fewLines(s)
}

// ---- notes

func (n *note) render() string {
	if n.body != "" {
		return n.body
	}
	// Obsidian and most apps show the file's name as the title. The note repeats the name only when Canvas has a longer one.
	var parts []string
	if norm(plainName(n.title)) != norm(plainName(stem(n.path))) {
		parts = append(parts, "**"+n.title+"**")
	}
	for _, s := range n.secs {
		parts = append(parts, s.text)
	}
	return rstrip(or(join(parts...), "*Nothing published on Canvas yet.*")) + "\n"
}

// record is what the last run wrote down about a note.
type record struct {
	sha       any  // the hash of easel's part of the note
	legacySHA any  // the hash of the whole file, from easel's predecessor
	edited    bool // the student had edited it
	noneOK    bool // no record is no sign of an edit
	parts     *Map // the hash of each section
}

func recordOf(r *Map) record {
	return record{sha: r.Get("sha"), edited: r.T("edited"), parts: r.M("parts")}
}

// writeNote writes one note. It keeps the student's properties and the text under My notes. With a record of the
// sections, a section that the student changed stays theirs, and easel writes the Canvas text into the others. Without
// one, a note that the student edited stays whole on every later run, until they ask for --reset-edited.
// It returns new, written, unchanged or edited. n.edited says whether the note holds the student's edits.
func (P *Planner) writeNote(n *note, was record) string {
	u, res, name := P.u, P.u.result, base(n.path)
	gen := P.resolve(n.render(), filepath.Dir(n.path))
	n.genSHA, n.parts, n.edited = sha(gen), sectionRecord(gen), false
	here := exists(n.path)
	var cur, mine string
	var front []string
	var user []property
	if here {
		cur = readText(n.path)
		var body string
		front, body = splitFrontmatter(cur)
		curGen, curMine, hasMine := splitMyNotes(body)
		mine = curMine
		merged, edited := "", false
		var clash []string
		bySection := was.parts.Len() > 0
		switch {
		case bySection:
			var kept []string
			merged, kept, clash = mergeSections(curGen, was.parts, gen)
			edited = len(kept) > 0
		case was.edited:
			edited = true
		case was.sha != nil:
			edited = was.sha != sha(curGen)
		case was.legacySHA != nil: // no My notes section, and a hash over the whole file
			age := stat(n.path).ModTime().Sub(u.oldChanged).Abs()
			edited = was.legacySHA != rawSHA(cur) && was.legacySHA != rawSHA(unixLines(cur)) && age >= 2*time.Minute &&
				!(hasMine && was.legacySHA == sha(curGen))
		case !was.noneOK: // no record of what easel wrote here: keep the file unless it already matches the Canvas version
			edited = sha(curGen) != sha(gen)
		}
		if edited && !bySection && editNorm(curGen) == editNorm(gen) {
			edited = false // only link paths or easel's relative dates differ: the note matches Canvas
		}
		if edited && !bySection && was.sha != nil {
			// No section record, from 5.0.0 or older. With easel's own links back in place, the text is what easel wrote.
			if was.sha == sha(easelLinks(curGen, u, rel(u.Target, or(n.from, n.path)))) {
				edited = false
				res.freed = append(res.freed, name)
			}
		}
		if edited && u.resetEdited {
			keep := filepath.Join(u.Target, ".easel", "backups", "edited-"+today(), filepath.FromSlash(rel(u.Target, n.path)))
			mkdir(filepath.Dir(keep))
			must(disk.Copy(n.path, keep))
			edited = false
			res.reset = append(res.reset, name)
		}
		if edited && !bySection {
			// No section record, as in a note edited before 5.1.0: the note stays whole. The report names the sections that differ.
			n.genSHA, n.parts, n.edited = was.sha, nil, true
			if was.sha == nil {
				n.genSHA = was.legacySHA
			}
			res.whole.set(name, sectionNames(sectionsDiffer(curGen, gen)))
			return "edited"
		}
		if edited {
			n.edited = true
			gen = merged
			if len(clash) > 0 {
				heads := res.clash.lists[name]
				for _, h := range sectionNames(clash) {
					if !has(res.clash.lists[name], h) {
						heads = append(heads, h)
					}
				}
				res.clash.set(name, heads)
			}
		}
		user = own(properties(front))
	}
	tail := "\n" + myNotes + "\n\n" + myNotesHint + "\n" + when(strip(mine) != "", "\n"+mine+"\n")
	if here {
		if v := propertyValue(front, "updated"); normalize(renderFrontmatter(n.fm, user, or(text(v), today()))+gen+tail) == normalize(cur) {
			return "unchanged"
		}
	}
	s := renderFrontmatter(n.fm, user, today()) + gen + tail
	var before any
	if here {
		before = sha(ownPart(cur))
	}
	u.noteDown("note", P.noteRecord(n), "wrote", sha(ownPart(s)), "was", before)
	writeText(n.path, s)
	if !here {
		return "new"
	}
	// The student's text under My notes and their own properties must read back unchanged.
	front, body := splitFrontmatter(readText(n.path))
	_, now, _ := splitMyNotes(body)
	if normalize(now) != normalize(mine) || !sameLines(own(properties(front)), user) {
		res.personal = append(res.personal, name)
	}
	return "written"
}

func sameLines(a, b []property) bool {
	flat := func(ps []property) string {
		s := ""
		for _, p := range ps {
			s += strings.Join(p.lines, "\n") + "\x00"
		}
		return s
	}
	return flat(a) == flat(b)
}

// ---- the index

// indexIsOurs is true for an index that easel wrote.
func indexIsOurs(p string) bool {
	b, err := readBytes(p)
	if err != nil {
		return false
	}
	fm, _ := splitFrontmatter(decode(b))
	return propertyValue(fm, "easel") == "unit" || propertyValue(fm, "scraped") != nil && propertyValue(fm, "title") != nil
}

func indexRecord(u *Unit) *Map {
	for _, r := range u.old.Ms("notes") {
		if r.S("key") == "index" {
			return r
		}
	}
	return nil
}

// indexPath is where this unit's index lives. easel never touches a student's own INDEX.md: its index goes to `easel INDEX.md`.
func indexPath(u *Unit) string {
	for _, r := range u.old.Ms("notes") {
		if r.S("key") == "index" && r.T("path") {
			return filepath.Join(u.Target, filepath.FromSlash(r.S("path")))
		}
	}
	p := filepath.Join(u.Target, "INDEX.md")
	if exists(p) && !indexIsOurs(p) {
		return filepath.Join(u.Target, "easel INDEX.md")
	}
	return p
}

// weekStatus says how far the content on Canvas goes.
func (P *Planner) weekStatus() string {
	var open, empty, closed []string
	for _, n := range P.notes {
		if n.kind != "week" {
			continue
		}
		shut := 0
		for _, s := range n.secs {
			// A locked item with nothing under its lock line. One with kept text has content.
			t := rstrip(s.text)
			if s.kind == "sec" && strings.HasPrefix(t[strings.LastIndexByte(t, '\n')+1:], "*Locked on Canvas") {
				shut++
			}
		}
		switch {
		case n.count == 0:
			empty = append(empty, n.key)
		case shut >= n.count:
			closed = append(closed, n.key)
		default:
			open = append(open, n.key)
		}
	}
	s := "Canvas has no week content yet."
	if len(open) > 0 {
		s = "Canvas has content up to **" + open[len(open)-1] + "**."
	}
	return s + when(len(empty) > 0, " Empty so far: "+strings.Join(empty, ", ")+".") + when(len(closed) > 0, " Locked: "+strings.Join(closed, ", ")+".")
}

// ownUpdateRe is the one line under Last update, as easel writes it.
var ownUpdateRe = rx(`^## Last update\n\n- \d{4}-\d\d-\d\d: (?:INCOMPLETE, |no changes on Canvas|marks released: |changed: |updated: |first run: |` +
	`annotated feedback saved |\d+ (?:new announcement|other module|transcript|deck))[^\n]*\n*\z`)

func newerThan510(version string) bool {
	version, _, _ = strings.Cut(version, "(")
	for i, m := range digitsRe.FindAllString(version, 3) {
		if n := num(m); n != [3]float64{5, 1, 0}[i] {
			return n > [3]float64{5, 1, 0}[i]
		}
	}
	return false
}

var averageRe = rx(`; average on marked work [^;]*\z`) // the index shows the average above

func (P *Planner) writeIndex(update string) *note {
	u, res := P.u, P.u.result
	c := P.b.M("course")
	var next *Map
	for _, a := range P.b.Ms("assignments") {
		code, _ := P.status(a)
		due, ok := parseTime(a.Get("due_at"))
		if a.Get("published") != false && code == "todo" && ok && !due.Before(Now) && (next == nil || a.S("due_at") < next.S("due_at")) {
			next = a
		}
	}
	var facts []string
	if next != nil {
		facts = append(facts, "Next due: "+P.assessmentLink(next)+", "+dayText(next.Get("due_at")))
	}
	facts = append(facts, P.weekStatus(), "[Grades](NOTE:grades) · [Canvas]("+origin+"/courses/"+str(c.At("id"))+")"+when(c.T("term"), " · "+c.S("term")))
	lines := []string{"# " + u.Code + " " + plainName(str(c.At("name"))) + "\n\n" + P.averageBox(facts)}
	if t := P.assessmentTable(); t != "" {
		lines = append(lines, "## Assessments\n\n"+t)
	}
	for _, x := range [][2]string{{managed[2], "Weeks"}, {managed[0], "Course info"}, {managed[1], "About the assessments"}} {
		var ns []*note
		for _, n := range P.notes {
			if n.kind != "assessment" && base(filepath.Dir(n.path)) == x[0] {
				ns = append(ns, n)
			}
		}
		if len(ns) == 0 {
			continue
		}
		sort.SliceStable(ns, func(i, j int) bool { return base(ns[i].path) < base(ns[j].path) })
		s := "## " + x[1] + "\n"
		for _, n := range ns {
			s += "\n- [" + label(stem(n.path)) + "](NOTE:" + n.key + ")"
		}
		lines = append(lines, s)
	}
	lines = append(lines, "## Last update\n\n- "+averageRe.ReplaceAllString(update, ""))
	n := &note{key: "index", kind: "index", title: str(c.At("name")), path: indexPath(u),
		fm:   newMap("easel", "unit"),
		body: P.resolve(strings.Join(lines, "\n\n")+"\n", u.Target)}
	prev := indexRecord(u)
	was := recordOf(prev)
	if u.index != nil { // the feedback step writes the index again: compare with this run's own text
		was = record{sha: u.index.genSHA, edited: u.index.edited, parts: u.index.parts}
	} else if prev != nil {
		was = repairIndexRecord(u, n.path, was)
	}
	was.noneOK = prev == nil && u.index == nil
	u.index = n
	if u.frozen["index"] && exists(n.path) {
		n.genSHA, n.edited, n.parts = was.sha, was.edited, was.parts
		res.frozen = append(res.frozen, base(n.path))
		return n
	}
	P.writeNote(n, was) // the index changes on most runs (its Last update line), so it stays out of the list of written notes
	if n.edited && !has(res.edited, base(n.path)) {
		res.edited = append(res.edited, base(n.path))
	}
	if base(n.path) != "INDEX.md" && exists(filepath.Join(u.Target, "INDEX.md")) {
		res.ownIndex = true
	}
	return n
}

// ---- transcripts and texts

// writeGenerated writes one file per plan. A file that the student changed stays as they left it.
func (P *Planner) writeGenerated(plans textPlans, what string) *generated {
	g := &generated{}
	old := map[string]*Map{}
	for _, r := range P.u.old.Ms(what) {
		old[r.S("key")] = r
	}
	for _, p := range plans.order {
		if p.missing {
			g.missing = append(g.missing, p.title)
			continue
		}
		was, name := old[p.key].S("sha"), base(p.path)
		here := exists(p.path)
		if here {
			cur := readText(p.path)
			now := sha(cur)
			if was != "" && now != was {
				g.edited = append(g.edited, name)
				p.sha = was
				continue
			}
			fm, _ := splitFrontmatter(cur)
			if normalize(renderFrontmatter(p.fm, nil, or(text(propertyValue(fm, "updated")), today()))+p.text) == normalize(cur) {
				g.unchanged++
				p.sha = now
				continue
			}
			if was == "" { // no record of writing this file: it is not easel's to replace
				g.edited = append(g.edited, name)
				continue
			}
		}
		s := renderFrontmatter(p.fm, nil, today()) + p.text
		p.sha = sha(s)
		P.u.noteDown(what, newMap("key", p.key, "path", rel(P.T, p.path), "sha", p.sha, "words", p.words))
		writeText(p.path, s)
		if here {
			g.written = append(g.written, name)
		} else {
			g.fresh = append(g.fresh, name)
		}
	}
	return g
}

// ---- backups and renames

// backupNotes zips the files under .easel/backups and reads the zip back. It returns "" when the zip does not hold every
// file byte for byte. easel deletes nothing unless this returns a path.
func backupNotes(T string, paths []string, name string) string {
	type entry struct {
		name string
		data []byte
	}
	var files []entry
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	for _, p := range paths {
		if !isFile(p) {
			continue
		}
		data, err := readBytes(p)
		must(err)
		files = append(files, entry{rel(T, p), data})
		h := &zip.FileHeader{Name: rel(T, p), Method: zip.Deflate, Modified: stat(p).ModTime()}
		h.SetMode(stat(p).Mode())
		w, err := z.CreateHeader(h)
		must(err)
		_, err = w.Write(data)
		must(err)
	}
	if len(files) == 0 {
		return ""
	}
	must(z.Close())
	first := filepath.Join(T, ".easel", "backups", name+"-"+clock().Format("20060102-150405"))
	dest := first + ".zip"
	for k := 2; exists(dest); k++ {
		dest = first + "-" + str(k) + ".zip"
	}
	writeBytes(dest, b.Bytes())
	back, err := readBytes(dest)
	if err != nil {
		return ""
	}
	r, err := zip.NewReader(bytes.NewReader(back), int64(len(back)))
	if err != nil || len(r.File) != len(files) {
		return ""
	}
	for i, f := range r.File {
		in, err := f.Open()
		if err != nil {
			return ""
		}
		got, err := io.ReadAll(in)
		in.Close()
		if err != nil || f.Name != files[i].name || !bytes.Equal(got, files[i].data) {
			return ""
		}
	}
	return dest
}

// backupOld zips the notes and the record of easel's predecessor before easel writes anything. Files/ stays in place.
func backupOld(T string) string {
	var paths []string
	for _, d := range managed[:3] {
		paths = append(paths, filesBelow(filepath.Join(T, d))...)
	}
	paths = append(paths, filepath.Join(T, "INDEX.md"), filepath.Join(T, ".canvas-manifest.json"))
	return backupNotes(T, paths, "v3-notes")
}

// pristine is true when a note on disk is exactly what easel wrote: no text under My notes, no properties of the
// student's own, and a text that matches the recorded hash. The time of last change proves nothing.
func pristine(e *diskNote, prev *Map, format int) bool {
	was := prev.S("sha")
	if was == "" || prev.T("edited") {
		return false
	}
	fm, body := splitFrontmatter(e.text)
	gen, mine, _ := splitMyNotes(body)
	if strip(mine) != "" || len(own(properties(fm))) > 0 {
		return false
	}
	if format == 3 {
		return rawSHA(e.text) == was || rawSHA(unixLines(e.text)) == was
	}
	return sha(gen) == was
}

// renameNotes renames notes in two steps, so that a swap or a chain of renames works. It drops a rename whose target
// holds a file that stays, and that note keeps its old name.
func (P *Planner) renameNotes() {
	res := P.u.result
	var moves []*note
	for _, n := range P.notes {
		if n.renameFrom != "" && exists(n.renameFrom) {
			moves = append(moves, n)
		}
	}
	for again := true; again; {
		again = false
		leaving, targets := map[string]bool{}, map[string]bool{}
		for _, n := range moves {
			leaving[lower(n.renameFrom)] = true
		}
		var keep, drop []*note
		for _, n := range moves {
			k := lower(n.path)
			if targets[k] || exists(n.path) && !leaving[k] && !sameFile(n.renameFrom, n.path) {
				drop = append(drop, n)
			} else {
				targets[k] = true
				keep = append(keep, n)
			}
		}
		for _, n := range drop {
			res.renameFailed = append(res.renameFailed, base(n.renameFrom)+" (a file named "+base(n.path)+" is in the way)")
			n.path, n.renameFrom = n.renameFrom, ""
			again = true
		}
		moves = keep
	}
	step := func(i int, n *note) string { return n.renameFrom + ".easel-rename-" + str(i) }
	line := []any{}
	for i, n := range moves {
		line = append(line, []any{rel(P.T, n.renameFrom), rel(P.T, step(i, n)), rel(P.T, n.path)})
	}
	if len(moves) > 0 {
		P.u.noteDown("renames", line)
	}
	for i, n := range moves {
		rename(n.renameFrom, step(i, n))
	}
	if len(moves) > 0 {
		P.u.noteDown("renames", line, "aside", true)
	}
	for i, n := range moves {
		rename(step(i, n), n.path)
		res.renamed++
		res.renames = append(res.renames, rel(P.T, n.renameFrom)+" → "+base(n.path))
	}
}
