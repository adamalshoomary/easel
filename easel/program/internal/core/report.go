package core

import (
	"fmt"
	"path/filepath"
	"strings"
)

// changes lists what is new on Canvas since the last run.
type changes struct {
	announcements, marks, modules []string
	edited, added                 [][2]string // module, item
}

func itemKey(it *Map) string {
	if it.T("page_url") {
		return it.S("page_url")
	}
	return str(it.At("type")) + ":" + str(it.Get("content_id"))
}

func (P *Planner) changes() *changes {
	old, ch := P.u.old, &changes{}
	if P.u.firstRun {
		return nil
	}
	mods := old.Ms("modules")
	items, names := newMap(), map[string]bool{}
	for _, m := range mods {
		names[norm(m.S("name"))] = true
		list := m.Ms("items")
		if m.Has("pages") {
			list = m.Ms("pages")
		}
		for _, p := range list {
			items.Set(or(p.S("key"), p.S("slug")), p.Get("updated_at"))
		}
	}
	for _, m := range P.b.Ms("modules") {
		name := strip(str(m.At("name")))
		if len(mods) > 0 && !names[norm(name)] {
			ch.modules = append(ch.modules, name)
		}
		for _, it := range m.Ms("items") {
			if it.S("type") == "SubHeader" {
				continue
			}
			k, title := itemKey(it), strip(str(it.At("title")))
			if items.Has(k) {
				if it.T("updated_at") && items.T(k) && !same(it.Get("updated_at"), items.Get(k)) {
					ch.edited = append(ch.edited, [2]string{name, title})
				}
			} else if len(mods) > 0 {
				ch.added = append(ch.added, [2]string{name, title})
			}
		}
	}
	graded := map[any]bool{}
	for _, a := range old.Ms("assignments") {
		graded[id(a.Get("id"))] = a.T("graded")
	}
	for _, a := range P.b.Ms("assignments") {
		if s := a.M("submission").Get("score"); s != nil && !graded[id(a.At("id"))] {
			ch.marks = append(ch.marks, shortTitle(str(a.At("name")))+" "+pts(s)+"/"+pts(a.Get("points_possible")))
		}
	}
	if old.Get("announcements") != nil {
		seen := map[string]bool{}
		for _, a := range old.Ms("announcements") {
			seen[str(a.Get("id"))] = true
		}
		for _, a := range P.b.Ms("announcements") {
			if !seen[str(a.At("id"))] {
				ch.announcements = append(ch.announcements, str(a.At("title")))
			}
		}
	}
	return ch
}

var (
	submitHereRe = rx(`(?i)\s*\((?:submit here|[\d.]+%)\)\s*\z`)
	submissionRe = rx(`(?i)\s*(submission link|submit here!?|submission)\s*\z`)
	weekWordRe   = rx(`(?i)^\s*(weeks?\s*\d+).*\n?\z`)
)

func shortTitle(name string) string {
	s := strings.Trim(noPrefix(name), " -:|")
	s = submissionRe.ReplaceAllString(submitHereRe.ReplaceAllString(s, ""), "")
	s = strings.Trim(s, " -:|.")
	if runeLen(s) <= 48 {
		return s
	}
	return rstrip(head(s, 46)) + "…"
}

func andMore(l []string, n int) string { return when(len(l) > n, " and more") }

// summary gives the unit's line for the chat, then each fact in it.
func (P *Planner) summary(ch *changes) []string {
	u := P.u
	var bits []string
	if ch == nil {
		ch = &changes{}
	}
	if n := len(ch.announcements); n > 0 {
		bits = append(bits, str(n)+" new announcement"+plural(n))
	}
	if len(ch.marks) > 0 {
		bits = append(bits, "marks released: "+strings.Join(first(ch.marks, 3), ", ")+andMore(ch.marks, 3))
	}
	weeks, others := map[string]bool{}, map[string]bool{}
	for _, x := range append(append([][2]string(nil), ch.edited...), ch.added...) {
		if _, _, ok := weekOf(x[0]); ok {
			weeks[x[0]] = true
		} else {
			others[x[0]] = true
		}
	}
	if names := sorted(weeks); len(names) > 0 {
		more := andMore(names, 4)
		names = first(names, 4)
		for i, w := range names {
			names[i] = title(weekWordRe.ReplaceAllString(w, "${1}"))
		}
		bits = append(bits, "changed: "+strings.Join(names, ", ")+more)
	}
	if n := len(others); n > 0 {
		bits = append(bits, str(n)+" other module"+plural(n)+" changed")
	}
	if fb := u.result.feedbackSaved; len(fb) > 0 {
		bits = append(bits, "annotated feedback saved for "+strings.Join(first(fb, 3), ", "))
	}
	if n := u.result.transcripts.saved(); n > 0 {
		bits = append(bits, str(n)+" transcript"+plural(n)+" saved")
	}
	if n := u.result.texts.saved(); n > 0 {
		bits = append(bits, str(n)+" deck"+plural(n)+" or document"+plural(n)+" as text")
	}
	if u.firstRun {
		bits = append(bits, "first run: "+str(len(P.notes))+" notes")
	}
	if w := u.result.written; len(bits) == 0 && len(w) > 0 {
		var names []string
		for _, x := range first(w, 3) {
			s, _ := splitExt(x)
			names = append(names, s)
		}
		bits = append(bits, "updated: "+strings.Join(names, ", ")+andMore(w, 3))
	}
	if len(bits) == 0 {
		bits = append(bits, "no changes on Canvas")
	}
	if len(u.incomplete) > 0 {
		bits = append([]string{"INCOMPLETE, Canvas did not answer everything: " + strings.Join(u.incomplete, "; ")}, bits...)
	}
	if now, ok := P.grades.total(nil, nil); ok {
		g := P.scale.band(now)
		bits = append(bits, "average on marked work "+pct(now)+when(g != "", " ("+g+")"))
	}
	return append([]string{u.Code + ": " + strings.Join(bits, "; ") + "."}, bits...)
}

func (g *generated) saved() int {
	if g == nil {
		return 0
	}
	return len(g.fresh) + len(g.written)
}

var (
	placeLeftRe = rx(`\((?:FILE|NOTE|PATH):[^)]+\)`)
	anyLinkRe   = rx(`\]\(([^)\s]+)\)`)
)

type linkCheck struct {
	ok, bad           int
	broken, leftovers []string
	orphans           []string
}

// checkLinks follows every local link in easel's notes.
func checkLinks(T string) linkCheck {
	var c linkCheck
	linked := map[string]bool{}
	var notes []string
	for _, d := range managed[:3] {
		notes = append(notes, markdownIn(walk(filepath.Join(T, d)))...)
	}
	for _, p := range markdownIn(list(T)) {
		if has(indexNames, base(p)) && indexIsOurs(p) {
			notes = append(notes, p)
		}
	}
	for _, p := range notes {
		s := readText(p)
		if placeLeftRe.MatchString(s) || transcriptRe.MatchString(s) {
			c.leftovers = append(c.leftovers, base(p))
		}
		for _, m := range anyLinkRe.FindAllStringSubmatch(s, -1) {
			u := strings.Trim(m[1], "<>")
			if strings.HasPrefix(u, "http") || strings.HasPrefix(u, "mailto:") || strings.HasPrefix(u, "#") || strings.HasPrefix(u, "$") || strings.HasPrefix(u, "tel:") {
				continue
			}
			target, _, _ := strings.Cut(u, "#")
			target = filepath.FromSlash(unquote(target))
			if !filepath.IsAbs(target) {
				target = filepath.Join(filepath.Dir(p), target)
			}
			if exists(target) {
				c.ok++
				linked[disk.Real(target)] = true
			} else {
				c.bad++
				c.broken = append(c.broken, base(p)+" -> "+u)
			}
		}
	}
	for _, f := range filesBelow(filepath.Join(T, "Files")) {
		if base(f) != ".DS_Store" && !linked[disk.Real(f)] {
			c.orphans = append(c.orphans, rel(T, f))
		}
	}
	return c
}

// userPaths gives everything in the unit folder that is not easel's.
func (P *Planner) userPaths() []string {
	var out []string
	for _, p := range list(P.T) {
		n := base(p)
		if has(managed, n) || n == ".easel" || n == ".canvas-manifest.json" || n == ".DS_Store" || has(indexNames, n) && indexIsOurs(p) {
			continue
		}
		out = append(out, p)
	}
	return append(out, P.others...)
}

// report is the full local report of one unit, for .easel/report.txt.
func (P *Planner) report(ch *changes) string {
	u, b, res := P.u, P.b, P.u.result
	links := checkLinks(P.T)
	after := snapshot(P.userPaths())
	touched := map[string]bool{}
	for p, m := range u.before {
		if after[p] != m {
			touched[p] = true
		}
	}
	for p := range after {
		if _, ok := u.before[p]; !ok {
			touched[p] = true
		}
	}
	changed := sorted(touched)
	u.checks = checks{links.ok, links.bad, len(links.leftovers), len(changed), len(links.orphans), len(res.personal)}
	acts, words := map[string]int{}, 0
	for _, p := range P.files.order {
		acts[p.action]++
	}
	for _, n := range P.notes {
		words += countWords(n.text())
	}
	files, c := b.M("files"), b.M("course")
	var L []string
	add := func(format string, a ...any) { L = append(L, fmt.Sprintf(format, a...)) }
	names := func(title string, l []string, sep string) {
		if len(l) > 0 {
			L = append(L, title+strings.Join(l, sep))
		}
	}
	each := func(mark string, l []string, most int) {
		for _, x := range first(l, most) {
			L = append(L, mark+x)
		}
	}
	add("== %s | %s %s | easel %s | %s", u.Code, str(c.At("id")), str(c.At("name")), Version, clock().Format("2006-01-02 15:04"))
	add("notes: %d (%d new, %d updated) | words %s", len(P.notes), len(res.fresh), len(res.written), comma(words))
	add("files: %d downloaded, %d already here, %d failed, %d locked, %d gone from Canvas, %d images and %d video, audio or large files left as Canvas links",
		len(u.received), acts["reuse"], u.failed.Len(), acts["locked"], acts["dead"], acts["image"], acts["media"])
	add("grades: easel does not read grading periods; if the unit weights them, Canvas's total can differ from the estimate")
	if len(res.written) <= 12 {
		names("notes updated: ", res.written, ", ")
	}
	if tr := res.transcripts; len(P.transcripts.order) > 0 {
		add("transcripts: %d new, %d updated, %d already here, %d videos without a transcript on Canvas", len(tr.fresh), len(tr.written), tr.unchanged, len(tr.missing))
		each("  no transcript on Canvas: ", tr.missing, 10)
		names("transcripts kept as you edited them: ", tr.edited, ", ")
	}
	if tx := res.texts; len(P.texts.order) > 0 {
		var bad []string
		for _, p := range P.texts.order {
			if p.missing {
				bad = append(bad, p.title+" ("+p.err+")")
			}
		}
		add("file text: %d decks and documents as text (%d new, %d updated, %d already here), %d unreadable",
			len(P.texts.order)-len(bad), len(tx.fresh), len(tx.written), tx.unchanged, len(tx.missing))
		each("  unreadable: ", bad, 10)
		names("file text kept as you edited it: ", tx.edited, ", ")
	}
	if res.backup != "" {
		add("v3 notes backed up to %s", rel(P.T, res.backup))
	}
	for _, p := range P.files.order {
		if p.path == "" {
			continue
		}
		switch got := u.got(p.fid); {
		case p.replace && got:
			add("  file changed on Canvas, replaced: %s", rel(P.T, p.path))
		case p.beside && got:
			add("  file changed on Canvas; your edited copy is kept and the new version is beside it: %s", rel(P.T, p.path))
		case p.fallback != "" && !got:
			add("  file changed on Canvas but the new version did not download; the old copy stays linked: %s", rel(P.T, p.fallback))
		}
	}
	var failed, shut []string
	for _, k := range u.failed.Keys() {
		name := k
		if m := files.M(k); m.Has("display_name") {
			name = str(m.Get("display_name"))
		}
		failed = append(failed, name+" ["+downloadText(u.failed.Get(k))+"]")
	}
	for _, p := range P.files.order {
		if p.action == "locked" {
			shut = append(shut, str(files.M(p.fid).Get("display_name"))+" ["+lockText(files.M(p.fid))+"]")
		}
	}
	names("  failed downloads: ", failed, ", ")
	names("  locked on Canvas: ", shut, ", ")
	names("  removed copies of a Canvas web page that an earlier run saved in place of a file: ", res.webPages, ", ")
	if ch != nil {
		items := func(l [][2]string) []string {
			var out []string
			for _, x := range l[:min(20, len(l))] {
				out = append(out, head(x[0], 30)+": "+x[1])
			}
			return out
		}
		names("new announcements: ", first(ch.announcements, 20), "; ")
		names("marks released: ", first(ch.marks, 20), "; ")
		names("new modules: ", first(ch.modules, 20), "; ")
		names("new items: ", items(ch.added), "; ")
		names("edited on Canvas: ", items(ch.edited), "; ")
	}
	var kept []string
	for _, x := range lockable(b) {
		if x.T("kept_locked") {
			s := strip(or(x.S("title"), or(x.S("name"), x.S("page_url")))) + " (" + x.S("kept_locked") + ")"
			if !has(kept, s) {
				kept = append(kept, s)
			}
		}
	}
	names("locked on Canvas, text kept from an earlier run: ", kept, ", ")
	names("INCOMPLETE: ", u.incomplete, "; ")
	names("notes left as they were because Canvas did not answer: ", res.frozen, ", ")
	_, covered, _ := strings.Cut(u.coverageLine, ": ")
	add("coverage: %s | every item in .easel/coverage.md", covered)
	add("status: %s", strings.ReplaceAll(P.weekStatus(), "**", ""))
	rubrics, graded, scaleName := 0, 0, "none"
	for _, a := range b.Ms("assignments") {
		if a.T("rubric") {
			rubrics++
		}
		if a.M("submission").Get("score") != nil {
			graded++
		}
	}
	if P.scale != nil {
		scaleName = P.scale.title
	}
	add("assessment: %d assessments, %d with a rubric, %d marked, grade scale: %s", len(b.L("assignments")), rubrics, graded, scaleName)
	if n := len(u.viewerKeys); n > 0 {
		add("annotated feedback: %d files checked in the document viewer, %d saved%s", n, len(res.feedbackSaved),
			when(len(res.feedbackProblems) > 0, ", problems: "+strings.Join(first(res.feedbackProblems, 5), "; ")))
	}
	var refused, silent []string
	for _, k := range P.reads().Keys() {
		if v := P.reads().Get(k); temporary(v) {
			silent = append(silent, k+" "+statusText(v))
		} else if !answered(v) {
			refused = append(refused, k+" "+statusText(v))
		}
	}
	names("  Canvas refused or does not have: ", refused, ", ")
	names("  Canvas did not answer (see INCOMPLETE above for what was kept): ", silent, ", ")
	if cov := b.M("coverage"); cov.T("words") {
		all, missing := num(cov.Get("words")), num(cov.At("missing"))
		add("text coverage: %s%% of %s words the browser shows are in the notes%s", fixed(100*(1-missing/all), 3), comma(int(all)), when(missing != 0, " ("+str(cov.Get("missing"))+" missing)"))
		for i, p := range cov.Ms("pages") {
			if i < 8 {
				add("  missing %s on %s: %s", str(p.At("n")), str(p.At("url")), strings.Join(strs(p.L("missing")), " "))
			}
		}
	}
	add("checks: links %d ok / %d broken | placeholders left %d | files not linked from a note %d | your files changed %d of %d",
		links.ok, links.bad, len(links.leftovers), len(links.orphans), len(changed), len(u.before))
	each("  BROKEN ", links.broken, 20)
	each("  not linked ", links.orphans, 20)
	if n := len(links.orphans); n > 20 {
		add("  ... %d more", n-20)
	}
	each("  YOUR FILE CHANGED ", changed, 20)
	names("notes that update again (only their links had changed, as after a folder move in Obsidian): ", res.freed, ", ")
	// Edits appear in this report only. The chat summary says nothing about them (owner, 2026-11-05).
	var whole, bySection []string
	for _, x := range res.edited {
		if res.whole.has(x) {
			whole = append(whole, x)
		} else {
			bySection = append(bySection, x)
		}
	}
	names("kept whole as you edited them, because easel has no record of their sections (--reset-edited replaces them with the Canvas version): ", whole, ", ")
	for _, x := range whole {
		h := res.whole.lists[x]
		names("  "+x+" differs from Canvas in: ", first(h, 10), "; ")
		if len(h) > 10 {
			L[len(L)-1] += "; and " + str(len(h)-10) + " more"
		}
	}
	names("Canvas text written around the sections you edited: ", bySection, ", ")
	if len(res.clash.names) > 0 {
		add("sections you edited that also changed on Canvas (your text is kept; the new Canvas text is not in the note):")
		for _, x := range res.clash.names {
			add("  %s: %s", x, strings.Join(res.clash.lists[x], "; "))
		}
	}
	names("notes renamed: ", res.renames, "; ")
	names("notes not renamed: ", res.renameFailed, "; ")
	names("edited notes replaced with the Canvas version (your copies are in .easel/backups/edited-"+today()+"): ", res.reset, ", ")
	if len(res.removed) > 0 {
		names("old easel notes removed, backed up in "+rel(P.T, res.removedBackup)+": ", res.removed, ", ")
	}
	names("notes left in place because they hold your text, properties or edits (their module is gone from Canvas): ", res.keptRemoved, ", ")
	if res.ownIndex {
		add("INDEX.md is your own file; easel's index is easel INDEX.md")
	}
	each("  PERSONAL TEXT CHANGED ", res.personal, len(res.personal))
	var others []string
	for _, p := range P.others {
		others = append(others, base(p))
	}
	names("your own notes inside easel folders (left alone): ", others, ", ")
	if chk := b.M("check"); chk != nil {
		var reused []string
		for _, k := range chk.M("reused").Keys() {
			if w, ok := reusedNames[k]; ok {
				n := chk.M("reused").Get(k)
				i := 1
				if same(n, int64(1)) {
					i = 0
				}
				reused = append(reused, str(n)+" "+w[i])
			}
		}
		why := chk.S("reason")
		add("check: %s%s%s", checkText(b), when(why != "", " ("+or(fullReasons[why], why)+")"),
			when(len(reused) > 0, "; from the last run, unchanged on Canvas: "+strings.Join(reused, ", ")))
	}
	add("time: fetch %ss, files %ss, build %ss", fixed(num(b.Get("fetch_ms"))/1000, 1), secondsText(u.filesS), floatText(u.buildS))
	return strings.Join(L, "\n")
}

// secondsText writes 0 for a unit that downloaded nothing, and 0.0 for one whose downloads took no time.
func secondsText(s float64) string {
	if s < 0 {
		return "0"
	}
	return floatText(s)
}

// ---- finishing a unit

// finalize writes everything: notes, files, records and reports. The feedback step calls it a second time, for the
// assessment notes that got annotations.
func (u *Unit) finalize(feedback bool) {
	began := clock()
	P, res := u.plan, u.result
	T := P.T
	easelDir := filepath.Join(T, ".easel")
	if !feedback {
		if u.oldFormat == 3 && !exists(filepath.Join(easelDir, "manifest.json")) {
			if res.backup = backupOld(T); res.backup == "" {
				fail("RuntimeError", "the backup of the v3 notes could not be verified, so nothing was changed")
			}
		}
		P.placeFiles()
		P.planTexts()
	}
	old := map[string]*Map{}
	for _, r := range u.old.Ms("notes") {
		old[r.S("path")] = r
	}
	for _, n := range P.notes {
		if feedback {
			if n.asg != nil && u.feedbackFor[n.asg] {
				P.writeNote(n, record{sha: n.genSHA, edited: n.edited, parts: n.parts})
				if n.edited && !has(res.edited, base(n.path)) {
					res.edited = append(res.edited, base(n.path))
				}
			}
			continue
		}
		was := recordOf(old[rel(T, or(n.from, n.path))]) // a renamed note keeps the record of the file it came from
		if exists(n.path) && P.isFrozen(n) {
			n.genSHA, n.edited, n.parts = was.sha, was.edited, was.parts
			res.frozen = append(res.frozen, base(n.path))
			continue
		}
		if u.oldFormat != 4 && was.parts.Len() == 0 { // a v3 folder has parts where a stopped run wrote the note
			was = record{legacySHA: was.sha}
		}
		switch P.writeNote(n, was) {
		case "written":
			res.written = append(res.written, base(n.path))
		case "new":
			res.fresh = append(res.fresh, base(n.path))
		}
		if n.edited && !has(res.edited, base(n.path)) {
			res.edited = append(res.edited, base(n.path))
		}
	}
	// The records of held notes stay, in both steps, so the next run still knows that easel wrote them.
	var held []any
	for _, p := range P.held {
		if r := old[rel(T, p)]; r != nil {
			held = append(held, r)
		}
		if !feedback {
			res.frozen = append(res.frozen, base(p))
		}
	}
	if !feedback {
		res.transcripts = P.writeGenerated(P.transcripts, "transcripts")
		res.texts = P.writeGenerated(P.texts, "texts")
		P.removeStale(old)
	}
	ch := P.changes()
	lines := P.summary(ch)
	index := P.writeIndex(today() + ": " + strings.Join(lines[1:], "; "))
	writeText(filepath.Join(easelDir, "manifest.json"), toJSON(P.manifest(index, held), 1, false))
	u.dropRecord()
	if v3 := filepath.Join(T, ".canvas-manifest.json"); !feedback && res.backup != "" && exists(v3) {
		must(disk.Remove(v3))
	}
	u.ledger = P.buildLedger()
	u.coverageLine = u.ledger.line(u.Code)
	P.writeCoverage(u.ledger, u.coverageLine)
	u.buildS = round1(clock().Sub(began).Seconds())
	u.Report = P.report(ch)
	writeText(filepath.Join(easelDir, "report.txt"), u.Report+"\n")
	u.Summary = strings.Join(lines, "\n")
	u.Done = true
}

// placeFiles moves, renames and removes files, then puts each download in its place.
func (P *Planner) placeFiles() {
	u, res := P.u, P.u.result
	for _, p := range P.files.order {
		if p.moveFrom != "" && exists(p.moveFrom) && !exists(p.path) {
			rename(p.moveFrom, p.path)
			res.moved++
		}
	}
	P.renameNotes()
	for _, p := range P.files.order {
		if p.webPage != "" && isFile(p.webPage) {
			must(disk.Remove(p.webPage))
			res.webPages = append(res.webPages, rel(P.T, p.webPage))
			if dir := filepath.Dir(p.webPage); len(list(dir)) == 0 {
				_ = disk.Remove(dir) // the folder easel made for it
			}
		}
	}
	for _, fid := range u.arrived {
		p := P.files.byID[fid]
		if exists(p.path) && !p.replace {
			s, ext := splitExt(base(p.path))
			p.path = filepath.Join(filepath.Dir(p.path), s+"-"+fid+ext)
		}
		p.sha = fileSHA(u.received[fid])
		meta := P.b.M("files").M(fid)
		u.noteDown("files", newMap("id", fid, "name", meta.Get("display_name"), "path", rel(P.T, p.path), "size", meta.Get("size"),
			"updated_at", meta.Get("updated_at"), "sha", p.sha))
		rename(u.received[fid], p.path)
	}
	u.dropStaging()
	// One INCOMPLETE line for the downloads that may work on the next run.
	n, kept, why := 0, 0, map[string]bool{}
	for _, fid := range u.failed.Keys() {
		if st, p := u.failed.Get(fid), P.files.byID[fid]; p != nil && downloadMayPass(st) {
			n++
			why[downloadText(st)] = true
			if P.localCopy(p) != "" {
				kept++
			}
		}
	}
	if n > 0 {
		var parts []string
		if kept == 1 {
			parts = append(parts, "1 last good copy kept")
		} else if kept > 1 {
			parts = append(parts, str(kept)+" last good copies kept")
		}
		if n > kept {
			parts = append(parts, str(n-kept)+" linked to Canvas")
		}
		u.incomplete = append(u.incomplete, fmt.Sprintf("%d file%s did not download (%s): %s", n, plural(n), strings.Join(sorted(why), "; "), strings.Join(parts, ", ")))
	}
}

// removeStale removes the notes whose module left Canvas, and old notes that a new one replaces. A note with the
// student's text, properties or edits stays where it is. A note that is exactly what easel wrote is zipped, the zip is
// read back, and only then does easel remove the note.
func (P *Planner) removeStale(old map[string]*Map) {
	res := P.u.result
	var gone []string
	for _, e := range P.stale {
		if pristine(e, old[rel(P.T, e.path)], P.u.oldFormat) {
			gone = append(gone, e.path)
		} else {
			res.keptRemoved = append(res.keptRemoved, base(e.path))
		}
	}
	if len(gone) == 0 {
		return
	}
	res.removedBackup = backupNotes(P.T, gone, "removed-notes")
	for _, p := range gone {
		if res.removedBackup == "" {
			res.keptRemoved = append(res.keptRemoved, base(p))
			continue
		}
		must(disk.Remove(p))
		res.removed = append(res.removed, base(p))
	}
}

// noteRecord is the manifest's record of one note.
func (P *Planner) noteRecord(n *note) *Map {
	ids := n.moduleIDs
	if ids == nil {
		ids = []any{}
	}
	r := newMap("key", n.key, "path", rel(P.T, n.path), "module_ids", ids, "sections", n.count, "sha", n.genSHA)
	if n.edited {
		r.Set("edited", true)
	}
	if n.parts.Len() > 0 {
		r.Set("parts", n.parts)
	}
	return r
}

// manifest is the record that the next run starts from.
func (P *Planner) manifest(index *note, held []any) *Map {
	b := P.b
	c := b.M("course")
	notes := []any{}
	for _, n := range append(append([]*note(nil), P.notes...), index) {
		notes = append(notes, P.noteRecord(n))
	}
	notes = append(notes, held...)
	modules, announcements, assignments := []any{}, []any{}, []any{}
	for _, m := range b.Ms("modules") {
		items := []any{}
		for _, it := range m.Ms("items") {
			if it.S("type") != "SubHeader" {
				items = append(items, newMap("key", itemKey(it), "type", it.At("type"), "title", it.At("title"), "updated_at", it.Get("updated_at")))
			}
		}
		modules = append(modules, newMap("id", m.At("id"), "name", m.At("name"), "items", items))
	}
	for _, a := range b.Ms("announcements") {
		announcements = append(announcements, newMap("id", a.At("id"), "title", a.At("title"), "posted_at", a.At("posted_at")))
	}
	for _, a := range b.Ms("assignments") {
		assignments = append(assignments, newMap("id", a.At("id"), "name", a.At("name"), "due_at", a.Get("due_at"), "updated_at", a.Get("updated_at"),
			"rubric_criteria", len(a.L("rubric")), "graded", a.M("submission").Get("score") != nil))
	}
	made := func(plans textPlans) []any {
		out := []any{}
		for _, p := range plans.order {
			if !p.missing && p.sha != nil {
				out = append(out, newMap("key", p.key, "path", rel(P.T, p.path), "sha", p.sha, "words", p.words))
			}
		}
		return out
	}
	return newMap("version", 4, "easel", Version, "canvas", origin, "course_id", c.At("id"), "course_name", c.At("name"),
		"course_code", c.Get("course_code"), "scraped", today(), "scraped_at", b.Get("scraped_at"), "notes", notes, "modules", modules,
		"files", P.fileRecords(), "announcements", announcements, "assignments", assignments, "feedback", P.feedback,
		"transcripts", made(P.transcripts), "texts", made(P.texts))
}

// fileRecords says where each file is, Canvas's revision of it, and the hash that easel last wrote or saw.
func (P *Planner) fileRecords() []any {
	out, seen := []any{}, map[string]bool{}
	for _, p := range P.files.order {
		meta := P.b.M("files").M(p.fid)
		switch {
		case p.path != "" && (p.action == "reuse" || P.u.got(p.fid)):
			var h any
			if s := or(p.sha, p.rec.S("sha")); s != "" {
				h = s
			} else if s := fileSHA(p.path); s != "" {
				h = s
			}
			out = append(out, newMap("id", p.fid, "name", meta.Get("display_name"), "path", rel(P.T, p.path),
				"size", meta.Get("size"), "updated_at", meta.Get("updated_at"), "sha", h))
		case p.fallback != "" && exists(p.fallback) && p.rec.Len() > 0:
			out = append(out, p.rec.With("id", p.fid)) // the new version did not arrive: keep the old record so the next run tries again
		}
		seen[p.fid] = true
	}
	// Files this run did not meet, for example because a read failed, keep their record while they exist on disk.
	for _, r := range P.u.old.Ms("files") {
		if fid := str(r.Get("id")); !seen[fid] && r.T("path") && exists(filepath.Join(P.T, filepath.FromSlash(r.S("path")))) {
			out = append(out, r.With("id", fid))
		}
	}
	return out
}
