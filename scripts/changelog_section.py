"""Print the CHANGELOG.md section for a version (used for GitHub release notes)."""
import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"


def section(version: str) -> str:
    text = CHANGELOG.read_text()
    m = re.search(rf"^## \[?v?{re.escape(version)}\]?.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else f"QuantDesk {version}"


if __name__ == "__main__":
    print(section(sys.argv[1]))
