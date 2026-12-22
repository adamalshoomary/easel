package core

import (
	"path/filepath"
	"sort"
	"strings"
)

// ledger holds one row for every object that Canvas showed easel, and what became of it.
type ledger struct {
	rows                   []ledgerRow
	outcome, kind, service *Map
}

type ledgerRow struct{ kind, title, foundIn, outcome, detail string }

var (
	outcomes = []string{"copied", "transcript", "file", "link", "refused", "unsupported", "skipped"}

	listNames = map[string]string{"pages": "page list", "files": "file list", "discussions": "discussion list", "inbox": "Inbox", "staff": "teaching staff",
		"grading_scheme": "grade scale", "assignment_groups": "assignment groups", "announcements": "announcement list",
		"submissions": "your submissions", "modules": "module list", "assignments": "assignment list", "course": "course", "events": "calendar",
		"groups": "your groups"}
)

const noTranscript = "no transcript on Canvas"

func (l *ledger) add(kind string, title any, foundIn, outcome, detail string) {
	l.rows = append(l.rows, ledgerRow{kind, or(strip(text(title)), "(untitled)"), foundIn, outcome, detail})
}

func itemOutcome(it *Map) (outcome, detail string) {
	if it.T("kept_locked") {
		why := "locked on Canvas"
		if st := it.Get("status"); !answered(st) {
			why = statusText(st)
		}
		return "copied", "kept from " + it.S("kept_locked") + "; " + why
	}
	if it.T("locked") && answered(it.Get("status")) && ownText(it) != "" {
		return "copied", "locked on Canvas, text still shown"
	}
	if st := it.Get("status"); !answered(st) {
		return "refused", statusText(st)
	}
	if it.T("locked") {
		if why := it.S("lock_explanation"); why != "" {
			return "refused", "locked: " + head(strip(noTags(why)), 80)
		}
		return "refused", "locked on Canvas"
	}
	if it.T("kept_from") {
		return "copied", "kept from " + it.S("kept_from") + "; did not load today"
	}
	return "copied", ""
}

func wordsSaved(n int) string { return comma(n) + " words" }

func (P *Planner) buildLedger() *ledger {
	b, l := P.b, &ledger{}
	files, refs := b.M("files"), b.M("refs")
	type refKey struct {
		kind, id any
		foundIn  string
	}
	doneMedia, doneRefs := map[string]bool{}, map[refKey]bool{}

	video := func(p *textPlan, title any, foundIn string) {
		switch {
		case !p.missing:
			l.add("media", p.title, foundIn, "transcript", wordsSaved(p.words))
		case answered(p.status):
			l.add("media", title, foundIn, "unsupported", noTranscript)
		default:
			l.add("media", title, foundIn, "refused", statusText(p.status)+" on the subtitle track")
		}
	}
	// embedded adds the images, services and links inside one piece of Canvas text.
	embedded := func(url, foundIn string) {
		for _, r := range refs.Ms(url) {
			kind, rid := r.S("kind"), r.Get("id")
			k := refKey{kind, id(rid), foundIn} // one row per object per note; the same banner on ten pages of one note is one row
			if kind == "file" || doneRefs[k] {
				continue // files have their own rows below
			}
			doneRefs[k] = true
			title := r.Get("title")
			switch kind {
			case "media":
				doneMedia[text(rid)] = true
				if p := P.transcripts.byKey[text(rid)]; p != nil {
					video(p, p.title, foundIn)
				} else {
					l.add("media", title, foundIn, "unsupported", "video not asked for")
				}
			case "image":
				switch what := r.S("image"); what {
				case "equation":
					l.add("image", or(text(title), "equation"), foundIn, "copied", "equation, kept as LaTeX")
				default:
					l.add("image", or(text(title), "(no alt text)"), foundIn, "skipped", when(what == "decorative" || what == "no alt text", what+", ")+"images stay on Canvas")
				}
			case "lti":
				l.add("lti", title, foundIn, "link", serviceName(text(rid), P.tools))
			case "external":
				l.add("external", title, foundIn, "link", serviceName(text(rid), nil))
			}
		}
	}
	topic := func(v any) string { return P.course("/discussion_topics/" + str(v)) }

	for _, n := range P.notes {
		in := n.title
		switch {
		case n.kind == "week" || n.kind == "module":
			mine := map[any]bool{}
			for _, m := range n.moduleIDs {
				mine[id(m)] = true
			}
			for _, m := range b.Ms("modules") {
				if !mine[id(m.At("id"))] {
					continue
				}
				for _, it := range m.Ms("items") {
					title := it.At("title")
					outcome, detail := itemOutcome(it)
					switch t := it.S("type"); t {
					case "SubHeader", "File": // files have their own rows below
					case "Page":
						l.add("page", title, in, outcome, detail)
						embedded(P.course("/pages/"+str(it.Get("page_url"))), in)
					case "Assignment":
						if P.itemAssignment(it) != nil {
							l.add("assignment", title, in, "copied", "assessment note")
						} else {
							l.add("assignment", title, in, "refused", httpText(it.Get("status")))
						}
					case "Quiz":
						if outcome == "copied" {
							x := it.M("attempts")
							k := len(x.L("attempts"))
							what := "description, settings and " + str(k) + " attempt" + plural(k)
							if !answered(x.Get("status")) {
								what = "description and settings; attempts refused: " + httpText(x.Get("status"))
							}
							detail = what + when(it.T("locked") && detail != "", "; "+detail)
						}
						l.add("quiz", title, in, outcome, detail)
						embedded(it.S("html_url"), in)
					case "Discussion":
						if st := it.M("replies").Get("status"); outcome == "copied" && !answered(st) {
							detail = when(it.T("locked") && detail != "", detail+"; ") + "replies refused: " + httpText(st)
						}
						l.add("discussion", title, in, outcome, detail)
						embedded(it.S("html_url"), in)
						embedded(topic(it.Get("content_id")), in)
					case "ExternalUrl":
						l.add("external", title, in, "link", serviceName(it.S("external_url"), nil))
					case "ExternalTool":
						l.add("lti", title, in, "link", serviceName(toolURL(it), P.tools))
					default:
						l.add(lower(t), title, in, "unsupported", "module item type "+t)
					}
				}
			}
		case n.kind == "assessment":
			a := P.asg[n.asg]
			s := a.M("submission")
			bits := "brief" + when(a.T("kept_locked"), " kept from "+a.S("kept_locked")+", locked on Canvas") + when(a.T("rubric"), ", rubric") + when(s.Get("score") != nil, ", mark") + when(s.T("comments"), ", comments") +
				when(a.T("is_quiz_lti"), ", New Quiz: questions are not available to students")
			l.add("assignment", a.At("name"), in, "copied", bits)
			embedded(a.S("html_url"), in)
		case n.key == "announcements":
			for _, a := range b.Ms("announcements") {
				l.add("announcement", a.At("title"), in, "copied", "")
				embedded(a.S("html_url"), in)
			}
		case n.key == "inbox":
			for _, c := range b.Ms("inbox") {
				l.add("conversation", c.Get("subject"), in, "copied", str(len(c.L("messages")))+" messages")
			}
			for _, c := range b.Ms("inbox_skipped") {
				outcome := "skipped"
				if c.T("status") {
					outcome = "refused"
				}
				l.add("conversation", c.Get("subject"), in, outcome, c.S("reason"))
			}
		case n.key == "course_info":
			embedded(P.course("/assignments/syllabus"), in)
			for _, e := range b.Ms("events") {
				l.add("event", e.Get("title"), in, "copied", text(fmtTime(e.Get("start_at"))))
				embedded(e.S("html_url"), in)
			}
		case n.key == "other_pages":
			for _, p := range b.Ms("extra_pages") {
				outcome, detail := itemOutcome(p)
				where := "not in any module"
				if p.T("front_page") {
					where = "course home page"
				}
				l.add("page", p.At("title"), in, outcome, or(detail, where))
				embedded(P.course("/pages/"+str(p.Get("page_url"))), in)
			}
		case n.key == "other_discussions":
			for _, d := range b.Ms("extra_discussions") {
				outcome, detail := itemOutcome(d)
				where := "not in any module"
				if P.assignment(d.Get("assignment_id")) != nil {
					where = "graded discussion, linked from its assessment note"
				}
				l.add("discussion", d.At("title"), in, outcome, or(detail, where))
				embedded(d.S("html_url"), in)
				embedded(topic(d.Get("id")), in)
			}
		}
	}
	// One row for each file that easel met, whatever became of it.
	for _, p := range P.files.order {
		meta := files.M(p.fid)
		in := "Course files"
		if n := P.fileNote[p.fid]; n != nil {
			in = n.title
		}
		row := func(outcome, detail string) {
			l.add("file", or(meta.S("display_name"), "file "+p.fid), in, outcome, detail)
		}
		have := P.localCopy(p) != ""
		switch {
		case p.action == "reuse" || p.action == "download" && P.u.got(p.fid):
			switch x := P.texts.byKey[p.fid]; {
			case x == nil:
				row("file", "saved")
			case x.missing:
				row("file", "saved; text unreadable: "+x.err)
			case x.kind == "slides":
				row("file", "saved; slide text saved, "+wordsSaved(x.words))
			default:
				row("file", "saved; text saved, "+wordsSaved(x.words))
			}
		case p.action == "download":
			why := P.u.failed.Get(p.fid)
			if why == nil {
				why = "?"
			}
			row("refused", "download failed: "+downloadText(why)+when(have, "; the last good copy stays linked"))
		case p.action == "locked" && have:
			row("file", "saved before; "+lockText(meta))
		case p.action == "locked":
			row("refused", lockText(meta))
		case p.action == "dead":
			row("refused", httpText(p.status))
		case p.action == "image":
			row("skipped", "image file, images stay on Canvas")
		case p.action == "media":
			row("link", "video, audio or large file ("+fixed(num(p.size)/(1<<20), 0)+" MB), left as a Canvas link")
		}
	}
	// Videos that no page text pointed at: older bundles carry no refs.
	for _, p := range P.transcripts.order {
		if !doneMedia[p.key] {
			video(p, p.title, p.note)
		}
	}
	// Whole lists that Canvas refused.
	for _, k := range P.reads().Keys() {
		v := P.reads().Get(k)
		if answered(v) {
			continue
		}
		kind, name, outcome := strings.TrimRight(k, "s"), or(listNames[k], k), "refused"
		if k == "grading_scheme" {
			kind = "grade scale"
		}
		kept := b.M("kept_from").S(k)
		if kept != "" {
			outcome = "copied"
		}
		l.add(kind, name, "whole unit", outcome, statusText(v)+when(kept != "", ", kept from "+kept))
	}
	l.outcome, l.kind, l.service = newMap(), newMap(), newMap()
	for _, r := range l.rows {
		l.outcome.add(r.outcome, 1)
		l.kind.add(r.kind, 1)
		if r.outcome == "link" && (r.kind == "lti" || r.kind == "external") {
			l.service.add(or(r.detail, "unknown"), 1)
		}
	}
	return l
}

// reads gives the answer of Canvas to each whole-list read today, before easel put older data in place of a failed one.
func (P *Planner) reads() *Map {
	if P.u.rawStatus.Len() > 0 {
		return P.u.rawStatus
	}
	return P.b.M("api_status")
}

func httpText(status any) string {
	if !truthy(status) {
		return "HTTP ?"
	}
	return "HTTP " + str(status)
}

// mostFirst gives the names of a count, the largest first.
func mostFirst(m *Map) []string {
	ks := m.Keys()
	sort.Slice(ks, func(i, j int) bool {
		if a, b := num(m.Get(ks[i])), num(m.Get(ks[j])); a != b {
			return a > b
		}
		return ks[i] < ks[j]
	})
	return ks
}

// line is the coverage line of the chat summary.
func (l *ledger) line(code string) string {
	var bits, top []string
	count := func(outcome string) int { return int(num(l.outcome.Get(outcome))) }
	add := func(outcome, one, many string) {
		if n := count(outcome); n == 1 {
			bits = append(bits, "1 "+one)
		} else if n > 1 {
			bits = append(bits, str(n)+" "+many)
		}
	}
	add("copied", "items copied", "items copied")
	add("transcript", "transcript", "transcripts")
	add("file", "file", "files")
	if n := count("link"); n > 0 {
		for _, s := range first(mostFirst(l.service), 3) {
			top = append(top, s+" "+str(l.service.Get(s)))
		}
		bits = append(bits, str(n)+" link"+plural(n)+when(len(top) > 0, " ("+strings.Join(top, ", ")+")"))
	}
	add("refused", "refused", "refused")
	add("unsupported", "unsupported", "unsupported")
	if count("skipped") > 0 {
		kinds := newMap()
		for _, r := range l.rows {
			if r.outcome == "skipped" {
				k := r.kind
				if k == "file" {
					k = "image"
				} else if k == "conversation" {
					k = "Inbox thread"
				}
				kinds.add(k, 1)
			}
		}
		var parts []string
		for _, k := range kinds.Keys() {
			n := int(num(kinds.Get(k)))
			parts = append(parts, str(n)+" "+k+plural(n))
		}
		bits = append(bits, strings.Join(parts, " and ")+" skipped")
	}
	return code + ": " + or(strings.Join(bits, ", "), "nothing found on Canvas")
}

// writeCoverage writes .easel/coverage.json and .easel/coverage.md: the full ledger, totals first.
func (P *Planner) writeCoverage(l *ledger, line string) {
	u, c := P.u, P.b.M("course")
	rows := []any{}
	for _, r := range l.rows {
		rows = append(rows, newMap("kind", r.kind, "title", r.title, "found_in", r.foundIn, "outcome", r.outcome, "detail", r.detail))
	}
	data := newMap("easel", Version, "unit", u.Code, "canvas", origin, "course_id", c.At("id"), "course_name", c.At("name"), "updated", today(),
		"summary", line, "totals", newMap("outcome", l.outcome, "kind", l.kind, "service", l.service), "rows", rows)
	writeText(filepath.Join(P.T, ".easel", "coverage.json"), toJSON(data, 1, false))

	L := []string{"# Coverage: " + u.Code, "", line + ". Checked " + today() + " against " + hostOf(origin) + ", easel " + Version + ".", "",
		"Every item Canvas showed easel in this unit, and what happened to it. Outcomes: copied into a note, transcript saved, " +
			"file saved, left as a link, refused by Canvas, unsupported by easel, skipped by policy.", "",
		"## Totals", "", "| Outcome | Items |", "| --- | --- |"}
	for _, o := range outcomes {
		if l.outcome.Has(o) {
			L = append(L, "| "+o+" | "+str(l.outcome.Get(o))+" |")
		}
	}
	if l.service.Len() > 0 {
		L = append(L, "", "| Service | Links |", "| --- | --- |")
		for _, s := range mostFirst(l.service) {
			L = append(L, "| "+cell(s)+" | "+str(l.service.Get(s))+" |")
		}
	}
	L = append(L, "", "| Kind | Items |", "| --- | --- |")
	for _, k := range mostFirst(l.kind) {
		L = append(L, "| "+k+" | "+str(l.kind.Get(k))+" |")
	}
	L = append(L, "", "## Every item", "")
	var order []string
	byNote := map[string][]ledgerRow{}
	for _, r := range l.rows {
		if byNote[r.foundIn] == nil {
			order = append(order, r.foundIn)
		}
		byNote[r.foundIn] = append(byNote[r.foundIn], r)
	}
	for _, n := range order {
		L = append(L, "### "+n, "", "| Kind | Title | Outcome | Detail |", "| --- | --- | --- | --- |")
		for _, r := range byNote[n] {
			L = append(L, "| "+r.kind+" | "+head(cell(r.title), 90)+" | "+r.outcome+" | "+cell(r.detail)+" |")
		}
		L = append(L, "")
	}
	writeText(filepath.Join(P.T, ".easel", "coverage.md"), rstrip(strings.Join(L, "\n"))+"\n")
}
