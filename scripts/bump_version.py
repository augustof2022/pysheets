"""Set the PySheets version everywhere and turn the changelog's "Unreleased" into that version.

    uv run python scripts/bump_version.py 0.5.6

Files: src/pysheets/__init__.py, pyproject.toml, uv.lock, frontend/package.json,
frontend/package-lock.json, packaging/installer.iss, README.md (release example), CHANGELOG.md.
Then release from the merged commit: Actions -> Windows app -> Run workflow, release v<version>
(the workflow refuses a tag that doesn't match src/pysheets/__init__.py).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sub(path: str, pattern: str, repl: str, count: int = 1) -> None:
    p = ROOT / path
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(pattern, repl, text, count=count, flags=re.M)
    if n == 0:
        raise SystemExit(f"{path}: version not found ({pattern})")
    p.write_text(new, encoding="utf-8", newline="")


def main(version: str) -> int:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("Give a version like 0.5.6")
    init = (ROOT / "src/pysheets/__init__.py").read_text(encoding="utf-8")
    old = re.search(r'__version__ = "([^"]+)"', init).group(1)
    if tuple(map(int, version.split("."))) <= tuple(map(int, old.split("."))):
        raise SystemExit(f"{version} is not newer than {old}")
    sub("src/pysheets/__init__.py", r'__version__ = "[^"]+"', f'__version__ = "{version}"')
    sub("pyproject.toml", r'^version = "[^"]+"', f'version = "{version}"')
    sub("uv.lock", r'(name = "pysheets"\nversion = )"[^"]+"', rf'\g<1>"{version}"')
    sub("frontend/package.json", r'^  "version": "[^"]+"', f'  "version": "{version}"')
    # package-lock.json: the top-level entry and packages[""]
    sub(
        "frontend/package-lock.json",
        r'^(  |      )"version": "[^"]+"',
        rf'\g<1>"version": "{version}"',
        count=2,
    )
    sub("packaging/installer.iss", r"/DAppVersion=[\d.]+", f"/DAppVersion={version}")
    sub("packaging/installer.iss", r'#define AppVersion "[^"]+"', f'#define AppVersion "{version}"')
    sub("README.md", r"such as `v[\d.]+` in \*release\*", f"such as `v{version}` in *release*")
    sub("CHANGELOG.md", r"^## Unreleased$", f"## {version}")
    print(f"{old} -> {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
