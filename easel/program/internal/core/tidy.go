package core

import (
	"sort"
	"strings"
)

// Canvas text as it goes into a note. Every word stays; rules, empty headings and empty cells go.

var (
	emptyCellRe  = rx(`<br>|\s`)
	cellBreakRe  = rx(`\s*<br>\s*`)
	listItemRe   = rx(`^(?:[-*+] |\d+\. )`)
	headingRe    = rx(`^(#{1,6})(\s+\S.*)$`)
	emptyLineRe  = rx(`^\s*(#{1,6}|[-*+])\s*$`)
	columnLineRe = rx(`^:?-+:?\z`)
	codeRe       = rx("`+[^`]*`+")
	tagStartRe   = rx(`^<[A-Za-z/!?]`)
	keptTagRe    = rx(`^<(?:br>|https?:|mailto:)`)
)

// tableCells gives the cells of a Markdown table row. A `\|` stays inside its cell.
func tableCells(line string) ([]string, bool) {
	s := strip(line)
	if len(s) < 2 || s[0] != '|' || s[len(s)-1] != '|' {
		return nil, false
	}
	s = s[1 : len(s)-1]
	var out []string
	at := 0
	for i := range len(s) {
		if s[i] == '|' && (i == 0 || s[i-1] != '\\') {
			out = append(out, strip(s[at:i]))
			at = i + 1
		}
	}
	return append(out, strip(s[at:])), true
}

func emptyCell(s string) bool { return emptyCellRe.ReplaceAllString(s, "") == "" }

// tidyTable drops the empty rows and columns of a Canvas table. A table with one column left is a layout box: it becomes text.
func tidyTable(rows [][]string) []string {
	rows = append([][]string{rows[0]}, rows[2:]...)
	n := 0
	for _, r := range rows {
		n = max(n, len(r))
	}
	var keep []int
	for i := range n {
		for _, r := range rows {
			if i < len(r) && !emptyCell(r[i]) {
				keep = append(keep, i)
				break
			}
		}
	}
	var grid [][]string
	for _, r := range rows {
		var g []string
		full := false
		for _, i := range keep {
			c := ""
			if i < len(r) {
				c = r[i]
			}
			g = append(g, c)
			full = full || !emptyCell(c)
		}
		if full {
			grid = append(grid, g)
		}
	}
	if len(grid) == 0 {
		return nil
	}
	var out []string
	if len(keep) == 1 {
		for i, r := range grid {
			if i > 0 {
				out = append(out, "")
			}
			lines := strings.Split(strip(cellBreakRe.ReplaceAllString(strings.ReplaceAll(r[0], `\|`, "|"), "\n")), "\n")
			for j, l := range lines {
				// A list in a cell needs an empty line before it to read as a list.
				if j > 0 && listItemRe.MatchString(l) && lines[j-1] != "" && !listItemRe.MatchString(lines[j-1]) {
					out = append(out, "")
				}
				out = append(out, l)
			}
		}
		return out
	}
	for i, r := range grid {
		out = append(out, tableRow(r))
		if i == 0 {
			out = append(out, "|"+strings.Repeat(" --- |", len(keep)))
		}
	}
	return out
}

func startsWithSpace(s string) bool { return strings.IndexFunc(s, isSpace) == 0 }

// tidyBold repairs bold that Markdown cannot draw: `**text **` and `**one****two**` show their stars. It moves the
// spaces out and joins the runs.
func tidyBold(line string) string {
	if !strings.Contains(line, "**") || strings.Contains(strings.ReplaceAll(line, "****", ""), "***") || strings.Contains(line, "`") || strings.Contains(line, `\*`) {
		return line
	}
	parts := strings.Split(line, "**")
	if len(parts)%2 == 0 {
		return line
	}
	out, bold := "", false
	for i, p := range parts {
		if i%2 == 0 {
			if i > 0 && i < len(parts)-1 && strip(p) == "" && bold {
				out += p // only a space between two bold runs: one run
				continue
			}
			if bold {
				text := rstrip(out)
				tail := out[len(text):]
				out, bold = text+"**"+when(!startsWithSpace(p), tail), false
			}
			out += p
			continue
		}
		words := strings.TrimLeftFunc(p, isSpace)
		if bold || words == "" {
			out += p
			continue
		}
		out += when(out == "" || rstrip(out) == out, p[:len(p)-len(words)]) + "**" + words
		bold = true
	}
	return out
}

// showTags escapes text such as `<your name>` outside code. It reads as an HTML tag, and Markdown would hide it.
func showTags(line string) string {
	if !strings.Contains(line, "<") {
		return line
	}
	var b strings.Builder
	plain := func(s string) {
		for i := range len(s) {
			if s[i] == '<' && tagStartRe.MatchString(s[i:]) && !keptTagRe.MatchString(s[i:]) &&
				!strings.HasSuffix(s[:i], `\`) && !strings.HasSuffix(s[:i], "](") {
				b.WriteByte('\\')
			}
			b.WriteByte(s[i])
		}
	}
	at := 0
	for _, m := range codeRe.FindAllStringIndex(line, -1) {
		plain(line[at:m[0]])
		b.WriteString(line[m[0]:m[1]])
		at = m[1]
	}
	plain(line[at:])
	return b.String()
}

// isRule is true for a line that Markdown draws as a rule: three or more of one mark, with or without spaces.
func isRule(line string) bool {
	s := spacesRe.ReplaceAllString(line, "")
	return len(s) >= 3 && strings.IndexByte("-*_", s[0]) >= 0 && strings.Trim(s, s[:1]) == ""
}

// tidy gives Canvas text as it goes into a note, every word kept. Rules, empty headings, empty bullets and empty table
// cells go. Headings start at level top and skip no level. Code stays as it is.
func tidy(md string, top int) string {
	lines := strings.Split(md, "\n")
	isFence := func(l string) bool { return strings.HasPrefix(strings.TrimLeftFunc(l, isSpace), "```") }
	fence := false
	var used []int
	level := map[int]int{}
	for _, l := range lines {
		if isFence(l) {
			fence = !fence
		} else if m := headingRe.FindStringSubmatch(l); !fence && m != nil && level[len(m[1])] == 0 {
			level[len(m[1])] = 1
			used = append(used, len(m[1]))
		}
	}
	sort.Ints(used)
	for i, n := range used {
		level[n] = min(6, top+i)
	}
	fence = false
	var out []string
	for i := 0; i < len(lines); i++ {
		line := lines[i]
		if isFence(line) {
			fence = !fence
		} else if !fence {
			if isRule(line) || emptyLineRe.MatchString(line) {
				if len(out) > 0 && strip(out[len(out)-1]) != "" {
					out = append(out, "")
				}
				continue
			}
			if m := headingRe.FindStringSubmatch(line); m != nil {
				line = strings.Repeat("#", level[len(m[1])]) + m[2]
			}
			if rows := tableAt(line, lines[i+1:]); rows != nil {
				i += len(rows) - 1
				pad := line[:len(line)-len(strings.TrimLeftFunc(line, isSpace))] // a table inside a list stays inside it
				for _, l := range tidyTable(rows) {
					out = append(out, when(l != "", pad+showTags(tidyBold(l))))
				}
				continue
			}
			line = showTags(tidyBold(line))
		}
		out = append(out, line)
	}
	return strings.Trim(fewLines(strings.Join(out, "\n")), "\n")
}

// tableAt reads the table that starts at a line, or nil when none does.
func tableAt(line string, next []string) [][]string {
	head, ok := tableCells(line)
	if !ok || len(next) == 0 {
		return nil
	}
	cols, ok := tableCells(next[0])
	for _, c := range cols {
		ok = ok && columnLineRe.MatchString(c)
	}
	if !ok {
		return nil
	}
	rows := [][]string{head, cols}
	for _, l := range next[1:] {
		r, ok := tableCells(l)
		if !ok {
			break
		}
		rows = append(rows, r)
	}
	return rows
}

// join puts an empty line between the parts that hold text.
func join(parts ...string) string {
	var out []string
	for _, p := range parts {
		if p != "" {
			out = append(out, p)
		}
	}
	return strings.Join(out, "\n\n")
}

// plainName is a Canvas name without the unit code in front of it.
func plainName(name string) string {
	s := strip(name)
	return or(strip(noPrefix(s)), s)
}
