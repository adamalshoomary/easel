"""Q56: the easel command opens an address in the student's everyday browser, with the browser closed and with it open.

A browser forgets an extension that a test loads, so the address here is a page of a small server. The extension's own
address was tried by hand: Edge on Windows, closed and open, and Chrome on macOS, open (2026-12-29).
This test closes and opens the everyday browser of the computer, so it runs on GitHub's machines only.
"""
import http.server
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

import test_easel as base     # sets EASEL_HOME to a temporary folder before it imports easel

easel = base.easel
ON = os.environ.get("EASEL_EVERYDAY") == "1" and os.environ.get("GITHUB_ACTIONS") == "true"


@unittest.skipUnless(ON, "it closes and opens the everyday browser of this computer")
class EverydayBrowser(unittest.TestCase):
    def setUp(self):
        self.exe = easel.find_chrome()
        edge = easel.is_edge(self.exe)
        self.program = self.exe.name if sys.platform == "darwin" or os.name == "nt" else "msedge" if edge else "chrome"
        profile = (Path.home() / "Library/Application Support" / ("Microsoft Edge" if edge else "Google/Chrome") if sys.platform == "darwin" else
                   Path(os.environ["LOCALAPPDATA"]) / ("Microsoft/Edge" if edge else "Google/Chrome") / "User Data" if os.name == "nt" else
                   Path.home() / ".config" / ("microsoft-edge" if edge else "google-chrome"))
        profile.mkdir(parents=True, exist_ok=True)
        (profile / "First Run").write_bytes(b"")          # the student has used this browser before
        self.asked = asked = []

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>easel</title>")

            def log_message(self, *a):
                pass
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.quit)

    def running(self):
        if os.name == "nt":
            return self.program.lower() in subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {self.program}"], capture_output=True, text=True).stdout.lower()
        return subprocess.run(["pgrep", "-x", self.program], stdout=subprocess.DEVNULL).returncode == 0

    def quit(self):
        for hard in (False, True):
            if os.name == "nt":
                subprocess.run(["taskkill", "/IM", self.program] + (["/F", "/T"] if hard else []), capture_output=True)
            else:
                subprocess.run(["pkill", "-KILL" if hard else "-TERM", "-x", self.program])
            for _ in range(40):
                if not self.running():
                    return time.sleep(1)
                time.sleep(.3)

    def test_closed_and_open(self):
        self.quit()
        self.assertFalse(self.running(), "the browser is closed")
        for name in ("closed", "open"):
            t0 = time.time()
            easel.open_address(self.exe, f"http://127.0.0.1:{self.server.server_port}/{name}#update=1")
            while f"/{name}" not in self.asked and time.time() - t0 < 60:
                time.sleep(.2)
            print(f"  {self.program}, {name}: the page came after {time.time() - t0:.1f} s", file=sys.stderr, flush=True)
            self.assertEqual(self.asked.count(f"/{name}"), 1, self.asked)
            time.sleep(4)
            self.assertTrue(self.running(), "the browser stays open")


if __name__ == "__main__":
    unittest.main()
