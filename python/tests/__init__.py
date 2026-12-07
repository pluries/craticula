"""Makes the package under test importable without installing it: the tests run from `python/` with `-t .`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
