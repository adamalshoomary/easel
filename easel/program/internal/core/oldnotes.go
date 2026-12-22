package core

import (
	"path/filepath"
	"sort"
	"strings"
)

// What easel reads back from the notes on disk: its own links after a folder move, an index with a wrong record, and
// the text of an item that Canvas locked since.

// recordedPaths gives each path that the last run's record names, below the unit folder.
func recordedPaths(u *Unit) []string {
	var out []string
	add := func(v any) {
		if s, ok := v.(string); ok {
			out = append(out, s)
		}
	}
	each := func(v any, f func(*Map)) {
		if m := asMap(v); m != nil {
			for _, k := range m.Keys() {
				if x := m.M(k); x != nil {
					f(x)
				}
			}
			return
		}
		for _, x := range maps(asList(v)) {
			f(x)
		}
	}
	for _, k := range []string{"notes", "files", "texts", "transcripts"} {
		each(u.old.Get(k), func(x *Map) { add(x.Get("path")) })
	}
	each(u.old.Get("feedback"), func(x *Map) { add(x.Get("pdf")) })
	for _, x := range u.old.L("renamed") { // names from before a rename that a stopped run made
		add(x)
	}
	return out
}

func afterSlash(s string) string { return s[strings.LastIndexByte(s, '/')+1:] }

// easelLinks gives the text with each local link as easel writes it. Obsidian cuts such links to file names when a
// folder moves. The caller compares the hash with the record: only easel's own untouched text gives the same hash.
// at is the note's path below the unit folder.
func easelLinks(s string, u *Unit, at string) string {
	byName := map[string][]string{}
	for _, p := range recordedPaths(u) {
		byName[afterSlash(p)] = append(byName[afterSlash(p)], p)
	}
	dir := filepath.Dir(filepath.Join(u.Target, filepath.FromSlash(at)))
	return sub(localLinkRe, s, func(g []string) string {
		target := or(g[2], g[3])
		if schemeRe.MatchString(target) || strings.HasPrefix(target, "#") {
			return g[0]
		}
		shown := strings.ReplaceAll(unquote(target), `\`, "/")
		found := byName[afterSlash(shown)]
		if len(found) == 0 {
			return g[0]
		}
		best := found[0]
		for _, p := range found {
			if strings.HasSuffix("/"+shown, "/"+p) {
				best = p
				break
			}
		}
		return "](" + linkPath(dir, filepath.Join(u.Target, filepath.FromSlash(best))) + ")"
	})
}

// ---- the index

var (
	// ownIndexRe is a line of an index as 4.0.0 to 5.1.0 wrote it, apart from its title and its links.
	ownIndexRe = rx(`^(?:> \[!info\] .*|\*\*Average on marked work \(easel's estimate\):\*\* .*|` +
		`## (?:Assessments|Weeks|Course info|Assessment notes and modules|Last update)|` +
		`\| Assessment \| Due \| Status \| Mark \||\| --- \| --- \| --- \| --- \|)\z`)
	ownRowRe    = rx(`^(?:\| |- )\[(?:[^\]\\]|\\.)*(\]\(.+\.md>?\))(?: \|[^|]*\|[^|]*\|[^|]*\|| · \d+ items)?\z`)
	wholeLinkRe = rx(`^(?:` + localLinkRe.String() + `)\z`)
)

// indexUntouched is true when each line of an old index is one that easel writes, with a link to a note it recorded.
func indexUntouched(s string, u *Unit) bool {
	notes := map[string]bool{}
	for _, n := range u.old.Ms("notes") {
		notes[afterSlash(n.S("path"))] = true
	}
	for _, x := range strs(u.old.L("renamed")) {
		notes[afterSlash(x)] = true
	}
	all := sections(s)
	for _, x := range all {
		if x.key == "## Last update" {
			if !ownUpdateRe.MatchString(x.text) {
				return false
			}
			continue
		}
		for _, line := range strings.Split(x.text, "\n") {
			if row := ownRowRe.FindStringSubmatch(line); row != nil {
				link := wholeLinkRe.FindStringSubmatch(row[1])
				if link == nil || !notes[afterSlash(unquote(or(link[2], link[3])))] {
					return false
				}
			} else if strip(line) != "" && line != "# "+str(u.old.Get("course_name")) && !ownIndexRe.MatchString(line) {
				return false
			}
		}
	}
	return all[len(all)-1].key == "## Last update"
}

// repairIndexRecord gives the record of the index without a false edit. Up to 5.1.0, a run that also saved marked
// feedback took easel's own Last update line for the student's. Up to 5.0.0, the whole index then stopped.
// A copy of the index goes to .easel/backups first.
func repairIndexRecord(u *Unit, p string, was record) record {
	if newerThan510(u.old.S("easel")) || !exists(p) {
		return was
	}
	_, body := splitFrontmatter(readText(p))
	gen, _, _ := splitMyNotes(body)
	fixed := false
	if was.parts.Len() > 0 {
		if !was.edited {
			return was
		}
		for _, s := range sections(gen) {
			if s.key == "## Last update" && ownUpdateRe.MatchString(s.text) && was.parts.Get(sha(s.key)) != sectionSHA(s.text) {
				was.parts, fixed = was.parts.With(sha(s.key), sectionSHA(s.text)), true
			}
		}
	} else if was.sha != nil && was.sha != sha(gen) && indexUntouched(gen, u) {
		was.sha, was.edited, fixed = sha(gen), false, true
	}
	if !fixed {
		return was
	}
	keep := filepath.Join(u.Target, ".easel", "backups", "edited-"+today(), base(p))
	if !exists(keep) {
		mkdir(filepath.Dir(keep))
		must(disk.Copy(p, keep))
	}
	return was
}

// ---- the text of a locked item

var (
	// itemFactsRe is what easel writes between a heading and the item's text: the Canvas link with the facts, and the
	// lock line. The last four forms are from 5.1.0 and older.
	itemFactsRe = rx(`(?s)^(?:\*(?:[^\n]*\[(?:View on )?Canvas\]\([^)\n]*/courses/[^)\n]*\)|Locked on Canvas: .*)\*|\*\*(?:Quiz|Posted):\*\* [^\n]*|` +
		`\[Open the assessment note\]\([^\n]*\)|` +
		`\*(?:No description on Canvas\.|New Quiz: Canvas does not let students read [^\n]*|Not available \(HTTP [^\n]*)\*)\z`)
	keptLineRe     = rx(`(?s)^\*Locked on Canvas: .*easel kept the text below from ([^\n]+?)\.\*\z`)
	hiddenReplyRe  = rx(`\*Replies not visible to you on Canvas \(HTTP \d+\)\.\*\z`)
	attemptsHeadRe = rx(`(?m)^#{2,3} Your attempts\n+`)
	repliesHeadRe  = rx(`(?m)^### Replies \(\d+\)$`)
	questionOneRe  = rx(`(?m)^1\. `)
	attemptRe      = rx(`(?m)^\*\*Attempt \d+\*\*`)
)

// keepFromNotes: a locked item with no text in the last data keeps the text that its own note still shows. The folder
// can come from another computer, whose data this one never had. The text is easel's finished Markdown, so it goes back
// as it is: note_md, and for a quiz or a discussion also attempts_note and replies_note.
func keepFromNotes(u *Unit, b *Map) {
	var records []*Map
	byKey := map[string]*Map{}
	for _, n := range u.old.Ms("notes") {
		if _, ok := n.Get("path").(string); ok {
			records = append(records, n)
			byKey[str(n.Get("key"))] = n
		}
	}
	groupTitles := map[string]bool{}
	for _, m := range b.Ms("modules") {
		for _, it := range m.Ms("items") {
			if it.S("type") == "SubHeader" && it.T("title") {
				groupTitles["> **"+strip(it.S("title"))+"**"] = true
			}
		}
	}
	// shown is one recorded note: the texts under each heading, in order, and the date of the note.
	type shown struct {
		under map[string][]string
		day   string
	}
	read := map[string]shown{}
	look := func(rec *Map) shown {
		at := rec.S("path")
		if x, ok := read[at]; ok {
			return x
		}
		x := shown{under: map[string][]string{}}
		if p := filepath.Join(u.Target, filepath.FromSlash(at)); isFile(p) {
			front, body := splitFrontmatter(readText(p))
			x.day = fmtDate(propertyValue(front, "updated"))
			gen, _, _ := splitMyNotes(body)
			for _, s := range sections(easelLinks(gen, u, at)) {
				if s.key != "" {
					head, _, _ := strings.Cut(s.key, "\x00")
					_, rest, _ := strings.Cut(s.text, "\n")
					x.under[head] = append(x.under[head], strip(rest))
				}
			}
		}
		x.day = or(x.day, "an earlier run")
		read[at] = x
		return x
	}
	// attempts: today's attempts win when Canvas still shows each question, or when there is a new attempt.
	attempts := func(x, got *Map) {
		now, kept := x.M("attempts"), got.S("attempts_note")
		today, all := now.Ms("attempts"), true
		for _, a := range today {
			all = all && a.T("questions")
		}
		if !questionOneRe.MatchString(kept) || len(today) > len(attemptRe.FindAllString(kept, -1)) ||
			same(now.Get("status"), int64(200)) && len(today) > 0 && all {
			got.Del("attempts_note")
		}
	}
	take := func(x, rec *Map, head string, nth, count int) {
		if rec == nil {
			return
		}
		note := look(rec)
		texts := note.under[rstrip(head)]
		if len(texts) != count { // one of several items with this heading came or went: which text is whose is unknown
			return
		}
		s, since := texts[nth], ""
		for s != "" {
			top, _, _ := strings.Cut(s, "\n\n")
			if !itemFactsRe.MatchString(strip(top)) {
				break
			}
			if m := keptLineRe.FindStringSubmatch(strip(top)); m != nil {
				since = m[1]
			}
			s = strip(s[len(top):])
		}
		lines := strings.Split(s, "\n")
		for n := len(lines); n > 0 && (strip(lines[n-1]) == "" || groupTitles[lines[n-1]]); n = len(lines) {
			lines = lines[:n-1] // the next group's title, which easel writes itself
		}
		s = strip(hiddenReplyRe.ReplaceAllString(strings.Join(lines, "\n"), ""))
		got := newMap()
		if !x.T("page_url") {
			if x.S("type") == "Quiz" {
				if m := attemptsHeadRe.FindStringIndex(s); m != nil {
					got.Set("attempts_note", strip(s[m[1]:]))
					s = strip(s[:m[0]])
				}
			} else if m := repliesHeadRe.FindStringIndex(s); m != nil {
				got.Set("replies_note", strip(s[m[0]:]))
				s = strip(s[:m[0]])
			}
		}
		attempts(x, got)
		if same(x.M("replies").Get("status"), int64(200)) {
			got.Del("replies_note")
		}
		if s != "" {
			got.Set("note_md", s)
		}
		if got.Len() > 0 {
			for _, k := range got.Keys() {
				x.Set(k, got.Get(k))
			}
			x.Set("kept_locked", or(since, note.day))
		}
	}
	wants := func(x *Map, s string) bool { return isLocked(x) && !x.T("kept_locked") && s == "" }
	group := func(items []*Map, rec *Map) {
		heads, count := make([]string, len(items)), map[string]int{}
		for i, x := range items {
			heads[i] = rstrip(heading(x.Get("title")))
			count[heads[i]]++
		}
		nth := map[string]int{}
		for i, x := range items {
			t := x.S("type")
			if (!x.Has("type") || t == "Page" || t == "Quiz" || t == "Discussion") && wants(x, ownText(x)) {
				take(x, rec, heads[i], nth[heads[i]], count[heads[i]])
			}
			nth[heads[i]]++
		}
	}
	mods := b.Ms("modules")
	position := func(m *Map) float64 { return num(m.Get("position")) }
	sort.SliceStable(mods, func(i, j int) bool { return position(mods[i]) < position(mods[j]) })
	for _, rec := range records {
		if !rec.T("module_ids") {
			continue
		}
		mine := map[any]bool{}
		for _, x := range rec.L("module_ids") {
			mine[id(x)] = true
		}
		var items []*Map
		for _, m := range mods {
			if mine[id(m.At("id"))] {
				for _, it := range m.Ms("items") {
					if it.S("type") != "SubHeader" {
						items = append(items, it)
					}
				}
			}
		}
		group(items, rec)
	}
	group(b.Ms("extra_pages"), byKey["other_pages"])
	group(b.Ms("extra_discussions"), byKey["other_discussions"])
	for _, a := range b.Ms("assignments") {
		if wants(a, strip(a.S("description_md"))) {
			take(a, byKey["asg:"+str(a.At("id"))], "## Brief", 0, 1)
		}
	}
	// The questions of a quiz that is also an assessment stand in the assessment note.
	for _, m := range mods {
		for _, it := range m.Ms("items") {
			rec := byKey["asg:"+str(it.M("quiz").Get("assignment_id"))]
			if it.S("type") != "Quiz" || !isLocked(it) || rec == nil || it.T("attempts_note") {
				continue
			}
			got := newMap("attempts_note", "")
			if l := look(rec).under["## Your attempts"]; len(l) > 0 {
				got.Set("attempts_note", l[0])
			}
			attempts(it, got)
			if got.Has("attempts_note") {
				it.Set("attempts_note", got.Get("attempts_note"))
			}
		}
	}
}
