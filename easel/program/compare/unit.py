"""Runs one trial with the Python helper, for compare.py: the notes of one unit from a spec, with no browser.

    python3 unit.py EASEL_PY SPEC...

EASEL_TEST_NOW sets the time of the run, so that both programs write the same dates.
"""
import datetime as dt
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

if os.environ.get("EASEL_TEST_NOW"):
    FIXED = dt.datetime.fromisoformat(os.environ["EASEL_TEST_NOW"])

    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            t = FIXED.astimezone(tz) if tz else FIXED.astimezone().replace(tzinfo=None)
            return cls(t.year, t.month, t.day, t.hour, t.minute, t.second, t.microsecond, t.tzinfo)
    dt.datetime = Fixed
    time.time = lambda: FIXED.timestamp()

# Python lists a folder tree in the order of the disk, which differs between versions of Python. The Go program sorts.
# The report lists files that no note links in this order, so sort here too.
in_disk_order = Path.rglob
Path.rglob = lambda self, pattern: iter(sorted(in_disk_order(self, pattern)))

spec_ = importlib.util.spec_from_file_location("easel", sys.argv[1])
easel = importlib.util.module_from_spec(spec_)
sys.modules["easel"] = easel


def trial(path):
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    b = json.loads(Path(spec["bundle"]).read_text(encoding="utf-8"))
    root = Path(spec["root"])
    easel.set_origin(b.get("origin") or "https://canvas.example.edu")
    u = easel.Unit(b["unit"], easel.find_target(root, b["unit"]), root)
    u.tidy, u.reset_edited, u.media = bool(spec.get("tidy")), bool(spec.get("reset_edited")), bool(spec.get("media"))
    need, keys = easel.plan_unit(u, b)
    for fid in need:
        p = (spec.get("received") or {}).get(fid)
        if p and easel.web_page(Path(p), (b.get("files") or {}).get(fid) or {}):
            u.failed[fid] = "web page"            # as the helper's server answers
        elif p:
            u.received[fid] = Path(p)
        else:
            u.failed[fid] = (spec.get("failed") or {}).get(fid) or "500"
    if not spec.get("feedback"):
        u.viewer_keys = keys
    easel.finalize(u)
    if spec.get("feedback"):
        u.viewer_keys = keys
        easel.apply_feedback({u.code: u}, spec["feedback"])
    if spec.get("save"):
        easel.write_text(easel.bundle_path(u.code), u.bundle_json)
    return u.summary


def end_at(n):
    """End the program right after its change number n on the disk, as a closed terminal window does."""
    count = [0]

    def counted(f):
        def g(*a, **kw):
            out = f(*a, **kw)
            count[0] += 1
            if count[0] == n:
                os._exit(9)
            return out
        return g
    for name in ("replace_file", "remove_file", "note_down"):
        setattr(easel, name, counted(getattr(easel, name)))
    os.rename = counted(os.rename)


if __name__ == "__main__":
    spec_.loader.exec_module(easel)
    if os.environ.get("EASEL_TEST_STOP"):
        end_at(int(os.environ["EASEL_TEST_STOP"]))
    for path in sys.argv[2:]:
        try:
            print(trial(path))
        except Exception as e:
            if os.environ.get("EASEL_TEST_PANIC"):
                raise
            print(f"FAILED {type(e).__name__}: {e}")
