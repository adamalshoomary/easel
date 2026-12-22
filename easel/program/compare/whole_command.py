#!/usr/bin/env python3
"""Run the whole-command tests of easel/tests with the Go program in place of the Python helper.

    python3 whole_command.py PROGRAM [test names]

The tests start easel as a program of its own, against a fictional Canvas course, with Google Chrome. This file swaps
the program that they start. Everything else, the expected notes included, is the same.
"""
import subprocess
import sys
import types
import unittest
from pathlib import Path

PROGRAM = str(Path(sys.argv[1]).resolve())
TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path.insert(0, str(TESTS))
import test_whole_command as T  # noqa: E402

WIN_RUN = ("import ctypes, subprocess, sys; ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False); "
           "p = subprocess.Popen(sys.argv[1:])\nwhile True:\n  try: sys.exit(p.wait())\n  except KeyboardInterrupt: pass")


def swap(cmd):
    cmd = list(cmd)
    if cmd[:2] == [sys.executable, str(T.EASEL)]:
        return [PROGRAM] + cmd[2:]
    if len(cmd) > 3 and cmd[1] == "-c" and cmd[2] == T.WIN_RUN:
        return [sys.executable, "-c", WIN_RUN, PROGRAM] + cmd[4:]
    return cmd


names = {k: getattr(subprocess, k) for k in dir(subprocess) if not k.startswith("__")}
names["run"] = lambda cmd, *a, **kw: subprocess.run(swap(cmd), *a, **kw)
names["Popen"] = lambda cmd, *a, **kw: subprocess.Popen(swap(cmd), *a, **kw)
T.subprocess = types.SimpleNamespace(**names)

if __name__ == "__main__":
    unittest.main(module=T, argv=["whole_command"] + (sys.argv[2:] or ["WholeCommand"]), verbosity=2)
