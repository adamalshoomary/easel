"""Q56: the easel command opens the extension in the student's everyday browser, with the browser closed and with it open.

This test takes over the everyday Chrome or Edge profile of the computer, so it runs on GitHub's machines only.
EASEL_EVERYDAY=1 python -m unittest test_everyday_browser
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel
import extension_lab as lab
import fake_canvas
from test_extension import PYODIDE

easel = base.easel
ON = os.environ.get("EASEL_EVERYDAY") == "1" and os.environ.get("GITHUB_ACTIONS") == "true"


def everyday(exe):
    """The folder of the everyday profile, and the name of the browser's program."""
    edge = easel.is_edge(exe)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / ("Microsoft Edge" if edge else "Google/Chrome"), exe.name
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / ("Microsoft/Edge" if edge else "Google/Chrome") / "User Data", exe.name
    return Path.home() / ".config" / ("microsoft-edge" if edge else "google-chrome"), "msedge" if edge else "chrome"


@unittest.skipUnless(ON, "it takes over the everyday browser of this computer")
class EverydayBrowser(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="easel-everyday-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.site = fake_canvas.FakeCanvas()
        self.addCleanup(self.site.close)
        self.exe = easel.find_chrome()
        self.profile, self.program = everyday(self.exe)
        self.addCleanup(self.quit)

    def running(self):
        if os.name == "nt":
            return self.program.lower() in subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {self.program}"], capture_output=True, text=True).stdout.lower()
        return subprocess.run(["pgrep", "-x", self.program], stdout=subprocess.DEVNULL).returncode == 0

    def quit(self):
        """Close the browser the polite way, then the other way."""
        for hard in (False, True):
            if os.name == "nt":
                subprocess.run(["taskkill", "/IM", self.program] + (["/F", "/T"] if hard else []), capture_output=True)
            else:
                subprocess.run(["pkill", "-KILL" if hard else "-TERM", "-x", self.program])
            end = time.time() + 15
            while time.time() < end:
                if not self.running():
                    time.sleep(1)
                    return
                time.sleep(.3)

    def read_by(self, before, limit=90):
        """Wait until an update has read Canvas, and Canvas has been quiet for a while."""
        end, last = time.time() + limit, before
        while time.time() < end:
            time.sleep(5)
            n = len(self.site.requests)
            if before < n == last:
                return True
            last = n
        return False

    def test_the_start_line(self):
        ext = lab.build(self.tmp / "ext", PYODIDE)
        self.quit()
        L = lab.Lab(ext, self.tmp / "prof")
        try:
            p = L.page()
            L.setup(p, self.site.origin, folder="Uni notes")
            self.assertTrue(L.go(p)["ok"])
            tab = L.attach(L.c.call("Target.createTarget", {"url": "chrome://extensions/"})["targetId"])
            time.sleep(1.5)
            L.js(tab, "chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode:true}).then(()=>1)")
            time.sleep(1)
        finally:
            L.close(keep=True)
        if self.profile.exists():
            self.profile.rename(self.profile.with_name(self.profile.name + " before easel"))
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(str(self.tmp / "prof"), str(self.profile), ignore=shutil.ignore_patterns("Singleton*", "lockfile", "*.lock"))
        (self.profile / "First Run").write_bytes(b"")
        self.assertFalse(self.running(), "the browser is closed")

        address = f"chrome-extension://{L.id}/page.html#update=%s&units=EAS101"
        for name in ("closed", "open"):
            before, t0 = len(self.site.requests), time.time()
            easel.open_address(self.exe, address % name)
            ok = self.read_by(before)
            print(f"  {self.program}, {name}: {len(self.site.requests) - before} requests in {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
            self.assertTrue(ok, f"no update with the browser {name}")
            self.assertTrue(self.running(), "the browser stays open")
        self.quit()

        # What the extension itself remembers of the two updates.
        shutil.copytree(str(self.profile), str(self.tmp / "after"), ignore=shutil.ignore_patterns("Singleton*", "lockfile", "*.lock"))
        L = lab.Lab(ext, self.tmp / "after")
        try:
            past = L.get(L.page(), "history")
        finally:
            L.close()
        self.assertEqual([(x["asked"], x["ok"]) for x in past if x.get("asked")], [("open", True), ("closed", True)])


if __name__ == "__main__":
    unittest.main()
