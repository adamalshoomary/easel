#!/usr/bin/env python3
"""Build the Chrome extension folder.

    (cd easel/tests/browser && npm install)
    python3 easel/tools/build_extension.py OUT_DIR [--pyodide DIR] [--zip FILE] [--local]

DIR is the `pyodide` package from npm. The first line puts it in easel/tests/browser/node_modules. The build copies easel.py unchanged and wraps scrape.js and
viewer.js in a function, because an extension page has no Canvas address, cookies or window of its own.
FILE is the package for Google's store. --local is for Load unpacked on one computer: easel keeps the ID that it has in the store.
Standard library only.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SRC, KIT = HERE / "extension", HERE / "skills" / "easel" / "scripts"
# Python for the browser: npm package pyodide 314.0.8. The build takes these five files, byte for byte.
PYODIDE = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}

# The store's public key for easel. Chrome makes the ID iaeenpkakfppecnkokmjdkapndnbeool from it.
STORE_KEY = ("MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA3mrla9thXvQjjvItoQxlgxw0rZD39Cx5JA3TOlomb6DT1P9hR8/kYj//OzW3k/vXrphy7ilxK+o1"
             "pSU/9Kj9GL7PBvdVcW4kapPOw7ZrjdfR5gSBZNIL81zDjmS5VLYUbJisY+NSeLqQWa+NDSKLmCo4q3cYY3yR62vxn6/KF02DA3RDIqUrolGyj3otfEkxh3cR"
             "U2gF1E8ZLaIAf+HkK97aQsABPs/z/2OTXEs2exyZj73lTjagEMuBjUF29bJUkYnUlYmt8CoKd//uJzJbVdTEjZaRDVF3diq8rttP2X/LxmpRoFhu8uMEUoUvTuXS9y12jrBNct/hvJQVxjwuTQIDAQAB")


def build(out, pyodide, local=False):
    if out.exists():
        for f in out.iterdir():
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    out.mkdir(parents=True, exist_ok=True)
    for f in SRC.iterdir():
        if f.is_file() and not f.name.startswith("."):
            shutil.copyfile(f, out / f.name)
    shutil.copyfile(KIT / "easel.py", out / "easel.py")
    (out / "pyodide").mkdir()
    for name, sha in PYODIDE.items():
        data = (pyodide / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"{pyodide / name} is not the file from pyodide 314.0.8")
        (out / "pyodide" / name).write_bytes(data)
    scrape = (KIT / "scrape.js").read_text(encoding="utf-8")
    (out / "scrape.gen.js").write_text("export function scrape(__CFG__, location, document, fetch, window) {\n" + scrape + "\n}\n", encoding="utf-8")
    viewer = (KIT / "viewer.js").read_text(encoding="utf-8")
    if not re.match(r"(//.*\n)+\(\(\) => \{", viewer):
        raise SystemExit("viewer.js no longer starts as one function")
    (out / "viewer.gen.js").write_text("export function view(location, document, fetch, window, URL) {\n" + viewer + "\n}\n", encoding="utf-8")
    sys.path.insert(0, str(KIT))
    import easel
    (out / "scales.json").write_text(json.dumps(easel.SCALES), encoding="utf-8")       # the examples that the command offers
    if local:
        m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        (out / "manifest.json").write_text(json.dumps(dict(m, key=STORE_KEY), indent=2), encoding="utf-8")


def pack(folder, out):
    """The store refuses a package whose manifest is inside a folder, so the files go in at the top."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(f, f.relative_to(folder).as_posix())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pyodide", type=Path, default=HERE / "tests" / "browser" / "node_modules" / "pyodide")
    ap.add_argument("--zip", type=Path)
    ap.add_argument("--local", action="store_true")
    a = ap.parse_args()
    if a.zip and a.local:
        ap.error("the store takes no package that names its own key")
    build(a.out, a.pyodide, a.local)
    if a.zip:
        pack(a.out, a.zip)
    print(f"{a.out}: {sum(f.stat().st_size for f in a.out.rglob('*') if f.is_file()) / 1e6:.1f} MB")
