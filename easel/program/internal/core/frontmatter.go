package core

import (
	"strings"
)

const (
	myNotes     = "## My notes"
	myNotesHint = "<!-- easel keeps everything under this heading when it updates the note. -->"
)

func normalize(s string) string {
	lines := strings.Split(unixLines(s), "\n")
	for i, l := range lines {
		lines[i] = rstrip(l)
	}
	return strings.Trim(strings.Join(lines, "\n"), "\n")
}

func sha(s string) string    { return hexSum([]byte(normalize(s))) }
func rawSHA(s string) string { return hexSum([]byte(s)) }

var (
	plainValueRe = rx(`^[A-Za-z][\w .,()/+%-]*\z`)
	yamlTrapRe   = rx(`\s-|: |\s#`)
	yamlWords    = set("true", "false", "null", "yes", "no", "on", "off")
	propertyRe   = rx(`^([A-Za-z_][\w-]*)\s*:`)
)

func yamlValue(v any) string {
	if b, ok := v.(bool); ok {
		return strings.ToLower(str(b))
	}
	if isNum(v) {
		return pts(v)
	}
	s := str(v)
	if plainValueRe.MatchString(s) && !yamlWords[lower(s)] && !yamlTrapRe.MatchString(s) {
		return s
	}
	return toJSON(s, -1, false)
}

// splitFrontmatter gives the property lines of a note (nil when it has none) and its body.
func splitFrontmatter(s string) ([]string, string) {
	t := unixLines(s)
	if strings.HasPrefix(t, "---\n") {
		end := strings.Index(t[3:], "\n---\n")
		if end >= 0 {
			end += 3
		} else if strings.HasSuffix(t, "\n---") {
			end = len(t) - 4
		}
		if end > 0 {
			front := ""
			if end > 4 {
				front = t[4:end]
			}
			return strings.Split(front, "\n"), t[min(end+5, len(t)):]
		}
	}
	return nil, t
}

// property is one property with the lines that belong to it.
type property struct {
	name  string
	lines []string
}

func properties(lines []string) []property {
	var out []property
	for _, l := range lines {
		if m := propertyRe.FindStringSubmatch(l); m != nil {
			out = append(out, property{m[1], []string{l}})
		} else if len(out) > 0 {
			p := &out[len(out)-1]
			p.lines = append(p.lines, l)
		}
	}
	return out
}

// own keeps the properties that the student added.
func own(ps []property) []property {
	var out []property
	for _, p := range ps {
		if !ownedFM[p.name] {
			out = append(out, p)
		}
	}
	return out
}

// propertyValue is nil when the property is not there.
func propertyValue(lines []string, name string) any {
	for _, p := range properties(lines) {
		if p.name == name {
			_, v, _ := strings.Cut(p.lines[0], ":")
			v = strip(v)
			if strings.HasPrefix(v, `"`) {
				if x, err := parseJSON(v); err == nil {
					return x
				}
			}
			return v
		}
	}
	return nil
}

func renderFrontmatter(items *Map, user []property, updated string) string {
	var lines []string
	for _, k := range items.Keys() {
		if v := items.Get(k); v != nil && v != "" {
			lines = append(lines, k+": "+yamlValue(v))
		}
	}
	lines = append(lines, "updated: "+updated)
	for _, p := range user {
		lines = append(lines, p.lines...)
	}
	return "---\n" + strings.Join(lines, "\n") + "\n---\n\n"
}

// splitMyNotes gives easel's part of a note and the student's part. ok is false when the note has no My notes heading.
func splitMyNotes(body string) (gen, mine string, ok bool) {
	rest := ""
	switch i := strings.Index(body, "\n"+myNotes+"\n"); {
	case i >= 0:
		gen, rest = body[:i+1], body[i+1+len(myNotes):]
	case strings.HasSuffix(body, "\n"+myNotes):
		gen = body[:len(body)-len(myNotes)]
	case strings.HasPrefix(body, myNotes+"\n"):
		rest = body[len(myNotes):]
	default:
		return body, "", false
	}
	rest = strings.TrimPrefix(strings.TrimLeft(rest, "\n"), myNotesHint)
	return gen, strings.Trim(rest, "\n"), true
}

// ---- sections of a note

type section struct{ key, text string }

// sections splits easel's part of a note at each `## ` heading outside a code block. The text before the first heading
// has the key "". A heading that occurs again gets its count in its key. The texts joined give the note back.
func sections(s string) []section {
	var out []section
	seen := map[string]int{}
	key, start, pos, fence := "", 0, 0, false
	for _, line := range strings.Split(s, "\n") {
		if strings.HasPrefix(line, "```") {
			fence = !fence
		} else if !fence && strings.HasPrefix(line, "## ") {
			out = append(out, section{key, s[start:pos]})
			key, start = rstrip(line), pos
			seen[key]++
			if n := seen[key]; n > 1 {
				key += "\x00" + str(n)
			}
		}
		pos += len(line) + 1
	}
	return append(out, section{key, s[start:]})
}

var (
	// A link target: <anything>, or text with no space. Brackets in it pair up, as Markdown allows, or open only:
	// Obsidian writes "Lecture%201%20(Intro.pdf" for a file named "Lecture 1 (Intro.pdf".
	localLinkRe = rx(`(\]\()\s*(?:<([^<>]+)>|((?:[^()\s<>]|\([^()\s]*\)|\()+))(\s*\))`)
	schemeRe    = rx(`(?i)^[a-z][a-z0-9+.-]*:`)
	// The dates that easel writes relative to the day of the run, such as "(5 days ago)" after a due date.
	relativeRe = rx(`(\(|· due )(today|tomorrow|yesterday|in \d+ days|\d+ days ago)`)
)

// linkNorm cuts each link to a local file to the file's name. Obsidian rewrites links to bare file names when a folder
// moves. That is no edit by the student.
func linkNorm(s string) string {
	return sub(localLinkRe, s, func(g []string) string {
		target := or(g[2], g[3])
		if schemeRe.MatchString(target) || strings.HasPrefix(target, "#") {
			return g[0] // a web address, an email or a heading in the same note
		}
		target, _, _ = strings.Cut(target, "#")
		name := strings.TrimRight(strings.ReplaceAll(unquote(target), `\`, "/"), "/")
		return g[1] + name[strings.LastIndexByte(name, '/')+1:] + g[4]
	})
}

// editNorm is a text as easel compares it to decide whether the student edited it: link paths cut to file names, and
// easel's own relative dates, which change every day, made alike.
func editNorm(s string) string {
	s = linkNorm(s)
	var b strings.Builder
	at := 0
	for _, m := range relativeRe.FindAllStringSubmatchIndex(s, -1) {
		if after := s[m[1]:]; after == "" || after[0] == ')' || strings.IndexFunc(after, isSpace) == 0 {
			b.WriteString(s[at:m[3]] + "~")
			at = m[1]
		}
	}
	return strip(b.String() + s[at:])
}

func sectionSHA(s string) string { return sha(editNorm(s)) }

// sectionRecord holds the hash of each section under the hash of its key.
func sectionRecord(gen string) *Map {
	m := newMap()
	for _, s := range sections(gen) {
		m.Set(sha(s.key), sectionSHA(s.text))
	}
	return m
}

func sectionName(key string) string {
	if key == "" {
		return "the text before the first heading"
	}
	key, _, _ = strings.Cut(key, "\x00")
	h := strip(key[3:])
	if runeLen(h) > 60 {
		return head(h, 60) + "…"
	}
	return h
}

func sectionNames(keys []string) []string {
	out := make([]string, len(keys))
	for i, k := range keys {
		out[i] = sectionName(k)
	}
	return out
}

// mergeSections gives the new text of a note, with each section that the student changed kept byte for byte. record
// holds the hashes of what easel wrote in each section on the last run. It also gives the keys of the sections that
// the student changed, and the keys of those whose Canvas text also changed.
func mergeSections(current string, record *Map, gen string) (out string, kept, clash []string) {
	cur, fresh := sections(current), sections(gen)
	curText, newKeys := map[string]string{}, map[string]bool{}
	for _, s := range cur {
		curText[s.key] = s.text
	}
	for _, s := range fresh {
		newKeys[s.key] = true
	}
	theirs := func(k, t string) bool { return record.Get(sha(k)) != sectionSHA(t) }
	// A changed section that Canvas no longer has stays after the section before it in the note.
	const top = "\x00top"
	after, anchor := map[string][]string{}, top
	for _, s := range cur {
		if newKeys[s.key] {
			anchor = s.key
		} else if theirs(s.key, s.text) {
			after[anchor] = append(after[anchor], s.text)
			kept = append(kept, s.key)
			if record.Has(sha(s.key)) {
				clash = append(clash, s.key)
			}
		}
	}
	pieces := after[top]
	for _, s := range fresh {
		mine, here := curText[s.key]
		changed := here && theirs(s.key, mine)
		removed := !here && record.Has(sha(s.key)) // the student removed this section
		if changed {
			pieces = append(pieces, mine)
		} else if !removed {
			pieces = append(pieces, s.text)
		}
		if changed || removed {
			kept = append(kept, s.key)
			if theirs(s.key, s.text) {
				clash = append(clash, s.key)
			}
		}
		pieces = append(pieces, after[s.key]...)
	}
	if len(kept) == 0 {
		return gen, nil, nil
	}
	for _, p := range pieces {
		if out != "" && !strings.HasSuffix(out, "\n\n") {
			out += when(!strings.HasSuffix(out, "\n"), "\n") + "\n"
		}
		out += p
	}
	return strings.Trim(out, "\n") + "\n", kept, clash
}

// sectionsDiffer gives the keys of the sections in which a note and the Canvas text differ.
func sectionsDiffer(current, gen string) []string {
	hashes := func(s string) (*Map, map[string]string) {
		m, h := newMap(), map[string]string{}
		for _, x := range sections(s) {
			h[x.key] = sectionSHA(x.text)
			m.Set(x.key, h[x.key])
		}
		return m, h
	}
	cur, ch := hashes(current)
	fresh, nh := hashes(gen)
	var out []string
	for _, k := range fresh.Keys() {
		if ch[k] != nh[k] {
			out = append(out, k)
		}
	}
	for _, k := range cur.Keys() {
		if !fresh.Has(k) {
			out = append(out, k)
		}
	}
	return out
}
