# PySheets: notes for Claude

## Releases (standing instruction from the owner)

After a change is merged into the default branch, always bump the version and publish the release.
Don't ask first.

1. On the working branch, from the latest default branch: `uv run python scripts/bump_version.py X.Y.Z`
   (next patch version unless told otherwise). This also turns `## Unreleased` in CHANGELOG.md into
   `## X.Y.Z`, which becomes the release notes.
2. Open a PR with only the bump. Once CI is green, merge it.
3. Run the **Windows app** workflow on the default branch with *release* `vX.Y.Z`:
   `gh api -X POST repos/augustof2022/pysheets/actions/workflows/build-windows.yml/dispatches -f ref=<default branch> -f 'inputs[release]=vX.Y.Z'`
4. Check the release has `PySheets-Setup-X.Y.Z.exe` and that the in-app update check offers it.

Never release from a commit whose `src/pysheets/__init__.py` version differs from the tag. The
workflow refuses such a release. v0.5.4 once shipped the 0.5.3 build that way.

## Checks

- `uv run pytest -q` (`tests/test_io_server.py::test_sqlalchemy_url` fails without its database driver)
- `uv run ruff check src tests` and `uv run ruff format --check src tests`
- `npm --prefix frontend run build` (type checks the UI)
