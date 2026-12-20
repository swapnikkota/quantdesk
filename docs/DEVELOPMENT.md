# Developing and releasing QuantDesk

## How the pieces fit

```
 you (on a branch) ──push──▶ GitHub ──▶ CI workflow: tests on macOS, Windows, Linux
                                 │
 scripts/release.py ──tag v*──▶  └──▶ Release workflow: tests → build QuantDesk.app + Windows app
                                        → smoke-test them → publish a GitHub Release
                                                              │
 installed QuantDesk  ◀── "Update available" on launch ───────┘
```

The version lives in one place: `quantdesk/__init__.py` (`__version__`). The packaging
config, the window title, the release tag and the updater all read it from there.

## One-time setup on your Mac

```bash
cd ~/trading/quantdesk
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest            # should all pass
python -m quantdesk         # run the app from source
```

Open the folder in VS Code (or any editor) and select `.venv` as the interpreter.

## Everyday workflow for an enhancement

```bash
git switch -c feature/walk-forward      # 1. branch
# ... edit code, add tests in tests/ ...
python -m pytest                        # 2. test locally
python -m quantdesk                     #    and try it in the app
#  3. describe the change under "## [Unreleased]" in CHANGELOG.md
git add -A && git commit -m "Add walk-forward testing"
git push -u origin feature/walk-forward # 4. CI runs the tests on all three OSes
```

Open a pull request on GitHub, check CI is green, and merge it into `main`. Small solo
changes can go straight to `main` too; CI still runs.

**Strategies you're only experimenting with** don't need a release at all: put them in
`~/.quantdesk/plugins/` and use *Plugins → Reload plugins*. Move one into
`quantdesk/strategies/` when you want it shipped to every install.

## Releasing an update

```bash
git switch main && git pull
python scripts/release.py 0.2.0          # runs tests, bumps version, dates CHANGELOG, commits, tags
git push origin main --follow-tags       # starts the Release workflow
```

No terminal handy? Bump `__version__` and the CHANGELOG in a normal commit, then on GitHub
open **Actions → Release → Run workflow** and enter the version (e.g. `0.2.0`). It builds and
tags the release the same way.

About 10–15 minutes later the release is on
`https://github.com/swapnikkota/quantdesk/releases`, with:

| Asset | Used by |
|---|---|
| `QuantDesk-macOS-arm64.zip` (+ `.sha256`) | Mac app installs and updates |
| `QuantDesk-Windows-x64.zip` (+ `.sha256`) | Windows installs and updates |
| `quantdesk-X.Y.Z-py3-none-any.whl` | `pip` installs |

Every installed app checks on launch, shows the CHANGELOG notes for the new version and
installs it when you click **Update and restart**. If a release workflow fails (tests or the
smoke test), nothing is published. Fix the problem and run `scripts/release.py` with the
next patch number.

Version numbers: bump the last number for fixes (0.2.0 → 0.2.1), the middle one for new
features (0.2.1 → 0.3.0).

## How the in-app updater works

`quantdesk/updater.py`

1. Reads `https://api.github.com/repos/swapnikkota/quantdesk/releases/latest` (no token needed
   because the repo is public). Draft and pre-releases are ignored.
2. If the tag is newer than the running version, shows the release notes with
   *Update and restart*, *Later* or *Skip this version*.
3. Downloads the zip for this platform and checks it against the published SHA-256.
4. Starts a small helper script, then quits. The helper waits for the app to exit,
   swaps in the new `QuantDesk.app` (keeping the old one until the swap succeeds), and
   reopens it. Log: `~/.quantdesk/updates/update.log`.

When running from a git checkout, the updater tells you to `git pull` instead of
replacing anything. Settings, API keys, the data cache and your plugins live in
`~/.quantdesk/`, so updates never touch them.

Turn the launch check off under *Help → Check for updates on launch*.

## Building the app locally

```bash
pip install pyinstaller
pyinstaller packaging/quantdesk.spec --noconfirm
open dist/QuantDesk.app
QUANTDESK_SMOKE_TEST=1 dist/QuantDesk.app/Contents/MacOS/QuantDesk   # quick self-check
```

## Code signing (optional, later)

The app is ad-hoc signed, not notarized, so macOS warns the first time you open a
downloaded copy (see README). Updates installed by the app itself don't trigger that warning.
To remove the warning for everyone, join the Apple Developer Program, add the
signing certificate and notarization credentials as GitHub secrets, and replace the
`codesign --sign -` step in `release.yml` with a Developer ID signature followed by
`xcrun notarytool submit --wait` and `xcrun stapler staple`.
