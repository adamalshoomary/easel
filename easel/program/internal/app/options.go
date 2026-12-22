package app

import (
	"fmt"
	"strconv"
	"strings"
)

// options are the words and flags of one command.
type options struct {
	cmd                                                                                      string
	words                                                                                    []string
	root, target, canvas, run, path, set, title                                              string
	port, max                                                                                int
	media, tidy, noFeedback, refreshFeedback, resetEdited, full, noUpdate, agent, background bool
}

type flag struct {
	name string
	set  func(o *options, v string) error // for a flag with a value
	on   func(o *options)                 // for a flag with none
}

func text(name string, at func(o *options) *string) flag {
	return flag{name: name, set: func(o *options, v string) error { *at(o) = v; return nil }}
}

func number(name string, at func(o *options) *int) flag {
	return flag{name: name, set: func(o *options, v string) (err error) { *at(o), err = strconv.Atoi(v); return }}
}

func yes(name string, at func(o *options) *bool) flag {
	return flag{name: name, on: func(o *options) { *at(o) = true }}
}

var (
	rootFlag   = text("root", func(o *options) *string { return &o.root })
	targetFlag = text("target", func(o *options) *string { return &o.target })
	canvasFlag = text("canvas", func(o *options) *string { return &o.canvas })
	runFlag    = text("run", func(o *options) *string { return &o.run })
	tidyFlag   = yes("tidy", func(o *options) *bool { return &o.tidy })
	resetFlag  = yes("reset-edited", func(o *options) *bool { return &o.resetEdited })
	agentFlag  = yes("agent", func(o *options) *bool { return &o.agent })

	runFlags = []flag{rootFlag, targetFlag, canvasFlag, runFlag, tidyFlag, resetFlag, agentFlag,
		number("port", func(o *options) *int { return &o.port }),
		yes("media", func(o *options) *bool { return &o.media }),
		yes("no-feedback", func(o *options) *bool { return &o.noFeedback }),
		yes("refresh-feedback", func(o *options) *bool { return &o.refreshFeedback }),
		yes("full", func(o *options) *bool { return &o.full }),
		yes("no-update", func(o *options) *bool { return &o.noUpdate }),
		yes("background", func(o *options) *bool { return &o.background })}
)

// spec says what a command takes: the name of its words, or "" for none, and its flags.
type spec struct {
	words string
	flags []flag
}

var commands = map[string]spec{
	"run":    {"unit codes", runFlags},
	"start":  {"unit codes", runFlags},
	"_serve": {"unit codes", runFlags},
	"signin": {"", []flag{canvasFlag, agentFlag}}, "bookmark": {"", []flag{canvasFlag, agentFlag}},
	"install":   {"", []flag{agentFlag, text("path", func(o *options) *string { return &o.path })}},
	"wait":      {"", []flag{runFlag, number("max", func(o *options) *int { return &o.max })}},
	"viewer-js": {},
	"scale":     {"", []flag{canvasFlag, text("set", func(o *options) *string { return &o.set }), text("title", func(o *options) *string { return &o.title })}},
	"rebuild":   {"one bundle", []flag{targetFlag, canvasFlag, tidyFlag, resetFlag}},
	"refresh":   {"unit codes", []flag{rootFlag, resetFlag}},
	"version":   {}, "update": {}, "help": {}, "_skill": {},
}

// parse reads a command line. Words and flags come in any order, and a value follows its flag after a space or a =.
// Words that name no command are unit codes for an update: the student types `easel IFB201 IFB220`.
func parse(args []string) (*options, error) {
	o := &options{port: firstPort, max: followMax}
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" {
		o.cmd = "help"
		return o, nil
	}
	o.cmd = "run"
	if _, ok := commands[args[0]]; ok {
		o.cmd, args = args[0], args[1:]
	}
	c := commands[o.cmd]
	for i := 0; i < len(args); i++ {
		a := args[i]
		if !strings.HasPrefix(a, "-") || a == "-" {
			o.words = append(o.words, a)
			continue
		}
		name, value, joined := strings.Cut(strings.TrimLeft(a, "-"), "=")
		var f *flag
		for j := range c.flags {
			if c.flags[j].name == name {
				f = &c.flags[j]
			}
		}
		switch {
		case name == "help" || name == "h":
			o.cmd = "help"
			return o, nil
		case f == nil:
			return nil, fmt.Errorf("easel does not know the option %s", a)
		case f.on != nil && joined:
			return nil, fmt.Errorf("the option --%s takes no value", name)
		case f.on != nil:
			f.on(o)
			continue
		case !joined:
			if i++; i == len(args) {
				return nil, fmt.Errorf("the option --%s needs a value", name)
			}
			value = args[i]
		}
		if err := f.set(o, value); err != nil {
			return nil, fmt.Errorf("the option --%s does not take %q", name, value)
		}
	}
	switch {
	case c.words != "" && len(o.words) == 0:
		return nil, fmt.Errorf("give the %s after easel", c.words)
	case c.words == "" && len(o.words) > 0:
		return nil, fmt.Errorf("easel %s takes no word %q", o.cmd, o.words[0])
	case o.path != "" && o.path != "yes" && o.path != "no":
		return nil, fmt.Errorf("the option --path takes yes or no")
	}
	return o, nil
}

// pass gives the flags of an update for another easel program.
func (o *options) pass() []string {
	var out []string
	for _, x := range []struct {
		name string
		on   bool
	}{{"media", o.media}, {"tidy", o.tidy}, {"no-feedback", o.noFeedback}, {"refresh-feedback", o.refreshFeedback}, {"reset-edited", o.resetEdited}, {"full", o.full}} {
		if x.on {
			out = append(out, "--"+x.name)
		}
	}
	if o.target != "" {
		out = append(out, "--target", o.target)
	}
	return out
}

func usage() string {
	line := func(cmd, what string) string { return fmt.Sprintf("  %-32s %s", cmd, what) }
	return strings.Join([]string{
		"easel copies your Canvas units into Markdown notes.",
		line(example(), "update the notes for these units"),
		line(command("signin"), "sign in to Canvas again, in easel's own Chrome window"),
		line(command("bookmark"), "use a bookmark in your own Chrome, with no saved sign-in"),
		line(command("update"), "install the newest easel now"),
		"Add --full to read everything on Canvas again, or --media to download video and audio too.",
	}, "\n")
}

func example() string { return command("") + " IFB201 IFB220" }
