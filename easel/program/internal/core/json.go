package core

import (
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode/utf16"
	"unicode/utf8"
)

// parseJSON reads JSON with its key order and its whole numbers intact. encoding/json keeps neither.
func parseJSON(s string) (v any, err error) {
	p := &jsonReader{s: s}
	err = guard(func() {
		v = p.value(0)
		p.space()
		if p.i < len(p.s) {
			p.bad("extra data")
		}
	})
	return
}

type jsonReader struct {
	s string
	i int
}

func (p *jsonReader) bad(what string) { fail("JSONDecodeError", "%s at %d", what, p.i) }

func (p *jsonReader) space() {
	for p.i < len(p.s) && strings.IndexByte(" \t\n\r", p.s[p.i]) >= 0 {
		p.i++
	}
}

func (p *jsonReader) word(w string) bool {
	if strings.HasPrefix(p.s[p.i:], w) {
		p.i += len(w)
		return true
	}
	return false
}

func (p *jsonReader) value(depth int) any {
	if depth > 10000 {
		p.bad("too deep")
	}
	p.space()
	if p.i >= len(p.s) {
		p.bad("no value")
	}
	switch c := p.s[p.i]; {
	case c == '{':
		p.i++
		m := newMap()
		p.space()
		if p.word("}") {
			return m
		}
		for {
			p.space()
			if p.i >= len(p.s) || p.s[p.i] != '"' {
				p.bad("no property name")
			}
			k := p.text()
			p.space()
			if !p.word(":") {
				p.bad("no colon")
			}
			m.Set(k, p.value(depth+1))
			p.space()
			if p.word("}") {
				return m
			}
			if !p.word(",") {
				p.bad("no comma")
			}
		}
	case c == '[':
		p.i++
		l := []any{}
		p.space()
		if p.word("]") {
			return l
		}
		for {
			l = append(l, p.value(depth+1))
			p.space()
			if p.word("]") {
				return l
			}
			if !p.word(",") {
				p.bad("no comma")
			}
		}
	case c == '"':
		return p.text()
	case p.word("true"):
		return true
	case p.word("false"):
		return false
	case p.word("null"):
		return nil
	case p.word("NaN"):
		return math.NaN()
	case p.word("Infinity"):
		return math.Inf(1)
	case p.word("-Infinity"):
		return math.Inf(-1)
	}
	return p.number()
}

func (p *jsonReader) digits() int {
	n := p.i
	for p.i < len(p.s) && p.s[p.i] >= '0' && p.s[p.i] <= '9' {
		p.i++
	}
	return p.i - n
}

func (p *jsonReader) number() any {
	start, whole := p.i, true
	p.word("-")
	if !p.word("0") && p.digits() == 0 {
		p.bad("no value")
	}
	if mark := p.i; p.word(".") {
		if p.digits() == 0 {
			p.i = mark
		} else {
			whole = false
		}
	}
	if mark := p.i; p.word("e") || p.word("E") {
		if !p.word("+") {
			p.word("-")
		}
		if p.digits() == 0 {
			p.i = mark
		} else {
			whole = false
		}
	}
	t := p.s[start:p.i]
	if whole {
		if n, err := strconv.ParseInt(t, 10, 64); err == nil {
			return n
		}
		b, _ := new(big.Int).SetString(t, 10)
		return b
	}
	f, _ := strconv.ParseFloat(t, 64)
	return f
}

func (p *jsonReader) text() string {
	p.i++
	start := p.i
	for p.i < len(p.s) && p.s[p.i] != '"' && p.s[p.i] != '\\' && p.s[p.i] >= 0x20 {
		p.i++
	}
	if p.i < len(p.s) && p.s[p.i] == '"' {
		p.i++
		return p.s[start : p.i-1]
	}
	var b strings.Builder
	b.WriteString(p.s[start:p.i])
	for {
		if p.i >= len(p.s) {
			p.bad("unterminated text")
		}
		c := p.s[p.i]
		switch {
		case c == '"':
			p.i++
			return b.String()
		case c < 0x20:
			p.bad("control character")
		case c != '\\':
			b.WriteByte(c)
			p.i++
		default:
			p.i++
			if p.i >= len(p.s) {
				p.bad("unterminated text")
			}
			e := p.s[p.i]
			p.i++
			if e == 'u' {
				r := p.hex4()
				if utf16.IsSurrogate(r) {
					// Half a character, as when a script cut a text inside an emoji, becomes the replacement character.
					mark := p.i
					if p.word(`\u`) {
						if both := utf16.DecodeRune(r, p.hex4()); both != utf8.RuneError {
							b.WriteRune(both)
							continue
						}
						p.i = mark
					}
					r = utf8.RuneError
				}
				b.WriteRune(r)
				continue
			}
			j := strings.IndexByte(`"\/bfnrt`, e)
			if j < 0 {
				p.bad("unknown escape")
			}
			b.WriteByte("\"\\/\b\f\n\r\t"[j])
		}
	}
}

func (p *jsonReader) hex4() rune {
	if p.i+4 > len(p.s) {
		p.bad("short escape")
	}
	n, err := strconv.ParseUint(p.s[p.i:p.i+4], 16, 32)
	if err != nil {
		p.bad("wrong escape")
	}
	p.i += 4
	return rune(n)
}

// toJSON writes JSON as Python's json.dumps does. indent < 0 gives one line. ascii escapes every other character.
func toJSON(v any, indent int, ascii bool) string {
	var b strings.Builder
	writeJSON(&b, v, indent, 0, ascii)
	return b.String()
}

func writeJSON(b *strings.Builder, v any, indent, level int, ascii bool) {
	line := func(n int) {
		if indent >= 0 {
			b.WriteByte('\n')
			b.WriteString(strings.Repeat(" ", indent*n))
		}
	}
	comma := func() {
		b.WriteByte(',')
		if indent < 0 {
			b.WriteByte(' ')
		}
	}
	switch x := v.(type) {
	case nil:
		b.WriteString("null")
	case bool:
		b.WriteString(strconv.FormatBool(x))
	case string:
		writeJSONText(b, x, ascii)
	case float64:
		switch {
		case math.IsNaN(x):
			b.WriteString("NaN")
		case math.IsInf(x, 1):
			b.WriteString("Infinity")
		case math.IsInf(x, -1):
			b.WriteString("-Infinity")
		default:
			b.WriteString(floatText(x))
		}
	case []string:
		writeJSON(b, anys(x), indent, level, ascii)
	case []any:
		if len(x) == 0 {
			b.WriteString("[]")
			return
		}
		b.WriteByte('[')
		for i, y := range x {
			if i > 0 {
				comma()
			}
			line(level + 1)
			writeJSON(b, y, indent, level+1, ascii)
		}
		line(level)
		b.WriteByte(']')
	case *Map:
		if x.Len() == 0 {
			b.WriteString("{}")
			return
		}
		b.WriteByte('{')
		for i, k := range x.keys {
			if i > 0 {
				comma()
			}
			line(level + 1)
			writeJSONText(b, k, ascii)
			b.WriteString(": ")
			writeJSON(b, x.vals[k], indent, level+1, ascii)
		}
		line(level)
		b.WriteByte('}')
	default:
		b.WriteString(str(v))
	}
}

func writeJSONText(b *strings.Builder, s string, ascii bool) {
	const hex = "0123456789abcdef"
	u := func(n rune) {
		b.WriteString(`\u`)
		for shift := 12; shift >= 0; shift -= 4 {
			b.WriteByte(hex[n>>shift&15])
		}
	}
	b.WriteByte('"')
	for _, r := range s {
		switch {
		case r == '"':
			b.WriteString(`\"`)
		case r == '\\':
			b.WriteString(`\\`)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\r':
			b.WriteString(`\r`)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\f':
			b.WriteString(`\f`)
		case r == '\b':
			b.WriteString(`\b`)
		case r < 0x20 || ascii && r > 0x7e && r < 0x10000:
			u(r)
		case ascii && r >= 0x10000:
			a, z := utf16.EncodeRune(r)
			u(a)
			u(z)
		default:
			b.WriteRune(r)
		}
	}
	b.WriteByte('"')
}
