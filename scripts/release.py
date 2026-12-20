"""Cut a release: bump the version, date the changelog, run tests, commit and tag.

    python scripts/release.py 0.2.0          # prepare commit + tag v0.2.0
    git push origin main --follow-tags       # GitHub Actions builds and publishes it

Use --dry-run to see what would change.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "quantdesk" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"


def git(*args: str, capture: bool = False) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, check=True, text=True,
                       capture_output=capture)
    return r.stdout.strip() if capture else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("version", help="new version, e.g. 0.2.0")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", a.version):
        sys.exit("version must look like 1.2.3")
    current = re.search(r'__version__ = "([^"]+)"', INIT.read_text()).group(1)
    cur_t = tuple(map(int, current.split(".")))
    if tuple(map(int, a.version.split("."))) <= cur_t:
        sys.exit(f"{a.version} is not newer than the current version {current}")
    if not a.dry_run and git("status", "--porcelain", capture=True):
        sys.exit("commit or stash your changes first (working tree is not clean)")

    log = CHANGELOG.read_text()
    if "## [Unreleased]" not in log:
        sys.exit("CHANGELOG.md needs an '## [Unreleased]' section describing the changes")
    body = log.split("## [Unreleased]", 1)[1].split("\n## ", 1)[0].strip()
    if not body:
        sys.exit("The [Unreleased] section of CHANGELOG.md is empty - describe what changed first")
    new_log = log.replace("## [Unreleased]", f"## [Unreleased]\n\n## [{a.version}] - {date.today()}", 1)

    print(f"Releasing {current} -> {a.version}\n\n{body}\n")
    if a.dry_run:
        return 0
    if not a.skip_tests:
        subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, check=True)
    INIT.write_text(INIT.read_text().replace(f'__version__ = "{current}"', f'__version__ = "{a.version}"'))
    CHANGELOG.write_text(new_log)
    git("add", str(INIT), str(CHANGELOG))
    git("commit", "-m", f"Release {a.version}")
    git("tag", "-a", f"v{a.version}", "-m", f"QuantDesk {a.version}")
    print(f"\nTagged v{a.version}. Publish it with:\n\n    git push origin main --follow-tags\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
