package core

import (
	"strings"
)

// Settings are the choices that easel keeps in ~/.easel/config.json between runs.
type Settings struct {
	Canvas, Root string
	Bookmark     bool   // runs use the bookmark in the student's own Chrome
	Path         string // the answer about the command path: yes, no or ""
}

// Config reads the settings.
func Config() Settings {
	c := loadConfig()
	return Settings{c.S("canvas"), c.S("root"), c.T("bookmark"), c.S("path")}
}

// Remember changes the settings. It leaves the other entries of the file as they are.
func Remember(change func(*Settings)) {
	c := loadConfig()
	s := Config()
	change(&s)
	put := func(k string, v any) {
		if truthy(v) {
			c.Set(k, v)
		} else {
			c.Del(k)
		}
	}
	put("canvas", s.Canvas)
	put("root", s.Root)
	put("bookmark", s.Bookmark)
	put("path", s.Path)
	saveConfig(c)
}

// AnyFolder is true when a folder for one of the units sits in or below root.
func AnyFolder(root string, codes []string) bool {
	for _, c := range codes {
		if findTarget(root, c, "") != "" {
			return true
		}
	}
	return false
}

// FolderSite is the Canvas site that the units' own records name, or "".
func FolderSite(root, target string, codes []string) string {
	for _, c := range codes {
		dir := target
		if dir == "" {
			dir = findTarget(root, c, "")
		}
		if dir != "" {
			if m, _, _ := loadManifest(dir); m.T("canvas") {
				return m.S("canvas")
			}
		}
	}
	return ""
}

// Place is where one unit's notes are, before a run.
type Place struct {
	Code, Folder, Mode string
	Old                bool // easel's predecessor wrote the folder
}

// Places finds the folder of each unit. It fails when a folder belongs to another Canvas site.
func Places(canvas, root, target string, codes []string) ([]Place, error) {
	s, err := NewSession("", Options{Canvas: canvas, Root: root, Target: target, Codes: codes})
	if err != nil {
		return nil, err
	}
	var out []Place
	for _, u := range s.Units {
		mode := "update"
		if u.full {
			mode = "full"
		}
		out = append(out, Place{u.Code, u.Target, mode, u.oldFormat == 3})
	}
	return out, nil
}

// SaveScale keeps the student's grade scale for a Canvas site. It returns what it kept, or "" when the text is no scale,
// such as 7:85,6:75,5:65,4:50.
func SaveScale(canvas, s, title string) string {
	pairs, said := parseScale(s)
	if len(pairs) == 0 {
		return ""
	}
	setOrigin(canvas, nil)
	host := hostOf(origin)
	c := loadConfig()
	h := c.Sub("hosts").Sub(host)
	h.Set("scale", pairs)
	if title != "" {
		h.Set("scale_title", title)
	}
	saveConfig(c)
	return "Saved the grade scale for " + host + ": " + said
}

// ScaleText names each grade of a scale with its lowest percentage, or gives "" when the text is no scale.
func ScaleText(s string) string { _, said := parseScale(s); return said }

func parseScale(s string) (pairs []any, said string) {
	var names []string
	for _, part := range strings.Split(s, ",") {
		i := strings.LastIndexByte(part, ':')
		if i < 0 {
			continue
		}
		v, err := parseJSON(strip(part[i+1:]))
		if err != nil || !isNum(v) {
			return nil, ""
		}
		x := num(v)
		if x > 1 {
			x /= 100
		}
		name := strip(part[:i])
		pairs = append(pairs, []any{name, x})
		names = append(names, name+" from "+pct(x))
	}
	return pairs, strings.Join(names, ", ")
}

// Host is the host of the run's Canvas site, such as canvas.example.edu.
func Host(canvas string) string { return hostOf(canvas) }

// Quote escapes a text for a web address, apart from letters, digits and the characters in safe.
func Quote(s, safe string) string { return quote(s, safe) }
