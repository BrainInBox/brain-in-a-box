# Contributing to brain-in-a-box

Thanks for wanting to make this better. The project is small, the workflow is straightforward.

## Quick rules

- **macOS, Windows and Linux.** The nightly and the reflection run from `launchd` on a Mac, the Task Scheduler on Windows (`install.ps1`), systemd user timers on Linux (cron where the user's systemd does not answer: WSL, containers). Linux is Debian and Ubuntu first (tested on Ubuntu 24.04); another distribution, open an issue first.
- **One concern per PR.** Schema change in one PR, doc change in another. Easier to review, easier to revert.
- **No secrets, ever.** Not in the vault, not in tests, not in code. Nothing in the repo scans for them, so read your own diff before pushing.
- **Match the existing style.** Concise English, no corporate fluff. Read what's there before writing.

## Workflow

The `master` branch is protected: no direct push, no force-push, no deletion. Every change goes through a PR.

```bash
# 1. Branch from master
git checkout master && git pull --ff-only
git checkout -b <type>/<short-name>     # e.g. fix/yaml-validation, feat/ollama-variant

# 2. Make your change

# 3. Run tests locally BEFORE pushing
bash test-hooks.sh                       # ends on "All hooks healthy"
python3 -I -m unittest discover -s engine/tests
bash -n install.sh                       # syntax check on every shell script you touched

# 4. Push + open PR
git push -u origin <your-branch>
gh pr create                             # or use the GitHub UI

# 5. CI runs automatically (.github/workflows/test.yml, on macOS, Linux and Windows)
#    All checks must pass. 1 review approval required before merge.
```

## Releasing a version (maintainer)

Raise `VERSION` in a PR. Once it is merged, tag that commit with the same number (`v0.3.1` for `0.3.1`) and push the tag: within a day, every kit installed offers it to its owner. A tag whose commit says another number in `VERSION` is refused by `brain-update`.

A `v*` tag reaches everyone with no other review: before the first one, a GitHub ruleset must let the maintainers alone create, move or delete these tags.

## What you can contribute

- **Hook fixes** (`engine/hooks/*.py`) — fixes welcome, ping if behavior change
- **New skills** (`skills/<name>/SKILL.md`, installed in `~/.claude/skills`)
- **Docs** (`README.md`, `CONTRIBUTING.md`, this one) — clarity > completeness
- **CI improvements** (`.github/workflows/`) — make tests faster, add coverage
- **Other Linux distributions** (open an issue first: `install.sh` installs Debian packages with apt)
- **Ollama variant** (`engine/bin/gbq`, install.sh) — opt-in offline embeddings
- **Translations** (vault-skeleton templates) — keep the structure, swap the prose

## What NOT to contribute

- New folders in `vault-skeleton/` without strong rationale (the schema is meant to stay stable)
- Heavy dependencies (the install is bash + python3 + bun + git; keep it light)
- Telemetry, analytics, or any phone-home (nothing about a person goes to the authors, by design)

## Where to ask first

- **Vision, scope, "is this aligned with the roadmap?"** → open an Issue with the feature template, before coding
- **Bugs** → open an Issue using the template
- **Security vulnerabilities** → see [SECURITY.md](SECURITY.md), never described in an Issue

## A note on the maintainer's bandwidth

This is a side project of one person. PRs that are tight, tested, and aligned get merged fast. PRs that need a lot of back-and-forth may sit. If your PR has been quiet for >2 weeks, ping it.
