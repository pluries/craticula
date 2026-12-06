#!/usr/bin/env bash
# Pack smoke for the TypeScript package (feature 017): build, pack, inspect, install into an empty project, import, run the runner
# on the installed driver. Needs Node 22+, npm and Python 3.10+. Exit 0 clean; 1 a defect; 2 an environment error.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
python=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 \
     && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "pack-smoke-ts.sh: Python 3.10+ is required on PATH as python3 or python" >&2
  exit 2
fi
exec "$python" scripts/pack_smoke_ts.py "$@"
