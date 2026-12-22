// Package core holds easel's rules: what a note says, who owns each line of it, and where it goes.
//
// The first version of easel was a Python program. Students' folders hold notes, hashes and records that it wrote,
// so this package writes the same bytes. Where a Python rule decides a byte, the helper here says so.
package core

import (
	"fmt"
	"math"
	"math/big"
	"strconv"
	"strings"
)

// Map is a JSON object that keeps the order of its keys. The records in .easel/ depend on that order.
// Every read works on a nil Map, so a chain of missing objects reads as empty.
type Map struct {
	keys []string
	vals map[string]any
}

func newMap(kv ...any) *Map {
	m := &Map{vals: map[string]any{}}
	for i := 0; i+1 < len(kv); i += 2 {
		m.Set(kv[i].(string), kv[i+1])
	}
	return m
}

func (m *Map) Get(k string) any {
	if m == nil {
		return nil
	}
	return m.vals[k]
}

// At returns a value that must be there. A missing one stops the unit, and its notes stay as they were.
func (m *Map) At(k string) any {
	if !m.Has(k) {
		fail("KeyError", "'%s'", k)
	}
	return m.vals[k]
}

func (m *Map) Has(k string) bool {
	if m == nil {
		return false
	}
	_, ok := m.vals[k]
	return ok
}

func (m *Map) Set(k string, v any) {
	if _, ok := m.vals[k]; !ok {
		m.keys = append(m.keys, k)
	}
	m.vals[k] = v
}

func (m *Map) Del(k string) {
	if !m.Has(k) {
		return
	}
	delete(m.vals, k)
	for i, x := range m.keys {
		if x == k {
			m.keys = append(m.keys[:i:i], m.keys[i+1:]...)
			return
		}
	}
}

func (m *Map) Len() int {
	if m == nil {
		return 0
	}
	return len(m.keys)
}

// Keys returns a copy, so a loop can change the map.
func (m *Map) Keys() []string {
	if m == nil {
		return nil
	}
	return append([]string(nil), m.keys...)
}

func (m *Map) Copy() *Map {
	c := newMap()
	for _, k := range m.Keys() {
		c.Set(k, m.vals[k])
	}
	return c
}

// With returns a copy with some values changed.
func (m *Map) With(kv ...any) *Map {
	c := m.Copy()
	for i := 0; i+1 < len(kv); i += 2 {
		c.Set(kv[i].(string), kv[i+1])
	}
	return c
}

// M, L and S read an object, a list and a text. A missing or empty value reads as an empty one.
func (m *Map) M(k string) *Map   { return asMap(m.Get(k)) }
func (m *Map) L(k string) []any  { return asList(m.Get(k)) }
func (m *Map) S(k string) string { return text(m.Get(k)) }
func (m *Map) T(k string) bool   { return truthy(m.Get(k)) }

// Sub returns the object at k. When there is none, it puts a new one there.
func (m *Map) Sub(k string) *Map {
	if s := asMap(m.Get(k)); s != nil {
		return s
	}
	s := newMap()
	m.Set(k, s)
	return s
}

func (m *Map) add(k string, n int64) {
	v, _ := m.Get(k).(int64)
	m.Set(k, v+n)
}

func (m *Map) push(k string, v any) { m.Set(k, append(m.L(k), v)) }

func asMap(v any) *Map {
	m, _ := v.(*Map)
	return m
}

func asList(v any) []any {
	l, _ := v.([]any)
	return l
}

// maps gives the objects of a list.
func maps(l []any) []*Map {
	out := make([]*Map, 0, len(l))
	for _, x := range l {
		if m := asMap(x); m != nil {
			out = append(out, m)
		}
	}
	return out
}

func (m *Map) Ms(k string) []*Map { return maps(m.L(k)) }

func strs(l []any) []string {
	out := make([]string, 0, len(l))
	for _, x := range l {
		out = append(out, str(x))
	}
	return out
}

func anys(l []string) []any {
	out := make([]any, 0, len(l))
	for _, x := range l {
		out = append(out, x)
	}
	return out
}

// ---- errors

// Failure stops the work on one unit. Its kind is the word that reports have always shown.
type Failure struct {
	Kind, Msg string
	cause     error
}

func (f Failure) Error() string { return f.Msg }
func (f Failure) Unwrap() error { return f.cause }

func fail(kind, format string, a ...any) {
	msg := format
	if len(a) > 0 {
		msg = fmt.Sprintf(format, a...)
	}
	panic(Failure{Kind: kind, Msg: msg})
}

func must(err error) {
	if err != nil {
		panic(Failure{"OSError", err.Error(), err})
	}
}

// guard runs f and returns the failure that stopped it, if any.
func guard(f func()) (err error) {
	defer func() {
		if r := recover(); r != nil {
			if e, ok := r.(Failure); ok {
				err = e
				return
			}
			err = Failure{Kind: "InternalError", Msg: fmt.Sprint(r)}
			if debugPanics {
				panic(r)
			}
		}
	}()
	f()
	return nil
}

var debugPanics bool

// ---- values

func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case int64:
		return x != 0
	case int:
		return x != 0
	case float64:
		return x != 0
	case *big.Int:
		return x.Sign() != 0
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case *Map:
		return x.Len() > 0
	}
	return true
}

func isNum(v any) bool {
	switch v.(type) {
	case bool, int, int64, float64, *big.Int:
		return true
	}
	return false
}

func isInt(v any) bool {
	switch v.(type) {
	case bool, int, int64, *big.Int:
		return true
	}
	return false
}

func num(v any) float64 {
	switch x := v.(type) {
	case bool:
		if x {
			return 1
		}
	case int:
		return float64(x)
	case int64:
		return float64(x)
	case float64:
		return x
	case *big.Int:
		f, _ := new(big.Float).SetInt(x).Float64()
		return f
	case string:
		f, err := strconv.ParseFloat(strip(x), 64)
		if err == nil {
			return f
		}
	}
	return 0
}

// same compares two values as JSON values: 1 and 1.0 are the same number.
func same(a, b any) bool {
	if isNum(a) && isNum(b) {
		return num(a) == num(b)
	}
	switch x := a.(type) {
	case nil:
		return b == nil
	case string:
		y, ok := b.(string)
		return ok && x == y
	case []any:
		y, ok := b.([]any)
		if !ok || len(x) != len(y) {
			return false
		}
		for i := range x {
			if !same(x[i], y[i]) {
				return false
			}
		}
		return true
	case *Map:
		y, ok := b.(*Map)
		if !ok || x.Len() != y.Len() {
			return false
		}
		for _, k := range x.Keys() {
			if !y.Has(k) || !same(x.Get(k), y.Get(k)) {
				return false
			}
		}
		return true
	}
	return false
}

// id makes a Canvas id usable as a map key. 9 and 9.0 are the same id; 9 and "9" are not.
func id(v any) any {
	switch x := v.(type) {
	case float64:
		if x == math.Trunc(x) && math.Abs(x) < 1<<62 {
			return int64(x)
		}
		return x
	case int:
		return int64(x)
	case bool:
		return int64(num(x))
	case *big.Int:
		return "big:" + x.String()
	case string, int64, nil:
		return x
	}
	return fmt.Sprintf("%p", v)
}

// text reads a value that should be text. A missing or empty one reads as "".
func text(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	if !truthy(v) {
		return ""
	}
	return str(v)
}

// str writes a value the way Python's str() does, because old notes hold that form.
func str(v any) string {
	switch x := v.(type) {
	case nil:
		return "None"
	case bool:
		if x {
			return "True"
		}
		return "False"
	case string:
		return x
	case int:
		return strconv.Itoa(x)
	case int64:
		return strconv.FormatInt(x, 10)
	case float64:
		return floatText(x)
	case *big.Int:
		return x.String()
	case []any:
		parts := make([]string, len(x))
		for i, y := range x {
			parts[i] = reprText(y)
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case *Map:
		parts := []string{}
		for _, k := range x.Keys() {
			parts = append(parts, reprText(k)+": "+reprText(x.Get(k)))
		}
		return "{" + strings.Join(parts, ", ") + "}"
	}
	return fmt.Sprint(v)
}

func reprText(v any) string {
	s, ok := v.(string)
	if !ok {
		return str(v)
	}
	q := "'"
	if strings.Contains(s, "'") && !strings.Contains(s, `"`) {
		q = `"`
	}
	r := strings.NewReplacer(`\`, `\\`, "\n", `\n`, "\r", `\r`, "\t", `\t`, q, `\`+q)
	return q + r.Replace(s) + q
}

// floatText is Python's repr of a float: the shortest text that reads back as the same number.
func floatText(f float64) string {
	switch {
	case math.IsNaN(f):
		return "nan"
	case math.IsInf(f, 1):
		return "inf"
	case math.IsInf(f, -1):
		return "-inf"
	}
	e := strconv.FormatFloat(f, 'e', -1, 64)
	exp, _ := strconv.Atoi(e[strings.IndexByte(e, 'e')+1:])
	if exp >= -4 && exp < 16 {
		s := strconv.FormatFloat(f, 'f', -1, 64)
		if !strings.Contains(s, ".") {
			s += ".0"
		}
		return s
	}
	return e
}

// total adds numbers as Python 3.12's sum() does, with a running correction for rounding.
func total(xs []float64) float64 {
	r, c := 0.0, 0.0
	for _, x := range xs {
		t := r + x
		if math.Abs(r) >= math.Abs(x) {
			c += (r - t) + x
		} else {
			c += (x - t) + r
		}
		r = t
	}
	if c != 0 && !math.IsInf(c, 0) && !math.IsNaN(c) {
		return r + c
	}
	return r
}
