package core

import (
	"math"
	"sort"
)

// Grades is Canvas's grade arithmetic, as its own calculator does it: group weights, points, drop rules,
// zero-point extra credit, excused and unmarked work. Canvas hides the unit total at some universities,
// so easel computes it and labels it as its own.
type Grades struct {
	weighted    bool
	groups      []*gradeGroup
	unsupported []string
}

type gradeGroup struct {
	g      *Map
	weight float64
	items  []gradeItem
	rules  *Map
}

type gradeItem struct {
	a      *Map
	points float64
	score  any // nil until marked
}

// marked is one score that counts: points earned, points possible and the assignment.
type marked struct {
	score, points float64
	aid           any
}

func newGrades(b *Map) *Grades {
	G := &Grades{weighted: b.T("group_weights") || b.M("course").T("apply_group_weights")}
	byGroup, order := map[any][]gradeItem{}, []any{}
	for _, a := range b.Ms("assignments") {
		types := a.L("submission_types")
		if a.T("omit_from_final_grade") || a.Get("published") == false || a.S("grading_type") == "not_graded" ||
			len(types) == 1 && types[0] == "not_graded" {
			continue
		}
		p, s := a.Get("points_possible"), a.M("submission")
		if !isNum(p) || num(p) < 0 || s.T("excused") {
			continue
		}
		score := s.Get("score")
		if !isNum(score) || s.S("workflow_state") == "pending_review" {
			score = nil
		}
		k := id(a.Get("assignment_group_id"))
		if _, ok := byGroup[k]; !ok {
			order = append(order, k)
		}
		byGroup[k] = append(byGroup[k], gradeItem{a, num(p), score})
	}
	gs := b.Ms("assignment_groups")
	sort.SliceStable(gs, func(i, j int) bool { return num(gs[i].Get("position")) < num(gs[j].Get("position")) })
	for _, g := range gs {
		k := id(g.At("id"))
		items := byGroup[k]
		delete(byGroup, k)
		w := num(g.Get("group_weight"))
		if len(items) == 0 && !(G.weighted && w != 0) {
			continue
		}
		rules := g.M("rules")
		for _, r := range rules.Keys() {
			if r != "drop_lowest" && r != "drop_highest" && r != "never_drop" {
				G.unsupported = append(G.unsupported, str(g.Get("name"))+": rule "+r)
			}
		}
		G.groups = append(G.groups, &gradeGroup{g, w, items, rules})
	}
	other := []gradeItem{} // assignments whose group Canvas did not list
	for _, k := range order {
		other = append(other, byGroup[k]...)
		delete(byGroup, k)
	}
	if len(other) > 0 {
		G.groups = append(G.groups, &gradeGroup{newMap("id", nil, "name", "Other"), 0, other, nil})
	}
	return G
}

// dropAssignments applies Canvas's drop rules as its grade calculator does (AssignmentGroupGradeCalculator.ts) and
// returns the positions to drop. With unequal point values, Canvas keeps the set that gives the best group total
// (Kane and Kane, "Dropping Lowest Grades"). With equal values, it drops the lowest scores.
func dropAssignments(items []marked, rules *Map) map[int]bool {
	low, high := int(num(rules.Get("drop_lowest"))), int(num(rules.Get("drop_highest")))
	if low == 0 && high == 0 || len(items) == 0 {
		return nil
	}
	never := set(strs(rules.L("never_drop"))...)
	var cannot, can []dropItem
	pointed, most := false, 0.0
	for i, x := range items {
		if never[str(x.aid)] {
			cannot = append(cannot, dropItem{x, i})
			continue
		}
		can = append(can, dropItem{x, i})
		pointed = pointed || x.points > 0
		most = math.Max(most, x.points)
	}
	if len(can) == 0 {
		return nil
	}
	low = min(low, len(can)-1)
	if low+high >= len(can) {
		high = 0
	}
	keepHighest := len(can) - low
	keepLowest := keepHighest - high
	var kept []dropItem
	if pointed {
		kept = keepBest(can, keepHighest, false, cannot, most)
		kept = keepBest(kept, keepLowest, true, cannot, most)
	} else {
		ordered := append([]dropItem(nil), can...)
		sort.SliceStable(ordered, func(i, j int) bool {
			a, b := ordered[i], ordered[j]
			return a.score < b.score || a.score == b.score && num(a.aid) < num(b.aid)
		})
		kept = ordered[len(ordered)-keepHighest:][:keepLowest]
	}
	drop := map[int]bool{}
	for _, x := range can {
		drop[x.at] = true
	}
	for _, x := range kept {
		delete(drop, x.at)
	}
	return drop
}

type dropItem struct {
	marked
	at int
}

func keepBest(subs []dropItem, keep int, asc bool, cannot []dropItem, most float64) []dropItem {
	keep = max(1, keep)
	if len(subs) <= keep {
		return subs
	}
	var grades, possible, earned, extra []float64
	for _, x := range append(append([]dropItem(nil), subs...), cannot...) {
		if x.points != 0 {
			grades = append(grades, x.score/x.points)
			possible = append(possible, x.points)
			earned = append(earned, x.score)
		} else {
			extra = append(extra, x.score)
		}
	}
	sort.Float64s(grades)
	qLow, qHigh := 0.0, 0.0
	if len(grades) > 0 {
		qLow, qHigh = grades[0], grades[len(grades)-1]
	}
	if len(extra) > 0 {
		qHigh = 0
		if p := total(possible); p != 0 {
			qHigh = (math.Max(p, total(earned)) + total(extra)) / p
		}
	}
	type rated struct {
		r float64
		x dropItem
	}
	// float64() stops the compiler from joining a product and a sum on some processors, which would round differently.
	bigF := func(q float64) (float64, []dropItem) {
		rs := make([]rated, len(subs))
		for i, x := range subs {
			rs[i] = rated{x.score - float64(q*x.points), x}
		}
		sort.SliceStable(rs, func(i, j int) bool {
			a, b := rs[i].r, rs[j].r
			if a != b {
				return a < b == asc
			}
			return num(rs[i].x.aid) < num(rs[j].x.aid)
		})
		var kept []dropItem
		var a, b []float64
		for _, r := range rs[:keep] {
			kept, a = append(kept, r.x), append(a, r.r)
		}
		for _, x := range cannot {
			b = append(b, x.score-float64(q*x.points))
		}
		return total(a) + total(b), kept
	}
	qMid := (qLow + qHigh) / 2
	x, kept := bigF(qMid)
	threshold := 0.0
	if most != 0 {
		threshold = 1 / (2 * float64(keep) * (most * most))
	}
	for qHigh-qLow >= threshold {
		if x < 0 {
			qHigh = qMid
		} else {
			qLow = qMid
		}
		qMid = (qLow + qHigh) / 2
		if qMid == qHigh || qMid == qLow {
			break
		}
		x, kept = bigF(qMid)
	}
	return kept
}

func (g *gradeGroup) scores(fill *float64) []marked {
	out := []marked{}
	for _, it := range g.items {
		if it.score != nil {
			out = append(out, marked{num(it.score), it.points, it.a.At("id")})
		} else if fill != nil {
			out = append(out, marked{*fill * it.points, it.points, it.a.At("id")})
		}
	}
	return out
}

// result gives the points earned and possible in a group after the drop rules. fill = nil leaves unmarked work out;
// a number counts it at that fraction of its points.
func (g *gradeGroup) result(fill *float64) (earned, possible float64) {
	items := g.scores(fill)
	drop := dropAssignments(items, g.rules)
	var e, p []float64
	for i, x := range items {
		if !drop[i] {
			e, p = append(e, x.score), append(p, x.points)
		}
	}
	return total(e), total(p)
}

// dropped gives the ids of the marked assessments that the drop rules leave out today.
func (g *gradeGroup) dropped() []any {
	items := g.scores(nil)
	drop := dropAssignments(items, g.rules)
	ids := []any{}
	for i, x := range items {
		if drop[i] {
			ids = append(ids, x.aid)
		}
	}
	return setOrder(ids)
}

// setOrder puts whole numbers in the order in which Python 3 goes through a set of them. The Grades note lists dropped
// assessments in that order, so a change of order here would rewrite the note for no reason.
func setOrder(ids []any) []any {
	type slot struct {
		used bool
		n    uint64
		v    any
	}
	table, used := make([]slot, 8), 0
	put := func(t []slot, n uint64, v any) bool {
		mask, perturb := uint64(len(t)-1), n
		for i := n & mask; ; {
			last := i
			if i+9 <= mask {
				last = i + 9
			}
			for j := i; j <= last; j++ {
				if !t[j].used {
					t[j] = slot{true, n, v}
					return true
				}
				if t[j].n == n {
					return false
				}
			}
			perturb >>= 5
			i = (i*5 + 1 + perturb) & mask
		}
	}
	for _, v := range ids {
		n, ok := id(v).(int64)
		if !ok || n < 0 {
			return ids
		}
		if !put(table, uint64(n)%(1<<61-1), v) {
			continue
		}
		used++
		if used*5 >= (len(table)-1)*3 {
			size := 8
			for size <= used*4 {
				size *= 2
			}
			bigger := make([]slot, size)
			for _, s := range table {
				if s.used {
					put(bigger, s.n, s.v)
				}
			}
			table = bigger
		}
	}
	out := []any{}
	for _, s := range table {
		if s.used {
			out = append(out, s.v)
		}
	}
	return out
}

// total gives the unit percentage as a fraction. fill is the fraction for unmarked work (nil leaves it out). empty is
// the fraction for weighted groups that have no Canvas assessments yet (nil leaves them out).
func (G *Grades) total(fill, empty *float64) (float64, bool) {
	if G.weighted {
		score, full := 0.0, 0.0
		for _, g := range G.groups {
			if e, p := g.result(fill); p > 0 {
				score += g.weight * e / p
				full += g.weight
			} else if len(g.items) == 0 && empty != nil && g.weight != 0 {
				score += float64(g.weight * *empty)
				full += g.weight
			}
		}
		if full == 0 {
			return 0, false
		}
		if full < 100 { // Canvas scales the marked groups up to 100; over 100 it does not
			score = score * 100 / full
		}
		return score / 100, true
	}
	e, p := 0.0, 0.0
	for _, g := range G.groups {
		ge, gp := g.result(fill)
		e, p = e+ge, p+gp
	}
	if p == 0 {
		return 0, false
	}
	return e / p, true
}

func (G *Grades) at(x float64) (float64, bool) { return G.total(&x, &x) }

func (G *Grades) hasUnmarked() bool {
	for _, g := range G.groups {
		for _, it := range g.items {
			if it.score == nil {
				return true
			}
		}
		if G.weighted && len(g.items) == 0 && g.weight != 0 {
			return true
		}
	}
	return false
}

const hair = 1e-9 // sums of fractions miss a grade boundary by less than this

// need says what the remaining work must reach to finish at the threshold.
func (G *Grades) need(threshold float64) string {
	zero, ok := G.at(0)
	all, ok2 := G.at(1)
	switch {
	case !ok || !ok2:
		return "n/a"
	case zero+hair >= threshold:
		return "already secured"
	case all+hair < threshold:
		return "out of reach"
	}
	lo, hi := 0.0, 1.0
	for range 40 {
		mid := (lo + hi) / 2
		if t, _ := G.at(mid); t >= threshold {
			hi = mid
		} else {
			lo = mid
		}
	}
	return pct(hi)
}

// weightOf gives the share of the unit that one assessment carries, where Canvas makes it knowable.
func (G *Grades) weightOf(a *Map) (float64, bool) {
	sum := func(g *gradeGroup) (xs []float64) {
		for _, x := range g.items {
			xs = append(xs, x.points)
		}
		return
	}
	for _, g := range G.groups {
		for _, it := range g.items {
			if !same(it.a.At("id"), a.At("id")) {
				continue
			}
			if G.weighted {
				tot := total(sum(g))
				var ws []float64
				for _, x := range G.groups {
					if len(x.items) > 0 || x.weight != 0 {
						ws = append(ws, x.weight)
					}
				}
				all := total(ws)
				if all < 100 {
					all = when100(all != 0)
				}
				if tot == 0 || all == 0 {
					return 0, false
				}
				return (g.weight / all) * (it.points / tot), true
			}
			var xs []float64
			for _, x := range G.groups {
				xs = append(xs, sum(x)...)
			}
			if tot := total(xs); tot != 0 {
				return it.points / tot, true
			}
			return 0, false
		}
	}
	return 0, false
}

func when100(ok bool) float64 {
	if ok {
		return 100
	}
	return 0
}

// scale is the list of grade names with the lowest fraction for each, highest first.
type scale struct {
	title, source string
	data          []band
}

type band struct {
	name string
	from float64
}

func bands(l []any) []band {
	out := []band{}
	for _, x := range l {
		if p := asList(x); len(p) == 2 {
			out = append(out, band{str(p[0]), num(p[1])})
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].from > out[j].from })
	return out
}

func scaleOf(b *Map) *scale {
	if s := b.M("course").M("grading_scheme"); s.T("data") {
		return &scale{or(s.S("title"), "Canvas grading scheme"), "Canvas", bands(s.L("data"))}
	}
	if cfg := loadConfig().M("hosts").M(hostOf(origin)); cfg.T("scale") {
		return &scale{or(cfg.S("scale_title"), "Your grade scale"), "you", bands(cfg.L("scale"))}
	}
	return nil
}

func (s *scale) band(fraction float64) string {
	if s == nil || len(s.data) == 0 {
		return ""
	}
	for _, b := range s.data {
		if fraction+hair >= b.from {
			return b.name
		}
	}
	return s.data[len(s.data)-1].name
}
