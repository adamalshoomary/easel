package core

import (
	"math"
	"strings"
	"testing"
	"time"
)

// ---- the rules behind the bytes

func TestJSONKeepsOrderAndNumbers(t *testing.T) {
	for _, s := range []string{`{"b": 1, "a": [1.0, 2.5, -0.0, 1e+16, 1e-05, 0.0001, 12345678901234567890], "c": {}, "d": [], "e": null, "f": true}`,
		`"\u0001\"\\\n é 🎓 \u001f"`} {
		equal(t, toJSON(js(s), -1, false), s)
	}
	equal(t, toJSON(js(`{"a": [1, {"b": "é"}], "c": []}`), 1, false), "{\n \"a\": [\n  1,\n  {\n   \"b\": \"é\"\n  }\n ],\n \"c\": []\n}")
	equal(t, toJSON("é🎓", -1, true), `"\u00e9\ud83c\udf93"`)
	equal(t, js(`"\ud83c\udf93 \ud83c x"`), "🎓 \ufffd x")
	for _, s := range []string{`{`, `[1,]`, `{"a" 1}`, `"a`, `01`, `tru`, `1 2`, ``, "\"\x01\""} {
		if _, err := parseJSON(s); err == nil {
			t.Errorf("%q reads as JSON", s)
		}
	}
}

func TestNumbers(t *testing.T) {
	for x, want := range map[float64]string{15: "15", 7.5: "7.5", 33.333333333: "33.3333", 1234567: "1.23457e+06", 0.00001: "1e-05", 100000: "100000", 0: "0", 999999.5: "1e+06"} {
		equal(t, pts(x), want)
	}
	equal(t, pts(nil), "")
	equal(t, pct(0.785714), "78.6%")
	equal(t, pct(0.8), "80%")
	equal(t, comma(1234567), "1,234,567")
	equal(t, comma(999), "999")
	equal(t, total([]float64{0.1, 0.2, 0.3}), 0.6)
	equal(t, floatText(math.Inf(1)), "inf")
}

func TestTextRules(t *testing.T) {
	equal(t, strip("\u00a0 a b \u2003\x1c"), "a b")
	equal(t, countWords("Ünïcode words, 3 of_them; 日本"), 5)
	equal(t, lower("İΟΔΟΣ"), "i̇οδος")
	equal(t, title("week 3"), "Week 3")
	equal(t, decode([]byte("a\xff\xe2\x82b")), "a\ufffd\ufffdb")
	equal(t, unescape("a &amp; b &lt;c&gt; &#8217; &#x27; &#128; &nbsp;| &notanentity; &#0;"), "a & b <c> ’ ' € \u00a0| ¬anentity; \ufffd")
	equal(t, unescape("&amp;lt; &#38;lt;"), "&lt; &lt;")
	equal(t, unquote("Week%2001/%C3%A9%zz%"), "Week 01/é%zz%")
	equal(t, quote("Week 01/é(1).pdf", "/"), "Week%2001/%C3%A9%281%29.pdf")
	equal(t, serviceName("https://user@www.Example.org:8080/a?b", nil), "example.org")
	equal(t, serviceName("https://[bad", nil), "unknown")
	equal(t, hostOf("https://Canvas.Example.edu:8080/x"), "canvas.example.edu:8080")
	equal(t, naturalLess("Task 2", "task 10"), true)
	equal(t, similar("applicationprogramminginterfacesi", "applicationprogramminginterfaceii") > 0.9, true)
	equal(t, similar("networks", "recursion") < 0.6, true)
}

func TestTimes(t *testing.T) {
	zone := time.Local
	defer func() { time.Local = zone }()
	time.Local = time.FixedZone("AEST", 36000)
	equal(t, fmtDay("2026-10-23T07:00:00Z"), "Fri 23 Oct 2026, 17:00")
	equal(t, fmtTime("2026-10-23T07:00:00.250+00:00"), "2026-10-23 17:00 AEST")
	equal(t, fmtDate("2026-10-23"), "23 Oct 2026")
	equal(t, fmtTime("soon"), "soon")
	equal(t, fmtDay("2026-02-30T00:00:00Z"), "")
	equal(t, fmtDay(nil), "")
	time.Local = time.FixedZone("E. Australia Standard Time", 36000)
	equal(t, fmtTime("2026-10-23T07:00:00Z"), "2026-10-23 17:00 UTC+10:00")
	// A due date in winter keeps its winter clock when a student reads it in summer.
	melbourne, err := time.LoadLocation("Australia/Melbourne")
	if err != nil {
		t.Skip("this computer has no time zone data")
	}
	time.Local = melbourne
	equal(t, fmtDay("2026-08-20T13:59:00Z"), "Thu 20 Aug 2026, 23:59")
	equal(t, fmtDay("2026-12-20T12:59:00Z"), "Sun 20 Dec 2026, 23:59")
}

func TestNames(t *testing.T) {
	equal(t, cleanName(`a/b: c*?"<>|`), "a-b - c")
	equal(t, cleanName("CON"), "CON note")
	equal(t, cleanName(" ... "), "Untitled")
	equal(t, noPrefix("IFB102_PRAC 1: Set up"), "PRAC 1: Set up")
	equal(t, noPrefix("IFB220_26se2 Week 3"), "Week 3")
	equal(t, shortTitle("IFB240 Assessment Task 2 - Part A submission link (5%)"), "Assessment Task 2 - Part A")
	equal(t, cleanFileName("a:b.p d/f"), "a -b.p d-f")
	equal(t, cleanFileName(".hidden"), "hidden")
	equal(t, shortName(strings.Repeat("word ", 20)), strings.TrimSpace(strings.Repeat("word ", 14)))
	for name, want := range map[string]weekNums{"Week 3: X": {first: 3}, "weeks 3 – 04 | X": {3, 4, true}, "Week 012": {first: 12}, "WEEK 1 to 2": {1, 2, true}, "Week 1-123": {first: 1}} {
		w, _, ok := weekOf(name)
		equal(t, ok, true)
		equal(t, w, want)
	}
	for _, name := range []string{"Week 123", "Weekly quiz 1", "Assessment", "Week"} {
		_, _, ok := weekOf(name)
		equal(t, ok, false)
	}
	equal(t, keyOfModule(obj(`{"name": "O-Week: Start"}`)).title, "Week 00 - O Week - Start")
	equal(t, keyOfModule(obj(`{"name": "ABC101 Exam"}`)).dir, "2 Assessments")
	equal(t, keyOfModule(obj(`{"name": "Examples"}`)).dir, "1 Course Info")
}

func TestFrontmatter(t *testing.T) {
	equal(t, yamlValue("marked"), "marked")
	equal(t, yamlValue("2026 SEM-2"), `"2026 SEM-2"`)
	equal(t, yamlValue("https://x.y/z"), `"https://x.y/z"`)
	equal(t, yamlValue(6.0), "6")
	equal(t, yamlValue("Yes"), `"Yes"`)
	body := "# T\n\ntext\n\n## My notes\n\n" + myNotesHint + "\n\nmine\n"
	gen, mine, ok := splitMyNotes(body)
	equal(t, []any{gen, mine, ok}, []any{"# T\n\ntext\n\n", "mine", true})
	gen, _, ok = splitMyNotes("# T\n\nno section\n")
	equal(t, []any{gen, ok}, []any{"# T\n\nno section\n", false})
	fm, rest := splitFrontmatter("---\r\na: 1\r\ntags:\r\n  - x\r\n---\r\nbody")
	equal(t, rest, "body")
	equal(t, own(properties(fm)), []property{{"a", []string{"a: 1"}}, {"tags", []string{"tags:", "  - x"}}})
}

// ---- captions

func TestCaptions(t *testing.T) {
	paras := paragraphs(mergeRolling(parseCues(string(blob(t, "captions.vtt")))))
	equal(t, paras[0].say, "Welcome to week one. Today we cover networks & graphs.") // repeats merged, tags and entities gone
	var at []string
	for _, p := range paras {
		at = append(at, clockText(p.start))
	}
	equal(t, at, []string{"0:00:01", "0:00:12", "0:01:17"})
	equal(t, strings.HasSuffix(paras[1].say, "until here."), true) // the 60 s rule waits for a sentence end
	equal(t, paragraphs([]cue{{0, 2, "Ann Lee: Hello all."}, {2, 4, "Ann Lee: Today is week two."}, {4, 6, "Bob Ray: Can you hear me?"}, {6, 8, "Ann Lee: Yes."}}),
		[]paragraph{{0, "Ann Lee", "Hello all. Today is week two."}, {4, "Bob Ray", "Can you hear me?"}, {6, "Ann Lee", "Yes."}})
	equal(t, durationText(3905), "1 h 05 min")
	equal(t, durationText(600), "10 min")
	equal(t, parseCues("1\n00:00:01,000 --> 00:00:02,500\nFirst line.\n\n2\n00:00:02,500 --> 00:00:04,000\nSecond line.\n"),
		[]cue{{1, 2.5, "First line."}, {2.5, 4, "Second line."}})
	equal(t, chooseTrack(maps(js(`[{"locale": "en", "content": ""}]`).([]any)), "en-AU") == nil, true)
	equal(t, chooseTrack(maps(js(`[{"locale": "fr", "content": "a"}, {"locale": "en-GB", "content": "b"}]`).([]any)), "en-AU").S("locale"), "en-GB")
}

// ---- grades

type pair struct {
	score  any
	points float64
}

type group struct {
	weight float64
	rules  string
	pairs  []pair
}

// gradesOf makes a unit from groups of scores. A nil score is unmarked work, and "excused" is excused work.
func gradesOf(weighted bool, groups ...group) *Grades {
	var gs, as []any
	for i, g := range groups {
		gs = append(gs, newMap("id", int64(i+1), "name", string(rune('A'+i)), "position", int64(i+1), "group_weight", g.weight, "rules", js(or(g.rules, "{}"))))
		for _, p := range g.pairs {
			sub := any(newMap("score", p.score, "workflow_state", "graded"))
			if p.score == nil {
				sub = nil
			} else if p.score == "excused" {
				sub = newMap("excused", true)
			}
			as = append(as, newMap("id", int64(len(as)+1), "name", "Task", "points_possible", p.points, "assignment_group_id", int64(i+1), "submission", sub))
		}
	}
	return newGrades(newMap("group_weights", weighted, "assignments", as, "assignment_groups", gs))
}

func now(t *testing.T, g *Grades) float64 {
	t.Helper()
	x, ok := g.total(nil, nil)
	equal(t, ok, true)
	return x
}

func TestWeightedWithEmptyExam(t *testing.T) {
	g := newGrades(data(t, "unit"))
	near(t, now(t, g), 0.8)
	low, _ := g.at(0)
	high, _ := g.at(1)
	near(t, low, 0.4)
	near(t, high, 0.9)
	equal(t, g.need(0.85), pct((0.85-0.4)/0.5))
	equal(t, g.need(0.3), "already secured")
	equal(t, g.need(0.95), "out of reach")
}

func TestDropRulesMatchCanvas(t *testing.T) {
	low1, tens := `{"drop_lowest": 1}`, []pair{{5.0, 10}, {9.0, 10}, {7.0, 10}}
	for _, x := range []struct {
		rules string
		pairs []pair
		want  float64
		drop  []any
	}{
		{low1, []pair{{1.0, 10}, {20.0, 100}, {90.0, 100}}, 91. / 110, []any{int64(2)}}, // Canvas drops the one whose removal gives the best total
		{low1, tens, 16. / 20, []any{int64(1)}},
		{`{"drop_lowest": 2}`, []pair{{1.0, 10}, {20.0, 100}, {90.0, 100}, {50.0, 50}}, 140. / 150, []any{int64(1), int64(2)}},
		{`{"drop_lowest": 1, "drop_highest": 1}`, tens, 7. / 10, []any{int64(1), int64(2)}},
		{`{"drop_lowest": 1, "never_drop": [1]}`, tens, 14. / 20, []any{int64(3)}}, // a protected assessment stays, so the next lowest goes
		{`{"drop_lowest": 3}`, tens[:2], 9. / 10, []any{int64(1)}},                 // Canvas keeps at least one
		{low1, []pair{{5.0, 10}, {"excused", 10}, {9.0, 10}}, 9. / 10, []any{int64(1)}},
	} {
		g := gradesOf(false, group{100, x.rules, x.pairs})
		near(t, now(t, g), x.want)
		equal(t, g.groups[0].dropped(), x.drop)
	}
	// Unmarked work is not dropped today, and counts at the fill in a forecast.
	g := gradesOf(false, group{100, low1, []pair{{5.0, 10}, {9.0, 10}, {nil, 10}}})
	near(t, now(t, g), 0.9)
	zero, one := 0.0, 1.0
	x, _ := g.total(&zero, nil)
	near(t, x, 14./20)
	x, _ = g.total(&one, nil)
	near(t, x, 19./20)
}

func TestExtraCredit(t *testing.T) {
	near(t, now(t, gradesOf(false, group{100, "", []pair{{90.0, 100}, {5.0, 0}}})), 0.95)
	b := group{40, "", []pair{{40.0, 50}}}
	near(t, now(t, gradesOf(true, group{60, "", []pair{{90.0, 100}, {5.0, 0}}}, b)), 0.6*0.95+0.4*0.8)
	near(t, now(t, gradesOf(true, group{60, "", []pair{{5.0, 0}}}, b)), 0.8) // a group with only extra credit is left out
	near(t, now(t, gradesOf(true, group{30, "", []pair{{90.0, 100}}}, group{20, "", b.pairs})), (0.3*0.9+0.2*0.8)/0.5)
	equal(t, gradesOf(false, group{100, `{"drop_lowest": 0, "keep_highest": 2}`, []pair{{5.0, 10}}}).unsupported, []string{"A: rule keep_highest"})
	s := scaleOf(data(t, "unit"))
	equal(t, []string{s.band(0.8), s.band(0.85), s.band(0)}, []string{"6", "7", "1"})
}

func TestSetOrder(t *testing.T) {
	ids := func(ns ...int64) (out []any) {
		for _, n := range ns {
			out = append(out, n)
		}
		return
	}
	// What Python 3.12 gives for list({...}).
	equal(t, setOrder(ids(3, 1, 2)), ids(1, 2, 3))
	equal(t, setOrder(ids(9, 1, 17)), ids(9, 1, 17))
	equal(t, setOrder(ids(1601234, 1601235, 1601300, 1601229, 1601111, 1601112)), ids(1601229, 1601234, 1601235, 1601300, 1601111, 1601112))
}

// ---- how a note reads

func TestTidy(t *testing.T) {
	for in, want := range map[string]string{
		"---\n\n#### Overview\n\n---\n\nText.\n\n###### Deep\n\n#\n\n-\n": "### Overview\n\nText.\n\n#### Deep",
		"Text\n---\nMore": "Text\n\nMore",
		"":                "",
		"A\n\n|  |  |\n| --- | --- |\n|  | <br> |\n\nB":                  "A\n\nB",
		"|  |  |\n| --- | --- |\n| Mon | 9 |\n|  |  |\n| Tue |  |":       "| Mon | 9 |\n| --- | --- |\n| Tue |  |",
		"|  | Rules:<br>- one<br>- a \\| b |\n| --- | --- |\n|  | End |": "Rules:\n\n- one\n- a | b\n\nEnd",
		"Press **Save ** now":            "Press **Save** now",
		"**one****two** and **a** **b**": "**onetwo** and **a b**",
		"Replace <StudentNumber> in `<file>`, see <https://a.b/c>.<br>1 < 2": "Replace \\<StudentNumber> in `<file>`, see <https://a.b/c>.<br>1 < 2",
	} {
		equal(t, tidy(in, 3), want)
	}
	for _, same := range []string{"```\n# not a heading\n---\n<b>**x **\n|  |\n```", "1. Step\n\n   ```\n   ---\n   ```", "| A | B |\n| --- | --- |\n| 1 | x \\| y |",
		"- item\n\n  | A | B |\n  | --- | --- |\n  | 1 | 2 |", "**a** b **c**", "x ** y", "***both*** **a **", "`**kwargs` **a **"} {
		equal(t, tidy(same, 3), same)
	}
}

func TestSections(t *testing.T) {
	s := "# T\n\nlead\n\n## A\none\n\n```\n## not a heading\n```\n\n## B\ntwo\n\n## A\nthree\n"
	all, keys := "", []string{}
	for _, x := range sections(s) {
		all += x.text
		keys = append(keys, x.key)
	}
	equal(t, all, s)
	equal(t, keys, []string{"", "## A", "## B", "## A\x002"})
	old, fresh := "# T\n\n## A\none\n\n## B\ntwo\n", "# T\n\n## A\none, new\n\n## B\ntwo\n"
	out, kept, clash := mergeSections("\n"+old+"\n", sectionRecord(old), fresh)
	equal(t, []any{out, len(kept), len(clash)}, []any{fresh, 0, 0})
}

func TestLinkFormsAndRelativeDatesCompareAlike(t *testing.T) {
	a := "> [!info] Due Fri 23 Oct 2026, 23:59 (5 days ago) · 30 points\n[L](IFB201%20Lecture%201%20(Intro%20V6.1-1.pdf)\n"
	b := "> [!info] Due Fri 23 Oct 2026, 23:59 (13 days ago) · 30 points\n[L](<../Files/Week 01/IFB201 Lecture 1 (Intro V6.1-1.pdf>)\n"
	equal(t, editNorm(a), editNorm(b))
	equal(t, sectionSHA(a), sectionSHA(b))
	equal(t, editNorm("[L](a/one.pdf)") == editNorm("[L](a/two.pdf)"), false)
	equal(t, editNorm("I met them 3 days ago.") == editNorm("I met them 4 days ago."), false)
	equal(t, linkNorm("[x](https://example.com/a_(b))"), "[x](https://example.com/a_(b))")
	equal(t, linkNorm("|[a](x/b.pdf)|[c](y/d.pdf)|"), "|[a](b.pdf)|[c](d.pdf)|")
}

// ---- slides and documents

func TestSlides(t *testing.T) {
	s, slides, words := slidesText(blob(t, "deck.pptx"))
	equal(t, s, "## Slide 1: Welcome to IFB102\n\nBits and bytes\nWhy they matter\n\n## Slide 2: Networks\n\nLayers of the stack\n\n**Speaker notes**\n\nRemind them about the quiz.\n\n"+
		"## Slide 3\n\n| Layer | Example |\n| --- | --- |\n| Link | Ethernet |\n") // a slide that holds only a table gets no title
	equal(t, []int{slides, words}, []int{3, 25})
	line := "Select Add comment. Comments can only be added after you have submitted your assignment to the unit."
	equal(t, slideTitle(line), "Select Add comment. Comments can only be added after you have submitted your…")
	equal(t, slideTitle(line[:80]), line[:80])
	s, _, _ = documentText(blob(t, "brief.docx"))
	equal(t, s, "## Assessment brief\n\nWrite a report on one computer system.\n\n- Write 500 words.\n\n| Criterion | Marks |\n| --- | --- |\n| Analysis | 10 |\n")
}
