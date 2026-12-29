"""Runs easel.py's own helper inside the browser. easel.py is unchanged: this file stands where its web server stands."""
import io
import json
import os
import shutil
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import easel

ROOT = Path("/notes")
S = None

# Chrome refuses a file or folder name that holds an invisible character, or that has a dot, a tilde or a space at
# an end. easel.py allows some of these. One refused name would stop the whole unit, so the names lose them here.
_clean, _short = easel.clean_name, easel.short_name


def clean_name(s):
    s = "".join(c for c in s or "" if unicodedata.category(c) not in ("Cc", "Cf", "Cn") or c in "\t\n\r")
    return _clean(_clean(s).strip(" .~-"))


def local_time(d):
    """The browser gives each day's offset, and a long name for the zone. ZONES holds the short names: AEST and AEDT."""
    d = d.astimezone()
    minutes = round(d.utcoffset().total_seconds() / 60)
    return d.astimezone(timezone(timedelta(minutes=minutes), ZONES[minutes])) if minutes in ZONES else d


# easel.py lists each file just before it changes one, and removes the list at the end of a run (Q38). Here the files
# reach the student's folder after easel.py has ended. So the list is kept for the folder writer, which needs it first.
LISTS = {}
_remove = easel.remove_file


def remove_file(p, *a, **k):
    p = Path(p)
    if p.name == "unfinished.jsonl" and p.exists():
        top = p.parent.parent.name
        LISTS[top] = LISTS.get(top, "") + easel.read_text(p)
    return _remove(p, *a, **k)


def unfinished(code):
    """The list of one unit, and the notes in it that got a new name."""
    top = S.units[code].target.name if S.units[code].target else ""
    names = {}
    for line in LISTS.get(top, "").split("\n"):
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("aside") and "renames" in x:
            names.update({a: c for a, _, c in x["renames"]})
    return json.dumps({"journal": LISTS.get(top, ""), "renames": [[f"{top}/{a}", f"{top}/{c}"] for a, c in names.items()]})


def settled(code):
    LISTS.pop(S.units[code].target.name, None)


ZONES = {}
easel.remove_file = remove_file
easel.local_time = local_time
easel.clean_name = clean_name
easel.short_name = lambda title, limit=70: _short(title, limit).rstrip(" .~") or title


def begin(cfg):
    """Make the units and the run. Returns what the browser script needs for each unit, as easel.py's server does."""
    global S
    cfg = json.loads(cfg)
    ZONES.update({z["offset"]: z["zone"] for z in cfg["zones"]})
    easel.ROOM, easel.INSTALL = cfg.get("room"), cfg.get("install")
    easel.NOW = local_time(datetime.now(timezone.utc))
    easel.TODAY = easel.NOW.strftime("%Y-%m-%d")
    units = []
    for x in cfg["units"]:
        u = easel.Unit(x["code"], easel.find_target(ROOT, x["code"], easel.host_of(cfg["canvas"])), ROOT)
        u.full_asked = bool(cfg.get("full"))
        u.media = bool(cfg.get("media"))
        units.append(u)
    easel.set_origin(cfg["canvas"], units)
    for u in units:
        if easel.origin_mismatch(u):
            raise SystemExit(f"The folder {u.target.name} holds {u.code} from another Canvas site. Choose another folder.")
    S = easel.Server(units, 0, easel.Run(cfg["run"]))
    S.connected, S.started = True, time.time()
    out = []
    for u, x in zip(units, cfg["units"]):
        c = u.cfg()
        c["course_id"] = c.get("course_id") or x.get("course_id")
        out.append(c)
    return json.dumps({"server": "easel:", "run": S.run.id, "version": easel.VERSION, "units": out})


def post(path, body=""):
    """One request from the browser script, answered by easel.py's own request handler."""
    data = body.encode("utf-8")
    H = S.handler()
    h = H.__new__(H)
    h.path, h.headers, h.rfile = path, {"Origin": easel.ORIGIN, "Content-Length": str(len(data))}, io.BytesIO(data)
    got = {}
    h.reply = lambda code, body=b"", ctype="text/plain": got.update(status=code, body=body if isinstance(body, str) else body.decode("utf-8"))
    h.do_POST()
    return json.dumps(got)


def staging(code):
    """Downloads wait inside the notes mount, in memory only, so that easel.py moves them with a rename."""
    u = S.units[code]
    if u._staging is None:
        u._staging = Path("/notes/.easel-staging") / code
        u._staging.mkdir(parents=True, exist_ok=True)
    return str(u._staging)


def received(code, fid):
    u = S.units[code]
    dst = u._staging / fid
    if easel.web_page(dst, (u.bundle.get("files") or {}).get(fid) or {}):
        dst.unlink()
        u.failed[fid] = "web page"
        return 422
    u.received[fid] = dst
    return 200


def state(code):
    u = S.units[code]
    top = u.target.relative_to(ROOT).as_posix() if u.target else None
    return json.dumps({"top": top, "need": getattr(u, "need_n", None), "done": u.done, "error": u.error})


def codes():
    return json.dumps(list(S.units))


def feedback(data):
    easel.apply_feedback(S.units, json.loads(data))
    S.run.set(feedback_done=True)


def scale(text):
    """The student's grade scale: easel.py's own two steps, `scale` and `refresh`."""
    pairs = easel.parse_scale(text)
    if not pairs:
        raise SystemExit("That is not a grade scale.")
    easel.save_scale(pairs)
    known = [u.code for u in S.units.values() if u.target]
    easel.refresh_units(known, ROOT)


def finish():
    text = easel.summary_text(S, time.time() - S.started).replace("Notes: /notes", "").strip()
    units = []
    for u in S.units.values():
        units.append({"code": u.code, "folder": u.target.name if u.target else None, "ok": u.done, "error": (u.error or "").split("\n")[0],
                      "summary": u.summary, "coverage": u.coverage_line, "incomplete": u.incomplete, "checks": {k: v for k, v in getattr(u, "checks", {}).items() if isinstance(v, (int, str))}})
        u.drop_staging()
    shutil.rmtree("/notes/.easel-staging", ignore_errors=True)
    return json.dumps({"text": text, "units": units, "logs": S.logs[-20:]})
