#!/usr/bin/env bash
# Driver: runs every chunk of PART in order, retrying a failed chunk once, then
# merges and re-checks. Usage: bash scripts/round2/run_parts_r2.sh PART NCHUNKS
part=$1 n=$2
for ((i = 0; i < n; i++)); do
  bash scripts/round2/run_all_r2.sh run "$part" "$i" \
    || bash scripts/round2/run_all_r2.sh run "$part" "$i" || true
  [ -e "results/round2_thinking/chunks/${part}_$i.ok" ] \
    || bash scripts/round2/run_all_r2.sh run "$part" "$i" || true
done
bash scripts/round2/run_all_r2.sh merge "$part"
