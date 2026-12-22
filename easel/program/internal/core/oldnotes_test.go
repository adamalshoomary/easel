package core

import (
	"os"
	"regexp"
	"strings"
	"testing"
	"time"
)

// ---- the notes hold a text that Canvas locked since, and this computer's data does not

func (l *lab) forget() { os.Remove(bundlePath("ABC101")) }

func (l *lab) sameText(before, after map[string]string, why string) {
	l.Helper()
	for name, s := range before {
		if !strings.HasSuffix(name, ".md") || name == "INDEX.md" || strings.Contains(name, "coverage") {
			continue
		}
		lines := set(strings.Split(after[name], "\n")...)
		for _, line := range strings.Split(s, "\n") {
			if !lines[line] && !strings.HasPrefix(line, "updated:") {
				l.Errorf("%s: %s lost %q", why, name, line)
			}
		}
	}
}

func TestLockedTextOnAnotherComputer(t *testing.T) {
	l := newLab(t)
	a, b := fullRead(t, "lockable"), data(t, "locked")
	for _, x := range []*Map{a, b} { // a group title stands between the quiz and the forum
		items := x.Ms("modules")[1].L("items")
		x.Ms("modules")[1].Set("items", append(append(append([]any{}, items[:2]...), obj(`{"id": 24, "type": "SubHeader", "title": "Practice"}`)), items[2:]...))
	}
	l.live(a, true)
	before := l.notes()
	var then map[string]string
	for n := range 4 {
		if n != 1 { // run 1 starts from the data that run 0 saved
			l.forget()
		}
		u, _ := l.live(b, true)
		after := l.notes()
		l.sameText(before, after, "run "+str(n))
		if then == nil {
			then = after
		} else {
			l.none(u.result.written)
		}
	}
	l.linksWork()
	l.has(then[week2], "easel kept the text below from "+Now.Format("2 Jan 2006")+".*\n\nTry the [practice sheet](../Files/")
	for _, s := range []string{"What is a stack?", "Russian dolls.", "### Replies (1)", "### Your attempts", "> **Practice**", "forum.pdf"} {
		l.has(then[week2], s)
		l.equal(strings.Count(then[week2], s), strings.Count(before[week2], s))
	}
	l.equal(l.rows()[rowKey{"page", "Welcome"}].S("outcome"), "copied")
	l.refresh()
	l.sameText(then, l.notes(), "refresh")
}

func TestDataFromAfterTheLock(t *testing.T) {
	l := newLab(t)
	l.live(fullRead(t, "lockable"), true)
	before := l.notes()
	l.save(data(t, "locked"))
	l.live(data(t, "locked"), true)
	l.sameText(before, l.notes(), "locked data")
}

func TestNewerNotesWinOverOlderData(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "lockable")
	l.live(a, true)
	old := l.read(bundlePath("ABC101"))
	c := clone(a)
	c.Set("scraped_at", ago(time.Hour))
	item(c, 0, 0).Set("body_md", "The newer text.")
	l.live(c, true) // the other computer
	l.write(bundlePath("ABC101"), old)
	l.live(data(t, "locked"), true)
	l.has(l.read(l.path(week1)), "The newer text.")
	l.lacks(l.read(l.path(week1)), "Hello. Slides:")
}

func TestTextKeptFromANoteFollowsCanvasAgain(t *testing.T) {
	l := newLab(t)
	a := fullRead(t, "lockable")
	l.live(a, true)
	l.forget()
	l.live(data(t, "locked"), true)
	c := clone(a)
	item(c, 0, 0).Set("body_md", "New text.")
	l.live(c, true)
	l.has(l.read(l.path(week1)), "New text.")
	l.lacks(l.read(l.path(week1)), "Hello. Slides:")
	for _, s := range l.notes() {
		l.lacks(s, "easel kept the text")
	}
}

func TestNoTextIsMadeUp(t *testing.T) {
	l := newLab(t)
	for range 3 {
		l.forget()
		l.live(data(t, "locked"), true)
		for _, s := range l.notes() {
			l.lacks(s, "easel kept the text")
		}
		l.equal(strings.Count(l.read(l.path(week2)), "Visit the modules page."), 1)
	}
}

// ---- a folder from 5.0.0 or older, after Obsidian cut its links

const oldIndex = `# ABC101_26se2 Test Unit

> [!info] Canvas has content up to **Week 2**.

**Average on marked work (easel's estimate):** 80% · 6 · [Grades](Grades.md)

## Assessments

| Assessment | Due | Status | Mark |
| --- | --- | --- | --- |
| [ABC101 Assignment 1: Report](LINK) | 19 Aug 2026 | Marked | 24 / 30 |

## Weeks

- [Week 01 - Basics](Week%2001%20-%20Basics.md) · 3 items

## Last update

- 2026-10-07: 1 new announcement; average on marked work 80% (6)
`

var cutLinkRe = regexp.MustCompile(`\]\(([^)\s]+)\)`)

func stopped(t *testing.T) *lab {
	l := newLab(t)
	l.run(data(t, "unit"))
	l.setManifest(func(m *Map) {
		m.Set("easel", "5.0.0")
		for _, n := range m.Ms("notes") {
			n.Del("parts")
			n.Set("edited", true)
			f := l.path(n.S("path"))
			if n.S("key") == "index" {
				link := linkPath(l.path(), l.path("2 Assessments", "Assignment 1*.md"))
				l.write(f, "---\neasel: unit\n---\n\n"+strings.Replace(oldIndex, "LINK", link, 1)+"\n## My notes\n\nmine\n")
				n.Set("sha", strings.Repeat("0", 16))
				continue
			}
			l.write(f, sub(cutLinkRe, l.read(f), func(g []string) string {
				if strings.Contains(g[1], ":") {
					return g[0]
				}
				return "](" + strings.NewReplacer("%28", "(", "%29", ")").Replace(afterSlash(g[1])) + ")"
			}))
		}
	})
	return l
}

func (l *lab) later() *Unit {
	b := data(l.T, "unit")
	p := item(b, 0, 0)
	p.Set("body_md", p.S("body_md")+" A new line from Canvas.")
	return l.run(b)
}

func TestCutLinksDoNotStopANote(t *testing.T) {
	l := stopped(t)
	w := l.path(week1)
	l.has(l.read(w), "](Week%201%20slides%20(final).pdf)")
	u := l.later()
	l.has(l.read(w), "A new line from Canvas.", "](../Files/")
	l.contains(u.result.freed, base(w))
	l.has(u.Report, "notes that update again")
	l.none(u.result.edited)
	l.linksWork()
}

func TestEditsBesideCutLinksStay(t *testing.T) {
	for _, x := range [][2]string{{"Hello.", "Hello, this is my own line."}, {"](Week%201%20slides%20(final).pdf)", "](my%20summary.pdf)"}} {
		l := stopped(t)
		w := l.path(week1)
		mine := l.edit(w, x[0], x[1])
		for range 2 {
			u := l.later()
			l.equal(l.read(w), mine)
			l.contains(u.result.edited, base(w))
		}
	}
}

func TestAStoppedIndexUpdates(t *testing.T) {
	l := stopped(t)
	u := l.later()
	s := l.read(l.path("INDEX.md"))
	l.has(s, "# ABC101 Test Unit", "## My notes", "\nmine\n")
	l.lacks(s, "1 new announcement")
	l.none(u.result.edited)
	l.has(l.read(l.path(".easel", "backups", "edited-"+today(), "INDEX.md")), "1 new announcement")
}

func TestAStudentLineKeepsTheIndex(t *testing.T) {
	for _, x := range [][2]string{{"## Weeks\n", "## Weeks\n\nAsk Sam about week 3.\n"}, {"## Last update", "- [My summary](My%20summary.md)\n\n## Last update"},
		{"# ABC101_26se2 Test Unit", "# Databases with Sam"}} {
		l := stopped(t)
		mine := l.edit(l.path("INDEX.md"), x[0], x[1])
		l.later()
		l.equal(l.read(l.path("INDEX.md")), mine)
	}
}
