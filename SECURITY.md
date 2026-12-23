# Security policy

## Reporting a vulnerability

**Never describe a security bug in a public GitHub Issue.**

Report it with **GitHub Security Advisories**, which only the maintainer reads (it takes a GitHub account): https://github.com/BrainInBox/brain-in-a-box/security/advisories/new

If GitHub does not let you write there, open an Issue that says only that you have a security report, without any detail: the maintainer answers with a private way to send it.

Include in the report:
- Steps to reproduce
- Impact (what an attacker could do)
- Suggested mitigation if you have one
- Whether you'd like credit in the fix announcement

## Response

The maintainer is one person. Reasonable response targets:
- **Acknowledgment**: within 72h
- **Triage + severity**: within 1 week
- **Fix or mitigation**: depends on severity (critical = days, low = weeks)

## What's in scope

- The `install.sh` and `install.ps1` scripts (running them on a clean Mac, PC or Linux machine shouldn't be exploitable), and what `install.sh` runs as root on Linux (apt, after a yes)
- The hooks (`engine/hooks/*.py`) — they execute on every Claude Code session
- The nightly script (`engine/nightly/gbrain-nightly.sh`) — runs from launchd on a Mac, a systemd user timer (or cron) on Linux
- What the installers add to your other agents (`engine/harness/`: Hermes, OpenCode, Gemini CLI, Antigravity)
- `gbq` (`engine/bin/gbq`, `engine/search/`) — reads your notes, keeps an index of them, and runs your local gbrain
- Path-traversal / injection in any of the above

## What's NOT in scope (upstream projects)

- **GBrain** (garrytan/gbrain) — report to the gbrain project directly
- **gstack** (garrytan/gstack) — report to gstack project
- **Voyage AI** (the embedding API, ZeroEntropy on installs from before 0.3) — report to voyageai.com (or zeroentropy.dev)
- **Claude Code** itself — report to Anthropic

## What's NOT a vulnerability

- A friend you added as collaborator can push code (that's collaboration, not a vuln — see the README discussion on trust models)
- The brain content is readable to whoever has access to your machine (it's plaintext markdown, by design)
- At the start of every conversation, the names of your latest notes go to your agent's provider, with your rules and latest lessons, never what is in them (`engine/hooks/_carte.py`; a note or a folder whose name starts with `_` or `.` is not named)
- An attacker with shell access on your machine can read `~/.gbrain/config.json` (file is `0600`, but root or your own user can still read it — that's local-trust scope)

## Claude Code: what it may do without asking

The installers add to `permissions.allow` in `~/.claude/settings.json` the right to read the brain
(`Read(<your brain>/**)`) and to search it (`gbq query`, by its name and as `~/.local/bin/gbq`). That
holds in every folder, a project you do not trust included. Nothing else is given: to write a note, to
read outside the brain (by `..` or by a link in it too), to run another `gbq` command, or `gbq` in
PowerShell, Claude Code still asks. Writing asks on purpose: what enters the brain is read again by
later sessions, so you see it first.

A `deny` or `ask` rule of yours about the brain or `gbq` is enough: the kit then adds nothing. A rule
you take out, with `/permissions` in Claude Code, stays out until you choose Claude Code again
(`./install.sh --agents claude`, `-Agents claude` on Windows).

## Codex: one hook, approved for you

A Codex found on the machine gets the brain like your other agents (`--harness none` leaves them all
out). Codex asks before it runs a hook it does not know, so the installer **approves the kit's hook
for you**, and says so on screen:

- the hook is one entry at the end of `~/.codex/hooks.json`: `agent-bridge.py --agent codex`, at the
  start of a session. It gives Codex what your other agents get: where the brain is, your rules, your
  latest lessons, the names of your latest notes;
- the approval is one `[hooks.state."…"]` table at the end of `~/.codex/config.toml`. It covers the
  hook's command line, not the script's content;
- the rest of both files is kept to the byte, with a copy of each next to it (`.bak-<date>`, readable by
  you only). Codex is asked to read its settings before and after: when it cannot, both files are put
  back. The kit never rewrites a file it cannot simply add to: it leaves it alone, and says so.

See the hook, or turn it off, with `/hooks` in Codex. Off, it stays off, even after another hook moved
it; deleted from `hooks.json`, it stays out. The kit approves its own line and no other: an entry of
the kit's you changed is yours to approve. On Windows that line names Python: after Python moved, the
next night points it at the new one and approves it again.

While the hook is on, the evening's reflection reads the conversations you have in Codex
(`~/.codex/sessions`) as it reads Claude Code's: passwords and keys masked, then sent to Claude, which
writes your journal.

On macOS and Linux the kit also lets Codex run `gbq query` without asking, outside its sandbox, and
only for `~/.local/bin/gbq` (`~/.codex/rules/brain-in-a-box.rules`). gbq starts this search from `/`,
so nothing a session writes in its folder (a `bunfig.toml` whose preload Bun would run, a `.env`, a
`tsconfig.json`) reaches gbrain. Don't give Codex your home folder as its workspace: its
sandbox would then let a session rewrite `~/.local/bin/gbq` itself, which the rule runs. On Windows
there is no such rule, and Codex asks before every gbq: gbq is `gbq.cmd` there, and `cmd.exe` reads its
arguments again (an `&` in them would start a second command).

To take all of it out: delete the `agent-bridge.py` entry in `~/.codex/hooks.json`,
`~/.codex/rules/brain-in-a-box.rules`, and the block from `<!-- brain-in-a-box -->` to
`<!-- /brain-in-a-box -->` in `~/.codex/AGENTS.md`. The kit puts none of them back by itself. The
approval left in `config.toml` runs nothing without its hook. In your vault, `AGENTS.md` only sends
Codex to the vault's `CLAUDE.md`.

## Codex in Claude's place (built, not open on any system yet)

`--agents codex` (`-Agents codex` on Windows) will have Codex write the evening summary and the night
review. Until it opens, Claude alone writes them.

On Windows, Codex reads system settings from `%ProgramData%\OpenAI\Codex`, a folder any account can
create when it is missing. The evening summary and the night review do not ask Codex while that folder,
or `%ProgramData%\OpenAI`, exists and could be changed by an account other than SYSTEM and the
administrators. The full picture of what Codex can and cannot do with your brain comes with Codex's
opening (docs/proposals/codex.md).

## Hardening recommendations (for users)

- Enable FileVault on your Mac (encrypts the vault at rest)
- Don't share your `~/Documents/Brain` over insecure channels
- If you set up team mode (BrainCo), use a private GitHub repo and audit who has access
- Never put secrets in the vault — references only (Keychain entries, file paths, env var names)

## Credit

Vulnerability reporters who follow this policy get credit in the fix release notes, unless they opt out.
