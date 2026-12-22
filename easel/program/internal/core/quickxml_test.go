package core

import (
	"math/rand"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// flat writes what the rules read of an element: names, texts and attributes, apart from the namespace lines.
func (e *element) flat(b *strings.Builder) {
	b.WriteString("<" + e.name.Space + "|" + e.name.Local + ">" + e.text)
	var as []string
	for n, v := range e.attrs {
		as = append(as, n.Space+"|"+n.Local+"="+v)
	}
	b.WriteString(strings.Join(sortedCopy(as), " "))
	for _, k := range e.kids {
		k.flat(b)
	}
	b.WriteString("</>")
}

func flat(e *element) string { var b strings.Builder; e.flat(&b); return b.String() }

// sameReading checks that the quick reader agrees with encoding/xml, or leaves the text to it.
func sameReading(t *testing.T, where string, b []byte) (quick bool) {
	t.Helper()
	e, ok := quickXML(b)
	if !ok {
		return false
	}
	var slow *element
	if err := guard(func() { slow = slowXML(b) }); err != nil {
		t.Errorf("%s: the quick reader accepts what encoding/xml refuses: %v\n%.300s", where, err, b)
	} else if flat(e) != flat(slow) {
		t.Errorf("%s: the two readers differ", where)
	}
	return true
}

// EASEL_TEST_DECKS names a folder with more PowerPoint and Word files to read, such as a student's notes folder.
func TestQuickXMLReadsAsTheStandardReader(t *testing.T) {
	debugPanics = false
	files := []string{"testdata/deck.pptx", "testdata/brief.docx"}
	if dir := os.Getenv("EASEL_TEST_DECKS"); dir != "" {
		for _, f := range filesBelow(dir) {
			if textKinds[lower(filepath.Ext(f))] != "" {
				files = append(files, f)
			}
		}
	}
	parts, quick := 0, 0
	r := rand.New(rand.NewSource(1))
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		_ = guard(func() {
			o, names := openOffice(b)
			for _, n := range names {
				if !strings.HasSuffix(n, ".xml") && !strings.HasSuffix(n, ".rels") {
					continue
				}
				x := o.read(n)
				parts++
				if sameReading(t, f+" "+n, x) {
					quick++
				}
				if len(x) < 20000 { // broken copies: a byte lost, changed or doubled
					for range 5 {
						i := r.Intn(len(x))
						sameReading(t, "a broken "+n, append(append([]byte{}, x[:i]...), x[i+1:]...))
						y := append([]byte{}, x...)
						y[i] = `<>&"'/=: x]`[r.Intn(11)]
						sameReading(t, "a changed "+n, y)
						sameReading(t, "a cut "+n, x[:i])
					}
				}
			}
		})
	}
	t.Logf("%d files, %d parts, %d by the quick reader", len(files), parts, quick)
	if quick*10 < parts*8 {
		t.Errorf("the quick reader took %d of %d parts", quick, parts)
	}
	for _, s := range []string{`<a>&#8217;</a>`, `<a><!-- x --></a>`, `<a><![CDATA[x]]></a>`, `<!DOCTYPE a><a/>`, `<b:a/>`, `<a></b>`, `<a x="1" x="2"/>`, `<a/><a/>`, `<a`, ``, "<a>\x01</a>"} {
		if _, ok := quickXML([]byte(s)); ok {
			t.Errorf("the quick reader takes %q", s)
		}
	}
	e, ok := quickXML([]byte("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\r\n<a xmlns=\"n\" xmlns:p='q'><p:b p:id=\"1 &lt; 2\" d=''/>x\r\ny</a>"))
	if !ok || flat(e) != "<n|a><q|b>q|id=1 < 2</></>" {
		t.Error(flat(e))
	}
}
