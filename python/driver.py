"""The conformance driver launcher: `python3 python/driver.py`. It adds `src` to the import path, so the runner needs no installed package."""

import sys

MIN_PYTHON = (3, 11)

if sys.version_info < MIN_PYTHON:
    sys.stderr.write(
        f"The Craticula Python driver needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer; this is Python {sys.version_info[0]}.{sys.version_info[1]}.\n"
    )
    raise SystemExit(2)

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from craticula.driver import main  # noqa: E402

raise SystemExit(main())
