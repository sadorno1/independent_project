"""
build_rocq.py

Compiles the grammar in rocq/ in dependency order and fails if a module does
not compile or its .vo file was not rewritten.

    python scripts/build_rocq.py

Equivalent to running, inside rocq/:
    coqc -R . "" Syntax.v      (then Numbers.v, verb.v, noun_phrases.v, sentence.v)

Calling coqc through subprocess passes the empty "" argument correctly, which
Windows PowerShell 5.1 does not (it drops it, and coqc then exits 0 without
compiling anything).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROCQ = Path(__file__).resolve().parent.parent / "rocq"
MODULES = ["Syntax", "Numbers", "verb", "noun_phrases", "sentence"]


def main() -> int:
    coqc = shutil.which("coqc")
    if coqc is None:
        print("coqc not found on PATH (install the Rocq Platform 9.0).", file=sys.stderr)
        return 1
    for name in MODULES:
        vo = ROCQ / f"{name}.vo"
        before = vo.stat().st_mtime if vo.exists() else None
        start = time.time()
        rc = subprocess.call([coqc, "-R", ".", "", f"{name}.v"], cwd=ROCQ)
        if rc != 0:
            print(f"{name}.v: coqc failed with exit code {rc}", file=sys.stderr)
            return rc
        if not vo.exists() or vo.stat().st_mtime == before:
            print(f"{name}.v: coqc exited 0 but {vo.name} was not written", file=sys.stderr)
            return 1
        print(f"{name}.v ok ({time.time() - start:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
