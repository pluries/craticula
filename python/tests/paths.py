from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parent.parent
REPO = PYTHON_DIR.parent
FIXTURES = REPO / "spec" / "fixtures"
