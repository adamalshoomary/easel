package core

import (
	"encoding/base64"
	"path/filepath"
	"strconv"
	"strings"
)

// ---- failed reads

// temporary is true for a read that may work next time: the network, the session, throttling, a server error, a cut-off
// list or an unreadable reply. Canvas's own refusals (403, 404) are answers, and so is 200.
func temporary(status any) bool {
	if s, ok := status.(string); ok {
		return s == "incomplete" || s == "malformed"
	}
	if !isNum(status) {
		return false
	}
	n := num(status)
	return n == 0 || n == 401 || n == 408 || n == 429 || n >= 500 && n < 600
}

func statusText(status any) string {
	switch {
	case same(status, int64(0)):
		return "the network failed"
	case same(status, int64(401)):
		return "not signed in"
	case status == "incomplete":
		return "the list was cut off"
	case status == "malformed":
		return "an unreadable reply"
	}
	return "HTTP " + str(status)
}

// Canvas's own refusals (403, 404) and a file with no download link show in the coverage list only. A download that
// failed for a reason that may pass on the next run says INCOMPLETE in the chat.
var downloadFailures = map[string]string{"web page": "Canvas sent a web page in place of the file", "no link": "Canvas gave no download link"}

// asStatus reads the status of a failed download, which arrives as text.
func asStatus(status any) (int64, bool) {
	if isNum(status) {
		return int64(num(status)), true
	}
	n, err := strconv.ParseInt(strip(text(status)), 10, 64)
	return n, err == nil
}

func downloadText(status any) string {
	if s := downloadFailures[text(status)]; s != "" {
		return s
	}
	if n, ok := asStatus(status); ok {
		return statusText(n)
	}
	return str(status)
}

func downloadMayPass(status any) bool {
	n, ok := asStatus(status)
	return status == "web page" || ok && temporary(n)
}

// ---- repeat runs read only what changed
// The browser records a last-changed time for each page, quiz and discussion reply list in `stamps`:
// {key: {"s": time, "b": [Canvas addresses of the texts it made]}}. The next run sends the times back.
// A text whose time has not moved is marked `reused`, and reuseLast fills it in from the last data.

var (
	reuseFields = map[string][]string{"Page": {"title", "updated_at", "body_md", "locked", "lock_explanation"},
		"Quiz": {"updated_at", "quiz", "body_md", "locked", "lock_explanation", "attempts"}}
	fullReasons = map[string]string{"asked": "you asked for one", "first": "no change times from an earlier run",
		"daily": "the last full read is more than a day old", "no change times": "Canvas gave no change times",
		"another course": "Canvas returned another course"}
	reusedNames = map[string][2]string{"page": {"page", "pages"}, "quiz": {"quiz", "quizzes"}, "replies": {"reply list", "reply lists"},
		"transcript": {"subtitle track", "subtitle tracks"}, "tool": {"tool name", "tool names"},
		"missing": {"text not found in the last data", "texts not found in the last data"}}
)

func complete(x *Map) bool {
	return x.Len() > 0 && answered(x.Get("status")) && !x.T("kept_from") && !x.T("locked")
}

// reusableKeys names the texts in the last data that are whole: read in full, not locked, not kept from an earlier run.
// A reply list that Canvas refused (403, 404) counts as whole: the refusal is Canvas's answer, as in keepPrevious.
func reusableKeys(last *Map) map[string]bool {
	keys := map[string]bool{}
	repliesOK := func(r *Map) bool {
		return r.Get("status") != nil && !temporary(r.Get("status")) && !r.T("kept_from") && !r.T("kept_locked")
	}
	for _, m := range last.Ms("modules") {
		if m.T("frozen") || m.T("kept_from") || temporary(m.Get("items_status")) {
			continue
		}
		for _, it := range m.Ms("items") {
			t, cid := it.S("type"), str(it.Get("content_id"))
			if t == "Discussion" && answered(it.Get("status")) && !it.T("kept_from") && repliesOK(it.M("replies")) {
				keys["disc:"+cid] = true // a topic closed to new replies still shows them
			}
			if !complete(it) || !it.Has("body_md") {
				continue
			}
			if t == "Page" && it.T("page_url") {
				keys["page:"+it.S("page_url")] = true
			} else if t == "Quiz" {
				a := it.M("attempts")
				whole := same(a.Get("status"), int64(200)) && !a.T("kept_from")
				for _, x := range a.Ms("attempts") {
					whole = whole && same(x.Get("questions_status"), int64(200))
				}
				if whole {
					keys["quiz:"+cid] = true
				}
			}
		}
	}
	for _, p := range last.Ms("extra_pages") {
		if complete(p) && p.Has("body_md") {
			keys["page:"+str(p.At("page_url"))] = true
		}
	}
	for _, d := range last.Ms("extra_discussions") {
		if repliesOK(d.M("replies")) {
			keys["disc:"+str(d.At("id"))] = true
		}
	}
	return keys
}

// config is what the browser script needs to know about this unit.
func (u *Unit) config() *Map {
	c := newMap("unit", u.Code, "course_id", u.old.Get("course_id"))
	if why := u.fullReason(); why != "" {
		c.Set("full", why)
		return c
	}
	reuseConfig(c, u.lastData())
	return c
}

// reuseConfig adds what the browser needs to skip a text: its last time, and the files, videos and tool links in it.
func reuseConfig(c, last *Map) {
	stamps, refs, prev := last.M("stamps"), last.M("refs"), newMap()
	for _, key := range sorted(reusableKeys(last)) {
		st := stamps.M(key)
		if !st.T("s") {
			continue
		}
		files, tools, videos := map[string]bool{}, map[string]bool{}, []any{}
		for _, b := range st.L("b") {
			for _, r := range refs.Ms(str(b)) {
				rid := str(r.Get("id"))
				switch r.S("kind") {
				case "file":
					files[rid] = true
				case "media":
					videos = append(videos, []any{r.At("id"), or(r.S("title"), "Video")})
				case "lti":
					if strings.Contains(rid, "lookup_uuid=") {
						tools[rid] = true
					}
				}
			}
		}
		prev.Set(key, newMap("s", st.At("s"), "f", anys(sorted(files)), "m", videos, "t", anys(sorted(tools))))
	}
	media, tools := map[string]bool{}, map[string]bool{}
	for _, k := range last.M("media").Keys() {
		if m := last.M("media").M(k); same(m.Get("status"), int64(200)) && !m.T("kept_from") {
			media[k] = true
		}
	}
	for _, k := range last.M("tools").Keys() {
		if t := last.M("tools").M(k); same(t.Get("status"), int64(200)) && t.T("host") {
			tools[k] = true
		}
	}
	c.Set("prev", prev)
	c.Set("last_course", last.M("course").Get("id"))
	c.Set("media_done", anys(sorted(media)))
	c.Set("tools_done", anys(sorted(tools)))
}

// reuseLast fills in the texts, transcripts and tool names that the browser did not read again, from the last data, and
// sets the time of the last full read. A bundle with no `check`, from before 5.0.0, stays as it is.
func reuseLast(u *Unit, b *Map) {
	chk := b.M("check")
	if chk == nil {
		return
	}
	old := u.lastData()
	items, pages, topics := map[string]*Map{}, map[string]*Map{}, map[any]*Map{}
	for _, m := range old.Ms("modules") {
		for _, it := range m.Ms("items") {
			if k := itemKey(it); items[k] == nil {
				items[k] = it
			}
		}
	}
	for _, p := range old.Ms("extra_pages") {
		pages[p.S("page_url")] = p
	}
	for _, d := range old.Ms("extra_discussions") {
		topics[id(d.Get("id"))] = d
	}
	var bases []string
	from := map[string]bool{}
	n := newMap("page", 0, "quiz", 0, "replies", 0, "transcript", 0, "tool", 0, "missing", 0)
	count := func(kind string) { n.Set(kind, n.Get(kind).(int)+1) }
	took := func(key, kind string) {
		for _, a := range strs(old.M("stamps").M(key).L("b")) {
			if !from[a] {
				from[a] = true
				bases = append(bases, a)
			}
		}
		count(kind)
	}
	repliesOf := func(holder, o *Map, key string) {
		if !holder.M("replies").T("reused") {
			return
		}
		if st := o.M("replies").Get("status"); st != nil && !temporary(st) {
			holder.Set("replies", o.Get("replies"))
			took(key, "replies")
		} else {
			holder.Set("replies", newMap("status", int64(0), "entries", []any{}))
			count("missing")
		}
	}
	for _, m := range b.Ms("modules") {
		for _, it := range m.Ms("items") {
			o, t, cid := items[itemKey(it)], it.S("type"), str(it.Get("content_id"))
			reused := it.T("reused")
			it.Del("reused")
			if reused {
				if o == nil {
					it.Set("status", int64(0))
					count("missing")
					continue
				}
				for _, f := range reuseFields[t] {
					if o.Has(f) {
						it.Set(f, o.Get(f))
					}
				}
				if t == "Page" {
					took("page:"+str(it.At("page_url")), "page")
				} else {
					took("quiz:"+cid, "quiz")
				}
			}
			if t == "Discussion" {
				repliesOf(it, o, "disc:"+cid)
			}
		}
	}
	if b.Has("extra_pages") {
		out := []any{}
		for _, p := range b.Ms("extra_pages") {
			if p.T("reused") {
				url := p.S("page_url")
				if o := pages[url]; o != nil {
					p = o.Copy()
					took("page:"+url, "page")
				} else {
					p = newMap("page_url", p.Get("page_url"), "title", p.Get("page_url"), "status", int64(0), "locked", true)
					count("missing")
				}
			}
			out = append(out, p)
		}
		b.Set("extra_pages", out)
	}
	for _, d := range b.Ms("extra_discussions") {
		repliesOf(d, topics[id(d.Get("id"))], "disc:"+str(d.Get("id")))
	}
	// The texts' links, videos, tools and word counts, from the same last data
	refs, oldRefs := b.Sub("refs"), old.M("refs")
	cov, oldCov := b.M("coverage"), old.M("coverage")
	by, oldBy := cov.M("by"), oldCov.M("by")
	for _, a := range bases {
		if oldRefs.Has(a) {
			refs.Set(a, oldRefs.Get(a))
		}
		if by != nil && oldBy.Has(a) {
			by.Set(a, oldBy.Get(a))
		}
	}
	if by != nil && len(bases) > 0 {
		ps := []any{}
		for _, p := range cov.Ms("pages") {
			if !from[p.S("url")] {
				ps = append(ps, p)
			}
		}
		for _, p := range oldCov.Ms("pages") {
			if from[p.S("url")] {
				ps = append(ps, p)
			}
		}
		var words, missing int64
		for _, k := range by.Keys() {
			if v := by.L(k); len(v) > 1 {
				words, missing = words+int64(num(v[0])), missing+int64(num(v[1]))
			}
		}
		cov.Set("pages", ps)
		cov.Set("words", words)
		cov.Set("missing", missing)
	}
	media, tools := b.M("media"), b.M("tools")
	for _, k := range media.Keys() {
		m := media.M(k)
		if !m.T("reused") {
			continue
		}
		title := m.Get("title")
		if o := old.M("media").M(k); o.Len() > 0 {
			if !truthy(title) {
				title = o.Get("title")
			}
			media.Set(k, o.With("title", title))
			count("transcript")
			continue
		}
		kind, mid, _ := strings.Cut(k, ":")
		if kind == "att" {
			kind = "attachment"
		} else {
			kind = "object"
		}
		media.Set(k, newMap("kind", kind, "id", mid, "title", title, "status", int64(0), "tracks", []any{}))
		count("missing")
	}
	for _, k := range tools.Keys() {
		if !tools.M(k).T("reused") {
			continue
		}
		if old.M("tools").Has(k) {
			tools.Set(k, old.M("tools").M(k).Copy())
			count("tool")
		} else {
			tools.Set(k, newMap("status", int64(0), "host", nil))
			count("missing")
		}
	}
	if chk.S("mode") != "full" {
		chk.Set("full_read_at", old.M("check").Get("full_read_at"))
	} else if !chk.T("full_read_at") {
		chk.Set("full_read_at", b.Get("scraped_at"))
	}
	reused := newMap()
	for _, k := range n.Keys() {
		if n.T(k) {
			reused.Set(k, n.Get(k))
		}
	}
	if reused.Len() > 0 || !chk.Has("reused") {
		chk.Set("reused", reused)
	}
}

// checkText is the summary's words for how this run checked Canvas.
func checkText(b *Map) string {
	chk := b.M("check")
	if chk == nil {
		return ""
	}
	if chk.S("mode") == "changed" {
		return "checked by last-changed times, last full read " + str(fmtTime(chk.Get("full_read_at")))
	}
	return "full read"
}

// ---- a read that failed today keeps what the last good read gave

// sectionNotes names the note kinds and keys that each whole-list read feeds. Week and module notes carry assessment
// cards with the mark, so they wait too when marks are unknown.
var sectionNotes = map[string][]string{"assignments": {"assessment", "grades", "index", "week", "module"}, "submissions": {"assessment", "grades", "index", "week", "module"},
	"assignment_groups": {"grades", "index", "assessment"}, "grading_scheme": {"grades"}, "announcements": {"announcements"},
	"inbox": {"inbox"}, "staff": {"course_info"}, "course": {"course_info"}, "events": {"course_info"},
	"groups": {"course_info"}, "pages": {"other_pages"}, "front_page": {"other_pages"}, "discussions": {"other_discussions"},
	"files": {"course_files"}, "modules": {"week", "module"}}

var sectionTitles = map[string]string{"modules": "the module list", "assignments": "the assessment list", "submissions": "your submissions and marks",
	"assignment_groups": "the assessment groups", "grading_scheme": "the grade scale", "announcements": "the announcements",
	"inbox": "the Inbox", "staff": "the teaching staff", "course": "the course details", "events": "the calendar",
	"groups": "your groups", "pages": "the page list", "front_page": "the course home page", "discussions": "the discussion list",
	"files": "the file list"}

// orEmpty gives a list from older data, or an empty one.
func orEmpty(m *Map, k string) any {
	if m.T(k) {
		return m.Get(k)
	}
	return []any{}
}

// keepPrevious puts the last good data in place of each read that failed today. It fills u.incomplete, the lines for the
// summary, and u.frozen, the note kinds and keys to leave as they are because no earlier data exists.
func keepPrevious(u *Unit, b *Map) {
	old := u.lastData()
	was := or(fmtDate(old.Get("scraped_at")), "the last run")
	keptFrom := func(o *Map) any { // a part that the last run had kept from an earlier run says so
		if o.T("kept_from") {
			return o.Get("kept_from")
		}
		return was
	}
	oldKept, status, oldStatus := old.M("kept_from"), b.M("api_status"), old.M("api_status")
	// The pages that no module links to come from two reads: the page list and the course home page. QUT refuses the list,
	// so the home page read alone gives that note there.
	isPages := func(k string) bool { return k == "pages" || k == "front_page" }
	good := func(k string) bool {
		if old == nil {
			return false
		}
		if isPages(k) { // a refused list (QUT's 404) is a complete answer too
			return !temporary(oldStatus.Get("pages")) && !temporary(oldStatus.Get("front_page"))
		}
		return answered(oldStatus.Get(k))
	}
	var kept, lines []string
	frozen := map[string]bool{}
	var failed []string
	for _, k := range status.Keys() {
		if temporary(status.Get(k)) {
			failed = append(failed, k)
		}
	}
	for _, k := range failed {
		name := or(sectionTitles[k], k) + " (" + statusText(status.Get(k)) + "): "
		if !good(k) {
			for _, n := range sectionNotes[k] {
				frozen[n] = true
			}
			lines = append(lines, name+"nothing earlier to keep, so the notes it feeds were left as they were")
			continue
		}
		switch k {
		case "modules":
			b.Set("modules", orEmpty(old, "modules"))
			stamps := newMap()
			for _, from := range []*Map{old.M("stamps"), b.M("stamps")} {
				for _, x := range from.Keys() {
					stamps.Set(x, from.Get(x))
				}
			}
			b.Set("stamps", stamps)
		case "assignments":
			b.Set("assignments", orEmpty(old, "assignments"))
			b.Set("feedback_candidates", orEmpty(old, "feedback_candidates"))
		case "submissions":
			mine := map[any]*Map{}
			for _, a := range old.Ms("assignments") {
				mine[id(a.At("id"))] = a
			}
			for _, a := range b.Ms("assignments") {
				if o := mine[id(a.At("id"))]; o != nil {
					a.Set("submission", o.Get("submission"))
				}
			}
			b.Set("feedback_candidates", orEmpty(old, "feedback_candidates"))
		case "grading_scheme":
			b.Sub("course").Set("grading_scheme", old.M("course").Get("grading_scheme"))
		case "course":
			c := old.M("course").Copy()
			for _, x := range b.M("course").Keys() {
				if x == "id" || x == "name" || x == "course_code" {
					c.Set(x, b.M("course").Get(x))
				}
			}
			b.Set("course", c)
			b.Set("syllabus_md", old.S("syllabus_md"))
			if old.Has("group_weights") {
				b.Set("group_weights", old.Get("group_weights"))
			} else {
				b.Set("group_weights", b.Get("group_weights"))
			}
		case "inbox":
			b.Set("inbox", orEmpty(old, "inbox"))
			b.Set("inbox_skipped", orEmpty(old, "inbox_skipped"))
		case "pages", "front_page":
			// Today's pages, then each page from the last good read that today's reads did not give.
			ps, seen := append([]any{}, b.L("extra_pages")...), map[string]bool{}
			for _, p := range maps(ps) {
				seen[p.S("page_url")] = true
			}
			for _, p := range old.Ms("extra_pages") {
				if !seen[p.S("page_url")] {
					ps = append(ps, p)
				}
			}
			b.Set("extra_pages", ps)
		case "discussions":
			b.Set("extra_discussions", orEmpty(old, "extra_discussions"))
		case "files":
			b.Set("extra_files", orEmpty(old, "extra_files"))
		default:
			b.Set(k, old.Get(k))
		}
		if st := oldStatus.Get(k); isPages(k) && !answered(st) {
			status.Set(k, st) // Canvas refused this read last time: keep the refusal, there is no list to keep
			continue
		}
		at := or(oldKept.S(k), was)
		kept = append(kept, name+"kept from "+at)
		status.Set(k, int64(200))
		b.Sub("kept_from").Set(k, at)
	}
	lines = append(kept, lines...)
	// single items inside modules: pages, quizzes, discussions, assignments, replies, attempts
	oldItems, oldMods, oldPages := map[string]*Map{}, map[any]*Map{}, map[string]*Map{}
	for _, m := range old.Ms("modules") {
		oldMods[id(m.At("id"))] = m
		for _, it := range m.Ms("items") {
			oldItems[itemKey(it)] = it
		}
	}
	for _, p := range old.Ms("extra_pages") {
		oldPages[p.S("page_url")] = p
	}
	nKept, nFrozen := 0, 0
	usable := func(o *Map) bool { return o.Len() > 0 && !temporary(o.Get("status")) }
	for _, m := range b.Ms("modules") {
		if temporary(m.Get("items_status")) {
			if o := oldMods[id(m.At("id"))]; o != nil && !temporary(o.Get("items_status")) {
				m.Set("items", orEmpty(o, "items"))
				m.Set("items_status", int64(200))
				m.Set("kept_from", keptFrom(o))
				nKept++
			} else {
				m.Set("frozen", true)
				nFrozen++
			}
			continue
		}
		items := m.L("items")
		for i, x := range items {
			it := asMap(x)
			o := oldItems[itemKey(it)]
			if temporary(it.Get("status")) {
				if usable(o) {
					url := it.Get("html_url")
					if !truthy(url) {
						url = o.Get("html_url")
					}
					items[i] = o.With("id", it.Get("id"), "html_url", url, "kept_from", keptFrom(o))
					nKept++
				} else {
					m.Set("frozen", true)
					nFrozen++
				}
				continue
			}
			for _, part := range []string{"replies", "attempts"} {
				if temporary(it.M(part).Get("status")) && usable(o.M(part)) {
					it.Set(part, o.M(part).With("kept_from", keptFrom(o.M(part))))
					nKept++
				}
			}
		}
	}
	pages := b.L("extra_pages")
	for i, x := range pages {
		p := asMap(x)
		if o := oldPages[p.S("page_url")]; temporary(p.Get("status")) && usable(o) {
			pages[i] = o.With("kept_from", keptFrom(o))
			nKept++
		}
	}
	for _, sec := range []string{"media", "files"} {
		now := b.M(sec)
		for _, k := range now.Keys() {
			if o := old.M(sec).M(k); temporary(now.M(k).Get("status")) && usable(o) {
				o = o.Copy()
				if sec == "media" {
					o.Set("kept_from", keptFrom(o))
				}
				now.Set(k, o)
				nKept++
			}
		}
	}
	tools := b.M("tools")
	for _, k := range tools.Keys() {
		if o := old.M("tools").M(k); temporary(tools.M(k).Get("status")) && o.T("host") {
			tools.Set(k, o.Copy())
		}
	}
	// A folder that another computer updated later holds newer text than this computer's last data.
	if ours, ok := parseTime(old.Get("scraped_at")); ok {
		if theirs, ok := parseTime(u.old.Get("scraped_at")); ok && theirs.After(ours) {
			keepFromNotes(u, b)
		}
	}
	nLocked := 0
	if old.Len() > 0 {
		nLocked = keepLocked(b, old, was)
	}
	keepFromNotes(u, b)
	if old.Len() > 0 && (len(kept) > 0 || nKept > 0 || nLocked > 0) {
		carryLast(b, old)
	}
	if nKept > 0 {
		lines = append(lines, str(nKept)+" item"+plural(nKept)+" did not load today: kept from "+was)
	}
	if nFrozen > 0 {
		lines = append(lines, str(nFrozen)+" module"+plural(nFrozen)+" did not load today and nothing earlier exists: their notes were left as they were")
	}
	u.incomplete, u.frozen = lines, frozen
}

// ---- text that Canvas locked later

// isLocked is true when Canvas holds the item back: it says locked, or it refuses the read. A failed read is no lock.
func isLocked(x *Map) bool {
	st := x.Get("status")
	return x.T("locked") && !temporary(st) || same(st, int64(403)) || same(st, int64(404))
}

var linkTargetRe = rx(`\]\([^)]*\)`)

// ownText is the item's own text. For a locked discussion Canvas sends the reason for the lock in place of the text
// (canvas-lms, lib/api/v1/discussion_topics.rb, read 2026-12-22). That reason is no text of the item.
func ownText(x *Map) string {
	s := strip(x.S("body_md"))
	if s == "" || !x.T("lock_explanation") {
		return s
	}
	letters := func(s string) string {
		return lower(strings.Map(func(r rune) rune {
			if r == '_' || !isWord(r) {
				return -1
			}
			return r
		}, s))
	}
	if letters(linkTargetRe.ReplaceAllString(s, "]")) == letters(unescape(tagRe.ReplaceAllString(x.S("lock_explanation"), " "))) {
		return ""
	}
	return s
}

// lockable gives every page, quiz, discussion and assessment in the data.
func lockable(b *Map) []*Map {
	var out []*Map
	for _, m := range b.Ms("modules") {
		for _, it := range m.Ms("items") {
			if t := it.S("type"); t == "Page" || t == "Quiz" || t == "Discussion" {
				out = append(out, it)
			}
		}
	}
	return append(append(append(out, b.Ms("extra_pages")...), b.Ms("extra_discussions")...), b.Ms("assignments")...)
}

// keepLocked keeps a text that easel read before Canvas locked it. Canvas then sends the item with no text, so the text,
// a discussion's replies and files, and a quiz's settings and attempts come from the last data. The item gets
// `kept_locked`, the date of that text. The saved data carries both forward through later runs.
// It returns the number of items kept today or earlier.
func keepLocked(b, old *Map, was string) int {
	type past struct {
		item *Map
		date string
	}
	since := old.M("kept_from")
	before := map[string]past{}
	remember := func(key string, x *Map, from string) {
		if _, ok := before[key]; x.T("body_md") || x.T("note_md") || !ok {
			before[key] = past{x, or(x.S("kept_locked"), or(x.S("kept_from"), or(from, was)))}
		}
	}
	for _, m := range old.Ms("modules") {
		for _, it := range m.Ms("items") {
			remember(itemKey(it), it, or(m.S("kept_from"), since.S("modules")))
		}
	}
	for _, p := range old.Ms("extra_pages") {
		remember(p.S("page_url"), p, or(since.S("pages"), since.S("front_page")))
	}
	for _, d := range old.Ms("extra_discussions") {
		remember("Discussion:"+str(d.Get("id")), d, since.S("discussions"))
	}
	refs, oldRefs := b.Sub("refs"), old.M("refs")
	n := 0
	// kept marks the item, and gives its text the links, files and videos of the last data. The text's Canvas address may
	// have changed since then.
	kept := func(x *Map, date, now, then string) {
		x.Set("kept_locked", date)
		have := map[[2]any]bool{}
		key := func(r *Map) [2]any { return [2]any{r.Get("kind"), id(r.Get("id"))} }
		for _, r := range refs.Ms(now) {
			have[key(r)] = true
		}
		all := append([]any{}, refs.L(now)...)
		for _, r := range oldRefs.Ms(then) {
			if !have[key(r)] {
				all = append(all, r)
			}
		}
		if len(all) > len(refs.L(now)) {
			refs.Set(now, all)
		}
	}
	keepItem := func(it *Map, kind, key, address string) {
		if it.T("kept_locked") { // kept with a whole section, or the saved data itself
			n++
			return
		}
		p, ok := before[key]
		if !ok || !isLocked(it) {
			return
		}
		o, took := p.item, false
		if ownText(it) == "" && ownText(o) != "" {
			it.Set("body_md", o.Get("body_md"))
			took = true
		}
		for _, f := range []string{"note_md", "attempts_note", "replies_note"} { // kept from the note itself
			if o.T(f) && ownText(it) == "" {
				it.Set(f, o.Get(f))
				took = true
			}
		}
		switch kind {
		case "Quiz":
			if !it.T("quiz") && o.T("quiz") {
				it.Set("quiz", o.Get("quiz"))
			}
			now, then := it.M("attempts"), o.M("attempts")
			if then.T("attempts") && !same(now.Get("status"), int64(200)) {
				it.Set("attempts", then.Copy())
				took = true
				break
			}
			earlier := map[any]*Map{}
			for _, a := range then.Ms("attempts") {
				earlier[id(a.Get("id"))] = a
			}
			for _, a := range now.Ms("attempts") {
				if e := earlier[id(a.Get("id"))]; e.T("questions") && !a.T("questions") && same(e.Get("attempt"), a.Get("attempt")) {
					a.Set("questions", e.Get("questions"))
					a.Set("questions_status", e.Get("questions_status"))
					took = true
				}
			}
		case "Discussion":
			if o.M("replies").T("entries") && !same(it.M("replies").Get("status"), int64(200)) {
				it.Set("replies", o.M("replies").With("kept_locked", p.date))
				took = true
			}
			for _, f := range []string{"posted_at", "author", "assignment_id", "attachments"} {
				if took && !it.T(f) && o.T(f) {
					it.Set(f, o.Get(f))
				}
			}
		}
		if took {
			kept(it, p.date, or(address, it.S("html_url")), or(address, o.S("html_url")))
			n++
		}
	}
	page := func(p *Map) string {
		return origin + "/courses/" + str(b.M("course").At("id")) + "/pages/" + str(p.Get("page_url"))
	}
	for _, m := range b.Ms("modules") {
		for _, it := range m.Ms("items") {
			switch t := it.S("type"); t {
			case "Page":
				keepItem(it, t, itemKey(it), page(it))
			case "Quiz", "Discussion":
				keepItem(it, t, itemKey(it), "")
			}
		}
	}
	for _, p := range b.Ms("extra_pages") {
		keepItem(p, "Page", p.S("page_url"), page(p))
	}
	for _, d := range b.Ms("extra_discussions") {
		keepItem(d, "Discussion", "Discussion:"+str(d.Get("id")), "")
	}
	briefs := map[any]*Map{}
	for _, a := range old.Ms("assignments") {
		briefs[id(a.At("id"))] = a
	}
	for _, a := range b.Ms("assignments") {
		o := briefs[id(a.At("id"))]
		if a.T("kept_locked") {
			n++
		} else if a.T("locked") && strip(a.S("description_md")) == "" && strip(o.S("description_md")) != "" {
			a.Set("description_md", o.Get("description_md"))
			kept(a, or(o.S("kept_locked"), or(since.S("assignments"), was)), a.S("html_url"), o.S("html_url"))
			n++
		} else if a.T("locked") && strip(a.S("description_md")) == "" && o.T("note_md") {
			a.Set("note_md", o.Get("note_md"))
			a.Set("kept_locked", or(o.S("kept_locked"), was))
			n++
		}
	}
	return n
}

var transcriptAnyRe = rx(`TRANSCRIPT:(att|obj):([\w-]+)`)

// carryLast brings along what a kept text points at. The browser did not read the text today, so it read none of its
// files, videos and tool links either. Their details come from the same last data: the notes keep their local file links,
// transcripts and tool names, and the coverage list keeps their rows.
func carryLast(b, old *Map) {
	refs, by := b.Sub("refs"), b.M("coverage").M("by")
	for _, a := range old.M("refs").Keys() {
		if !by.Has(a) && !refs.Has(a) { // the Canvas address of every text read today is in one of the two
			refs.Set(a, old.M("refs").Get(a))
		}
	}
	texts := newMap()
	for _, k := range b.Keys() {
		if k != "files" && k != "media" && k != "tools" && k != "stamps" && k != "coverage" {
			texts.Set(k, b.Get(k))
		}
	}
	flat := toJSON(texts, -1, false)
	seen, fids := map[string]bool{}, []string{}
	add := func(v any) {
		if s := str(v); !seen[s] {
			seen[s] = true
			fids = append(fids, s)
		}
	}
	for _, m := range filePlaceRe.FindAllStringSubmatch(flat, -1) {
		add(m[1])
	}
	var visit func(v any)
	visit = func(v any) {
		for _, x := range asList(v) {
			visit(x)
		}
		m := asMap(v)
		for _, k := range m.Keys() {
			x := m.Get(k)
			l, isList := x.([]any)
			switch {
			case isList && (k == "attachments" || k == "files" || k == "extra_files"):
				for _, f := range l {
					if _, ok := f.(string); ok || isInt(f) {
						add(f)
					}
				}
			case k == "file_id" && truthy(x):
				add(x)
			default:
				visit(x)
			}
		}
	}
	visit(texts)
	files, oldFiles := b.Sub("files"), old.M("files")
	for _, f := range fids {
		if oldFiles.Has(f) && (!files.Has(f) || temporary(files.M(f).Get("status"))) {
			files.Set(f, oldFiles.M(f).Copy())
		}
	}
	media, oldMedia := b.Sub("media"), old.M("media")
	for _, m := range transcriptAnyRe.FindAllStringSubmatch(flat, -1) {
		if k := m[1] + ":" + m[2]; !media.Has(k) && oldMedia.Has(k) {
			media.Set(k, oldMedia.M(k).Copy())
		}
	}
	tools, oldTools := b.Sub("tools"), old.M("tools")
	for _, k := range oldTools.Keys() {
		if !tools.Has(k) && strings.Contains(flat, k) {
			tools.Set(k, oldTools.M(k).Copy())
		}
	}
}

// ---- planning a unit when its data arrives

var courseCodeRe = rx(`^[A-Z]{2,5}\d{3,5}[^` + spaceSet + `]*\s*`)

// plan turns the Canvas data into notes and file plans. It returns the ids of the files to download and the keys of the
// marked files to open in the document viewer. It writes nothing except the unit folder of a new unit.
func (u *Unit) planUnit(b *Map) (need, keys []string) {
	u.rawStatus = b.M("api_status").Copy()
	u.pickUp()
	reuseLast(u, b)
	keepPrevious(u, b)
	u.bundle = b
	if u.Target == "" {
		u.Target = filepath.Join(u.Root, u.Code+" "+cleanName(courseCodeRe.ReplaceAllString(str(b.M("course").At("name")), "")))
		mkdir(u.Target)
		u.full = true
	}
	checkIdentity(u, b)
	// What the next run starts from: this run's data with the reused texts and the kept sections filled in.
	u.bundleJSON = toJSON(b, -1, false)
	P := newPlanner(u, b)
	P.build()
	P.assignPaths()
	P.planFiles()
	P.planTranscripts()
	u.plan = P
	u.before = snapshot(P.userPaths())
	u.viewerKeys = P.viewerKeys(b.Ms("feedback_candidates"))
	return P.need(), u.viewerKeys
}

// ---- annotated feedback from the document viewer

// applyFeedback saves marked-up PDFs and annotation text from the viewer step, then writes the affected assessment notes again.
func applyFeedback(units []*Unit, data *Map) {
	owner := map[string]*Unit{}
	for _, u := range units {
		u.feedbackFor = map[any]bool{}
		for _, k := range u.viewerKeys {
			owner[k] = u
		}
	}
	for _, r := range data.Ms("results") {
		if u := owner[r.S("key")]; u != nil && u.plan != nil {
			u.plan.applyOne(r)
		}
	}
	for _, u := range units {
		if len(u.feedbackFor) == 0 {
			continue
		}
		for _, n := range u.plan.notes {
			if n.asg != nil && u.feedbackFor[n.asg] {
				n.secs = u.plan.assessment(u.plan.asg[n.asg])
			}
		}
		u.finalize(true)
	}
}

func (P *Planner) applyOne(r *Map) {
	u, res, key := P.u, P.u.result, r.S("key")
	subID, fid, _ := strings.Cut(key, "-")
	var a *Map
	for _, x := range u.bundle.Ms("assignments") {
		if str(x.M("submission").Get("id")) == subID {
			a = x
			break
		}
	}
	if a == nil {
		return
	}
	var cand *Map
	for _, c := range u.bundle.Ms("feedback_candidates") {
		if c.S("key") == key {
			cand = c
			break
		}
	}
	name, status := str(a.At("name")), r.Get("status")
	entry := P.feedback.M(key).Copy()
	worked := status == "ok" || status == "no annotations"
	entry.Set("attempted_at", fmtMoment(Now))
	entry.Set("status", status)
	if worked {
		// A check that worked replaces the record. A failed one keeps the annotations and PDF from the last good check.
		entry.Set("checked_at", fmtMoment(Now))
		entry.Set("graded_at", cand.Get("graded_at"))
		entry.Set("posted_at", cand.Get("posted_at"))
		entry.Set("annotations", orEmpty(r, "annotations"))
	}
	if r.T("pdf") {
		folder := cleanName(name)
		if n := P.asgNote[id(a.At("id"))]; n != nil {
			folder = stem(n.path)
		}
		folder = filepath.Join(P.T, "Files", folder, "Feedback")
		s, _ := splitExt(cleanFileName(or(u.bundle.M("files").M(fid).S("display_name"), "file "+fid)))
		dest := filepath.Join(folder, s+" (annotated).pdf")
		blob, err := base64.StdEncoding.DecodeString(r.S("pdf"))
		if err != nil {
			fail("Error", "the marked-up PDF for %s arrived damaged", name)
		}
		prev, was := entry.S("pdf"), entry.S("pdf_sha")
		if exists(dest) && (prev == "" || filepath.Join(P.T, filepath.FromSlash(prev)) != dest || was != "" && fileSHA(dest) != was) {
			dest = filepath.Join(folder, s+" (annotated "+today()+").pdf")
		}
		entry.Set("pdf", rel(P.T, dest))
		entry.Set("pdf_sha", hexSum(blob))
		u.noteDown("feedback", newMap("key", key, "entry", entry))
		writeBytes(dest, blob)
		res.feedbackSaved = append(res.feedbackSaved, shortTitle(name))
	} else if !worked {
		res.feedbackProblems = append(res.feedbackProblems, name+": "+str(status))
		then := "will be tried again"
		if entry.T("annotations") || entry.T("pdf") {
			then = "the last good copy is kept"
		}
		u.incomplete = append(u.incomplete, "annotated feedback for "+shortTitle(name)+" ("+str(status)+"): "+then)
	}
	P.feedback.Set(key, entry)
	u.feedbackFor[id(a.At("id"))] = true
}
