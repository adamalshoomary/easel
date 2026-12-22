package core

import (
	"fmt"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

// sec is one piece of a note. Its kind decides what stands between two pieces: only two "sec" pieces get a line.
type sec struct{ kind, text string }

type weekNums struct {
	first, last int
	span        bool
}

// note is one note of the plan. Its text holds FILE:id and NOTE:key placeholders until every path is known.
type note struct {
	key, kind, dir, title, source string
	moduleIDs                     []any
	slugs                         map[string]bool
	nums                          weekNums
	count                         int
	secs                          []sec
	body                          string // the whole text, for a note with no secs
	fm                            *Map
	fileName                      string
	asg                           any
	keep                          bool // its Canvas read failed and nothing earlier exists: the note on disk stays
	path, from, renameFrom        string
	existing                      bool
	genSHA                        any // the hash of the text that easel wrote, or nil
	parts                         *Map
	edited                        bool
}

func (n *note) text() string {
	var out []string
	for _, s := range n.secs {
		if s.text != "" {
			out = append(out, s.text)
		}
	}
	return strings.Join(out, "\n")
}

// diskNote is a note that is in the unit folder now.
type diskNote struct {
	path, dir, text string
	fm              []string
	ours, used      bool
	slugs           map[string]bool
}

// Planner turns the Canvas data of one unit into notes and a plan for each file.
type Planner struct {
	u            *Unit
	b            *Map
	cid          any
	T            string
	notes        []*note
	fileNote     map[string]*note
	files        filePlans
	feedback     *Map
	asg          map[any]*Map
	grades       *Grades
	scale        *scale
	asgNote      map[any]*note
	transcripts  textPlans
	texts        textPlans
	tools        *Map
	discNote     map[any]string
	pages        []string // links to the Canvas pages of the note in hand
	quizzes      map[any]*Map
	onDisk       []*diskNote
	byPath       map[string]*diskNote
	held, others []string
	stale        []*diskNote
}

func newPlanner(u *Unit, b *Map) *Planner {
	P := &Planner{u: u, b: b, cid: b.M("course").At("id"), T: u.Target, fileNote: map[string]*note{}, asg: map[any]*Map{},
		grades: newGrades(b), scale: scaleOf(b), asgNote: map[any]*note{}, tools: b.M("tools"), discNote: map[any]string{}, quizzes: map[any]*Map{}}
	P.feedback = u.old.M("feedback").Copy()
	for _, a := range b.Ms("assignments") {
		P.asg[id(a.At("id"))] = a
	}
	return P
}

// assignment gives the assignment with this id, or nil.
func (P *Planner) assignment(v any) *Map {
	if v == nil {
		return nil
	}
	return P.asg[id(v)]
}

var pageLinkRe = rx(`/pages/([^)\s#?]+)\)`)

func (P *Planner) existingNotes() {
	recorded := map[string]bool{}
	for _, n := range P.u.old.Ms("notes") {
		recorded[n.S("path")] = true
	}
	P.byPath = map[string]*diskNote{}
	for _, d := range managed[:3] {
		files := markdownIn(list(filepath.Join(P.T, d)))
		sort.Strings(files)
		for _, f := range files {
			b, err := readBytes(f)
			if err != nil {
				continue
			}
			e := &diskNote{path: f, dir: d, text: decode(b), slugs: map[string]bool{}}
			e.fm, _ = splitFrontmatter(e.text)
			e.ours = recorded[rel(P.T, f)] || truthy(propertyValue(e.fm, "easel")) ||
				propertyValue(e.fm, "source_folder") != nil && truthy(propertyValue(e.fm, "scraped"))
			for _, m := range pageLinkRe.FindAllStringSubmatch(e.text, -1) {
				e.slugs[m[1]] = true
			}
			P.onDisk = append(P.onDisk, e)
			P.byPath[f] = e
		}
	}
}

var (
	weekRe     = rx(`(?i)^\s*weeks?\s*0*(\d{1,2})(?:\s*(?:-|–|—|to|&|and)\s*0*(\d{1,2}))?((?:\D(?s:.)*)?)\z`)
	weekRestRe = rx(`^\s*[:\-–—|.,]?\s*(.*)\n?\z`)
	oWeekRe    = rx(`(?i)^\s*o[\s-]?week`)
	oWeekEndRe = rx(`^\s*[:\-–—|]?\s*`)
	assessRe   = rx(`(?i)assess|assignment|portfolio|exam(?:[^\w]|\z)`)
)

// weekOf reads a name such as "Week 3-4: Networks".
func weekOf(name string) (w weekNums, topic string, ok bool) {
	m := weekRe.FindStringSubmatch(name)
	if m == nil {
		return
	}
	r := weekRestRe.FindStringSubmatch(m[3])
	if r == nil {
		return
	}
	w.first, _ = strconv.Atoi(m[1])
	if m[2] != "" {
		w.span = true
		w.last, _ = strconv.Atoi(m[2])
	}
	return w, r[1], true
}

// otherWeek is true when a week note meets a file whose name states a different week.
func otherWeek(n *note, path string) bool {
	if n.kind != "week" {
		return false
	}
	w, _, ok := weekOf(stem(path))
	return ok && w != n.nums
}

func noPrefix(s string) string { return unitPrefix.ReplaceAllString(s, "") }

type moduleKey struct {
	key, kind, dir, title string
	nums                  weekNums
}

func keyOfModule(m *Map) moduleKey {
	name := strip(text(m.At("name")))
	if x := oWeekRe.FindString(name); x != "" {
		after := name[len(x):]
		if after == "" || strings.IndexFunc(after, isWord) != 0 {
			name = "Week 0 - O Week - " + after[len(oWeekEndRe.FindString(after)):]
		}
	}
	if w, topic, ok := weekOf(name); ok {
		topic = cleanName(noPrefix(topic))
		key := fmt.Sprintf("Week %02d", w.first)
		if w.span {
			key += fmt.Sprintf("-%02d", w.last)
		}
		return moduleKey{key, "week", managed[2], key + when(topic != "Untitled", " - "+topic), w}
	}
	k := cleanName(noPrefix(name))
	dir := managed[0]
	if assessRe.MatchString(name) {
		dir = managed[1]
	}
	return moduleKey{k, "module", dir, k, weekNums{}}
}

// ---- the state of an assessment

func hasPoints(a *Map) bool {
	p := a.Get("points_possible")
	return isNum(p) && num(p) > 0
}

func (P *Planner) status(a *Map) (code, words string) {
	s := a.M("submission")
	types := a.L("submission_types")
	counts := hasPoints(a)
	switch {
	case s.T("excused"):
		return "excused", "Excused"
	case s.Get("score") != nil:
		return "marked", "Marked"
	case s.T("missing"):
		return "missing", "Missing"
	case s.T("submitted_at"):
		return "submitted", "Submitted" + when(counts, ", not marked yet") + when(s.T("late"), " (late)")
	case len(types) == 0 || len(types) == 1 && (types[0] == "none" || types[0] == "on_paper" || types[0] == "not_graded"):
		if counts {
			return "no-submission", "Not marked yet"
		}
		return "no-submission", "Nothing to submit"
	}
	if d, ok := parseTime(a.Get("due_at")); ok && d.Before(Now) {
		return "overdue", "Not submitted, due date passed"
	}
	return "todo", "Not submitted yet"
}

// ---- the text of each kind of Canvas item

// locked is the line that stands in place of a text that Canvas holds back, or "".
func locked(it *Map) string {
	st := it.Get("status")
	refused := same(st, int64(401)) || same(st, int64(403)) || same(st, int64(404))
	if !it.T("locked") && !refused {
		return ""
	}
	why := it.S("lock_explanation")
	if why == "" {
		why = "locked"
		if truthy(st) {
			why = "not available (HTTP " + str(st) + ")"
		}
	}
	why = strip(noTags(why))
	if it.T("kept_locked") {
		return "*Locked on Canvas: " + strings.TrimRight(why, ".") + ". easel kept the text below from " + it.S("kept_locked") + ".*"
	}
	return "*Locked on Canvas: " + why + "*"
}

// bodyOf is an item's text. A locked item gets the lock line first, then the text that Canvas still sends or that easel
// kept from before the lock.
func bodyOf(it *Map) string {
	lock := locked(it)
	if lock == "" {
		return tidy(it.S("body_md"), 3)
	}
	return join(lock, or(it.S("note_md"), tidy(ownText(it), 3)))
}

func heading(title any) string {
	t := strip(or(text(title), "Untitled"))
	if lower(t) == "my notes" {
		t += " (Canvas)"
	}
	return "## " + t
}

// where is the line under a heading: who and when, then the Canvas page.
func where(url any, facts ...string) string {
	line := "*"
	for _, f := range facts {
		line += when(f != "", f+" · ")
	}
	return line + "[Canvas](" + str(url) + ")*"
}

// course gives the address of a page in this Canvas course.
func (P *Planner) course(path string) string { return origin + "/courses/" + str(P.cid) + path }

func (P *Planner) page(it *Map) string {
	P.pages = append(P.pages, "["+label(or(it.S("title"), "Untitled"))+"]("+P.course("/pages/"+str(it.At("page_url")))+")")
	return join(heading(it.Get("title")), bodyOf(it))
}

// pageLinks is the Canvas address of each page in the note, together at its end. A link under each heading broke up the text.
func (P *Planner) pageLinks() []sec {
	links := P.pages
	P.pages = nil
	if len(links) == 0 {
		return nil
	}
	return []sec{{"part", "## On Canvas\n\n- " + strings.Join(links, "\n- ")}}
}

// boxes gives the colour of the box that says how an assessment stands.
var boxes = map[string]string{"marked": "success", "submitted": "info", "missing": "warning", "overdue": "warning", "excused": "note", "no-submission": "note", "todo": "todo"}

func (P *Planner) box(a *Map) string {
	code, _ := P.status(a)
	return "> [!" + boxes[code] + "] " + P.resultLine(a, true) + "\n"
}

// card is a short entry in a week or module note that points to the assessment note.
func (P *Planner) card(a *Map, title any) string {
	if !truthy(title) {
		title = a.At("name")
	}
	return heading(title) + "\n\n" + P.box(a) + "> " + when(a.T("due_at"), "Due "+dayText(a.Get("due_at"))+" · ") +
		P.noteLink(a.At("id")) + " · [Canvas](" + str(a.At("html_url")) + ")"
}

// resultLine is the mark, or where the work stands.
func (P *Planner) resultLine(a *Map, points bool) string {
	code, words := P.status(a)
	p := a.Get("points_possible")
	if code != "marked" {
		if points && hasPoints(a) && code != "excused" {
			words += " · " + pts(p) + " point" + when(num(p) != 1, "s")
		}
		return words
	}
	s, mark := a.M("submission"), markText(a)
	mark = upper(head(mark, 1)) + mark[len(head(mark, 1)):]
	if strings.Contains(mark, "/") && hasPoints(a) {
		score := s.Get("score")
		mark += " (" + pct(num(score)/num(p)) + ")"
		if g := s.Get("grade"); g != nil && g != "" && !same(g, str(score)) && !same(g, pts(score)) {
			mark += ", grade " + str(g)
		}
	}
	return mark
}

func (P *Planner) noteLink(aid any) string { return "[Assessment note](NOTE:asg:" + str(aid) + ")" }

func replies(it *Map) string {
	r := it.M("replies")
	entries := r.Ms("entries")
	if len(entries) == 0 {
		if s := it.S("replies_note"); s != "" {
			return s
		}
		if answered(r.Get("status")) {
			return ""
		}
		return "*Replies not visible to you on Canvas (HTTP " + str(r.Get("status")) + ").*"
	}
	out := []string{"### Replies (" + str(len(entries)) + ")"}
	for _, e := range entries {
		q := strings.Repeat("> ", int(num(e.Get("depth")))+1)
		s := q + "**" + or(e.S("author"), "Unknown") + ", " + dayText(e.Get("created_at")) + "**"
		if t := tidy(e.S("message_md"), 4); t != "" {
			for _, l := range strings.Split(t, "\n") {
				if l == "" {
					s += "\n" + rstrip(q)
				} else {
					s += "\n" + q + l
				}
			}
		}
		out = append(out, s)
	}
	return strings.Join(out, "\n\n")
}

// answered is true for a read that Canvas answered in full, or that never needed a request.
func answered(status any) bool { return status == nil || same(status, int64(200)) }

func fileLinks(ids []any) string {
	var out []string
	for _, f := range ids {
		out = append(out, "- [](FILE:"+str(f)+")")
	}
	return strings.Join(out, "\n")
}

// quotedFiles are links to attachments inside a callout.
func quotedFiles(ids []any) string {
	s := ""
	for _, f := range ids {
		s += "\n> - [](FILE:" + str(f) + ")"
	}
	return s
}

func (P *Planner) quiz(it *Map) string {
	q := it.M("quiz")
	var facts []string
	if q.Len() > 0 {
		counted := func(v any, thing string) { facts = append(facts, str(v)+" "+thing+when(!same(v, int64(1)), "s")) }
		if n := q.Get("question_count"); n != nil {
			counted(n, "question")
		}
		if p := q.Get("points_possible"); isNum(p) {
			facts = append(facts, pts(p)+" point"+when(num(p) != 1, "s"))
		}
		for _, x := range [][2]string{{"due_at", "due "}, {"unlock_at", "opens "}, {"lock_at", "closes "}} {
			if q.T(x[0]) {
				facts = append(facts, x[1]+dayText(q.Get(x[0])))
			}
		}
		if n := q.Get("allowed_attempts"); same(n, int64(-1)) {
			facts = append(facts, "unlimited attempts")
		} else if n != nil {
			counted(n, "attempt")
		}
		if q.T("time_limit") {
			facts = append(facts, str(q.Get("time_limit"))+" min")
		} else {
			facts = append(facts, "no time limit")
		}
	}
	tries := ""
	if P.assignment(q.Get("assignment_id")) != nil {
		facts = append(facts, P.noteLink(q.Get("assignment_id")))
	} else {
		tries = attempts(it, "###")
	}
	return join(heading(it.At("title")), where(it.At("html_url"), facts...), bodyOf(it), tries)
}

// attempts is the student's own attempts at a classic quiz: score, each question, and whether the answer was right.
func attempts(it *Map, level string) string {
	x, q := it.M("attempts"), it.M("quiz")
	if s := it.S("attempts_note"); s != "" {
		return level + " Your attempts\n\n" + s
	}
	if x.Len() == 0 {
		return ""
	}
	if !answered(x.Get("status")) {
		return level + " Your attempts\n\n*Canvas did not let easel read your attempts (HTTP " + str(x.Get("status")) + ").*"
	}
	all := x.Ms("attempts")
	if len(all) == 0 {
		return ""
	}
	survey := strings.Contains(q.S("quiz_type"), "survey")
	out := []string{level + " Your attempts"}
	for _, a := range all {
		n := a.Get("attempt")
		if !truthy(n) {
			n = 1
		}
		h := "**Attempt " + str(n) + "**"
		if a.Get("score") != nil && !survey {
			most := a.Get("points_possible")
			if !truthy(most) {
				most = q.Get("points_possible")
			}
			h += " · " + pts(a.Get("score")) + " / " + pts(most)
		}
		if a.T("finished_at") {
			h += " · " + dayText(a.Get("finished_at"))
		}
		out = append(out, h)
		qs := a.Ms("questions")
		if len(qs) == 0 {
			if answered(a.Get("questions_status")) {
				out = append(out, "*No questions returned.*")
			} else {
				out = append(out, "*Canvas does not show the questions of this attempt.*")
			}
			continue
		}
		var lines []string
		for i, qq := range qs {
			t := or(strip(oneSpace(noTags(qq.S("text_md")))), or(qq.S("name"), "Question "+str(i+1)))
			mark := ""
			if c := qq.Get("correct"); !survey && c != nil {
				switch c {
				case true:
					mark = " ✓"
				case "partial":
					mark = " ◐ partly right"
				default:
					mark = " ✗"
				}
			}
			lines = append(lines, str(i+1)+". "+t+mark)
			if as := qq.L("answers"); len(as) > 0 {
				var opts []string
				for _, o := range as[:min(12, len(as))] {
					opts = append(opts, cell(o))
				}
				lines = append(lines, "   Options: "+strings.Join(opts, "; "))
			}
		}
		out = append(out, strings.Join(lines, "\n"))
	}
	if !survey {
		out = append(out, "*✓ right, ✗ wrong. Canvas does not say which option you picked.*")
	}
	return strings.Join(out, "\n\n")
}

func (P *Planner) discussion(it *Map) string {
	note := ""
	if P.assignment(it.Get("assignment_id")) != nil {
		note = P.noteLink(it.Get("assignment_id"))
	}
	return join(heading(it.At("title")), where(it.At("html_url"), it.S("author"), fmtDay(it.Get("posted_at")), note), bodyOf(it),
		fileLinks(it.L("attachments")), replies(it))
}

func (P *Planner) item(it *Map) string {
	switch t := it.S("type"); t {
	case "Page":
		return P.page(it)
	case "Assignment":
		if a := P.itemAssignment(it); a != nil {
			return P.card(a, it.At("title"))
		}
		return join(heading(it.At("title")), where(it.At("html_url")), "*Not available (HTTP "+str(it.Get("status"))+")*")
	case "Quiz":
		return P.quiz(it)
	case "Discussion":
		return P.discussion(it)
	case "File":
		return heading(it.At("title")) + "\n\n[](FILE:" + str(it.At("file_id")) + ")"
	case "ExternalUrl":
		u := strings.NewReplacer(" ", "%20", "(", "%28", ")", "%29").Replace(it.S("external_url"))
		return heading(it.At("title")) + "\n\n[" + str(it.At("title")) + "](" + u + ")"
	case "ExternalTool":
		return join(heading(it.At("title")), where(it.At("html_url"), serviceName(toolURL(it), P.tools)))
	}
	return join(heading(it.At("title")), where(it.S("html_url")))
}

func toolURL(it *Map) string { return or(it.S("external_url"), it.S("html_url")) }

func (P *Planner) itemAssignment(it *Map) *Map {
	v := it.Get("assignment_id")
	if !truthy(v) {
		v = it.Get("content_id")
	}
	return P.assignment(v)
}

// ---- one assessment note

var (
	brRe        = rx(`(?i)<br\s*/?>\s*`)
	blockRe     = rx(`(?i)</?(p|div)[^>]*>`)
	manyLinesRe = rx(`\n{3,}`)
)

func fewLines(s string) string { return manyLinesRe.ReplaceAllString(s, "\n\n") }

func plainRubric(v any) string {
	s := brRe.ReplaceAllString(unixLines(text(v)), "\n")
	return strip(fewLines(noTags(blockRe.ReplaceAllString(s, "\n"))))
}

// reached gives the marker's record for a criterion and the level it reached.
func reached(c, marks *Map) (r, hit *Map) {
	r = marks.M(c.S("id"))
	levels := c.Ms("ratings")
	if want := r.Get("rating_id"); truthy(want) {
		for _, x := range levels {
			if same(x.Get("id"), want) {
				return r, x
			}
		}
	}
	p := r.Get("points")
	if !isNum(p) {
		return r, nil
	}
	var cand []*Map
	for _, x := range levels {
		if isNum(x.Get("points")) {
			cand = append(cand, x)
		}
	}
	sort.SliceStable(cand, func(i, j int) bool { return num(cand[i].Get("points")) > num(cand[j].Get("points")) })
	for j, x := range cand { // ranges run from a level's points down to the next level's points
		if num(p) <= num(x.Get("points"))+hair && (j+1 == len(cand) || num(p) > num(cand[j+1].Get("points"))+hair) {
			return r, x
		}
	}
	return r, nil
}

func rubric(a *Map) string {
	crit := a.Ms("rubric")
	if len(crit) == 0 {
		return ""
	}
	rs, s := a.M("rubric_settings"), a.M("submission")
	marks := s.M("rubric_assessment")
	marked := marks.Len() > 0 && s.Get("score") != nil
	var most any
	if rs.Has("points_possible") {
		most = rs.Get("points_possible")
	} else {
		var xs []float64
		for _, c := range crit {
			xs = append(xs, num(c.Get("points")))
		}
		most = total(xs)
	}
	word := "criteria"
	if len(crit) == 1 {
		word = "criterion"
	}
	out := []string{"## Rubric\n\n**" + or(rs.S("title"), "Rubric") + "**: " + str(len(crit)) + " " + word + ", " + pts(most) + " points."}
	rows := []string{"| Criterion | Points | Your level | Your points |", "| --- | --- | --- | --- |"}
	got := 0.0
	for _, c := range crit {
		r, hit := reached(c, marks)
		rows = append(rows, tableRow([]string{cell(c.Get("description")), pts(c.Get("points")), cell(hit.Get("description")), pts(r.Get("points"))}))
		if isNum(r.Get("points")) {
			got += num(r.Get("points"))
		}
	}
	if marked { // without marks, the headings below already name each criterion and its points
		rows = append(rows, "| **Total** | **"+pts(most)+"** | | **"+pts(got)+"** |")
		out = append(out, strings.Join(rows, "\n"))
	}
	for i, c := range crit {
		part := []string{"### " + str(i+1) + ". " + cell(c.Get("description")) + " (" + pts(c.Get("points")) + " points)"}
		if c.T("long_description") {
			part = append(part, tidy(plainRubric(c.Get("long_description")), 4))
		}
		var r, hit *Map
		if marked {
			r, hit = reached(c, marks)
		}
		if levels := c.Ms("ratings"); len(levels) > 0 {
			rows := []string{"| Level | Points | Descriptor |", "| --- | --- | --- |"}
			for j, x := range levels {
				p := pts(x.Get("points"))
				if c.T("use_range") && isNum(x.Get("points")) && num(x.Get("points")) > 0 {
					low := "0"
					if j+1 < len(levels) {
						low = pts(levels[j+1].Get("points"))
					}
					p += " to >" + low
				}
				name := cell(x.Get("description"))
				if hit == x {
					name, p = "**✓ "+name+"**", "**"+p+"**"
				}
				rows = append(rows, "| "+name+" | "+p+" | "+cell(plainRubric(x.Get("long_description")))+" |")
			}
			part = append(part, strings.Join(rows, "\n"))
		}
		if marked && (r.Get("points") != nil || r.T("comments")) {
			line := "> **Your mark:** " + pts(r.Get("points")) + " / " + pts(c.Get("points"))
			if hit != nil {
				line += " (" + str(hit.At("description")) + ")"
			}
			if r.T("comments") {
				line += "\n> **Marker comment:** " + quoted(strip(r.S("comments")))
			}
			part = append(part, line)
		}
		out = append(out, strings.Join(part, "\n\n"))
	}
	return strings.Join(out, "\n\n")
}

var markNames = map[string]string{"text": "comment", "freetext": "text box", "highlight": "highlight", "strikeout": "strikeout",
	"underline": "underline", "ink": "drawing", "area": "box", "point": "comment"}

func annotationLines(fb *Map) []string {
	var tops []*Map
	replies := map[any][]*Map{}
	for _, x := range fb.Ms("annotations") {
		if to := x.Get("inreplyto"); truthy(to) {
			replies[id(to)] = append(replies[id(to)], x)
		} else {
			tops = append(tops, x)
		}
	}
	sort.SliceStable(tops, func(i, j int) bool {
		a, b := tops[i], tops[j]
		if p, q := num(a.Get("page")), num(b.Get("page")); p != q {
			return p < q
		}
		return a.S("created_at") < b.S("created_at")
	})
	var lines []string
	for _, x := range tops {
		kind := x.S("type")
		page := "?"
		if p := x.Get("page"); isInt(p) {
			page = str(int(num(p)) + 1)
		}
		line := "- Page " + page + " · " + or(markNames[kind], or(kind, "mark")) + " by " + or(x.S("author"), "Marker")
		var said []string
		for _, y := range append([]*Map{x}, replies[id(x.Get("id"))]...) {
			if t := y.S("contents"); t != "" {
				said = append(said, `"`+strip(t)+`"`)
			}
		}
		lines = append(lines, line+when(len(said) > 0, ": "+strings.Join(said, " / ")))
	}
	return lines
}

func (P *Planner) assessment(a *Map) []sec {
	s := a.M("submission")
	code, _ := P.status(a)
	facts := []string{"No due date on Canvas"}
	if a.T("due_at") {
		facts[0] = "Due " + dayText(a.Get("due_at"))
	}
	facts[0] += when(a.T("lock_at"), ", closes "+dayText(a.Get("lock_at")))
	if s.T("submitted_at") {
		facts = append(facts, "Submitted "+dayText(s.Get("submitted_at"))+when(s.T("late"), ", late")+when(num(s.Get("attempt")) > 1, ", attempt "+str(s.Get("attempt"))))
	}
	if code == "marked" && s.T("graded_at") {
		at := "arked " + or(fmtDate(s.Get("graded_at")), "None")
		if n := len(facts); n > 1 {
			facts[n-1] += ", m" + at
		} else {
			facts = append(facts, "M"+at)
		}
	}
	if st := a.M("score_statistics"); code == "marked" && isNum(st.Get("mean")) && isNum(a.Get("points_possible")) && a.T("points_possible") {
		facts = append(facts, "Class average "+pts(st.Get("mean"))+when(st.Get("min") != nil && st.Get("max") != nil, ", from "+pts(st.Get("min"))+" to "+pts(st.Get("max"))))
	}
	worth := ""
	if w, ok := P.grades.weightOf(a); ok && P.grades.weighted {
		worth = "About " + pct(w) + " of the unit"
	}
	if g := P.groupOf(a); g.Len() > 0 {
		in := "In "
		if worth != "" {
			in = ", in "
		}
		worth += in + plainName(g.S("name")) + when(P.grades.weighted && g.T("group_weight"), " ("+pts(g.Get("group_weight"))+"%)")
	}
	if worth != "" {
		facts = append(facts, worth)
	}
	var types []string
	for _, t := range strs(a.L("submission_types")) {
		if t != "none" {
			types = append(types, strings.ReplaceAll(t, "_", " "))
		}
	}
	if len(types) > 0 && (code == "todo" || code == "missing" || code == "overdue") {
		n := a.Get("allowed_attempts")
		facts = append(facts, "Submit as "+strings.Join(types, ", ")+when(n != nil && !same(n, int64(-1)), ", "+str(n)+" attempt"+when(!same(n, int64(1)), "s")))
	}
	facts = append(facts, "[Canvas]("+str(a.At("html_url"))+")")
	out := []sec{{"lead", P.box(a) + "> - " + strings.Join(facts, "\n> - ")}}
	part := func(s string) {
		if s != "" {
			out = append(out, sec{"part", s})
		}
	}

	lock := ""
	if a.T("locked") && a.T("lock_explanation") {
		lock = "*Locked on Canvas: " + noTags(a.S("lock_explanation")) + "*"
	}
	if a.T("kept_locked") {
		lock = locked(a)
	}
	body := or(a.S("note_md"), tidy(a.S("description_md"), 3))
	if a.T("is_quiz_lti") {
		body = "*New Quiz: Canvas does not let students read the questions or answers through its API. Open it on Canvas.*" + when(body != "", "\n\n"+body)
	}
	part("## Brief\n\n" + or(lock+when(lock != "" && body != "", "\n\n")+body, "*No description on Canvas.*"))
	if key, ok := P.discNote[id(a.Get("discussion_id"))]; ok {
		part("## Discussion\n\n[Read the thread and replies](NOTE:" + key + ")")
	}
	if q := P.quizzes[id(a.At("id"))]; q != nil {
		part(attempts(q, "##"))
	}
	part(rubric(a))

	var sub []string
	for _, f := range s.L("files") {
		sub = append(sub, "- [](FILE:"+str(f)+")")
	}
	if s.T("url") {
		sub = append(sub, "- Link submitted: <"+s.S("url")+">")
	}
	if s.T("body_md") {
		sub = append(sub, when(len(sub) > 0, "\n")+tidy(s.S("body_md"), 3))
	}
	for _, x := range s.Ms("history") {
		sub = append(sub, "- Earlier attempt "+str(x.Get("attempt"))+": "+or(fmtDay(x.Get("submitted_at")), "no date")+when(len(x.L("files")) > 0, ": "+strings.Join(strs(x.L("files")), ", ")))
	}
	if len(sub) > 0 {
		part("## Your submission\n\n" + strings.Join(sub, "\n"))
	}

	var fb []string
	if cs := s.Ms("comments"); len(cs) > 0 {
		fb = append(fb, "### Comments")
		for _, c := range cs {
			t := "> **" + or(c.S("author"), "Comment") + "** · " + dayText(c.Get("created_at")) + "\n> " + quoted(tidy(c.S("comment"), 4)) + quotedFiles(c.L("attachments"))
			if u := c.M("media").S("url"); u != "" {
				t += "\n> [Media comment](" + u + ")"
			}
			fb = append(fb, rstrip(t))
		}
	}
	for _, v := range s.L("files") {
		fid := str(v)
		f := P.feedback.M(str(s.Get("id")) + "-" + fid)
		lines := annotationLines(f)
		if len(lines) == 0 && !f.T("pdf") {
			continue
		}
		fb = append(fb, "### Annotations on "+or(P.b.M("files").M(fid).S("display_name"), "file "+fid))
		if f.T("pdf") {
			fb = append(fb, "[Marked-up PDF](PATH:"+quote(f.S("pdf"), "/")+")")
		}
		if len(lines) > 0 {
			fb = append(fb, strings.Join(lines, "\n"))
		}
	}
	if len(fb) > 0 {
		part("## Feedback\n\n" + strings.Join(fb, "\n\n"))
	}
	return out
}

func (P *Planner) groupOf(a *Map) *Map {
	for _, g := range P.grades.groups {
		for _, it := range g.items {
			if same(it.a.At("id"), a.At("id")) {
				return g.g
			}
		}
	}
	for _, g := range P.b.Ms("assignment_groups") {
		if same(g.At("id"), a.Get("assignment_group_id")) {
			return g
		}
	}
	return nil
}

func markText(a *Map) string {
	s, p := a.M("submission"), a.Get("points_possible")
	if s.Get("score") == nil && !s.T("grade") {
		return ""
	}
	t := a.S("grading_type")
	if !isNum(p) || num(p) <= 0 || t == "pass_fail" || t == "letter_grade" || t == "gpa_scale" {
		return or(s.S("grade"), pts(s.Get("score")))
	}
	return pts(s.At("score")) + " / " + pts(p)
}

// byDueDate puts assessments in order: by due date, those with none last, then by name with numbers read as numbers.
func byDueDate(as []*Map) []*Map {
	sort.SliceStable(as, func(i, j int) bool {
		a, b := as[i], as[j]
		if x, y := a.Get("due_at") == nil, b.Get("due_at") == nil; x != y {
			return y
		}
		if x, y := a.S("due_at"), b.S("due_at"); x != y {
			return x < y
		}
		return naturalLess(a.S("name"), b.S("name"))
	})
	return as
}

func naturalLess(a, b string) bool {
	x, y := naturalParts(a), naturalParts(b)
	for i := range min(len(x), len(y)) {
		if x[i] == y[i] {
			continue
		}
		if i%2 == 1 && len(x[i]) != len(y[i]) {
			return len(x[i]) < len(y[i])
		}
		return x[i] < y[i]
	}
	return len(x) < len(y)
}

// naturalParts gives text, number, text, number and so on. The numbers have no zeros in front.
func naturalParts(s string) []string {
	var out []string
	at := 0
	for _, m := range digitsRe.FindAllStringIndex(s, -1) {
		out = append(out, lower(s[at:m[0]]), strings.TrimLeft(s[m[0]:m[1]], "0"))
		at = m[1]
	}
	return append(out, lower(s[at:]))
}

func byTextDesc(l []*Map, key string) []*Map {
	sort.SliceStable(l, func(i, j int) bool { return l[i].S(key) > l[j].S(key) })
	return l
}

// ---- all notes of the unit

func (P *Planner) build() {
	b := P.b
	type group struct {
		moduleKey
		modules []*Map
	}
	groups, order := map[[2]string]*group{}, []*group{}
	ms := b.Ms("modules")
	sort.SliceStable(ms, func(i, j int) bool { return num(ms[i].Get("position")) < num(ms[j].Get("position")) })
	for _, m := range ms {
		k := keyOfModule(m)
		g := groups[[2]string{k.dir, k.key}]
		if g == nil {
			g = &group{moduleKey: k}
			groups[[2]string{k.dir, k.key}] = g
			order = append(order, g)
		}
		g.modules = append(g.modules, m)
	}
	number := 0
	for _, g := range order {
		n := &note{key: g.key, kind: g.kind, dir: g.dir, title: g.title, source: g.title, slugs: map[string]bool{}, nums: g.nums}
		n.fm = newMap("easel", g.kind)
		if g.kind != "week" {
			number++
			n.title = fmt.Sprintf("%02d %s", number, g.title)
		}
		for _, m := range g.modules {
			n.moduleIDs = append(n.moduleIDs, m.At("id"))
			n.keep = n.keep || m.T("frozen")
			for _, it := range m.Ms("items") {
				if it.T("page_url") {
					n.slugs[it.S("page_url")] = true
				}
				t := it.S("type")
				if t == "SubHeader" {
					n.secs = append(n.secs, sec{"sub", "> **" + strip(str(it.At("title"))) + "**"})
					continue
				}
				n.secs = append(n.secs, sec{"sec", P.item(it)})
				n.count++
				if t == "Discussion" && it.T("content_id") {
					P.discNote[id(it.Get("content_id"))] = g.key
				}
				if a := it.M("quiz").Get("assignment_id"); t == "Quiz" && truthy(a) {
					P.quizzes[id(a)] = it
				}
			}
		}
		n.secs = append(n.secs, P.pageLinks()...)
		P.notes = append(P.notes, n)
	}

	P.special("course_info", managed[0], "00 Course Info", "part", P.courseInfo())
	P.special("announcements", managed[0], "Announcements", "sec", P.announcements())
	inbox := byTextDesc(b.Ms("inbox"), "last_at")
	had := false
	for _, n := range P.u.old.Ms("notes") {
		had = had || n.S("key") == "inbox"
	}
	if len(inbox) > 0 || had {
		P.special("inbox", managed[0], "Inbox", "sec", conversations(inbox))
	}
	if ps := b.Ms("extra_pages"); len(ps) > 0 {
		sort.SliceStable(ps, func(i, j int) bool {
			x, y := ps[i], ps[j]
			if a, b := x.T("front_page"), y.T("front_page"); a != b {
				return a
			}
			if a, b := lower(x.S("title")), lower(y.S("title")); a != b {
				return a < b
			}
			return x.S("page_url") < y.S("page_url")
		})
		var secs []string
		for _, p := range ps {
			secs = append(secs, P.page(p))
		}
		P.special("other_pages", managed[0], "Pages not in any module", "sec", secs)
	}
	if ds := b.Ms("extra_discussions"); len(ds) > 0 {
		sort.SliceStable(ds, func(i, j int) bool {
			if a, b := ds[i].S("posted_at"), ds[j].S("posted_at"); a != b {
				return a < b
			}
			return num(ds[i].Get("id")) < num(ds[j].Get("id"))
		})
		var secs []string
		for _, d := range ds {
			P.discNote[id(d.At("id"))] = "other_discussions"
			secs = append(secs, P.discussion(d))
		}
		P.special("other_discussions", managed[0], "Discussions not in any module", "sec", secs)
	}
	files := b.M("files")
	var loose []any
	for _, f := range b.L("extra_files") {
		if k, ok := f.(string); ok && files.Has(k) {
			loose = append(loose, f)
		}
	}
	if len(loose) > 0 {
		name := func(i int) string { return lower(files.M(loose[i].(string)).S("display_name")) }
		sort.SliceStable(loose, func(i, j int) bool { return name(i) < name(j) })
		P.special("course_files", managed[0], "Course files not linked anywhere", "sec", []string{"## Files\n\n" + fileLinks(loose)})
	}

	for _, a := range P.published() {
		s := a.M("submission")
		code, _ := P.status(a)
		fm := newMap("easel", "assessment")
		if a.T("due_at") {
			due, ok := parseTime(a.Get("due_at"))
			if !ok {
				due = Now
			}
			fm.Set("due", due.Format("2006-01-02 15:04"))
		}
		fm.Set("status", code)
		if s.Get("score") != nil {
			fm.Set("score", s.Get("score"))
		}
		name := str(a.At("name"))
		n := &note{key: "asg:" + str(a.At("id")), kind: "assessment", dir: managed[1], asg: id(a.At("id")), title: strip(name), source: strip(name),
			count: 1, secs: P.assessment(a), fm: fm, fileName: cleanName(or(strip(noPrefix(name)), name))}
		P.asgNote[n.asg] = n
		P.notes = append(P.notes, n)
	}

	P.special("grades", managed[1], "Grades", "part", P.gradesNote())
}

// published gives the assessments that students can see, in order.
func (P *Planner) published() []*Map {
	var out []*Map
	for _, a := range byDueDate(P.b.Ms("assignments")) {
		if a.Get("published") != false {
			out = append(out, a)
		}
	}
	return out
}

func (P *Planner) special(key, dir, title, kind string, secs []string) {
	n := &note{key: key, kind: "special", dir: dir, title: title, source: title, count: len(secs), fm: newMap("easel", strings.ReplaceAll(key, "_", "-"))}
	for _, s := range secs {
		n.secs = append(n.secs, sec{kind, s})
	}
	n.secs = append(n.secs, P.pageLinks()...)
	P.notes = append(P.notes, n)
}

// roleNames are Canvas's own names for the standard roles. A university's role names stay as they are.
var roleNames = map[string]string{"TeacherEnrollment": "Teacher", "TaEnrollment": "Teaching assistant", "DesignerEnrollment": "Designer"}

func (P *Planner) courseInfo() []string {
	b := P.b
	c := b.M("course")
	out := []string{"## Course\n\n**" + str(c.At("name")) + "** · " + when(c.T("term"), c.S("term")+" · ") + "[Canvas](" + P.course("") + ")"}
	if staff := b.Ms("staff"); len(staff) > 0 {
		name := func(p *Map) string { return lower(or(p.S("sortable_name"), str(p.At("name")))) }
		sort.SliceStable(staff, func(i, j int) bool { return name(staff[i]) < name(staff[j]) })
		rows := []string{"| Name | Role |", "| --- | --- |"}
		for _, p := range staff {
			// Canvas lists one person's roles in a different order on each read: sorted, the note changes only when a role does.
			roles := map[string]bool{}
			for _, r := range strs(p.L("roles")) {
				roles[or(roleNames[r], r)] = true
			}
			rows = append(rows, "| "+cell(p.At("name"))+" | "+cell(strings.Join(sorted(roles), ", "))+" |")
		}
		out = append(out, "## Teaching staff\n\n"+strings.Join(rows, "\n"))
	} else if names := strs(c.L("teachers")); len(names) > 0 {
		why := b.M("api_status").Get("staff")
		out = append(out, "## Teaching staff\n\n"+strings.Join(names, ", ")+
			when(!answered(why), "\n\nCanvas refused the staff list (HTTP "+str(why)+"), so these are the names on the course record."))
	}
	if gs := b.Ms("groups"); len(gs) > 0 {
		s := "## Your groups\n"
		for _, g := range gs {
			s += "\n- **" + cell(g.At("name")) + "**: " + or(strings.Join(strs(g.L("members")), ", "), "no members listed")
		}
		out = append(out, s)
	}
	var tools []string
	for _, t := range c.Ms("tabs") {
		if t.S("type") == "external" && t.T("html_url") {
			tools = append(tools, "["+str(t.At("label"))+"]("+t.S("html_url")+")")
		}
	}
	if len(tools) > 0 {
		out = append(out, "## Canvas tools\n\n"+strings.Join(tools, " · "))
	}
	var events []*Map
	for _, e := range b.Ms("events") {
		if e.T("start_at") {
			events = append(events, e)
		}
	}
	if len(events) > 0 {
		sort.SliceStable(events, func(i, j int) bool { return events[i].S("start_at") < events[j].S("start_at") })
		s := "## Dates\n\n" + where(origin+"/calendar?include_contexts=course_"+str(P.cid)) + "\n"
		for _, e := range events {
			about := strip(oneSpace(e.S("description_md")))
			s += "\n- **" + dayText(e.Get("start_at")) + "** [" + cell(or(e.S("title"), "Event")) + "](" + or(e.S("html_url"), origin) + ")" +
				when(e.T("location"), " · "+cell(e.Get("location"))) + when(about != "", ": "+head(about, 200))
		}
		out = append(out, s)
	}
	if s := b.S("syllabus_md"); strip(s) != "" {
		out = append(out, join("## Syllabus", where(P.course("/assignments/syllabus")), tidy(s, 3)))
	}
	return out
}

func (P *Planner) announcements() []string {
	var out []string
	for _, a := range byTextDesc(P.b.Ms("announcements"), "posted_at") {
		out = append(out, join(heading(a.At("title")), where(a.At("html_url"), a.S("author"), fmtDay(a.Get("posted_at"))),
			tidy(a.S("message_md"), 3), fileLinks(a.L("attachments"))))
	}
	if len(out) == 0 {
		return []string{"*No announcements on Canvas.*"}
	}
	return out
}

func conversations(inbox []*Map) []string {
	var out []string
	for _, c := range inbox {
		var msgs []string
		for _, m := range c.Ms("messages") {
			msgs = append(msgs, "> **"+or(m.S("author"), "Unknown")+"**"+when(m.T("staff"), " (staff)")+" · "+dayText(m.Get("created_at"))+
				"\n> "+quoted(tidy(m.S("body"), 3))+quotedFiles(m.L("attachments")))
		}
		out = append(out, heading(c.Get("subject"))+"\n\n"+strings.Join(msgs, "\n\n"))
	}
	if len(out) == 0 {
		return []string{"*No Inbox messages from teaching staff for this unit.*"}
	}
	return out
}

// ---- the Grades note

var statedWeightRe = rx(`\((\d+(?:\.\d+)?)\s*%\)`)

func (P *Planner) gradesNote() []string {
	G, sc := P.grades, P.scale
	floor, ok := G.at(0)
	ceiling, ok2 := G.at(1)
	open := G.hasUnmarked()
	var facts []string
	if ok && ok2 && open {
		facts = append(facts, "Secured so far: **"+pct(floor)+"**", "Highest still possible: **"+pct(ceiling)+"**")
	}
	facts = append(facts, "easel's estimate"+when(P.b.M("course").T("hide_final_grades"), ". Canvas hides the unit total")+". Your unit outline decides the real result.")
	h := P.averageBox(facts)
	if len(G.unsupported) > 0 {
		h += "\n\n> [!warning] These figures are not reliable\n> Canvas uses a grading rule easel does not know: " + strings.Join(G.unsupported, "; ") + "."
	}
	out := []string{h}
	if sc != nil && open && ok {
		rows := []string{"| Grade | Unit total | Average you need on the rest |", "| --- | --- | --- |"}
		for _, x := range sc.data {
			if x.from > 0 {
				rows = append(rows, "| "+cell(x.name)+" | "+pct(x.from)+" | "+G.need(x.from)+" |")
			}
		}
		out = append(out, "## What you need\n\n"+strings.Join(rows, "\n")+when(sc.source != "Canvas", "\n\nGrade scale: "+sc.title+" (from "+sc.source+")."))
	} else if sc == nil {
		out = append(out, "## What you need\n\nCanvas shows no grade scale for this unit. Tell easel your university's scale once to fill this in.")
	}

	rows := []string{"| Group | Weight | Marked | Your marks | Average |", "| --- | --- | --- | --- | --- |"}
	var dropped []string
	for _, g := range G.groups {
		e, p := g.result(nil)
		var rawE, rawP []float64
		for _, x := range g.scores(nil) {
			rawE, rawP = append(rawE, x.score), append(rawP, x.points)
		}
		var rule []string
		if g.rules.T("drop_lowest") {
			rule = append(rule, "drops lowest "+str(g.rules.Get("drop_lowest")))
		}
		if g.rules.T("drop_highest") {
			rule = append(rule, "drops highest "+str(g.rules.Get("drop_highest")))
		}
		weight, counted := "by points", ""
		if G.weighted {
			weight = pts(g.weight) + "%"
		}
		if total(rawP) != 0 {
			counted = pts(total(rawE)) + " / " + pts(total(rawP)) + when(e != total(rawE) || p != total(rawP), ", "+pts(e)+" / "+pts(p)+" counted")
		}
		average := ""
		if p != 0 {
			average = pct(e / p)
		}
		rows = append(rows, tableRow([]string{cell(plainName(g.g.S("name"))) + when(len(rule) > 0, " ("+strings.Join(rule, ", ")+")"),
			weight, fmt.Sprintf("%d of %d", len(rawE), len(g.items)), counted, average}))
		for _, aid := range g.dropped() {
			if a := P.assignment(aid); a != nil {
				dropped = append(dropped, P.assessmentLink(a))
			}
		}
	}
	out = append(out, "## By group\n\n"+strings.Join(rows, "\n")+when(len(dropped) > 0, "\n\nDropped: "+strings.Join(dropped, ", ")+"."))

	var odd []string
	for _, a := range byDueDate(P.b.Ms("assignments")) {
		m := statedWeightRe.FindStringSubmatch(a.S("name"))
		w, ok := G.weightOf(a)
		if m == nil || !ok {
			continue
		}
		if d := num(m[1])/100 - w; d > 0.01 || d < -0.01 {
			odd = append(odd, "| "+P.assessmentLink(a)+" | "+m[1]+"% | "+pct(w)+" |")
		}
	}
	if len(odd) > 0 {
		out = append(out, "## Check the weights\n\nThe weight in these names differs from the one Canvas uses. The figures above follow Canvas.\n\n"+
			"| Assessment | Name says | Canvas counts it as |\n| --- | --- | --- |\n"+strings.Join(odd, "\n"))
	}
	return append(out, "## Every assessment\n\n"+P.assessmentTable())
}

// averageBox is the box at the top of Grades and the index: the average on marked work, then the facts.
func (P *Planner) averageBox(facts []string) string {
	h := "> [!info] No marks released yet"
	if now, ok := P.grades.total(nil, nil); ok {
		g := P.scale.band(now)
		h = "> [!success] " + pct(now) + " on marked work" + when(g != "", " · "+g)
	}
	return h + "\n> - " + strings.Join(facts, "\n> - ")
}

// assessmentTable has one row for each assessment. It leaves the year out of the dates when all fall in one year.
func (P *Planner) assessmentTable() string {
	shown, years := P.published(), map[int]bool{}
	for _, a := range shown {
		if t, ok := parseTime(a.Get("due_at")); ok {
			years[t.Year()] = true
		}
	}
	if len(shown) == 0 {
		return ""
	}
	out := "| Assessment | Due | Result |\n| --- | --- | --- |"
	for _, a := range shown {
		due := fmtDate(a.Get("due_at"))
		if len(years) == 1 && due != "" {
			due = due[:len(due)-len(" 2026")]
		}
		out += "\n" + tableRow([]string{P.assessmentLink(a), due, P.resultLine(a, false)})
	}
	return out
}

func (P *Planner) assessmentLink(a *Map) string {
	return "[" + label(plainName(str(a.At("name")))) + "](NOTE:asg:" + str(a.At("id")) + ")"
}

// ---- annotated feedback: which submission files to open in the document viewer

func (P *Planner) viewerKeys(candidates []*Map) []string {
	keys := []string{}
	if P.u.noFeedback {
		return keys
	}
	either := func(m *Map, a, b string) any {
		if m.T(a) {
			return m.Get(a)
		}
		return m.Get(b)
	}
	for _, c := range candidates {
		marked := either(c, "graded_at", "posted_at")
		if !truthy(marked) {
			continue
		}
		key := str(c.At("key"))
		prev := P.feedback.M(key)
		graded, ok := parseTime(marked)
		recent := ok && Now.Sub(graded) < 21*24*time.Hour
		// checked_at is the last check that worked; attempted_at the last try of any kind.
		last, ok := parseTime(either(prev, "attempted_at", "checked_at"))
		old := ok && Now.Sub(last) > 20*time.Hour
		st := prev.Get("status")
		failed := st != nil && st != "ok" && st != "no annotations"
		if P.u.refreshAll || prev.Len() == 0 || !same(prev.Get("graded_at"), c.Get("graded_at")) || !same(prev.Get("posted_at"), c.Get("posted_at")) ||
			old && (recent || failed) {
			keys = append(keys, key)
		}
	}
	return keys
}
