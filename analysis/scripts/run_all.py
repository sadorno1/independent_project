"""
Runs every analysis in order:  python analysis/scripts/run_all.py

1. compute_metrics.py    -> outputs/metrics.xlsx, reports/metrics.md
2. verifier_analysis.py  -> outputs/verifier_analysis.xlsx, outputs/figures/, reports/verifier_analysis.md
Both scripts check the sanity totals first and stop without writing if they do not hold.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = ["compute_metrics.py", "verifier_analysis.py"]


def main() -> int:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "MPLBACKEND": "Agg"}
    for step in STEPS:
        print(f"\n=== {step} ===", flush=True)
        t = time.time()
        rc = subprocess.call([sys.executable, str(HERE / step)], cwd=HERE.parents[1], env=env)
        if rc != 0:
            print(f"\n{step} failed with exit code {rc}; stopping.")
            return rc
        print(f"--- {step} done in {time.time() - t:.1f}s")
    print("\nAll steps finished. Outputs: analysis/outputs/, reports: analysis/reports/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
