#!/usr/bin/env bash
# One command: build the claim graph, answer the 66, serve the UI.
# The page opens on a full, live profile rather than an empty shell.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=./venv/bin/python
if [ ! -x "$PY" ]; then
  echo "error: ./venv is missing. Create it and install requirements:" >&2
  echo "  python3 -m venv venv && ./venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
# rank_bm25 backs the retrieval fallback. Without it the agent answers "unknown"
# for anything outside the claim vocabulary, which looks like an honest answer
# and is not - so fail loudly here instead.
"$PY" - <<'CHECK'
import importlib.util, sys
missing = [m for m in ("rank_bm25", "fastapi", "uvicorn", "openpyxl", "docx")
           if not importlib.util.find_spec(m)]
if missing:
    sys.exit("error: missing dependencies: " + ", ".join(missing) +
             "\n  ./venv/bin/pip install -r requirements.txt")
CHECK

echo "[1/3] building the claim graph…"
"$PY" -m v2.ingest | tail -4
echo
echo "[2/3] answering all 66 questions…   (RESET=1 ./v2/start.sh to rehearse from scratch)"
"$PY" v2/run.py --no-export ${RESET:+--reset} | tail -6
echo
echo "[3/3] serving on http://localhost:${PORT:-8000}  (ctrl-c to stop)"
command -v open >/dev/null && (sleep 2 && open "http://localhost:${PORT:-8000}") &
exec "$PY" -m uvicorn v2.server:app --port ${PORT:-8000}
