package core

import (
	"path/filepath"
	"strings"
)

// summaryText is what the chat or the terminal shows at the end of a run: a line for the run, two lines for each unit,
// then what needs the student. feedbackMissing says that the document viewer step sent nothing back.
func summaryText(units []*Unit, seconds float64, feedbackMissing bool) string {
	done, how := 0, map[string]bool{}
	for _, u := range units {
		if u.Done {
			done++
			how[checkText(u.bundle)] = true
		}
	}
	// How Canvas was checked: once in the first line when every unit agrees, else on each unit's line.
	one := ""
	if len(how) == 1 {
		for one = range how {
		}
	}
	lines := []string{"easel " + Version + ": " + str(done) + " of " + str(len(units)) + " unit" + plural(len(units)) + " updated in " + fixed(seconds, 0) + " s" + when(one != "", ", "+one) + "."}
	var needs []string
	need := func(s string) {
		if !has(needs, s) {
			needs = append(needs, s)
		}
	}
	roots := map[string]bool{}
	for _, u := range units {
		if u.Target != "" {
			roots[filepath.Dir(u.Target)] = true
		}
		switch {
		case u.Done:
			line, _, _ := strings.Cut(u.Summary, "\n")
			if c := checkText(u.bundle); c != "" && one == "" {
				line = strings.TrimSuffix(line, ".") + "; " + c + "."
			}
			// The chat says nothing about a note that the student edited (owner, 2026-10-07): students update notes by hand
			// when their university changes its rules, such as when Gen AI is allowed.
			lines = append(lines, "- "+line, "  "+u.coverageLine)
			if n := u.checks.linksBad; n > 0 {
				need(u.Code + ": " + str(n) + " broken link(s), see .easel/report.txt")
			}
			if n := u.checks.userChanged; n > 0 {
				need(u.Code + ": " + str(n) + " of your own files changed during the run, see .easel/report.txt")
			}
			if len(u.incomplete) > 0 {
				need(u.Code + ": the update is incomplete, run easel again later")
			}
			if n := u.checks.personal; n > 0 {
				need(u.Code + ": your text under My notes changed in " + str(n) + " note(s), see .easel/report.txt and .easel/backups")
			}
			if _, marks := u.plan.grades.total(nil, nil); marks && u.plan.scale == nil {
				need("SCALE_NEEDED " + hostOf(origin))
			}
		case u.Stopped != "": // the run stopped before this unit wrote its notes: they stay as they were
			lines = append(lines, "- "+u.Code+": not updated: "+u.Stopped+".")
		default:
			why, _, _ := strings.Cut(strip(or(u.Err, "did not finish")), "\n")
			lines = append(lines, "- "+u.Code+": FAILED: "+head(why, 200))
		}
	}
	if feedbackMissing {
		need("annotated feedback was not received from the browser")
	}
	if len(needs) > 0 {
		lines = append(lines, "Needs you: "+strings.Join(needs, "; ")+".")
	}
	if len(roots) > 0 {
		lines = append(lines, "Notes: "+strings.Join(sorted(roots), "; "))
	}
	return strings.Join(first(lines, 20), "\n")
}
