#!/usr/bin/env bash
# Pack smoke for the Python package (feature 024): build both distributions, inspect, install the wheel into an empty environment, import, run the runner
# on the installed driver. Needs Python 3.11+ and the package index (the build tools are hash-pinned). Exit 0 clean; 1 a defect; 2 an environment error.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
python=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 \
     && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "pack-smoke-py.sh: Python 3.11+ is required on PATH as python3 or python" >&2
  exit 2
fi
exec "$python" scripts/pack_smoke_py.py "$@"
