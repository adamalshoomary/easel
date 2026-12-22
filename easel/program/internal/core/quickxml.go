package core

import (
	"bytes"
	"encoding/xml"
	"regexp"
	"unicode/utf8"
)

// quickXML reads the plain XML that Office programs write. encoding/xml takes most of the time of an update with many
// decks, and several times that in a browser. ok is false for anything unusual or broken: parseXML then reads the part
// with encoding/xml, which decides what the text says or why it does not read.
func quickXML(b []byte) (root *element, ok bool) {
	b = bytes.TrimPrefix(b, []byte("\ufeff"))
	if !utf8.Valid(b) {
		return nil, false
	}
	q := quickReader{b: b, scope: &quickScope{names: map[string]xml.Name{}, spaces: map[string]string{"xml": "http://www.w3.org/XML/1998/namespace"}}}
	ok = q.read()
	return q.root, ok
}

type quickReader struct {
	b     []byte
	root  *element
	open  []quickOpen
	scope *quickScope
	spare []element // made 64 at a time
}

type quickOpen struct {
	e     *element
	name  []byte
	scope *quickScope // of the element around it
}

// quickScope holds the namespaces in one part of the text, and the names that it has read there.
type quickScope struct {
	spaces map[string]string // prefix: address
	names  map[string]xml.Name
}

// name resolves a tag name. A prefix with no address is unusual.
func (s *quickScope) name(raw []byte, attr bool) (xml.Name, bool) {
	if n, ok := s.names[string(raw)]; ok && !attr {
		return n, true
	}
	prefix, local, found := bytes.Cut(raw, []byte(":"))
	if !found {
		if attr {
			return xml.Name{Local: string(raw)}, true
		}
		n := xml.Name{Space: s.spaces[""], Local: string(raw)}
		s.names[string(raw)] = n
		return n, true
	}
	space, known := s.spaces[string(prefix)]
	if !known || len(local) == 0 || bytes.IndexByte(local, ':') >= 0 {
		return xml.Name{}, false
	}
	n := xml.Name{Space: space, Local: string(local)}
	if !attr {
		s.names[string(raw)] = n
	}
	return n, true
}

var quickNameByte = func() (t [256]bool) {
	for c := range t {
		t[c] = c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '_' || c == ':' || c == '-' || c == '.'
	}
	return
}()

func quickName(b []byte) int {
	n := 0
	for n < len(b) && quickNameByte[b[n]] {
		n++
	}
	if n > 0 && (b[0] == '-' || b[0] == '.' || b[0] == ':' || b[0] >= '0' && b[0] <= '9') {
		return 0
	}
	return n
}

func quickBlank(b []byte) []byte {
	n := 0
	for n < len(b) && (b[n] == ' ' || b[n] == '\n' || b[n] == '\r' || b[n] == '\t') {
		n++
	}
	return b[n:]
}

var xmlns = []byte("xmlns")

// quickSpace is true for a name that declares a namespace: xmlns, or xmlns:prefix.
func quickSpace(name []byte) bool {
	return len(name) >= 5 && name[0] == 'x' && bytes.HasPrefix(name, xmlns) && (len(name) == 5 || name[5] == ':')
}

// quickText turns the raw text between tags into characters.
func quickText(b []byte, attr bool) (string, bool) {
	plain := true
	for _, c := range b {
		if c == '&' || c == '\r' || attr && (c == '\n' || c == '\t') {
			plain = false
		} else if c < ' ' && c != '\n' && c != '\t' {
			return "", false
		}
	}
	if plain {
		return string(b), true
	}
	if attr && bytes.IndexAny(b, "\r\n\t") >= 0 {
		return "", false
	}
	out := make([]byte, 0, len(b))
	for i := 0; i < len(b); i++ {
		switch c := b[i]; c {
		case '\r':
			out = append(out, '\n')
			if i+1 < len(b) && b[i+1] == '\n' {
				i++
			}
		case '&':
			end := bytes.IndexByte(b[i:], ';')
			if end < 0 {
				return "", false
			}
			with, known := map[string]string{"amp": "&", "lt": "<", "gt": ">", "quot": `"`, "apos": "'"}[string(b[i+1:i+end])]
			if !known {
				return "", false // a number, or a name that the text declares
			}
			out = append(out, with...)
			i += end
		default:
			out = append(out, c)
		}
	}
	return string(out), true
}

var quickFirstRe = regexp.MustCompile(`^<\?xml version="1\.0"(?: encoding="(?i:utf-8)")?(?: standalone="(?:yes|no)")?\s*\?>`)

// quickValue is true for an attribute value that quickText reads.
func quickValue(b []byte) bool {
	for _, c := range b {
		if c < ' ' || c == '&' {
			_, ok := quickText(b, true)
			return ok
		}
	}
	return true
}

func (q *quickReader) read() bool {
	b := q.b
	if bytes.HasPrefix(b, []byte("<?xml ")) {
		first := quickFirstRe.Find(b)
		if first == nil {
			return false
		}
		b = b[len(first):]
	}
	for {
		at := bytes.IndexByte(b, '<')
		if len(q.open) == 0 {
			if at < 0 {
				return q.root != nil && len(quickBlank(b)) == 0
			}
			if len(quickBlank(b[:at])) > 0 {
				return false
			}
		} else {
			if at < 0 || bytes.Contains(b[:at], []byte("]]>")) {
				return false
			}
			if e := q.open[len(q.open)-1].e; at > 0 {
				s, ok := quickText(b[:at], false)
				if !ok {
					return false
				}
				if len(e.kids) == 0 {
					e.text += s
				}
			}
		}
		b = b[at+1:]
		if len(b) == 0 || b[0] == '!' || b[0] == '?' {
			return false // a comment, a CDATA section or an instruction
		}
		if b[0] == '/' {
			n := quickName(b[1:])
			rest := quickBlank(b[1+n:])
			if n == 0 || len(q.open) == 0 || len(rest) == 0 || rest[0] != '>' {
				return false
			}
			top := q.open[len(q.open)-1]
			if !bytes.Equal(top.name, b[1:1+n]) {
				return false
			}
			q.scope, q.open, b = top.scope, q.open[:len(q.open)-1], rest[1:]
			continue
		}
		var ok bool
		if b, ok = q.start(b); !ok {
			return false
		}
	}
}

// start reads one opening tag, after its <.
func (q *quickReader) start(b []byte) ([]byte, bool) {
	n := quickName(b)
	if n == 0 || len(q.open) == 0 && q.root != nil {
		return nil, false
	}
	type attr struct{ name, value []byte }
	var attrs [24]attr
	list := attrs[:0]
	name, around := b[:n], q.scope
	b = b[n:]
	alone := false
	for {
		rest := quickBlank(b)
		if len(rest) == 0 {
			return nil, false
		}
		if rest[0] == '>' {
			b = rest[1:]
			break
		}
		if rest[0] == '/' {
			if len(rest) < 2 || rest[1] != '>' {
				return nil, false
			}
			b, alone = rest[2:], true
			break
		}
		k := quickName(rest)
		if k == 0 || len(rest) == len(b) || len(rest) < k+3 || rest[k] != '=' || rest[k+1] != '"' && rest[k+1] != '\'' {
			return nil, false
		}
		end := bytes.IndexByte(rest[k+2:], rest[k+1])
		if end < 0 || bytes.IndexByte(rest[k+2:k+2+end], '<') >= 0 {
			return nil, false
		}
		for _, a := range list {
			if len(a.name) == k && a.name[0] == rest[0] && bytes.Equal(a.name, rest[:k]) {
				return nil, false
			}
		}
		list = append(list, attr{rest[:k], rest[k+2 : k+2+end]})
		b = rest[k+2+end+1:]
	}
	for _, a := range list {
		if !quickValue(a.value) {
			return nil, false
		}
		if !quickSpace(a.name) {
			continue
		}
		prefix := ""
		if len(a.name) > 5 {
			p := a.name[6:]
			if quickName(p) != len(p) || len(p) == 0 || bytes.IndexByte(p, ':') >= 0 {
				return nil, false
			}
			prefix = string(p)
		}
		v, _ := quickText(a.value, true)
		if q.scope == around {
			spaces := make(map[string]string, len(around.spaces)+4)
			for p, s := range around.spaces {
				spaces[p] = s
			}
			q.scope = &quickScope{spaces: spaces, names: map[string]xml.Name{}}
		}
		q.scope.spaces[prefix] = v
	}
	full, ok := q.scope.name(name, false)
	if !ok {
		return nil, false
	}
	if len(q.spare) == 0 {
		q.spare = make([]element, 64)
	}
	e := &q.spare[0]
	q.spare, e.name = q.spare[1:], full
	for _, a := range list {
		if quickSpace(a.name) {
			continue
		}
		n, ok := q.scope.name(a.name, true)
		if !ok {
			return nil, false
		}
		if usedAttrs[n.Local] {
			v, _ := quickText(a.value, true)
			e.set(n, v)
		}
	}
	if len(q.open) > 0 {
		up := q.open[len(q.open)-1].e
		up.kids = append(up.kids, e)
	} else {
		q.root = e
	}
	if alone {
		q.scope = around
	} else {
		q.open = append(q.open, quickOpen{e, name, around})
	}
	return b, true
}
