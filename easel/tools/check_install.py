#!/usr/bin/env python3
"""Check that an installer left a working copy of easel in both skill folders, and the easel command.

CI runs this after install.sh and after install.ps1. It checks the home folder of the
user who runs it: each file is present and matches this clone, no update left temporary
folders or an unfinished record behind, and the helper starts and reports the version in VERSION.
It also runs the easel command in ~/.easel/bin. With EASEL_PATH=yes, as CI installs, it checks
that the command path holds easel's folder once and that a new shell finds the easel command.

    python easel/tools/check_install.py
"""
import json
import os
import subprocess
import sys
from pathlib import Path

FILES = ["SKILL.md", "claude-in-chrome.md", "VERSION", "scripts/easel.py", "scripts/scrape.js", "scripts/viewer.js"]
CLONE = Path(__file__).resolve().parent.parent / "skills" / "easel"


def check_command(want):
    sys.path.insert(0, str(CLONE / "scripts"))
    import easel
    bin_dir = easel.bin_dir()
    names = ["easel.cmd", "easel"] if os.name == "nt" else ["easel"]
    for name in names:
        if (bin_dir / name).read_bytes() != easel.launchers()[name]:
            sys.exit(f"{bin_dir / name}: differs from the launcher in this clone")
    run = ["cmd", "/c", str(bin_dir / "easel.cmd")] if os.name == "nt" else [str(bin_dir / "easel")]
    got = subprocess.run(run + ["version"], capture_output=True, text=True, check=True).stdout.strip()
    if got != want:
        sys.exit(f"the easel command reports {got}, but VERSION says {want}")
    print(f"ok: {bin_dir} holds the easel command for easel {got}")
    if os.environ.get("EASEL_PATH") != "yes":
        return
    if os.name == "nt":
        parts = [p for p in easel.windows_user_path()[0].split(";") if p]
        mine = [p for p in parts if os.path.normcase(os.path.expandvars(p)).rstrip("\\") == os.path.normcase(str(bin_dir))]
        if len(mine) != 1:
            sys.exit(f"the Windows user setting holds {bin_dir} {len(mine)} times, not once")
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
        found = subprocess.run(["cmd", "/c", "easel", "version"], capture_output=True, text=True, env=env, check=True).stdout.strip()
        where = "the Windows user setting"
    else:
        rc, _ = easel.shell_settings()
        text = rc.read_text(encoding="utf-8") if rc.is_file() else ""
        lines = [x for x in text.splitlines() if easel.PATH_MARK in x]
        if len(lines) != 1:
            sys.exit(f"{rc} holds {len(lines)} easel lines, not one")
        shell = os.environ.get("SHELL") or "/bin/sh"
        # A new shell reads the settings file, as a student's new terminal does. A Mac terminal starts a login shell.
        flags = "-lic" if sys.platform == "darwin" else "-ic"
        found = subprocess.run([shell, flags, "easel version"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
        found = found.splitlines()[-1] if found else ""
        where = str(rc)
    if found != want:
        sys.exit(f"a new shell does not find the easel command through {where} (it printed {found!r})")
    print(f"ok: {where} puts easel on the command path")


def main():
    want = None
    for kit in (Path.home() / ".claude" / "skills" / "easel", Path.home() / ".agents" / "skills" / "easel"):
        missing = [f for f in FILES if not (kit / f).is_file()]
        if missing:
            sys.exit(f"{kit}: missing {', '.join(missing)}")
        differ = [f for f in FILES if (kit / f).read_bytes() != (CLONE / f).read_bytes()]
        if differ:
            sys.exit(f"{kit}: differs from this clone in {', '.join(differ)}")
        leftovers = sorted(p.name for p in kit.iterdir() if p.name.startswith((".update-", ".rollback-")))
        if leftovers:
            sys.exit(f"{kit}: an update left {', '.join(leftovers)} behind")
        record = kit / ".installed.json"
        if record.is_file() and json.loads(record.read_text(encoding="utf-8")).get("state") != "ok":
            sys.exit(f"{kit}: the last update did not finish ({record.name})")
        want = (kit / "VERSION").read_text(encoding="utf-8").split()[0]
        got = subprocess.run([sys.executable, str(kit / "scripts" / "easel.py"), "version"],
                             capture_output=True, text=True, check=True).stdout.strip()
        if got != want:
            sys.exit(f"{kit}: the helper reports {got}, but VERSION says {want}")
        print(f"ok: {kit} holds easel {got}")
    check_command(want)


if __name__ == "__main__":
    main()
