#!/usr/bin/env bash
# Final evaluation runs (deepseek-flash, thinking disabled, temperature 0.1,
# max_tokens 512, max 3 iterations). Run from the project root.
#   Part 1: 100 in-scope sentences x none, coq, coq_lex
#   Part 2: 100 mixed sentences (results/round1_non-thinking/mixed_sentences.txt) x coq_lex
#
# Runs in chunks of CHUNK sentences so each call stays short and a stopped
# run resumes: a chunk whose record check passed (its .ok marker exists) is
# skipped. Every chunk ends with run_ai_eval's record check (sentences x
# models); `merge` concatenates the chunks and re-checks the whole part.
#
#   bash scripts/round1/run_all_r1.sh run PART CHUNK_INDEX   # one chunk (0-based)
#   bash scripts/round1/run_all_r1.sh merge PART             # combine + check
# Note: analysis scripts read part1.jsonl / part2.jsonl (with a category field),
# so combine this script's per-condition output into those files after a rerun.
set -euo pipefail

PY=${PY:-.venv/Scripts/python}
OUT=results/round1_non-thinking
CHUNK=20
COMMON=(--models deepseek-flash --temperature 0.1 --workers 3)

part_args() {  # PART -> "sentences|extra args"
  case $1 in
    part1_none)    echo "data/in_scope_sentences.txt|--context none" ;;
    part1_coq)     echo "data/in_scope_sentences.txt|--context coq" ;;
    part1_coq_lex) echo "data/in_scope_sentences.txt|--context coq --use-lexicon" ;;
    part2_coq_lex) echo "$OUT/mixed_sentences.txt|--context coq --use-lexicon" ;;
    *) echo "unknown part $1" >&2; exit 2 ;;
  esac
}

cmd=$1 part=$2
IFS='|' read -r sentences extra <<< "$(part_args "$part")"
mkdir -p "$OUT/chunks"

if [ "$cmd" = run ]; then
  i=$3
  base="$OUT/chunks/${part}_$i"
  if [ -e "$base.ok" ]; then echo "$part chunk $i already done"; exit 0; fi
  grep -v '^#' "$sentences" | grep -v '^[[:space:]]*$' \
    | sed -n "$((i * CHUNK + 1)),$(((i + 1) * CHUNK))p" > "$base.txt"
  rm -f "$base.jsonl"
  # shellcheck disable=SC2086
  if "$PY" -m guarani.run_ai_eval --sentences "$base.txt" "${COMMON[@]}" $extra \
       --output "$base.jsonl" > "$base.log" 2>&1; then
    touch "$base.ok"
  fi
  sed -n '/^Record check/,$p' "$base.log"
elif [ "$cmd" = merge ]; then
  n=$(grep -v '^#' "$sentences" | grep -cv '^[[:space:]]*$')
  chunks=$(( (n + CHUNK - 1) / CHUNK ))
  : > "$OUT/$part.jsonl"
  for ((i = 0; i < chunks; i++)); do
    [ -e "$OUT/chunks/${part}_$i.ok" ] || { echo "MISSING chunk $i of $part"; exit 1; }
    cat "$OUT/chunks/${part}_$i.jsonl" >> "$OUT/$part.jsonl"
  done
  "$PY" - "$sentences" "$OUT/$part.jsonl" <<'EOF'
import json, sys
from collections import Counter
sents = [l.strip() for l in open(sys.argv[1], encoding="utf-8") if l.strip() and not l.startswith("#")]
recs = Counter(json.loads(l)["source_sentence"] for l in open(sys.argv[2], encoding="utf-8"))
missing = [s for s in sents if s not in recs]
dup = [s for s, c in recs.items() if c > 1]
print(f"{sys.argv[2]}: {sum(recs.values())} records, expected {len(sents)}")
for s in missing: print("  MISSING", s)
for s in dup: print("  DUPLICATE", s)
print("  OK" if not missing and not dup and sum(recs.values()) == len(sents) else "  INCOMPLETE")
EOF
fi
