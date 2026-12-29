#!/usr/bin/env python3
# easel helper: copies Canvas units into Markdown notes.
"""easel helper.

The helper serves the browser script to a signed-in Canvas tab, receives the Canvas data
and files, plans the notes, writes them, and checks the result.

Commands:
  run UNITS [--canvas URL] [--root DIR] [--media] [--tidy] [--no-feedback] [--refresh-feedback] [--full] [--agent] [--background]
      (the whole update in easel's own Chrome, with the saved sign-in; `easel UNITS` is the same command)
  install [--path yes|no]   (writes the easel command in ~/.easel/bin; asks once about the command path)
  signin [--canvas URL]   (opens a Chrome window on easel's own profile for the Canvas sign-in; ends bookmark runs)
  bookmark [--canvas URL]   (bookmark runs from now on: no stored sign-in, one click in the student's own Chrome)
  start UNITS --canvas URL [--root DIR] [--media] [--tidy] [--no-feedback] [--refresh-feedback] [--full]   (prints RUN: <id>)
  wait [--run ID]   (without --run: the last run started on this computer)
  viewer-js
  scale --canvas URL --set "7:85,6:75,5:65,4:50"
  rebuild BUNDLE --target DIR
  refresh UNITS [--root DIR] [--reset-edited]
  update
  version

Python 3.8 or newer, standard library only. Runs on macOS, Windows and Linux.
"""
from __future__ import annotations

import atexit
import filecmp
import fnmatch
import hashlib
import html
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- long paths on Windows (Q38)
# Windows reads a path over 260 characters as missing, unless the path starts with \\?\. A notes folder in a
# university's OneDrive uses up to 80 of them. `Path` below hands Windows the long form of each long path.
LONG_PATHS = os.name == "nt"


def lp(p):
    """A path as Windows takes it: a long one gets the prefix. A folder's limit is 248, and 240 leaves room."""
    s = str(p)
    return long_form(s) if LONG_PATHS and len(s) > 240 else s


def long_form(s):
    if s.startswith("\\\\?\\"):
        return s
    s = os.path.abspath(s)          # Windows takes the long form as it stands: no "/", "." or ".."
    return "\\\\?\\UNC" + s[1:] if s.startswith("\\\\") else "\\\\?\\" + s


def plain_form(s):
    if s.startswith("\\\\?\\UNC\\"):
        return "\\" + s[7:]
    return s[4:] if s.startswith("\\\\?\\") else s


class LongPath(type(Path())):
    """A Path that works at any length on Windows. Python asks __fspath__ for the text that it gives to the system.
    str() stays the plain path, which easel shows, compares and records."""

    __slots__ = ()

    def __fspath__(self):
        return lp(self)

    def resolve(self, strict=False):
        return type(self)(plain_form(os.path.realpath(self)))

    # pathlib reads folders through str() in some versions of Python, and through the short form of each parent.
    def iterdir(self):
        return iter([self / name for name in os.listdir(self)])

    def glob(self, pattern):
        first, _, rest = pattern.partition("/")
        for p in self._inside(False):
            if fnmatch.fnmatch(p.name, first):
                if not rest:
                    yield p
                elif p.is_dir():
                    yield from p.glob(rest)

    def rglob(self, pattern):
        return (p for p in self._inside(True) if fnmatch.fnmatch(p.name, pattern))

    def _inside(self, deep):
        try:
            with os.scandir(self) as it:
                found = [(self / e.name, deep and e.is_dir() and not e.is_symlink()) for e in it]
        except OSError:
            return          # missing, or refused: pathlib skips it too
        for p, folder in found:
            yield p
            if folder:
                yield from p._inside(True)


if LONG_PATHS:
    Path = LongPath

VERSION = "6.0.0"
REPO = "adamalshoomary/easel"
# Updates come from the latest published release. EASEL_FROM points at another copy of the release files, for tests.
RELEASE = (os.environ.get("EASEL_FROM") or "https://github.com/" + REPO + "/releases/latest/download").rstrip("/") + "/"
# A release holds its files flat. This maps each release file to its place in the skill folder.
KIT_FILES = {"VERSION": "VERSION", "SKILL.md": "SKILL.md", "claude-in-chrome.md": "claude-in-chrome.md",
             "easel.py": "scripts/easel.py", "scrape.js": "scripts/scrape.js", "viewer.js": "scripts/viewer.js"}
HERE = Path(__file__).resolve().parent     # the scripts folder
KIT = HERE.parent                          # the skill folder: SKILL.md, VERSION, scripts/
STATE = Path(os.environ.get("EASEL_HOME") or (Path.home() / ".easel"))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    # Git Bash's window sends typed text to a Windows Python through a pipe, in UTF-8. Python would read it as cp1252,
    # so a folder such as C:\Users\Zoë could not be found (5.1.0). A Windows console reads its own way.
    if os.name == "nt" and os.environ.get("EASEL_TERMINAL") and not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ORIGIN = "https://canvas.example.edu"      # replaced by --canvas or a unit's manifest
NOW = datetime.now().astimezone()          # in this computer's time zone
TODAY = NOW.strftime("%Y-%m-%d")
MANAGED = ["1 Course Info", "2 Assessments", "3 Weeks", "Files"]
MANAGED_TOP = set(MANAGED) | {".easel", ".canvas-manifest.json"}
INDEX_NAMES = ("INDEX.md", "easel INDEX.md")
WEEK_RE = re.compile(r"^\s*weeks?\s*0*(\d{1,2})(?:\s*(?:-|–|—|to|&|and)\s*0*(\d{1,2}))?(?!\d)\s*[:\-–—|.,]?\s*(.*)$", re.I)
ASSESS_RE = re.compile(r"assess|assignment|exam\b|portfolio", re.I)
UNIT_PREFIX = re.compile(r"^\s*[A-Z]{2,5}\d{3,5}[A-Z]?(?:_\d\w*)?\s*[:\-–|_]?\s*")
MAX_BYTES = 100 * 1024 * 1024
MY_NOTES = "## My notes"
MY_NOTES_HINT = "<!-- easel keeps everything under this heading when it updates the note. -->"
OWNED_FM = {"easel", "unit", "week", "kind", "canvas", "due", "points", "status", "score", "grade", "submitted",
            "graded", "weight", "group", "updated", "sections", "term", "estimate", "band", "source_folder", "pages", "scraped"}
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
# Services that Canvas embeds or links to. The key is part of the host name. An unknown host shows as itself.
SERVICES = [("echo360", "Echo360"), ("h5p", "H5P"), ("padlet", "Padlet"), ("miro", "Miro"), ("youtube", "YouTube"), ("youtu.be", "YouTube"),
            ("vimeo", "Vimeo"), ("zoom", "Zoom"), ("instructuremedia", "Canvas Studio"), ("panopto", "Panopto"), ("kaltura", "Kaltura"),
            ("turnitin", "Turnitin"), ("gradescope", "Gradescope"), ("feedbackfruits", "FeedbackFruits"), ("cogniti", "Cogniti"), ("mediahub", "MediaHub"), ("clickview", "ClickView"),
            ("m365.cloud.microsoft", "Microsoft 365"), ("forms.cloud.microsoft", "Microsoft Forms"), ("forms.office.com", "Microsoft Forms"),
            ("teams.microsoft.com", "Microsoft Teams"), ("sharepoint.com", "SharePoint"), ("onedrive", "OneDrive"), ("docs.google.com", "Google Docs"),
            ("drive.google.com", "Google Drive"), ("github.com", "GitHub"), ("linkedin.com", "LinkedIn"), ("wikipedia.org", "Wikipedia")]
OUTCOMES = ["copied", "transcript", "file", "link", "refused", "unsupported", "skipped"]


# ---------------------------------------------------------------- small helpers
def clean_name(s):
    s = (s or "").strip()
    s = s.replace(":", " -").replace("/", "-").replace("\\", "-")
    s = re.sub(r'[*?"<>|#^\[\]\x00-\x1f]', "", s)
    s = re.sub(r"\s+", " ", s).strip(" .-")
    if s.upper() in WIN_RESERVED:
        s += " note"
    return s or "Untitled"


def short_name(title, limit=70):
    """File names stay readable: cut long titles at a word boundary. The heading keeps the full title."""
    if len(title) <= limit:
        return title
    head = title[:limit]
    seg = head.rfind(" - ", 12)
    cut = head[:seg] if seg > 0 else head.rsplit(" ", 1)[0]
    return cut.rstrip(" ,-–(") or head


# The longest path below the notes folder that easel can write, in the units that Windows counts. None: any length.
# The command writes any length. A browser on Windows gets 259 for a whole path, so the Chrome extension measures what
# is left for easel and sets this (Q63).
ROOM = None


def units16(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def fit(root: Path, folder: Path, stem, tail):
    """folder / (stem + tail). When that is longer than ROOM, the stem loses its end. Links keep the full name as their text."""
    if ROOM is not None:
        left = max(8, ROOM - units16(folder.relative_to(root).as_posix() + "/" + tail))
        if units16(stem) > left:
            while units16(stem) > left:
                stem = stem[:-1]
            stem = stem.rstrip(" ,-–(._~") or stem
    return folder / (stem + tail)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def local_time(d):
    """A time on this computer's clock, with the offset of its own day: daylight saving changes the offset (Q47)."""
    return d.astimezone()


def parse_dt(iso):
    if not iso:
        return None
    try:
        return local_time(datetime.fromisoformat(str(iso).replace("Z", "+00:00")))
    except Exception:
        return None


def tzname(d):
    name = d.tzname() or ""
    if not name or " " in name or len(name) > 5:     # Windows gives "E. Australia Standard Time"
        z = d.strftime("%z")
        name = f"UTC{z[:3]}:{z[3:]}" if z else ""
    return name


def fmt_dt(iso):
    d = parse_dt(iso)
    return (d.strftime("%Y-%m-%d %H:%M ") + tzname(d)).strip() if d else (iso or None)


def fmt_day(iso):
    """Mon 15 Sep 2026, 23:59"""
    d = parse_dt(iso)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b %Y')}, {d.strftime('%H:%M')}" if d else None


def fmt_date(iso):
    d = parse_dt(iso)
    return f"{d.day} {d.strftime('%b %Y')}" if d else None


def pts(x):
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    return f"{x:g}" if isinstance(x, (int, float)) else str(x if x is not None else "")


def pct(x):
    return f"{x * 100:.1f}".rstrip("0").rstrip(".") + "%"


def table_row(line):
    """The cells of a Markdown table row, or None. A `\\|` stays inside its cell."""
    s = line.strip()
    if len(s) < 2 or not s.startswith("|") or not s.endswith("|"):
        return None
    return [c.strip() for c in re.split(r"(?<!\\)\|", s[1:-1])]


def tidy_table(rows):
    """Drop the empty rows and columns of a Canvas table. A table with one column left is a layout box: write it as text."""
    head, body = rows[0], rows[2:]
    n = max(len(r) for r in rows)
    grid = [r + [""] * (n - len(r)) for r in [head] + body]
    keep = [i for i in range(n) if any(re.sub(r"<br>|\s", "", r[i]) for r in grid)]
    grid = [[r[i] for i in keep] for r in grid]
    grid = [r for r in grid if any(re.sub(r"<br>|\s", "", c) for c in r)]
    if not grid:
        return []
    if len(keep) == 1:
        out = []
        for r in grid:
            text = re.sub(r"\s*<br>\s*", "\n", r[0].replace("\\|", "|")).strip()
            # A list in a cell needs an empty line before it to read as a list.
            text = re.sub(r"(?m)^((?![-*+] |\d+\. ).+)\n(?=[-*+] |\d+\. )", r"\1\n\n", text)
            out += text.split("\n") + [""]
        return out[:-1]
    return ["| " + " | ".join(grid[0]) + " |", "| " + " | ".join(["---"] * len(keep)) + " |"] + \
        ["| " + " | ".join(r) + " |" for r in grid[1:]]


def tidy_bold(line):
    """Bold that Markdown cannot draw: `**text **` and `**one****two**` show their stars. Move the spaces out and join the runs."""
    if "**" not in line or "***" in line.replace("****", "") or "`" in line or "\\*" in line:
        return line
    parts = line.split("**")
    if len(parts) % 2 == 0:
        return line
    out, bold = "", False
    for i, p in enumerate(parts):
        if i % 2 == 0:
            if i and i < len(parts) - 1 and not p.strip() and bold:
                out += p                    # only a space between two bold runs: one run
                continue
            if bold:
                tail = out[len(out.rstrip()):]
                out, bold = out.rstrip() + "**" + ("" if p[:1].isspace() else tail), False
            out += p
        elif bold:
            out += p
        elif p.strip():
            out += ("" if out[-1:].isspace() else p[:len(p) - len(p.lstrip())]) + "**" + p.lstrip()
            bold = True
        else:
            out += p
    return out


def show_tags(line):
    """Text such as `<your name>` outside code reads as an HTML tag, and Markdown hides it. Escape it."""
    parts = re.split(r"(`+[^`]*`+)", line)
    return "".join(p if i % 2 else re.sub(r"(?<!\\)(?<!\]\()<(?!br>|https?:|mailto:)(?=[A-Za-z/!?])", r"\\<", p) for i, p in enumerate(parts))


def tidy(md, top=3):
    """Canvas text as it goes into a note, every word kept (owner, 2026-12-22). Rules, empty headings, empty bullets and
    empty table cells go. Headings start at level `top` and skip no level. Code stays as it is."""
    lines, fence, out, i = (md or "").split("\n"), False, [], 0
    levels = set()
    for line in lines:
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence:
            m = re.match(r"^(#{1,6})\s+\S", line)
            if m:
                levels.add(len(m.group(1)))
    level = {n: min(6, top + k) for k, n in enumerate(sorted(levels))}
    fence = False
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence:
            if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", line) or re.match(r"^\s*(#{1,6}|[-*+])\s*$", line):
                if out and out[-1].strip():
                    out.append("")
                continue
            m = re.match(r"^(#{1,6})(\s+\S.*)$", line)
            if m:
                line = "#" * level[len(m.group(1))] + m.group(2)
            row, sep = table_row(line), table_row(lines[i]) if i < len(lines) else None
            if row and sep and all(re.match(r"^:?-+:?$", c) for c in sep):
                rows = [row, sep]
                i += 1
                while i < len(lines) and table_row(lines[i]) is not None:
                    rows.append(table_row(lines[i]))
                    i += 1
                pad = line[:len(line) - len(line.lstrip())]      # a table inside a list stays inside it
                out += [pad + show_tags(tidy_bold(x)) if x else x for x in tidy_table(rows)]
                continue
            line = show_tags(tidy_bold(line))
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip("\n")


def join_text(*parts):
    return "\n\n".join(p for p in parts if p)


def plain_name(name):
    """A Canvas name without the unit code in front of it."""
    s = (name or "").strip()
    return UNIT_PREFIX.sub("", s).strip() or s


def link_path(from_dir: Path, target: Path):
    rel = os.path.relpath(str(target), str(from_dir))
    return urllib.parse.quote(rel.replace(os.sep, "/"), safe="/-_.~").replace("(", "%28").replace(")", "%29")


def words(md):
    return len(re.findall(r"\w+", md))


def cell(s):
    return re.sub(r"\s*\n\s*", "<br>", str(s or "").strip()).replace("|", "\\|")


def lbl(s):
    """Link text with no square brackets, so the link stays one link."""
    return cell(s).replace("[", "(").replace("]", ")")


def normalize(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")


def sha(text):
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()[:16]


def raw_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def file_sha(p: Path):
    h = hashlib.sha256()
    with open(lp(p), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def remove_file(p, seconds=3):
    """Delete a file. On Windows, antivirus or Chrome can hold a new file open for a moment, so try again for a few
    seconds (5.1.0). True when the file is gone."""
    deadline = time.time() + seconds
    while True:
        try:
            os.unlink(lp(p))
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if time.time() > deadline:
                return False
            time.sleep(0.2)


def read_text(p: Path):
    with open(lp(p), "r", encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


class FileInUse(OSError):
    """Windows would not replace a file, because another program holds it open."""


def replace_file(src, dst, seconds=3):
    """Put src in place of dst, as os.replace does, on every system (5.1.0).

    Windows refuses to replace a file that another program holds open, such as slides open in PowerPoint, or a file
    that antivirus reads for a moment: try again for a few seconds, then raise FileInUse with a plain message.
    os.replace cannot move a file to another drive, such as notes on D: or G: with downloads waiting on C:: copy it
    beside dst first, then replace."""
    src, dst = str(src), str(dst)
    deadline = time.time() + seconds
    while True:
        try:
            os.replace(lp(src), lp(dst))
            return
        except PermissionError as e:
            if os.name != "nt":
                raise           # a refused folder, such as an agent's sandbox: no program to wait for
            if time.time() > deadline:
                raise FileInUse(e.errno, f"close {Path(dst).name} in any program that has it open, then run easel again") from e
            time.sleep(0.2)
        except OSError as e:
            if e.errno != 18 and getattr(e, "winerror", None) != 17:     # EXDEV, ERROR_NOT_SAME_DEVICE
                raise
            near = dst + ".easel-tmp"
            shutil.copy2(lp(src), lp(near))
            replace_file(near, dst, seconds)
            remove_file(src)
            return


def write_text(p: Path, text: str, shared=False):
    """Write a file whole: a stop in the middle leaves the old one. `shared` is for the files that every run on this
    computer writes. Two runs that start together would move each other's new file away (5.1.2)."""
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + (f".{os.getpid()}" if shared else "") + ".easel-tmp")
    deadline = time.time() + 3
    while True:
        try:
            with open(lp(tmp), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            break
        except PermissionError:
            # Windows refuses for a moment while antivirus or another easel holds the file (5.1.1).
            if os.name != "nt" or time.time() > deadline:
                raise
            time.sleep(0.1)
    replace_file(tmp, p)


def yaml_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return pts(v)
    s = str(v)
    if re.fullmatch(r"[A-Za-z][\w .,()/+%-]*", s) and s.lower() not in {"true", "false", "null", "yes", "no", "on", "off"} \
            and not re.search(r"\s-|: |\s#", s):
        return s
    return json.dumps(s, ensure_ascii=False)


def split_frontmatter(text):
    """Return (frontmatter lines or None, body)."""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    if t.startswith("---\n"):
        end = t.find("\n---\n", 3)
        if end < 0 and t.endswith("\n---"):
            end = len(t) - 4
        if end > 0:
            return t[4:end].split("\n"), t[end + 5:]
    return None, t


def fm_blocks(lines):
    """Top-level keys with their continuation lines, in order."""
    blocks = []
    for line in lines or []:
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:", line)
        if m and not line.startswith((" ", "\t", "-")):
            blocks.append([m.group(1), [line]])
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def fm_value(lines, key):
    for k, ls in fm_blocks(lines):
        if k == key:
            v = ls[0].split(":", 1)[1].strip()
            try:
                return json.loads(v) if v.startswith('"') else v
            except Exception:
                return v
    return None


def split_my_notes(body):
    """Return (generated part, student's part or None)."""
    i = body.find("\n" + MY_NOTES + "\n")
    if i < 0 and body.endswith("\n" + MY_NOTES):
        i = len(body) - len(MY_NOTES) - 1
    if i < 0:
        if body.startswith(MY_NOTES + "\n"):
            i = -1
        else:
            return body, None
    gen = body[:i + 1] if i >= 0 else ""
    rest = body[i + 1 + len(MY_NOTES):] if i >= 0 else body[len(MY_NOTES):]
    rest = rest.lstrip("\n")
    if rest.startswith(MY_NOTES_HINT):
        rest = rest[len(MY_NOTES_HINT):]
    return gen, rest.strip("\n")


def snapshot(paths):
    snap = {}
    for root in paths:
        root = Path(root)
        it = [root] if root.is_file() else root.rglob("*")
        for f in it:
            if f.is_file():
                try:
                    st = f.stat()
                    snap[str(f)] = (st.st_size, int(st.st_mtime))
                except OSError:
                    pass
    return snap


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", (v or "").split("(")[0])[:3]) or (0,)


# ---------------------------------------------------------------- config
def load_config():
    try:
        return json.loads((STATE / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg):
    STATE.mkdir(parents=True, exist_ok=True)
    write_text(STATE / "config.json", json.dumps(cfg, indent=1, ensure_ascii=False), shared=True)


def host_of(url):
    return urllib.parse.urlparse(url).netloc.lower()


# ---------------------------------------------------------------- target folder
def find_target(root: Path, unit: str, host=None):
    """The unit folder is a folder whose name starts with the unit code. Look in the root, up to
    4 levels below it, then beside it when the root is another unit's folder. Prefer a folder whose
    manifest names this Canvas site, then any folder with a manifest."""
    code = unit.upper()
    if root.name.upper().startswith(code):
        return root
    hits, stack = [], [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            kids = [k for k in d.iterdir() if k.is_dir() and not k.name.startswith(".")]
        except OSError:
            continue
        for k in kids:
            if k.name.upper().startswith(code):
                hits.append(k)
            elif depth < 4 and k.name not in MANAGED:
                stack.append((k, depth + 1))
    if not hits and re.match(r"^[A-Z]{2,5}\d{3,5}", root.name.upper()):
        hits = [d for d in root.parent.iterdir() if d.is_dir() and d.name.upper().startswith(code)]
    if not hits:
        return None

    def rank(d):
        m, _, fmt = load_manifest(d)
        same = bool(host and m.get("canvas") and host_of(m["canvas"]) == host)
        return (same, fmt > 0, d.stat().st_mtime)
    hits.sort(key=rank, reverse=True)
    return hits[0]


def load_manifest(target: Path):
    """Return (manifest dict, manifest mtime, format) from .easel/manifest.json or a v3 .canvas-manifest.json."""
    for p, fmt in ((target / ".easel" / "manifest.json", 4), (target / ".canvas-manifest.json", 3)):
        if p.exists():
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                for k in ("notes", "files"):
                    for x in m.get(k, []):
                        if isinstance(x.get("path"), str):
                            x["path"] = x["path"].replace("\\", "/")
                return m, p.stat().st_mtime, fmt
            except Exception:
                return {}, 0.0, fmt
    return {}, 0.0, 0


def notes_folder(folder: Path):
    """The folder that holds the unit folders. `folder` can be one unit's own folder, or lie inside it, when a student
    opens a terminal there. A new unit belongs beside the others (Q65)."""
    def is_unit(d):
        try:
            return any((d / x).is_file() for x in (".easel/manifest.json", ".easel/unfinished.jsonl", ".canvas-manifest.json"))
        except OSError:
            return False
    units = [d for d in (folder, *folder.parents) if is_unit(d)]
    return units[-1].parent if units else folder


# ---------------------------------------------------------------- a run that stops halfway (Q38)
# The manifest records what easel wrote, and a run writes it last. A run can stop before that: the terminal window
# closes, the computer turns off, or a file is open in another program. The next run then took easel's own new text for
# the student's edits, and those notes stopped updating. So a run writes one line here just before it changes a file.
# The next run compares each line with the file on disk, and trusts only the lines that match.

def unfinished_path(target):
    return Path(target) / ".easel" / "unfinished.jsonl"


def note_down(unit, **line):
    """Add one line to the record of this run."""
    p = unfinished_path(unit.target)
    first = not unit.noted
    if first:
        c = unit.bundle["course"]
        line = [{"canvas": ORIGIN, "course_id": c["id"], "course_name": c["name"], "easel": VERSION}, line]
        p.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in (line if first else [line]))
    deadline = time.time() + 3
    while True:
        try:
            with open(lp(p), "a", encoding="utf-8", newline="\n") as f:
                f.write("\n" + text if first else text)      # an earlier run can have stopped in the middle of its last line
            break
        except PermissionError:
            if os.name != "nt" or time.time() > deadline:
                raise
            time.sleep(0.1)
    unit.noted = True


def own_part(text):
    """The part of a note that easel writes: no properties, and nothing under My notes."""
    return split_my_notes(split_frontmatter(text)[1])[0]


def finish_renames(T, line):
    """Finish the renames that a run stopped in, or take them back when it had not moved every note aside yet."""
    moves = [(T / a, T / b, T / c) for a, b, c in line["renames"]]
    for old, aside, new in moves:
        to = new if line.get("aside") else old
        if aside.exists() and not to.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            replace_file(aside, to)


class StoppedInBrowser(Exception):
    """Chrome or Edge closed while easel's extension gave notes new names. It keeps their text in its own storage until
    it has finished, so nobody else can finish it (Q56)."""


INSTALL = None         # the name of this install, when this file runs inside the extension


def pick_up(unit):
    """Take over what a stopped run wrote: `unit.old` becomes the record of the files as they are on disk."""
    T = unit.target
    p = unfinished_path(T)
    if not p.exists():
        return
    lines = []
    for x in read_text(p).split("\n"):
        try:
            x = json.loads(x)
        except ValueError:
            continue            # the line that the run stopped in
        if isinstance(x, dict):
            lines.append(x)
    held = next((x["extension"] for x in lines if x.get("extension")), None)
    if held and held != INSTALL and time.time() - p.stat().st_mtime < 7 * 86400:      # after a week, that install is gone
        raise StoppedInBrowser("not updated: your browser closed while easel gave these notes new names. Open easel in that browser "
                               "and click Update now, so that it can finish. Then run easel again")
    lines = [x for x in lines if not x.get("extension")]
    manifest = T / ".easel" / "manifest.json"
    if manifest.exists() and any(x.get("manifest") == sha(read_text(manifest)) for x in lines):
        remove_file(p)          # the run stopped after its last file, so the manifest holds it all
        return
    old = unit.old
    if unit.old_format == 0 and lines:
        old, unit.old_format = dict(lines[0]), 4         # the first run of this unit never finished
    for x in lines:
        for y in [x.get(k) for k in ("note", "files", "texts", "transcripts")] + [{"path": x["feedback"]["entry"]["pdf"]} if "feedback" in x else None]:
            if y and (T / (y["path"] + ".easel-tmp")).exists():
                remove_file(T / (y["path"] + ".easel-tmp"))          # a new file that the run had not put in place yet
    notes, wrote, renames = old.get("notes") or [], {}, None
    for x in lines + [{}]:
        if renames and "aside" not in x:                 # the line before was the last word on these renames
            finish_renames(T, renames)
            if renames.get("aside"):
                to = {a: c for a, _, c in renames["renames"]}
                # The links in notes that this run had not reached yet still hold the names from before.
                old["renamed"] = (old.get("renamed") or []) + list(to)
                for n in notes:
                    n["path"] = to.get(n.get("path"), n.get("path"))
                wrote = {to.get(k, k): [{**y, "note": {**y["note"], "path": to.get(k, k)}} for y in ys] for k, ys in wrote.items()}
            renames = None
        if "renames" in x:
            renames = x
        elif "note" in x:
            wrote.setdefault(x["note"]["path"], []).append(x)
    records = {n.get("path"): n for n in notes}
    for path, xs in wrote.items():
        if not (T / path).exists():
            continue
        own = own_part(read_text(T / path))
        now = sha(own)
        hit = next((x["note"] for x in reversed(xs) if x["wrote"] == now), None)
        if hit is None and now not in (xs[0]["was"], (records.get(path) or {}).get("sha")):
            # The student changed the note after the run stopped. Take the record that explains most of its sections.
            on_disk = section_record(own)
            known = lambda n: sum(1 for k, v in (n.get("parts") or {}).items() if on_disk.get(k) == v)
            hit = max([x["note"] for x in reversed(xs)] + ([records[path]] if path in records else []), key=known)
        if hit is not None:
            records[path] = hit
    old["notes"] = list(records.values())
    for kind, key, same in (("files", "id", file_sha), ("texts", "key", lambda f: sha(read_text(f))), ("transcripts", "key", lambda f: sha(read_text(f)))):
        recs = {str(y.get(key)): y for y in old.get(kind) or []}
        for x in lines:
            y = x.get(kind)
            if y and (T / y["path"]).exists() and same(T / y["path"]) == y["sha"]:
                recs[str(y[key])] = y
        old[kind] = list(recs.values())
    for x in lines:
        y = x.get("feedback")
        if y and (T / y["entry"]["pdf"]).exists() and file_sha(T / y["entry"]["pdf"]) == y["entry"]["pdf_sha"]:
            old["feedback"] = {**(old.get("feedback") or {}), y["key"]: y["entry"]}
    unit.old = old


class Unit:
    def __init__(self, code, target, root: Path):
        self.code, self.root = code.upper(), root
        self.target = target
        self.old, self.manifest_mtime, self.old_format = load_manifest(target) if target else ({}, 0.0, 0)
        self.first_run = not self.old  # no run of this unit has finished yet
        self.noted = False             # this run has a line in unfinished.jsonl
        self.index_note = None         # INDEX.md as this run wrote it
        self.earlier, self.news = None, []       # the lines of INDEX.md that said what was new: before this run, and now
        self.mode = "update" if target and all((target / d).is_dir() for d in MANAGED[:3]) else "full"
        self.bundle = None
        self.plan = None
        self._staging = None
        self._staging_lock = threading.Lock()
        self.received, self.failed = {}, {}
        self.done = False
        self.error = None
        self.report = ""
        self.summary = ""
        self.timing = {}
        self.media = False
        self.tidy = False
        self.feedback_enabled = True
        self.refresh_feedback = False
        self.reset_edited = False
        self.feedback_asg = set()
        self.viewer_keys = []
        self.result = {}
        self.ledger = None
        self.coverage_line = ""
        self.incomplete, self.frozen, self.raw_status = [], set(), {}
        self.full_asked = False
        self._last = None
        self._last_read = False
        self.turn = threading.Lock()   # one message about this unit at a time: the page repeats one whose answer got lost
        self.answer = None             # what easel said to this unit's Canvas data

    @property
    def staging(self):
        """The temporary folder for this run's downloads. It is made when the first file arrives (Q24).
        Files arrive three at a time, so a lock lets only the first one make the folder (Q28)."""
        with self._staging_lock:
            if self._staging is None:
                self._staging = Path(tempfile.mkdtemp(prefix=f"easel-{self.code}-"))
            return self._staging

    def drop_staging(self):
        with self._staging_lock:
            if self._staging is not None:
                shutil.rmtree(self._staging, ignore_errors=True)
                self._staging = None

    def last_data(self):
        """The last Canvas data for this unit, read once per run, before this run saves its own."""
        if not self._last_read:
            self._last, self._last_read = last_bundle(self.code), True
        return self._last

    def full_reason(self):
        """Why this run reads everything again, or None when it reads only what changed (Q23)."""
        if self.full_asked:
            return "asked"
        last = self.last_data()
        when = parse_dt(((last or {}).get("check") or {}).get("full_read_at"))
        if not last or not last.get("stamps") or not when:
            return "first"
        if self.old.get("course_id") and str(self.old["course_id"]) != str(last["course"]["id"]):
            return "first"
        if NOW - when > timedelta(days=1):
            return "daily"
        return None

    def cfg(self):
        c = {"unit": self.code, "course_id": self.old.get("course_id")}
        why = self.full_reason()
        if why:
            c["full"] = why
        else:
            c.update(reuse_cfg(self.last_data()))
        return c


def set_origin(url, units=()):
    global ORIGIN
    url = url or next((u.old.get("canvas") for u in units if u.old.get("canvas")), None)
    if not url:
        raise SystemExit("Give the Canvas address with --canvas https://<your canvas site>")
    url = url.strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    ORIGIN = urllib.parse.urlunparse(urllib.parse.urlparse(url)._replace(path="", params="", query="", fragment=""))


# ---------------------------------------------------------------- grades
def scheme_of(bundle):
    s = (bundle.get("course") or {}).get("grading_scheme")
    if s and s.get("data"):
        data = sorted(((str(n), float(v)) for n, v in s["data"]), key=lambda x: -x[1])
        return {"title": s.get("title") or "Canvas grading scheme", "data": data, "source": "Canvas"}
    cfg = load_config().get("hosts", {}).get(host_of(ORIGIN), {})
    if cfg.get("scale"):
        return {"title": cfg.get("scale_title") or "Your grade scale", "data": sorted(((str(n), float(v)) for n, v in cfg["scale"]), key=lambda x: -x[1]),
                "source": "you"}
    return None


def band_of(scheme, fraction):
    if not scheme or fraction is None:
        return None
    for name, v in scheme["data"]:
        if fraction + 1e-9 >= v:
            return name
    return scheme["data"][-1][0] if scheme["data"] else None


KNOWN_RULES = {"drop_lowest", "drop_highest", "never_drop"}


def drop_assignments(items, rules):
    """Canvas's drop rules, as its grade calculator applies them (AssignmentGroupGradeCalculator.ts).
    items: [(score, possible, assignment id)]. Returns the ids to drop.
    With unequal point values, Canvas keeps the set that gives the best group total (Kane and Kane,
    "Dropping Lowest Grades"). With equal values, it drops the lowest scores."""
    r = rules or {}
    low, high = int(r.get("drop_lowest") or 0), int(r.get("drop_highest") or 0)
    if not (low or high) or not items:
        return set()
    never = {str(x) for x in r.get("never_drop") or []}
    cannot = [x for x in items if str(x[2]) in never]
    droppable = [x for x in items if str(x[2]) not in never]
    if not droppable:
        return set()
    low = min(low, len(droppable) - 1)
    high = 0 if low + high >= len(droppable) else high
    keep_highest = len(droppable) - low
    keep_lowest = keep_highest - high
    if any(x[1] > 0 for x in droppable):
        max_total = max(x[1] for x in droppable)
        kept = _keep_helper(droppable, keep_highest, False, cannot, max_total)
        kept = _keep_helper(kept, keep_lowest, True, cannot, max_total)
    else:
        ordered = sorted(droppable, key=lambda x: (x[0], _num(x[2])))
        kept = ordered[-keep_highest:][:keep_lowest]
    kept_ids = {id(x) for x in kept}
    return {x[2] for x in droppable if id(x) not in kept_ids}


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _keep_helper(subs, keep_count, asc, cannot, max_total):
    keep_count = max(1, keep_count)
    if len(subs) <= keep_count:
        return subs
    pointed = [x for x in subs + cannot if x[1] != 0]
    unpointed = [x for x in subs + cannot if x[1] == 0]
    grades = sorted(x[0] / x[1] for x in pointed)
    if unpointed:
        possible = sum(x[1] for x in pointed)
        best = max(possible, sum(x[0] for x in pointed))
        q_high = (best + sum(x[0] for x in unpointed)) / possible if possible else 0.0
    else:
        q_high = grades[-1] if grades else 0.0
    q_low = grades[0] if grades else 0.0
    q_mid = (q_low + q_high) / 2

    def big_f(q):
        rated = [(x[0] - q * x[1], x) for x in subs]
        rated.sort(key=lambda t: (t[0], _num(t[1][2])) if asc else (-t[0], _num(t[1][2])))
        kept = rated[:keep_count]
        total = sum(t[0] for t in kept) + sum(x[0] - q * x[1] for x in cannot)
        return total, [t[1] for t in kept]

    x, kept = big_f(q_mid)
    threshold = 1 / (2 * keep_count * max_total ** 2) if max_total else 0
    while q_high - q_low >= threshold:
        if x < 0:
            q_high = q_mid
        else:
            q_low = q_mid
        q_mid = (q_low + q_high) / 2
        if q_mid == q_high or q_mid == q_low:
            break
        x, kept = big_f(q_mid)
    return kept


class Grades:
    """Canvas's grade arithmetic, as its own calculator does it: group weights, points, drop rules,
    zero-point extra credit, excused and unmarked work. Canvas hides the unit total at some
    universities, so easel computes it and labels it as its own."""

    def __init__(self, bundle):
        b = bundle
        self.weighted = bool(b.get("group_weights") or (b.get("course") or {}).get("apply_group_weights"))
        self.groups = []
        self.unsupported = []
        by_group = {}
        for a in b.get("assignments") or []:
            if a.get("omit_from_final_grade") or a.get("published") is False:
                continue
            if a.get("grading_type") == "not_graded" or (a.get("submission_types") or []) == ["not_graded"]:
                continue
            p = a.get("points_possible")
            if not isinstance(p, (int, float)) or p < 0:
                continue
            s = a.get("submission") or {}
            if s.get("excused"):
                continue
            score = s.get("score") if isinstance(s.get("score"), (int, float)) else None
            if score is not None and s.get("workflow_state") == "pending_review":
                score = None
            by_group.setdefault(a.get("assignment_group_id"), []).append({"a": a, "points": float(p), "score": score})
        for g in sorted(b.get("assignment_groups") or [], key=lambda g: g.get("position") or 0):
            items = by_group.pop(g["id"], [])
            w = g.get("group_weight") or 0
            if not items and not (self.weighted and w):
                continue
            rules = g.get("rules") or {}
            for k in rules:
                if k not in KNOWN_RULES:
                    self.unsupported.append(f"{g.get('name')}: rule {k}")
            self.groups.append({"g": g, "weight": float(w), "items": items, "rules": rules})
        if by_group:   # assignments whose group Canvas did not list
            items = [x for v in by_group.values() for x in v]
            self.groups.append({"g": {"id": None, "name": "Other"}, "weight": 0.0, "items": items, "rules": {}})

    def group_items(self, grp, fill):
        items = []
        for it in grp["items"]:
            if it["score"] is not None:
                items.append((it["score"], it["points"], it["a"]["id"]))
            elif fill is not None:
                items.append((fill * it["points"], it["points"], it["a"]["id"]))
        return items

    def group_result(self, grp, fill):
        """(earned, possible) for a group after Canvas's drop rules. fill=None leaves unmarked work out;
        a number counts it at that fraction of its points."""
        items = self.group_items(grp, fill)
        dropped = drop_assignments(items, grp["rules"])
        kept = [x for x in items if x[2] not in dropped]
        return sum(x[0] for x in kept), sum(x[1] for x in kept)

    def dropped(self, grp):
        """Ids of the marked assessments the drop rules leave out today."""
        return drop_assignments(self.group_items(grp, None), grp["rules"])

    def total(self, fill=None, empty_fill=None):
        """Unit percentage as a fraction. fill: fraction for unmarked work (None = leave it out).
        empty_fill: fraction for weighted groups with no Canvas assessments yet (None = leave them out)."""
        if self.weighted:
            score = full_weight = 0.0
            for grp in self.groups:
                e, p = self.group_result(grp, fill)
                if p > 0:
                    score += grp["weight"] * e / p
                    full_weight += grp["weight"]
                elif not grp["items"] and empty_fill is not None and grp["weight"]:
                    score += grp["weight"] * empty_fill
                    full_weight += grp["weight"]
            if not full_weight:
                return None
            if full_weight < 100:          # Canvas scales the marked groups up to 100; over 100 it does not
                score = score * 100 / full_weight
            return score / 100
        e = p = 0.0
        for grp in self.groups:
            ge, gp = self.group_result(grp, fill)
            e, p = e + ge, p + gp
        return (e / p) if p else None

    def has_unmarked(self):
        return any(it["score"] is None for g in self.groups for it in g["items"]) or \
            any(not g["items"] and g["weight"] for g in self.groups if self.weighted)

    def need(self, threshold):
        """Fraction of the remaining work needed to finish at the threshold, or 'secured' / 'out of reach'."""
        lo_val = self.total(fill=0.0, empty_fill=0.0)
        hi_val = self.total(fill=1.0, empty_fill=1.0)
        if lo_val is None or hi_val is None:
            return None
        if lo_val + 1e-9 >= threshold:
            return "secured"
        if hi_val + 1e-9 < threshold:
            return "out of reach"
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if self.total(fill=mid, empty_fill=mid) >= threshold:
                hi = mid
            else:
                lo = mid
        return hi

    def weight_of(self, a):
        """The share of the unit one assessment carries, as a fraction, where Canvas makes it knowable."""
        for grp in self.groups:
            for it in grp["items"]:
                if it["a"]["id"] == a["id"]:
                    if self.weighted:
                        tot = sum(x["points"] for x in grp["items"])
                        wsum = sum(g["weight"] for g in self.groups if g["items"] or g["weight"])
                        if wsum < 100:
                            wsum = 100.0 if wsum else 0.0
                        return (grp["weight"] / wsum) * (it["points"] / tot) if tot and wsum else None
                    tot = sum(x["points"] for g in self.groups for x in g["items"])
                    return it["points"] / tot if tot else None
        return None


# ---------------------------------------------------------------- planning
def week_nums(name):
    """The week numbers that a note name states, as (first, last or None), or None."""
    m = WEEK_RE.match(name or "")
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) if m else None


def other_week(note, path):
    """Q35: True when a week note meets a file whose name states a different week."""
    if note["kind"] != "week":
        return False
    nums = week_nums(Path(path).stem)
    return nums is not None and nums != tuple(note["nums"])


class Planner:
    """Turns a bundle into notes (text with FILE:id and NOTE:key placeholders) and a file plan."""

    def __init__(self, unit: Unit, bundle):
        self.u, self.b = unit, bundle
        self.cid = bundle["course"]["id"]
        self.T = unit.target
        self.notes = []
        self.file_refs = {}
        self.fplan = {}
        self.feedback = {k: v for k, v in (unit.old.get("feedback") or {}).items()}
        self.asg = {a["id"]: a for a in bundle.get("assignments") or []}
        self.grades = Grades(bundle)
        self.scheme = scheme_of(bundle)
        self.asg_note = {}
        self.tplan = {}
        self.xplan = {}
        self.tools = bundle.get("tools") or {}
        self.disc_note = {}
        self.quiz_items = {}
        self.pages = []

    def fit(self, folder, stem, tail):
        return fit(self.u.root, folder, stem, tail)

    def stem(self, title):
        """The file name of a note, without its ending. A short ROOM leaves 40 characters for each file in the note's own folder."""
        if ROOM is None:
            return short_name(title)
        used = units16(self.T.relative_to(self.u.root).as_posix() + "/Files//Your submission/")
        return short_name(title, max(20, min(70, ROOM - used - 40)))

    # ---- existing notes on disk
    def existing_notes(self):
        ex = []
        old_paths = {n.get("path") for n in self.u.old.get("notes", [])}
        for d in MANAGED[:3]:
            p = self.T / d
            if not p.is_dir():
                continue
            for f in sorted(p.glob("*.md")):
                try:
                    text = read_text(f)
                except Exception:
                    continue
                fm, _ = split_frontmatter(text)
                rel = f.relative_to(self.T).as_posix()
                ours = rel in old_paths or bool(fm and (fm_value(fm, "easel") or (fm_value(fm, "source_folder") is not None and fm_value(fm, "scraped"))))
                ex.append({"path": f, "dir": d, "fm": fm or [], "ours": ours, "text": text,
                           "slugs": set(re.findall(r"/pages/([^)\s#?]+)\)", text)), "used": False})
        return ex

    def module_key(self, m):
        name = (m["name"] or "").strip()
        name = re.sub(r"^\s*o[\s-]?week\b\s*[:\-–—|]?\s*", "Week 0 - O Week - ", name, flags=re.I)
        w = WEEK_RE.match(name)
        if w:
            a, b, topic = int(w.group(1)), w.group(2), clean_name(UNIT_PREFIX.sub("", w.group(3) or ""))
            key = f"Week {a:02d}" + (f"-{int(b):02d}" if b else "")
            title = key + (f" - {topic}" if topic and topic != "Untitled" else "")
            return {"key": key, "kind": "week", "dir": "3 Weeks", "title": title, "nums": (a, int(b) if b else None)}
        base = clean_name(UNIT_PREFIX.sub("", name))
        d = "2 Assessments" if ASSESS_RE.search(name) else "1 Course Info"
        return {"key": base, "kind": "module", "dir": d, "title": base}

    # ---- status of an assessment
    def status_of(self, a):
        s = a.get("submission") or {}
        types = a.get("submission_types") or []
        if s.get("excused"):
            return "excused", "Excused"
        if s.get("score") is not None and s.get("workflow_state") == "graded" or (s.get("score") is not None and s.get("posted_at")):
            return "marked", "Marked"
        if s.get("score") is not None:
            return "marked", "Marked"
        if s.get("missing"):
            return "missing", "Missing"
        counts = isinstance(a.get("points_possible"), (int, float)) and a["points_possible"] > 0
        if s.get("submitted_at"):
            return "submitted", ("Submitted, not marked yet" if counts else "Submitted") + (" (late)" if s.get("late") else "")
        if not types or types == ["none"] or types == ["on_paper"] or types == ["not_graded"]:
            return "no-submission", "Not marked yet" if counts else "Nothing to submit"
        d = parse_dt(a.get("due_at"))
        if d and d < NOW:
            return "overdue", "Not submitted, due date passed"
        return "todo", "Not submitted yet"

    # ---- section renderers
    def locked(self, it):
        if it.get("locked") or it.get("status") in (401, 403, 404):
            exp = it.get("lock_explanation") or ("not available (HTTP %s)" % it.get("status") if it.get("status") else "locked")
            exp = re.sub(r"<[^>]+>", "", str(exp)).strip()
            if it.get("kept_locked"):
                return f"*Locked on Canvas: {exp.rstrip('.')}. easel kept the text below from {it['kept_locked']}.*"
            return f"*Locked on Canvas: {exp}*"
        return None

    def body_of(self, it):
        """An item's text. A locked item gets the lock line first, then the text that Canvas still sends or that
        easel kept from before the lock (Q45)."""
        lock = self.locked(it)
        if not lock:
            return tidy(it.get("body_md"))
        return join_text(lock, it.get("note_md") or tidy(own_text(it)))

    @staticmethod
    def title_h2(title):
        t = (title or "Untitled").strip()
        return t + " (Canvas)" if t.lower() == "my notes" else t

    def sec_page(self, it):
        url = f"{ORIGIN}/courses/{self.cid}/pages/{it['page_url']}"
        self.pages.append(f"[{lbl(it.get('title') or 'Untitled')}]({url})")
        return join_text(f"## {self.title_h2(it.get('title'))}", self.body_of(it))

    @staticmethod
    def where(url, *facts):
        """The line under a heading: who and when, then the Canvas page."""
        return "*" + " · ".join([f for f in facts if f] + [f"[Canvas]({url})"]) + "*"

    def page_links(self):
        """The Canvas address of each page in the note, together at its end (Q43). A link under each heading broke up the text."""
        links, self.pages = self.pages, []
        return [("part", "## On Canvas\n\n" + "\n".join(f"- {x}" for x in links))] if links else []

    def card(self, a, title=None):
        """A short entry in a week or module note that points to the assessment note."""
        code, _ = self.status_of(a)
        facts = []
        if a.get("due_at"):
            facts.append("Due " + fmt_day(a["due_at"]))
        facts += [f"[Assessment note](NOTE:asg:{a['id']})", f"[Canvas]({a['html_url']})"]
        return f"## {self.title_h2(title or a['name'])}\n\n> [!{CALLOUT.get(code, 'todo')}] {self.result_line(a)}\n> " + " · ".join(facts)

    def result_line(self, a, points=True):
        """The mark, or where the work stands."""
        code, label = self.status_of(a)
        p = a.get("points_possible")
        if code == "marked":
            mark, s = mark_text(a), a.get("submission") or {}
            mark = mark[:1].upper() + mark[1:]
            if "/" in mark:
                mark += f" ({pct(s['score'] / p)})"
                if s.get("grade") not in (None, "", str(s.get("score")), pts(s.get("score"))):
                    mark += f", grade {s['grade']}"
            return mark
        if points and isinstance(p, (int, float)) and p > 0 and code != "excused":
            label += f" · {pts(p)} point{'s' if p != 1 else ''}"
        return label

    def replies_md(self, it):
        rp = it.get("replies") or {}
        ents = rp.get("entries") or []
        if it.get("replies_note") and not ents:
            return it["replies_note"]
        if not ents:
            return "" if rp.get("status") in (None, 200) else f"*Replies not visible to you on Canvas (HTTP {rp['status']}).*"
        out = [f"### Replies ({len(ents)})"]
        for e in ents:
            q = "> " * (e.get("depth", 0) + 1)
            head = f"**{e.get('author') or 'Unknown'}, {fmt_day(e.get('created_at'))}**"
            txt = tidy(e.get("message_md"), 4)
            out.append(q + head + ("\n" + "\n".join(q + ln if ln else q.rstrip() for ln in txt.split("\n")) if txt else ""))
        return "\n\n".join(out)

    def sec_quiz(self, it):
        q = it.get("quiz") or {}
        bits = []
        if q:
            if q.get("question_count") is not None:
                bits.append(f"{q['question_count']} question{'s' if q['question_count'] != 1 else ''}")
            if isinstance(q.get("points_possible"), (int, float)):
                bits.append(f"{pts(q['points_possible'])} point{'s' if q['points_possible'] != 1 else ''}")
            for k in ("due_at", "unlock_at", "lock_at"):
                if q.get(k):
                    bits.append(f"{({'due_at': 'due', 'unlock_at': 'opens', 'lock_at': 'closes'})[k]} {fmt_day(q[k])}")
            if q.get("allowed_attempts") is not None:
                bits.append("unlimited attempts" if q["allowed_attempts"] == -1 else f"{q['allowed_attempts']} attempt{'s' if q['allowed_attempts'] != 1 else ''}")
            bits.append(f"{q['time_limit']} min" if q.get("time_limit") else "no time limit")
        if q.get("assignment_id") in self.asg:
            bits.append(f"[Assessment note](NOTE:asg:{q['assignment_id']})")
        body = self.body_of(it)
        att = "" if q.get("assignment_id") in self.asg else self.attempts_md(it, level="###")
        return join_text(f"## {self.title_h2(it['title'])}", self.where(it["html_url"], *bits), body, att)

    def attempts_md(self, it, level="##"):
        """The student's own attempts at a classic quiz: score, each question, and whether the answer was right."""
        x = it.get("attempts") or {}
        q = it.get("quiz") or {}
        if it.get("attempts_note"):
            return f"{level} Your attempts\n\n{it['attempts_note']}"
        if not x:
            return ""
        if x.get("status") not in (None, 200):
            return f"{level} Your attempts\n\n*Canvas did not let easel read your attempts (HTTP {x['status']}).*"
        atts = x.get("attempts") or []
        if not atts:
            return ""
        survey = "survey" in (q.get("quiz_type") or "")
        out = [f"{level} Your attempts"]
        for a in atts:
            head = f"**Attempt {a.get('attempt') or 1}**"
            if a.get("score") is not None and not survey:
                head += f" · {pts(a['score'])} / {pts(a.get('points_possible') or q.get('points_possible'))}"
            if a.get("finished_at"):
                head += f" · {fmt_day(a['finished_at'])}"
            out.append(head)
            qs = a.get("questions") or []
            if not qs:
                out.append("*Canvas does not show the questions of this attempt.*" if a.get("questions_status") not in (None, 200) else "*No questions returned.*")
                continue
            lines = []
            for i, qq in enumerate(qs, 1):
                txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", qq.get("text_md") or "")).strip() or (qq.get("name") or f"Question {i}")
                mark = "" if survey or qq.get("correct") is None else (" ✓" if qq.get("correct") is True else " ◐ partly right" if qq.get("correct") == "partial" else " ✗")
                lines.append(f"{i}. {txt}{mark}")
                if qq.get("answers"):
                    lines.append("   Options: " + "; ".join(cell(o) for o in qq["answers"][:12]))
            out.append("\n".join(lines))
        if not survey:
            out.append("*✓ right, ✗ wrong. Canvas does not say which option you picked.*")
        return "\n\n".join(out)

    def sec_discussion(self, it):
        facts = [it.get("author"), fmt_day(it.get("posted_at"))]
        if it.get("assignment_id") in self.asg:
            facts.append(f"[Assessment note](NOTE:asg:{it['assignment_id']})")
        return join_text(f"## {self.title_h2(it['title'])}", self.where(it["html_url"], *facts), self.body_of(it),
                         self.attached(it), self.replies_md(it))

    @staticmethod
    def attached(it):
        return "\n".join(f"- [](FILE:{f})" for f in it.get("attachments") or [])

    def sec_item(self, it):
        t = it["type"]
        if t == "Page":
            return self.sec_page(it)
        if t == "Assignment":
            a = self.asg.get(it.get("assignment_id") or it.get("content_id"))
            if a:
                return self.card(a, it["title"])
            return join_text(f"## {self.title_h2(it['title'])}", self.where(it["html_url"]), f"*Not available (HTTP {it.get('status')})*")
        if t == "Quiz":
            return self.sec_quiz(it)
        if t == "Discussion":
            return self.sec_discussion(it)
        if t == "File":
            return f"## {self.title_h2(it['title'])}\n\n[](FILE:{it['file_id']})"
        if t == "ExternalUrl":
            u = (it.get("external_url") or "").replace(" ", "%20").replace("(", "%28").replace(")", "%29")
            return f"## {self.title_h2(it['title'])}\n\n[{it['title']}]({u})"
        if t == "ExternalTool":
            name = service_name(it.get("external_url") or it.get("html_url"), self.tools)
            return join_text(f"## {self.title_h2(it['title'])}", self.where(it["html_url"], name))
        return join_text(f"## {self.title_h2(it['title'])}", self.where(it.get("html_url", "")))

    # ---- one assessment note
    def rubric_md(self, a):
        crit = a.get("rubric") or []
        if not crit:
            return ""
        rs = a.get("rubric_settings") or {}
        s = a.get("submission") or {}
        ra = s.get("rubric_assessment") or {}
        marked = bool(ra) and s.get("score") is not None
        total = rs.get("points_possible", sum(c.get("points") or 0 for c in crit))
        out = [f"## Rubric\n\n**{rs.get('title') or 'Rubric'}**: {len(crit)} {'criterion' if len(crit) == 1 else 'criteria'}, {pts(total)} points."]

        def reached(c):
            r = ra.get(c.get("id")) or {}
            rt = c.get("ratings") or []
            hit = next((x for x in rt if r.get("rating_id") and x.get("id") == r.get("rating_id")), None)
            if not hit and isinstance(r.get("points"), (int, float)) and rt:
                cand = [x for x in rt if isinstance(x.get("points"), (int, float))]
                cand.sort(key=lambda x: -x["points"])
                for j, x in enumerate(cand):     # ranges run from a rating's points down to the next rating's points
                    lower = cand[j + 1]["points"] if j + 1 < len(cand) else float("-inf")
                    if r["points"] <= x["points"] + 1e-9 and r["points"] > lower + 1e-9:
                        hit = x
                        break
            return r, hit

        rows = ["| Criterion | Points |" + (" Your level | Your points |" if marked else ""),
                "| --- | --- |" + (" --- | --- |" if marked else "")]
        got_total = 0.0
        for c in crit:
            line = f"| {cell(c.get('description'))} | {pts(c.get('points'))} |"
            if marked:
                r, hit = reached(c)
                line += f" {cell(hit.get('description') if hit else '')} | {pts(r.get('points'))} |"
                if isinstance(r.get("points"), (int, float)):
                    got_total += r["points"]
            rows.append(line)
        if marked:
            rows.append(f"| **Total** | **{pts(total)}** | | **{pts(got_total)}** |")
        if marked:       # without marks, the headings below already name each criterion and its points
            out.append("\n".join(rows))
        for i, c in enumerate(crit, 1):
            part = [f"### {i}. {cell(c.get('description'))} ({pts(c.get('points'))} points)"]
            if c.get("long_description"):
                part.append(tidy(plain_rubric(c["long_description"]), 4))
            r, hit = reached(c) if marked else ({}, None)
            rt = c.get("ratings") or []
            if rt:
                rows = ["| Level | Points | Descriptor |", "| --- | --- | --- |"]
                for j, x in enumerate(rt):
                    p = x.get("points")
                    if c.get("use_range") and isinstance(p, (int, float)) and p > 0:
                        lo = rt[j + 1].get("points") if j + 1 < len(rt) else 0
                        p = f"{pts(p)} to >{pts(lo)}"
                    name, pp = cell(x.get("description")), pts(p)
                    if hit is x:
                        name, pp = f"**✓ {name}**", f"**{pp}**"
                    rows.append(f"| {name} | {pp} | {cell(plain_rubric(x.get('long_description')))} |")
                part.append("\n".join(rows))
            if marked and (r.get("points") is not None or r.get("comments")):
                line = f"> **Your mark:** {pts(r.get('points'))} / {pts(c.get('points'))}" + (f" ({hit['description']})" if hit else "")
                if r.get("comments"):
                    line += "\n> **Marker comment:** " + re.sub(r"\n", "\n> ", r["comments"].strip())
                part.append(line)
            out.append("\n\n".join(part))
        return "\n\n".join(out)

    def annotation_lines(self, fb):
        anns = fb.get("annotations") or []
        tops = [x for x in anns if not x.get("inreplyto")]
        replies = {}
        for x in anns:
            if x.get("inreplyto"):
                replies.setdefault(x["inreplyto"], []).append(x)
        lines = []
        for x in sorted(tops, key=lambda x: (x.get("page") or 0, x.get("created_at") or "")):
            page = x.get("page")
            label = {"text": "comment", "freetext": "text box", "highlight": "highlight", "strikeout": "strikeout",
                     "underline": "underline", "ink": "drawing", "area": "box", "point": "comment"}.get(x.get("type"), x.get("type") or "mark")
            txts = [t for t in [x.get("contents")] + [r.get("contents") for r in replies.get(x.get("id"), [])] if t]
            who = x.get("author") or "Marker"
            base = f"- Page {page + 1 if isinstance(page, int) else '?'} · {label} by {who}"
            lines.append(base + (": " + " / ".join(f"\"{t.strip()}\"" for t in txts) if txts else ""))
        return lines

    def assessment_secs(self, a):
        s = a.get("submission") or {}
        code, label = self.status_of(a)
        g = next((x["g"] for x in self.grades.groups for it in x["items"] if it["a"]["id"] == a["id"]), None)
        if g is None:
            g = next((x for x in self.b.get("assignment_groups") or [] if x["id"] == a.get("assignment_group_id")), None)
        w = self.grades.weight_of(a)
        num = isinstance(a.get("points_possible"), (int, float))
        when = "Due " + fmt_day(a["due_at"]) if a.get("due_at") else "No due date on Canvas"
        if a.get("lock_at"):
            when += f", closes {fmt_day(a['lock_at'])}"
        facts = [when]
        if s.get("submitted_at"):
            facts.append(f"Submitted {fmt_day(s['submitted_at'])}" + (", late" if s.get("late") else "") +
                         (f", attempt {s['attempt']}" if (s.get("attempt") or 1) > 1 else ""))
        if code == "marked" and s.get("graded_at"):
            marked = f"arked {fmt_date(s['graded_at'])}"
            facts.append(facts.pop() + ", m" + marked if len(facts) > 1 else "M" + marked)
        st = a.get("score_statistics") or {}
        if code == "marked" and isinstance(st.get("mean"), (int, float)) and num and a["points_possible"]:
            facts.append(f"Class average {pts(st['mean'])}" + (f", from {pts(st['min'])} to {pts(st['max'])}" if st.get("min") is not None and st.get("max") is not None else ""))
        worth = f"About {pct(w)} of the unit" if w is not None and self.grades.weighted else ""
        if g:
            gw = f" ({pts(g.get('group_weight'))}%)" if self.grades.weighted and g.get("group_weight") else ""
            worth += (", in " if worth else "In ") + f"{plain_name(g.get('name'))}{gw}"
        if worth:
            facts.append(worth)
        types = [t.replace("_", " ") for t in a.get("submission_types") or [] if t != "none"]
        if types and code in ("todo", "missing", "overdue"):
            facts.append(f"Submit as {', '.join(types)}" + (f", {a['allowed_attempts']} attempt{'s' if a['allowed_attempts'] != 1 else ''}"
                                                           if a.get("allowed_attempts") not in (None, -1) else ""))
        facts.append(f"[Canvas]({a['html_url']})")
        secs = [f"> [!{CALLOUT.get(code, 'todo')}] {self.result_line(a)}\n" + "\n".join(f"> - {x}" for x in facts)]
        lock = f"*Locked on Canvas: {re.sub(r'<[^>]+>', '', a['lock_explanation'])}*" if a.get("locked") and a.get("lock_explanation") else ""
        if a.get("kept_locked"):
            lock = self.locked(a) or ""
        body = a.get("note_md") or tidy(a.get("description_md"))
        if a.get("is_quiz_lti"):
            body = ("*New Quiz: Canvas does not let students read the questions or answers through its API. Open it on Canvas.*" + ("\n\n" + body if body else ""))
        secs.append("## Brief\n\n" + (lock + ("\n\n" if lock and body else "") + body if (lock or body) else "*No description on Canvas.*"))
        if a.get("discussion_id") in self.disc_note:
            secs.append(f"## Discussion\n\n[Read the thread and replies](NOTE:{self.disc_note[a['discussion_id']]})")
        qi = self.quiz_items.get(a["id"])
        if qi:
            att = self.attempts_md(qi)
            if att:
                secs.append(att)
        rub = self.rubric_md(a)
        if rub:
            secs.append(rub)
        sub = []
        for fid in s.get("files") or []:
            sub.append(f"- [](FILE:{fid})")
        if s.get("url"):
            sub.append(f"- Link submitted: <{s['url']}>")
        if s.get("body_md"):
            sub.append(("\n" if sub else "") + tidy(s["body_md"]))
        for h in s.get("history") or []:
            sub.append(f"- Earlier attempt {h.get('attempt')}: {fmt_day(h.get('submitted_at')) or 'no date'}" +
                       (": " + ", ".join(h.get("files") or []) if h.get("files") else ""))
        if sub:
            secs.append("## Your submission\n\n" + "\n".join(sub))
        fb = []
        cm = s.get("comments") or []
        if cm:
            fb.append("### Comments")
            for c in cm:
                who = c.get("author") or "Comment"
                txt = re.sub(r"\n", "\n> ", tidy(c.get("comment"), 4))
                extra = "".join(f"\n> - [](FILE:{f})" for f in c.get("attachments") or [])
                media = f"\n> [Media comment]({c['media']['url']})" if (c.get("media") or {}).get("url") else ""
                fb.append(f"> **{who}** · {fmt_day(c.get('created_at'))}\n> {txt}{extra}{media}".rstrip())
        for fid in s.get("files") or []:
            key = f"{s.get('id')}-{fid}"
            f = self.feedback.get(key)
            if not f:
                continue
            lines = self.annotation_lines(f)
            name = (self.b.get("files", {}).get(fid) or {}).get("display_name") or f"file {fid}"
            if lines or f.get("pdf"):
                fb.append(f"### Annotations on {name}")
                if f.get("pdf"):
                    fb.append(f"[Marked-up PDF](PATH:{urllib.parse.quote(f['pdf'])})")
                if lines:
                    fb.append("\n".join(lines))
        if fb:
            secs.append("## Feedback\n\n" + "\n\n".join(fb))
        return secs

    def assessment_parts(self, a):
        secs = self.assessment_secs(a)
        return [("lead", secs[0])] + [("part", x) for x in secs[1:]]

    # ---- build
    def build(self):
        b = self.b
        groups, order = {}, []
        for m in sorted(b.get("modules") or [], key=lambda m: m.get("position") or 0):
            k = self.module_key(m)
            gk = (k["dir"], k["key"])
            if gk not in groups:
                groups[gk] = {**k, "modules": []}
                order.append(gk)
            groups[gk]["modules"].append(m)
        n = 0
        for gk in order:
            g = groups[gk]
            if g["kind"] == "module":
                n += 1
                g["title_numbered"] = f"{n:02d} {g['title']}"
            secs, count = [], 0
            for m in g["modules"]:
                for it in m["items"]:
                    if it["type"] == "SubHeader":
                        secs.append(("sub", f"> **{it['title'].strip()}**"))
                        continue
                    secs.append(("sec", self.sec_item(it)))
                    count += 1
                    if it["type"] == "Discussion" and it.get("content_id"):
                        self.disc_note[it["content_id"]] = g["key"]
                    if it["type"] == "Quiz" and (it.get("quiz") or {}).get("assignment_id"):
                        self.quiz_items[it["quiz"]["assignment_id"]] = it
            self.notes.append({"key": g["key"], "kind": g["kind"], "dir": g["dir"], "frozen": any(m.get("frozen") for m in g["modules"]),
                               "title": g["title"] if g["kind"] == "week" else g["title_numbered"],
                               "source": g["title"], "module_ids": [m["id"] for m in g["modules"]],
                               "slugs": {it["page_url"] for m in g["modules"] for it in m["items"] if it.get("page_url")},
                               "nums": g.get("nums"), "count": count, "secs": secs + self.page_links(),
                               "fm": {"easel": g["kind"]}})

        c = b["course"]
        ci = [join_text("## Course", " · ".join([f"**{c['name']}**"] + ([c["term"]] if c.get("term") else []) + [f"[Canvas]({ORIGIN}/courses/{self.cid})"]))]
        staff = b.get("staff")
        if staff:
            # Canvas lists one person's roles in a different order on each read: sorted, the note changes only when a role does.
            rows = ["| Name | Role |", "| --- | --- |"] + [f"| {cell(p['name'])} | {cell(', '.join(role_names(p.get('roles'))))} |"
                                                         for p in sorted(staff, key=lambda p: (p.get('sortable_name') or p['name']).lower())]
            ci.append("## Teaching staff\n\n" + "\n".join(rows))
        elif c.get("teachers"):
            why = (b.get("api_status") or {}).get("staff")
            ci.append("## Teaching staff\n\n" + ", ".join(c["teachers"]) +
                      (f"\n\nCanvas refused the staff list (HTTP {why}), so these are the names on the course record." if why not in (None, 200) else ""))
        if b.get("groups"):
            ci.append("## Your groups\n\n" + "\n".join(f"- **{cell(g['name'])}**: " + (", ".join(g.get('members') or []) or "no members listed")
                                                     for g in b["groups"]))
        tools = [t for t in c.get("tabs") or [] if isinstance(t, dict) and t.get("type") == "external" and t.get("html_url")]
        if tools:
            ci.append("## Canvas tools\n\n" + " · ".join(f"[{t['label']}]({t['html_url']})" for t in tools))
        evs = sorted((e for e in b.get("events") or [] if e.get("start_at")), key=lambda e: e.get("start_at") or "")
        if evs:
            rows = []
            for e in evs:
                when = fmt_day(e["start_at"]) if e.get("all_day") else fmt_day(e.get("start_at"))
                where = f" · {cell(e['location'])}" if e.get("location") else ""
                desc = re.sub(r"\s+", " ", e.get("description_md") or "").strip()
                rows.append(f"- **{when}** [{cell(e.get('title') or 'Event')}]({e.get('html_url') or ORIGIN}){where}" + (f": {desc[:200]}" if desc else ""))
            ci.append(join_text("## Dates", self.where(f"{ORIGIN}/calendar?include_contexts=course_{self.cid}"), "\n".join(rows)))
        syl = b.get("syllabus_md") or ""
        if syl.strip():
            ci.append(join_text("## Syllabus", self.where(f"{ORIGIN}/courses/{self.cid}/assignments/syllabus"), tidy(syl)))
        self.special("course_info", "1 Course Info", "00 Course Info", ci, kind="part")

        anns = sorted(b.get("announcements") or [], key=lambda a: a.get("posted_at") or "", reverse=True)
        ann_secs = []
        for a in anns:
            ann_secs.append(join_text(f"## {self.title_h2(a['title'])}", self.where(a["html_url"], a.get("author"), fmt_day(a.get("posted_at"))),
                                      tidy(a.get("message_md")), self.attached(a)))
        self.special("announcements", "1 Course Info", "Announcements", ann_secs or ["*No announcements on Canvas.*"])

        inbox = sorted(b.get("inbox") or [], key=lambda c: c.get("last_at") or "", reverse=True)
        had_inbox = any(n.get("key") == "inbox" for n in self.u.old.get("notes", []))
        if inbox or had_inbox:
            secs = []
            for cv in inbox:
                msgs = []
                for m in cv.get("messages") or []:
                    txt = re.sub(r"\n", "\n> ", tidy(m.get("body")))
                    att = "".join(f"\n> - [](FILE:{f})" for f in m.get("attachments") or [])
                    msgs.append(f"> **{m.get('author') or 'Unknown'}**{' (staff)' if m.get('staff') else ''} · {fmt_day(m.get('created_at'))}\n> {txt}{att}")
                secs.append(f"## {self.title_h2(cv.get('subject'))}\n\n" + "\n\n".join(msgs))
            self.special("inbox", "1 Course Info", "Inbox", secs or ["*No Inbox messages from teaching staff for this unit.*"])

        xp = sorted(b.get("extra_pages") or [], key=lambda p: (not p.get("front_page"), (p.get("title") or "").lower(), p.get("page_url") or ""))
        if xp:
            self.special("other_pages", "1 Course Info", "Pages not in any module",
                         [self.sec_page(p) for p in xp])
        xd = sorted(b.get("extra_discussions") or [], key=lambda d: (d.get("posted_at") or "", d.get("id") or 0))
        if xd:
            for d in xd:
                self.disc_note[d["id"]] = "other_discussions"
            self.special("other_discussions", "1 Course Info", "Discussions not in any module", [self.sec_discussion(d) for d in xd])
        xf = [f for f in (b.get("extra_files") or []) if f in b.get("files", {})]
        if xf:
            xf.sort(key=lambda f: (b["files"][f].get("display_name") or "").lower())
            self.special("course_files", "1 Course Info", "Course files not linked anywhere",
                         ["## Files\n\n" + "\n".join(f"- [](FILE:{f})" for f in xf)])

        for a in sorted(b.get("assignments") or [], key=asg_order):
            if a.get("published") is False:
                continue
            s = a.get("submission") or {}
            code, _ = self.status_of(a)
            fm = {"easel": "assessment"}
            if a.get("due_at"):
                fm["due"] = (parse_dt(a["due_at"]) or NOW).strftime("%Y-%m-%d %H:%M")
            fm["status"] = code
            if s.get("score") is not None:
                fm["score"] = s["score"]
            note = {"key": f"asg:{a['id']}", "kind": "assessment", "dir": "2 Assessments", "asg_id": a["id"],
                    "title": a["name"].strip(), "source": a["name"].strip(), "module_ids": [], "slugs": set(), "nums": None,
                    "count": 1, "secs": self.assessment_parts(a), "fm": fm,
                    "file_name": clean_name(UNIT_PREFIX.sub("", a["name"]).strip() or a["name"])}
            self.asg_note[a["id"]] = note
            self.notes.append(note)

        self.special("grades", "2 Assessments", "Grades", self.grades_secs(), kind="part")
        return self

    def special(self, key, d, title, secs, kind="sec"):
        self.notes.append({"key": key, "kind": "special", "dir": d, "title": title, "source": title, "module_ids": [],
                           "slugs": set(), "nums": None, "count": len(secs),
                           "secs": [(kind, s) for s in secs] + self.page_links(),
                           "fm": {"easel": key.replace("_", "-")}})

    # ---- the Grades note
    def grades_secs(self):
        G, sc = self.grades, self.scheme
        hidden = (self.b.get("course") or {}).get("hide_final_grades")
        cur = G.total()
        floor = G.total(fill=0.0, empty_fill=0.0)
        ceil = G.total(fill=1.0, empty_fill=1.0)
        out = []
        facts = []
        if floor is not None and ceil is not None and G.has_unmarked():
            facts += [f"Secured so far: **{pct(floor)}**", f"Highest still possible: **{pct(ceil)}**"]
        facts.append("easel's estimate" + (". Canvas hides the unit total" if hidden else "") + ". Your unit outline decides the real result.")
        band = band_of(sc, cur) if cur is not None else None
        head = [(f"> [!success] {pct(cur)} on marked work" + (f" · {band}" if band else "") if cur is not None else "> [!info] No marks released yet") +
                "\n" + "\n".join(f"> - {x}" for x in facts)]
        if G.unsupported:
            head.append("> [!warning] These figures are not reliable\n> Canvas uses a grading rule easel does not know: " + "; ".join(G.unsupported) + ".")
        out.append("\n\n".join(head))
        if sc and G.has_unmarked() and floor is not None:
            rows = ["| Grade | Unit total | Average you need on the rest |", "| --- | --- | --- |"]
            for name, v in sc["data"]:
                if v <= 0:
                    continue
                n = G.need(v)
                txt = "already secured" if n == "secured" else "out of reach" if n == "out of reach" else (pct(n) if n is not None else "n/a")
                rows.append(f"| {cell(name)} | {pct(v)} | {txt} |")
            out.append("## What you need\n\n" + "\n".join(rows) + ("" if sc["source"] == "Canvas" else f"\n\nGrade scale: {sc['title']} (from {sc['source']})."))
        elif not sc:
            out.append("## What you need\n\nCanvas shows no grade scale for this unit. Tell easel your university's scale once to fill this in.")
        rows = ["| Group | Weight | Marked | Your marks | Average |", "| --- | --- | --- | --- | --- |"]
        for grp in G.groups:
            e, p = G.group_result(grp, None)
            marked = sum(1 for it in grp["items"] if it["score"] is not None)
            raw_e = sum(it["score"] for it in grp["items"] if it["score"] is not None)
            raw_p = sum(it["points"] for it in grp["items"] if it["score"] is not None)
            rule = []
            r = grp["rules"]
            if r.get("drop_lowest"):
                rule.append(f"drops lowest {r['drop_lowest']}")
            if r.get("drop_highest"):
                rule.append(f"drops highest {r['drop_highest']}")
            name = cell(plain_name(grp["g"].get("name"))) + (f" ({', '.join(rule)})" if rule else "")
            weight = f"{pts(grp['weight'])}%" if G.weighted else "by points"
            counted = f"{pts(raw_e)} / {pts(raw_p)}" + (f", {pts(e)} / {pts(p)} counted" if (e, p) != (raw_e, raw_p) else "") if marked and raw_p else ""
            rows.append(f"| {name} | {weight} | {marked} of {len(grp['items'])} | {counted} | {pct(e / p) if p else ''} |")
        dropped_names = []
        for grp in G.groups:
            for aid in G.dropped(grp):
                a = self.asg.get(aid)
                if a:
                    dropped_names.append(f"[{lbl(plain_name(a['name']))}](NOTE:asg:{aid})")
        out.append("## By group\n\n" + "\n".join(rows) + (("\n\nDropped: " + ", ".join(dropped_names) + ".") if dropped_names else ""))
        checks = []
        for a in sorted(self.b.get("assignments") or [], key=asg_order):
            m = re.search(r"\((\d+(?:\.\d+)?)\s*%\)", a.get("name") or "")
            w = G.weight_of(a)
            if m and w is not None and abs(float(m.group(1)) / 100 - w) > 0.01:
                checks.append(f"| [{lbl(plain_name(a['name']))}](NOTE:asg:{a['id']}) | {m.group(1)}% | {pct(w)} |")
        if checks:
            out.append("## Check the weights\n\nThe weight in these names differs from the one Canvas uses. The figures above follow Canvas.\n\n"
                       "| Assessment | Name says | Canvas counts it as |\n| --- | --- | --- |\n" + "\n".join(checks))
        out.append("## Every assessment\n\n" + self.assessment_table())
        return out

    def assessment_table(self):
        rows = ["| Assessment | Due | Result |", "| --- | --- | --- |"]
        shown = [a for a in sorted(self.b.get("assignments") or [], key=asg_order) if a.get("published") is not False]
        one_year = len({parse_dt(a["due_at"]).year for a in shown if parse_dt(a.get("due_at"))}) == 1
        for a in shown:
            due = fmt_date(a.get("due_at")) or ""
            rows.append(f"| [{lbl(plain_name(a['name']))}](NOTE:asg:{a['id']}) | {due[:-5] if one_year and parse_dt(a.get('due_at')) else due} | {self.result_line(a, points=False)} |")
        return "\n".join(rows) if len(rows) > 2 else ""

    # ---- choose paths (keep existing names)
    def assign_paths(self):
        self.tidy_delete = []
        ex = self.existing_notes() if self.T else []
        self.ex_by_path = {str(e["path"]): e for e in ex}
        old_by_key = {}
        for nt in self.u.old.get("notes", []):
            for mid in nt.get("module_ids", []):
                old_by_key[mid] = nt.get("path")
            if nt.get("key"):
                old_by_key[nt["key"]] = nt.get("path")

        def take(e):
            e["used"] = True
            return e["path"]

        def recorded(note):
            """Q35 pass 1: the file that the manifest records for the note's module id or key."""
            for mid in note["module_ids"] or [note["key"]]:
                p = old_by_key.get(mid)
                if p:
                    for e in ex:
                        if e["ours"] and not e["used"] and e["path"].relative_to(self.T).as_posix() == p:
                            return take(e)
            return None

        def match(note):
            # Q35: a week note never takes a file whose name states a different week.
            ours = [e for e in ex if e["ours"] and not e["used"] and not other_week(note, e["path"])]
            if note["kind"] == "assessment":
                return None
            if note["kind"] == "week":
                a, b = note["nums"]
                for e in ours:
                    m = WEEK_RE.match(e["path"].stem) or WEEK_RE.match(str(fm_value(e["fm"], "source_folder") or ""))
                    if e["dir"] == "3 Weeks" and m and int(m.group(1)) == a and (int(m.group(2)) if m.group(2) else None) == b:
                        return take(e)
            if note["kind"] == "special":
                names = {"course_info": ["courseinfo"], "announcements": ["announcements"], "inbox": ["inbox"], "grades": ["grades"],
                         "other_pages": ["pagesnotinanymodule"], "other_discussions": ["discussionsnotinanymodule"],
                         "course_files": ["coursefilesnotlinkedanywhere"]}.get(note["key"], [])
                for e in ours:
                    if norm(re.sub(r"^\d+\s+", "", e["path"].stem)) in names and e["dir"] == note["dir"]:
                        return take(e)
                return None
            if note["slugs"]:
                best, score = None, 0
                for e in ours:
                    s = len(note["slugs"] & e["slugs"])
                    if s > score:
                        best, score = e, s
                if best and score * 2 >= min(len(note["slugs"]), max(1, len(best["slugs"]))):
                    return take(best)
            for e in ours:
                if norm(re.sub(r"^\d+\s+", "", e["path"].stem)) == norm(note["source"]) or \
                        norm(str(fm_value(e["fm"], "source_folder") or "")) in (norm(note["source"]), norm(note["title"])):
                    return take(e)
            import difflib
            target = norm(note["source"].replace("&", "and"))
            for e in ours:
                if e["dir"] == note["dir"] and difflib.SequenceMatcher(None, norm(re.sub(r"^\d+\s+", "", e["path"].stem).replace("&", "and")), target).ratio() >= 0.85:
                    return take(e)
            return None

        order = sorted(self.notes, key=lambda n: {"week": 0, "special": 1, "module": 2, "assessment": 3}[n["kind"]])
        # Q35 pass 1: every note takes its recorded file first. The heuristic matches below get only the files left.
        for note in order:
            note["from"] = recorded(note) if self.T else None
        taken = set()
        user_paths = {str(e["path"]).lower() for e in ex if not e["ours"]}
        for note in order:
            p = note["from"]
            if p is None and self.T:
                p = note["from"] = match(note)
            note["existing"] = p is not None
            stem = self.stem(note.get("file_name") or clean_name(note["title"]))
            canon = self.fit(self.T / note["dir"], stem, ".md")
            # Q35: a week note in a file named for a different week moves to its own name.
            heal = p is not None and other_week(note, p)
            if p is None or heal:
                k = 2
                while str(canon).lower() in taken or str(canon).lower() in user_paths or \
                        (canon.exists() and (heal or (str(canon) in self.ex_by_path and self.ex_by_path[str(canon)]["used"]))):
                    extra = f" ({note['asg_id']})" if note["kind"] == "assessment" and k == 2 else f" ({k})"
                    canon = self.fit(self.T / note["dir"], stem, f"{extra}.md")
                    k += 1
                if not heal and canon.exists() and str(canon) in self.ex_by_path and self.ex_by_path[str(canon)]["ours"]:
                    self.ex_by_path[str(canon)]["used"] = True
                    note["existing"] = True
                    note["from"] = canon
            if p and (self.u.tidy or heal) and p != canon:
                note["rename_from"] = p
                p = canon
            note["path"] = p if p else canon
            taken.add(str(note["path"]).lower())
        if self.T:
            self.own_week_names(taken, user_paths)
        # A note that today's plan leaves out because its Canvas read failed with nothing earlier to keep stays as it is.
        frozen = self.u.frozen
        key_of = {nt.get("path"): nt.get("key") for nt in self.u.old.get("notes", [])}
        kinds = {"3 Weeks": ("week", "module"), "2 Assessments": ("assessment",)}

        def held(e):
            rel = e["path"].relative_to(self.T).as_posix()
            return key_of.get(rel) in frozen or any(k in frozen for k in kinds.get(e["dir"], ()))
        self.held = [e["path"] for e in ex if e["ours"] and not e["used"] and frozen and held(e)]
        self.stale = [e for e in ex if e["ours"] and not e["used"] and e["path"] not in self.held]
        self.user_notes = [e["path"] for e in ex if not e["ours"]]
        return self

    def own_week_names(self, taken, user_paths):
        """Q35: a week note named `<its own name> (n)` takes its own name when no file keeps that name after this run's renames."""
        changed = True
        while changed:
            changed = False
            for note in self.notes:
                if note["kind"] != "week":
                    continue
                path = Path(note["path"])
                stem = self.stem(clean_name(note["title"]))
                canon = self.fit(path.parent, stem, ".md")
                if not re.fullmatch(re.escape(stem) + r" \(\d+\)", path.stem):
                    continue
                leaving = {str(n["rename_from"]).lower() for n in self.notes if n.get("rename_from")}
                key = str(canon).lower()
                if key in taken or key in user_paths or (canon.exists() and key not in leaving):
                    continue
                if not note.get("rename_from") and note["existing"] and path.exists():
                    note["rename_from"] = path
                taken.discard(str(path).lower())
                taken.add(key)
                note["path"] = canon
                changed = True

    # ---- files
    def note_folder(self, note):
        return note["key"] if note["kind"] == "week" else Path(note["path"]).stem

    def plan_files(self):
        T, files = self.T, self.b.get("files") or {}
        order = []
        for note in self.notes:
            text = "\n".join(s for _, s in note["secs"] if s)
            for fid in re.findall(r"\(FILE:(\d+)\)", text):
                if fid not in self.file_refs:
                    self.file_refs[fid] = note
                    order.append(fid)
        # A file found by name and size alone is not proof of content. That lookup serves only v3 folders
        # and --tidy, where files may have moved. A v4 folder knows its files from the manifest.
        disk = {}
        if (T / "Files").is_dir() and (self.u.old_format == 3 or self.u.tidy):
            for f in (T / "Files").rglob("*"):
                if f.is_file() and f.name != ".DS_Store":
                    try:
                        disk.setdefault((f.name, f.stat().st_size), f)
                    except OSError:
                        pass
        old_paths, old_recs = {}, {}
        for f in self.u.old.get("files", []):
            p = f.get("path") or (str(Path(f["folder"] if str(f.get("folder", "")).startswith("Files") else "Files/" + f.get("folder", "")) / f["name"]) if f.get("name") else None)
            if p:
                old_paths[str(f["id"])] = T / p
                old_recs[str(f["id"])] = f
        claimed = set()
        for fid in order:
            meta = files.get(fid, {})
            note = self.file_refs[fid]
            role = meta.get("role")
            base = T / "Files" / self.note_folder(note)
            if role == "submission":
                folder = base / "Your submission"
            elif role == "feedback":
                folder = base / "Feedback"
            elif role == "inbox":
                folder = T / "Files" / "Inbox"
            else:
                folder = base
            if meta.get("status") or not meta.get("display_name"):
                self.fplan[fid] = {"action": "dead", "status": meta.get("status")}
                continue
            ct = meta.get("content_type") or ""
            if ct.startswith("image/") and role not in ("submission", "feedback"):
                self.fplan[fid] = {"action": "image"}
                continue
            if not self.u.media and role not in ("submission", "feedback") and (ct.startswith(("video/", "audio/")) or (meta.get("size") or 0) > MAX_BYTES):
                self.fplan[fid] = {"action": "media", "size": meta.get("size") or 0}
                continue
            name, size = clean_file_name(meta["display_name"]), meta.get("size")
            canon = self.fit(folder, *os.path.splitext(name))
            op, rec = old_paths.get(fid), old_recs.get(fid) or {}
            # Before 5.0.0 easel saved Canvas's web page in place of a locked file. Such a copy is removed (owner,
            # 2026-10-19), unless the student changed it since easel wrote it. A note left as it was keeps its link.
            bad = None
            frozen = note.get("frozen") or note["kind"] in self.u.frozen or note["key"] in self.u.frozen
            if op and op.exists() and not frozen and web_page(op, meta) and (not rec.get("sha") or file_sha(op) == rec["sha"]):
                bad, op, rec = op, None, {}
            if meta.get("locked"):
                # Canvas gives no download link for a locked file. A copy saved before the lock stays linked.
                have = op if op and op.exists() else canon if canon != bad and canon.exists() and canon.stat().st_size == size else None
                self.fplan[fid] = {"action": "locked", "fallback": have, "rec": rec, "web_page": bad}
                continue
            if op and op.exists():
                # Canvas's revision is its timestamp and size. The student's edits show as a hash that differs
                # from the one recorded at download. Before 4.5.0 no hash was recorded: then a size that differs
                # from the record is the only sign of an edit.
                # Canvas cannot replace a file attached to a submission, a comment or an Inbox message. A new attempt
                # or reply brings a new file id. The document viewer moves updated_at whenever anyone opens such a
                # file, so for these files only the size counts.
                fixed = role in ("submission", "feedback", "inbox")
                remote_changed = rec.get("size") != size or (not fixed and rec.get("updated_at") != meta.get("updated_at"))
                if not remote_changed:
                    plan = self.tidy_file(op, canon, size) if self.u.tidy else {"action": "reuse", "path": op}
                    plan["rec"] = rec
                    self.fplan[fid] = plan
                    continue
                try:
                    edited = file_sha(op) != rec["sha"] if rec.get("sha") else op.stat().st_size != rec.get("size")
                except OSError:
                    edited = True
                if edited:
                    st, ext = os.path.splitext(op.name)
                    beside = self.fit(op.parent, st, f" (Canvas {TODAY}){ext}")
                    if beside.exists():
                        beside = self.fit(op.parent, st, f" (Canvas {TODAY})-{fid}{ext}")
                    self.fplan[fid] = {"action": "download", "path": beside, "beside": str(op), "fallback": op, "rec": rec}
                else:
                    self.fplan[fid] = {"action": "download", "path": op, "replace": True, "fallback": op, "rec": rec}
                continue
            if canon.exists() and canon.stat().st_size == size:
                self.fplan[fid] = {"action": "reuse", "path": canon}
                continue
            hit = disk.get((name, size)) or disk.get((meta["display_name"], size))
            if hit:
                self.fplan[fid] = self.tidy_file(hit, canon, size) if self.u.tidy else {"action": "reuse", "path": hit}
                continue
            dest = canon
            if (dest.exists() and dest != bad) or str(dest).lower() in claimed:
                st, ext = os.path.splitext(name)
                dest = self.fit(folder, st, f"-{fid}{ext}")
            claimed.add(str(dest).lower())
            self.fplan[fid] = {"action": "download", "path": dest, "web_page": bad}
        return self

    def tidy_file(self, cur, canon, size):
        files_dir = (self.T / "Files").resolve()
        if cur == canon or files_dir not in Path(cur).resolve().parents:
            return {"action": "reuse", "path": cur}
        if canon.exists():
            if canon.stat().st_size == size and filecmp.cmp(cur, canon, shallow=False):
                return {"action": "reuse", "path": canon}
            return {"action": "reuse", "path": cur}
        return {"action": "reuse", "path": canon, "move_from": cur}

    def need(self):
        return [fid for fid, p in self.fplan.items() if p["action"] == "download"]

    # ---- transcripts of Canvas-hosted videos
    def plan_transcripts(self):
        media = self.b.get("media") or {}
        locale = self.b.get("student_locale")
        claimed = set()
        for note in self.notes:
            text = "\n".join(s for _, s in note["secs"] if s)
            for _, kind, mid in TRANSCRIPT_RE.findall(text):
                key = f"{kind}:{mid}"
                if key in self.tplan:
                    continue
                m = media.get(key) or {"kind": "attachment" if kind == "att" else "object", "id": mid, "title": "", "status": None, "tracks": []}
                title = MEDIA_EXT.sub("", (m.get("title") or "").strip()).strip() or f"Video {mid}"
                track = choose_track(m.get("tracks"), locale)
                doc = transcript_doc(self.u, key, m, track, title) if track else None
                if not doc:
                    self.tplan[key] = {"missing": True, "title": title, "status": m.get("status"), "note": note["title"]}
                    continue
                fm, body, n, duration = doc
                folder = self.T / "Files" / self.note_folder(note) / "Transcripts"
                path = self.fit(folder, clean_file_name(title), ".md")
                if str(path).lower() in claimed:
                    path = self.fit(folder, clean_file_name(title), f"-{mid}.md")
                claimed.add(str(path).lower())
                self.tplan[key] = {"path": path, "fm": fm, "text": body, "words": n, "duration_text": fmt_duration(duration), "title": title, "note": note["title"]}
        return self

    # ---- annotated feedback: which submission files to open in the document viewer
    def viewer_keys(self, candidates):
        if not self.u.feedback_enabled:
            return []
        keys = []
        for c in candidates or []:
            if not (c.get("graded_at") or c.get("posted_at")):
                continue
            prev = self.feedback.get(c["key"])
            graded = parse_dt(c.get("graded_at") or c.get("posted_at"))
            recent = graded and (NOW - graded) < timedelta(days=21)
            # checked_at is the last check that worked; attempted_at the last try of any kind.
            last_try = parse_dt((prev or {}).get("attempted_at") or (prev or {}).get("checked_at")) or NOW
            stale_check = prev and (NOW - last_try) > timedelta(hours=20)
            failed = prev and prev.get("status") not in (None, "ok", "no annotations")
            if self.u.refresh_feedback or not prev or prev.get("graded_at") != c.get("graded_at") or \
                    prev.get("posted_at") != c.get("posted_at") or (recent and stale_check) or (failed and stale_check):
                keys.append(c["key"])
        return keys


# The colour of the box that says how an assessment stands.
CALLOUT = {"marked": "success", "submitted": "info", "missing": "warning", "overdue": "warning", "excused": "note", "no-submission": "note"}
# Canvas's own names for the standard roles. A university's role names stay as they are.
ROLES = {"TeacherEnrollment": "Teacher", "TaEnrollment": "Teaching assistant", "DesignerEnrollment": "Designer"}


def role_names(roles):
    return sorted({ROLES.get(r, r) for r in roles or []})


def plain_rubric(s):
    s = re.sub(r"<br\s*/?>\s*", "\n", (s or "").replace("\r\n", "\n").replace("\r", "\n"), flags=re.I)
    s = re.sub(r"</?(p|div)[^>]*>", "\n", s, flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"<[^>]+>", "", s)).strip()


def mark_text(a):
    s = a.get("submission") or {}
    if s.get("score") is None and not s.get("grade"):
        return ""
    p = a.get("points_possible")
    if not isinstance(p, (int, float)) or p <= 0 or a.get("grading_type") in ("pass_fail", "letter_grade", "gpa_scale"):
        return str(s.get("grade") or pts(s.get("score")))
    return f"{pts(s['score'])} / {pts(p)}"


def natural(s):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s or "")]


def asg_order(a):
    return (a.get("due_at") is None, a.get("due_at") or "", natural(a.get("name")))


def clean_file_name(name):
    base, ext = os.path.splitext(name or "file")
    return (clean_name(base) or "file") + re.sub(r"[^\w.]", "", ext)[:12]


def web_page(path: Path, meta):
    """True when the bytes at path are a web page and Canvas says the file is a different size and not text.
    Canvas sends a web page, such as the Dashboard or a sign-in page, when it does not send the file (Q24)."""
    ct = (meta.get("content_type") or "").lower()
    if "html" in ct or ct.startswith("text/") or (meta.get("display_name") or "").lower().endswith((".htm", ".html")):
        return False
    try:
        if meta.get("size") is not None and Path(path).stat().st_size == meta["size"]:
            return False
        with open(lp(path), "rb") as f:
            head = f.read(1024)
    except OSError:
        return False
    return head.lstrip(b"\xef\xbb\xbf \t\r\n").lower().startswith((b"<!doctype html", b"<html"))


def lock_text(meta):
    """Why Canvas holds a file back: "locked on Canvas until Fri 23 Oct 2026, 17:00" (owner, 2026-10-19)."""
    when = parse_dt(meta.get("unlock_at"))
    if when and when > NOW:
        return f"locked on Canvas until {fmt_day(meta['unlock_at'])}"
    why = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", meta.get("lock_explanation") or "")).strip().rstrip(".")
    return "locked on Canvas" + (f": {why}" if why else "")


# A download that failed for a reason that may pass on the next run says INCOMPLETE in the chat (owner, 2026-10-19).
# Canvas's own refusals (403, 404) and a file with no download link show in the coverage list only.
DOWNLOAD_FAILURES = {"web page": "Canvas sent a web page in place of the file", "no link": "Canvas gave no download link"}


def download_text(status):
    if status in DOWNLOAD_FAILURES:
        return DOWNLOAD_FAILURES[status]
    try:
        return status_text(int(status))
    except (TypeError, ValueError):
        return str(status)


def download_may_pass(status):
    if status == "web page":
        return True
    try:
        return temporary(int(status))
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- transcripts
# Canvas keeps a subtitle track for many of the videos it hosts. The browser script puts each track in the
# bundle under "media". The helper turns the track into paragraphs with a time at the start of each one.
TRANSCRIPT_RE = re.compile(r"^([ \t]*)TRANSCRIPT:(att|obj):([\w-]+)$", re.M)
CUE_TIME_RE = re.compile(r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")
MEDIA_EXT = re.compile(r"\.(mp4|m4v|m4a|mp3|mov|webm|wav|ogg|avi|wmv|mkv|aac|flac)$", re.I)


def cue_seconds(s):
    m = CUE_TIME_RE.search(s or "")
    if not m:
        return 0.0
    h, mi, se, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(se) + int((ms or "0").ljust(3, "0")) / 1000


def parse_cues(text):
    """WebVTT or SRT text -> [(start, end, text)]. Tags such as <v Name> and <c> are dropped."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues = []
    for block in re.split(r"\n{2,}", text):
        lines = block.split("\n")
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        a, b = lines[idx].split("-->", 1)
        start, end = cue_seconds(a), cue_seconds(b.strip().split(" ")[0] if b.strip() else "")
        body = " ".join(ln.strip() for ln in lines[idx + 1:] if ln.strip())
        body = html.unescape(re.sub(r"<[^>]+>", "", body))
        body = re.sub(r"\s+", " ", body).strip()
        if body:
            cues.append((start, max(end, start), body))
    return cues


def merge_rolling(cues):
    """Rolling captions repeat the end of one cue at the start of the next. Keep each phrase once."""
    out = []
    for s, e, txt in cues:
        if out:
            ps, pe, ptxt = out[-1]
            if txt == ptxt or ptxt.endswith(txt):
                out[-1] = (ps, e, ptxt)
                continue
            if txt.startswith(ptxt):
                out[-1] = (ps, e, txt)
                continue
            pw, w = ptxt.split(" "), txt.split(" ")
            for k in range(min(len(pw), len(w), 12), 2, -1):
                if pw[-k:] == w[:k]:
                    txt = " ".join(w[k:])
                    break
            if not txt:
                out[-1] = (ps, e, ptxt)
                continue
        out.append((s, e, txt))
    return out


SPEAKER_RE = re.compile(r"^([A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3}): (?=\S)")


def split_speaker(txt):
    """Zoom and Teams captions start each cue with 'Name: '. Return (name or None, the words)."""
    m = SPEAKER_RE.match(txt)
    if m and len(m.group(1)) <= 40:
        return m.group(1), txt[m.end():]
    return None, txt


def paragraphs(cues, every=60, gap=3):
    """Join cues into paragraphs: [(start, speaker or None, text)].
    A paragraph ends when the speaker changes, at a silence over 3 seconds, or at a sentence end once it is 60 seconds long."""
    paras, cur = [], None
    for s, e, raw in cues:
        who, txt = split_speaker(raw)
        if not txt:
            continue
        if cur is None:
            cur = [s, e, who, [txt]]
            continue
        ends = re.search(r"[.!?][\"'”’)\]]*$", cur[3][-1]) is not None
        if (who and who != cur[2]) or s - cur[1] > gap or (s - cur[0] >= every and ends):
            paras.append(cur)
            cur = [s, e, who, [txt]]
        else:
            cur[1] = e
            cur[3].append(txt)
    if cur:
        paras.append(cur)
    return [(p[0], p[2], " ".join(p[3])) for p in paras]


def fmt_hms(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}"


def fmt_duration(sec):
    m = int(round(sec / 60))
    if m < 60:
        return f"{max(m, 1)} min"
    return f"{m // 60} h {m % 60:02d} min"


def choose_track(tracks, locale):
    """The track in the student's Canvas language, else English, else the first one with text."""
    tracks = [x for x in tracks or [] if (x.get("content") or "").strip()]
    if not tracks:
        return None
    loc = (locale or "").lower()
    lang = loc.split("-")[0]
    for pick in ((lambda x: loc and (x.get("locale") or "").lower() == loc),
                 (lambda x: lang and (x.get("locale") or "").lower().startswith(lang)),
                 (lambda x: (x.get("locale") or "").lower().startswith("en"))):
        hit = next((x for x in tracks if pick(x)), None)
        if hit:
            return hit
    return tracks[0]


def transcript_doc(unit, key, m, track, title):
    """Frontmatter items and body for one transcript file, or None when the track holds no words."""
    cues = merge_rolling(parse_cues(track.get("content")))
    paras = paragraphs(cues)
    if not paras:
        return None
    kind, mid = m.get("kind"), m.get("id")
    url = f"{ORIGIN}/media_attachments_iframe/{mid}" if kind == "attachment" else f"{ORIGIN}/media_objects_iframe/{mid}"
    body = "\n\n".join(f"**[{fmt_hms(s)}]**" + (f" **{who}:**" if who else "") + f" {txt}" for s, who, txt in paras)
    duration = max(e for _, e, _ in cues)
    n = words(body)
    fm = {"easel": "transcript", "unit": unit.code, "canvas": url, "media": f"{kind}:{mid}", "language": track.get("locale"),
          "kind": track.get("kind"), "words": n, "duration": fmt_duration(duration)}
    what = "subtitles" if (track.get("kind") or "") == "subtitles" else (track.get("kind") or "track")
    lead = (f"# {title}\n\n*Transcript from the Canvas {what}"
            + (f" ({track.get('locale')})" if track.get("locale") else "")
            + ". Times are hours:minutes:seconds into the video.*\n\n")
    return fm, lead + body + "\n", n, duration


# ---------------------------------------------------------------- writing
# ---------------------------------------------------------------- text of PowerPoint and Word files
import xml.etree.ElementTree as ET

NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships", "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
      "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
TEXT_EXT = {".pptx": "slides", ".docx": "document"}


def _rels(z, path):
    """Relationship id -> target, for one part of an Office file."""
    try:
        root = ET.fromstring(z.read(path))
    except (KeyError, ET.ParseError):
        return {}
    return {r.get("Id"): r.get("Target") for r in root.findall("rel:Relationship", NS)}


def _paras(node, tag):
    """The paragraphs of one shape or body: text runs joined, one string per paragraph. A line break inside a paragraph starts a new line."""
    out = []
    t_tag, br_tag = f"{{{NS[tag]}}}t", f"{{{NS[tag]}}}br"
    for para in node.iter(f"{{{NS[tag]}}}p"):
        bits = []
        for x in para.iter():
            if x.tag == t_tag:
                bits.append(x.text or "")
            elif x.tag == br_tag:
                bits.append("\n")
        t = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in "".join(bits).split("\n"))
        t = re.sub(r"\n{2,}", "\n", t).strip()
        if t and not re.fullmatch(r"\d{1,3}", t):     # a bare number is the slide number in the footer
            out.append(t)
    return out


def slide_title(t, n=80):
    """A slide heading of at most n characters. A longer line ends after its last whole word, with "…"."""
    if len(t) <= n:
        return t
    cut = t[:n - 1]
    if not t[n - 1].isspace() and " " in cut:
        cut = cut[:cut.rindex(" ")]
    return (cut.rstrip(" .,;:") or cut) + "…"


def pptx_text(path: Path):
    """Markdown for a PowerPoint deck: one heading per slide, the slide's text, then its speaker notes."""
    with zipfile.ZipFile(path) as z:
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        rels = _rels(z, "ppt/_rels/presentation.xml.rels")
        order = []
        for sld in pres.iter(f"{{{NS['p']}}}sldId"):
            tgt = rels.get(sld.get(f"{{{NS['r']}}}id"))
            if tgt:
                order.append("ppt/" + tgt.lstrip("/").replace("ppt/", "", 1) if not tgt.startswith("/") else tgt.lstrip("/"))
        if not order:
            order = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
        parts, words_n = [], 0
        for i, name in enumerate(order, 1):
            try:
                slide = ET.fromstring(z.read(name))
            except (KeyError, ET.ParseError):
                parts.append(f"## Slide {i}\n\n*Unreadable slide.*")
                continue
            body = []
            for sp in slide.iter(f"{{{NS['p']}}}sp"):
                ps = _paras(sp, "a")
                if ps:
                    body.append("\n".join(ps))
            tables = []
            for tbl in slide.iter(f"{{{NS['a']}}}tbl"):     # one Markdown table: the first row is the header row
                rows = [[cell(" ".join(_paras(tc, "a"))) for tc in tr.findall("a:tc", NS)] for tr in tbl.findall("a:tr", NS)]
                n = max((len(r) for r in rows), default=0)
                if n:
                    rows.insert(1, ["---"] * n)
                    tables.append("\n".join("| " + " | ".join(r + [""] * (n - len(r))) + " |" for r in rows))
            title = body[0].split("\n")[0] if body else ""   # the title comes from a text shape, never from a table
            head = f"## Slide {i}" + (f": {slide_title(title)}" if title else "")
            whole = len(title) <= 80                          # a longer first line stays in full under its cut heading
            rest = (body[1:] if body and title == body[0] and whole else body) + tables
            notes = []
            srels = _rels(z, re.sub(r"slides/(slide\d+\.xml)$", r"slides/_rels/\1.rels", name))
            for tgt in srels.values():
                if "notesSlide" in tgt:
                    npath = "ppt/notesSlides/" + tgt.split("/")[-1]
                    try:
                        notes = _paras(ET.fromstring(z.read(npath)), "a")
                    except (KeyError, ET.ParseError):
                        notes = []
            text = "\n\n".join(rest)
            if notes:
                text += ("\n\n" if text else "") + "**Speaker notes**\n\n" + "\n\n".join(notes)
            parts.append(head + ("\n\n" + text if text else ""))
            words_n += words(text) + (words(title) if whole else 0)
        return "\n\n".join(parts) + "\n", len(order), words_n


def docx_text(path: Path):
    """Markdown for a Word file: headings, paragraphs and tables, in order."""
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read("word/document.xml"))
    body = doc.find("w:body", NS)
    out = []

    def para_md(para):
        t = "".join(x.text or "" for x in para.iter(f"{{{NS['w']}}}t"))
        t = re.sub(r"[ \t]+", " ", t).strip()
        if not t:
            return ""
        st = para.find("w:pPr/w:pStyle", NS)
        sv = (st.get(f"{{{NS['w']}}}val") or "") if st is not None else ""
        m = re.match(r"(?:Heading|Title)(\d?)", sv, re.I)
        if m:
            lvl = min(int(m.group(1) or 1), 4)
            return "#" * (lvl + 1) + " " + t
        if para.find("w:pPr/w:numPr", NS) is not None:
            return "- " + t
        return t

    for el in list(body) if body is not None else []:
        tag = el.tag.split("}")[-1]
        if tag == "p":
            t = para_md(el)
            if t:
                out.append(t)
        elif tag == "tbl":
            rows = []
            for tr in el.findall("w:tr", NS):
                cells = [" ".join(para_md(p_).lstrip("#- ").strip() for p_ in tc.findall("w:p", NS)).strip() for tc in tr.findall("w:tc", NS)]
                rows.append("| " + " | ".join(cell(c) for c in cells) + " |")
            if rows:
                rows.insert(1, "| " + " | ".join("---" for _ in rows[0].split(" | ")) + " |")
                out.append("\n".join(rows))
    text = "\n\n".join(out) + "\n"
    return text, 0, words(text)


def file_text_doc(unit, fid, meta, src: Path, kind):
    """Frontmatter and body for the text file of one deck or document."""
    text, n_slides, n_words = (pptx_text if kind == "slides" else docx_text)(src)
    fm = {"easel": kind, "unit": unit.code, "file": meta.get("display_name") or src.name, "canvas": f"{ORIGIN}/courses/{unit.bundle['course']['id']}/files/{fid}",
          **({"slides": n_slides} if kind == "slides" else {}), "words": n_words}
    return fm, text, n_slides, n_words


def local_copy(p, fid, received):
    """The file a note links for one file plan: this run's copy, or the last good copy when the new one did not
    arrive or Canvas locked the file. None when the note links Canvas."""
    if p.get("action") == "reuse" or (p.get("action") == "download" and fid in received):
        return Path(p["path"])
    if p.get("fallback") and Path(p["fallback"]).exists():
        return Path(p["fallback"])
    return None


def plan_texts(unit, P):
    """After the files are on disk: read each PowerPoint and Word course file and plan its text file."""
    files = unit.bundle.get("files") or {}
    claimed = set()
    for fid, p in P.fplan.items():
        meta = files.get(fid) or {}
        if meta.get("role") in ("submission", "feedback", "inbox"):
            continue
        src = local_copy(p, fid, unit.received)
        kind = TEXT_EXT.get(src.suffix.lower()) if src else None
        if not kind or not src.exists():
            continue
        note = P.file_refs.get(fid)
        folder = src.parent / ("Slides text" if kind == "slides" else "Document text")
        path = P.fit(folder, src.stem, ".md")
        if str(path).lower() in claimed:
            path = P.fit(folder, src.stem, f"-{fid}.md")
        claimed.add(str(path).lower())
        try:
            fm, text, n_slides, n_words = file_text_doc(unit, fid, meta, src, kind)
        except Exception as e:                        # a damaged or encrypted file: say so, keep the file itself
            P.xplan[fid] = {"missing": True, "title": src.name, "error": f"{type(e).__name__}: {str(e)[:80]}", "kind": kind, "note": note["title"] if note else "Course files"}
            continue
        if not text.strip():
            P.xplan[fid] = {"missing": True, "title": src.name, "error": "no text in the file", "kind": kind, "note": note["title"] if note else "Course files"}
            continue
        P.xplan[fid] = {"path": path, "fm": fm, "text": text, "words": n_words, "slides": n_slides, "title": src.name, "kind": kind,
                        "note": note["title"] if note else "Course files"}


def resolve_links(text, note_dir: Path, planner: Planner, received):
    files = planner.b.get("files") or {}
    T = planner.T

    def rep_file(m):
        label, fid = m.group(1), m.group(2)
        meta = files.get(fid, {})
        p = planner.fplan.get(fid, {})
        label = label or meta.get("display_name") or f"file {fid}"
        label = label.replace("[", "(").replace("]", ")").replace("\n", " ")
        path = local_copy(p, fid, received)
        if path:
            x = planner.xplan.get(fid) or {}
            extra = ""
            if x and not x.get("missing"):
                what = "slide text" if x.get("kind") == "slides" else "text"
                extra = f" · [{what}]({link_path(note_dir, Path(x['path']))})"
            return f"[{label}]({link_path(note_dir, path)}){extra}"
        if p.get("action") == "locked":
            return f"[{label}]({ORIGIN}/courses/{planner.cid}/files/{fid}) ({lock_text(meta)})"
        return f"[{label}]({ORIGIN}/courses/{planner.cid}/files/{fid})"

    def rep_note(m):
        label, key = m.group(1), m.group(2)
        nt = next((n for n in planner.notes if n["key"] == key), None)
        if not nt:
            return label
        return f"[{label}]({link_path(note_dir, Path(nt['path']))})"

    def rep_path(m):
        label, rel = m.group(1), urllib.parse.unquote(m.group(2))
        return f"[{label}]({link_path(note_dir, T / rel)})"
    def rep_transcript(m):
        p = planner.tplan.get(f"{m.group(2)}:{m.group(3)}")
        if not p or p.get("missing"):
            return ""
        label = p["title"].replace("[", "(").replace("]", ")")
        return f"{m.group(1)}Transcript: [{label}]({link_path(note_dir, Path(p['path']))}) · {p['words']:,} words · {p['duration_text']}"
    text = name_links(text, planner.tools)
    text = re.sub(r"\[((?:[^\]\\]|\\.)*)\]\(FILE:(\d+)\)", rep_file, text)
    text = re.sub(r"\[([^\]]*)\]\(NOTE:([^)]+)\)", rep_note, text)
    text = re.sub(r"\[([^\]]*)\]\(PATH:([^)]+)\)", rep_path, text)
    text = TRANSCRIPT_RE.sub(rep_transcript, text)
    return re.sub(r"\n{3,}", "\n\n", text)


def note_body(note):
    if note.get("body") is not None:
        return note["body"]
    # Obsidian and most apps show the file's name as the title. The note repeats the name only when Canvas has a longer one.
    full = "" if norm(plain_name(note["title"])) == norm(plain_name(Path(note["path"]).stem)) else f"**{note['title']}**"
    return (join_text(full, *[s for _, s in note["secs"]]) or "*Nothing published on Canvas yet.*").rstrip() + "\n"


def render_fm(items, user_blocks, updated):
    lines = []
    for k, v in items.items():
        if v is None or v == "":
            continue
        lines.append(f"{k}: {yaml_val(v)}")
    lines.append(f"updated: {updated}")
    for k, ls in user_blocks:
        lines.extend(ls)
    return "---\n" + "\n".join(lines) + "\n---\n\n"


def note_sections(text):
    """Q35: split the generated part of a note at each `## ` heading outside a code block.
    Return [(key, text)]. The text before the first heading has the key "".
    A heading that occurs again gets its count in its key. The texts joined give `text` back."""
    out, key, start, pos, fence, seen = [], "", 0, 0, False, {}
    for line in text.split("\n"):
        if line.startswith("```"):
            fence = not fence
        elif not fence and line.startswith("## "):
            out.append((key, text[start:pos]))
            head = line.rstrip()
            n = seen.get(head, 0)
            seen[head] = n + 1
            key, start = (head if n == 0 else f"{head}\x00{n + 1}"), pos
        pos += len(line) + 1
    out.append((key, text[start:]))
    return out


# A link target: <anything>, or text with no space. Brackets in it pair up, as Markdown allows, or open only:
# Obsidian writes "Lecture%201%20(Intro.pdf" for a file named "Lecture 1 (Intro.pdf".
LOCAL_LINK = re.compile(r"(\]\()\s*(?:<([^<>]+)>|((?:[^()\s<>]|\([^()\s]*\)|\()+))(\s*\))")
# The dates that easel writes relative to the day of the run, such as "(5 days ago)" after a due date.
RELATIVE_DAY = re.compile(r"(\(|· due )(today|tomorrow|yesterday|in \d+ days|\d+ days ago)(?=\)|\s|$)")


def link_norm(text):
    """The text with each link to a local file cut to the file's name (5.1.0). Obsidian rewrites links to bare file
    names when a folder moves, as the owner's IFB201 links were on 2026-10-28. That is no edit by the student."""
    def cut(m):
        target = m.group(2) or m.group(3)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
            return m.group(0)        # a web address, an email or a heading in the same note
        name = urllib.parse.unquote(target.split("#")[0]).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        return m.group(1) + name + m.group(4)
    return LOCAL_LINK.sub(cut, text)


def edit_norm(text):
    """The text as easel compares it to decide whether the student edited it (5.1.0): link paths cut to file names,
    and easel's own relative dates, which change every day, made alike."""
    return RELATIVE_DAY.sub(lambda m: m.group(1) + "~", link_norm(text)).strip()


def sec_sha(text):
    """The hash of a section as Q35 records it: link paths and easel's relative dates do not count (5.1.0)."""
    return sha(edit_norm(text))


def section_record(gen):
    """Q35: the manifest record of a generated text: the hash of each section, under the hash of its key."""
    return {sha(k): sec_sha(t) for k, t in note_sections(gen)}


def section_name(key):
    head = key.split("\x00")[0][3:].strip()
    return (head[:60] + "…" if len(head) > 60 else head) if key else "the text before the first heading"


def merge_sections(cur_gen, record, gen):
    """Q35: the new generated text, with each section that the student changed kept byte for byte.
    `record` holds the hashes of what easel wrote in each section on the last run.
    Return (text, keys of the sections the student changed, keys of those whose Canvas text also changed)."""
    cur, new = note_sections(cur_gen), note_sections(gen)
    cur_text, new_keys = dict(cur), {k for k, _ in new}

    def theirs(k, t):
        return record.get(sha(k)) != sec_sha(t)

    kept, clash = [], []
    # A changed section that Canvas no longer has stays after the section before it in the note.
    after, anchor = {}, None
    for k, t in cur:
        if k in new_keys:
            anchor = k
        elif theirs(k, t):
            after.setdefault(anchor, []).append(t)
            kept.append(k)
            if sha(k) in record:
                clash.append(k)
    pieces = list(after.get(None, []))
    for k, t in new:
        changed = k in cur_text and theirs(k, cur_text[k])
        removed = k not in cur_text and sha(k) in record      # the student removed this section
        if changed:
            pieces.append(cur_text[k])
        elif not removed:
            pieces.append(t)
        if changed or removed:
            kept.append(k)
            if record.get(sha(k)) != sec_sha(t):
                clash.append(k)
        pieces += after.get(k, [])
    if not kept:
        return gen, [], []
    out = ""
    for p in pieces:
        if out and not out.endswith("\n\n"):
            out += "\n" if out.endswith("\n") else "\n\n"
        out += p
    return out.strip("\n") + "\n", kept, clash


def sections_differ(cur_gen, gen):
    """Q35: the keys of the sections in which a note and the Canvas text differ."""
    cur = {k: sec_sha(t) for k, t in note_sections(cur_gen)}
    new = {k: sec_sha(t) for k, t in note_sections(gen)}
    return [k for k in new if cur.get(k) != new[k]] + [k for k in cur if k not in new]


def recorded_paths(unit):
    """Each path that the last run's record names, below the unit folder."""
    m, out = unit.old, []
    for k in ("notes", "files", "texts", "transcripts"):
        v = m.get(k) or []
        out += [x.get("path") for x in (v.values() if isinstance(v, dict) else v) if isinstance(x, dict)]
    out += [x.get("pdf") for x in (m.get("feedback") or {}).values() if isinstance(x, dict)]
    out += m.get("renamed") or []
    return [x for x in out if isinstance(x, str)]


def easel_links(text, unit, rel):
    """The text with each local link as easel writes it. Obsidian cuts such links to file names when a folder moves (Q48).
    The caller compares the hash with the record: only easel's own untouched text gives the same hash."""
    T, by_name = unit.target, {}
    for x in recorded_paths(unit):
        by_name.setdefault(x.rsplit("/", 1)[-1], []).append(x)

    def back(m):
        target = m.group(2) or m.group(3)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
            return m.group(0)
        shown = urllib.parse.unquote(target).replace("\\", "/")
        found = by_name.get(shown.rsplit("/", 1)[-1])
        if not found:
            return m.group(0)
        best = next((x for x in found if ("/" + shown).endswith("/" + x)), found[0])
        return "](" + link_path((T / rel).parent, T / best) + ")"
    return LOCAL_LINK.sub(back, text)


def note_record(T, n):
    """The manifest's record of one note."""
    return {"key": n["key"], "path": Path(n["path"]).relative_to(T).as_posix(), "module_ids": n.get("module_ids") or [],
            "sections": n.get("count", 0), "sha": n.get("gen_sha"), **({"edited": True} if n.get("edited") else {}),
            **({"parts": n["parts"]} if n.get("parts") else {})}


def write_note(unit, planner, note, received, old_sha, legacy_sha, was_edited=False, no_record_ok=False, parts=None):
    """Write one note. Keep the student's frontmatter keys and the text under My notes.
    With a section record (`parts`), a section the student changed stays theirs, and easel writes the Canvas text into the others (Q35).
    Without one, a note the student edited stays whole on every later run, until they ask for --reset-edited.
    Returns 'new', 'written', 'unchanged' or 'edited'. `note["edited"]` says whether the note holds the student's edits."""
    path = Path(note["path"])
    gen = resolve_links(note_body(note), path.parent, planner, received)
    note["gen_sha"] = sha(gen)
    note["parts"] = section_record(gen)
    note["edited"] = False
    mine, user_blocks, cur = "", [], None
    if path.exists():
        cur = read_text(path)
        fm, body = split_frontmatter(cur)
        cur_gen, cur_mine = split_my_notes(body)
        merged = None
        if parts:
            merged, kept, clash = merge_sections(cur_gen, parts, gen)
            edited = bool(kept)
        elif was_edited:
            edited = True
        elif old_sha is not None:
            edited = sha(cur_gen) != old_sha
        elif legacy_sha is not None:       # written by v3: no My notes section, hash over the whole file
            same_run = abs(path.stat().st_mtime - unit.manifest_mtime) < 120
            edited = not (raw_sha(cur) == legacy_sha or raw_sha(cur.replace("\r\n", "\n").replace("\r", "\n")) == legacy_sha or same_run)
            if cur_mine is not None:
                edited = edited and sha(cur_gen) != legacy_sha
        elif no_record_ok:
            edited = False
        else:
            # No record of what easel wrote here: keep the file unless it already matches the Canvas version.
            edited = sha(cur_gen) != sha(gen)
        if edited and merged is None and edit_norm(cur_gen) == edit_norm(gen):
            edited = False      # only link paths or easel's relative dates differ: the note matches Canvas (5.1.0)
        if edited and merged is None and old_sha is not None:
            # No section record, from 5.0.0 or older. With easel's own links back in place, the text is what easel wrote (Q48).
            was = Path(note.get("from") or path).relative_to(unit.target).as_posix()
            if sha(easel_links(cur_gen, unit, was)) == old_sha:
                edited = False
                unit.result.setdefault("freed", []).append(path.name)
        if edited and unit.reset_edited:
            keep = unit.target / ".easel" / "backups" / f"edited-{TODAY}" / path.relative_to(unit.target)
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lp(path), lp(keep))
            edited = False
            unit.result.setdefault("reset", []).append(path.name)
        if edited and merged is None:
            # No section record, as in a note edited before Q35: the note stays whole. The report names the sections that differ.
            note["gen_sha"] = old_sha if old_sha is not None else legacy_sha
            note["parts"] = None
            note["edited"] = True
            unit.result.setdefault("whole", {})[path.name] = [section_name(k) for k in sections_differ(cur_gen, gen)]
            return "edited"
        if edited:
            note["edited"] = True
            gen = merged
            if clash:
                heads = unit.result.setdefault("clash", {}).setdefault(path.name, [])
                heads += [section_name(k) for k in clash if section_name(k) not in heads]
        mine = cur_mine or ""
        user_blocks = [(k, ls) for k, ls in fm_blocks(fm) if k not in OWNED_FM]
    fm_items = dict(note.get("fm") or {})
    tail = f"\n{MY_NOTES}\n\n{MY_NOTES_HINT}\n" + (f"\n{mine}\n" if mine.strip() else "")
    old_updated = None
    if cur is not None:
        fm_old, _ = split_frontmatter(cur)
        old_updated = fm_value(fm_old, "updated")
        candidate = render_fm(fm_items, user_blocks, old_updated or TODAY) + gen + tail
        if normalize(candidate) == normalize(cur):
            return "unchanged"
    text = render_fm(fm_items, user_blocks, TODAY) + gen + tail
    note_down(unit, note=note_record(unit.target, note), wrote=sha(own_part(text)), was=None if cur is None else sha(own_part(cur)))
    write_text(path, text)
    if cur is not None:
        # The student's text under My notes and their own properties must read back unchanged.
        fm_new, body_new = split_frontmatter(read_text(path))
        if normalize(split_my_notes(body_new)[1] or "") != normalize(cur_mine or "") or \
                [ls for k, ls in fm_blocks(fm_new) if k not in OWNED_FM] != [ls for k, ls in user_blocks]:
            unit.result.setdefault("personal_changed", []).append(path.name)
    return "written" if cur is not None else "new"


def check_links(T: Path):
    ok = bad = 0
    broken, refs, leftovers = [], set(), []
    for d in MANAGED[:3] + ["."]:
        base = T / d
        if not base.is_dir():
            continue
        for md in (base.glob("*.md") if d == "." else base.rglob("*.md")):
            if d == "." and not (md.name in INDEX_NAMES and index_is_ours(md)):
                continue
            t = read_text(md).replace("\r\n", "\n")
            if re.search(r"\((?:FILE|NOTE|PATH):[^)]+\)", t) or TRANSCRIPT_RE.search(t):
                leftovers.append(md.name)
            mine = t.find("\n" + MY_NOTES + "\n")
            for m in re.finditer(r"\]\(([^)\s]+)\)", t):
                u = m.group(1).strip("<>")
                if u.startswith(("http", "mailto:", "#", "$", "tel:")):
                    continue
                p = (md.parent / urllib.parse.unquote(u.split("#")[0])).resolve()
                if p.exists():
                    ok += 1
                    refs.add(p)
                else:
                    bad += 1
                    broken.append(f"{md.relative_to(T).as_posix()}{' (My notes)' if 0 <= mine < m.start() else ''} -> {u}")
    orphans = [f.relative_to(T).as_posix() for f in (T / "Files").rglob("*")
               if f.is_file() and f.name != ".DS_Store" and f.resolve() not in refs] if (T / "Files").is_dir() else []
    return ok, bad, broken, leftovers, orphans


def week_status(planner):
    pub, empty, locked = [], [], []
    for n in planner.notes:
        if n["kind"] != "week":
            continue
        # A locked item with nothing under its lock line. One with kept text has content (Q45).
        shut = sum(1 for k, s in n["secs"] if k == "sec" and s and s.rstrip().rsplit("\n", 1)[-1].startswith("*Locked on Canvas"))
        if n["count"] == 0:
            empty.append(n["key"])
        elif shut >= n["count"]:
            locked.append(n["key"])
        else:
            pub.append(n["key"])
    s = f"Canvas has content up to **{pub[-1]}**." if pub else "Canvas has no week content yet."
    if empty:
        s += " Empty so far: " + ", ".join(empty) + "."
    if locked:
        s += " Locked: " + ", ".join(locked) + "."
    return s


def index_is_ours(p: Path):
    """An index easel wrote: v4 says `easel: unit`; v3 wrote `title` and `scraped`."""
    try:
        fm, _ = split_frontmatter(read_text(p))
    except Exception:
        return False
    return bool(fm) and (fm_value(fm, "easel") == "unit" or (fm_value(fm, "scraped") is not None and fm_value(fm, "title") is not None))


def index_path(unit):
    """Where this unit's index lives. A student's own INDEX.md is never touched: easel's goes to `easel INDEX.md`."""
    T = unit.target
    for n in unit.old.get("notes", []):
        if n.get("key") == "index" and n.get("path"):
            return T / n["path"]
    p = T / "INDEX.md"
    if p.exists() and not index_is_ours(p):
        return T / "easel INDEX.md"
    return p


# The one line under Last update, as easel writes it.
OWN_UPDATE = re.compile(r"## Last update\n\n- \d{4}-\d\d-\d\d: (?:INCOMPLETE, |no changes on Canvas|marks released: |changed: |updated: |first run: |"
                        r"annotated feedback saved |\d+ (?:new announcement|other module|transcript|deck))[^\n]*\n*")


# Each line of an index as 4.0.0 to 5.1.0 wrote it, apart from its title and its links.
OWN_INDEX = re.compile(r"> \[!info\] .*|\*\*Average on marked work \(easel's estimate\):\*\* .*|"
                       r"## (?:Assessments|Weeks|Course info|Assessment notes and modules|Last update)|"
                       r"\| Assessment \| Due \| Status \| Mark \||\| --- \| --- \| --- \| --- \|")
OWN_ROW = re.compile(r"(?:\| |- )\[(?:[^\]\\]|\\.)*(\]\(.+\.md>?\))(?: \|[^|]*\|[^|]*\|[^|]*\|| · \d+ items)?")


def index_untouched(text, unit):
    """Whether each line of an old index is one that easel writes, with a link to a note it recorded (Q48)."""
    notes = {p.rsplit("/", 1)[-1] for p in [n.get("path", "") for n in unit.old.get("notes", [])] + (unit.old.get("renamed") or [])}
    sections = note_sections(text)
    for k, t in sections:
        if k == "## Last update":
            if not OWN_UPDATE.fullmatch(t):
                return False
            continue
        for line in t.split("\n"):
            row = OWN_ROW.fullmatch(line)
            if row:
                link = LOCAL_LINK.fullmatch(row.group(1))
                target = link and urllib.parse.unquote(link.group(2) or link.group(3)).rsplit("/", 1)[-1]
                if target not in notes:
                    return False
            elif line.strip() and line != f"# {unit.old.get('course_name')}" and not OWN_INDEX.fullmatch(line):
                return False
    return sections[-1][0] == "## Last update"


def repair_index_record(unit, path, prev):
    """The record of INDEX.md, without a false edit. Up to 5.1.0, a run that also saved marked feedback took easel's own
    Last update line for the student's (Q49). Up to 5.0.0, the whole index then stopped (Q48).
    A copy of the index goes to .easel/backups first."""
    if version_tuple(unit.old.get("easel")) > (5, 1, 0) or not path.exists():
        return prev
    text = split_my_notes(split_frontmatter(read_text(path))[1])[0]
    parts, fixed = prev.get("parts"), None
    if parts and prev.get("edited"):
        for k, t in note_sections(text):
            if k == "## Last update" and OWN_UPDATE.fullmatch(t) and parts.get(sha(k)) != sec_sha(t):
                fixed = {**prev, "parts": {**parts, sha(k): sec_sha(t)}}
    elif not parts and prev.get("sha") not in (None, sha(text)) and index_untouched(text, unit):
        fixed = {**prev, "sha": sha(text), "edited": False}
    if not fixed:
        return prev
    keep = unit.target / ".easel" / "backups" / f"edited-{TODAY}" / path.name
    if not keep.exists():
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(lp(path), lp(keep))
    return fixed


def last_updates(unit, bits):
    """The lines under Last update: this run's, and the last earlier one with news. easel updates by itself every day, so
    "no changes" would otherwise replace a new mark before the student has seen it (Q69)."""
    if unit.earlier is None:           # the feedback step writes the index again, and by then the line there is this run's
        unit.earlier = unit.old.get("news")
        if unit.earlier is None:       # up to 5.1.4, the one line stood in the index only
            p = index_path(unit)
            m = OWN_UPDATE.search(read_text(p).replace("\r\n", "\n")) if p.exists() else None
            unit.earlier = [x for x in ([m.group(0).split("\n")[2][2:]] if m else []) if not re.search(r"INCOMPLETE|no changes on Canvas|first run: ", x)]
    old = unit.earlier
    bits = [b for b in bits if not b.startswith("average on marked work")]
    news = [] if unit.first_run else [b for b in bits if not b.startswith(("INCOMPLETE, ", "no changes on Canvas"))]
    unit.news = (([f"{TODAY}: " + "; ".join(news)] if news else []) + old)[:2]
    return [f"{TODAY}: " + ("; ".join(bits) or "no changes on Canvas")] + old[:1]


def write_index(unit, planner, last_update_lines):
    T, b, P = unit.target, unit.bundle, planner
    c = b["course"]
    lines = []
    fm = {"easel": "unit"}
    upcoming = sorted((a for a in b.get("assignments") or [] if a.get("published") is not False and P.status_of(a)[0] in ("todo",)
                       and parse_dt(a.get("due_at")) and parse_dt(a["due_at"]) >= NOW), key=lambda a: a["due_at"])
    cur = P.grades.total()
    band = band_of(P.scheme, cur) if cur is not None else None
    facts = []
    if upcoming:
        a = upcoming[0]
        facts.append(f"Next due: [{lbl(plain_name(a['name']))}](NOTE:asg:{a['id']}), {fmt_day(a['due_at'])}")
    facts += [week_status(P), " · ".join(["[Grades](NOTE:grades)", f"[Canvas]({ORIGIN}/courses/{c['id']})"] + ([c["term"]] if c.get("term") else []))]
    lines.append(f"# {unit.code} {plain_name(c['name'])}\n\n" +
                 (f"> [!success] {pct(cur)} on marked work" + (f" · {band}" if band else "") if cur is not None else "> [!info] No marks released yet") +
                 "\n" + "\n".join(f"> - {x}" for x in facts))
    table = P.assessment_table()
    if table:
        lines.append("## Assessments\n\n" + table)
    for d, title in (("3 Weeks", "Weeks"), ("1 Course Info", "Course info"), ("2 Assessments", "About the assessments")):
        ns = [n for n in P.notes if Path(n["path"]).parent.name == d and n["kind"] != "assessment"]
        if not ns:
            continue
        ns.sort(key=lambda n: Path(n["path"]).name)
        lines.append(f"## {title}\n\n" + "\n".join(f"- [{lbl(Path(n['path']).stem)}](NOTE:{n['key']})"
                                                     for n in ns))
    if last_update_lines:
        lines.append("## Last update\n\n" + "\n".join(f"- {x}" for x in last_update_lines))
    path = index_path(unit)
    note = {"key": "index", "kind": "index", "title": c["name"], "secs": [], "path": path, "fm": fm, "module_ids": [], "count": 0,
            "body": resolve_links("\n\n".join(lines) + "\n", T, P, unit.received)}
    prev = next((n for n in unit.old.get("notes", []) if n.get("key") == "index"), None)
    if unit.index_note:                    # the feedback step writes the index again: compare with this run's own text (Q49)
        prev = {**unit.index_note, "sha": unit.index_note.get("gen_sha")}
    elif prev:
        prev = repair_index_record(unit, path, prev)
    old_sha = prev.get("sha") if prev else None
    if "index" in unit.frozen and path.exists():
        note["gen_sha"], note["edited"], note["parts"] = old_sha, bool(prev and prev.get("edited")), (prev or {}).get("parts")
        unit.result.setdefault("frozen", []).append(path.name)
        unit.result["index"] = "frozen"
        unit.index_note = note
        return note
    st = write_note(unit, P, note, unit.received, old_sha, None, bool(prev and prev.get("edited")), no_record_ok=prev is None,
                    parts=(prev or {}).get("parts"))
    res = unit.result
    res["index"] = st          # the index changes on most runs (its Last update line), so it stays out of "written"
    unit.index_note = note
    if note.get("edited") and path.name not in res.setdefault("edited", []):
        res["edited"].append(path.name)
    if path.name != "INDEX.md" and (T / "INDEX.md").exists():
        res["own_index"] = True
    return note


# ---------------------------------------------------------------- changes since the last run
def diff_changes(old, P, b):
    ch = {"announcements": [], "edited": [], "added": [], "marks": [], "modules": []}
    oldmods = old.get("modules", [])
    old_items = {}
    for m in oldmods:
        for p in m.get("pages", m.get("items", [])):
            old_items[p.get("key") or p.get("slug")] = p.get("updated_at")
    old_mod_names = {norm(m.get("name")) for m in oldmods}
    for m in b.get("modules") or []:
        if oldmods and norm(m["name"]) not in old_mod_names:
            ch["modules"].append(m["name"].strip())
        for it in m["items"]:
            if it["type"] == "SubHeader":
                continue
            k = it.get("page_url") or f"{it['type']}:{it.get('content_id')}"
            if k in old_items:
                if it.get("updated_at") and old_items[k] and it["updated_at"] != old_items[k]:
                    ch["edited"].append((m["name"].strip(), it["title"].strip()))
            elif oldmods:
                ch["added"].append((m["name"].strip(), it["title"].strip()))
    old_asg = {a.get("id"): a for a in old.get("assignments", [])}
    for a in b.get("assignments") or []:
        o = old_asg.get(a["id"])
        s = a.get("submission") or {}
        if s.get("score") is not None and (o is None and old or (o is not None and not o.get("graded"))):
            ch["marks"].append(f"{short_title(a['name'])} {pts(s['score'])}/{pts(a.get('points_possible'))}")
    old_ann = {str(a.get("id")) for a in old.get("announcements", [])}
    if old.get("announcements") is not None:
        for a in b.get("announcements") or []:
            if str(a["id"]) not in old_ann:
                ch["announcements"].append(a["title"])
    return ch


# ---------------------------------------------------------------- v3 migration
def backup_notes(T: Path, paths, label):
    """Zip the given files under .easel/backups and read the zip back. Returns the zip path, or None
    when the zip does not hold every file byte for byte. Nothing is deleted unless this returns a path."""
    files = [Path(p) for p in paths if Path(p).is_file()]
    if not files:
        return None
    dest = T / ".easel" / "backups"
    dest.mkdir(parents=True, exist_ok=True)
    z = dest / f"{label}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    k = 2
    while z.exists():
        z = dest / f"{label}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{k}.zip"
        k += 1
    with zipfile.ZipFile(lp(z), "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(lp(f), f.relative_to(T).as_posix())
    try:
        with zipfile.ZipFile(lp(z)) as zf:
            if zf.testzip() is not None:
                return None
            for f in files:
                if zf.read(f.relative_to(T).as_posix()) != Path(f).read_bytes():
                    return None
    except Exception:
        return None
    return z


def backup_v3(T: Path):
    """Zip the v3 notes and manifest before v4 writes anything. Files/ is left in place: v4 does not move or delete it."""
    paths = []
    for d in MANAGED[:3]:
        paths += [f for f in ((T / d).rglob("*") if (T / d).is_dir() else []) if f.is_file()]
    paths += [T / name for name in ("INDEX.md", ".canvas-manifest.json") if (T / name).exists()]
    return backup_notes(T, paths, "v3-notes")


def pristine(e, prev, old_format):
    """True when a note on disk is exactly what easel wrote: no text under My notes, no properties of the
    student's own, and the generated part matches the recorded hash. Modification times prove nothing."""
    if not prev or not prev.get("sha") or prev.get("edited"):
        return False
    fm, body = split_frontmatter(e["text"])
    gen, mine = split_my_notes(body)
    if (mine or "").strip() or any(k not in OWNED_FM for k, _ in fm_blocks(fm)):
        return False
    if old_format == 3:
        return raw_sha(e["text"]) == prev["sha"] or raw_sha(e["text"].replace("\r\n", "\n").replace("\r", "\n")) == prev["sha"]
    return sha(gen) == prev["sha"]


def rename_notes(unit, P, T, res):
    """Q35: rename notes in two phases, so that a swap or a chain of renames works.
    easel drops a rename whose target holds a file that stays, and that note keeps its old name."""
    moves = [(n, Path(n["rename_from"]), Path(n["path"])) for n in P.notes if n.get("rename_from") and Path(n["rename_from"]).exists()]
    while True:
        leaving = {str(s).lower() for _, s, _ in moves}
        keep, drop, targets = [], [], set()
        for n, s, d in moves:
            k = str(d).lower()
            if k in targets or (d.exists() and k not in leaving and not os.path.samefile(s, d)):
                drop.append((n, s, d))
            else:
                targets.add(k)
                keep.append((n, s, d))
        for n, s, d in drop:
            n["path"] = s
            n.pop("rename_from", None)
            res.setdefault("rename_failed", []).append(f"{s.name} (a file named {d.name} is in the way)")
        moves = keep
        if not drop:
            break
    staged = [(s.with_name(f"{s.name}.easel-rename-{i}"), s, d) for i, (n, s, d) in enumerate(moves)]
    line = [[p.relative_to(T).as_posix() for p in (s, tmp, d)] for tmp, s, d in staged]
    if staged:
        note_down(unit, renames=line)
    for tmp, s, d in staged:
        os.rename(lp(s), lp(tmp))
    if staged:
        note_down(unit, renames=line, aside=True)
    for tmp, s, d in staged:
        d.parent.mkdir(parents=True, exist_ok=True)
        os.rename(lp(tmp), lp(d))
        res["renamed"] += 1
        res.setdefault("renames", []).append(f"{s.relative_to(T).as_posix()} → {d.name}")


# ---------------------------------------------------------------- finalize one unit
def finalize(unit: Unit, phase="main"):
    t0 = time.time()
    P, T, b = unit.plan, unit.target, unit.bundle
    res = unit.result
    if phase == "main":
        res.update({"moved": 0, "renamed": 0, "removed": [], "kept_removed": [], "written": [], "new": [], "edited": [], "backup": None,
                    "whole": {}, "clash": {}, "renames": [], "rename_failed": []})
        if unit.old_format == 3 and not (T / ".easel" / "manifest.json").exists():
            res["backup"] = backup_v3(T)
            if res["backup"] is None:
                raise RuntimeError("the backup of the v3 notes could not be verified, so nothing was changed")
        for p in P.fplan.values():
            src = p.get("move_from")
            if src and Path(src).exists() and not Path(p["path"]).exists():
                Path(p["path"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(lp(src), lp(p["path"]))
                res["moved"] += 1
        rename_notes(unit, P, T, res)
        res["web_pages"] = []
        for p in P.fplan.values():
            bad = p.get("web_page")
            if bad and Path(bad).is_file():
                Path(bad).unlink()
                res["web_pages"].append(Path(bad).relative_to(T).as_posix())
                try:
                    Path(bad).parent.rmdir()       # the folder easel made for it, when nothing else is in it
                except OSError:
                    pass
        for fid, src in unit.received.items():
            p = P.fplan[fid]
            dest = Path(p["path"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and not p.get("replace"):
                st, ext = os.path.splitext(dest.name)
                dest = P.fit(dest.parent, st, f"-{fid}{ext}")
                p["path"] = dest
            p["sha"] = file_sha(Path(src))
            meta = (b.get("files") or {}).get(fid) or {}
            note_down(unit, files={"id": fid, "name": meta.get("display_name"), "path": dest.relative_to(T).as_posix(),
                                   "size": meta.get("size"), "updated_at": meta.get("updated_at"), "sha": p["sha"]})
            # Downloads wait in the system temp folder, which can sit on another drive than the notes (5.1.0).
            replace_file(src, dest)
        unit.drop_staging()
        failed_downloads(unit, P)
        plan_texts(unit, P)
    old_notes = {x.get("path"): x for x in unit.old.get("notes", [])}
    targets = P.notes if phase == "main" else [n for n in P.notes if n.get("asg_id") in unit.feedback_asg]
    for n in targets:
        n["path"] = Path(n["path"])
        # Q35: a renamed note keeps the record of the file it came from.
        rel = Path(n.get("from") or n["path"]).relative_to(T).as_posix()
        prev = old_notes.get(rel) or {}
        if phase == "main" and n["path"].exists() and (n.get("frozen") or n["kind"] in unit.frozen or n["key"] in unit.frozen):
            n["gen_sha"], n["edited"], n["parts"] = prev.get("sha"), bool(prev.get("edited")), prev.get("parts")
            res.setdefault("frozen", []).append(n["path"].name)
            continue
        if phase != "main":
            old_sha, legacy, was_edited, parts = n.get("gen_sha"), None, n.get("edited", False), n.get("parts")
        elif unit.old_format == 4 or prev.get("parts"):      # a v3 folder has parts where a stopped run wrote the note
            old_sha, legacy, was_edited, parts = prev.get("sha"), None, bool(prev.get("edited")), prev.get("parts")
        else:
            old_sha, legacy, was_edited, parts = None, prev.get("sha"), False, None
        st = write_note(unit, P, n, unit.received, old_sha, legacy, was_edited, parts=parts)
        if n.get("edited") and n["path"].name not in res["edited"]:
            res["edited"].append(n["path"].name)
        if st in ("written", "new") and phase == "main":
            res["written" if st == "written" else "new"].append(n["path"].name)
    # The records of held notes stay in the manifest, in both phases, so the next run still knows easel wrote them.
    held = [old_notes[r] for r in (x.relative_to(T).as_posix() for x in getattr(P, "held", [])) if r in old_notes]
    for x in getattr(P, "held", []) if phase == "main" else []:
        res.setdefault("frozen", []).append(x.name)
    if phase == "main":
        write_generated(unit, P, P.tplan, "transcripts")
        write_generated(unit, P, P.xplan, "texts")
        # Notes whose module left Canvas, and v3 notes that v4 replaces. A note with the student's text,
        # properties or edits stays where it is. A note that is exactly what easel wrote is zipped, the zip
        # is read back, and only then is the note removed.
        gone = []
        for e in P.stale:
            prev = old_notes.get(e["path"].relative_to(T).as_posix())
            if pristine(e, prev, unit.old_format):
                gone.append(e)
            else:
                res["kept_removed"].append(e["path"].name)
        if gone:
            z = backup_notes(T, [e["path"] for e in gone], "removed-notes")
            if z is None:
                res["kept_removed"] += [e["path"].name for e in gone]
            else:
                res["removed_backup"] = z
                for e in gone:
                    e["path"].unlink()
                    res["removed"].append(e["path"].name)
    changes = {} if unit.first_run else diff_changes(unit.old, P, b)
    summary_lines = summary_for(unit, changes)
    index_note = write_index(unit, P, last_updates(unit, summary_lines[1:]))
    manifest = {
        "version": 4, "easel": VERSION, "canvas": ORIGIN, "course_id": b["course"]["id"], "course_name": b["course"]["name"],
        "course_code": b["course"].get("course_code"), "scraped": TODAY, "scraped_at": b.get("scraped_at"),
        "notes": [note_record(T, n) for n in P.notes + [index_note]] + held,
        "modules": [{"id": m["id"], "name": m["name"], "items": [{"key": it.get("page_url") or f"{it['type']}:{it.get('content_id')}",
                     "type": it["type"], "title": it["title"], "updated_at": it.get("updated_at")} for it in m["items"] if it["type"] != "SubHeader"]}
                    for m in b.get("modules") or []],
        "files": file_records(unit, P),
        "announcements": [{"id": a["id"], "title": a["title"], "posted_at": a["posted_at"]} for a in b.get("announcements") or []],
        "assignments": [{"id": a["id"], "name": a["name"], "due_at": a.get("due_at"), "updated_at": a.get("updated_at"),
                         "rubric_criteria": len(a.get("rubric") or []), "graded": (a.get("submission") or {}).get("score") is not None}
                        for a in b.get("assignments") or []],
        "feedback": P.feedback, "news": unit.news,
        "transcripts": [{"key": k, "path": Path(p["path"]).relative_to(T).as_posix(), "sha": p["sha"], "words": p["words"]}
                        for k, p in P.tplan.items() if not p.get("missing") and p.get("sha")],
        "texts": [{"key": k, "path": Path(p["path"]).relative_to(T).as_posix(), "sha": p["sha"], "words": p["words"]}
                  for k, p in P.xplan.items() if not p.get("missing") and p.get("sha")],
    }
    text = json.dumps(manifest, indent=1, ensure_ascii=False)
    if unfinished_path(T).exists():
        note_down(unit, manifest=sha(text))
    write_text(T / ".easel" / "manifest.json", text)
    remove_file(unfinished_path(T))        # the manifest holds it all now
    unit.noted = False
    if phase == "main" and (T / ".canvas-manifest.json").exists() and res.get("backup"):
        (T / ".canvas-manifest.json").unlink()
    unit.ledger = build_ledger(unit, P)
    unit.coverage_line = coverage_line(unit, unit.ledger)
    write_coverage(unit, P, unit.ledger, unit.coverage_line)
    unit.timing["build_s"] = round(time.time() - t0, 1)
    unit.report = full_report(unit, changes)
    write_text(T / ".easel" / "report.txt", unit.report + "\n")
    unit.summary = "\n".join(summary_lines)
    unit.done = True


def failed_downloads(unit, P):
    """Add one INCOMPLETE line for the downloads that may work on the next run (owner, 2026-10-19)."""
    fids = [fid for fid, st in unit.failed.items() if download_may_pass(st) and fid in P.fplan]
    if not fids:
        return
    why = sorted({download_text(unit.failed[fid]) for fid in fids})
    kept = sum(1 for fid in fids if local_copy(P.fplan[fid], fid, unit.received))
    parts = ([f"{kept} last good cop{'ies' if kept != 1 else 'y'} kept"] if kept else []) + \
            ([f"{len(fids) - kept} linked to Canvas"] if len(fids) > kept else [])
    unit.incomplete.append(f"{len(fids)} file{'s' if len(fids) != 1 else ''} did not download ({'; '.join(why)}): " + ", ".join(parts))


def file_records(unit, P):
    """The manifest's file list: where each file is, Canvas's revision of it, and the hash easel last wrote or saw."""
    files = unit.bundle.get("files") or {}
    out = []
    for fid, p in P.fplan.items():
        meta, rec = files.get(fid) or {}, p.get("rec") or {}
        if p.get("path") and (p["action"] == "reuse" or fid in unit.received):
            path = Path(p["path"])
            sha_ = p.get("sha") or rec.get("sha")
            if not sha_ and path.exists():
                try:
                    sha_ = file_sha(path)
                except OSError:
                    sha_ = None
            out.append({"id": fid, "name": meta.get("display_name"), "path": path.relative_to(unit.target).as_posix(),
                        "size": meta.get("size"), "updated_at": meta.get("updated_at"), "sha": sha_})
        elif p.get("fallback") and Path(p["fallback"]).exists() and rec:
            out.append(dict(rec, id=fid))        # the new version did not arrive: keep the old record so the next run tries again
    # Files this run did not meet, for example because a read failed, keep their record while they exist on disk.
    seen = {x["id"] for x in out}
    for rec in unit.old.get("files", []):
        if str(rec.get("id")) not in seen and str(rec.get("id")) not in P.fplan and rec.get("path") and (unit.target / rec["path"]).exists():
            out.append(dict(rec, id=str(rec["id"])))
    return out


def write_generated(unit, P, plan, what):
    """Write one generated file per plan entry: transcripts of videos, text of decks and documents.
    A file the student changed stays as they left it."""
    res = unit.result
    tr = res.setdefault(what, {"new": [], "written": [], "unchanged": 0, "edited": [], "missing": []})
    old = {x.get("key"): x for x in unit.old.get(what, [])}
    for key, p in plan.items():
        if p.get("missing"):
            tr["missing"].append(p["title"])
            continue
        path, prev = Path(p["path"]), old.get(key) or {}
        cur = read_text(path) if path.exists() else None
        if cur is not None:
            if prev.get("sha") and sha(cur) != prev["sha"]:
                tr["edited"].append(path.name)
                p["sha"] = prev["sha"]
                continue
            fm_old, _ = split_frontmatter(cur)
            candidate = render_fm(p["fm"], [], fm_value(fm_old, "updated") or TODAY) + p["text"]
            if normalize(candidate) == normalize(cur):
                tr["unchanged"] += 1
                p["sha"] = sha(cur)
                continue
            if not prev.get("sha"):          # no record of writing this file: it is not ours to replace
                tr["edited"].append(path.name)
                p["sha"] = None
                continue
        text = render_fm(p["fm"], [], TODAY) + p["text"]
        p["sha"] = sha(text)
        note_down(unit, **{what: {"key": key, "path": path.relative_to(unit.target).as_posix(), "sha": p["sha"], "words": p["words"]}})
        write_text(path, text)
        tr["new" if cur is None else "written"].append(path.name)


def service_name(url, tools=None):
    """The service behind a link: the host table above, or the host itself.
    A Canvas tool link names its tool through the launch host that the browser script read (`tools`)."""
    try:
        u = urllib.parse.urlparse(url or "")
        if "external_tools" in u.path:
            inner = urllib.parse.parse_qs(u.query).get("url")
            if inner:
                return service_name(inner[0])
            t = (tools or {}).get(url) or {}
            if t.get("host"):
                return service_name("https://" + t["host"])
            return "Canvas tool"
        host = (u.hostname or "").lower()
    except ValueError:
        return "unknown"
    if not host:
        return "unknown"
    for key, name in SERVICES:
        if key in host:
            return name
    return re.sub(r"^www\.", "", host)


KNOWN_SERVICES = {name for _, name in SERVICES}
GENERIC_LABEL = re.compile(r"^(Embedded (iframe|video|audio|embed)|Video on Canvas|Open on Canvas)$", re.I)


def name_links(text, tools):
    """Put the service name into links that leave Canvas or open a Canvas tool: `[Lecture 3 (Echo360)](...)`."""
    def rep(m):
        label, url = m.group(1), m.group(2)
        if "external_tools" not in url and not any(k in url.lower() for k, _ in SERVICES):
            return m.group(0)
        name = service_name(url, tools)
        if name not in KNOWN_SERVICES or name.lower() in label.lower():
            return m.group(0)
        if GENERIC_LABEL.match(label.strip()):
            return f"[{name}]({url})"
        return f"[{label} ({name})]({url})"
    return re.sub(r"\[([^\]\n]*)\]\((https?://[^)\s]+)\)", rep, text)


def build_ledger(unit, P):
    """One row for every object Canvas showed easel and what became of it. Rule 3 of the extraction model."""
    b, T = unit.bundle, unit.target
    files = b.get("files") or {}
    refs = b.get("refs") or {}
    rows, done_media, done_refs = [], set(), set()

    def row(kind, title, found_in, outcome, detail=""):
        rows.append({"kind": kind, "title": (title or "").strip() or "(untitled)", "found_in": found_in, "outcome": outcome, "detail": detail})

    def item_outcome(it):
        if it.get("kept_locked"):
            why = status_text(it["status"]) if it.get("status") not in (None, 200) else "locked on Canvas"
            return "copied", f"kept from {it['kept_locked']}; {why}"
        if it.get("locked") and it.get("status") in (None, 200) and own_text(it):
            return "copied", "locked on Canvas, text still shown"
        if it.get("locked") or it.get("status") not in (None, 200):
            exp = it.get("lock_explanation")
            if it.get("status") not in (None, 200):
                return "refused", status_text(it["status"])
            return "refused", "locked: " + re.sub(r"<[^>]+>", "", str(exp or "")).strip()[:80] if exp else "locked on Canvas"
        if it.get("kept_from"):
            return "copied", f"kept from {it['kept_from']}; did not load today"
        return "copied", ""

    def embedded(url, found_in):
        """Images, services and links inside one piece of Canvas text."""
        for r in refs.get(url) or []:
            kind, rid = r.get("kind"), r.get("id")
            key = (kind, rid, found_in)   # one row per object per note; the same banner on ten pages of one note is one row
            if kind in ("file",) or key in done_refs:
                continue          # files have their own rows below
            done_refs.add(key)
            if kind == "media":
                done_media.add(rid)
                tp = P.tplan.get(rid) or {}
                if tp.get("missing"):
                    if tp.get("status") not in (None, 200):
                        row("media", tp.get("title") or r.get("title"), found_in, "refused", f"{status_text(tp['status'])} on the subtitle track")
                    else:
                        row("media", tp.get("title") or r.get("title"), found_in, "unsupported", "no transcript on Canvas")
                elif tp:
                    row("media", tp["title"], found_in, "transcript", f"{tp['words']:,} words")
                else:
                    row("media", r.get("title"), found_in, "unsupported", "video not asked for")
            elif kind == "image":
                what = r.get("image") or "alt text"
                if what == "equation":
                    row("image", r.get("title") or "equation", found_in, "copied", "equation, kept as LaTeX")
                else:
                    row("image", r.get("title") or "(no alt text)", found_in, "skipped",
                        ("decorative, " if what == "decorative" else "no alt text, " if what == "no alt text" else "") + "images stay on Canvas")
            elif kind == "lti":
                row("lti", r.get("title"), found_in, "link", service_name(rid, P.tools))
            elif kind == "external":
                row("external", r.get("title"), found_in, "link", service_name(rid))

    cid = P.cid
    for n in P.notes:
        title = n["title"]
        if n["kind"] in ("week", "module"):
            for m in b.get("modules") or []:
                if m["id"] not in n["module_ids"]:
                    continue
                for it in m["items"]:
                    t = it["type"]
                    if t == "SubHeader":
                        continue
                    if t == "Page":
                        url = f"{ORIGIN}/courses/{cid}/pages/{it.get('page_url')}"
                        oc, d = item_outcome(it)
                        row("page", it["title"], title, oc, d)
                        embedded(url, title)
                    elif t == "Assignment":
                        a = P.asg.get(it.get("assignment_id") or it.get("content_id"))
                        if a:
                            row("assignment", it["title"], title, "copied", "assessment note")
                        else:
                            row("assignment", it["title"], title, "refused", f"HTTP {it.get('status') or '?'}")
                    elif t == "Quiz":
                        oc, d = item_outcome(it)
                        if oc == "copied":
                            x = it.get("attempts") or {}
                            n_att = len(x.get("attempts") or [])
                            what = f"description, settings and {n_att} attempt{'s' if n_att != 1 else ''}" if x.get("status") in (None, 200) else f"description and settings; attempts refused: HTTP {x['status']}"
                            d = f"{what}; {d}" if it.get("locked") and d else what
                        row("quiz", it["title"], title, oc, d)
                        embedded(it.get("html_url"), title)
                    elif t == "Discussion":
                        oc, d = item_outcome(it)
                        rp = it.get("replies") or {}
                        if oc == "copied" and rp.get("status") not in (None, 200):
                            d = (f"{d}; " if it.get("locked") and d else "") + f"replies refused: HTTP {rp['status']}"
                        row("discussion", it["title"], title, oc, d)
                        embedded(it.get("html_url"), title)
                        embedded(f"{ORIGIN}/courses/{cid}/discussion_topics/{it.get('content_id')}", title)
                    elif t == "File":
                        pass      # files have their own rows below
                    elif t == "ExternalUrl":
                        row("external", it["title"], title, "link", service_name(it.get("external_url")))
                    elif t == "ExternalTool":
                        row("lti", it["title"], title, "link", service_name(it.get("external_url") or it.get("html_url"), P.tools))
                    else:
                        row(t.lower(), it["title"], title, "unsupported", f"module item type {t}")
        elif n["kind"] == "assessment":
            a = P.asg.get(n["asg_id"])
            if a:
                s = a.get("submission") or {}
                bits = [f"brief kept from {a['kept_locked']}, locked on Canvas" if a.get("kept_locked") else "brief"]
                if a.get("rubric"):
                    bits.append("rubric")
                if s.get("score") is not None:
                    bits.append("mark")
                if s.get("comments"):
                    bits.append("comments")
                if a.get("is_quiz_lti"):
                    bits.append("New Quiz: questions are not available to students")
                row("assignment", a["name"], title, "copied", ", ".join(bits))
                embedded(a.get("html_url"), title)
        elif n["key"] == "announcements":
            for a in b.get("announcements") or []:
                row("announcement", a["title"], title, "copied")
                embedded(a.get("html_url"), title)
        elif n["key"] == "inbox":
            for c in b.get("inbox") or []:
                row("conversation", c.get("subject"), title, "copied", f"{len(c.get('messages') or [])} messages")
            for c in b.get("inbox_skipped") or []:
                row("conversation", c.get("subject"), title, "refused" if c.get("status") else "skipped", c.get("reason") or "")
        elif n["key"] == "course_info":
            embedded(f"{ORIGIN}/courses/{cid}/assignments/syllabus", title)
            for e in b.get("events") or []:
                row("event", e.get("title"), title, "copied", fmt_dt(e.get("start_at")) or "")
                embedded(e.get("html_url"), title)
        elif n["key"] == "other_pages":
            for pg in b.get("extra_pages") or []:
                oc, d = item_outcome(pg)
                row("page", pg["title"], title, oc, d or ("course home page" if pg.get("front_page") else "not in any module"))
                embedded(f"{ORIGIN}/courses/{cid}/pages/{pg.get('page_url')}", title)
        elif n["key"] == "other_discussions":
            for d_ in b.get("extra_discussions") or []:
                oc, d = item_outcome(d_)
                row("discussion", d_["title"], title, oc, d or ("graded discussion, linked from its assessment note" if d_.get("assignment_id") in P.asg else "not in any module"))
                embedded(d_.get("html_url"), title)
                embedded(f"{ORIGIN}/courses/{cid}/discussion_topics/{d_.get('id')}", title)
    # files: one row per file easel met, whatever became of it
    for fid, p in P.fplan.items():
        meta = files.get(fid) or {}
        name = meta.get("display_name") or f"file {fid}"
        note = P.file_refs.get(fid)
        found = note["title"] if note else "Course files"
        act = p.get("action")
        if act == "reuse" or (act == "download" and fid in unit.received):
            x = P.xplan.get(fid) or {}
            if x.get("missing"):
                row("file", name, found, "file", f"saved; text unreadable: {x.get('error')}")
            elif x:
                row("file", name, found, "file", f"saved; {'slide text' if x.get('kind') == 'slides' else 'text'} saved, {x['words']:,} words")
            else:
                row("file", name, found, "file", "saved")
        elif act == "download":
            kept = "; the last good copy stays linked" if local_copy(p, fid, unit.received) else ""
            row("file", name, found, "refused", f"download failed: {download_text(unit.failed.get(fid, '?'))}{kept}")
        elif act == "locked":
            if local_copy(p, fid, unit.received):
                row("file", name, found, "file", f"saved before; {lock_text(meta)}")
            else:
                row("file", name, found, "refused", lock_text(meta))
        elif act == "dead":
            row("file", name, found, "refused", f"HTTP {p.get('status') or '?'}")
        elif act == "image":
            row("file", name, found, "skipped", "image file, images stay on Canvas")
        elif act == "media":
            size = p.get("size") or 0
            row("file", name, found, "link", f"video, audio or large file ({size / (1 << 20):.0f} MB), left as a Canvas link")
        else:
            row("file", name, found, "unsupported", str(act))
    # media that no page text pointed at (older bundles carry no refs)
    for key, tp in P.tplan.items():
        if key in done_media:
            continue
        found = tp.get("note") or "?"
        if tp.get("missing"):
            row("media", tp["title"], found, "refused" if tp.get("status") not in (None, 200) else "unsupported",
                f"{status_text(tp['status'])} on the subtitle track" if tp.get("status") not in (None, 200) else "no transcript on Canvas")
        else:
            row("media", tp["title"], found, "transcript", f"{tp['words']:,} words")
    # whole lists Canvas refused
    names = {"pages": "page list", "files": "file list", "discussions": "discussion list", "inbox": "Inbox", "staff": "teaching staff",
             "grading_scheme": "grade scale", "assignment_groups": "assignment groups", "announcements": "announcement list",
             "submissions": "your submissions", "modules": "module list", "assignments": "assignment list", "course": "course", "events": "calendar",
             "groups": "your groups"}
    for k, v in (unit.raw_status or b.get("api_status") or {}).items():
        if v not in (200, None):
            kept = (b.get("kept_from") or {}).get(k)
            row(k.rstrip("s") if k != "grading_scheme" else "grade scale", names.get(k, k), "whole unit", "copied" if kept else "refused",
                status_text(v) + (f", kept from {kept}" if kept else ""))
    totals = {"outcome": {}, "kind": {}, "service": {}}
    for r in rows:
        totals["outcome"][r["outcome"]] = totals["outcome"].get(r["outcome"], 0) + 1
        totals["kind"][r["kind"]] = totals["kind"].get(r["kind"], 0) + 1
        if r["outcome"] == "link" and r["kind"] in ("lti", "external"):
            totals["service"][r["detail"] or "unknown"] = totals["service"].get(r["detail"] or "unknown", 0) + 1
    return {"rows": rows, "totals": totals}


def coverage_line(unit, ledger):
    """One line for the chat: what easel did with everything Canvas showed it."""
    t = ledger["totals"]["outcome"]
    svc = sorted(ledger["totals"]["service"].items(), key=lambda kv: (-kv[1], kv[0]))
    bits = []
    if t.get("copied"):
        bits.append(f"{t['copied']} items copied")
    if t.get("transcript"):
        bits.append(f"{t['transcript']} transcript{'s' if t['transcript'] != 1 else ''}")
    if t.get("file"):
        bits.append(f"{t['file']} file{'s' if t['file'] != 1 else ''}")
    if t.get("link"):
        top = ", ".join(f"{n} {c}" for n, c in svc[:3])
        bits.append(f"{t['link']} link{'s' if t['link'] != 1 else ''}" + (f" ({top})" if top else ""))
    if t.get("refused"):
        bits.append(f"{t['refused']} refused")
    if t.get("unsupported"):
        bits.append(f"{t['unsupported']} unsupported")
    if t.get("skipped"):
        kinds = {}
        for r in ledger["rows"]:
            if r["outcome"] == "skipped":
                k = "image" if r["kind"] in ("image", "file") else "Inbox thread" if r["kind"] == "conversation" else r["kind"]
                kinds[k] = kinds.get(k, 0) + 1
        bits.append(" and ".join(f"{c} {k}{'s' if c != 1 else ''}" for k, c in kinds.items()) + " skipped")
    return f"{unit.code}: " + ", ".join(bits) if bits else f"{unit.code}: nothing found on Canvas"


def write_coverage(unit, P, ledger, line):
    """`.easel/coverage.json` and `.easel/coverage.md`: the full ledger, totals first."""
    T, b = unit.target, unit.bundle
    c = b["course"]
    data = {"easel": VERSION, "unit": unit.code, "canvas": ORIGIN, "course_id": c["id"], "course_name": c["name"], "updated": TODAY,
            "summary": line, "totals": ledger["totals"], "rows": ledger["rows"]}
    write_text(T / ".easel" / "coverage.json", json.dumps(data, indent=1, ensure_ascii=False))
    t = ledger["totals"]
    L = [f"# Coverage: {unit.code}", "", f"{line}. Checked {TODAY} against {host_of(ORIGIN)}, easel {VERSION}.", "",
         "Every item Canvas showed easel in this unit, and what happened to it. Outcomes: copied into a note, transcript saved, "
         "file saved, left as a link, refused by Canvas, unsupported by easel, skipped by policy.", "",
         "## Totals", "", "| Outcome | Items |", "| --- | --- |"]
    L += [f"| {o} | {t['outcome'][o]} |" for o in OUTCOMES if t["outcome"].get(o)]
    if t["service"]:
        L += ["", "| Service | Links |", "| --- | --- |"]
        L += [f"| {cell(n)} | {k} |" for n, k in sorted(t["service"].items(), key=lambda kv: (-kv[1], kv[0]))]
    L += ["", "| Kind | Items |", "| --- | --- |"]
    L += [f"| {k} | {v} |" for k, v in sorted(t["kind"].items(), key=lambda kv: (-kv[1], kv[0]))]
    L += ["", "## Every item", ""]
    by_note = {}
    for r in ledger["rows"]:
        by_note.setdefault(r["found_in"], []).append(r)
    for note, rs in by_note.items():
        L += [f"### {note}", "", "| Kind | Title | Outcome | Detail |", "| --- | --- | --- | --- |"]
        L += [f"| {r['kind']} | {cell(r['title'])[:90]} | {r['outcome']} | {cell(r['detail'])} |" for r in rs]
        L.append("")
    write_text(T / ".easel" / "coverage.md", "\n".join(L).rstrip() + "\n")


def user_paths(T: Path, P: Planner):
    return [x for x in T.iterdir() if x.name not in MANAGED_TOP and x.name != ".DS_Store"
            and not (x.name in INDEX_NAMES and index_is_ours(x))] + list(P.user_notes)


def short_title(name, unit=""):
    s = UNIT_PREFIX.sub("", name or "").strip(" -:|")
    s = re.sub(r"\s*\((?:submit here|[\d.]+%)\)\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*(submission link|submit here!?|submission)\s*$", "", s, flags=re.I).strip(" -:|.")
    return s if len(s) <= 48 else s[:46].rstrip() + "…"


def summary_for(unit, changes):
    """One line per unit for the chat, plus the facts that need the student."""
    P, b = unit.plan, unit.bundle
    bits = []
    if changes.get("announcements"):
        n = len(changes["announcements"])
        bits.append(f"{n} new announcement{'s' if n != 1 else ''}")
    if changes.get("marks"):
        bits.append("marks released: " + ", ".join(changes["marks"][:3]) + (" and more" if len(changes["marks"]) > 3 else ""))
    weeks = sorted({m for m, _ in changes.get("edited", []) + changes.get("added", []) if WEEK_RE.match(m)})
    other = len({m for m, _ in changes.get("edited", []) + changes.get("added", [])} - set(weeks))
    if weeks:
        bits.append("changed: " + ", ".join(re.sub(r"^\s*(weeks?\s*\d+).*$", r"\1", w, flags=re.I).title() for w in weeks[:4]) +
                    (" and more" if len(weeks) > 4 else ""))
    if other:
        bits.append(f"{other} other module{'s' if other != 1 else ''} changed")
    fb = unit.result.get("feedback_saved") or []
    if fb:
        bits.append("annotated feedback saved for " + ", ".join(fb[:3]))
    tr = unit.result.get("transcripts") or {}
    n_tr = len(tr.get("new", [])) + len(tr.get("written", []))
    if n_tr:
        bits.append(f"{n_tr} transcript{'s' if n_tr != 1 else ''} saved")
    tx = unit.result.get("texts") or {}
    n_tx = len(tx.get("new", [])) + len(tx.get("written", []))
    if n_tx:
        bits.append(f"{n_tx} deck{'s' if n_tx != 1 else ''} or document{'s' if n_tx != 1 else ''} as text")
    if unit.first_run:
        bits.append(f"first run: {len(P.notes)} notes")
    if not bits and unit.result.get("written"):
        names = [os.path.splitext(x)[0] for x in unit.result["written"][:3]]
        bits.append("updated: " + ", ".join(names) + (" and more" if len(unit.result["written"]) > 3 else ""))
    if not bits:
        bits.append("no changes on Canvas")
    if unit.incomplete:
        bits.insert(0, "INCOMPLETE, Canvas did not answer everything: " + "; ".join(unit.incomplete))
    cur = P.grades.total()
    if cur is not None:
        band = band_of(P.scheme, cur)
        bits.append(f"average on marked work {pct(cur)}" + (f" ({band})" if band else ""))
    lines = [f"{unit.code}: " + "; ".join(bits) + "."]
    for x in bits:
        lines.append(x)
    return lines


def full_report(unit, changes):
    P, T, b = unit.plan, unit.target, unit.bundle
    ok, bad, broken, leftovers, orphans = check_links(T)
    after = snapshot(user_paths(T, P))
    before = unit.before
    changed_user = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    # The student owns a note that they wrote or changed. Its links stand in this report, and the chat says nothing about them.
    theirs = {p.relative_to(T).as_posix() for p in P.user_notes}
    kept = {name for x in (unit.result, unit.result.get("transcripts") or {}, unit.result.get("texts") or {}) for name in x.get("edited") or []}
    ours = [x for x in (line.split(" -> ")[0] for line in broken) if x not in theirs and x.rsplit("/", 1)[-1] not in kept and not x.endswith(" (My notes)")]
    unit.checks = {"links_ok": ok, "links_bad": bad, "links_ours": len(ours), "leftovers": len(leftovers), "user_changed": len(changed_user), "orphans": len(orphans),
                   "personal_changed": len(unit.result.get("personal_changed") or [])}
    acts = {}
    for p in P.fplan.values():
        acts[p["action"]] = acts.get(p["action"], 0) + 1
    c = b["course"]
    res = unit.result
    L = [f"== {unit.code} | {c['id']} {c['name']} | easel {VERSION} | {datetime.now().strftime('%Y-%m-%d %H:%M')}",
         f"notes: {len(P.notes)} ({len(res.get('new', []))} new, {len(res.get('written', []))} updated) | words {sum(words(chr(10).join(s for _, s in n['secs'] if s)) for n in P.notes):,}",
         f"files: {len(unit.received)} downloaded, {acts.get('reuse', 0)} already here, {len(unit.failed)} failed, {acts.get('locked', 0)} locked, {acts.get('dead', 0)} gone from Canvas, "
         f"{acts.get('image', 0)} images and {acts.get('media', 0)} video, audio or large files left as Canvas links"]
    L.append("grades: easel does not read grading periods; if the unit weights them, Canvas's total can differ from the estimate")
    if res.get("written") and len(res["written"]) <= 12:
        L.append("notes updated: " + ", ".join(res["written"]))
    tr = res.get("transcripts") or {}
    if P.tplan:
        L.append(f"transcripts: {len(tr.get('new', []))} new, {len(tr.get('written', []))} updated, {tr.get('unchanged', 0)} already here, "
                 f"{len(tr.get('missing', []))} videos without a transcript on Canvas")
        L += ["  no transcript on Canvas: " + x for x in tr.get("missing", [])[:10]]
        if tr.get("edited"):
            L.append("transcripts kept as you edited them: " + ", ".join(tr["edited"]))
    tx = res.get("texts") or {}
    if P.xplan:
        n_ok = sum(1 for p in P.xplan.values() if not p.get("missing"))
        L.append(f"file text: {n_ok} decks and documents as text ({len(tx.get('new', []))} new, {len(tx.get('written', []))} updated, {tx.get('unchanged', 0)} already here), "
                 f"{len(tx.get('missing', []))} unreadable")
        L += [f"  unreadable: {p['title']} ({p.get('error')})" for p in P.xplan.values() if p.get("missing")][:10]
        if tx.get("edited"):
            L.append("file text kept as you edited it: " + ", ".join(tx["edited"]))
    if res.get("backup"):
        L.append(f"v3 notes backed up to {Path(res['backup']).relative_to(T).as_posix()}")
    for fid, p in P.fplan.items():
        if not p.get("path"):
            continue
        rel = Path(p["path"]).relative_to(T).as_posix()
        if p.get("replace") and fid in unit.received:
            L.append(f"  file changed on Canvas, replaced: {rel}")
        elif p.get("beside") and fid in unit.received:
            L.append(f"  file changed on Canvas; your edited copy is kept and the new version is beside it: {rel}")
        elif p.get("fallback") and fid not in unit.received:
            L.append(f"  file changed on Canvas but the new version did not download; the old copy stays linked: {Path(p['fallback']).relative_to(T).as_posix()}")
    if unit.failed:
        L.append("  failed downloads: " + ", ".join(f"{(b.get('files') or {}).get(k, {}).get('display_name', k)} [{download_text(v)}]" for k, v in unit.failed.items()))
    locked = [(b.get("files") or {}).get(k, {}) for k, p in P.fplan.items() if p["action"] == "locked"]
    if locked:
        L.append("  locked on Canvas: " + ", ".join(f"{m.get('display_name')} [{lock_text(m)}]" for m in locked))
    if res.get("web_pages"):
        L.append("  removed copies of a Canvas web page that an earlier run saved in place of a file: " + ", ".join(res["web_pages"]))
    if changes:
        for k, label in (("announcements", "new announcements"), ("marks", "marks released"), ("modules", "new modules")):
            if changes.get(k):
                L.append(f"{label}: " + "; ".join(changes[k][:20]))
        if changes.get("added"):
            L.append("new items: " + "; ".join(f"{m[:30]}: {t}" for m, t in changes["added"][:20]))
        if changes.get("edited"):
            L.append("edited on Canvas: " + "; ".join(f"{m[:30]}: {t}" for m, t in changes["edited"][:20]))
    shut = [f"{(x.get('title') or x.get('name') or x.get('page_url') or '').strip()} ({x['kept_locked']})" for x in lockable(b) if x.get("kept_locked")]
    if shut:
        L.append("locked on Canvas, text kept from an earlier run: " + ", ".join(dict.fromkeys(shut)))
    if unit.incomplete:
        L.append("INCOMPLETE: " + "; ".join(unit.incomplete))
    if res.get("frozen"):
        L.append("notes left as they were because Canvas did not answer: " + ", ".join(res["frozen"]))
    L.append("coverage: " + getattr(unit, "coverage_line", "").split(": ", 1)[-1] + " | every item in .easel/coverage.md")
    L.append("status: " + week_status(P).replace("**", ""))
    rub = [a for a in b.get("assignments") or [] if a.get("rubric")]
    graded = [a for a in b.get("assignments") or [] if (a.get("submission") or {}).get("score") is not None]
    L.append(f"assessment: {len(b.get('assignments') or [])} assessments, {len(rub)} with a rubric, {len(graded)} marked, grade scale: "
             f"{(P.scheme or {}).get('title', 'none')}")
    fbs = unit.result.get("feedback_saved") or []
    if unit.viewer_keys:
        L.append(f"annotated feedback: {len(unit.viewer_keys)} files checked in the document viewer, {len(fbs)} saved"
                 + (f", problems: {'; '.join(unit.result.get('feedback_problems', [])[:5])}" if unit.result.get("feedback_problems") else ""))
    bad_api = {k: v for k, v in (unit.raw_status or b.get("api_status") or {}).items() if v not in (200, None)}
    refused = {k: v for k, v in bad_api.items() if not temporary(v)}
    failed = {k: v for k, v in bad_api.items() if temporary(v)}
    if refused:
        L.append("  Canvas refused or does not have: " + ", ".join(f"{k} {status_text(v)}" for k, v in refused.items()))
    if failed:
        L.append("  Canvas did not answer (see INCOMPLETE above for what was kept): " + ", ".join(f"{k} {status_text(v)}" for k, v in failed.items()))
    cov = b.get("coverage") or {}
    if cov.get("words"):
        L.append(f"text coverage: {100 * (1 - cov['missing'] / cov['words']):.3f}% of {cov['words']:,} words the browser shows are in the notes"
                 + (f" ({cov['missing']} missing)" if cov["missing"] else ""))
        for pg in cov.get("pages", [])[:8]:
            L.append(f"  missing {pg['n']} on {pg['url']}: {' '.join(pg['missing'])}")
    L.append(f"checks: links {ok} ok / {bad} broken | placeholders left {len(leftovers)} | files not linked from a note {len(orphans)} | "
             f"your files changed {len(changed_user)} of {len(before)}")
    L += ["  BROKEN " + x for x in broken[:20]]
    L += ["  not linked " + x for x in orphans[:20]] + ([f"  ... {len(orphans) - 20} more"] if len(orphans) > 20 else [])
    L += ["  YOUR FILE CHANGED " + x for x in changed_user[:20]]
    # Q35: edits appear in this report only. The chat summary says nothing about them (owner, 2026-11-05).
    if res.get("freed"):
        L.append("notes that update again (only their links had changed, as after a folder move in Obsidian): " + ", ".join(res["freed"]))
    whole = res.get("whole") or {}
    if res.get("edited"):
        kept = [x for x in res["edited"] if x in whole]
        by_section = [x for x in res["edited"] if x not in whole]
        if kept:
            L.append("kept whole as you edited them, because easel has no record of their sections "
                     "(--reset-edited replaces them with the Canvas version): " + ", ".join(kept))
            for x in kept:
                heads = whole[x]
                if heads:
                    L.append(f"  {x} differs from Canvas in: " + "; ".join(heads[:10]) + (f"; and {len(heads) - 10} more" if len(heads) > 10 else ""))
        if by_section:
            L.append("Canvas text written around the sections you edited: " + ", ".join(by_section))
    if res.get("clash"):
        L.append("sections you edited that also changed on Canvas (your text is kept; the new Canvas text is not in the note):")
        L += [f"  {x}: " + "; ".join(heads) for x, heads in res["clash"].items()]
    if res.get("renames"):
        L.append("notes renamed: " + "; ".join(res["renames"]))
    if res.get("rename_failed"):
        L.append("notes not renamed: " + "; ".join(res["rename_failed"]))
    if res.get("reset"):
        L.append(f"edited notes replaced with the Canvas version (your copies are in .easel/backups/edited-{TODAY}): " + ", ".join(res["reset"]))
    if res.get("removed"):
        L.append(f"old easel notes removed, backed up in {Path(res['removed_backup']).relative_to(T).as_posix()}: " + ", ".join(res["removed"]))
    if res.get("kept_removed"):
        L.append("notes left in place because they hold your text, properties or edits (their module is gone from Canvas): " + ", ".join(res["kept_removed"]))
    if res.get("own_index"):
        L.append("INDEX.md is your own file; easel's index is easel INDEX.md")
    if res.get("personal_changed"):
        L += ["  PERSONAL TEXT CHANGED " + x for x in res["personal_changed"]]
    if P.user_notes:
        L.append("your own notes inside easel folders (left alone): " + ", ".join(p.name for p in P.user_notes))
    chk = b.get("check")
    if isinstance(chk, dict):
        reused = ", ".join(f"{v} {REUSED_NAMES[k][v != 1]}" for k, v in (chk.get("reused") or {}).items() if k in REUSED_NAMES)
        L.append(f"check: {check_text(b)}" + (f" ({FULL_REASONS.get(chk.get('reason'), chk.get('reason'))})" if chk.get("reason") else "")
                 + (f"; from the last run, unchanged on Canvas: {reused}" if reused else ""))
    L.append(f"time: fetch {b.get('fetch_ms', 0) / 1000:.1f}s, files {unit.timing.get('files_s', 0)}s, build {unit.timing.get('build_s', 0)}s")
    return "\n".join(L)


# ---------------------------------------------------------------- feedback from the document viewer
def apply_feedback(units, data):
    """Save marked-up PDFs and annotation text from the viewer step, then rewrite the affected assessment notes."""
    by_key = {}
    for u in units.values():
        for k in u.viewer_keys:
            by_key[k] = u
    touched = set()
    for r in data.get("results") or []:
        u = by_key.get(r.get("key"))
        if not u or not u.plan:
            continue
        P, T = u.plan, u.target
        sub_id, fid = r["key"].split("-", 1)
        a = next((x for x in u.bundle.get("assignments") or [] if str((x.get("submission") or {}).get("id")) == sub_id), None)
        if not a:
            continue
        cand = next((c for c in u.bundle.get("feedback_candidates") or [] if c["key"] == r["key"]), {})
        entry = dict(P.feedback.get(r["key"]) or {})
        worked = r.get("status") in ("ok", "no annotations")
        entry.update({"attempted_at": NOW.isoformat(), "status": r.get("status")})
        if worked:
            # A check that worked replaces the record. A failed one keeps the annotations and PDF from the last good check.
            entry.update({"checked_at": NOW.isoformat(), "graded_at": cand.get("graded_at"), "posted_at": cand.get("posted_at"),
                          "annotations": r.get("annotations") or []})
        if r.get("pdf"):
            import base64
            meta = (u.bundle.get("files") or {}).get(fid) or {}
            note = P.asg_note.get(a["id"])
            folder = T / "Files" / (Path(note["path"]).stem if note else clean_name(a["name"])) / "Feedback"
            stem = os.path.splitext(clean_file_name(meta.get("display_name") or f"file {fid}"))[0]
            dest = P.fit(folder, stem, " (annotated).pdf")
            blob = base64.b64decode(r["pdf"])
            prev = entry.get("pdf")
            if dest.exists() and (not prev or (T / prev) != dest or (entry.get("pdf_sha") and file_sha(dest) != entry.get("pdf_sha"))):
                dest = P.fit(folder, stem, f" (annotated {TODAY}).pdf")
            folder.mkdir(parents=True, exist_ok=True)
            entry["pdf"] = dest.relative_to(T).as_posix()
            entry["pdf_sha"] = hashlib.sha256(blob).hexdigest()[:16]
            note_down(u, feedback={"key": r["key"], "entry": entry})
            tmp = dest.with_name(dest.name + ".easel-tmp")      # whole or not at all: half a PDF looked like the student's own file
            with open(lp(tmp), "wb") as f:
                f.write(blob)
            replace_file(tmp, dest)
            u.result.setdefault("feedback_saved", []).append(short_title(a["name"]))
        elif not worked:
            u.result.setdefault("feedback_problems", []).append(f"{a['name']}: {r.get('status')}")
            u.incomplete.append(f"annotated feedback for {short_title(a['name'])} ({r.get('status')}): "
                                + ("the last good copy is kept" if entry.get("annotations") or entry.get("pdf") else "will be tried again"))
        P.feedback[r["key"]] = entry
        touched.add((u.code, a["id"]))
    for u in units.values():
        ids = {aid for code, aid in touched if code == u.code}
        if not ids or not u.plan:
            continue
        u.feedback_asg = ids
        for n in u.plan.notes:
            if n.get("asg_id") in ids:
                a = u.plan.asg[n["asg_id"]]
                n["secs"] = u.plan.assessment_parts(a)
        finalize(u, phase="feedback")


def download_dirs():
    """Folders where a browser may save the viewer step's file."""
    home = Path.home()
    out, ask = [], False
    roots = []
    if sys.platform == "darwin":
        sup = home / "Library" / "Application Support"
        roots = [sup / "Google" / "Chrome", sup / "Microsoft Edge", sup / "BraveSoftware" / "Brave-Browser", sup / "Arc" / "User Data",
                 sup / "Vivaldi", sup / "com.operasoftware.Opera", sup / "Chromium"]
    elif os.name == "nt":
        la, ra = Path(os.environ.get("LOCALAPPDATA", home)), Path(os.environ.get("APPDATA", home))
        roots = [la / "Google" / "Chrome" / "User Data", la / "Microsoft" / "Edge" / "User Data", la / "BraveSoftware" / "Brave-Browser" / "User Data",
                 la / "Vivaldi" / "User Data", ra / "Opera Software" / "Opera Stable", la / "Chromium" / "User Data"]
    else:
        cfg = home / ".config"
        roots = [cfg / "google-chrome", cfg / "chromium", cfg / "microsoft-edge", cfg / "BraveSoftware" / "Brave-Browser", cfg / "vivaldi", cfg / "opera"]
    for r in roots:
        prefs = list(r.glob("*/Preferences")) + ([r / "Preferences"] if (r / "Preferences").exists() else [])
        for p in prefs:
            try:
                d = json.loads(p.read_text(encoding="utf-8", errors="replace")).get("download") or {}
                if d.get("default_directory"):
                    out.append(Path(d["default_directory"]))
                ask = ask or bool(d.get("prompt_for_download"))
            except Exception:
                pass
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                v = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
                out.append(Path(os.path.expandvars(v)))
        except Exception:
            pass
    elif sys.platform != "darwin":
        try:
            r = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=5)
            if r.stdout.strip():
                out.append(Path(r.stdout.strip()))
        except Exception:
            pass
    out.append(home / "Downloads")
    seen, dirs = set(), []
    for d in out:
        k = str(d).lower()
        if k not in seen and d.is_dir():
            seen.add(k)
            dirs.append(d)
    return dirs, ask


# ---------------------------------------------------------------- plan one unit when its data arrives
def origin_mismatch(unit: Unit):
    """The folder's Canvas site, when it is not the site this run reads. A course id means nothing across sites."""
    old = unit.old.get("canvas")
    if old and host_of(old) != host_of(ORIGIN):
        return host_of(old)
    return None


def check_identity(unit: Unit, bundle):
    site = origin_mismatch(unit)
    if site:
        raise RuntimeError(f"the unit folder belongs to Canvas at {site}, but this run reads {host_of(ORIGIN)}")
    if bundle.get("origin") and host_of(bundle["origin"]) != host_of(ORIGIN):
        raise RuntimeError(f"the Canvas data came from {host_of(bundle['origin'])}, but this run reads {host_of(ORIGIN)}")
    if unit.old.get("course_id") and int(unit.old["course_id"]) != int(bundle["course"]["id"]):
        raise RuntimeError(f"the unit folder belongs to Canvas course {unit.old['course_id']}, but Canvas returned course {bundle['course']['id']}")


def bundle_path(code):
    """The last Canvas data for a unit, kept per Canvas site."""
    # A host with a port, such as 127.0.0.1:8080, has a colon, which Windows refuses in a folder name (5.1.0).
    return STATE / "bundles" / host_of(ORIGIN).replace(":", "_") / f"{code.upper()}.json"


def last_bundle(code):
    """The last Canvas data for this unit on this site, or None."""
    p = bundle_path(code)
    if not p.exists():
        old = STATE / "bundles" / f"{code.upper()}.json"      # before 4.5.0, one file per unit for every site
        if not old.exists():
            return None
        p = old
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if b.get("origin") and host_of(b["origin"]) != host_of(ORIGIN):
        return None
    return b


# ---------------------------------------------------------------- failed reads
def temporary(status):
    """A read that may work next time: the network, the session, throttling, a server error, a cut-off list
    or an unreadable reply. Canvas's own refusals (403, 404) are answers, and so is 200."""
    if status in (None, 200):
        return False
    if isinstance(status, str):
        return status in ("incomplete", "malformed")
    return status in (0, 401, 408, 429) or 500 <= status < 600


def status_text(status):
    return {0: "the network failed", 401: "not signed in", "incomplete": "the list was cut off",
            "malformed": "an unreadable reply"}.get(status, f"HTTP {status}")


def item_key(it):
    return it.get("page_url") or f"{it['type']}:{it.get('content_id')}"


# ---------------------------------------------------------------- repeat runs read only what changed (Q23)
# The browser records a last-changed time for each page, quiz and discussion reply list in `stamps`:
# {key: {"s": time, "b": [Canvas addresses of the texts it made]}}. The next run sends the times back.
# A text whose time has not moved is marked `reused`, and reuse_last() fills it in from the last data.
REUSE_FIELDS = {"Page": ("title", "updated_at", "body_md", "locked", "lock_explanation"),
                "Quiz": ("updated_at", "quiz", "body_md", "locked", "lock_explanation", "attempts")}
FULL_REASONS = {"asked": "you asked for one", "first": "no change times from an earlier run",
                "daily": "the last full read is more than a day old", "no change times": "Canvas gave no change times",
                "another course": "Canvas returned another course"}
REUSED_NAMES = {"page": ("page", "pages"), "quiz": ("quiz", "quizzes"), "replies": ("reply list", "reply lists"),
                "transcript": ("subtitle track", "subtitle tracks"), "tool": ("tool name", "tool names"),
                "missing": ("text not found in the last data", "texts not found in the last data")}


def complete(x):
    return bool(x) and x.get("status") in (None, 200) and not x.get("kept_from") and not x.get("locked")


def reusable_keys(last):
    """Texts in the last data that are whole: read in full, not locked, not kept from an earlier run. A reply list
    that Canvas refused (403, 404) counts as whole: the refusal is Canvas's answer, as in keep_previous()."""
    keys = set()
    replies_ok = lambda r: bool(r) and r.get("status") is not None and not temporary(r.get("status")) and not r.get("kept_from") and not r.get("kept_locked")
    for m in last.get("modules") or []:
        if m.get("frozen") or m.get("kept_from") or temporary(m.get("items_status")):
            continue
        for it in m.get("items") or []:
            if it.get("type") == "Discussion" and it.get("status") in (None, 200) and not it.get("kept_from") and replies_ok(it.get("replies")):
                keys.add(f"disc:{it.get('content_id')}")     # a topic closed to new replies still shows them
            if not complete(it):
                continue
            if it.get("type") == "Page" and it.get("page_url") and "body_md" in it:
                keys.add("page:" + it["page_url"])
            elif it.get("type") == "Quiz" and "body_md" in it:
                a = it.get("attempts") or {}
                if a.get("status") == 200 and not a.get("kept_from") and all(x.get("questions_status") == 200 for x in a.get("attempts") or []):
                    keys.add(f"quiz:{it.get('content_id')}")
    for pg in last.get("extra_pages") or []:
        if complete(pg) and "body_md" in pg:
            keys.add("page:" + pg["page_url"])
    for d in last.get("extra_discussions") or []:
        if replies_ok(d.get("replies")):
            keys.add(f"disc:{d['id']}")
    return keys


def reuse_cfg(last):
    """What the browser needs to skip a text: its last time, and the files, videos and tool links in it."""
    stamps, refs = last.get("stamps") or {}, last.get("refs") or {}
    prev = {}
    for key in sorted(reusable_keys(last)):
        st = stamps.get(key)
        if not isinstance(st, dict) or not st.get("s"):
            continue
        rs = [r for b in st.get("b") or [] for r in refs.get(b) or []]
        prev[key] = {"s": st["s"],
                     "f": sorted({str(r["id"]) for r in rs if r.get("kind") == "file"}),
                     "m": [[r["id"], r.get("title") or "Video"] for r in rs if r.get("kind") == "media"],
                     "t": sorted({r["id"] for r in rs if r.get("kind") == "lti" and "lookup_uuid=" in str(r.get("id"))})}
    return {"prev": prev, "last_course": (last.get("course") or {}).get("id"),
            "media_done": sorted(k for k, m in (last.get("media") or {}).items() if m.get("status") == 200 and not m.get("kept_from")),
            "tools_done": sorted(u for u, t in (last.get("tools") or {}).items() if t.get("status") == 200 and t.get("host"))}


def reuse_last(unit, bundle):
    """Fill in the texts, transcripts and tool names that the browser did not read again, from the last data.
    Sets the time of the last full read. A bundle without a `check` (from before Q23) is left as it is."""
    chk = bundle.get("check")
    if not isinstance(chk, dict):
        return bundle
    old = unit.last_data() or {}
    o_items = {}
    for m in old.get("modules") or []:
        for it in m.get("items") or []:
            o_items.setdefault(item_key(it), it)
    o_pages = {pg.get("page_url"): pg for pg in old.get("extra_pages") or []}
    o_disc = {d.get("id"): d for d in old.get("extra_discussions") or []}
    o_stamps = old.get("stamps") or {}
    bases, n = set(), {"page": 0, "quiz": 0, "replies": 0, "transcript": 0, "tool": 0, "missing": 0}

    def took(key, kind):
        bases.update((o_stamps.get(key) or {}).get("b") or [])
        n[kind] += 1

    def replies_of(holder, o, key):
        r = holder.get("replies")
        if isinstance(r, dict) and r.get("reused"):
            if o and (o.get("replies") or {}).get("status") is not None and not temporary(o["replies"]["status"]):
                holder["replies"] = o["replies"]
                took(key, "replies")
            else:
                holder["replies"] = {"status": 0, "entries": []}
                n["missing"] += 1

    for m in bundle.get("modules") or []:
        for it in m.get("items") or []:
            o = o_items.get(item_key(it))
            if it.pop("reused", None):
                key = "page:" + it["page_url"] if it.get("type") == "Page" else f"quiz:{it.get('content_id')}"
                if o is None:
                    it["status"] = 0
                    n["missing"] += 1
                    continue
                for f in REUSE_FIELDS.get(it.get("type"), ()):
                    if f in o:
                        it[f] = o[f]
                took(key, it["type"].lower())
            if it.get("type") == "Discussion":
                replies_of(it, o, f"disc:{it.get('content_id')}")
    pages = []
    for pg in bundle.get("extra_pages") or []:
        if pg.get("reused"):
            o = o_pages.get(pg.get("page_url"))
            if o is None:
                pg = {"page_url": pg.get("page_url"), "title": pg.get("page_url"), "status": 0, "locked": True}
                n["missing"] += 1
            else:
                pg = dict(o)
                took("page:" + pg["page_url"], "page")
        pages.append(pg)
    if "extra_pages" in bundle:
        bundle["extra_pages"] = pages
    for d in bundle.get("extra_discussions") or []:
        replies_of(d, o_disc.get(d.get("id")), f"disc:{d.get('id')}")
    # The texts' links, videos, tools and word counts, from the same last data
    o_refs, refs = old.get("refs") or {}, bundle.setdefault("refs", {})
    cov, o_cov = bundle.get("coverage") or {}, old.get("coverage") or {}
    by, o_by = cov.get("by"), o_cov.get("by") or {}
    for b in bases:
        if b in o_refs:
            refs[b] = o_refs[b]
        if isinstance(by, dict) and b in o_by:
            by[b] = o_by[b]
    if isinstance(by, dict) and bases:
        cov["pages"] = [x for x in cov.get("pages") or [] if x.get("url") not in bases] + [x for x in o_cov.get("pages") or [] if x.get("url") in bases]
        cov["words"], cov["missing"] = sum(v[0] for v in by.values()), sum(v[1] for v in by.values())
    o_media, o_tools = old.get("media") or {}, old.get("tools") or {}
    for k, m in list((bundle.get("media") or {}).items()):
        if m.get("reused"):
            kind, _, mid = k.partition(":")
            o = o_media.get(k)
            bundle["media"][k] = dict(o, title=m.get("title") or o.get("title")) if o else \
                {"kind": "attachment" if kind == "att" else "object", "id": mid, "title": m.get("title"), "status": 0, "tracks": []}
            n["transcript" if o else "missing"] += 1
    for u, t in list((bundle.get("tools") or {}).items()):
        if t.get("reused"):
            bundle["tools"][u] = dict(o_tools[u]) if u in o_tools else {"status": 0, "host": None}
            n["tool" if u in o_tools else "missing"] += 1
    if chk.get("mode") == "full":
        chk["full_read_at"] = chk.get("full_read_at") or bundle.get("scraped_at")
    else:
        chk["full_read_at"] = (old.get("check") or {}).get("full_read_at")
    if any(n.values()) or "reused" not in chk:
        chk["reused"] = {k: v for k, v in n.items() if v}
    return bundle


def check_text(bundle):
    """The summary's words for how this run checked Canvas."""
    chk = (bundle or {}).get("check")
    if not isinstance(chk, dict):
        return ""
    if chk.get("mode") == "changed":
        return f"checked by last-changed times, last full read {fmt_dt(chk.get('full_read_at'))}"
    return "full read"


# Week and module notes carry assessment cards with the mark, so they wait too when marks are unknown.
SECTION_NOTES = {"assignments": ("assessment", "grades", "index", "week", "module"), "submissions": ("assessment", "grades", "index", "week", "module"),
                 "assignment_groups": ("grades", "index", "assessment"), "grading_scheme": ("grades",), "announcements": ("announcements",),
                 "inbox": ("inbox",), "staff": ("course_info",), "course": ("course_info",), "events": ("course_info",),
                 "groups": ("course_info",), "pages": ("other_pages",), "front_page": ("other_pages",), "discussions": ("other_discussions",),
                 "files": ("course_files",), "modules": ("week", "module")}
SECTION_NAMES = {"modules": "the module list", "assignments": "the assessment list", "submissions": "your submissions and marks",
                 "assignment_groups": "the assessment groups", "grading_scheme": "the grade scale", "announcements": "the announcements",
                 "inbox": "the Inbox", "staff": "the teaching staff", "course": "the course details", "events": "the calendar",
                 "groups": "your groups", "pages": "the page list", "front_page": "the course home page", "discussions": "the discussion list",
                 "files": "the file list"}
# The pages that no module links to come from two reads: the page list and the course home page. QUT refuses the
# list, so the home page read alone gives that note there (Q27 t11: the home page read failed, and the note was removed).
PAGE_READS = ("pages", "front_page")


def keep_previous(unit, bundle):
    """Q12: a read that failed today keeps what the last good read gave. Sets unit.incomplete (lines for the
    summary) and unit.frozen (note kinds and keys to leave as they are, because no earlier data exists)."""
    old = unit.last_data()
    when = (fmt_date((old or {}).get("scraped_at")) or "the last run") if old else None
    old_when = (old or {}).get("kept_from") or {}     # a section the last run had kept from an earlier run
    status = bundle.get("api_status") or {}
    old_status = (old or {}).get("api_status") or {}
    lines, frozen = [], set()
    failed = [k for k, v in status.items() if temporary(v)]

    def good(sec):
        if sec in PAGE_READS:
            # A refused list (QUT's 404) is a complete answer too. The home page may have given the pages.
            return old is not None and not any(temporary(old_status.get(k)) for k in PAGE_READS)
        return old is not None and old_status.get(sec) in (None, 200)

    kept_sections = []
    for sec in failed:
        name = SECTION_NAMES.get(sec, sec)
        if good(sec):
            if sec == "modules":
                bundle["modules"] = old.get("modules") or []
                bundle["stamps"] = {**(old.get("stamps") or {}), **(bundle.get("stamps") or {})}
            elif sec == "assignments":
                bundle["assignments"] = old.get("assignments") or []
                bundle["feedback_candidates"] = old.get("feedback_candidates") or []
            elif sec == "submissions":
                by_id = {a["id"]: a for a in old.get("assignments") or []}
                for a in bundle.get("assignments") or []:
                    if a["id"] in by_id:
                        a["submission"] = by_id[a["id"]].get("submission")
                bundle["feedback_candidates"] = old.get("feedback_candidates") or []
            elif sec == "grading_scheme":
                bundle.setdefault("course", {})["grading_scheme"] = (old.get("course") or {}).get("grading_scheme")
            elif sec == "course":
                keep = dict(old.get("course") or {})
                keep.update({k: v for k, v in (bundle.get("course") or {}).items() if k in ("id", "name", "course_code")})
                bundle["course"] = keep
                bundle["syllabus_md"] = old.get("syllabus_md") or ""
                bundle["group_weights"] = old.get("group_weights", bundle.get("group_weights"))
            elif sec == "inbox":
                bundle["inbox"], bundle["inbox_skipped"] = old.get("inbox") or [], old.get("inbox_skipped") or []
            elif sec in PAGE_READS:
                bundle["extra_pages"] = merged_pages(bundle.get("extra_pages"), old.get("extra_pages"))
            elif sec == "discussions":
                bundle["extra_discussions"] = old.get("extra_discussions") or []
            elif sec == "files":
                bundle["extra_files"] = old.get("extra_files") or []
            else:
                bundle[sec] = old.get(sec)
            if sec in PAGE_READS and old_status.get(sec) not in (None, 200):
                status[sec] = old_status[sec]       # Canvas refused this read last time: keep the refusal, there is no list to keep
                continue
            kept_sections.append(f"{name} ({status_text(status[sec])}): kept from {old_when.get(sec) or when}")
            status[sec] = 200
            bundle.setdefault("kept_from", {})[sec] = old_when.get(sec) or when
        else:
            frozen.update(SECTION_NOTES.get(sec, ()))
            lines.append(f"{name} ({status_text(status[sec])}): nothing earlier to keep, so the notes it feeds were left as they were")
    lines = kept_sections + lines
    # single items inside modules: pages, quizzes, discussions, assignments, replies, attempts
    old_items = {}
    for m in (old or {}).get("modules") or []:
        for it in m.get("items") or []:
            old_items[item_key(it)] = it
    old_mods = {m["id"]: m for m in (old or {}).get("modules") or []}
    n_kept = n_frozen = 0
    for m in bundle.get("modules") or []:
        if temporary(m.get("items_status")):
            om = old_mods.get(m["id"])
            if om and not temporary(om.get("items_status")):
                m["items"], m["items_status"] = om.get("items") or [], 200
                m["kept_from"] = om.get("kept_from") or when
                n_kept += 1
            else:
                m["frozen"] = True
                n_frozen += 1
            continue
        for i, it in enumerate(m.get("items") or []):
            if temporary(it.get("status")):
                o = old_items.get(item_key(it))
                if o and not temporary(o.get("status")):
                    m["items"][i] = dict(o, id=it.get("id"), html_url=it.get("html_url") or o.get("html_url"), kept_from=o.get("kept_from") or when)
                    n_kept += 1
                else:
                    m["frozen"] = True
                    n_frozen += 1
                continue
            o = old_items.get(item_key(it)) or {}
            for part in ("replies", "attempts"):
                if temporary((it.get(part) or {}).get("status")) and o.get(part) and not temporary(o[part].get("status")):
                    it[part] = dict(o[part], kept_from=o[part].get("kept_from") or when)
                    n_kept += 1
    old_pages = {p.get("page_url"): p for p in (old or {}).get("extra_pages") or []}
    for i, pg in enumerate(bundle.get("extra_pages") or []):
        o = old_pages.get(pg.get("page_url"))
        if temporary(pg.get("status")) and o and not temporary(o.get("status")):
            bundle["extra_pages"][i] = dict(o, kept_from=o.get("kept_from") or when)
            n_kept += 1
    for key, m in list((bundle.get("media") or {}).items()):
        o = ((old or {}).get("media") or {}).get(key)
        if temporary(m.get("status")) and o and not temporary(o.get("status")):
            bundle["media"][key] = dict(o, kept_from=o.get("kept_from") or when)
            n_kept += 1
    for fid, meta in list((bundle.get("files") or {}).items()):
        o = ((old or {}).get("files") or {}).get(fid)
        if temporary(meta.get("status")) and o and not temporary(o.get("status")):
            bundle["files"][fid] = dict(o)
            n_kept += 1
    for u, t in list((bundle.get("tools") or {}).items()):
        o = ((old or {}).get("tools") or {}).get(u)
        if temporary(t.get("status")) and o and o.get("host"):
            bundle["tools"][u] = dict(o)
    # A folder that another computer updated later holds newer text than this computer's last data (Q46).
    ours, theirs = parse_dt((old or {}).get("scraped_at")), parse_dt(unit.old.get("scraped_at"))
    if ours and theirs and theirs > ours:
        keep_from_notes(unit, bundle)
    n_locked = keep_locked(bundle, old, when) if old else 0
    keep_from_notes(unit, bundle)
    if old and (kept_sections or n_kept or n_locked):
        carry_last(bundle, old)
    if n_kept:
        lines.append(f"{n_kept} item{'s' if n_kept != 1 else ''} did not load today: kept from {when}")
    if n_frozen:
        lines.append(f"{n_frozen} module{'s' if n_frozen != 1 else ''} did not load today and nothing earlier exists: their notes were left as they were")
    unit.incomplete, unit.frozen = lines, frozen
    return bundle


# ---------------------------------------------------------------- text that Canvas locked later (Q45)
def is_locked(x):
    """Canvas holds the item back: it says locked, or it refuses the read. A failed read is no lock."""
    return bool(x.get("locked") and not temporary(x.get("status"))) or x.get("status") in (403, 404)


def own_text(x):
    """The item's own text. For a locked discussion Canvas sends the reason for the lock in place of the text
    (canvas-lms, lib/api/v1/discussion_topics.rb, read 2026-12-22). That reason is no text of the item."""
    text = (x.get("body_md") or "").strip()
    if not text or not x.get("lock_explanation"):
        return text
    letters = lambda t: re.sub(r"[\W_]+", "", t).lower()
    why = html.unescape(re.sub(r"<[^>]+>", " ", str(x["lock_explanation"])))
    return "" if letters(re.sub(r"\]\([^)]*\)", "]", text)) == letters(why) else text


def lockable(b):
    """Every page, quiz, discussion and assessment in the data."""
    return ([it for m in b.get("modules") or [] for it in m.get("items") or [] if it.get("type") in ("Page", "Quiz", "Discussion")]
            + (b.get("extra_pages") or []) + (b.get("extra_discussions") or []) + (b.get("assignments") or []))


def keep_locked(bundle, old, when):
    """Q45: a text that easel read before Canvas locked it stays. Canvas then sends the item with no text, so the
    text, a discussion's replies and files, and a quiz's settings and attempts come from the last data. The item
    gets `kept_locked`, the date of that text. The saved data carries both forward through later runs.
    Returns the number of items kept today or earlier."""
    cid, old_when = bundle["course"]["id"], old.get("kept_from") or {}
    before = {}

    def remember(key, x, since):
        if x.get("body_md") or x.get("note_md") or key not in before:
            before[key] = (x, x.get("kept_locked") or x.get("kept_from") or since or when)

    for m in old.get("modules") or []:
        for it in m.get("items") or []:
            remember(item_key(it), it, m.get("kept_from") or old_when.get("modules"))
    for pg in old.get("extra_pages") or []:
        remember(pg.get("page_url"), pg, old_when.get("pages") or old_when.get("front_page"))
    for d in old.get("extra_discussions") or []:
        remember(f"Discussion:{d.get('id')}", d, old_when.get("discussions"))
    refs, o_refs = bundle.setdefault("refs", {}), old.get("refs") or {}
    n = 0

    def kept(x, date, *addresses):
        """Mark the item, and give its text the links, files and videos of the last data: (address today, address then)."""
        x["kept_locked"] = date
        for now, then in addresses:
            have = {(r.get("kind"), r.get("id")) for r in refs.get(now) or []}
            more = [r for r in o_refs.get(then) or [] if (r.get("kind"), r.get("id")) not in have]
            if more:
                refs[now] = (refs.get(now) or []) + more

    def keep_item(it, kind, key, address=None):
        nonlocal n
        if it.get("kept_locked"):          # kept with a whole section, or the saved data itself (refresh)
            n += 1
            return
        if not is_locked(it) or key not in before:
            return
        o, date = before[key]
        took = False
        if not own_text(it) and own_text(o):
            it["body_md"], took = o["body_md"], True
        for f in ("note_md", "attempts_note", "replies_note"):         # kept from the note itself (Q46)
            if o.get(f) and not own_text(it):
                it[f], took = o[f], True
        if kind == "Quiz":
            if not it.get("quiz") and o.get("quiz"):
                it["quiz"] = o["quiz"]
            now, then = it.get("attempts") or {}, o.get("attempts") or {}
            if then.get("attempts") and now.get("status") != 200:
                it["attempts"], took = dict(then), True
            else:
                was = {a.get("id"): a for a in then.get("attempts") or []}
                for a in now.get("attempts") or []:
                    past = was.get(a.get("id")) or {}
                    if past.get("questions") and not a.get("questions") and past.get("attempt") == a.get("attempt"):
                        a["questions"], a["questions_status"], took = past["questions"], past.get("questions_status"), True
        elif kind == "Discussion":
            if (o.get("replies") or {}).get("entries") and (it.get("replies") or {}).get("status") != 200:
                it["replies"], took = dict(o["replies"], kept_locked=date), True
            if took:
                for f in ("posted_at", "author", "assignment_id", "attachments"):
                    if not it.get(f) and o.get(f):
                        it[f] = o[f]
        if took:
            kept(it, date, (address or it.get("html_url"), address or o.get("html_url")))
            n += 1

    for m in bundle.get("modules") or []:
        for it in m.get("items") or []:
            t = it.get("type")
            if t in ("Page", "Quiz", "Discussion"):
                keep_item(it, t, item_key(it), f"{ORIGIN}/courses/{cid}/pages/{it.get('page_url')}" if t == "Page" else None)
    for pg in bundle.get("extra_pages") or []:
        keep_item(pg, "Page", pg.get("page_url"), f"{ORIGIN}/courses/{cid}/pages/{pg.get('page_url')}")
    for d in bundle.get("extra_discussions") or []:
        keep_item(d, "Discussion", f"Discussion:{d.get('id')}")
    o_asg = {a["id"]: a for a in old.get("assignments") or []}
    for a in bundle.get("assignments") or []:
        o = o_asg.get(a["id"]) or {}
        if a.get("kept_locked"):
            n += 1
        elif a.get("locked") and not (a.get("description_md") or "").strip() and (o.get("description_md") or "").strip():
            a["description_md"] = o["description_md"]
            kept(a, o.get("kept_locked") or old_when.get("assignments") or when, (a.get("html_url"), o.get("html_url")))
            n += 1
        elif a.get("locked") and not (a.get("description_md") or "").strip() and o.get("note_md"):
            a["note_md"], a["kept_locked"] = o["note_md"], o.get("kept_locked") or when
            n += 1
    return n


# What easel writes between a heading and the item's text: the Canvas link with the facts, and the lock line.
# The last four forms are from 5.1.0 and older.
ITEM_FACTS = re.compile(r"\*(?:[^\n]*\[(?:View on )?Canvas\]\([^)\n]*/courses/[^)\n]*\)|Locked on Canvas: .*)\*|\*\*(?:Quiz|Posted):\*\* [^\n]*|"
                        r"\[Open the assessment note\]\([^\n]*\)|"
                        r"\*(?:No description on Canvas\.|New Quiz: Canvas does not let students read [^\n]*|Not available \(HTTP [^\n]*)\*", re.S)
KEPT_LINE = re.compile(r"\*Locked on Canvas: .*easel kept the text below from ([^\n]+?)\.\*", re.S)


def keep_from_notes(unit, bundle):
    """Q46: a locked item with no text in the last data keeps the text that its own note still shows. The folder can come
    from another computer, whose data this one never had. The text is easel's finished Markdown, so it goes back as it is:
    `note_md`, and for a quiz or a discussion also `attempts_note` and `replies_note`."""
    records, read = [n for n in unit.old.get("notes") or [] if isinstance(n.get("path"), str)], {}
    subs = {f"> **{it['title'].strip()}**" for m in bundle.get("modules") or [] for it in m.get("items") or [] if it.get("type") == "SubHeader" and it.get("title")}

    def sections(rec):
        """{heading: the texts under it, in order} of one recorded note, and the date of the note."""
        if rec["path"] not in read:
            by, day = {}, None
            f = unit.target / rec["path"]
            if f.is_file():
                fm, body = split_frontmatter(read_text(f))
                day = fmt_date(fm_value(fm, "updated"))
                for k, t in note_sections(easel_links(split_my_notes(body)[0], unit, rec["path"])):
                    if k:
                        by.setdefault(k.split("\x00")[0], []).append(t.split("\n", 1)[1].strip() if "\n" in t else "")
            read[rec["path"]] = (by, day or "an earlier run")
        return read[rec["path"]]

    def take(x, rec, head, nth=0, count=1):
        by, day = sections(rec) if rec else ({}, None)
        texts = by.get(head.rstrip()) or []
        if len(texts) != count:            # one of several items with this heading came or went: which text is whose is unknown
            return
        text, since = texts[nth], None
        while text:
            first = text.split("\n\n", 1)[0]
            if not ITEM_FACTS.fullmatch(first.strip()):
                break
            m = KEPT_LINE.fullmatch(first.strip())
            since = m.group(1) if m else since
            text = text[len(first):].strip()
        lines = text.split("\n")
        while lines and (not lines[-1].strip() or lines[-1] in subs):         # the next group's title, which easel writes itself
            lines.pop()
        text, got = re.sub(r"\*Replies not visible to you on Canvas \(HTTP \d+\)\.\*$", "", "\n".join(lines)).strip(), {}
        for f, part in (("attempts_note", r"(?m)^#{2,3} Your attempts\n+"), ("replies_note", r"(?m)^(?=### Replies \(\d+\)$)")):
            if (x.get("type") == "Quiz") == (f == "attempts_note") and not x.get("page_url"):
                bits = re.split(part, text, maxsplit=1)
                if len(bits) == 2:
                    text, got[f] = bits[0].strip(), bits[1].strip()
        attempts(x, got)
        if (x.get("replies") or {}).get("status") == 200:
            got.pop("replies_note", None)
        if text:
            got["note_md"] = text
        if got:
            x.update(got, kept_locked=since or day)

    def attempts(x, got):
        """Today's attempts win when Canvas still shows each question, or when there is a new attempt."""
        now = x.get("attempts") or {}
        today, kept = now.get("attempts") or [], got.get("attempts_note") or ""
        if not re.search(r"(?m)^1\. ", kept) or len(today) > len(re.findall(r"(?m)^\*\*Attempt \d+\*\*", kept)) or \
                (now.get("status") == 200 and today and all(a.get("questions") for a in today)):
            got.pop("attempts_note", None)

    def wants(x, text):
        return is_locked(x) and not x.get("kept_locked") and not text

    def group(items, rec):
        heads = [f"## {Planner.title_h2(x.get('title'))}".rstrip() for x in items]
        for i, x in enumerate(items):
            if x.get("type", "Page") in ("Page", "Quiz", "Discussion") and wants(x, own_text(x)):
                take(x, rec, heads[i], heads[:i].count(heads[i]), heads.count(heads[i]))

    by_key = {n.get("key"): n for n in records}
    mods = sorted(bundle.get("modules") or [], key=lambda m: m.get("position") or 0)
    for rec in records:
        if rec.get("module_ids"):
            group([it for m in mods if m["id"] in rec["module_ids"] for it in m.get("items") or [] if it.get("type") != "SubHeader"], rec)
    group(bundle.get("extra_pages") or [], by_key.get("other_pages"))
    group(bundle.get("extra_discussions") or [], by_key.get("other_discussions"))
    for a in bundle.get("assignments") or []:
        if wants(a, (a.get("description_md") or "").strip()):
            take(a, by_key.get(f"asg:{a['id']}"), "## Brief")
    # The questions of a quiz that is also an assessment stand in the assessment note.
    for m in mods:
        for it in m.get("items") or []:
            rec = by_key.get(f"asg:{(it.get('quiz') or {}).get('assignment_id')}")
            if it.get("type") == "Quiz" and is_locked(it) and rec and not it.get("attempts_note"):
                got = {"attempts_note": (sections(rec)[0].get("## Your attempts") or [""])[0]}
                attempts(it, got)
                it.update(got)


def merged_pages(today, last):
    """The pages that no module links to after a failed page read: today's pages, then each page from the last good
    read that today's reads did not give."""
    today = list(today or [])
    seen = {p.get("page_url") for p in today}
    return today + [p for p in last or [] if p.get("page_url") not in seen]


TRANSCRIPT_ANY = re.compile(r"TRANSCRIPT:(att|obj):([\w-]+)")


def carry_last(bundle, old):
    """Q24: a text kept from the last data keeps what it points at. The browser did not read the text today, so it
    read none of its files, videos and tool links either. Their details come from the same last data: the notes keep
    their local file links, transcripts and tool names, and the coverage list keeps their rows."""
    refs = bundle.setdefault("refs", {})
    read = set((bundle.get("coverage") or {}).get("by") or {}) | set(refs)     # the Canvas address of every text read today
    for addr, rs in (old.get("refs") or {}).items():
        if addr not in read:
            refs[addr] = rs
    texts = {k: v for k, v in bundle.items() if k not in ("files", "media", "tools", "stamps", "coverage")}
    flat = json.dumps(texts, ensure_ascii=False)
    fids = set(re.findall(r"\(FILE:(\d+)\)", flat))

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("attachments", "files", "extra_files") and isinstance(v, list):
                    fids.update(str(i) for i in v if isinstance(i, (str, int)))
                elif k == "file_id" and v:
                    fids.add(str(v))
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(texts)
    files, o_files = bundle.setdefault("files", {}), old.get("files") or {}
    for fid in fids:
        if fid in o_files and (fid not in files or temporary(files[fid].get("status"))):
            files[fid] = dict(o_files[fid])
    media, o_media = bundle.setdefault("media", {}), old.get("media") or {}
    for kind, mid in TRANSCRIPT_ANY.findall(flat):
        if f"{kind}:{mid}" not in media and f"{kind}:{mid}" in o_media:
            media[f"{kind}:{mid}"] = dict(o_media[f"{kind}:{mid}"])
    tools, o_tools = bundle.setdefault("tools", {}), old.get("tools") or {}
    for url, t in o_tools.items():
        if url not in tools and url in flat:
            tools[url] = dict(t)


def plan_unit(unit: Unit, bundle):
    unit.raw_status = dict(bundle.get("api_status") or {})
    if unit.target is not None:
        pick_up(unit)
    bundle = reuse_last(unit, bundle)
    bundle = keep_previous(unit, bundle)
    unit.bundle = bundle
    if unit.target is None:
        cname = clean_name(re.sub(r'^[A-Z]{2,5}\d{3,5}\S*\s*', '', bundle['course']['name']))
        if ROOM is not None:
            cname = short_name(cname, max(20, ROOM // 3))
        unit.target = notes_folder(unit.root) / f"{unit.code} {cname}"
        unit.target.mkdir(parents=True, exist_ok=True)
        unit.mode = "full"
    check_identity(unit, bundle)
    # What the next run starts from: this run's data with the reused texts and the kept sections filled in.
    unit.bundle_json = json.dumps(bundle, ensure_ascii=False)
    P = Planner(unit, bundle).build().assign_paths()
    P.plan_files()
    P.plan_transcripts()
    unit.plan = P
    unit.before = snapshot(user_paths(unit.target, P))
    unit.viewer_keys = P.viewer_keys(bundle.get("feedback_candidates"))
    return P.need(), unit.viewer_keys


# ---------------------------------------------------------------- server
class Run:
    def __init__(self, run_id):
        self.id = run_id
        self.dir = STATE / "runs" / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()       # the server's threads and the run itself write one status file (5.1.1)

    def status(self):
        try:
            return json.loads((self.dir / "status.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def set(self, **kw):
        with self.lock:
            st = self.status()
            st.update(kw)
            write_text(self.dir / "status.json", json.dumps(st, indent=1, ensure_ascii=False))
            return st


class Server:
    def __init__(self, units, port, run: Run, bookmark=False):
        self.units = {u.code: u for u in units}
        self.port = port
        self.run = run
        self.bookmark = bookmark    # a bookmark run answers the bookmark's question on /bookmark (Q29)
        self.bookmark_seen = None   # the id of the bookmark that started the run, to tell an old bookmark
        self.last = time.time()
        self.connected = False
        self.all_done = threading.Event()
        self.logs = []
        self.t_files = {}
        self.viewer_expected = []
        self.busy = 0          # units writing their notes now: a cancel waits for them
        self.busy_lock = threading.Lock()

    def all_finished(self):
        return all(u.done or u.error for u in self.units.values())

    def handler(self):
        S = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def cors(self):
                if self.headers.get("Origin") == ORIGIN:
                    self.send_header("Access-Control-Allow-Origin", ORIGIN)
                    self.send_header("Access-Control-Allow-Private-Network", "true")
                    self.send_header("Access-Control-Allow-Local-Network", "true")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Vary", "Origin")

            def reply(self, code, body=b"", ctype="text/plain"):
                if isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(code)
                self.cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):
                self.send_response(204)
                self.cors()
                self.end_headers()

            def do_GET(self):
                S.last = time.time()
                url = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(url.query))
                if url.path == "/health":
                    return self.reply(200, "ok")
                if url.path == "/bookmark" and S.bookmark and self.headers.get("Origin") == ORIGIN:
                    # The bookmark asks every port. Only a bookmark run answers, so a click never starts another kind of run.
                    return self.reply(200, json.dumps({"easel": "bookmark", "run": S.run.id, "units": list(S.units),
                                                       "waiting": not S.connected}), "application/json")
                if url.path == "/scrape.js" and self.headers.get("Origin") in (ORIGIN, None):
                    # The run id comes from the loader or the bookmark. A request for another run gets nothing (Q8 t4).
                    if q.get("run") != S.run.id:
                        return self.reply(404, "not this run")
                    if S.connected and not q.get("again"):       # `again`: the loader asked before, and no script came
                        return self.reply(200, "'easel is already running in this tab'", "text/javascript")
                    S.bookmark_seen = q.get("bookmark")
                    S.connected = True
                    S.run.set(state="running", connected=True, connected_at=time.time())
                    cfg = {"server": f"http://127.0.0.1:{S.port}", "run": S.run.id, "version": VERSION, "units": [u.cfg() for u in S.units.values()]}
                    js = (HERE / "scrape.js").read_text(encoding="utf-8").replace("__CFG__", json.dumps(cfg))
                    return self.reply(200, js, "text/javascript")
                self.reply(404)

            def body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n)

            def do_POST(self):
                S.last = time.time()
                if self.headers.get("Origin") != ORIGIN:
                    return self.reply(403)
                url = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(url.query))
                u = S.units.get(q.get("unit", "").upper())
                try:
                    if url.path == "/log":
                        S.logs.append(self.body().decode(errors="replace"))
                        return self.reply(200)
                    if url.path == "/login":
                        self.body()
                        S.connected = False
                        S.run.set(state="login")
                        return self.reply(200)
                    if url.path == "/bundle":
                        bundle = json.loads(self.body().decode("utf-8"))
                        with u.turn:
                            if u.answer:
                                return self.reply(200, u.answer, "application/json")
                            try:
                                need, keys = plan_unit(u, bundle)
                            except StoppedInBrowser as e:
                                u.error = str(e)
                                return self.reply(200, json.dumps({"error": str(e)}), "application/json")
                            except Exception as e:
                                u.error = f"planning failed: {e}\n{traceback.format_exc()}"
                                return self.reply(200, json.dumps({"error": str(e)}), "application/json")
                            # Saved after planning: a failed read keeps the last good data, and data from the wrong course is never saved.
                            write_text(bundle_path(u.code), u.bundle_json, shared=True)
                            S.t_files[u.code] = time.time()
                            u.need_n = len(need)
                            u.answer = json.dumps({"need": need, "feedback": keys})
                        return self.reply(200, u.answer, "application/json")
                    if url.path == "/file":
                        fid = q["id"]
                        if fid not in u.plan.fplan or u.plan.fplan[fid]["action"] != "download":
                            return self.reply(400)
                        n = int(self.headers.get("Content-Length") or 0)
                        dst = u.staging / fid
                        part = u.staging / f"{fid}.{threading.get_ident()}.part"
                        with open(part, "wb") as f:
                            while n > 0:
                                chunk = self.rfile.read(min(n, 1 << 20))
                                if not chunk:
                                    break
                                f.write(chunk)
                                n -= len(chunk)
                        if n > 0:           # the connection broke. Half a file is no file, and the page sends it again.
                            part.unlink()
                            return None
                        replace_file(part, dst)
                        if web_page(dst, (u.bundle.get("files") or {}).get(fid) or {}):
                            dst.unlink()
                            u.failed[fid] = "web page"
                            return self.reply(422, "web page")
                        u.received[fid] = dst
                        return self.reply(200)
                    if url.path == "/file_failed":
                        self.body()
                        u.failed[q["id"]] = q.get("status", "?")
                        return self.reply(200)
                    if url.path == "/done":
                        with S.busy_lock:
                            S.busy += 1
                        try:
                            self.body()
                            with u.turn:
                                if not (u.done or u.error):
                                    u.timing["files_s"] = round(time.time() - S.t_files.get(u.code, time.time()), 1)
                                    try:
                                        finalize(u)
                                    except Exception as e:
                                        # The summary shows the first line: the cause first, the traceback for report.txt after it.
                                        u.error = f"writing notes failed: {e.__class__.__name__}: {e}\n{traceback.format_exc()}"
                        finally:
                            with S.busy_lock:
                                S.busy -= 1
                        return self.reply(200)
                    if url.path == "/error":
                        msg = self.body().decode(errors="replace")
                        if u:
                            u.error = msg
                        return self.reply(200)
                    if url.path == "/all_done":
                        data = json.loads(self.body().decode("utf-8") or "{}")
                        S.viewer_expected = data.get("viewer") or []
                        self.reply(200)
                        S.all_done.set()
                        return
                except Exception as e:
                    S.logs.append(traceback.format_exc())
                    return self.reply(500, str(e))
                self.reply(404)
        return H


def summary_text(srv, elapsed):
    lines = []
    units = list(srv.units.values())
    okn = sum(1 for u in units if u.done)
    # How Canvas was checked: once in the first line when every unit agrees, else on each unit's line.
    checks = {u.code: check_text(u.bundle) for u in units if u.done}
    one = next(iter(checks.values())) if len(set(checks.values())) == 1 else ""
    lines.append(f"easel {VERSION}: {okn} of {len(units)} unit{'s' if len(units) != 1 else ''} updated in {elapsed:.0f} s" + (f", {one}" if one else "") + ".")
    needs = []
    for u in units:
        if u.done:
            line = u.summary.split("\n")[0]
            if checks.get(u.code) and not one:
                line = line[:-1] + "; " + checks[u.code] + "."
            lines.append("- " + line)
            if getattr(u, "coverage_line", ""):
                lines.append("  " + u.coverage_line)
            # A note the student edited stays as they left it, and the chat says nothing about it (owner's rule, 2026-10-07):
            # students update notes by hand when their university changes its rules, such as when Gen AI is allowed.
            if getattr(u, "checks", {}).get("links_ours"):
                needs.append(f"{u.code}: {u.checks['links_ours']} broken link(s), see .easel/report.txt")
            if getattr(u, "checks", {}).get("user_changed"):
                needs.append(f"{u.code}: {u.checks['user_changed']} of your own files changed during the run, see .easel/report.txt")
            if u.incomplete:
                needs.append(f"{u.code}: the update is incomplete, run easel again later")
            if getattr(u, "checks", {}).get("personal_changed"):
                needs.append(f"{u.code}: your text under My notes changed in {u.checks['personal_changed']} note(s), see .easel/report.txt and .easel/backups")
            if u.plan and not u.plan.scheme and u.plan.grades.total() is not None:
                needs.append(f"SCALE_NEEDED {host_of(ORIGIN)}")
        elif getattr(u, "stopped", None):
            # The run stopped before this unit wrote its notes. Its notes and files stay as they were.
            lines.append(f"- {u.code}: not updated: {u.stopped}.")
        else:
            err = (u.error or "did not finish").strip().split("\n")[0][:200]
            lines.append(f"- {u.code}: FAILED: {err}")
    if srv.viewer_expected and not srv.run.status().get("feedback_done"):
        needs.append("annotated feedback was not received from the browser")
    if needs:
        seen = []
        for n in needs:
            if n not in seen:
                seen.append(n)
        lines.append("Needs you: " + "; ".join(seen) + ".")
    roots = sorted({str(u.target.parent) for u in units if u.target})
    if roots:
        lines.append("Notes: " + "; ".join(roots))
    return "\n".join(lines[:20])


class LocalHTTPServer(ThreadingHTTPServer):
    """The helper's web server on 127.0.0.1. HTTPServer looks up its own name when it starts, and on some Macs that
    lookup took over 10 s, so the run stopped with "the helper did not start" (5.1.0). The name is never used."""

    # On Windows, Python's servers let two programs open one port, and a request then reaches either of them (5.1.2).
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def open_server(first, handler):
    """The helper's web server on the first free port from `first` on. The port is taken in the same step that finds it
    free, so two runs that start together get two ports (5.1.2)."""
    for port in range(first, first + PORTS):
        try:
            return LocalHTTPServer(("127.0.0.1", port), handler)
        except OSError:
            continue        # in use, or kept by Windows for itself
    raise OSError("no free port between %d and %d" % (first, first + PORTS - 1))


HELPER_START_S = 60      # how long a run waits for its helper to listen


def serve(args, ready=None, stop=None, feedback_dirs=None):
    """Hold the lock of every unit from the start of the helper to its end (Q54)."""
    locks = lock_units(Path(args.root or "."), args.units, args.run, own_program=ready is None)
    if locks is None:
        Run(args.run).set(state="busy")
        return
    try:
        claim_folder(Path(args.root or ".").resolve())
        serve_units(args, ready, stop, feedback_dirs)
    finally:
        for lock in locks:
            lock.release()


def serve_units(args, ready=None, stop=None, feedback_dirs=None):
    """The helper for one run. `start` runs it as its own program. `run` runs it in a thread of the same program:
    `ready` receives the Server, `stop` ends the wait (its `reason` goes into the summary), and the feedback file
    is looked for in `feedback_dirs` only."""
    root = Path(args.root or ".").resolve()
    units = []
    for code in args.units:
        tgt = Path(args.target).resolve() if args.target else find_target(root, code, host_of(args.canvas or ""))
        u = Unit(code, tgt, root)
        u.media, u.tidy = args.media, args.tidy
        u.feedback_enabled, u.refresh_feedback = not args.no_feedback, args.refresh_feedback
        u.reset_edited = args.reset_edited
        u.full_asked = args.full
        u.feedback_asg = set()
        units.append(u)
    set_origin(args.canvas, units)
    run = Run(args.run)
    srv = Server(units, args.port, run, bookmark=getattr(args, "bookmark", False))
    httpd = open_server(args.port, srv.handler())
    srv.port = httpd.server_port        # before the first request: the browser script gets this port
    # Write "waiting" before the first request can come: a late one overwrote "running", or stopped the run on Windows (5.1.1).
    started = time.time()
    run.set(state="waiting", port=srv.port, started=started, pid=os.getpid())
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    if ready:
        ready(srv)
    stopped = lambda: stop is not None and stop.is_set()
    while not srv.all_done.wait(2 if stop is None else 0.5):
        if stopped():
            break
        st = run.status()
        idle = time.time() - srv.last
        if (not srv.connected and time.time() - started > 1800) or (srv.connected and idle > 900):
            for u in units:
                if not (u.done or u.error):
                    u.error = "timed out: the Canvas tab closed or never connected"
            break
        if st.get("state") == "login" and time.time() - started > 3600:
            break
    if stopped():
        # The browser is closed. A unit that is writing its notes finishes them. Every other unit keeps its notes as they were.
        time.sleep(1)
        for _ in range(1200):
            with srv.busy_lock:
                if srv.busy == 0:
                    break
            time.sleep(0.5)
        for u in units:
            if not (u.done or u.error):
                u.stopped = getattr(stop, "reason", "") or "the run stopped"
                u.error = "not updated: " + u.stopped
    for _ in range(60):     # units finalize as their /done arrives
        if srv.all_finished():
            break
        time.sleep(0.5)
    if srv.viewer_expected and not stopped():
        run.set(state="viewer", viewer=len(srv.viewer_expected))
        dirs = list(feedback_dirs) if feedback_dirs is not None else download_dirs()[0]
        deadline = time.time() + (900 if feedback_dirs is None else VIEWER_S + 300)
        name = f"easel-feedback-{run.id}"
        found = last = None
        while not found and not last:
            last = time.time() >= deadline or stopped()     # look once more after a stop: Chrome closed, and easel handed over what it has
            for d in dirs:
                for f in d.glob(name + "*.json"):
                    try:
                        s1 = f.stat().st_size
                        time.sleep(0.8)
                        if f.stat().st_size == s1 and s1 > 0:
                            found = f
                            break
                    except OSError:
                        pass
                if found:
                    break
            if not found and not last:
                time.sleep(1.5)
        if found:
            try:
                data = json.loads(found.read_text(encoding="utf-8"))
                apply_feedback(srv.units, data)
                run.set(feedback_done=True)
                remove_file(found)
            except Exception:
                srv.logs.append("feedback: " + traceback.format_exc())
    rep = "\n\n".join(u.report if u.report else f"== {u.code} | FAILED\n{u.error}" for u in units)
    if srv.logs:
        rep += "\n\nlog:\n" + "\n".join(srv.logs[-15:])
    write_text(run.dir / "report.txt", rep + "\n")
    # A bookmark run counts from the click: the time before it is the student's, not easel's.
    since = (run.status().get("connected_at") or started) if srv.bookmark else started
    run.set(state="finished", summary=summary_text(srv, time.time() - since))
    for u in units:
        u.drop_staging()
    httpd.shutdown()
    httpd.server_close()


DEFAULT_PORT = 8765
PORTS = 20          # a run takes the first free port of these; the bookmark asks each of them
STAGING_RE = re.compile(r"^easel-[A-Z0-9_]+-[a-z0-9_]{8}$")


def clear_old_staging():
    """Remove the empty download folders that earlier versions left in the system temp folder (owner, 2026-10-19).
    Only folders that easel named, that are empty, and that are more than a day old."""
    cutoff = time.time() - 86400
    try:
        old = [d for d in Path(tempfile.gettempdir()).iterdir() if STAGING_RE.match(d.name)]
    except OSError:
        return
    for d in old:
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                d.rmdir()        # refuses a folder that holds anything
        except OSError:
            pass


def loader_js(port, run_id):
    return ("await (async()=>{const P=%d,R='%s',C='%s';"
            "if(location.origin!==C)return 'WRONG_PAGE: open '+C+' in this tab first. This tab shows '+location.origin;"
            "let s='unknown';for(const n of['loopback-network','local-network-access']){try{s=(await navigator.permissions.query({name:n})).state;break}catch(e){}}"
            "const get=n=>fetch('http://127.0.0.1:'+P+'/scrape.js?run='+R+(n?'&again='+n:'')).then(r=>r.text()).catch(e=>{if(n>8)throw e;return new Promise(r=>setTimeout(r,1000)).then(()=>get(n+1))});"
            "window.__easel=get(0).then(t=>(0,eval)(t)).catch(e=>'ERR '+e);"
            "return 'PERMISSION_'+s.toUpperCase()})()") % (port, run_id, ORIGIN)


SKILL_HOMES = (Path.home() / ".claude" / "skills" / "easel", Path.home() / ".agents" / "skills" / "easel")
INSTALLED = ".installed.json"    # written by an update: the version and the hash of each file it put in place


def short_path(p: Path):
    try:
        return "~/" + p.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(p)


def kit_version(kit: Path):
    """The first word of a skill folder's VERSION file, or None."""
    try:
        return (kit / "VERSION").read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return None


def helper_version(kit: Path):
    """The version the helper in a skill folder says it is, or None."""
    try:
        m = re.search(r'^VERSION = "([^"]+)"', (kit / "scripts" / "easel.py").read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


def kit_problems(kit: Path):
    """Why a skill folder is not a whole copy of one version. An empty list means it is."""
    missing = [rel for rel in KIT_FILES.values() if not (kit / rel).is_file()]
    if missing:
        return ["missing " + ", ".join(missing)]
    problems = []
    try:
        compile((kit / "scripts" / "easel.py").read_text(encoding="utf-8"), "easel.py", "exec")
    except (SyntaxError, ValueError, OSError):
        problems.append("scripts/easel.py does not run")
    v, hv = kit_version(kit), helper_version(kit)
    if v and hv and version_tuple(v) != version_tuple(hv):
        problems.append(f"VERSION says {v} but scripts/easel.py says {hv}")
    try:
        rec = json.loads((kit / INSTALLED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {}
    # The record describes the last update. A newer VERSION means an installer replaced the files since; then it says nothing.
    if isinstance(rec, dict) and rec.get("sha") and v and version_tuple(rec.get("version")) == version_tuple(v):
        for rel, want in rec["sha"].items():
            if rel in KIT_FILES.values() and file_sha(kit / rel) != want:
                problems.append(f"{rel} is not the {rec['version']} file")
    return problems


def download_release(remote):
    """Download every release file into a new folder under the skill folder and check it. Returns the folder."""
    tmp = Path(tempfile.mkdtemp(prefix=".update-", dir=KIT))
    try:
        for name, rel in KIT_FILES.items():
            dst = tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(RELEASE + name, timeout=20) as r:
                dst.write_bytes(r.read())
        empty = [rel for rel in KIT_FILES.values() if (tmp / rel).stat().st_size == 0]
        if empty:
            raise ValueError("empty download: " + ", ".join(empty))
        if (kit_version(tmp) or "") != remote.split()[0]:
            raise ValueError(f"the downloaded VERSION says {kit_version(tmp)}, not {remote.split()[0]}")
        if not (tmp / "SKILL.md").read_text(encoding="utf-8").startswith("---"):
            raise ValueError("the downloaded SKILL.md has no front matter")
        compile((tmp / "scripts" / "easel.py").read_text(encoding="utf-8"), "easel.py", "exec")
        if version_tuple(helper_version(tmp)) != version_tuple(remote):
            raise ValueError(f"the downloaded helper says {helper_version(tmp)}, not {remote.split()[0]}")
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tmp


def install_files(kit: Path, src: Path, remote):
    """Put the files in src into one skill folder. VERSION goes last. On any failure, put the old files back.

    Raises the failure. The exception carries `restored`: True when the old files are back in place."""
    kit.mkdir(parents=True, exist_ok=True)
    order = [rel for rel in KIT_FILES.values() if rel != "VERSION"] + ["VERSION"]
    want = {rel: file_sha(src / rel) for rel in order}
    # Both folders sit inside the skill folder, so os.replace never crosses a disk.
    stage = Path(tempfile.mkdtemp(prefix=".update-", dir=kit))
    back = Path(tempfile.mkdtemp(prefix=".rollback-", dir=kit))
    replaced = []
    try:
        for rel in order:
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / rel, stage / rel)
            if (kit / rel).is_file():
                (back / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(kit / rel, back / rel)
        write_text(kit / INSTALLED, json.dumps({"version": remote.split()[0], "state": "replacing", "sha": want}, indent=1))
        for rel in order:
            (kit / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / rel, kit / rel)
            replaced.append(rel)
        wrong = [rel for rel in order if not (kit / rel).is_file() or file_sha(kit / rel) != want[rel]]
        if wrong:
            raise OSError("written wrongly: " + ", ".join(wrong))
        write_text(kit / INSTALLED, json.dumps({"version": remote.split()[0], "state": "ok", "sha": want}, indent=1))
    except Exception as e:
        restored = True
        for rel in replaced:
            try:
                if (back / rel).is_file():
                    os.replace(back / rel, kit / rel)
            except OSError:
                restored = False
        if restored:
            try:
                (kit / INSTALLED).unlink()
            except OSError:
                pass
        e.restored = restored
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(back, ignore_errors=True)


def skill_copies():
    """This skill folder, plus the other copy the installer writes, when this folder is one of the two."""
    copies = [KIT]
    homes = [h.resolve() for h in SKILL_HOMES]
    if KIT.resolve() in homes:
        copies += [h for h in SKILL_HOMES if h.resolve() != KIT.resolve() and (h / "SKILL.md").is_file()]
    return copies


def check_update():
    """Returns a one-line message, or None when nothing changed.

    Installs a newer published release when one exists, and repairs a copy whose files are not all one version.
    The message starts with "easel updated" or "easel repaired" when this folder's files changed."""
    if os.environ.get("EASEL_NO_UPDATE"):
        return None
    try:
        with urllib.request.urlopen(RELEASE + "VERSION", timeout=4) as r:
            remote = r.read().decode("utf-8").strip()
    except Exception:
        return "Couldn't check for updates, carrying on with what you have."
    local = kit_version(KIT) or VERSION
    todo = {}
    for kit in skill_copies():
        v = kit_version(kit) or "0"
        if version_tuple(remote) > version_tuple(v):
            todo[kit] = "update"
        elif version_tuple(remote) == version_tuple(v) and kit_problems(kit):
            todo[kit] = "repair"
    if not todo:
        return None
    R, L = remote.split()[0], local.split()[0]
    try:
        src = download_release(remote)
    except Exception as e:
        return f"easel {R} could not be downloaded ({e.__class__.__name__}: {e}). Carrying on with {L}."
    done, failed = [], []
    try:
        for kit in todo:
            try:
                install_files(kit, src, remote)
                done.append(kit)
            except Exception as e:
                failed.append((kit, e))
    finally:
        shutil.rmtree(src, ignore_errors=True)
    names = lambda kits: " and ".join(short_path(k) for k in kits)
    if failed:
        kit, e = failed[0]
        back = f"The {L} files were put back." if getattr(e, "restored", False) else "Some files were not put back; easel repairs them on its next run."
        return f"An update to {R} exists but failed to install in {short_path(kit)} ({e.__class__.__name__}: {e}). {back} Carrying on with {L}."
    if all(todo[k] == "repair" for k in done):
        return f"easel repaired its {R} files in {names(done)}."
    return f"easel updated from {L} to {R} in {names(done)}."


# ---------------------------------------------------------------- the easel command (Q30)
# The student types `easel IFB201`. A small launcher in ~/.easel/bin runs this helper with the Python it finds.
# The helper writes the launcher, so a self-update also updates the launcher. The launcher looks for the helper
# in the two skill folders that the installers fill.

LAUNCHER_SH = r"""#!/bin/sh
# easel: updates your Canvas notes. This file starts the easel helper with Python 3.8 or newer.
# easel writes this file again after each update, so a change here does not stay.
home="$HOME"
me="$0"
# Git Bash on Windows: a university can point HOME at a network drive. The agents and easel use the Windows user folder.
if [ -n "$USERPROFILE" ] && command -v cygpath >/dev/null 2>&1; then
  home="$(cygpath -u "$USERPROFILE")"
  me="$(cygpath -u "$0")"
fi
helper="$home/.claude/skills/easel/scripts/easel.py"
[ -f "$helper" ] || helper="$home/.agents/skills/easel/scripts/easel.py"
if [ ! -f "$helper" ]; then
  echo "easel: the easel files are missing. Install easel again: https://adamalshoomary.github.io/easel/" >&2
  exit 1
fi
# The helper names its commands the way the student types them: "easel" when this file is on the command path.
if [ "$(command -v easel 2>/dev/null)" = "$me" ]; then EASEL_COMMAND=easel; else EASEL_COMMAND="$me"; fi
export EASEL_COMMAND
# Git Bash's window gives a Windows Python pipes, so the helper cannot see the terminal. This shell can.
if [ -t 0 ] && [ -t 1 ]; then EASEL_TERMINAL=1; export EASEL_TERMINAL; fi
check='import sys; sys.exit(sys.version_info < (3, 8))'
if python3 -c "$check" >/dev/null 2>&1; then exec python3 "$helper" "$@"; fi
if python -c "$check" >/dev/null 2>&1; then exec python "$helper" "$@"; fi
if py -3 -c "$check" >/dev/null 2>&1; then exec py -3 "$helper" "$@"; fi
# Windows: the installer can put Python in this user's folder, which an agent's shell may not see by name yet.
if [ -n "$LOCALAPPDATA" ] && command -v cygpath >/dev/null 2>&1; then
  for p in "$(cygpath -u "$LOCALAPPDATA")"/Programs/Python/Python3*/python.exe; do
    if [ -f "$p" ] && "$p" -c "$check" >/dev/null 2>&1; then exec "$p" "$helper" "$@"; fi
  done
fi
echo "easel needs Python 3.8 or newer." >&2
case "$(uname -s)" in
  Darwin) echo "If a window asks to install the command line developer tools, click Install. Then run easel again." >&2 ;;
  MINGW*|MSYS*|CYGWIN*) echo "Install it with: winget install -e --id Python.Python.3.12 --scope user. Then open a new terminal and run easel again." >&2 ;;
  *) echo "Install it with your package manager, for example: sudo apt install python3. Then run easel again." >&2 ;;
esac
exit 9
"""

LAUNCHER_CMD = r"""@echo off
rem easel: updates your Canvas notes. This file starts the easel helper with Python 3.8 or newer.
rem easel writes this file again after each update, so a change here does not stay.
setlocal
set "EASEL_HELPER=%USERPROFILE%\.claude\skills\easel\scripts\easel.py"
if not exist "%EASEL_HELPER%" set "EASEL_HELPER=%USERPROFILE%\.agents\skills\easel\scripts\easel.py"
if not exist "%EASEL_HELPER%" goto missing
rem The helper names its commands the way the student types them: "easel" when this file is on the command path.
rem Else this file's path. A path with a space gets its short form, which has none, so cmd.exe and PowerShell both run it.
rem Some drives keep no short names. The helper then names the command as cmd /c "path", which both of them run too.
set "EASEL_COMMAND=%~f0"
if not "%EASEL_COMMAND: =%"=="%EASEL_COMMAND%" set "EASEL_COMMAND=%~sf0"
for %%I in (easel.cmd) do if /i "%%~$PATH:I"=="%~f0" set "EASEL_COMMAND=easel"
rem After Ctrl-C, cmd.exe asks "Terminate batch job (Y/N)?". The helper then says to type Y.
set "EASEL_BATCH=1"
set "EASEL_CHECK=import sys; sys.exit(sys.version_info < (3, 8))"
py -3 -c "%EASEL_CHECK%" >nul 2>&1 && goto py
python -c "%EASEL_CHECK%" >nul 2>&1 && goto python
python3 -c "%EASEL_CHECK%" >nul 2>&1 && goto python3
rem The installer can put Python in this user's folder. A terminal that was open then does not see it by name.
set "EASEL_PY="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "EASEL_PY=%%D\python.exe"
if defined EASEL_PY "%EASEL_PY%" -c "%EASEL_CHECK%" >nul 2>&1 && goto own
echo easel needs Python 3.8 or newer. Install it with: winget install -e --id Python.Python.3.12 --scope user 1>&2
echo Then open a new terminal and run easel again. 1>&2
exit /b 9
:missing
echo easel: the easel files are missing. Install easel again: https://adamalshoomary.github.io/easel/ 1>&2
exit /b 1
rem cmd.exe reads this file one line at a time, and an update rewrites it during a run. Each run and its goto share
rem one line. The goto finds :done in the file as it is then, and every version of this file has the same :done line.
rem exit /b with the number passes the helper's exit code to cmd /c and PowerShell. With no number, they get 0.
:py
py -3 "%EASEL_HELPER%" %* & goto done
:python
python "%EASEL_HELPER%" %* & goto done
:python3
python3 "%EASEL_HELPER%" %* & goto done
:own
"%EASEL_PY%" "%EASEL_HELPER%" %* & goto done
:done
exit /b %ERRORLEVEL%
"""

PATH_MARK = "# added by easel"
# Tests set this to a registry key of their own, so that a test never changes the user's real command path.
PATH_KEY = os.environ.get("EASEL_TEST_PATH_KEY") or "Environment"


def bin_dir():
    return STATE / "bin"


def launchers():
    """The launcher files for this system, with their bytes. Windows gets a second one for Git Bash,
    the shell that Claude Code uses there."""
    sh = LAUNCHER_SH.encode("utf-8")
    if os.name == "nt":
        return {"easel.cmd": LAUNCHER_CMD.replace("\n", "\r\n").encode("ascii"), "easel": sh}
    return {"easel": sh}


def launcher_path():
    return bin_dir() / ("easel.cmd" if os.name == "nt" else "easel")


def write_launchers():
    """Write the launchers that differ from this helper's own. Returns the names it wrote."""
    d = bin_dir()
    d.mkdir(parents=True, exist_ok=True)
    wrote = []
    for name, data in launchers().items():
        p = d / name
        try:
            same = p.read_bytes() == data
        except OSError:
            same = False
        if not same:
            tmp = p.with_name(p.name + ".new")
            tmp.write_bytes(data)
            if os.name != "nt":
                tmp.chmod(0o755)
            os.replace(tmp, p)
            wrote.append(name)
    return wrote


def is_installed_copy():
    """True when this helper sits in one of the two skill folders, where the launcher looks for it."""
    try:
        return KIT.resolve() in [h.resolve() for h in SKILL_HOMES]
    except OSError:
        return False


def ensure_launcher():
    """Keep the launcher in step with this helper. A copy outside the skill folders, such as a clone, writes none."""
    if is_installed_copy():
        try:
            write_launchers()
        except OSError:
            pass


def shell_settings():
    """The shell settings file that gets the command-path line on macOS and Linux, and the line itself."""
    home = Path.home()
    d = bin_dir()
    try:
        shown = "$HOME/" + d.resolve().relative_to(home.resolve()).as_posix()
    except ValueError:
        shown = d.as_posix()
    shown = re.sub(r'(["\\`])', r"\\\1", shown)
    shell = Path(os.environ.get("SHELL") or "").name
    if shell == "fish":
        # fish reads every file in conf.d, so easel writes a file of its own.
        return home / ".config" / "fish" / "conf.d" / "easel.fish", f'fish_add_path -g "{shown}"  {PATH_MARK}'
    line = f'export PATH="{shown}:$PATH"  {PATH_MARK}'
    if shell == "zsh":
        return Path(os.environ.get("ZDOTDIR") or home) / ".zshrc", line
    if shell == "bash":
        if sys.platform == "darwin":
            # A login shell reads the first of these that exists. A new .bash_profile would hide the student's .profile.
            first = next((home / n for n in (".bash_profile", ".bash_login", ".profile") if (home / n).is_file()), None)
            return first or home / ".bash_profile", line
        return home / ".bashrc", line
    return home / ".profile", line


def on_command_path():
    """Where easel's folder is already on the command path, or None."""
    d = os.path.normcase(str(bin_dir())).rstrip("\\/")
    for part in (os.environ.get("PATH") or "").split(os.pathsep):
        if part and os.path.normcase(os.path.expanduser(part)).rstrip("\\/") == d:
            return "this terminal's command path"
    if os.name == "nt":
        if any(os.path.normcase(os.path.expandvars(p)).rstrip("\\") == d for p in windows_user_path()[0].split(";") if p):
            return "your Windows user setting"
        return None
    rc, _ = shell_settings()
    try:
        if PATH_MARK in rc.read_text(encoding="utf-8", errors="replace"):
            return short_path(rc)
    except OSError:
        pass
    return None


def windows_short_path(p: Path):
    """The 8.3 form of a Windows path, such as C:\\Users\\JOHNSM~1, or the path itself when Windows keeps no short names."""
    if " " not in str(p):
        return str(p)
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, len(buf))
    return buf.value if 0 < n < len(buf) else str(p)


def windows_user_path():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PATH_KEY) as k:
            value, kind = winreg.QueryValueEx(k, "Path")
            return value or "", kind
    except OSError:
        return "", winreg.REG_EXPAND_SZ


def add_to_command_path():
    """Add easel's folder to the command path: one line in the shell settings file, or the Windows user setting.
    This is the one change easel makes outside its own files, after the student says yes (owner, 2026-10-19).
    Returns where the change went."""
    if os.name == "nt":
        import ctypes
        import winreg
        value, kind = windows_user_path()
        parts = [p for p in value.split(";") if p] + [str(bin_dir())]
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PATH_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "Path", 0, kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ, ";".join(parts))
        # New terminals read the setting again after this message.
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result))
        return "your Windows user setting"
    rc, line = shell_settings()
    rc.parent.mkdir(parents=True, exist_ok=True)
    try:
        old = rc.read_text(encoding="utf-8", errors="replace")
    except OSError:
        old = ""
    with open(rc, "a", encoding="utf-8", newline="\n") as f:
        f.write(("" if not old or old.endswith("\n") else "\n") + line + "\n")
    return short_path(rc)


def path_question():
    """The line that asks an agent to put the command-path question to the student. Printed until the student answers."""
    return (f"PATH_QUESTION: ask the student once whether easel may add {short_path(bin_dir())} to the command path, so that "
            "typing easel works in any new terminal. Then run this easel command again with: install --path yes, or install --path no.")


def path_unanswered():
    """True when nobody has asked the student about the command path yet, and easel's folder is not on it."""
    return not load_config().get("path") and not on_command_path()


def cmd_install(args):
    """Write the launcher and, after a yes, put its folder on the command path. The installers run this (Q30).
    The student is asked once. A later `install` changes the command path only with --path yes."""
    try:
        write_launchers()
    except OSError as e:
        say(f"easel could not write its command in {short_path(bin_dir())} ({e.__class__.__name__}: {e}).")
        return 1
    cfg = load_config()
    where = on_command_path()
    answer = args.path
    if answer is None and where:
        answer = "yes"
    elif answer is None and not cfg.get("path") and interactive(args):
        typed = ask_line("Add easel to your command path, so that you can type easel in any terminal? [Y/n] ")
        if typed is not None:
            answer = "no" if typed.lower().startswith("n") else "yes"
    added = None
    if answer == "yes" and not where:
        try:
            added = add_to_command_path()
        except OSError as e:
            say(f"easel could not change the command path ({e.__class__.__name__}: {e}).")
            return 1
    if answer:
        cfg["path"] = answer
        save_config(cfg)
    # A shell on macOS and Linux reads ~ as the home folder. Windows needs the whole path, in its short form
    # when it holds a space.
    full = as_typed(windows_short_path(launcher_path()) if os.name == "nt" else short_path(launcher_path()))
    lines = [f"easel {VERSION} is installed."]
    if added:
        lines.append(f"easel added its folder to the command path in {added}. "
                     "Open a new terminal, then type easel and your unit codes, for example: easel IFB201 IFB220")
    elif where:
        lines.append("To update your notes, type easel and your unit codes, for example: easel IFB201 IFB220")
    else:
        lines.append(f"To update your notes, type {full} and your unit codes, for example: {full} IFB201 IFB220")
        lines.append(path_question() if not cfg.get("path") else f"To type easel alone, run: {full} install --path yes")
    lines.append("In Claude Code, type /easel and your unit codes. In Codex, type $easel and your unit codes. "
                 "In Antigravity CLI, start agy in your home folder, then type /easel and your unit codes.")
    say("\n".join(lines))
    return 0


def ask_line(question):
    """One answer typed in the terminal, or None when nobody can type one."""
    try:
        return input(question).strip()
    except (EOFError, OSError):
        return None


def ask_folder(default: Path):
    """Ask in the terminal for the notes folder. Enter takes the current folder (owner, 2026-10-19)."""
    for _ in range(3):
        typed = ask_line(f"Notes folder, the folder that holds or will hold your unit folders [{default}]: ")
        if typed is None:
            break
        p = Path(typed.strip("'\"")).expanduser().resolve() if typed else default
        if p.is_dir():
            return p
        print(f"That folder does not exist: {p}")
    print("easel needs a notes folder. Nothing was read.")
    sys.exit(2)


def ask_canvas():
    typed = ask_line("Your Canvas address, for example https://canvas.qut.edu.au: ")
    if not typed:
        print("easel needs the Canvas address. Nothing was read.")
        sys.exit(2)
    return typed


def setup_run(args, ask=False):
    """Find the notes folder, the Canvas address and each unit's folder, for start and run.

    A missing value is asked for in the terminal when `ask` is true. Otherwise the helper prints a NEEDED line
    for the agent and stops. Returns the notes folder and the units."""
    cfg = load_config()
    cwd = Path.cwd().resolve()
    # Q34: a new terminal and an agent started there open in the home folder. A search of it reaches Desktop, Mail and
    # other apps' data, and macOS stops easel with a permission box. The home folder is never searched.
    in_home = cwd == Path.home().resolve()
    if args.root:
        root = Path(args.root).expanduser().resolve()
    elif not in_home and (any(find_target(cwd, c) for c in args.units) or (not ask and not cfg.get("root"))):
        root = cwd
    elif cfg.get("root") and Path(cfg["root"]).is_dir():
        root = Path(cfg["root"])
    elif ask:
        root = ask_folder(cwd)
    else:
        print("ROOT_NEEDED: ask the user which folder holds (or should hold) the unit folders, then run start again with --root.")
        sys.exit(2)
    if not root.is_dir():
        print(f"ROOT_NEEDED: the notes folder does not exist: {root}. Ask the user for the right folder.")
        sys.exit(2)
    above = notes_folder(root)
    if above != Path.home().resolve():       # units that sit right in the home folder: a search of it stays out (Q34)
        root = above
    canvas = args.canvas or cfg.get("canvas")
    host = host_of(canvas or "")
    units = [Unit(c, Path(args.target).resolve() if args.target else find_target(root, c, host), root) for c in args.units]
    if not (canvas or any(u.old.get("canvas") for u in units)):
        if not ask:
            print("CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run start again with --canvas.")
            sys.exit(2)
        canvas = ask_canvas()
        set_origin(canvas)
        units = [Unit(c, Path(args.target).resolve() if args.target else find_target(root, c, host_of(ORIGIN)), root) for c in args.units]
    set_origin(canvas, units)
    for u in units:
        site = origin_mismatch(u)
        if site:
            print(f"WRONG_SITE: the folder {u.target} holds {u.code} from {site}, but this run reads {host_of(ORIGIN)}. "
                  f"Nothing was read or written. Give the right --canvas address, or another --root for this site's notes.")
            sys.exit(2)
    cfg.update({"canvas": ORIGIN, "root": str(root)})
    save_config(cfg)
    return root, units


def print_plan(root, units, msg=None):
    if msg:
        print(msg)
    print(f"easel {VERSION} | Canvas {ORIGIN} | notes folder {root}")
    for u in units:
        if u.target:
            v3 = " (v3 folder: backup, then migrate)" if u.old_format == 3 else ""
            print(f"{u.code}: {u.mode} -> {u.target}{v3}")
        else:
            # No placeholder path here: an agent once reported "<course name>" to the student as the real folder name.
            print(f"{u.code}: new folder in {root}, named after the course")
    sys.stdout.flush()


def new_run_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(2).hex()


def cmd_start(args):
    msg = None if args.no_update else check_update()
    if msg and msg.startswith(("easel updated", "easel repaired")):
        # This helper's own files changed. Start again from the new files.
        print(msg)
        env = dict(os.environ, EASEL_NO_UPDATE="1")
        sys.exit(subprocess.call([sys.executable, str(HERE / "easel.py")] + sys.argv[1:], env=env))
    STATE.mkdir(parents=True, exist_ok=True)
    clear_old_staging()
    root, units = setup_run(args)
    if unit_is_busy(root, args.units):
        print(BUSY)
        sys.exit(2)
    wait_for_extension(root)
    run_id = new_run_id()
    run = Run(run_id)
    write_text(STATE / "last", run_id, shared=True)
    cmd = [sys.executable, str(Path(__file__).resolve()), "_serve", *args.units, "--root", str(root), "--port", str(args.port),
           "--canvas", ORIGIN, "--run", run_id]
    for flag, on in (("--media", args.media), ("--tidy", args.tidy), ("--no-feedback", args.no_feedback),
                     ("--refresh-feedback", args.refresh_feedback), ("--reset-edited", args.reset_edited), ("--full", args.full)):
        if on:
            cmd.append(flag)
    if args.target:
        cmd += ["--target", args.target]
    log = open(run.dir / "server.log", "w")
    if os.name == "nt":
        proc = subprocess.Popen(cmd, stdout=log, stderr=log, creationflags=0x00000008 | 0x00000200)
    else:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log, start_new_session=True)
    deadline = time.time() + HELPER_START_S
    # The helper writes its port once it listens. Another run can answer on the port that this run asked for first.
    port = run.status().get("port")
    while not port:
        if run.status().get("state") == "busy":         # another start took the unit a moment ago
            print(BUSY)
            sys.exit(2)
        if time.time() > deadline or proc.poll() is not None:
            raise SystemExit("The helper did not start. See " + str(run.dir / "server.log"))
        time.sleep(0.1)
        port = run.status().get("port")
    print_plan(root, units, msg)
    # Two runs can share one computer. The agent passes this id to wait, so each wait reports its own run.
    print("RUN: " + run_id)
    print("LOADER: " + loader_js(port, run_id))
    return port


def cmd_wait(args):
    try:
        run_id = args.run or (STATE / "last").read_text(encoding="utf-8").strip()
    except OSError:
        run_id = ""
    if run_id and background_dir(run_id).is_dir():
        return follow(run_id, args.max)
    if not run_id or not (STATE / "runs" / run_id).is_dir():
        print(f"NO_RUN: easel has no run with the id '{run_id}'. Use the id from the RUN line that start printed.")
        return
    run = Run(run_id)
    again = f"wait --run {run_id}"
    t0 = time.time()
    while time.time() - t0 < args.max:
        st = run.status()
        state = st.get("state")
        if state == "finished":
            say(st.get("summary") or "finished")
            return
        if state == "login":
            print("LOGIN: Canvas says the browser is not signed in. Ask the user to sign in to Canvas in the Chrome tab. "
                  f"When the tab shows Canvas again, run the LOADER again, then run {again}.")
            return
        if state == "viewer" and not st.get("viewer_told"):
            run.set(viewer_told=True)
            dirs, ask = download_dirs()
            print(f"VIEWER: the Canvas tab is moving to Canvas's document viewer to collect annotated feedback for {st.get('viewer')} file(s).")
            print("Run the script below in that tab with javascript_tool. If it returns NOT_READY, wait 3 seconds and run it again.")
            if ask:
                print("The browser asks where to save downloads: tell the user to click Save when the dialog appears.")
            print(f"Then run {again}.")
            print("VIEWER_JS:")
            print(viewer_script())
            return
        if state in ("waiting", "running") and not st.get("connected") and time.time() - float(st.get("started") or t0) > 90 and time.time() - t0 > 20:
            print("NOT_CONNECTED: the Canvas tab has not reached the helper. Check the LOADER result: "
                  "PERMISSION_PROMPT means the user must click Allow in Chrome's box; PERMISSION_DENIED means the user must allow "
                  "'Apps on device' (or 'Local network access') in the site settings for Canvas, then you run the LOADER again.")
            return
        time.sleep(1)
    print(f"STILL_RUNNING: run {again} again.")


def compact_js(text):
    """JavaScript without comment lines or indentation. Each statement keeps its own line."""
    return "\n".join(s for s in (line.strip() for line in text.split("\n")) if s and not s.startswith("//"))


def viewer_script():
    """viewer.js, compact: the agent copies it, so shorter costs fewer tokens."""
    return compact_js((HERE / "viewer.js").read_text(encoding="utf-8"))


def cmd_viewer_js(args):
    print(viewer_script())


# ---------------------------------------------------------------- the bookmark (Q29)
# A student who wants no stored sign-in runs easel with a bookmark in their everyday Chrome. The command starts the
# helper and waits. A click on a Canvas page runs the browser script there, with the student's own session. When
# marked feedback is due, the page moves to the document viewer, and a second click there runs viewer.js.
# The bookmark carries viewer.js, because the viewer page would need a second "apps on this device" permission to
# reach the helper (Q1). easel keeps no sign-in for these runs.

BOOKMARK_MINUTES = 10
BOOKMARK_SILENT = 180       # seconds with no word from the Canvas tab: it closed or left Canvas during the run
BOOKMARK_JS = r"""
(async () => {
const C = __CANVAS__, V = __ID__, D = document;
// One line of text at the foot of the page. It needs no click to go away.
const say = (t) => {
  let b = D.getElementById('easel-note');
  if (!b) {
    b = D.createElement('div');
    b.id = 'easel-note';
    b.setAttribute('role', 'status');
    b.style.cssText = 'position:fixed;z-index:2147483647;left:16px;right:16px;bottom:16px;max-width:620px;margin:0 auto;padding:12px 16px;border-radius:8px;background:#16202b;color:#fff;font:15px/1.45 system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)';
    (D.body || D.documentElement).appendChild(b);
  }
  b.textContent = 'easel: ' + t;
};
// The document viewer, where the marked feedback is: the second click of a run.
if (/canvadocs/.test(location.host)) {
  const r = String(__VIEWER__);
  if (r.startsWith('NOT_READY')) {
    say(location.hash.startsWith('#easel=') ? 'the document viewer is still loading. Click the bookmark again in a few seconds.' : 'this page did not come from an easel run. Nothing was read.');
    return;
  }
  const show = () => {
    const S = window.__easelViewer || {};
    if (S.state === 'saved') { say('finished. Chrome saved one file for easel, and easel deletes it. You can close this tab.'); return true; }
    say('collecting your marked feedback, ' + (S.done || 0) + ' of ' + (S.total || 0) + ' documents. Keep this tab open.');
    return false;
  };
  if (!show()) { const t = setInterval(() => { if (show()) clearInterval(t); }, 1000); }
  return;
}
if (location.origin !== C) { say('open ' + C + ' in this tab, then click the bookmark again. Nothing was read.'); return; }
if (window.__easel) { say('easel is already reading Canvas in this tab.'); return; }
// Chrome lets a site reach apps on this computer only with the student's permission (Q1).
let perm = 'unknown';
for (const n of ['loopback-network', 'local-network-access']) { try { perm = (await navigator.permissions.query({name: n})).state; break; } catch (e) { /* another name */ } }
if (perm === 'denied') { say('Chrome blocks this site from reaching apps on this device. In the site settings for Canvas, allow it, then click the bookmark again.'); return; }
say('looking for your easel run. If Chrome asks whether this site may use apps on this device, click Allow.');
// Each waiting easel run answers on its own port. The click goes to the one run that waits for it, or to none.
// A port that never answers is given up after 5 s, or after 2 minutes while Chrome may still be asking.
const limit = (ms) => (typeof AbortSignal !== 'undefined' && AbortSignal.timeout) ? AbortSignal.timeout(ms) : undefined;
const found = [];
await Promise.all(Array.from({length: __PORTS__}, (_, i) => __FIRST__ + i).map(p =>
  fetch('http://127.0.0.1:' + p + '/bookmark', {cache: 'no-store', signal: limit(perm === 'granted' ? 5000 : 120000)}).then(r => r.ok ? r.json() : null)
    .then(j => { if (j && j.easel === 'bookmark') found.push(Object.assign(j, {port: p})); }, () => {})));
const w = found.filter(j => j.waiting);
if (!w.length) {
  say(found.length ? 'easel is already reading Canvas in another tab.' : 'no easel run is waiting. Type easel and your unit codes in a terminal, then click the bookmark again.');
  return;
}
if (w.length > 1) {
  say(w.length + ' easel runs wait for this click (' + w.map(j => j.units.join(' ')).join('; ') + '). Nothing was read. Stop all but one with Ctrl-C, then click the bookmark again.');
  return;
}
const j = w[0], H = 'http://127.0.0.1:' + j.port;
say('reading ' + j.units.join(', ') + ' from Canvas. Keep this tab open until the terminal says easel has finished.');
// While Canvas is read: Chrome asks before the tab leaves the page, and easel hears from the tab every 15 s.
const keep = (e) => { e.preventDefault(); e.returnValue = ''; };
addEventListener('beforeunload', keep);
const alive = setInterval(() => fetch(H + '/health', {mode: 'no-cors', cache: 'no-store'}).catch(() => {}), 15000);
const end = () => { removeEventListener('beforeunload', keep); clearInterval(alive); };
window.__easel = fetch(H + '/scrape.js?run=' + encodeURIComponent(j.run) + '&bookmark=' + V, {cache: 'no-store'})
  .then(r => { if (!r.ok) throw new Error('easel answered HTTP ' + r.status); return r.text(); })
  .then(t => { (0, eval)(t); return window.__EASEL_RUN; })
  .then(r => {
    end();
    if (r === 'not signed in to Canvas') { window.__easel = null; say('Canvas says this browser is not signed in. Sign in to Canvas, then click the bookmark again.'); return; }
    say('finished reading Canvas. The terminal shows the rest.');
  }, e => { end(); window.__easel = null; say('stopped: ' + ((e && e.message) || e) + '. The terminal says what to do.'); });
})()
"""


def bookmark_code():
    """The bookmark's JavaScript for this run's Canvas site, and its id. The id changes when the code or the site
    changes, so a run can tell an old bookmark."""
    js = (compact_js(BOOKMARK_JS).replace("__CANVAS__", json.dumps(ORIGIN)).replace("__FIRST__", str(DEFAULT_PORT))
          .replace("__PORTS__", str(PORTS)).replace("__VIEWER__", viewer_script()))
    vid = raw_sha(js)[:10]
    return js.replace("__ID__", json.dumps(vid)), vid


def bookmark_address():
    """The bookmark as Chrome stores it: one javascript: address. void() keeps the page on screen after the click."""
    return "javascript:" + urllib.parse.quote("void(" + bookmark_code()[0] + ")", safe="(){}[];,:=+'!/*?&|<>.$")


def keys(mac, other):
    return mac if sys.platform == "darwin" else other


BOOKMARK_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Add the easel bookmark</title>
<style>
:root { color-scheme: light dark; --bg: #f7f5f0; --fg: #1d232b; --soft: #5b6470; --line: #d9d4ca; --accent: #c2410c; --on-accent: #ffffff; --card: #fffdf8; }
@media (prefers-color-scheme: dark) { :root { --bg: #14181d; --fg: #eef0f2; --soft: #a3acb7; --line: #2c333c; --accent: #fb923c; --on-accent: #1a0f05; --card: #1b2027; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 17px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 640px; margin: 0 auto; padding: 48px 20px 64px; }
h1 { font-size: 34px; line-height: 1.15; margin: 0 0 8px; letter-spacing: -0.02em; }
.site { color: var(--soft); margin: 0 0 32px; }
ol { padding-left: 24px; margin: 0 0 28px; }
li { margin: 0 0 18px; padding-left: 4px; }
kbd { font: 600 14px ui-monospace, Menlo, Consolas, monospace; border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 6px; padding: 1px 7px; background: var(--card); }
code { font: 15px ui-monospace, Menlo, Consolas, monospace; }
.drag { display: inline-block; margin-top: 10px; padding: 12px 26px; border-radius: 999px; background: var(--accent); color: var(--on-accent); font-weight: 700; font-size: 19px; text-decoration: none; cursor: grab; }
.drag:focus-visible, button:focus-visible, summary:focus-visible { outline: 3px solid var(--fg); outline-offset: 3px; }
#said { min-height: 1.5em; color: var(--accent); font-weight: 600; margin: 8px 0 0; }
.note { color: var(--soft); margin: 0 0 12px; }
details { border-top: 1px solid var(--line); margin-top: 32px; padding-top: 16px; }
summary { cursor: pointer; font-weight: 600; }
textarea { width: 100%; height: 96px; margin: 12px 0 8px; font: 12px ui-monospace, Menlo, Consolas, monospace; background: var(--card); color: var(--fg); border: 1px solid var(--line); border-radius: 8px; padding: 8px; }
button { font: inherit; font-weight: 600; padding: 8px 18px; border-radius: 8px; border: 1px solid var(--line); background: var(--card); color: var(--fg); cursor: pointer; }
</style>
</head>
<body>
<main>
<h1>Add the easel bookmark</h1>
<p class="site">For __SITE__ in Chrome or Edge.</p>
<ol>
<li>Show the bookmarks bar, which Edge calls the favourites bar: press <kbd>__BAR__</kbd>.</li>
<li>Drag this button to the bookmarks bar:<br><a class="drag" id="bookmark" href="__ADDRESS__">easel</a><p id="said" role="status"></p></li>
<li>To update your notes, run <code>__RUN__</code> with your unit codes in a terminal. Then click the bookmark on any page of __SITE__.</li>
</ol>
<p class="note">When marked feedback is due, the browser opens Canvas's document viewer. Click the bookmark once more on that page.</p>
<p class="note">easel keeps no Canvas sign-in for bookmark runs. It reads Canvas through your own browser.</p>
<details>
<summary>Add it by hand</summary>
<ol>
<li>Copy the address below.</li>
<li>Open the bookmark manager: press <kbd>__MANAGER__</kbd>.</li>
<li>Click the menu with three dots, then click Add new bookmark.</li>
<li>Type <code>easel</code> as the name. Paste the address as the URL. Click Save.</li>
</ol>
<textarea id="address" readonly aria-label="The bookmark address">__ADDRESS__</textarea>
<button id="copy" type="button">Copy the address</button>
</details>
</main>
<script>
const said = document.getElementById("said");
document.getElementById("bookmark").addEventListener("click", (e) => {
  e.preventDefault();
  said.textContent = "Drag the button to the bookmarks bar. A click on this page does nothing.";
});
document.getElementById("copy").addEventListener("click", async () => {
  const box = document.getElementById("address");
  try { await navigator.clipboard.writeText(box.value); } catch (e) { box.select(); document.execCommand("copy"); }
  document.getElementById("copy").textContent = "Copied";
});
</script>
</body>
</html>
"""


def bookmark_page():
    address = html.escape(bookmark_address(), quote=True)
    return (BOOKMARK_PAGE.replace("__ADDRESS__", address).replace("__SITE__", html.escape(ORIGIN))
            .replace("__RUN__", html.escape(self_command("run"))).replace("__BAR__", keys("⌘ Shift B", "Ctrl Shift B"))
            .replace("__MANAGER__", keys("⌘ Option B", "Ctrl Shift O")))


def open_in_chrome(page: Path):
    """Open one of easel's pages in the student's everyday Chrome. True when the open command started."""
    exe = find_chrome()
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if sys.platform == "darwin":
            app = exe.parents[2] if exe and exe.parent.name == "MacOS" and exe.parents[2].suffix == ".app" else None
            subprocess.run(["open", "-a", str(app), str(page)] if app else ["open", str(page)], timeout=30, **quiet)
            return True
        if exe:
            # Chrome hands the page to the window that is already open, or starts the everyday Chrome.
            kw = dict(creationflags=0x00000008 | 0x00000200) if os.name == "nt" else dict(start_new_session=True)
            subprocess.Popen([str(exe), page.as_uri()], **quiet, **kw)
            return True
        import webbrowser
        return webbrowser.open(page.as_uri())
    except (OSError, subprocess.SubprocessError):
        return False


def cmd_bookmark(args):
    """Switch this computer to the bookmark, and show how to add it (Q29). easel's saved sign-in stays as it is."""
    ask = interactive(args)
    cfg = load_config()
    canvas = args.canvas or cfg.get("canvas")
    if not canvas:
        if not ask:
            say("CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run bookmark again with --canvas.")
            return 2
        canvas = ask_canvas()
    set_origin(canvas)
    cfg.update(canvas=ORIGIN, bookmark=True)
    save_config(cfg)
    page = STATE / "bookmark.html"
    write_text(page, bookmark_page())
    opened = ask and open_in_chrome(page)
    lines = [
        f"easel uses the bookmark from now on, for {ORIGIN}. easel keeps no Canvas sign-in for bookmark runs.",
        "Add the bookmark to Chrome or Edge once:",
        f"1. Show the bookmarks bar, which Edge calls the favourites bar: press {keys('Cmd+Shift+B', 'Ctrl+Shift+B')}.",
        f"2. Drag the easel button to the bookmarks bar, from the page {'that opened' if opened else 'below'}: {page.as_uri()}",
        f"3. To update your notes, run {self_command('run')} with your unit codes, then click the bookmark on any Canvas page.",
        "When marked feedback is due, click the bookmark once more, on the document viewer page.",
    ]
    if not ask:
        lines[0] = "BOOKMARK_ADD: " + lines[0] + " Ask the student to open the page below in Chrome or Edge and follow the steps."
    if (chrome_profile() / "Default").is_dir():
        lines.append(f"easel's saved sign-in stays in {short_path(chrome_profile())}. To use it again, run {self_command('signin')}.")
    else:
        lines.append(f"To use a saved sign-in instead, run {self_command('signin')}.")
    say("\n".join(lines))
    return 0


SCALE_EXAMPLE = "7:85,6:75,5:65,4:50,3:40,2:25,1:0"
SCALES = [("1 to 7", SCALE_EXAMPLE), ("HD to F", "HD:85,D:75,C:65,P:50,F:0"), ("A to F", "A:90,B:80,C:70,D:60,F:0")]


def parse_scale(text):
    """Grade names with their lowest percentage, highest first. An empty list when the text is not a scale."""
    pairs = []
    for part in (text or "").split(","):
        if ":" not in part:
            continue
        name, v = part.rsplit(":", 1)
        try:
            v = float(v)
        except ValueError:
            return []
        pairs.append([name.strip(), v / 100 if v > 1 else v])
    return pairs


def save_scale(pairs, title=None):
    cfg = load_config()
    cfg.setdefault("hosts", {}).setdefault(host_of(ORIGIN), {})["scale"] = pairs
    if title:
        cfg["hosts"][host_of(ORIGIN)]["scale_title"] = title
    save_config(cfg)
    return f"Saved the grade scale for {host_of(ORIGIN)}: " + ", ".join(f"{n} from {pct(v)}" for n, v in pairs)


def cmd_scale(args):
    set_origin(args.canvas)
    pairs = parse_scale(args.set)
    if not pairs:
        raise SystemExit(f'Give the scale as names and minimum percentages, for example: --set "{SCALE_EXAMPLE}"')
    print(save_scale(pairs, args.title))


def ask_scale(codes, root):
    """Canvas showed no grade scale. Ask in the terminal, then write the Grades notes again (owner, 2026-10-19)."""
    say(f"Canvas shows no grade scale for {host_of(ORIGIN)}, so the Grades notes cannot show the mark you need for each grade.")
    for i, (name, text) in enumerate(SCALES, 1):
        say(f"  {i}. {name}: " + ", ".join(f"{n} from {pct(v)}" for n, v in parse_scale(text)))
    say(f"  4. Type your own, as names and lowest percentages, for example {SCALE_EXAMPLE}")
    for _ in range(3):
        typed = ask_line("Your university's grade scale, 1 to 4 or your own [Enter skips]: ")
        if not typed:
            say(f"No scale saved. To add one later, run: {self_command('scale')} --canvas {ORIGIN} --set \"{SCALE_EXAMPLE}\"")
            return
        pairs = parse_scale(SCALES[int(typed) - 1][1] if typed in ("1", "2", "3") else typed)
        if pairs:
            say(save_scale(pairs))
            say(refresh_units(codes, Path(root)))
            say("The Grades notes now show the mark you need for each grade.")
            return
        say(f"That is not a scale. Type 1, 2 or 3, or a scale such as {SCALE_EXAMPLE}.")


def cmd_rebuild(args):
    bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
    tgt = Path(args.target).resolve()
    u = Unit(bundle["unit"], tgt if tgt.exists() else None, tgt.parent)
    u.feedback_asg = set()
    if not tgt.exists():
        tgt.mkdir(parents=True)
        u.target = tgt
    u.tidy, u.reset_edited = args.tidy, args.reset_edited
    set_origin(args.canvas or u.old.get("canvas") or bundle.get("origin"), [u])
    need, _ = plan_unit(u, bundle)
    for fid in need:
        u.failed[fid] = "offline"
    u.viewer_keys = []
    finalize(u)
    print(u.report)
    print(f"(offline rebuild: {len(need)} files would have been downloaded)")


def cmd_refresh(args):
    """Rewrite notes from the last Canvas data on this computer, with no browser. For --reset-edited and a new grade scale."""
    cfg = load_config()
    root = Path(args.root).expanduser().resolve() if args.root else Path(cfg.get("root") or ".").resolve()
    claim_folder(root)
    print(refresh_units(args.units, root, args.reset_edited))


def refresh_units(codes, root: Path, reset_edited=False):
    cfg = load_config()
    lines = []
    for code in codes:
        tgt = find_target(root, code, host_of(cfg.get("canvas") or ""))
        u = Unit(code, tgt, root) if tgt else None
        set_origin(cfg.get("canvas") or (u.old.get("canvas") if u else None), [u] if u else [])
        bundle = last_bundle(code)
        if not bundle or not tgt:
            lines.append(f"{code.upper()}: no earlier run found under {root} for {host_of(ORIGIN)}; run start instead")
            continue
        u.reset_edited = reset_edited
        need, _ = plan_unit(u, bundle)
        for fid in need:
            u.failed[fid] = "not downloaded yet"
        u.viewer_keys = []
        finalize(u)
        extra = f"; replaced {len(u.result.get('reset', []))} edited note(s), copies in .easel/backups" if u.result.get("reset") else ""
        lines.append(f"{u.code}: notes rewritten from the last Canvas data ({len(u.result.get('written', []))} changed{extra})")
    return "\n".join(lines)


# ---------------------------------------------------------------- easel's own Chrome (Q27)
# `run` does the whole update with no agent and no click: the helper, a hidden Chrome on easel's own profile, the
# browser script, the feedback step and the summary. The student signs in once, in a Chrome window that easel opens.
# easel never opens or reads the student's everyday Chrome profile.

CHROME_PREFS = {
    # No password or form saving in easel's profile. The sign-in lives in Chrome's encrypted cookies.
    "credentials_enable_service": False,
    "profile": {"password_manager_enabled": False},
    "autofill": {"profile_enabled": False, "credit_card_enabled": False},
    "session": {"restore_on_startup": 1},
}
CHROME_CACHE = 64 * 1024 * 1024     # Q8: with no limit, the cache held 845 MB after 25 runs
SIGNIN_MINUTES = 10
SELF_JS = ("(async()=>{try{const r=await fetch('/api/v1/users/self',{credentials:'same-origin',"
           "headers:{Accept:'application/json'}});return r.status}catch(e){return 0}})()")
# Agents whose shell can look like a terminal. An agent gets SIGNIN_NEEDED and the NEEDED lines, and no window opens.
# Q34: Antigravity CLI gives its commands a terminal outside its sandbox and sets ANTIGRAVITY_AGENT=1.
AGENT_ENV = ("CLAUDECODE", "GEMINI_CLI", "CODEX_SANDBOX", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT")


class ChromeGone(Exception):
    pass


def chrome_profile(exe=None):
    """easel's own profile. Chrome and Edge cannot read each other's sign-ins, so each has a folder."""
    return STATE / ("edge" if is_edge(exe or find_chrome()) else "chrome")


def say(text):
    # Windows PowerShell 5.1 reads captured output in the computer's old code page, where "…" shows as "ΓÇª" (Q38).
    if os.name == "nt" and not sys.stdout.isatty():
        text = text.replace("…", "...")
    try:
        print(text, flush=True)
    except OSError:
        pass        # the terminal closed: the run still ends cleanly


def as_typed(name):
    """A command name as the student types it. PowerShell takes a quoted path at the start of a line for text, and
    cmd.exe refuses PowerShell's own "&". Both run cmd /c "path"."""
    if " " not in name or name.startswith('"'):
        return name
    return f'cmd /c "{name}"' if name.lower().endswith(".cmd") else f'"{name}"'


def self_command(sub):
    """The command that the student types for an easel subcommand. Q30's launcher sets EASEL_COMMAND to `easel`,
    and the launcher runs an update with the unit codes alone."""
    name = os.environ.get("EASEL_COMMAND")
    if name:
        return as_typed(name) if sub == "run" else f"{as_typed(name)} {sub}"
    return f'"{sys.executable}" "{HERE / "easel.py"}" {sub}'


def interactive(args):
    """True when a student typed the command in a terminal and can answer it there. The launcher sets EASEL_TERMINAL
    when its shell sees a terminal, as in Git Bash's window, where a Windows Python sees pipes."""
    if getattr(args, "agent", False) or any(os.environ.get(k) for k in AGENT_ENV):
        return False
    if os.environ.get("EASEL_TERMINAL"):
        return True
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


# Q31: Codex runs an agent's commands in a sandbox unless the student gives it full access. The sandbox blocks the
# network and Chrome, and refuses writes outside the agent's folder. Codex and Claude Code set a variable only inside
# the sandbox. Antigravity CLI sets none, and macOS itself says which programs are in one.
SANDBOX_ENV = ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "SANDBOX_RUNTIME")


def in_sandbox():
    if any(os.environ.get(k) for k in SANDBOX_ENV):
        return True
    if sys.platform != "darwin":
        return False
    try:
        import ctypes
        return ctypes.CDLL("/usr/lib/system/libsystem_sandbox.dylib").sandbox_check(os.getpid(), None, 0) == 1
    except (OSError, AttributeError):
        return False


def sandboxed(why, read_nothing=True):
    """The line for an agent whose sandbox stops easel. The agent runs the command again outside the sandbox,
    after the student approves."""
    return (f"SANDBOXED: {why} easel needs its browser, the network and its folder {short_path(STATE)}. "
            + ("Nothing was read. " if read_nothing else "")
            + "Run the same command again outside the sandbox, with the user's approval.")


def browser_places():
    """Where this computer can hold Chrome, and where it can hold Edge."""
    if sys.platform == "darwin":
        apps = (Path("/Applications"), Path.home() / "Applications")
        return ([base / f"{name}.app" / "Contents" / "MacOS" / name for base in apps] for name in ("Google Chrome", "Microsoft Edge"))
    if os.name == "nt":
        # A 32-bit Python sees C:\Program Files (x86) as PROGRAMFILES. ProgramW6432 names the 64-bit folder (5.1.0).
        tops = [Path(os.environ[v]) for v in ("PROGRAMFILES", "ProgramW6432", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(v)]
        return [t / "Google" / "Chrome" / "Application" / "chrome.exe" for t in tops], [t / "Microsoft" / "Edge" / "Application" / "msedge.exe" for t in tops]
    on_path = lambda *names: [Path(p) for p in map(shutil.which, names) if p]
    return (on_path("google-chrome", "google-chrome-stable") + [Path("/opt/google/chrome/chrome")],
            on_path("microsoft-edge", "microsoft-edge-stable") + [Path("/opt/microsoft/msedge/msedge")])


def find_chrome():
    """The browser that easel opens: Google Chrome, or Microsoft Edge without Chrome (Q64). Both have Chrome's engine.
    None: this computer has neither. EASEL_CHROME names another program, for tests."""
    own = os.environ.get("EASEL_CHROME")
    if own:
        return Path(own) if Path(own).is_file() else None
    chrome, edge = browser_places()
    # A student who signed in with Edge stays there when Chrome comes later, and signs in no second time.
    signed_in = lambda name: (STATE / name / "Default").is_dir()
    places = edge + chrome if signed_in("edge") and not signed_in("chrome") else chrome + edge
    return next((p for p in places if p.is_file()), None)


def is_edge(exe):
    return bool(exe) and "edge" in Path(exe).name.lower()


def chrome_version(exe: Path):
    """Chrome's version, such as 155.0.8059.84, or "" when it cannot be read. Read from files where possible:
    on Windows, `chrome.exe --version` opens a window."""
    try:
        if sys.platform == "darwin" and exe.parent.name == "MacOS":
            import plistlib
            with open(exe.parents[1] / "Info.plist", "rb") as f:
                return str(plistlib.load(f).get("CFBundleShortVersionString") or "")
        if os.name == "nt":
            found = [d.name for d in exe.parent.iterdir() if d.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", d.name)]
            return max(found, key=lambda v: tuple(int(x) for x in v.split("."))) if found else ""
        out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"\d+\.\d+\.\d+\.\d+", out)
        return m.group(0) if m else ""
    except Exception:
        return ""


def user_agent(version, platform=None, edge=False):
    """The user agent of a visible Chrome or Edge of this version. A hidden Chrome names itself HeadlessChrome (Q18)."""
    major = version.split(".")[0] if version[:1].isdigit() else ""
    if not major:
        return None
    platform = platform or sys.platform
    system = ("Macintosh; Intel Mac OS X 10_15_7" if platform == "darwin" else
              "Windows NT 10.0; Win64; x64" if platform.startswith("win") else "X11; Linux x86_64")
    return f"Mozilla/5.0 ({system}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36" + (f" Edg/{major}.0.0.0" if edge else "")


def linux_password_store():
    """The Chrome password store of this Linux desktop's keyring, or None when no keyring answers.

    Without a keyring, Chromium keeps its keys in a store that its documentation calls plain text (Q8 requirement 10).
    easel then keeps no sign-in (owner, 2026-10-19)."""
    names = ""
    for tool in (["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus"],
                 ["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus", "--method"]):
        for method in ("org.freedesktop.DBus.ListNames", "org.freedesktop.DBus.ListActivatableNames"):
            try:
                names += subprocess.run(tool + [method], capture_output=True, text=True, timeout=5).stdout
            except (OSError, subprocess.SubprocessError):
                pass
        if names:
            break
    found = set(re.findall(r"[\"']([\w.-]+)[\"']", names))
    if "org.freedesktop.secrets" in found:
        return "gnome-libsecret"
    if "org.kde.kwalletd6" in found:
        return "kwallet6"
    if "org.kde.kwalletd5" in found:
        return "kwallet5"
    return None


def windows_parent_death(proc):
    """Windows ends Chrome with easel, also after a forced stop or a closed terminal window (Q38). A hidden Chrome that
    stayed would hold easel's profile, and each later run would stop. The job ends its programs when its last handle
    closes, and this program holds the only one. Returns the handle, or None when Windows refuses the job."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
    k.SetInformationJobObject.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    k.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    info = job_limits(0x2000 | 0x0800)          # KILL_ON_JOB_CLOSE, and BREAKAWAY_OK for Chrome's own updater
    if k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and k.AssignProcessToJobObject(job, int(proc._handle)):
        return job
    k.CloseHandle(job)
    return None


def job_limits(flags):
    """Windows' JOBOBJECT_EXTENDED_LIMIT_INFORMATION with these limit flags."""
    import ctypes
    n32, n64, size = ctypes.c_uint32, ctypes.c_int64, ctypes.c_size_t

    class Limits(ctypes.Structure):
        _fields_ = [("process_time", n64), ("job_time", n64), ("flags", n32), ("min_set", size), ("max_set", size), ("processes", n32),
                    ("affinity", size), ("priority", n32), ("scheduling", n32), ("io", ctypes.c_uint64 * 6),
                    ("process_memory", size), ("job_memory", size), ("peak_process", size), ("peak_job", size)]
    return Limits(flags=flags)


def linux_parent_death():
    """Return a call for a new child program on Linux: the system ends the child when easel ends, also after a forced
    stop. Chrome 158 can hang when its pipe closes while it restores its last session, and it then ignores SIGTERM
    (2026-12-22). SIGKILL closed it 24 of 24 times. Other systems have no such call. On macOS, end_stray_chrome does it."""
    if not sys.platform.startswith("linux"):
        return lambda: None
    import ctypes
    import signal
    try:
        prctl = ctypes.CDLL(None).prctl
    except (OSError, AttributeError):
        return lambda: None
    return lambda: prctl(1, int(signal.SIGKILL), 0, 0, 0)        # 1 is PR_SET_PDEATHSIG


class Chrome:
    """Google Chrome on easel's own profile, controlled over the DevTools pipe.

    The pipe opens no network port, so no other program on this computer can reach this Chrome (Q8)."""

    def __init__(self, exe, profile, visible=False, extra=()):
        args = [str(exe), "--remote-debugging-pipe", "--user-data-dir=" + str(profile), "--no-first-run",
                "--no-default-browser-check", "--disable-sync", "--restore-last-session", "--disk-cache-size=%d" % CHROME_CACHE]
        if not visible:
            args.append("--headless")
            ua = user_agent(chrome_version(Path(exe)), edge=is_edge(exe))
            if ua:
                args.append("--user-agent=" + ua)
        args += list(extra)
        args.append("about:blank")
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if os.name == "nt":
                # Windows passes the pipe as two handles (Chromium's --remote-debugging-io-pipes). Untested until Q28.
                import msvcrt
                hin, hout = msvcrt.get_osfhandle(to_r), msvcrt.get_osfhandle(from_w)
                os.set_handle_inheritable(hin, True)
                os.set_handle_inheritable(hout, True)
                si = subprocess.STARTUPINFO()
                si.lpAttributeList = {"handle_list": [hin, hout]}
                args.insert(2, "--remote-debugging-io-pipes=%d,%d" % (hin, hout))
                # Its own process group: Ctrl-C reaches easel, and easel closes Chrome.
                self.proc = subprocess.Popen(args, startupinfo=si, close_fds=True, creationflags=0x00000200, **quiet)
                self.job = windows_parent_death(self.proc)
            else:
                import fcntl
                die_with_parent = linux_parent_death()

                def child():
                    die_with_parent()
                    a = fcntl.fcntl(to_r, fcntl.F_DUPFD, 10)
                    b = fcntl.fcntl(from_w, fcntl.F_DUPFD, 10)
                    os.dup2(a, 3)
                    os.dup2(b, 4)
                # Its own session: Ctrl-C reaches easel, and easel closes Chrome.
                self.proc = subprocess.Popen(args, preexec_fn=child, pass_fds=(3, 4), start_new_session=True, **quiet)
        except BaseException:
            for fd in (to_r, to_w, from_r, from_w):
                os.close(fd)
            raise
        os.close(to_r)
        os.close(from_w)
        self.wfd, self.rfd = to_w, from_r
        self.next_id = 0
        self.replies = {}
        self.listeners = []
        self.gone = False
        self.closed = False
        self.cv = threading.Condition()
        self.write_lock = threading.Lock()
        # Read Chrome's messages all the time. Chrome stops reading commands while its own messages wait (Q8).
        self.reader = threading.Thread(target=self._reader, daemon=True)
        self.reader.start()

    def _reader(self):
        buf = b""
        while True:
            try:
                data = os.read(self.rfd, 1 << 20)
            except OSError:
                data = b""
            if not data:
                with self.cv:
                    self.gone = True
                    self.cv.notify_all()
                return
            buf += data
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if "id" in msg:
                    with self.cv:
                        self.replies[msg["id"]] = msg
                        self.cv.notify_all()
                else:
                    for f in list(self.listeners):
                        try:
                            f(msg)
                        except Exception:
                            pass

    def call(self, method, params=None, session=None, timeout=30):
        with self.cv:
            if self.gone:
                raise ChromeGone("Chrome closed")
            self.next_id += 1
            mid = self.next_id
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        data = json.dumps(msg).encode("utf-8") + b"\0"
        try:
            with self.write_lock:
                while data:
                    data = data[os.write(self.wfd, data):]
        except OSError:
            raise ChromeGone("Chrome closed")
        deadline = time.time() + timeout
        with self.cv:
            while mid not in self.replies:
                if self.gone:
                    raise ChromeGone("Chrome closed")
                left = deadline - time.time()
                if left <= 0:
                    raise TimeoutError(method + " got no answer from Chrome")
                self.cv.wait(left)
            reply = self.replies.pop(mid)
        if "error" in reply:
            raise RuntimeError("%s: %s" % (method, reply["error"].get("message")))
        return reply.get("result", {})

    def wait(self, seconds):
        """Wait, and raise ChromeGone if Chrome ends meanwhile."""
        deadline = time.time() + seconds
        with self.cv:
            while not self.gone and time.time() < deadline:
                self.cv.wait(max(0.0, deadline - time.time()))
            if self.gone:
                raise ChromeGone("Chrome closed")

    def close(self):
        """Close Chrome, and end it if it does not close within 30 s."""
        if self.closed:
            return
        self.closed = True
        try:
            if not self.gone:
                self.call("Browser.close", timeout=10)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        # On Windows, closing the read end waits while the reader thread still reads it (Q28 review).
        # The read ends when Chrome has ended. If it has not ended, the program exits with the pipe open.
        self.reader.join(timeout=10)
        for fd in (self.wfd,) + (() if self.reader.is_alive() else (self.rfd,)):
            try:
                os.close(fd)
            except OSError:
                pass


class Tab:
    """The one Chrome page that easel uses."""

    def __init__(self, chrome):
        self.chrome = chrome
        pages = [t for t in chrome.call("Target.getTargets")["targetInfos"] if t["type"] == "page"]
        self.target = pages[0]["targetId"] if pages else chrome.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        self.session = chrome.call("Target.attachToTarget", {"targetId": self.target, "flatten": True})["sessionId"]

    def go(self, url):
        """Open an address. Returns Chrome's error text when the address could not be opened, else None."""
        return self.chrome.call("Page.navigate", {"url": url}, session=self.session, timeout=60).get("errorText") or None

    def js(self, expression, timeout=60):
        r = self.chrome.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True},
                             session=self.session, timeout=timeout)
        if "exceptionDetails" in r:
            raise RuntimeError("page script failed: " + str(r["exceptionDetails"].get("text"))[:200])
        return r.get("result", {}).get("value")

    def where(self):
        """The page's address and load state, or None while it changes."""
        try:
            return json.loads(self.js("JSON.stringify([location.href, document.readyState])", timeout=10))
        except (RuntimeError, TimeoutError, TypeError, ValueError):
            return None

    def wait_for(self, test, seconds):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.chrome.wait(0.5)
            w = self.where()
            if test(w):
                return w
        return None

    def is_open(self):
        """False when the student closed the window."""
        try:
            return any(t["targetId"] == self.target for t in self.chrome.call("Target.getTargets", timeout=10)["targetInfos"])
        except (RuntimeError, TimeoutError):
            return False

    def tidy(self):
        """Leave one blank page, so the next start reopens no Canvas page."""
        try:
            self.go("about:blank")
            for t in self.chrome.call("Target.getTargets")["targetInfos"]:
                if t["type"] == "page" and t["targetId"] != self.target:
                    self.chrome.call("Target.closeTarget", {"targetId": t["targetId"]})
        except Exception:
            pass


class RunLock:
    """One `run` or `signin` at a time on this computer. Chrome lets one program use a profile, two bookmark runs
    would wait for one click, and a second run is refused (owner, 2026-10-19). The lock ends with the program that
    holds it, also after a crash."""

    def __init__(self, path=None):
        self.path = path
        self.f = None

    def take(self):
        path = self.path or STATE / "chrome.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.f = f
        return True

    def release(self):
        if self.f is None:
            return
        if os.name == "nt":
            try:
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        self.f.close()
        self.f = None


BUSY = "BUSY: another easel run is going on this computer. Nothing was read. Run easel again when it has finished."


# Q54: the helper holds one lock for each unit that it writes. `run` and `start` can then never write one unit at once.
def unit_lock(root, code):
    key = hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8") + b"|" + code.upper().encode("utf-8")).hexdigest()[:20]
    return STATE / "locks" / f"{key}.lock"


def lock_units(root, codes, run_id, own_program=False):
    """Lock every unit, or none. Returns the locks, or None when another helper holds one of them."""
    locks = []
    for code in sorted({c.upper() for c in codes}):
        lock = RunLock(unit_lock(root, code))
        if not lock.take():
            for x in locks:
                x.release()
            return None
        locks.append(lock)
        write_text(lock.path.with_suffix(".json"), json.dumps({"run": run_id, "pid": os.getpid(), "own_program": own_program}))
    return locks


def unit_is_busy(root, codes):
    """Is another helper writing one of these units? A helper from `start` that no Canvas tab ever reached wrote nothing.
    It ends here, so that an agent can start again at once."""
    for code in codes:
        path = unit_lock(root, code)
        deadline, asked = time.time() + 5, False
        while True:
            lock = RunLock(path)
            if lock.take():
                lock.release()
                break
            try:
                held = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
                waiting = held["own_program"] and Run(held["run"]).status().get("state") == "waiting"
            except (OSError, ValueError, KeyError):
                held, waiting = {}, False
            if (not waiting and not asked) or time.time() > deadline:
                return True
            if not asked:
                asked = True
                import signal
                try:
                    os.kill(held["pid"], signal.SIGTERM)
                except OSError:
                    pass
            time.sleep(0.1)
    return False


def end_stray_chrome(profile: Path):
    """End a Chrome that an earlier easel run left open on its profile. A new Chrome on that profile would hand its
    work to the old one and stop. Only easel uses the profile, and this run holds the lock. macOS and Linux only."""
    if os.name == "nt":
        return
    try:
        pid = int(os.readlink(str(profile / "SingletonLock")).rsplit("-", 1)[1])
        cmd = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return
    if "--user-data-dir=" + str(profile) not in cmd:
        return
    import signal
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except OSError:
            return
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.1)


def make_profile(profile: Path):
    """easel's own Chrome profile. Chrome encrypts its cookies with its key in the system keychain."""
    prefs = profile / "Default" / "Preferences"
    if not prefs.exists():
        write_text(prefs, json.dumps(CHROME_PREFS))
    if os.name != "nt":
        profile.chmod(0o700)


def chrome_or_stop():
    """Chrome or Edge and its extra settings, or a stop with a line that says why."""
    exe = find_chrome()
    if not exe:
        say("CHROME_NEEDED: easel opens Canvas in Google Chrome or Microsoft Edge, and this computer has neither. "
            "Install Chrome from https://www.google.com/chrome/, then run easel again. Nothing was read.")
        sys.exit(2)
    extra = []
    if sys.platform.startswith("linux"):
        store = linux_password_store()
        if not store:
            say("NO_KEYRING: this computer has no desktop keyring, so easel keeps no Canvas sign-in here. Nothing was read. "
                f"Use easel's bookmark instead: {self_command('bookmark')} shows how to add it.")
            sys.exit(2)
        extra.append("--password-store=" + store)
    return exe, extra


def on_canvas(where):
    """True when the page is a loaded Canvas page of this run's site, other than the sign-in page."""
    if not where or where[1] != "complete":
        return False
    u, o = urllib.parse.urlsplit(where[0]), urllib.parse.urlsplit(ORIGIN)
    return u.scheme == o.scheme and u.netloc.lower() == o.netloc.lower() and not u.path.startswith("/login")


def grant_helper(chrome):
    """A hidden Chrome cannot show Chrome's "Apps on device" box. Allow the Canvas site to reach the helper (Q8)."""
    for name in ("loopback-network", "local-network-access"):
        try:
            chrome.call("Browser.setPermission", {"permission": {"name": name}, "setting": "granted", "origin": ORIGIN})
        except RuntimeError:
            pass


def canvas_state(tab, seconds=60):
    """Open Canvas. Returns "in" when easel's sign-in works, "out" when a sign-in page waits for the student,
    or what went wrong. A sign-in that the university renews with no page for the student counts as "in" (Q8 t13)."""
    err = tab.go(ORIGIN + "/")
    if err and err != "net::ERR_ABORTED":
        return f"The browser could not open {ORIGIN} ({err})"
    t0 = time.time()
    last, since = None, time.time()
    while time.time() - t0 < seconds:
        tab.chrome.wait(0.5)
        w = tab.where()
        if w != last:
            last, since = w, time.time()
        if on_canvas(w):
            status = tab.js(SELF_JS)
            if status == 200:
                return "in"
            if status in (401, 403):
                return "out"
            return f"Canvas answered HTTP {status}" if status else "Canvas did not answer"
        if w and w[0].startswith("chrome-error:"):
            return f"The browser could not open {ORIGIN}"
        if w and w[1] == "complete" and time.time() - since > 8:
            return "out"
    return f"Canvas did not open within {seconds} s"


def cancel_line(text):
    """A cancel message. After Ctrl-C, cmd.exe asks about easel.cmd once Python ends, so the student knows the answer."""
    if os.environ.get("EASEL_BATCH"):
        return text + ' If Windows asks "Terminate batch job (Y/N)?", type Y.'
    return text


def no_signin_line():
    return f"To use easel with no saved sign-in, run {self_command('bookmark')}."


def signin_guide():
    """What the student reads before the sign-in window opens (5.1.0)."""
    return (f"A browser window opens on Canvas at {host_of(ORIGIN)}. Sign in there with your university account. "
            "If the page offers another account, such as a school, work or government account, "
            "choose \"Use another account\" and type your university email. "
            "easel carries on by itself when Canvas opens.")


# Microsoft's sign-in hosts. An AADSTS code on their page names a sign-in error.
MS_LOGIN_HOSTS = ("login.microsoftonline.com", "login.microsoft.com", "login.live.com", "account.live.com")
WRONG_ACCOUNT = ("The sign-in page shows a Microsoft error. Windows or the browser often offers an account from another "
                 "organisation, such as an old school or government account. In that window, choose \"Sign out\" "
                 "or \"Use another account\", then sign in with your university email. "
                 "If that does not work, close the window: easel then offers the bookmark, which uses your everyday browser.")


def sign_in_error(tab, w):
    """True when the sign-in window shows a Microsoft sign-in error, such as AADSTS50020 for an account of another
    organisation (owner, 2026-11-05: Windows students saw a Queensland Government sign-in after their QUT email)."""
    if not w or w[1] != "complete":
        return False
    host = (urllib.parse.urlsplit(w[0]).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in MS_LOGIN_HOSTS):
        return False
    try:
        text = tab.js("(document.body && document.body.innerText || '').slice(0, 6000)", timeout=10) or ""
    except (RuntimeError, TimeoutError):
        return False
    return bool(re.search(r"\bAADSTS\d{5,}", str(text)))


def signin_window(exe, profile, extra=(), minutes=SIGNIN_MINUTES):
    """Open a Chrome window on easel's profile at Canvas, for the student's sign-in. True when Canvas answers as signed in.
    easel types nothing into the sign-in page."""
    say(signin_guide())
    try:
        chrome = Chrome(exe, profile, visible=True, extra=extra)
    except OSError as e:
        say(f"The browser did not start ({e.__class__.__name__}: {e}). Nothing was read. " + no_signin_line())
        return False
    try:
        tab = Tab(chrome)
        tab.go(ORIGIN + "/")
        try:
            chrome.call("Page.bringToFront", session=tab.session)
        except RuntimeError:
            pass
        deadline = time.time() + minutes * 60
        warned = False
        while time.time() < deadline:
            chrome.wait(2)
            w = tab.where()
            if not warned and sign_in_error(tab, w):
                warned = True
                say(WRONG_ACCOUNT)
            if on_canvas(w) and tab.js(SELF_JS) == 200:
                tab.tidy()
                write_text(STATE / "signin.json", json.dumps({"canvas": ORIGIN, "signed_in": datetime.now().astimezone().isoformat(timespec="seconds"),
                                                              "chrome": chrome_version(Path(exe))}, indent=1))
                say(f"Signed in to Canvas. easel keeps this sign-in in its own browser profile, {short_path(profile)}.")
                return True
            if w is None and not tab.is_open():
                say("The sign-in window closed before the sign-in finished. Nothing was read. " + no_signin_line())
                return False
        say(f"No sign-in after {minutes} minutes. The window closes now. Nothing was read. " + no_signin_line())
        return False
    except ChromeGone:
        say("The sign-in window closed before the sign-in finished. Nothing was read. " + no_signin_line())
        return False
    except (TimeoutError, RuntimeError):
        # A Chrome that a school or work policy manages can refuse easel's control (5.1.0).
        say("The browser did not answer easel, so easel cannot use its own window on this computer. "
            "A school or work setting on the computer can cause this. Nothing was read. " + no_signin_line())
        return False
    finally:
        chrome.close()


def signin_needed():
    say("SIGNIN_NEEDED: easel has no working Canvas sign-in on this computer. Nothing was read. "
        f"When the student is at the computer, run: {self_command('signin')}. Then run this command again. "
        f"For runs with no saved sign-in, the student runs {self_command('bookmark')} instead.")
    return 3


def open_canvas(exe, profile, extra, downloads):
    """A hidden Chrome on easel's profile with Canvas open. Returns the Chrome, its page and the sign-in state."""
    chrome = Chrome(exe, profile, extra=extra)
    try:
        grant_helper(chrome)
        # Nothing this Chrome saves goes to the student's own Downloads folder.
        chrome.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads), "eventsEnabled": True})
        tab = Tab(chrome)
        return chrome, tab, canvas_state(tab)
    except BaseException:
        chrome.close()
        raise


VIEWER_S = 840          # how long a run collects marked documents. The helper waits longer for the file that holds them.


def viewer_page(chrome, tab, js, folder, run_ref, doc, until):
    """One marked document, open as a page of its own: its annotations and marked-up PDF, as viewer.js reports them.
    viewer.js names its file after `run_ref`, so each document needs a `run_ref` of its own."""
    one = json.dumps({"run": run_ref, "docs": [doc]})
    f = folder / f"easel-feedback-{run_ref}.json"
    tab.go("about:blank")
    tab.go(doc["url"] + "#easel=" + urllib.parse.quote(one))
    tab.wait_for(lambda w: bool(w) and "canvadocs" in urllib.parse.urlsplit(w[0]).netloc and w[1] == "complete", 60)
    r = None
    for _ in range(20):
        try:
            r = tab.js(js)
        except RuntimeError as e:
            r = "ERROR " + str(e)
        if r and not str(r).startswith("NOT_READY"):
            break
        chrome.wait(1.5)
    if not str(r).startswith(("STARTED", "RUNNING")):
        return {"key": doc.get("key"), "status": "the document viewer did not open"}
    deadline = min(time.time() + 240, until)
    while time.time() < deadline:
        chrome.wait(0.5)
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue            # not saved yet, or Chrome is still writing it
        remove_file(f)
        got = dict((data.get("results") or [{}])[0])
        got["key"] = doc.get("key")
        return got
    return {"key": doc.get("key"), "status": "the document viewer saved nothing"}


def viewer_pages(chrome, tab, run, downloads, feedback):
    """Collect annotated feedback with each marked document open as a page of its own. Frames would need third-party
    cookies (Q8 t1, t2). The results go into the one file that the helper waits for."""
    w = tab.wait_for(lambda w: bool(w) and "#easel=" in w[0], 60)
    if not w:
        return
    try:
        cfg = json.loads(urllib.parse.unquote(w[0].split("#easel=", 1)[1]))
    except ValueError:
        return
    js = (HERE / "viewer.js").read_text(encoding="utf-8")
    results, gone, until = [], None, time.time() + VIEWER_S
    for i, doc in enumerate(cfg.get("docs") or [], 1):
        # One document that goes wrong costs the student that document only (Q52). The next update tries it again.
        if gone or time.time() >= until:
            results.append({"key": doc.get("key"), "status": "Chrome closed" if gone else "easel ran out of time"})
            continue
        try:
            # One file name for each document. With one shared name, easel took each later file for the first one (Q50).
            results.append(viewer_page(chrome, tab, js, downloads, f"{cfg.get('run') or run.id}-{i}", doc, until))
        except (RuntimeError, TimeoutError):
            results.append({"key": doc.get("key"), "status": "the document viewer gave no answer"})
        except ChromeGone as e:
            gone = e
            results.append({"key": doc.get("key"), "status": "Chrome closed"})
    tmp = feedback / ".merged.tmp"
    write_text(tmp, json.dumps({"easel": "feedback", "run": run.id, "results": results}))
    os.replace(tmp, feedback / f"easel-feedback-{run.id}.json")
    if gone:
        raise gone


def serve_in_thread(sargs, box, stop, dirs):
    try:
        serve(sargs, ready=lambda srv: box.__setitem__("srv", srv), stop=stop, feedback_dirs=dirs)
    except Exception:
        box["error"] = traceback.format_exc()


def unit_steps(srv, read, written):
    """One line for each unit when its Canvas data arrives, and one when its notes are written (owner, 2026-10-19)."""
    for u in srv.units.values():
        if getattr(u, "need_n", None) is not None and u.code not in read:
            read.add(u.code)
            k = getattr(u, "need_n", 0)
            say(f"{u.code}: read" + (f", downloading {k} file{'s' if k != 1 else ''}." if k else "."))
        if (u.done or u.error) and u.code not in written and not getattr(u, "stopped", None):
            written.add(u.code)
            say(f"{u.code}: notes written." if u.done else f"{u.code}: failed.")


def watch_run(chrome, tab, run, box, helper, downloads, feedback):
    """Run the browser script in the hidden Chrome. Print one line per step (owner, 2026-10-19) until the helper finishes.
    Returns None when the helper finished, else why the run stopped."""
    deadline = time.time() + HELPER_START_S
    while "srv" not in box and helper.is_alive() and time.time() < deadline:
        time.sleep(0.1)
    srv = box.get("srv")
    if srv is None:
        return "the helper did not start"
    n = len(srv.units)
    say(f"Reading {n} unit{'s' if n != 1 else ''} from Canvas.")
    loader = loader_js(srv.port, run.id)
    res = str(tab.js(loader[len("await "):] if loader.startswith("await ") else loader))
    if not res.startswith(("PERMISSION_GRANTED", "PERMISSION_UNKNOWN")):
        return f"Canvas could not reach easel ({res[:120]})"
    t0 = time.time()
    read, written = set(), set()
    connected = viewer = False
    while helper.is_alive():
        chrome.wait(0.5)
        connected = connected or srv.connected
        if not connected and time.time() - t0 > 60:
            return "the Canvas page did not reach easel"
        unit_steps(srv, read, written)
        st = run.status()
        if st.get("state") == "login":
            return "Canvas asked for a new sign-in"
        if st.get("state") == "viewer" and not viewer:
            viewer = True
            k = st.get("viewer") or 0
            say(f"Collecting annotated feedback: {k} document{'s' if k != 1 else ''}.")
            viewer_pages(chrome, tab, run, downloads, feedback)
    return None


def offer_bookmark(args, root):
    """After a sign-in window closed with no sign-in, offer the bookmark in the terminal (5.1.0). The bookmark reads
    Canvas in the student's everyday Chrome, so a school or work account on the computer does not reach the sign-in.
    Returns the run's exit code, or 3 when the student says no."""
    import types
    typed = ask_line("Use the easel bookmark instead? It reads Canvas in your everyday browser, "
                     "where you may already be signed in. [Y/n]: ")
    if typed is None or typed.lower().startswith("n"):
        return 3
    cmd_bookmark(types.SimpleNamespace(canvas=ORIGIN, agent=False))
    if ask_line("Press Enter when the easel button is in the bookmarks bar: ") is None:
        return 3
    return bookmark_run(args, True, root)


def run_in_chrome(args, ask, exe, extra, root, units):
    import signal
    import types
    profile = chrome_profile(exe)
    if not (profile / "Default").is_dir():
        if not ask:
            return signin_needed()
        make_profile(profile)
        say("First run: easel signs in to Canvas once, in its own browser window, and keeps that sign-in for later runs. "
            "To keep no sign-in, close the window: easel then offers the bookmark.")
        if not signin_window(exe, profile, extra):
            return offer_bookmark(args, root)
    end_stray_chrome(profile)
    run = Run(getattr(args, "run", None) or new_run_id())
    downloads, feedback = run.dir / "downloads", run.dir / "feedback"
    downloads.mkdir(exist_ok=True)
    feedback.mkdir(exist_ok=True)
    stop = threading.Event()
    stop.reason = ""
    box, helper, chrome, tab = {}, None, None, None
    code, why = 0, None
    try:
        say("Opening Canvas in easel's own browser.")
        chrome, tab, state = open_canvas(exe, profile, extra, downloads)
        if state == "out":
            tab.tidy()
            chrome.close()
            if not ask:
                return signin_needed()
            say("easel's Canvas sign-in has ended.")
            if not signin_window(exe, profile, extra):
                return offer_bookmark(args, root)
            chrome, tab, state = open_canvas(exe, profile, extra, downloads)
        if state == "out":
            say(f"Canvas still asks for a sign-in. Nothing was read. Run {self_command('signin')}, then run easel again.")
            return 3
        if state != "in":
            say(f"{state}. Nothing was read. Check the internet connection, then run easel again.")
            return 1
        say("Signed in to Canvas.")
        sargs = types.SimpleNamespace(units=args.units, root=str(root), target=args.target, port=args.port, canvas=ORIGIN,
                                      media=args.media, tidy=args.tidy, no_feedback=args.no_feedback, refresh_feedback=args.refresh_feedback,
                                      reset_edited=args.reset_edited, full=args.full, run=run.id)
        helper = threading.Thread(target=serve_in_thread, args=(sargs, box, stop, [feedback]), daemon=True)
        helper.start()
        why = watch_run(chrome, tab, run, box, helper, downloads, feedback)
        code = 3 if why == "Canvas asked for a new sign-in" else (1 if why else 0)
    except KeyboardInterrupt:
        why, code = "you cancelled the run", 130
    except ChromeGone:
        why, code = "Chrome closed during the run", 1
    except Exception as e:
        why, code = f"easel stopped on an error ({e.__class__.__name__}: {e})", 1
    finally:
        try:
            # A second Ctrl-C must not stop easel while a unit writes its notes.
            old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:
            old = None
        if chrome is not None:
            if not why:
                tab.tidy()
            chrome.close()        # first, so that nothing more reaches the helper
        if helper is not None and helper.is_alive():
            stop.reason = why or "the run stopped"
            if code == 130:
                say(cancel_line("Cancelled. A unit that is writing its notes finishes them first."))
            stop.set()
            helper.join(timeout=660)
        shutil.rmtree(downloads, ignore_errors=True)
        if helper is None:
            shutil.rmtree(run.dir, ignore_errors=True)       # nothing was read: no run to keep
        if old is not None:
            signal.signal(signal.SIGINT, old)
    if helper is None:
        if code == 130:
            say(cancel_line("Cancelled. Nothing was read."))
        elif why:
            say(why[0].upper() + why[1:] + ". Nothing was read.")
        return code
    st = run.status()
    if st.get("summary"):
        say(st["summary"])
        if ask and "SCALE_NEEDED" in st["summary"]:
            ask_scale(args.units, root)
    else:
        say("easel stopped: " + (why or "the helper failed") + ".")
        if box.get("error"):
            say(box["error"].strip().splitlines()[-1])
    if code == 3:
        if ask:
            say("Run easel again: it opens the sign-in window.")
        else:
            signin_needed()
    return code


def watch_bookmark(run, box, helper, stop, ask, save_asks):
    """Tell the student when to click the bookmark, and print one line per step until the helper finishes.
    Returns None when the helper finished, else why the run stopped."""
    deadline = time.time() + HELPER_START_S
    while "srv" not in box and helper.is_alive() and time.time() < deadline:
        time.sleep(0.1)
    srv = box.get("srv")
    if srv is None:
        return "the helper did not start"

    def tell(student, agent):
        say(student if ask else "BOOKMARK_CLICK: " + agent)

    limit, mins = BOOKMARK_MINUTES * 60, f"{BOOKMARK_MINUTES} minutes"
    tell(f"Click the easel bookmark on any Canvas page. easel waits up to {mins}.",
         f"ask the student to click the easel bookmark on any Canvas page. easel waits up to {mins} for the click.")
    since = time.time()
    read, written = set(), set()
    connected = login = viewer = False
    while helper.is_alive():
        time.sleep(0.5)
        if srv.connected and not connected:
            connected, login = True, False
            n = len(srv.units)
            say(f"Reading {n} unit{'s' if n != 1 else ''} from Canvas.")
        st = run.status()
        if st.get("state") == "login" and not login:
            # The browser script found no Canvas sign-in. The helper waits for the next click.
            login, connected, since = True, False, time.time()
            tell("Canvas says this browser is not signed in. Sign in to Canvas there, then click the bookmark again.",
                 "Canvas says the student's browser is not signed in. Ask the student to sign in to Canvas, then click the easel bookmark again.")
        if not connected and time.time() - since > limit:
            return f"nobody clicked the easel bookmark within {mins}"
        if connected and not srv.all_done.is_set() and time.time() - srv.last > BOOKMARK_SILENT:
            return "the Canvas tab closed or left Canvas during the run"
        unit_steps(srv, read, written)
        if st.get("state") == "viewer" and not viewer:
            viewer, since = True, time.time()
            k = st.get("viewer") or 0
            docs = f"{k} marked document{'s' if k != 1 else ''}"
            tell(f"The browser now shows Canvas's document viewer. Click the easel bookmark there once more, to collect the feedback on {docs}.",
                 f"ask the student to click the easel bookmark once more, on the document viewer page that the browser now shows ({docs}).")
            if save_asks:
                say("If the browser asks where to save a file, click Save." if ask else "If the browser asks where to save a file, the student clicks Save.")
        if viewer and not stop.is_set() and not st.get("feedback_done") and time.time() - since > limit:
            # The notes are written. The summary says that the feedback did not arrive; the next run asks for it again.
            stop.set()
    return None


def bookmark_run(args, ask, root):
    """The whole update with the bookmark (Q29). The student's own Chrome reads Canvas, and easel keeps no sign-in."""
    import signal
    import types
    run = Run(getattr(args, "run", None) or new_run_id())
    dirs, save_asks = download_dirs()
    stop = threading.Event()
    stop.reason = ""
    box = {}
    sargs = types.SimpleNamespace(units=args.units, root=str(root), target=args.target, port=args.port, canvas=ORIGIN,
                                  media=args.media, tidy=args.tidy, no_feedback=args.no_feedback, refresh_feedback=args.refresh_feedback,
                                  reset_edited=args.reset_edited, full=args.full, run=run.id, bookmark=True)
    helper = threading.Thread(target=serve_in_thread, args=(sargs, box, stop, dirs), daemon=True)
    code, why = 0, None
    try:
        helper.start()
        why = watch_bookmark(run, box, helper, stop, ask, save_asks)
        code = 1 if why else 0
    except KeyboardInterrupt:
        why, code = "you cancelled the run", 130
    finally:
        try:
            # A second Ctrl-C must not stop easel while a unit writes its notes.
            old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:
            old = None
        if helper.is_alive():
            stop.reason = why or "the run stopped"
            if code == 130:
                say(cancel_line("Cancelled. A unit that is writing its notes finishes them first."))
            stop.set()
            helper.join(timeout=660)
        if old is not None:
            signal.signal(signal.SIGINT, old)
    st = run.status()
    if st.get("summary"):
        say(st["summary"])
        if ask and "SCALE_NEEDED" in st["summary"]:
            ask_scale(args.units, root)
    else:
        say("easel stopped: " + (why or "the helper failed") + ".")
        if box.get("error"):
            say(box["error"].strip().splitlines()[-1])
    srv = box.get("srv")
    if srv is not None and srv.bookmark_seen and srv.bookmark_seen != bookmark_code()[1]:
        say(f"Your easel bookmark is from an older easel. Run {self_command('bookmark')} and drag the new button to the bookmarks bar.")
    return code


# ---------------------------------------------------------------- easel's extension does the update (Q56)
# A student can have easel in Chrome or Edge, with no Python and no second sign-in. Its extension writes one small file
# into each notes folder that it keeps. The command finds that file, opens one page of the extension, and follows the
# answer in .easel/last-update.json. When the extension is gone, the command updates the notes itself, as before.
#
# Two updates at once would mix their notes. So each side says every 4 seconds that it is at work: the extension in
# last-update.json, for every update, and the command in .easel/command.json, for an update of its own. Each one writes
# its word first and looks at the other's after that, so one of them always sees the other. The extension keeps its turn
# and waits, and the command steps back.

EXTENSION_STORE = "https://chromewebstore.google.com/detail/iaeenpkakfppecnkokmjdkapndnbeool"
EXTENSION_LOOK_S = 15          # no answer yet: the page can be waiting for the student's OK for the folder
EXTENSION_GIVE_UP_S = 120      # still no answer: the extension is not on this computer, or nobody clicked
EXTENSION_SIGN_IN_S = 600
EXTENSION_SILENT_S = 90        # a running update says so every 4 seconds
EXTENSION_FRESH_S = 20         # a word older than this is from an update that was cut short
EXTENSION_MISSES = 3           # so often in a row without an answer, and the command stops asking
EXTENSION_WHY = {"signin": "Canvas has signed you out. Sign in to Canvas in {browser}, then run easel again.",
                 "network": "Canvas did not answer. Check the internet connection, then run easel again.",
                 "folder": "{browser} needs your OK for the notes folder. Click the button on easel's page there, then run easel again.",
                 "deep": "The notes folder sits too deep for {browser} on Windows. Choose a folder nearer the top on easel's page there."}


def small_json(path):
    try:
        x = json.loads(path.read_text(encoding="utf-8"))
        return x if isinstance(x, dict) else {}
    except (OSError, ValueError):
        return {}


def fresh(word):
    """Was this said a moment ago? The time comes from the program that wrote it, in milliseconds."""
    at = word.get("at")
    return isinstance(at, (int, float)) and abs(time.time() * 1000 - at) < EXTENSION_FRESH_S * 1000


def extension_busy(root):
    a = small_json(root / ".easel" / "last-update.json")
    return a.get("state") == "running" and fresh(a)


def extension_lines(root: Path):
    """What easel's extension says about a notes folder that it keeps: one line for each browser that has it, the
    likeliest one first, as (name of the install, line, browser program). A synced folder can hold the lines of several
    computers, and a student can move from one browser to the other."""
    cfg = load_config()
    here, silent = cfg.get("extension"), cfg.get("extension_silent")
    silent = silent if isinstance(silent, dict) else {}
    system = {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Linux")
    own, places, found = os.environ.get("EASEL_CHROME"), dict(zip(("Chrome", "Edge"), browser_places())), []
    for k, v in (small_json(root / ".easel" / "extension.json").get("installs") or {}).items():
        if not (isinstance(v, dict) and re.fullmatch(r"[a-p]{32}", str(v.get("id"))) and v.get("browser") in places and isinstance(v.get("units"), list)):
            continue
        exe = Path(own) if own else next((p for p in places[v["browser"]] if p.is_file()), None)
        if (v.get("os") or system) != system or not exe or not exe.is_file():
            continue            # another computer's
        miss = silent.get(k) or {}
        # An install that answered here before gets another try as soon as it has updated the notes again.
        if miss.get("n", 0) >= EXTENSION_MISSES and not (k == here and str(v.get("updated")) > str(miss.get("updated"))):
            continue
        found.append((k, v, exe))
    day = lambda v: str(v.get("updated"))[:10]
    newest = max((day(v) for _, v, _ in found), default="")
    return sorted(found, key=lambda x: (x[0] == here and day(x[1]) == newest, str(x[1].get("updated"))), reverse=True)


def extension_keeps(args):
    """Does the extension keep the folder that this run is about? A look before the folder is settled."""
    home, cwd = Path.home().resolve(), Path.cwd().resolve()
    for p in (args.root, None if cwd == home else cwd, load_config().get("root")):
        if p and extension_lines(notes_folder(Path(p).expanduser().resolve())):
            return True
    return False


def own_way():
    """Can the command read Canvas itself, with a sign-in or a bookmark that it has already?"""
    return bool(load_config().get("bookmark")) or any((STATE / n / "Default").is_dir() for n in ("chrome", "edge"))


def open_address(exe: Path, address):
    """Open an address in the student's everyday Chrome or Edge, and leave the browser running."""
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = exe.parents[2] if sys.platform == "darwin" and exe.parent.name == "MacOS" and exe.parents[2].suffix == ".app" else None
    if app and subprocess.run(["pgrep", "-x", exe.name], timeout=30, **quiet).returncode:
        # A browser that a terminal starts has the terminal's rights to folders. So macOS starts it, and the address follows.
        subprocess.run(["open", "-a", str(app)], timeout=30, **quiet)
        time.sleep(3)
    kw = dict(creationflags=0x00000008 | 0x00000200) if os.name == "nt" else dict(start_new_session=True)
    subprocess.Popen([str(exe), address], **quiet, **kw)


def extension_run(args, ask, root):
    """The update through easel's extension. Returns the exit code, or None when easel has to update the notes itself."""
    codes = [c.upper() for c in args.units]
    if any((args.media, args.tidy, args.no_feedback, args.refresh_feedback, args.reset_edited, args.target)):
        return None
    missed = []
    for install, line, exe in [x for x in extension_lines(root) if set(codes) <= set(x[1]["units"])][:2]:
        code = extension_ask(args, ask, root, codes, install, line, exe)
        if code != "no answer":
            return code
        missed.append(line["browser"])
    if missed and not own_way():
        say(f"easel in {missed[0]} did not answer, so nothing was updated. Open easel in {missed[0]}, click the button there, and choose "
            "\"Allow on every visit\". Then run easel again.")
        return 1
    if missed:
        say(f"easel in {missed[0]} did not answer, so easel updates the notes itself.")
    return None


def extension_ask(args, ask, root, codes, install, line, exe):
    """One update through one browser. Returns the exit code, None when easel has to do it itself, or "no answer"."""
    name, ref, path = line["browser"], new_run_id(), root / ".easel" / "last-update.json"
    silent = load_config().get("extension_silent")
    miss = (silent if isinstance(silent, dict) else {}).get(install) or {}
    limit = EXTENSION_GIVE_UP_S / (2 if miss else 1)

    def tell(text):
        say(text if ask else "EXTENSION_STEP: " + text)

    def remember(here=None, miss=None):
        cfg = load_config()
        quiet = cfg.get("extension_silent")
        quiet = dict(quiet) if isinstance(quiet, dict) else {}
        quiet.pop(install, None)
        if miss:
            quiet[install] = miss
        new = dict(cfg, extension_silent=quiet, **({"extension": here} if here else {}))
        if new != cfg:
            save_config(new)

    say(f"easel's extension updates the notes in {name}.")
    try:
        open_address(exe, f"chrome-extension://{line['id']}/page.html#update={ref}&units={','.join(codes)}" + ("&full" if args.full else ""))
    except (OSError, subprocess.SubprocessError):
        return None
    t0, told, read, written = time.time(), set(), set(), set()
    begun, beat = False, (None, t0)
    while True:
        time.sleep(0.4)
        now, a = time.time(), small_json(path)
        mine = (a.get("done") or {}).get(ref)          # another update can be on by now, and this answer stays beside it
        if isinstance(mine, dict):
            a = dict(mine, install=a.get("install"))
        state = a.get("state") if a.get("id") == ref else None
        begun = begun or bool(state)
        if state == "done":
            break
        if state == "waiting":
            beat = (None, now)
            if "waiting" not in told:
                told.add("waiting")
                t0 = now
                tell(str(a.get("step")))
            if now - t0 > EXTENSION_SIGN_IN_S:
                say("Nobody signed in to Canvas. Run easel again when you are at the computer.")
                return 1
        elif begun:        # running. A look while the browser writes the file finds no state, and the update still goes on.
            try:
                stamp = path.stat().st_mtime_ns
            except OSError:
                stamp = None
            if stamp and stamp != beat[0]:
                beat = (stamp, now)
            for code, stage in (a.get("units") or {}).items():
                if stage in ("files", "done") and code not in read:
                    read.add(code)
                    say(f"{code}: read.")
                if stage in ("done", "failed") and code not in written:
                    written.add(code)
                    say(f"{code}: notes written." if stage == "done" else f"{code}: failed.")
            if now - beat[1] > EXTENSION_SILENT_S:
                say(f"easel stopped in {name} before the update ended. Your notes are safe. Run easel again to finish it.")
                return 1
        elif a.get("state") == "running" and fresh(a):
            t0 = now       # the daily update, or one from easel's page. The page starts this one after it.
            if "busy" not in told:
                told.add("busy")
                say(f"easel is updating the notes in {name} already. This update follows it.")
        elif now - t0 > limit:
            remember(miss={"n": miss.get("n", 0) + 1, "updated": line.get("updated")})
            return "no answer"
        elif now - t0 > EXTENSION_LOOK_S and "look" not in told:
            told.add("look")
            tell(f"Look at easel's page in {name}. If it has a button, click it, then choose \"Allow on every visit\". easel waits up to {limit / 60:.0f} minute{'s' if limit > 60 else ''}.")
    remember(here=str(a.get("install") or install))
    if a.get("why") == "units":
        if own_way():
            say(f"easel in {name} does not keep all of these units now, so easel updates them itself.")
            return None
        say(f"easel in {name} does not keep {a.get('summary')} now. Tick it on easel's page there, then run easel again.")
        return 1
    if a.get("why") in EXTENSION_WHY:
        say(EXTENSION_WHY[a["why"]].format(browser=name))
        return 1
    if a.get("why"):
        say(f"The update stopped in {name}: {a.get('summary')}. Your notes are safe. Run easel again.")
        return 1
    if a.get("ok"):
        for code in codes:                     # the last word on a unit can come with the answer
            if code not in written:
                say(f"{code}: notes written.")
    for x in str(a.get("summary")).splitlines():
        if x.startswith("Needs you: "):        # the page itself asks about the grade scale
            left = [y for y in x[len("Needs you: "):].rstrip(".").split("; ") if not y.startswith("SCALE_NEEDED")]
            x = "Needs you: " + "; ".join(left) + "." if left else ""
        if x:
            say(x)
    for x in a.get("problems") or []:
        say(f"Needs you: {x}")
    if a.get("scale_needed"):
        say(f"Needs you: choose your grade scale on easel's page in {name}. Canvas does not show one.")
    say(f"Notes: {root}")
    return 0 if a.get("ok") else 1


CLAIMED = {}       # the notes folders that this program is updating itself


def wait_for_extension(root, told=False):
    if extension_busy(root) and not told:
        say("easel's extension is updating these notes now. easel waits until it has finished.")
        told = True
    while extension_busy(root):
        time.sleep(1)
    return told


def claim_folder(root):
    """Before an update of easel's own: wait while the extension writes this folder, and keep it waiting from then on."""
    d = root / ".easel"
    if str(root) in CLAIMED or not small_json(d / "extension.json"):
        return

    def beat():
        try:
            write_text(d / "command.json", json.dumps({"at": int(time.time() * 1000)}))
        except Exception:
            pass               # the browser can hold the file for a moment, and the next word comes in 4 seconds

    def leave():
        try:
            (d / "command.json").unlink()
        except OSError:
            pass
    told = False
    while True:
        beat()
        time.sleep(0.5)
        if not extension_busy(root):
            break
        leave()
        told = wait_for_extension(root, told)
    stop = CLAIMED[str(root)] = threading.Event()

    def keep_on():
        while not stop.wait(4):
            beat()

    def end():
        stop.set()
        worker.join(5)
        leave()
        CLAIMED.pop(str(root), None)
    worker = threading.Thread(target=keep_on, daemon=True)
    worker.start()
    atexit.register(end)


def about_extension(root):
    """One line, one time on each computer, for a student who runs easel without its extension (Q67)."""
    cfg = load_config()
    if cfg.get("extension_told") or small_json(root / ".easel" / "extension.json"):
        return None
    save_config(dict(cfg, extension_told=TODAY))
    return f"NEW: easel for Chrome and Edge updates these notes by itself, with no terminal and no extra sign-in: {EXTENSION_STORE}"


# ---------------------------------------------------------------- runs that an agent follows (Q30)
# An agent's command stops after a few minutes, and the agent sees its output only at the end. With --background,
# `run` starts the update as a program of its own and prints its lines as they come. The command returns when the
# update ends, when the student has to click the bookmark, or after BACKGROUND_MAX seconds. `wait --run ID`
# prints the lines that came since, the same way.

BACKGROUND_MAX = 540                   # seconds: under the 10 minutes that Claude Code allows one command
STUDENT_STEP = ("BOOKMARK_CLICK:", "EXTENSION_STEP:")    # a line that the agent passes to the student at once


def background_dir(bid):
    return STATE / "background" / bid


def process_alive(pid):
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259           # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False
    return True


def start_background(args):
    """Start this run as a program of its own, then follow its output."""
    top = STATE / "background"
    top.mkdir(parents=True, exist_ok=True)
    week = time.time() - 7 * 86400
    for d in top.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < week:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    bid = new_run_id()
    d = background_dir(bid)
    d.mkdir()
    cmd = [sys.executable, str(HERE / "easel.py")] + sys.argv[1:] + ["--no-update", "--run", bid]
    env = dict(os.environ, EASEL_BACKGROUND=bid, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    kw = dict(creationflags=0x00000008 | 0x00000200) if os.name == "nt" else dict(start_new_session=True)
    with open(d / "output.txt", "wb") as out:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, **kw)
    write_text(d / "pid", str(p.pid))
    return follow(bid, BACKGROUND_MAX, p)


def follow(bid, limit, proc=None):
    """Print the run's new lines. Returns its exit code when it has ended, else 0 after a STILL_RUNNING line."""
    d = background_dir(bid)
    try:
        offset = int((d / "offset").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        offset = 0
    try:
        pid = int((d / "pid").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pid = 0
    t0, hand_back = time.time(), None
    while True:
        # Look for the end first, so that no line written before it is missed.
        ended = (d / "end").exists() or not (proc.poll() is None if proc else process_alive(pid))
        try:
            with open(d / "output.txt", "rb") as f:
                f.seek(offset)
                data = f.read()
        except OSError:
            data = b""
        if not ended:
            data = data[:data.rfind(b"\n") + 1]        # whole lines only while the run goes on
        if data:
            offset += len(data)
            write_text(d / "offset", str(offset))
            for line in data.decode("utf-8", "replace").splitlines():
                say(line)
                if line.startswith(STUDENT_STEP):
                    hand_back = time.time() + 1.5        # a second line can follow, such as the Save box
        if ended:
            try:
                return int((d / "end").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                say(f"easel stopped without a summary. Its output is in {short_path(d / 'output.txt')}. Run easel again.")
                return 1
        if (hand_back and time.time() >= hand_back) or time.time() - t0 > limit:
            say(f"STILL_RUNNING: easel goes on in the background. Run {self_command('wait')} --run {bid} to follow it.")
            return 0
        time.sleep(0.25)


def cmd_run(args):
    """The whole update in easel's own hidden Chrome, with the saved sign-in (Q27)."""
    ask = interactive(args)
    msg = None if args.no_update else check_update()
    if msg and msg.startswith(("easel updated", "easel repaired")):
        # This helper's own files changed. Run again from the new files.
        say(msg)
        p = subprocess.Popen([sys.executable, str(HERE / "easel.py")] + sys.argv[1:], env=dict(os.environ, EASEL_NO_UPDATE="1"))
        while True:
            try:
                return p.wait()
            except KeyboardInterrupt:
                continue        # the new copy gets the same Ctrl-C and stops the run
    if args.background and not os.environ.get("EASEL_BACKGROUND"):
        if msg:
            say(msg)
        return start_background(args)
    bookmark = bool(load_config().get("bookmark"))
    # A bookmark run uses the student's own Chrome, so it needs neither easel's Chrome nor a keyring. Nor does the extension.
    kept = extension_keeps(args)
    exe, extra = (None, []) if bookmark or kept else chrome_or_stop()
    lock = RunLock()
    if not lock.take():
        say(BUSY)
        return 2
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        clear_old_staging()
        root, units = setup_run(args, ask=ask)
        if unit_is_busy(root, args.units):
            say(BUSY)
            return 2
        print_plan(root, units, msg)
        code = extension_run(args, ask, root)
        if code is not None:
            return code
        claim_folder(root)
        if bookmark:
            code = bookmark_run(args, ask, root)
        else:
            if kept:
                exe, extra = chrome_or_stop()
            code = run_in_chrome(args, ask, exe, extra, root, units)
        if code == 0:
            line = about_extension(root)
            if line:
                say(line if not ask else line[len("NEW: "):])
        if code == 0 and not ask and is_installed_copy() and path_unanswered():
            say(path_question())
        return code
    except KeyboardInterrupt:
        say(cancel_line("Cancelled. Nothing was read."))
        return 130
    finally:
        lock.release()


def cmd_signin(args):
    """Open the sign-in window on demand (Q27)."""
    exe, extra = chrome_or_stop()
    cfg = load_config()
    canvas = args.canvas or cfg.get("canvas")
    if not canvas:
        if not interactive(args):
            say("CANVAS_NEEDED: ask the user for their Canvas address, such as https://canvas.qut.edu.au, then run signin again with --canvas.")
            return 2
        canvas = ask_canvas()
    set_origin(canvas)
    if not cfg.get("canvas"):
        cfg["canvas"] = ORIGIN
        save_config(cfg)
    lock = RunLock()
    if not lock.take():
        say(BUSY)
        return 2
    try:
        profile = chrome_profile(exe)
        make_profile(profile)
        end_stray_chrome(profile)
        # An agent's command stops after 10 minutes, so the window closes a minute before that.
        if not signin_window(exe, profile, extra, SIGNIN_MINUTES if interactive(args) else SIGNIN_MINUTES - 1):
            return 3
        cfg = load_config()
        if cfg.pop("bookmark", None):
            save_config(cfg)
            say("easel uses this saved sign-in from now on. You can remove the easel bookmark from your browser.")
        return 0
    except KeyboardInterrupt:
        say(cancel_line("Cancelled. Nothing was read."))
        return 130
    finally:
        lock.release()


def usage():
    return "\n".join([
        "easel copies your Canvas units into Markdown notes.",
        f"  {run_example():<32} update the notes for these units",
        f"  {self_command('signin'):<32} sign in to Canvas again, in easel's own window",
        f"  {self_command('bookmark'):<32} use a bookmark in your own browser, with no saved sign-in",
        f"  {self_command('update'):<32} install the newest easel now",
        "Add --full to read everything on Canvas again, or --media to download video and audio too.",
    ])


def run_example():
    return f"{self_command('run')} IFB201 IFB220"


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="easel", description="easel copies your Canvas units into Markdown notes.")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "start", "_serve"):
        p = sp.add_parser(name)
        p.add_argument("units", nargs="+")
        p.add_argument("--root")
        p.add_argument("--target")
        p.add_argument("--port", type=int, default=DEFAULT_PORT)
        p.add_argument("--canvas")
        p.add_argument("--media", action="store_true", help="also download video, audio and files over 100 MB")
        p.add_argument("--tidy", action="store_true", help="move notes and files to the standard names and folders")
        p.add_argument("--no-feedback", action="store_true", help="skip annotated feedback")
        p.add_argument("--refresh-feedback", action="store_true", help="check every marked file for annotations again")
        p.add_argument("--reset-edited", action="store_true", help="replace notes edited outside My notes; a copy goes to .easel/backups")
        p.add_argument("--full", action="store_true", help="read everything on Canvas again, not only what changed")
        p.add_argument("--no-update", action="store_true")
        p.add_argument("--run")
        p.add_argument("--agent", action="store_true", help="an agent runs the command: open no window and ask nothing")
        p.add_argument("--background", action="store_true", help="for agents: return when the student must act, then follow with wait")
    p = sp.add_parser("signin")
    p.add_argument("--canvas")
    p.add_argument("--agent", action="store_true")
    p = sp.add_parser("bookmark")
    p.add_argument("--canvas")
    p.add_argument("--agent", action="store_true")
    p = sp.add_parser("install")
    p.add_argument("--path", choices=("yes", "no"), help="add easel's folder to the command path, or leave it off")
    p.add_argument("--agent", action="store_true")
    sp.add_parser("_launcher")
    p = sp.add_parser("wait")
    p.add_argument("--max", type=int, default=540)
    p.add_argument("--run")
    sp.add_parser("viewer-js")
    p = sp.add_parser("scale")
    p.add_argument("--canvas", required=True)
    p.add_argument("--set", required=True)
    p.add_argument("--title")
    p = sp.add_parser("rebuild")
    p.add_argument("bundle")
    p.add_argument("--target", required=True)
    p.add_argument("--tidy", action="store_true")
    p.add_argument("--reset-edited", action="store_true")
    p.add_argument("--canvas")
    p = sp.add_parser("refresh")
    p.add_argument("units", nargs="+")
    p.add_argument("--root")
    p.add_argument("--reset-edited", action="store_true")
    sp.add_parser("version")
    sp.add_parser("update")
    # The student types `easel IFB201 IFB220`: words that name no command are unit codes for `run`.
    argv = sys.argv[1:]
    if not argv:
        say(usage())
        return
    if argv[0] not in sp.choices and argv[0] not in ("-h", "--help"):
        argv = ["run"] + argv
        sys.argv[1:] = argv          # a copy that starts again after an update gets the same command
    a = ap.parse_args(argv)
    if a.cmd in ("run", "start", "signin", "bookmark") and not interactive(a) and in_sandbox():
        say(sandboxed("the agent ran easel inside its sandbox."))
        sys.exit(2)
    if a.cmd in ("run", "start", "signin", "bookmark", "version"):
        ensure_launcher()
    if a.cmd in ("run", "signin"):
        import signal
        # Ctrl-C, a stop from another program and a closed terminal all end the run the same way: Chrome closes and
        # notes stay whole. SIGINT is set too, because a program started in the background ignores it otherwise (Q8 c1, c2).
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), signal.default_int_handler)
        if a.cmd == "signin":
            sys.exit(cmd_signin(a))
        # A run in the background tells the program that follows it how it ended.
        bid = os.environ.get("EASEL_BACKGROUND") if a.background else None
        code = 1
        try:
            code = cmd_run(a)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
            raise
        finally:
            if bid:
                write_text(background_dir(bid) / "end", str(code))
        sys.exit(code)
    if a.cmd == "bookmark":
        sys.exit(cmd_bookmark(a))
    if a.cmd == "install":
        sys.exit(cmd_install(a))
    if a.cmd == "start":
        cmd_start(a)
    elif a.cmd == "_serve":
        serve(a)
    elif a.cmd == "_launcher":
        ensure_launcher()
    elif a.cmd == "wait":
        sys.exit(cmd_wait(a) or 0)
    elif a.cmd == "viewer-js":
        cmd_viewer_js(a)
    elif a.cmd == "scale":
        cmd_scale(a)
    elif a.cmd == "rebuild":
        cmd_rebuild(a)
    elif a.cmd == "refresh":
        cmd_refresh(a)
    elif a.cmd == "update":
        os.environ.pop("EASEL_NO_UPDATE", None)
        msg = check_update()
        print(msg or f"easel {VERSION} is up to date.")
        if msg and msg.startswith(("easel updated", "easel repaired")):
            # The new helper writes its own launcher.
            subprocess.call([sys.executable, str(HERE / "easel.py"), "_launcher"], env=dict(os.environ, EASEL_NO_UPDATE="1"))
        else:
            ensure_launcher()
    else:
        print(VERSION)


if __name__ == "__main__":
    try:
        main()
    except PermissionError as e:
        # An agent's sandbox refuses a write with "Operation not permitted" (Q31). A terminal shows the error itself.
        if interactive(None):
            raise
        say(sandboxed(f"easel could not write {e.filename} ({e.strerror}). If the agent runs commands in a sandbox, the sandbox stopped easel.", False))
        sys.exit(2)
