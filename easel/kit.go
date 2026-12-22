// Package kit holds the files that the easel program carries inside itself: the skill for coding agents, and the
// scripts that run in a Canvas page.
package kit

import (
	"embed"
	"strings"
)

//go:embed program/skill/SKILL.md
//go:embed skills/easel/VERSION skills/easel/claude-in-chrome.md
//go:embed skills/easel/scripts/scrape.js skills/easel/scripts/viewer.js
var files embed.FS

func read(name string) string {
	b, err := files.ReadFile(name)
	if err != nil {
		panic(err) // the build fails without the file
	}
	return strings.ReplaceAll(string(b), "\r\n", "\n")
}

var version string // a build can set another version, for tests

// Version is the first word of VERSION, such as 5.2.0.
func Version() string {
	if version != "" {
		return version
	}
	return strings.Fields(read("skills/easel/VERSION"))[0]
}

// Scrape is the script that reads Canvas. Viewer is the script for the document viewer.
func Scrape() string { return read("skills/easel/scripts/scrape.js") }
func Viewer() string { return read("skills/easel/scripts/viewer.js") }

// SkillFiles are the files of the skill folder, VERSION last.
func SkillFiles() [][2]string {
	return [][2]string{{"SKILL.md", read("program/skill/SKILL.md")}, {"claude-in-chrome.md", read("skills/easel/claude-in-chrome.md")}, {"VERSION", Version() + "\n"}}
}
