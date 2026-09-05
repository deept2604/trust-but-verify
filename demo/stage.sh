#!/usr/bin/env bash
# Safe stage runner. The rehearsed demo uses `main.py --reset`, which EMPTIES
# state/profile.json - the same file the export and the published report are
# built from. This snapshots the finished 66-question profile first and puts it
# back afterwards, however the demo exits (Ctrl-C included).
set -uo pipefail
cd "$(dirname "$0")/.."

PY=./venv/bin/python
[ -x "$PY" ] || PY=python3
GOLD=".profile.gold.json"

cp state/profile.json "$GOLD"
restore() {
  trap - EXIT INT TERM            # fire once, not once per signal
  [ -f "$GOLD" ] && cp "$GOLD" state/profile.json && rm -f "$GOLD"
  echo; echo "[stage] full 66-question profile restored."
}
trap restore EXIT INT TERM

echo "[stage] snapshot taken. Running the rehearsed conflict path (Q66, Q42, Q13, Q61)."
echo
"$PY" main.py --reset --offline --only 66 42 13 61 "$@"
