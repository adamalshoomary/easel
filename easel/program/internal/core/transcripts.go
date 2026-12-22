package core

import (
	"fmt"
	"math"
	"path/filepath"
	"strconv"
	"strings"
)

// Canvas keeps a subtitle track for many of the videos it hosts. The browser script puts each track in the bundle under
// "media". This file turns a track into paragraphs with a time at the start of each one.

type cue struct {
	start, end float64
	text       string
}

type paragraph struct {
	start    float64
	who, say string
}

var (
	transcriptRe = rx(`(?m)^([ \t]*)TRANSCRIPT:(att|obj):([\w-]+)$`)
	cueTimeRe    = rx(`(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?`)
	mediaExtRe   = rx(`(?i)\.(mp4|m4v|m4a|mp3|mov|webm|wav|ogg|avi|wmv|mkv|aac|flac)\n?\z`)
	blankLinesRe = rx(`\n{2,}`)
	speakerRe    = rx(`^([A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3}): `)
	sentenceRe   = rx(`[.!?]["'”’)\]]*\z`)
)

func cueSeconds(s string) float64 {
	m := cueTimeRe.FindStringSubmatch(s)
	if m == nil {
		return 0
	}
	n := func(s string) int { x, _ := strconv.Atoi(s); return x }
	return float64(n(m[1])*3600+n(m[2])*60+n(m[3])) + float64(n((m[4] + "000")[:max(3, len(m[4]))]))/1000
}

// parseCues reads WebVTT or SRT text. It drops tags such as <v Name> and <c>.
func parseCues(s string) []cue {
	var out []cue
	for _, block := range blankLinesRe.Split(strings.TrimLeft(unixLines(s), "\ufeff"), -1) {
		lines := strings.Split(block, "\n")
		for i, l := range lines {
			a, b, ok := strings.Cut(l, "-->")
			if !ok {
				continue
			}
			b, _, _ = strings.Cut(strip(b), " ")
			start, end := cueSeconds(a), cueSeconds(b)
			var said []string
			for _, l := range lines[i+1:] {
				if l = strip(l); l != "" {
					said = append(said, l)
				}
			}
			if t := strip(oneSpace(unescape(noTags(strings.Join(said, " "))))); t != "" {
				out = append(out, cue{start, math.Max(end, start), t})
			}
			break
		}
	}
	return out
}

// mergeRolling keeps each phrase once. Rolling captions repeat the end of one cue at the start of the next.
func mergeRolling(cues []cue) []cue {
	var out []cue
	for _, c := range cues {
		if len(out) > 0 {
			p := &out[len(out)-1]
			if strings.HasSuffix(p.text, c.text) {
				p.end = c.end
				continue
			}
			if strings.HasPrefix(c.text, p.text) {
				p.end, p.text = c.end, c.text
				continue
			}
			was, is := strings.Split(p.text, " "), strings.Split(c.text, " ")
			for k := min(len(was), len(is), 12); k > 2; k-- {
				if strings.Join(was[len(was)-k:], " ") == strings.Join(is[:k], " ") {
					c.text = strings.Join(is[k:], " ")
					break
				}
			}
			if c.text == "" {
				p.end = c.end
				continue
			}
		}
		out = append(out, c)
	}
	return out
}

// splitSpeaker takes the name off a caption. Zoom and Teams start each cue with "Name: ".
func splitSpeaker(s string) (who, said string) {
	if m := speakerRe.FindStringSubmatch(s); m != nil && runeLen(m[1]) <= 40 {
		if rest := s[len(m[0]):]; rest != "" && strings.IndexFunc(rest, isSpace) != 0 {
			return m[1], rest
		}
	}
	return "", s
}

// paragraphs joins cues. A paragraph ends when the speaker changes, at a silence over 3 seconds, or at a sentence end
// once it is 60 seconds long.
func paragraphs(cues []cue) []paragraph {
	var out []paragraph
	var end float64
	var last string
	for _, c := range cues {
		who, said := splitSpeaker(c.text)
		if said == "" {
			continue
		}
		if len(out) > 0 {
			p := &out[len(out)-1]
			if !(who != "" && who != p.who || c.start-end > 3 || c.start-p.start >= 60 && sentenceRe.MatchString(last)) {
				p.say += " " + said
				end, last = c.end, said
				continue
			}
		}
		out = append(out, paragraph{c.start, who, said})
		end, last = c.end, said
	}
	return out
}

func clockText(sec float64) string {
	n := int(sec)
	return fmt.Sprintf("%d:%02d:%02d", n/3600, n%3600/60, n%60)
}

func durationText(sec float64) string {
	m := int(math.RoundToEven(sec / 60))
	if m < 60 {
		return str(max(m, 1)) + " min"
	}
	return fmt.Sprintf("%d h %02d min", m/60, m%60)
}

// chooseTrack picks the track in the student's Canvas language, else English, else the first one with text.
func chooseTrack(tracks []*Map, locale string) *Map {
	var full []*Map
	for _, t := range tracks {
		if strip(t.S("content")) != "" {
			full = append(full, t)
		}
	}
	if len(full) == 0 {
		return nil
	}
	locale = lower(locale)
	lang, _, _ := strings.Cut(locale, "-")
	for _, pick := range []func(string) bool{
		func(l string) bool { return locale != "" && l == locale },
		func(l string) bool { return lang != "" && strings.HasPrefix(l, lang) },
		func(l string) bool { return strings.HasPrefix(l, "en") },
	} {
		for _, t := range full {
			if pick(lower(t.S("locale"))) {
				return t
			}
		}
	}
	return full[0]
}

// textPlan is one file that easel makes: the transcript of a video, or the text of a deck or document.
type textPlan struct {
	key, path, title, text, duration, note, kind, err string
	fm                                                *Map
	words, slides                                     int
	missing                                           bool
	status                                            any
	sha                                               any
}

type textPlans struct {
	order []*textPlan
	byKey map[string]*textPlan
}

func (t *textPlans) add(p *textPlan) {
	if t.byKey == nil {
		t.byKey = map[string]*textPlan{}
	}
	t.byKey[p.key] = p
	t.order = append(t.order, p)
}

func (P *Planner) planTranscripts() {
	media := P.b.M("media")
	claimed := map[string]bool{}
	for _, n := range P.notes {
		for _, m := range transcriptRe.FindAllStringSubmatch(n.text(), -1) {
			key, mid := m[2]+":"+m[3], m[3]
			if P.transcripts.byKey[key] != nil {
				continue
			}
			v := media.M(key)
			if v.Len() == 0 {
				kind := "object"
				if m[2] == "att" {
					kind = "attachment"
				}
				v = newMap("kind", kind, "id", mid)
			}
			p := &textPlan{key: key, note: n.title, title: or(strip(mediaExtRe.ReplaceAllString(strip(v.S("title")), "")), "Video "+mid)}
			P.transcripts.add(p)
			if !p.transcribe(P.u, v, chooseTrack(v.Ms("tracks"), P.b.S("student_locale"))) {
				p.missing, p.status = true, v.Get("status")
				continue
			}
			folder := filepath.Join(P.T, "Files", P.folderOf(n), "Transcripts")
			p.path = filepath.Join(folder, cleanFileName(p.title)+".md")
			if claimed[lower(p.path)] {
				p.path = filepath.Join(folder, cleanFileName(p.title)+"-"+mid+".md")
			}
			claimed[lower(p.path)] = true
		}
	}
}

// transcribe fills in the text of a transcript file. It is false when the track holds no words.
func (p *textPlan) transcribe(u *Unit, m, track *Map) bool {
	cues := mergeRolling(parseCues(track.S("content")))
	paras := paragraphs(cues)
	if len(paras) == 0 {
		return false
	}
	kind, mid := str(m.Get("kind")), str(m.Get("id"))
	url := origin + "/media_objects_iframe/" + mid
	if kind == "attachment" {
		url = origin + "/media_attachments_iframe/" + mid
	}
	var lines []string
	for _, x := range paras {
		lines = append(lines, "**["+clockText(x.start)+"]**"+when(x.who != "", " **"+x.who+":**")+" "+x.say)
	}
	body := strings.Join(lines, "\n\n")
	end := 0.0
	for _, c := range cues {
		end = math.Max(end, c.end)
	}
	p.words, p.duration = countWords(body), durationText(end)
	p.fm = newMap("easel", "transcript", "unit", u.Code, "canvas", url, "media", kind+":"+mid, "language", track.Get("locale"),
		"kind", track.Get("kind"), "words", p.words, "duration", p.duration)
	p.text = "# " + p.title + "\n\n*Transcript from the Canvas " + or(track.S("kind"), "track") +
		when(track.T("locale"), " ("+track.S("locale")+")") + ". Times are hours:minutes:seconds into the video.*\n\n" + body + "\n"
	return true
}
