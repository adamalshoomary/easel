"""Q38: runs easel's tests the way Windows runs a program with long paths off, on any system.

    python3 easel/tests/short_paths.py test_easel.LastUpdate ...

Every file call refuses a path of 260 characters or more, and a new folder of 248 or more, unless the path starts with
the long-path prefix. The tests' temporary folders sit 200 characters deep, so most notes are past the limit.
GitHub's Windows machines have long paths on, so a plain test there proves nothing."""
import builtins
import collections
import errno
import io
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import traceback
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIX = "\\\\?\\"
WINDOWS = os.name == "nt"
real = {}
refused = []
inside = threading.local()


def allowed(p, limit=260):
    """The path for the real system, or the error that Windows gives."""
    if isinstance(p, int) or p is None or getattr(inside, "on", False):
        return p
    s = os.fspath(p)
    if isinstance(s, bytes):
        return s
    if s.startswith(PREFIX):
        return s if WINDOWS else s[len(PREFIX):]
    if len(s if os.path.isabs(s) else os.path.join(real["getcwd"](), s)) >= limit:
        call = next((x for x in traceback.extract_stack()[::-1] if x.filename not in (__file__, os.__file__) and "lib" not in Path(x.filename).parts and "<" not in x.filename), None)
        refused.append(f"{os.path.basename(call.filename)}:{call.lineno} {call.line}" if call else "?")
        raise FileNotFoundError(errno.ENOENT, "past the Windows limit", s)
    return s


def guard(name, paths=1, limit=260):
    f = real[name] = getattr(os, name)

    def g(*a, **kw):
        return f(*[allowed(x, limit) for x in a[:paths]], *a[paths:], **kw)
    return g


def install():
    real["getcwd"] = os.getcwd
    guarded = {n: guard(n) for n in ("stat", "lstat", "open", "listdir", "scandir", "unlink", "remove", "rmdir", "utime", "chmod", "readlink", "access",
                                         "chflags", "listxattr", "getxattr", "setxattr") if hasattr(os, n)}
    guarded.update({n: guard(n, 2) for n in ("rename", "replace")}, mkdir=guard("mkdir", 1, 248))
    for n, g in guarded.items():
        setattr(os, n, g)
    plain_open = io.open

    def guarded_open(file, *a, **kw):
        return plain_open(allowed(file), *a, **kw)
    builtins.open = io.open = guarded_open
    old = getattr(pathlib, "_NormalAccessor", None)         # Python 3.8 to 3.10 took the functions at import
    if old:
        for n, g in dict(guarded, open=guarded_open if sys.version_info >= (3, 10) else guarded["open"]).items():
            if hasattr(old, n):
                setattr(old, n, staticmethod(g))
    if not WINDOWS:
        realpath, abspath = os.path.realpath, os.path.abspath
        cut = lambda p: os.fspath(p)[len(PREFIX):] if os.fspath(p).startswith(PREFIX) else os.fspath(p)

        def windows_realpath(p, **kw):          # Windows finds the real path of a long path too
            inside.on = True
            try:
                return realpath(cut(p), **kw)
            finally:
                inside.on = False
        os.path.realpath = windows_realpath
        os.path.abspath = lambda p: abspath(cut(p))


def windows_easel():
    """easel.py with its Windows paths on, under the name that the tests import."""
    f = HERE.parent / "skills" / "easel" / "scripts" / "easel.py"
    text = f.read_text(encoding="utf-8")
    assert text.count('LONG_PATHS = os.name == "nt"') == 1
    m = types.ModuleType("easel")
    m.__file__ = str(f)
    sys.modules["easel"] = m
    exec(compile(text.replace('LONG_PATHS = os.name == "nt"', "LONG_PATHS = True"), str(f), "exec"), m.__dict__)
    return m


def main(names):
    top = os.path.realpath(tempfile.mkdtemp(prefix="easel-long-"))
    try:
        deep = top
        while len(deep) < 200:
            deep = os.path.join(deep, "Queensland University of Technology"[:max(4, 199 - len(deep))])
        os.makedirs(deep)
        tempfile.tempdir = deep
        os.environ["TMPDIR"] = deep
        # easel reads its own folder from EASEL_HOME when it loads. Without this line the tests write to the real ~/.easel.
        os.environ["EASEL_HOME"] = os.path.join(deep, "easel-home")
        install()
        easel = windows_easel()
        rmtree = shutil.rmtree                      # the tests' own cleaning up

        def clean(p, *a, **kw):
            inside.on = True
            try:
                rmtree(PREFIX + os.fspath(p) if WINDOWS and not os.fspath(p).startswith(PREFIX) else os.fspath(p).replace(PREFIX, ""), *a, **kw)
            finally:
                inside.on = False
        shutil.rmtree = clean
        sys.path.insert(0, str(HERE))
        for name in {n.split(".")[0] for n in names}:
            __import__(name)
        easel.STATE = easel.Path(os.environ["EASEL_HOME"])      # the tests name a scratch folder of their own
        assert str(easel.STATE).startswith(deep), easel.STATE
        for m in list(sys.modules.values()):
            if getattr(m, "Path", None) is Path and str(getattr(m, "__file__", "")).startswith(str(HERE)) and m.__name__ != "__main__":
                m.Path = easel.Path         # the tests' own reads go past the limit too
        done = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(names))
        for line, n in collections.Counter(refused).most_common(20):
            print(f"refused {n} times: {line}")
        return 0 if done.wasSuccessful() else 1
    finally:
        shutil.rmtree(PREFIX + top if WINDOWS else top, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
