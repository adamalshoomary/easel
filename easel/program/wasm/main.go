//go:build js && wasm

// Command wasm is easel's note writer for a browser. It sets a global function, easelOpen, which gives the calls that
// the page needs. The notes live in memory: the page puts the student's folder in, and takes the changes out.
//
//	disk.put(path, size, time, bytes or a function that returns them)
//	disk.changes()                         [{path, bytes} or {path, from} or {path, gone: true}, ...]
//	open({canvas, root, run, units, full, media, noFeedback})   the settings for scrape.js, as JSON
//	bundle(code, json)                     {need: [...], feedback: [...]} or {error}
//	file(code, id, bytes)                  false for a web page in place of the file
//	failed(code, id, why)
//	write(code)
//	feedback(json)
//	finish()                               {text, units: [{code, folder, ok, error, summary, incomplete, report}]}
//
// Each call returns {error} when it fails. Paths start with "/". easel's own folder is "/state".
package main

import (
	"os"
	"path"
	"strings"
	"syscall/js"
	"time"
	_ "time/tzdata" // the rules of every time zone: a browser gives only today's offset

	kit "github.com/adamalshoomary/easel/easel"
	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

func main() {
	if os.Getenv("EASEL_HOME") == "" {
		os.Setenv("EASEL_HOME", "/state")
	}
	core.Version = kit.Version()
	if v := os.Getenv("EASEL_TEST_VERSION"); v != "" {
		core.Version = v
	}
	zone := js.Global().Get("Intl").Get("DateTimeFormat").New().Call("resolvedOptions").Get("timeZone")
	if zone.Type() == js.TypeString {
		if l, err := time.LoadLocation(zone.String()); err == nil {
			time.Local = l
			core.Now = core.Now.In(l)
		}
	}
	js.Global().Set("easelOpen", js.FuncOf(func(js.Value, []js.Value) any { return newPage() }))
	if ready := js.Global().Get("easelReady"); ready.Type() == js.TypeFunction {
		ready.Invoke()
	}
	select {}
}

func problem(why string) any { return map[string]any{"error": why} }

func newPage() any {
	d := newMemory()
	core.SetDisk(d)
	var s *core.Session
	call := func(f func(a []js.Value) any) js.Func {
		return js.FuncOf(func(_ js.Value, a []js.Value) (out any) {
			defer func() {
				if r := recover(); r != nil {
					if e, ok := r.(error); ok {
						out = problem(e.Error())
						return
					}
					out = problem("easel stopped")
				}
			}()
			return f(a)
		})
	}
	unit := func(f func(u *core.Unit, a []js.Value) any) js.Func {
		return call(func(a []js.Value) any {
			if s != nil {
				if u := s.Unit(a[0].String()); u != nil {
					return f(u, a)
				}
			}
			return problem("no such unit in this run")
		})
	}
	flag := func(o js.Value, name string) bool { return o.Get(name).Truthy() }
	return map[string]any{
		"version": core.Version,
		"disk": map[string]any{
			"put": call(func(a []js.Value) any {
				n := &node{size: int64(a[1].Float()), time: time.UnixMilli(int64(a[2].Float())), old: true}
				if a[3].Type() == js.TypeFunction {
					n.load = a[3]
				} else {
					n.data = bytesOf(a[3])
				}
				d.put(path.Clean(a[0].String()), n)
				return nil
			}),
			"changes": call(func([]js.Value) any { return d.changes() }),
		},
		"open": call(func(a []js.Value) any {
			o, codes := a[0], []string{}
			for i := range o.Get("units").Length() {
				codes = append(codes, o.Get("units").Index(i).String())
			}
			made, err := core.NewSession(o.Get("run").String(), core.Options{Canvas: o.Get("canvas").String(), Root: o.Get("root").String(), Codes: codes,
				FullAsked: flag(o, "full"), Media: flag(o, "media"), NoFeedback: flag(o, "noFeedback"),
				Tidy: flag(o, "tidy"), ResetEdited: flag(o, "resetEdited")})
			if err != nil {
				return problem(err.Error())
			}
			s = made
			return s.Config("easel:")
		}),
		"bundle": unit(func(u *core.Unit, a []js.Value) any {
			answer, _ := u.Bundle(a[1].String())
			return js.Global().Get("JSON").Call("parse", answer)
		}),
		"file": unit(func(u *core.Unit, a []js.Value) any {
			fid := a[1].String()
			if !u.Wants(fid) {
				return problem("the plan does not ask for this file")
			}
			p, err := u.Staging(fid)
			if err != nil {
				return problem(err.Error())
			}
			d.put(p, &node{data: bytesOf(a[2]), time: time.Now()})
			return u.Arrived(fid)
		}),
		"failed": unit(func(u *core.Unit, a []js.Value) any { u.Failed(a[1].String(), a[2].String()); return nil }),
		"write": unit(func(u *core.Unit, _ []js.Value) any {
			u.Write()
			if u.Err != "" {
				return problem(u.Err)
			}
			return nil
		}),
		"expect": call(func(a []js.Value) any { s.Expect(a[0].Int()); return nil }),
		"feedback": call(func(a []js.Value) any {
			if err := s.Feedback(a[0].String()); err != nil {
				return problem(err.Error())
			}
			return nil
		}),
		"finish": call(func([]js.Value) any {
			units := []any{}
			for _, u := range s.Units {
				units = append(units, map[string]any{"code": u.Code, "folder": path.Base(u.Target), "ok": u.Done, "error": strings.SplitN(u.Err, "\n", 2)[0],
					"summary": u.Summary, "report": u.Report})
			}
			s.Close()
			return map[string]any{"text": s.Summary(time.Time{}), "units": units}
		}),
	}
}

func bytesOf(v js.Value) []byte {
	b := make([]byte, v.Get("length").Int())
	js.CopyBytesToGo(b, v)
	return b
}
