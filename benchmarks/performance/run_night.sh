#!/usr/bin/env bash
# Run the blocks of the performance study for one night (ADR 0055), most important first.
#
#   bash benchmarks/performance/run_night.sh --out results/2026-12-24-i7-8565U --deadline 08:00
#
# From a clone in the Linux file system, in WSL or Linux, at a clean commit; it starts the FEM
# environment itself. It checks the machine first (preflight.py) and stops if a check fails,
# starts no run after the deadline (the one running is left to finish), and logs to
# <out>/night.log. It changes no setting of the machine and never turns it off.
#
# Options:
#   --out DIR          results folder, relative to benchmarks/performance (required)
#   --deadline TIME    any time `date -d` reads; an hour already past means tomorrow (08:00)
#   --env NAME         conda environment, equal to conda-lock.yml (default omphys)
#   --blocks "A B"     only these blocks, in this order (default: all of them, as listed below)
#   --accept "C D"     checks of preflight.py that may fail
#   --wait MIN         minutes to wait for the load to come down (default 15)
#   --check            only the checks
#   --list             only the runs of each block, done and to do
#
# Run it again with the same --out to go on: runs already recorded are not repeated.
set -euo pipefail

# name | series | patterns of the cases. The finest mesh of each direct series takes more than
# half of its time: apart, so that a short night has every physics in 2D and 3D
BLOCKS=(
  "2d-p1-direct|final|*-2d-p1-h0.03-direct *-2d-p1-h0.015-direct *-2d-p1-h0.0075-direct *-2d-p1-h0.005-direct"
  "3d-p1-direct|final|*-3d-p1-h0.1-direct *-3d-p1-h0.07-direct *-3d-p1-h0.05-direct *-3d-p1-h0.035-direct"
  "2d-p1-direct-fine|final|*-2d-p1-h0.003-direct"
  "3d-p1-direct-fine|final|*-3d-p1-h0.025-direct"
  "weak|weak|*"
  "3d-p1-iterative|final|*-3d-p1-*-iterative"
  "2d-p1-iterative|final|*-2d-p1-*-iterative"
  "2d-p2|final|*-2d-p2-*"
  "3d-p2|final|*-3d-p2-*"
)

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
MM="${MICROMAMBA:-$HOME/.local/bin/micromamba}"
ENVIRONMENT=omphys OUT="" DEADLINE="08:00" WANTED="" ACCEPT="" WAIT=15 MODE=run
while (($#)); do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --deadline) DEADLINE="$2"; shift 2 ;;
    --env) ENVIRONMENT="$2"; shift 2 ;;
    --blocks) WANTED="$2"; shift 2 ;;
    --accept) ACCEPT="$2"; shift 2 ;;
    --wait) WAIT="$2"; shift 2 ;;
    --check) MODE=check; shift ;;
    --list) MODE=list; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[[ -n "$OUT" ]] || { echo "--out is required" >&2; exit 2; }

NAMES=" "
for block in "${BLOCKS[@]}"; do NAMES+="${block%%|*} "; done
for name in ${WANTED:=$NAMES}; do
  [[ "$NAMES" == *" $name "* ]] || { echo "no block $name; there are$NAMES" >&2; exit 2; }
done

until_s="$(date -d "$DEADLINE" +%s)"
if ((until_s <= $(date +%s))); then until_s="$(date -d "tomorrow $DEADLINE" +%s)"; fi
UNTIL="$(date -d "@$until_s" '+%Y-%m-%d %H:%M')"

# The code of this clone, not the one installed in the environment
PYTHONPATH="$ROOT/core/src"
for source in "$ROOT"/modules/*/src; do PYTHONPATH+=":$source"; done
export PYTHONPATH UCX_TLS="${UCX_TLS:-self,sm,tcp}"
cd "$HERE"

fem() { "$MM" run -n "$ENVIRONMENT" python "$@"; }

folder() { # results folder of a series
  if [[ "$1" == final ]]; then echo "$OUT"; else echo "$OUT-$1"; fi
}

series() { # block name, further options of run_series.py
  local wanted="$1" name set list patterns
  shift
  for block in "${BLOCKS[@]}"; do
    IFS='|' read -r name set list <<<"$block"
    [[ "$name" == "$wanted" ]] || continue
    read -ra patterns <<<"$list"
    fem run_series.py --series "$set" --out "$(folder "$set")" --only "${patterns[@]}" "$@"
  done
}

if [[ "$MODE" == list ]]; then
  for name in $WANTED; do echo "$name: $(series "$name" --dry-run | tail -1)"; done
  exit 0
fi

# shellcheck disable=SC2206 # a list of words
accepted=($ACCEPT)
check() { fem preflight.py --out "$OUT" ${accepted[0]:+--accept "${accepted[@]}"} "$@"; }

if [[ "$MODE" == check ]]; then
  check --wait 0
  exit
fi

mkdir -p "$OUT"
exec 9>"$OUT/.lock"
flock -n 9 || { echo "another night is running in $OUT" >&2; exit 1; }
exec > >(tee -a "$OUT/night.log") 2>&1

# Compiled forms in a cache of the study's own. A run stopped while it compiled leaves a form
# half done there, on which every later run would wait and fail: those are removed.
export XDG_CACHE_HOME="$(cd "$OUT" && pwd)/work/cache"
for form in "$XDG_CACHE_HOME"/fenics/*.c; do
  if [[ -e "$form" && ! -e "$form.cached" ]]; then rm -f "$form" "${form%.c}.o"; fi
done

echo "== $(date '+%F %T') start; no new run after $UNTIL"
check --wait "$WAIT" || { echo "== not started: see the failed check above"; exit 1; }
for name in $WANTED; do
  if (($(date +%s) >= until_s)); then
    echo "== $(date '+%F %T') deadline before block $name"
    break
  fi
  # On battery the processor slows down: better no numbers than wrong ones
  check --only commit power || { echo "== $(date '+%F %T') stopped before block $name"; break; }
  echo "== $(date '+%F %T') block $name"
  series "$name" --deadline "$UNTIL" || echo "== block $name: a run failed or the tools disagree"
done

[[ -f "$OUT/summary.csv" ]] && { fem plot_series.py "$OUT" >/dev/null || echo "== no plots"; }
[[ -f "$OUT-weak/summary.csv" ]] && { fem plot_series.py --weak "$OUT-weak" >/dev/null || echo "== no weak plot"; }
echo "== $(date '+%F %T') end; what remains:"
for name in $WANTED; do echo "$name: $(series "$name" --dry-run | tail -1)"; done
