"""
sample_mixed.py

Draws the Part 2 (mixed) sentence set for the final evaluation: 50 sentences
from the everyday file and 50 from the grammar-textbook file, seed 42,
excluding the in-scope set and the smoke-test sentences. Writes
results/round1_non-thinking/mixed_sentences.txt (sentences only, the input to
run_ai_eval) and mixed_sources.csv (sentence -> source file).

Run from the project root:
    python scripts/round1/sample_mixed.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
OUT_DIR = ROOT / "results" / "round1_non-thinking"
SEED = 42
N_PER_SOURCE = 50

SOURCES = {
    "everyday": DATA / "neutral_everyday_spanish_sentences_no_numbers.txt",
    "grammar": DATA / "modern_elementary_spanish_grammar_sentences.txt",
}
EXCLUDE = [DATA / "in_scope_sentences.txt", DATA / "smoke_sentences.txt"]


def read_sentences(path: Path) -> list[str]:
    """Same rule as run_ai_eval.load_sentences, duplicates dropped in order."""
    seen: dict[str, None] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            seen.setdefault(line.strip(), None)
    return list(seen)


def main() -> None:
    excluded = {s for p in EXCLUDE for s in read_sentences(p)}
    rng = random.Random(SEED)
    picked: list[tuple[str, str]] = []
    for source, path in SOURCES.items():
        pool = [s for s in read_sentences(path) if s not in excluded]
        print(f"{source}: {len(pool)} eligible after exclusions")
        picked += [(s, source) for s in rng.sample(pool, N_PER_SOURCE)]

    sentences = [s for s, _ in picked]
    assert len(set(sentences)) == len(sentences) == 2 * N_PER_SOURCE
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "mixed_sentences.txt").write_text("\n".join(sentences) + "\n", encoding="utf-8")
    with (OUT_DIR / "mixed_sources.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["spanish", "source"])
        w.writerows(picked)
    print(f"wrote {len(sentences)} sentences to {OUT_DIR / 'mixed_sentences.txt'}")


if __name__ == "__main__":
    main()
