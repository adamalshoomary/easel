#!/usr/bin/env python3
"""Compare the notes that the Python helper and the Go program write, byte for byte.

    python3 compare.py --easel EASEL_PY --work DIR real        every saved bundle on this computer
    python3 compare.py --easel EASEL_PY --work DIR tests       every unit that the Python tests write
    python3 compare.py --easel EASEL_PY --work DIR fuzz [N]    N changed copies of the test and real bundles
    python3 compare.py --easel EASEL_PY --work DIR stops [N]   N runs that one program stops in, and both programs finish

Add --wasm to test the browser build in place of the program.

Each trial gives both programs a clone of the same folder at the same path, the same downloads and the same time.
Two things are compared by content: a backup zip (its files and their bytes) and a saved bundle (its values), because
the two languages compress differently and Python goes through some sets in a random order.
"""
import argparse
import copy
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOW = "2026-12-22T15:30:00.123456+10:00"


# Python stops on data of the wrong kind, such as a text where Canvas sends an object. The Go program reads it as empty.
CRASHES = tuple("FAILED " + x for x in ("AttributeError", "TypeError", "ValueError", "KeyError", "IndexError"))


def clone(src, dst):
    if sys.platform == "darwin":
        subprocess.run(["cp", "-Rpc", str(src), str(dst)], check=True)
    else:
        shutil.copytree(src, dst, symlinks=True) if Path(src).is_dir() else shutil.copy2(src, dst)


def tree(root):
    out = {}
    for d, dirs, names in os.walk(root):
        rel = os.path.relpath(d, root)
        out[rel + "/"] = "folder"
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                data = f.read()
            if n.endswith(".zip") and "backups" in d:
                with zipfile.ZipFile(p) as z:
                    data = repr([(i.filename, z.read(i)) for i in z.infolist()]).encode()
            elif "/bundles" in d and n.endswith(".json"):
                data = json.dumps(json.loads(data), sort_keys=True).encode()
            out[os.path.normpath(os.path.join(rel, n))] = data
    return out


class Lab:
    def __init__(self, easel, work, wasm=False):
        self.easel, self.work = easel, Path(work).resolve()
        self.version = re.search(r'^VERSION = "([^"]+)"', easel.read_text(encoding="utf-8"), re.M).group(1)      # the records name it
        self.work.mkdir(parents=True, exist_ok=True)
        self.wasm = wasm
        if wasm:
            out = self.work / "easel.wasm"
            subprocess.run(["go", "build", "-o", str(out), "./wasm"], cwd=HERE.parent, check=True, env=dict(os.environ, GOOS="js", GOARCH="wasm"))
            root = subprocess.run(["go", "env", "GOROOT"], capture_output=True, text=True, check=True).stdout.strip()
            self.go = ["node", str(HERE / "unit.mjs"), str(Path(root) / "lib" / "wasm" / "wasm_exec.js"), str(out)]
        else:
            self.go = [str(self.work / "unit-go")]
            subprocess.run(["go", "build", "-o", self.go[0], "./compare/unit"], cwd=HERE.parent, check=True)
        self.trials = self.files = self.failed = 0
        self.bad, self.crashed, self.words = [], [], set()
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max(2, (os.cpu_count() or 4) - 2))
        self.jobs = []

    def later(self, *a, **kw):
        self.jobs.append(self.pool.submit(self.trial, *a, **kw))

    def trial(self, name, bundle, root=None, home=None, received=None, keep=None, **flags):
        """Run both programs on one unit. root and home are folders to clone, or None for empty ones."""
        cur, sides = self.work / "now" / name.replace("/", "_"), {}
        for side in ("python", "go"):
            shutil.rmtree(cur, ignore_errors=True)
            cur.mkdir(parents=True)
            for key, src in (("notes", root), ("home", home)):
                if src and Path(src).exists():
                    clone(src, cur / key)
                else:
                    (cur / key).mkdir()
            (cur / "in").mkdir()
            got = {}
            for fid, src in (received or {}).items():
                got[fid] = str(cur / "in" / fid)
                clone(src, got[fid])
            (cur / "bundle.json").write_text(bundle if isinstance(bundle, str) else json.dumps(bundle), encoding="utf-8")
            spec = dict(flags, bundle=str(cur / "bundle.json"), root=str(cur / "notes"), received=got)
            (cur / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
            env = dict(os.environ, EASEL_HOME=str(cur / "home"), EASEL_TEST_NOW=NOW, EASEL_TEST_VERSION=self.version, EASEL_NO_UPDATE="1")
            cmd = [sys.executable, str(HERE / "unit.py"), str(self.easel)] if side == "python" else self.go
            r = subprocess.run(cmd + [str(cur / "spec.json")], env=env, capture_output=True, text=True)
            sides[side] = (r.stdout + r.stderr[-1500:], tree(cur / "notes"), tree(cur / "home"))
            if keep and side == "python":
                shutil.rmtree(keep, ignore_errors=True)
                Path(keep).parent.mkdir(parents=True, exist_ok=True)
                clone(cur, keep)
        (po, pn, ph), (go, gn, gh) = sides["python"], sides["go"]
        with self.lock:
            self.trials += 1
            self.files += len(pn)
        found = []
        if po.startswith(CRASHES) and not go.startswith("FAILED"):
            with self.lock:
                self.crashed.append(name + " " + po.split("\n")[0][7:90])
            shutil.rmtree(cur, ignore_errors=True)
            return True
        if po.startswith("FAILED"):
            with self.lock:
                self.failed += 1
                self.words.add(po.split("\n")[0][7:150])
        if self.wasm:      # the page times the downloads; the Python trial has no downloads to time
            pn, gn = [{k: v for k, v in x.items() if v != "folder"} for x in (pn, gn)]      # the page makes no empty folder
            for k in gn:
                if k.endswith("report.txt"):
                    gn[k] = gn[k].replace(b"files 0.0s", b"files 0s")
        if self.wasm and po.startswith("FAILED") and go.startswith("FAILED"):
            go = po
        if po != go:
            found.append(("what it printed", po, go))
        for a, b in ((pn, gn), (ph, gh)):
            for k in sorted(set(a) | set(b)):
                if a.get(k) != b.get(k):
                    found.append((k, a.get(k, b"(no file)"), b.get(k, b"(no file)")))
        if found:
            self.bad.append(name)
            out = self.work / "differences" / name.replace("/", "_")
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            shutil.copy(cur / "bundle.json", out / "bundle.json")
            with open(out / "differences.txt", "w", encoding="utf-8") as f:
                for k, x, y in found:
                    x, y = [v if isinstance(v, str) else v.decode("utf-8", "replace") for v in (x, y)]
                    f.write(f"=== {k}\n")
                    xs, ys = x.split("\n"), y.split("\n")
                    shown = 0
                    for i in range(max(len(xs), len(ys))):
                        p, g = xs[i] if i < len(xs) else "(end)", ys[i] if i < len(ys) else "(end)"
                        if p != g:
                            at = next((j for j in range(min(len(p), len(g))) if p[j] != g[j]), min(len(p), len(g)))
                            f.write(f"line {i + 1}, character {at + 1}\n  python: {p[max(0, at - 60):at + 160]!r}\n  go:     {g[max(0, at - 60):at + 160]!r}\n")
                            shown += 1
                            if shown == 5:
                                break
            print(f"DIFFERENT {name}: " + ", ".join(k for k, _, _ in found[:6]) + (f" and {len(found) - 6} more" if len(found) > 6 else ""), flush=True)
        shutil.rmtree(cur, ignore_errors=True)
        return not found

    def end(self):
        for j in self.jobs:
            j.result()
        print(f"{self.trials} trials, {self.files} files and folders compared, {len(self.bad)} trials differ. Both programs refused {self.failed} trials with the same words." if not self.bad else
              f"{self.trials} trials, {self.files} files and folders compared, {len(self.bad)} trials differ: {' '.join(sorted(self.bad)[:20])}")
        for w in sorted(self.words):
            print("  refused: " + w)
        if self.crashed:
            print(f"{len(self.crashed)} trials stopped Python with an internal error on malformed data, and the Go program wrote notes")
        return 1 if self.bad else 0


# ---- every saved bundle on this computer
def saved_files(folder):
    """The files that a notes folder holds, by Canvas id, to serve as downloads."""
    out = {}
    try:
        m = json.loads((folder / ".easel" / "manifest.json").read_text(encoding="utf-8"))
    except OSError:
        return out
    for f in m.get("files", []):
        p = folder / f["path"]
        if p.is_file():
            out[str(f["id"])] = p
    return out


def real(lab, folders, only=None):
    easel_home = Path.home() / ".easel"
    old = Path.home() / ".cache" / "canvas-scrape"
    sets = [("site", p) for p in sorted((easel_home / "bundles").glob("*/*.json"))] + [("flat", p) for p in sorted((easel_home / "bundles").glob("*.json"))]
    sets += [("v3", p) for p in sorted(old.glob("bundle-*.json"))]
    sets += [("scratch", p) for p in sorted((easel_home / "scratch").rglob("*.json")) if lab.work.parent not in p.parents and "bundles" in p.parts]
    def one_set(kind, p):
        text = p.read_text(encoding="utf-8")
        try:
            b = json.loads(text)
            code = b["unit"]
        except (ValueError, KeyError, TypeError):
            return
        if not b.get("origin") and folders:        # data from before 4.0.0 names no Canvas site: take the folder's
            for m in folders.glob(f"{code}*/.easel/manifest.json"):
                b["origin"] = json.loads(m.read_text(encoding="utf-8")).get("canvas")
                text = json.dumps(b)
        name = f"{kind}-{p.stem}" + ("" if kind != "scratch" else f"-{hashlib.sha256(str(p).encode()).hexdigest()[:6]}")
        folder = next((d for d in sorted(folders.iterdir()) if d.name.upper().startswith(code)), None) if folders else None
        got = saved_files(folder) if folder else {}
        first = lab.work / "kept" / name
        lab.trial(name + "-empty", text, received=got, keep=first, save=True)
        lab.trial(name + "-again", text, root=first / "notes", home=first / "home", save=True)
        lab.trial(name + "-no-downloads", text)
        if folder:
            one = lab.work / "one" / name
            shutil.rmtree(one, ignore_errors=True)
            one.mkdir(parents=True)
            clone(folder, one / folder.name)
            home = lab.work / "one-home" / name
            shutil.rmtree(home, ignore_errors=True)
            (home / "bundles").mkdir(parents=True)
            for q in (easel_home / "bundles").glob("*/*.json"):
                (home / "bundles" / q.parent.name).mkdir(exist_ok=True)
                shutil.copy2(q, home / "bundles" / q.parent.name / q.name)
            lab.trial(name + "-owner-folder", text, root=one, home=home, received=got, save=True)
            lab.trial(name + "-owner-folder-reset-tidy", text, root=one, received=got, reset_edited=True, tidy=True)
            shutil.rmtree(one, ignore_errors=True)
        print(name, "done", flush=True)
    for kind, p in sets:
        if only in (None, kind):
            lab.jobs.append(lab.pool.submit(one_set, kind, p))


# ---- every unit that the Python tests write
def capture(lab, tests):
    """Run the Python tests, and keep what each unit started from: the folder, easel's own folder, the bundle and the downloads."""
    store = lab.work / "captured"
    shutil.rmtree(store, ignore_errors=True)
    store.mkdir()
    sys.path.insert(0, str(tests))
    os.environ["EASEL_NO_UPDATE"] = "1"
    import test_easel
    easel = test_easel.easel
    plan, final, apply = easel.plan_unit, easel.finalize, easel.apply_feedback
    seen, now = [], {}

    def plan_unit(unit, bundle):
        d = store / f"{len(seen):04d}"
        d.mkdir()
        if unit.root.exists():
            clone(unit.root, d / "notes")
        if easel.STATE.exists():
            clone(easel.STATE, d / "home")
        (d / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
        spec = {"tidy": unit.tidy, "reset_edited": unit.reset_edited, "media": unit.media}
        seen.append((d, spec))
        now[id(unit)] = (d, spec)
        return plan(unit, bundle)

    def finalize(unit, phase="main"):
        if phase == "main" and id(unit) in now:
            d, spec = now[id(unit)]
            (d / "in").mkdir(exist_ok=True)
            for fid, p in unit.received.items():
                shutil.copy2(p, d / "in" / fid)
            spec["failed"] = {k: str(v) for k, v in unit.failed.items()}
        return final(unit, phase)

    def apply_feedback(units, data):
        for u in units.values():
            if id(u) in now:
                now[id(u)][1]["feedback"] = copy.deepcopy(data)
        return apply(units, data)

    easel.plan_unit, easel.finalize, easel.apply_feedback = plan_unit, finalize, apply_feedback
    names = [c for c in dir(test_easel) if isinstance(getattr(test_easel, c), type) and issubclass(getattr(test_easel, c), unittest.TestCase)]
    skip = {"BrowserScripts", "Updates", "SavedSignIn", "Bookmark", "Command", "Sandbox", "Background", "TwoRuns"}
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(getattr(test_easel, c)) for c in names if c not in skip)
    import test_q35
    suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(test_q35))
    r = unittest.TextTestRunner(verbosity=0).run(suite)
    print(f"captured {len(seen)} units from {r.testsRun} Python tests, {len(r.failures) + len(r.errors)} failed")
    easel.plan_unit, easel.finalize, easel.apply_feedback = plan, final, apply
    return seen


def tests(lab, folder):
    out = capture(lab, folder)
    for d, spec in out:
        got = {p.name: p for p in (d / "in").iterdir()} if (d / "in").exists() else {}
        lab.later("test-" + d.name, (d / "bundle.json").read_text(encoding="utf-8"), root=d / "notes", home=d / "home", received=got, save=True, **spec)
    return out


# ---- changed copies
ODD = [None, "", 0, 1, -1, 7.25, 1e21, 0.1 + 0.2, True, False, "  padded\u00a0text\t", "Week 3-4: Ünïcode & more", "Week 012", "week 7", "O-Week", "a|b\nc", "[x](y)", "İstanbul Σίσυφος ΟΔΟΣ",
       "# heading\n\n## My notes\n\n```\n## not a heading\n```\n## Real", "<p>one</p><br/>two &amp; three &notit; &#8217;", "CON", "aux.txt", "x" * 130, "file (1).PDF", ".hidden", "no-ext.", "a.b.c.tar.gz",
       "2026-08-20T13:59:00Z", "2026-02-30T00:00:00Z", "2026-01-01", "2027-03-01T10:00:00.5+05:30", "TRANSCRIPT:att:77", "[](FILE:501)", "[a [b] c](FILE:502) and [z](NOTE:grades)", "https://echo360.net.au/x?y=(1)",
       "[Embedded iframe](https://h5p.com/x) [Talk](https://youtu.be/1) [T](https://canvas.example.edu/courses/9/external_tools/retrieve?url=https%3A%2F%2Fmiro.com%2Fa)", "🎓 emoji title", "\u200bzero", "tab\tsep", 401, 403, 404, 500, "incomplete", "malformed",
       "survey", "graded", "pending_review", "pass_fail", [], {}, ["none"], "Exam", "examination", "Assignment 10 (15%)", "Weeks 1 – 3 | Intro", "(5 days ago)", "· due tomorrow", "\\[escaped\\]", "a\r\nb\rc", "50%", "Yes", "- dash: x"]
KEEP = {"id", "unit", "origin", "course", "type", "file_id", "items", "modules", "assignments", "files", "key", "position", "group_weight", "content_id", "assignment_id", "page_url", "words", "missing"}


def places(x, path=()):
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            if k not in KEEP:
                out.append((x, k))
            out += places(v)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            if not isinstance(v, (dict, list)):
                out.append((x, i))
            out += places(v)
    return out


def alike(old, new):
    """A change keeps the kind of value, as Canvas would: a text for a text, a number for a number, or nothing."""
    if new is None:
        return True
    if isinstance(old, bool):
        return isinstance(new, bool)
    if isinstance(old, (int, float)):
        return isinstance(new, (int, float)) and not isinstance(new, bool)
    if isinstance(old, str):
        return isinstance(new, str)
    return old is None and isinstance(new, (str, int)) or type(old) is type(new)


def fuzz(lab, folder, n, seed):
    seeds = capture(lab, folder)
    rnd = random.Random(seed)
    for i in range(n):
        d, spec = rnd.choice(seeds)
        b = json.loads((d / "bundle.json").read_text(encoding="utf-8"))
        spots = places(b)
        for _ in range(rnd.choice([1, 2, 4, 9, 25])):
            holder, k = rnd.choice(spots)
            new = rnd.choice(ODD)
            try:
                if alike(holder[k], new):
                    if isinstance(new, str) and isinstance(holder[k], str) and rnd.random() < 0.4:
                        new = holder[k] + rnd.choice([" ", "\n\n", ""]) + new
                    holder[k] = copy.deepcopy(new)
            except (KeyError, IndexError):
                pass
        got = {p.name: p for p in (d / "in").iterdir()} if (d / "in").exists() else {}
        flags = dict(spec, tidy=rnd.random() < 0.2, reset_edited=rnd.random() < 0.1)
        lab.later(f"fuzz-{seed}-{i}", b, root=d / "notes", home=d / "home", received=got, save=True, **flags)


def stops(lab, folder, n, seed, folders=None):
    """One program ends in the middle of a run. Both programs must then leave the same files, whichever one it was."""
    seeds = [(d / "bundle.json", d / "notes", d / "home", {p.name: p for p in (d / "in").iterdir()} if (d / "in").exists() else {}, spec)
             for d, spec in capture(lab, folder)]
    if folders:
        seeds = []
        for f in sorted(folders.iterdir()):
            data = sorted((Path.home() / ".easel" / "bundles").glob("*/" + f.name[:6].upper() + ".json"))
            if data:
                one = lab.work / "one" / f.name[:6]
                shutil.rmtree(one, ignore_errors=True)
                one.mkdir(parents=True)
                clone(f, one / f.name)
                seeds.append((data[0], one, None, saved_files(f), {}))
    rnd = random.Random(seed)
    ended = {"python": 0, "go": 0}

    def one_stop(i, side, seat, at):
        bundle, notes, home, got, spec = seat
        cur = lab.work / "stopped" / str(i)
        shutil.rmtree(cur, ignore_errors=True)
        (cur / "in").mkdir(parents=True)
        for key, src in (("notes", notes), ("home", home)):
            if src and Path(src).exists():
                clone(src, cur / key)
            else:
                (cur / key).mkdir()
        received = {}
        for fid, src in got.items():
            received[fid] = str(cur / "in" / fid)
            clone(src, received[fid])
        shutil.copy(bundle, cur / "bundle.json")
        (cur / "spec.json").write_text(json.dumps(dict(spec, bundle=str(cur / "bundle.json"), root=str(cur / "notes"), received=received)), encoding="utf-8")
        env = dict(os.environ, EASEL_HOME=str(cur / "home"), EASEL_TEST_NOW=NOW, EASEL_TEST_VERSION=lab.version, EASEL_NO_UPDATE="1", EASEL_TEST_STOP=str(at))
        cmd = [sys.executable, str(HERE / "unit.py"), str(lab.easel)] if side == "python" else lab.go
        r = subprocess.run(cmd + [str(cur / "spec.json")], env=env, capture_output=True, text=True)
        if r.returncode == 9:
            with lab.lock:
                ended[side] += 1
            lab.trial(f"stop-{i}-{side}-{at}", bundle.read_text(encoding="utf-8"), root=cur / "notes", home=cur / "home", received=got, save=True, **spec)
        shutil.rmtree(cur, ignore_errors=True)
    for i in range(n):
        lab.jobs.append(lab.pool.submit(one_stop, i, rnd.choice(("python", "go")), rnd.choice(seeds), rnd.randint(1, 160 if folders else 70)))
    for j in lab.jobs:
        j.result()
    print(f"runs that ended early: {ended['python']} in Python, {ended['go']} in Go")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--easel", required=True, help="the Python helper, easel.py")
    ap.add_argument("--work", required=True, help="a scratch folder")
    ap.add_argument("--folders", help="a folder that holds unit folders to clone")
    ap.add_argument("--only", help="for real: one kind of saved data, such as site, flat, v3 or scratch")
    ap.add_argument("--wasm", action="store_true", help="run the browser build of the Go program under Node")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("what", choices=("real", "tests", "fuzz", "stops"))
    ap.add_argument("n", nargs="?", type=int, default=300)
    a = ap.parse_args()
    lab = Lab(Path(a.easel).resolve(), a.work, a.wasm)
    suite = Path(a.easel).resolve().parents[3] / "tests"
    if a.what == "real":
        real(lab, Path(a.folders) if a.folders else None, a.only)
    elif a.what == "tests":
        tests(lab, suite)
    elif a.what == "stops":
        stops(lab, suite, a.n, a.seed, Path(a.folders) if a.folders else None)
    else:
        fuzz(lab, suite, a.n, a.seed)
    sys.exit(lab.end())
