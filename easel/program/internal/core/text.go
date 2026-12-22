package core

import (
	"html"
	"math"
	"os"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

// ---- text rules that decide bytes in a note

const (
	spaceSet = `\t-\r\x1c-\x20\x{85}\x{a0}\x{1680}\x{2000}-\x{200a}\x{2028}\x{2029}\x{202f}\x{205f}\x{3000}`
	wordSet  = `\p{L}\p{N}_`
	digitSet = `\p{Nd}`
)

// rx compiles a pattern in which \s, \w and \d cover every script. In Go's own patterns they cover ASCII only,
// and Canvas pages are full of non-breaking spaces and accented names.
func rx(p string) *regexp.Regexp {
	var b strings.Builder
	in := false
	for i := 0; i < len(p); i++ {
		c := p[i]
		if c == '\\' && i+1 < len(p) {
			i++
			set, not := "", false
			switch p[i] {
			case 's':
				set = spaceSet
			case 'S':
				set, not = spaceSet, true
			case 'w':
				set = wordSet
			case 'd':
				set = digitSet
			case 'D':
				set, not = digitSet, true
			}
			switch {
			case set == "":
				b.WriteString(p[i-1 : i+1])
			case in && not:
				panic("rx: a negated set inside a set: " + p)
			case in:
				b.WriteString(set)
			case not:
				b.WriteString("[^" + set + "]")
			default:
				b.WriteString("[" + set + "]")
			}
			continue
		}
		if c == '[' && !in {
			in = true
		} else if c == ']' && in {
			in = false
		}
		b.WriteByte(c)
	}
	return regexp.MustCompile(b.String())
}

// sub replaces each match with what f makes of its groups.
func sub(re *regexp.Regexp, s string, f func(g []string) string) string {
	all := re.FindAllStringSubmatchIndex(s, -1)
	if all == nil {
		return s
	}
	var b strings.Builder
	at := 0
	for _, m := range all {
		b.WriteString(s[at:m[0]])
		b.WriteString(f(groups(s, m)))
		at = m[1]
	}
	b.WriteString(s[at:])
	return b.String()
}

func groups(s string, m []int) []string {
	g := make([]string, len(m)/2)
	for i := range g {
		if m[2*i] >= 0 {
			g[i] = s[m[2*i]:m[2*i+1]]
		}
	}
	return g
}

func isSpace(r rune) bool {
	return r == ' ' || r >= '\t' && r <= '\r' || r >= 0x1c && r <= 0x1f || r > 0x7f && unicode.IsSpace(r)
}

func isWord(r rune) bool { return r == '_' || unicode.IsLetter(r) || unicode.IsNumber(r) }

func strip(s string) string  { return strings.TrimFunc(s, isSpace) }
func rstrip(s string) string { return strings.TrimRightFunc(s, isSpace) }

func lower(s string) string {
	if !strings.ContainsAny(s, "İΣ") {
		return strings.ToLower(s)
	}
	rs := []rune(s)
	var b strings.Builder
	for i, r := range rs {
		switch {
		case r == 'İ':
			b.WriteString("i̇")
		case r == 'Σ' && i > 0 && unicode.IsLetter(rs[i-1]) && (i+1 == len(rs) || !unicode.IsLetter(rs[i+1])):
			b.WriteRune('ς')
		default:
			b.WriteRune(unicode.ToLower(r))
		}
	}
	return b.String()
}

func upper(s string) string { return strings.ToUpper(s) }

func title(s string) string {
	prev := false
	return strings.Map(func(r rune) rune {
		cased := unicode.IsUpper(r) || unicode.IsLower(r) || unicode.IsTitle(r)
		out := unicode.ToTitle(r)
		if prev {
			out = unicode.ToLower(r)
		}
		prev = cased
		return out
	}, s)
}

func runeLen(s string) int { return utf8.RuneCountInString(s) }

// head gives the first n characters.
func head(s string, n int) string {
	for i := range s {
		if n == 0 {
			return s[:i]
		}
		n--
	}
	return s
}

func first(l []string, n int) []string { return l[:min(n, len(l))] }

func or(s, other string) string {
	if s == "" {
		return other
	}
	return s
}

func when(ok bool, s string) string {
	if ok {
		return s
	}
	return ""
}

// plural gives "s" for every count except one.
func plural(n int) string { return when(n != 1, "s") }

func unixLines(s string) string {
	return strings.ReplaceAll(strings.ReplaceAll(s, "\r\n", "\n"), "\r", "\n")
}

// comma writes a whole number with thousands separators.
func comma(n int) string {
	s := strconv.Itoa(n)
	for i := len(s) - 3; i > 0 && s[i-1] != '-'; i -= 3 {
		s = s[:i] + "," + s[i:]
	}
	return s
}

func fixed(x float64, places int) string { return strconv.FormatFloat(x, 'f', places, 64) }

// general writes a number with six significant digits, as C's %g does.
func general(x float64) string {
	if math.IsInf(x, 0) || math.IsNaN(x) {
		return floatText(x)
	}
	s := strconv.FormatFloat(x, 'e', 5, 64)
	exp, _ := strconv.Atoi(s[strings.IndexByte(s, 'e')+1:])
	if exp < -4 || exp >= 6 {
		m, e, _ := strings.Cut(s, "e")
		return strings.TrimRight(strings.TrimRight(m, "0"), ".") + "e" + e
	}
	s = strconv.FormatFloat(x, 'f', 5-exp, 64)
	if strings.Contains(s, ".") {
		s = strings.TrimRight(strings.TrimRight(s, "0"), ".")
	}
	return s
}

// decode reads UTF-8 text and puts one replacement character in place of each broken piece.
func decode(b []byte) string {
	if utf8.Valid(b) {
		return string(b)
	}
	var out strings.Builder
	for len(b) > 0 {
		r, n := utf8.DecodeRune(b)
		if r != utf8.RuneError || n > 1 {
			out.Write(b[:n])
			b = b[n:]
			continue
		}
		out.WriteRune(utf8.RuneError)
		b = b[brokenLen(b):]
	}
	return out.String()
}

// brokenLen is the length of the longest start of a character that breaks off at b.
func brokenLen(b []byte) int {
	lo, hi, need := byte(0x80), byte(0xbf), 0
	switch c := b[0]; {
	case c >= 0xc2 && c <= 0xdf:
		need = 1
	case c >= 0xe0 && c <= 0xef:
		need = 2
		if c == 0xe0 {
			lo = 0xa0
		} else if c == 0xed {
			hi = 0x9f
		}
	case c >= 0xf0 && c <= 0xf4:
		need = 3
		if c == 0xf0 {
			lo = 0x90
		} else if c == 0xf4 {
			hi = 0x8f
		}
	}
	n := 1
	for ; n <= need && n < len(b) && b[n] >= lo && b[n] <= hi; n++ {
		lo, hi = 0x80, 0xbf
	}
	return n
}

var entityRe = regexp.MustCompile(`&#(?:[0-9]+|[xX][0-9a-fA-F]+);?`)

// unescape turns HTML entities into text.
func unescape(s string) string {
	if !strings.Contains(s, "&") {
		return s
	}
	const mark = "\x00#"
	s = entityRe.ReplaceAllStringFunc(s, func(m string) string {
		t, base := strings.TrimSuffix(m[2:], ";"), 10
		if t[0] == 'x' || t[0] == 'X' {
			t, base = t[1:], 16
		}
		n, err := strconv.ParseUint(t, base, 32)
		switch {
		case err != nil || n > 0x10ffff || n >= 0xd800 && n <= 0xdfff || n == 0:
			return "\ufffd"
		case n == 0x0d:
			return "\r"
		case n >= 0x80 && n <= 0x9f:
			return html.UnescapeString("&#" + strconv.FormatUint(n, 10) + ";")
		case n < 0x20 && n != '\t' && n != '\n' && n != '\f', n == 0x7f, n >= 0xfdd0 && n <= 0xfdef, n&0xfffe == 0xfffe:
			return ""
		case n == '&':
			return mark
		}
		return string(rune(n))
	})
	return strings.ReplaceAll(html.UnescapeString(s), mark, "&")
}

const hexDigits = "0123456789ABCDEF"

func quote(s, safe string) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.IndexByte("_.-~", c) >= 0 || strings.IndexByte(safe, c) >= 0 {
			b.WriteByte(c)
		} else {
			b.WriteByte('%')
			b.WriteByte(hexDigits[c>>4])
			b.WriteByte(hexDigits[c&15])
		}
	}
	return b.String()
}

func unhex(c byte) int {
	switch {
	case c >= '0' && c <= '9':
		return int(c - '0')
	case c >= 'a' && c <= 'f':
		return int(c-'a') + 10
	case c >= 'A' && c <= 'F':
		return int(c-'A') + 10
	}
	return -1
}

func unquote(s string) string {
	if !strings.Contains(s, "%") {
		return s
	}
	b := make([]byte, 0, len(s))
	for i := 0; i < len(s); i++ {
		if s[i] == '%' && i+2 < len(s) && unhex(s[i+1]) >= 0 && unhex(s[i+2]) >= 0 {
			b = append(b, byte(unhex(s[i+1])<<4|unhex(s[i+2])))
			i += 2
		} else {
			b = append(b, s[i])
		}
	}
	return decode(b)
}

// address is the part of a web address that easel uses. net/url refuses addresses that Canvas pages hold.
type address struct{ scheme, netloc, path, query string }

func parseURL(s string) (a address, ok bool) {
	s = strings.TrimLeftFunc(s, func(r rune) bool { return r <= 0x20 })
	s = strings.NewReplacer("\t", "", "\r", "", "\n", "").Replace(s)
	if i := strings.IndexByte(s, ':'); i > 0 && (s[0]|0x20) >= 'a' && (s[0]|0x20) <= 'z' {
		good := true
		for _, c := range []byte(s[:i]) {
			good = good && ((c|0x20) >= 'a' && (c|0x20) <= 'z' || c >= '0' && c <= '9' || strings.IndexByte("+-.", c) >= 0)
		}
		if good {
			a.scheme, s = strings.ToLower(s[:i]), s[i+1:]
		}
	}
	if strings.HasPrefix(s, "//") {
		s = s[2:]
		end := strings.IndexAny(s, "/?#")
		if end < 0 {
			end = len(s)
		}
		a.netloc, s = s[:end], s[end:]
		if strings.Contains(a.netloc, "[") != strings.Contains(a.netloc, "]") {
			return a, false
		}
	}
	s, _, _ = strings.Cut(s, "#")
	a.path, a.query, _ = strings.Cut(s, "?")
	return a, true
}

func (a address) hostname() string {
	h := a.netloc[strings.LastIndexByte(a.netloc, '@')+1:]
	if _, in, ok := strings.Cut(h, "["); ok {
		h, _, _ = strings.Cut(in, "]")
	} else {
		h, _, _ = strings.Cut(h, ":")
	}
	return lower(h)
}

// queryValue gives the first value of a name in the query, or "".
func (a address) queryValue(name string) string {
	for _, part := range strings.Split(a.query, "&") {
		k, v, ok := strings.Cut(part, "=")
		if ok && v != "" && unquote(strings.ReplaceAll(k, "+", " ")) == name {
			return unquote(strings.ReplaceAll(v, "+", " "))
		}
	}
	return ""
}

func hostOf(url string) string {
	a, _ := parseURL(url)
	return lower(a.netloc)
}

// ---- names and numbers

const maxBytes = 100 * 1024 * 1024

var (
	managed    = []string{"1 Course Info", "2 Assessments", "3 Weeks", "Files"}
	indexNames = []string{"INDEX.md", "easel INDEX.md"}
	ownedFM    = set("easel", "unit", "week", "kind", "canvas", "due", "points", "status", "score", "grade", "submitted",
		"graded", "weight", "group", "updated", "sections", "term", "estimate", "band", "source_folder", "pages", "scraped")

	unitPrefix = rx(`^\s*[A-Z]{2,5}\d{3,5}[A-Z]?(?:_\d\w*)?\s*[:\-–|_]?\s*`)
	tagRe      = rx(`<[^>]+>`)
	spacesRe   = rx(`\s+`)
	badNameRe  = rx(`[*?"<>|#^\[\]\x00-\x1f]`)
	digitsRe   = rx(`\d+`)
	wordRe     = rx(`\w+`)
	winReserve = func() map[string]bool {
		m := set("CON", "PRN", "AUX", "NUL")
		for i := '1'; i <= '9'; i++ {
			m["COM"+string(i)], m["LPT"+string(i)] = true, true
		}
		return m
	}()
)

func set(xs ...string) map[string]bool {
	m := map[string]bool{}
	for _, x := range xs {
		m[x] = true
	}
	return m
}

func has(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func sorted(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func noTags(s string) string   { return tagRe.ReplaceAllString(s, "") }
func oneSpace(s string) string { return spacesRe.ReplaceAllString(s, " ") }

func cleanName(s string) string {
	s = strings.NewReplacer(":", " -", "/", "-", `\`, "-").Replace(strip(s))
	s = strings.Trim(oneSpace(badNameRe.ReplaceAllString(s, "")), " .-")
	if winReserve[upper(s)] {
		s += " note"
	}
	return or(s, "Untitled")
}

// shortName keeps file names readable: it cuts a long title at a word. The heading keeps the full title.
func shortName(title string) string {
	const limit = 70
	if runeLen(title) <= limit {
		return title
	}
	h := head(title, limit)
	cut := h
	if from := len(head(h, 12)); strings.Contains(h[from:], " - ") {
		cut = h[:from+strings.LastIndex(h[from:], " - ")]
	} else if i := strings.LastIndexByte(h, ' '); i >= 0 {
		cut = h[:i]
	}
	return or(strings.TrimRight(cut, " ,-–("), h)
}

// norm keeps the ASCII letters and digits of a name, to compare two names.
func norm(s string) string {
	return strings.Map(func(r rune) rune {
		if r >= 'a' && r <= 'z' || r >= '0' && r <= '9' {
			return r
		}
		return -1
	}, lower(s))
}

func splitExt(name string) (string, string) {
	base := name[strings.LastIndexByte(name, '/')+1:]
	i := strings.LastIndexByte(base, '.')
	if i <= 0 || strings.Trim(base[:i], ".") == "" {
		return name, ""
	}
	cut := len(name) - len(base) + i
	return name[:cut], name[cut:]
}

var badExtRe = rx(`[^\w.]`)

func cleanFileName(name string) string {
	base, ext := splitExt(or(name, "file"))
	return cleanName(base) + head(badExtRe.ReplaceAllString(ext, ""), 12)
}

// pts writes points: 15 for 15.0, and at most six significant digits.
func pts(v any) string {
	if isNum(v) {
		return general(num(v))
	}
	if v == nil {
		return ""
	}
	return str(v)
}

func pct(x float64) string {
	return strings.TrimRight(strings.TrimRight(fixed(x*100, 1), "0"), ".") + "%"
}

func countWords(s string) int { return len(wordRe.FindAllStringIndex(s, -1)) }

var breakRe = rx(`\s*\n\s*`)

// cell makes a text safe inside a table cell.
func cell(v any) string {
	return strings.ReplaceAll(breakRe.ReplaceAllString(strip(text(v)), "<br>"), "|", `\|`)
}

var brackets = strings.NewReplacer("[", "(", "]", ")")

// label is link text with no square brackets, so the link stays one link.
func label(v any) string { return brackets.Replace(cell(v)) }

// quoted puts a text inside a callout: each new line gets the mark.
func quoted(s string) string { return strings.ReplaceAll(s, "\n", "\n> ") }

// ---- time

// Now is the time of the run. Every date in a note counts from it.
var Now = startTime()

func startTime() time.Time {
	if t, err := time.Parse(time.RFC3339Nano, os.Getenv("EASEL_TEST_NOW")); err == nil {
		return t.In(time.Local)
	}
	return time.Now()
}

func today() string { return Now.Format("2006-01-02") }

// clock is the time at this moment. A test that sets the time of the run stops the clock too.
func clock() time.Time {
	if os.Getenv("EASEL_TEST_NOW") != "" {
		return Now
	}
	return time.Now()
}

var isoRe = regexp.MustCompile(`^(\d{4})-?(\d\d)-?(\d\d)(?:.(\d\d)(?::?(\d\d)(?::?(\d\d)(?:[.,](\d+))?)?)?(?:([+-])(\d\d):?(\d\d)(?::?(\d\d)(?:\.\d+)?)?)?)?$`)

// parseTime reads a Canvas time in this computer's time zone.
func parseTime(v any) (time.Time, bool) {
	if !truthy(v) {
		return time.Time{}, false
	}
	m := isoRe.FindStringSubmatch(strings.ReplaceAll(str(v), "Z", "+00:00"))
	if m == nil {
		return time.Time{}, false
	}
	n := func(i int) int { x, _ := strconv.Atoi(m[i]); return x }
	zone := time.Local
	if m[8] != "" {
		off := n(9)*3600 + n(10)*60 + n(11)
		if m[8] == "-" {
			off = -off
		}
		zone = time.FixedZone("", off)
	}
	nano, _ := strconv.Atoi((m[7] + "000000")[:6])
	t := time.Date(n(1), time.Month(n(2)), n(3), n(4), n(5), n(6), nano*1000, zone)
	if t.Day() != n(3) || int(t.Month()) != n(2) || n(4) > 23 || n(5) > 59 || n(6) > 59 || n(1) == 0 {
		return time.Time{}, false
	}
	return t.In(time.Local), true
}

func zoneName(t time.Time) string {
	name, _ := t.Zone()
	if name == "" || strings.Contains(name, " ") || len(name) > 5 || runtime.GOOS == "windows" {
		return "UTC" + t.Format("-07:00") // Windows has long names only, such as "E. Australia Standard Time"
	}
	return name
}

// fmtTime gives "2026-09-15 23:59 AEST". A text that is no time comes back as it is.
func fmtTime(v any) any {
	if t, ok := parseTime(v); ok {
		return t.Format("2006-01-02 15:04 ") + zoneName(t)
	}
	if truthy(v) {
		return v
	}
	return nil
}

// fmtDay gives "Mon 15 Sep 2026, 23:59", or "" when there is no time.
func fmtDay(v any) string {
	if t, ok := parseTime(v); ok {
		return t.Format("Mon 2 Jan 2006, 15:04")
	}
	return ""
}

// dayText is fmtDay for a sentence that needs a word there.
func dayText(v any) string { return or(fmtDay(v), "None") }

func fmtDate(v any) string {
	if t, ok := parseTime(v); ok {
		return t.Format("2 Jan 2006")
	}
	return ""
}

// fmtMoment is a time in the form that the records use: 2026-12-22T15:30:00.123456+10:00.
func fmtMoment(t time.Time) string {
	if t.Nanosecond()/1000 == 0 {
		return t.Format("2006-01-02T15:04:05-07:00")
	}
	return t.Format("2006-01-02T15:04:05.000000-07:00")
}
