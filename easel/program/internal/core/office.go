package core

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

// The text of PowerPoint and Word files. Both are zip files that hold XML.

const (
	nsA   = "http://schemas.openxmlformats.org/drawingml/2006/main"
	nsP   = "http://schemas.openxmlformats.org/presentationml/2006/main"
	nsR   = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
	nsRel = "http://schemas.openxmlformats.org/package/2006/relationships"
	nsW   = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
)

type element struct {
	name  xml.Name
	attrs map[xml.Name]string
	text  string // before the first child
	kids  []*element
}

// usedAttrs are the attributes that easel reads. The others are not kept: a deck has hundreds of thousands.
var usedAttrs = map[string]bool{"Id": true, "Target": true, "id": true, "val": true}

func (e *element) set(n xml.Name, v string) {
	if e.attrs == nil {
		e.attrs = map[xml.Name]string{}
	}
	e.attrs[n] = v
}

func (e *element) is(ns, name string) bool { return e.name.Local == name && e.name.Space == ns }

// each visits the element and everything in it, in order.
func (e *element) each(f func(*element)) {
	f(e)
	for _, k := range e.kids {
		k.each(f)
	}
}

func (e *element) all(ns, name string) []*element {
	var out []*element
	e.each(func(x *element) {
		if x.is(ns, name) {
			out = append(out, x)
		}
	})
	return out
}

func (e *element) children(ns, name string) []*element {
	var out []*element
	for _, k := range e.kids {
		if k.is(ns, name) {
			out = append(out, k)
		}
	}
	return out
}

// find follows a path of child names to the first element there, or nil.
func (e *element) find(ns string, path ...string) *element {
	if len(path) == 0 {
		return e
	}
	for _, k := range e.children(ns, path[0]) {
		if x := k.find(ns, path[1:]...); x != nil {
			return x
		}
	}
	return nil
}

func parseXML(b []byte) *element {
	if e, ok := quickXML(b); ok {
		return e
	}
	return slowXML(b)
}

func slowXML(b []byte) *element {
	d := xml.NewDecoder(bytes.NewReader(b))
	d.CharsetReader = func(_ string, r io.Reader) (io.Reader, error) { return r, nil }
	var root *element
	var open []*element
	for {
		t, err := d.Token()
		if err == io.EOF && root != nil && len(open) == 0 {
			return root
		}
		if err != nil {
			var bad *xml.SyntaxError
			if errors.As(err, &bad) {
				fail("ParseError", "%s: line %d, column 0", bad.Msg, bad.Line)
			}
			fail("ParseError", "no element found: line 1, column 0")
		}
		switch t := t.(type) {
		case xml.StartElement:
			e := &element{name: t.Name}
			for _, a := range t.Attr {
				if usedAttrs[a.Name.Local] && a.Name.Space != "xmlns" {
					e.set(a.Name, a.Value)
				}
			}
			if len(open) > 0 {
				up := open[len(open)-1]
				up.kids = append(up.kids, e)
			} else if root == nil {
				root = e
			} else {
				fail("ParseError", "junk after document element: line 1, column 0")
			}
			open = append(open, e)
		case xml.EndElement:
			open = open[:len(open)-1]
		case xml.CharData:
			if len(open) > 0 {
				if e := open[len(open)-1]; len(e.kids) == 0 {
					e.text += string(t)
				}
			}
		}
	}
}

// office is an open PowerPoint or Word file.
type office map[string]*zip.File

func openOffice(b []byte) (office, []string) {
	z, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		fail("BadZipFile", "File is not a zip file")
	}
	o, names := office{}, []string{}
	for _, f := range z.File {
		o[f.Name] = f
		names = append(names, f.Name)
	}
	return o, names
}

func (o office) read(name string) []byte {
	f := o[name]
	if f == nil {
		fail("KeyError", "\"There is no item named '%s' in the archive\"", name)
	}
	if f.Flags&1 != 0 {
		fail("RuntimeError", "File '%s' is encrypted, password required for extraction", name)
	}
	r, err := f.Open()
	if err == nil {
		defer r.Close()
		var b []byte
		if b, err = io.ReadAll(r); err == nil {
			return b
		}
	}
	if errors.Is(err, zip.ErrChecksum) {
		fail("BadZipFile", "Bad CRC-32 for file '%s'", name)
	}
	fail("BadZipFile", "%s", err)
	return nil
}

// try reads one part. It gives nil for a part that is missing or holds broken XML.
func (o office) try(name string) *element {
	var e *element
	err := guard(func() { e = parseXML(o.read(name)) })
	if f, ok := err.(Failure); ok && f.Kind != "KeyError" && f.Kind != "ParseError" {
		panic(f)
	}
	return e
}

// links gives the targets of a part's relationships by id.
func (o office) links(name string) *Map {
	m := newMap()
	if e := o.try(name); e != nil {
		for _, r := range e.children(nsRel, "Relationship") {
			m.Set(r.attrs[xml.Name{Local: "Id"}], r.attrs[xml.Name{Local: "Target"}])
		}
	}
	return m
}

var (
	blanksRe      = rx(`[ \t]+`)
	bareNumberRe  = rx(`^\d{1,3}\z`)
	slideRe       = rx(`^ppt/slides/slide\d+\.xml\z`)
	slideNameRe   = rx(`slides/(slide\d+\.xml)\z`)
	wordHeadingRe = rx(`(?i)^(?:Heading|Title)(\d?)`)
)

// paragraphsOf gives the paragraphs of one shape or cell. A line break inside a paragraph starts a new line.
func paragraphsOf(e *element, ns string) []string {
	var out []string
	for _, p := range e.all(ns, "p") {
		var b strings.Builder
		p.each(func(x *element) {
			if x.is(ns, "t") {
				b.WriteString(x.text)
			} else if x.is(ns, "br") {
				b.WriteByte('\n')
			}
		})
		lines := strings.Split(b.String(), "\n")
		for i, l := range lines {
			lines[i] = strip(blanksRe.ReplaceAllString(l, " "))
		}
		t := strip(blankLinesRe.ReplaceAllString(strings.Join(lines, "\n"), "\n"))
		if t != "" && !bareNumberRe.MatchString(t) { // a bare number is the slide number in the footer
			out = append(out, t)
		}
	}
	return out
}

const headingLimit = 80

// slideTitle is a slide heading of at most 80 characters. A longer line ends after its last whole word, with "…".
func slideTitle(t string) string {
	if runeLen(t) <= headingLimit {
		return t
	}
	cut := head(t, headingLimit-1)
	if strings.IndexFunc(t[len(cut):], isSpace) != 0 && strings.Contains(cut, " ") {
		cut = cut[:strings.LastIndexByte(cut, ' ')]
	}
	return or(strings.TrimRight(cut, " .,;:"), cut) + "…"
}

// tableRow writes one row of a Markdown table.
func tableRow(cells []string) string { return "| " + strings.Join(cells, " | ") + " |" }

// slidesText is a PowerPoint deck as Markdown: one heading per slide, the slide's text, then its speaker notes.
func slidesText(b []byte) (string, int, int) {
	o, names := openOffice(b)
	pres := parseXML(o.read("ppt/presentation.xml"))
	links := o.links("ppt/_rels/presentation.xml.rels")
	var order []string
	for _, s := range pres.all(nsP, "sldId") {
		if t := links.S(s.attrs[xml.Name{Space: nsR, Local: "id"}]); strings.HasPrefix(t, "/") {
			order = append(order, strings.TrimLeft(t, "/"))
		} else if t != "" {
			order = append(order, "ppt/"+strings.Replace(t, "ppt/", "", 1))
		}
	}
	if len(order) == 0 {
		for _, n := range names {
			if slideRe.MatchString(n) {
				order = append(order, n)
			}
		}
		number := func(s string) int {
			n, _ := strconv.Atoi(digitsRe.FindString(s[strings.LastIndexByte(s, '/'):]))
			return n
		}
		sort.SliceStable(order, func(i, j int) bool { return number(order[i]) < number(order[j]) })
	}
	var parts []string
	words := 0
	for i, name := range order {
		h := "## Slide " + str(i+1)
		slide := o.try(name)
		if slide == nil {
			parts = append(parts, h+"\n\n*Unreadable slide.*")
			continue
		}
		var body, tables, notes []string
		for _, s := range slide.all(nsP, "sp") {
			if ps := paragraphsOf(s, nsA); len(ps) > 0 {
				body = append(body, strings.Join(ps, "\n"))
			}
		}
		for _, t := range slide.all(nsA, "tbl") {
			if s := slideTable(t); s != "" {
				tables = append(tables, s)
			}
		}
		title := "" // the title comes from a text shape, never from a table
		if len(body) > 0 {
			title, _, _ = strings.Cut(body[0], "\n")
			h += ": " + slideTitle(title)
		}
		whole := runeLen(title) <= headingLimit // a longer first line stays in full under its cut heading
		if len(body) > 0 && title == body[0] && whole {
			body = body[1:]
		}
		links := o.links(slideNameRe.ReplaceAllString(name, "slides/_rels/${1}.rels"))
		for _, k := range links.Keys() {
			if t := links.S(k); strings.Contains(t, "notesSlide") {
				notes = nil
				if e := o.try("ppt/notesSlides/" + t[strings.LastIndexByte(t, '/')+1:]); e != nil {
					notes = paragraphsOf(e, nsA)
				}
			}
		}
		text := strings.Join(append(body, tables...), "\n\n")
		if len(notes) > 0 {
			text += when(text != "", "\n\n") + "**Speaker notes**\n\n" + strings.Join(notes, "\n\n")
		}
		parts = append(parts, h+when(text != "", "\n\n"+text))
		words += countWords(text)
		if whole {
			words += countWords(title)
		}
	}
	return strings.Join(parts, "\n\n") + "\n", len(order), words
}

// slideTable writes one Markdown table. The first row is the header row.
func slideTable(t *element) string {
	var rows [][]string
	n := 0
	for _, tr := range t.children(nsA, "tr") {
		var r []string
		for _, tc := range tr.children(nsA, "tc") {
			r = append(r, cell(strings.Join(paragraphsOf(tc, nsA), " ")))
		}
		rows = append(rows, r)
		n = max(n, len(r))
	}
	if n == 0 {
		return ""
	}
	var out []string
	for i, r := range rows {
		out = append(out, tableRow(append(r, make([]string, n-len(r))...)))
		if i == 0 {
			out = append(out, tableRow(strings.Split(strings.Repeat("---,", n-1)+"---", ",")))
		}
	}
	return strings.Join(out, "\n")
}

// documentText is a Word file as Markdown: headings, paragraphs and tables, in order.
func documentText(b []byte) (string, int, int) {
	o, _ := openOffice(b)
	body := parseXML(o.read("word/document.xml")).find(nsW, "body")
	para := func(p *element) string {
		var b strings.Builder
		for _, t := range p.all(nsW, "t") {
			b.WriteString(t.text)
		}
		t := strip(blanksRe.ReplaceAllString(b.String(), " "))
		if t == "" {
			return ""
		}
		if s := p.find(nsW, "pPr", "pStyle"); s != nil {
			if m := wordHeadingRe.FindStringSubmatch(s.attrs[xml.Name{Space: nsW, Local: "val"}]); m != nil {
				level := 1
				if m[1] != "" {
					level, _ = strconv.Atoi(m[1])
				}
				return strings.Repeat("#", min(level, 4)+1) + " " + t
			}
		}
		if p.find(nsW, "pPr", "numPr") != nil {
			return "- " + t
		}
		return t
	}
	var out []string
	if body != nil {
		for _, e := range body.kids {
			switch e.name.Local {
			case "p":
				if t := para(e); t != "" {
					out = append(out, t)
				}
			case "tbl":
				var rows []string
				for i, tr := range e.children(nsW, "tr") {
					var cells []string
					for _, tc := range tr.children(nsW, "tc") {
						var ps []string
						for _, p := range tc.children(nsW, "p") {
							ps = append(ps, strip(strings.TrimLeft(para(p), "#- ")))
						}
						cells = append(cells, cell(strip(strings.Join(ps, " "))))
					}
					rows = append(rows, tableRow(cells))
					if i == 0 {
						rows = append(rows, "| ---"+strings.Repeat(" | ---", strings.Count(rows[0], " | "))+" |")
					}
				}
				if len(rows) > 0 {
					out = append(out, strings.Join(rows, "\n"))
				}
			}
		}
	}
	text := strings.Join(out, "\n\n") + "\n"
	return text, 0, countWords(text)
}

var textKinds = map[string]string{".pptx": "slides", ".docx": "document"}

// planTexts reads each PowerPoint and Word course file after the files are in place, and plans its text file.
func (P *Planner) planTexts() {
	files := P.b.M("files")
	claimed := map[string]bool{}
	for _, f := range P.files.order {
		meta := files.M(f.fid)
		if r := meta.S("role"); r == "submission" || r == "feedback" || r == "inbox" {
			continue
		}
		src := P.localCopy(f)
		kind := textKinds[lower(suffix(src))]
		if src == "" || kind == "" || !exists(src) {
			continue
		}
		folder := filepath.Join(filepath.Dir(src), "Document text")
		if kind == "slides" {
			folder = filepath.Join(filepath.Dir(src), "Slides text")
		}
		p := &textPlan{key: f.fid, title: base(src), kind: kind, note: "Course files", path: filepath.Join(folder, stem(src)+".md")}
		if n := P.fileNote[f.fid]; n != nil {
			p.note = n.title
		}
		if claimed[lower(p.path)] {
			p.path = filepath.Join(folder, stem(src)+"-"+f.fid+".md")
		}
		claimed[lower(p.path)] = true
		P.texts.add(p)
		err := guard(func() {
			b, err := readBytes(src)
			must(err)
			if kind == "slides" {
				p.text, p.slides, p.words = slidesText(b)
			} else {
				p.text, p.slides, p.words = documentText(b)
			}
		})
		if err != nil { // a damaged or encrypted file: say so, keep the file itself
			p.missing, p.err = true, fmt.Sprintf("%s: %s", err.(Failure).Kind, head(err.Error(), 80))
			continue
		}
		if strip(p.text) == "" {
			p.missing, p.err = true, "no text in the file"
			continue
		}
		p.fm = newMap("easel", kind, "unit", P.u.Code, "file", or(meta.S("display_name"), base(src)), "canvas", P.course("/files/"+f.fid))
		if kind == "slides" {
			p.fm.Set("slides", p.slides)
		}
		p.fm.Set("words", p.words)
	}
}
