# brain-in-a-box

A **personal second brain** for Claude Code — and a **shared memory layer for mixed AI + human teams**. One command to install. Markdown vault (browsable in Obsidian) + auto-capture hooks + semantic memory (GBrain). Composes with any agent stack: [gstack](https://github.com/garrytan/gstack), [openclaw](https://github.com/openclaw/openclaw), [Hermes](https://github.com/NousResearch/hermes-agent), or plain Claude Code — they all read and write the same vault.

Everyone gets the **same engine**, with **their own data**: plain files on their own computer. What leaves it is listed under [Security / privacy](#security--privacy).

## What's inside

| Layer | What |
|---|---|
| **Vault** (`~/Documents/Brain`) | Your markdown notes: Profile · **Team · Agents · Decisions · Skills** · Journal · Projects · Clients · Resources |
| **Skills** (`~/.claude/skills`) | `brain-boost` (what the setup does, how to grow it safely) · `controle` (the night check: what it fixed, undo, GBrain updates) · `importer-memoire` (what ChatGPT or Claude knows of you, from their export or a copy-paste, into the brain) · `quick-research` · `html-artifact` · `convert-documents-to-markdown`. Installed with the box; a skill of yours with the same name, or one you edited, is never overwritten |
| **Hooks** (`~/.claude/hooks/brain`) | Auto-capture: corrections → `lessons.md`, sessions → `Journal/`, summaries → `memory.md` |
| **The search** (`gbq query "..."`) | Two at once: by words, always there and up to date with the note written a minute ago (`~/.brain-search`); by meaning, with [GBrain](https://github.com/garrytan/gbrain) (`~/.gbrain`) and a Voyage AI key. When one of them is down, the other answers and the first line says so |
| **Nightly** (launchd 04:00; Linux: a systemd user timer, else cron) | update GBrain → night check → back up the vault → sync → embed → proof that the notes changed last come back. Windows: Task Scheduler 04:00, catches up when the PC wakes |
| **Backup** (in the nightly) | your notes are committed in the vault's git, joined with what another computer sent, and pushed to its `origin` when it has one. A text file with a password or a key in it (a note, a `.env`, a browser's export of passwords) stays out, as it is on your disk, and the next session names it; Word, Excel and PDF files are not read. It refuses to push to a repository anyone can read. Two versions of the same lines wait for you, both untouched |
| **GBrain updates** (in the nightly) | once a week at most, the newest release that gbrain has declared stable and this machine has known for at least 7 days: never master, never lower, with the exact Bun gbrain's release uses (checksum verified). Code, Bun, config and brain are snapshotted first; if `gbrain doctor` fails after the switch, or the search by meaning no longer answers, all of it is restored. A new install starts at the release CI tests (`engine/gbrain-pin.json`) |
| **Night check** (in the nightly, `/controle`) | Fixes what is safe by itself, one git commit per fix: masks passwords and keys written in clear (the value stays in a local quarantine, outside the vault, never pushed, 30 days or as long as its mask is in a note), puts a warning above commands that erase things, removes hidden characters, moves `memory.md` entries older than 15 days to `Profile/Archive/`, sets aside duplicate or pasted lessons, deletes exact copies (frontmatter included) and notes that never had any text, title or property of yours, unless something links to them, repairs broken frontmatter. A note that lost most of its text is pointed out, never removed. With Claude Code logged in, Claude (no tools, masked excerpts) also points out contradictions and replaced decisions; the script checks its quotes and writes the warnings. The rest is listed in `Profile/controle.md`. A vault without git, or in the middle of a merge or rebase, is left untouched |
| **Session start** (SessionStart) | silence, or one line, in your language, when something needs you: a password or a key to change, what the backup left out, could not save or has not sent for three days, a note that lost all its text (said once), a job that failed or stopped (the summary of the day failing for 24 h, no check for 48 h, no update check for 72 h) and, once a week, notes that nothing saves or that are nowhere but on this computer. Once, the day after: the sentences of yours that the evening kept (**Reflection**, below), which the agent tells you in your language. When a new version of the kit is out, it says so in one sentence. Then, in every session wherever it starts (again after `/clear` and a compaction): where the brain is, the language to speak (a fixed name: `soul.md`'s, else the computer's) and, from `lessons.md`, your rules (the bullets under `## Rules`: they hold for good and come whole, 4,000 bytes at most) then your latest lessons, each one cleaned, framed as notes not orders, the names of your latest notes (4,500 bytes at most), so that the agent opens the right one, and last what to write down (a correction, a lasting preference, a decision, in any language), 9,900 bytes at most in all; a line that may not come from you is held back until you say so. In the background, the day's first session does the night that was missed (computer off at 04:00) or sends the notes it could not, and a GBrain update check starts when none succeeded for 36 h |
| **Reflection** (launchd or systemd/cron 12:00 + 23:00) | LLM summary of the day's sessions (23:00 to 23:00) and your git commits → `Journal/` + the day's entry in `memory.md` (the night check archives entries older than 15 days) + what you asked for good that no agent wrote down, in `lessons.md`: your own sentences, found word for word in what you typed to Claude Code, Codex or OpenCode 1, five a day at most. Claude answers with no tool; the script writes. Secrets masked before sending; a failing run pins a warning in `memory.md`. On Sonnet (a Pro plan's limits); the evenings missed (computer off at 23:00) are caught up at the next run, 3 days back at most; the journal in your language. An older day: `daily-reflection.py --day YYYY-MM-DD` (`--dry-run` to preview) |
| **Weekly lint** (launchd or systemd/cron Monday 08:00) | Verifies the whole pipeline (doctor, lint, orphans, nightly freshness) → 🟢/🟠/🔴 verdict pinned in `memory.md` + report in `Profile/lint.md` |

It runs on your computer, in the agents you already use and in jobs at set hours. No bot, no server, no shared cloud.

## Install (per person)

### The Brain, one command

macOS and Linux: from this repository, `./install.sh` (`--help` lists its options). Windows: the line below.
It installs the vault, Obsidian, GBrain, the nightly, and the hooks of Claude Code, then:

- **your brain is added to Obsidian's list of vaults**, never while Obsidian is running. A new Obsidian opens on
  it; one that has vaults already still opens on yours. A brain you take off that list stays off.
- **the other agents found on the machine get the same brain**: Hermes, OpenCode, Gemini CLI,
  Antigravity and Codex. Each one receives, at the start of a session, where the brain is, your rules, your latest lessons
  and the names of your latest notes;
  what you correct goes to `lessons.md` and the session to `Journal/`. Their own settings are kept (a copy
  is made before a file is changed), and nothing is added to an agent that is not there. Orca runs these
  agents: it has nothing of its own to wire. `--harness none` wires none of them, `--harness hermes,gemini`
  only those (Windows: `-Harness`; both: `BIAB_HARNESS`); an agent that already gets your brain keeps it, and
  the installer says how to take it out. Codex asks before it runs a hook it does not know: the kit approves
  its own for you, and says so. Your journal is still written by Claude, not by Codex (`--agents codex` is not
  open yet).
- **the memory is asked for your latest notes**, and they must come back. When they do not, the installer's
  last lines say so, with the reason and the command to run again: `brain-verify`. It also says whether the
  search by meaning works, and what to do when it is down. Every night asks again: after two bad ones in a
  row, Claude's first line of the morning says it.

The window that installs without a terminal (the macOS, Windows and Linux app, in French) is a separate
product, on a branch of its own: `app`.

### Windows

Press **Win + R**, paste this line, press **Enter** (it works the same pasted in PowerShell or the Command Prompt):

```
powershell -NoExit -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/BrainInBox/brain-in-a-box/master/install.ps1 | iex"
```

That's all. It installs what's missing (Python, Git, Bun, Claude Code, Obsidian — per-user, no admin rights when the package allows it) and the same memory as on macOS (GBrain), sets up your brain in `Documents\Brain`, and prints the next steps. Along the way it offers to add a [Voyage AI](https://dashboard.voyageai.com) key so your brain finds notes by meaning; press Enter to skip, search then works on keywords, and running the line again later adds the key. Run the same line again to update. You need a Claude **Pro or Max** plan to use Claude Code.

Prefer to read the code first? Download the repository (**Code → Download ZIP**), extract it, read it, then run `powershell -ExecutionPolicy Bypass -File install.ps1` from the extracted folder: it uses those files and downloads nothing else from this repo. Started without a console (from an app, a script), it asks nothing: set `VOYAGE_API_KEY` in that process to give the key.

GBrain starts at the release the Windows CI tests (`engine/gbrain-pin.json`), then the nightly updates it, as on macOS; running the install line again never moves it back down. If it cannot be installed (no network, a locked-down PC), or stops answering, `gbq query` answers by words and says so: search never goes away. Details in [the port notes](docs/proposals/windows-port.md); the install log is `~\.brain-in-a-box\install.log`.

### macOS

Requirements: [Claude Code](https://code.claude.com/docs/en/setup). Optional: a [Voyage AI](https://dashboard.voyageai.com) key, so your brain finds notes by meaning, not just keywords. Voyage asks for a card (without one it allows 3 requests a minute); 200M tokens are free and a personal brain uses well under 1% of that.

```bash
git clone https://github.com/BrainInBox/brain-in-a-box.git
cd brain-in-a-box
./install.sh        # offers to add a Voyage key (Enter skips), installs everything, overwrites nothing
```

Then the onboarding (15 min, fills in your profile):
```bash
cd ~/Documents/Brain && claude
# paste the line the installer printed at the end:
# "Read <path-to-brain-in-a-box>/onboarding/ONBOARDING.md and run it to personalize me."
```

`install.sh` also installs **Obsidian** (if you don't have it) so you can browse your brain visually: open it, your brain is there. If not, "Open folder as vault" → `~/Documents/Brain`.

**Verify your install** any time (safe, runs in a throwaway temp dir — never touches your real brain):
```bash
./test-hooks.sh    # runs all hooks + gbrain self-update end-to-end, reports pass/fail
```

### Linux (Debian, Ubuntu)

Tested on **Ubuntu 24.04** x86-64 (CI and the nightly field tests). Expected to work on Debian 12+, Ubuntu 22.04+ and their derivatives (Mint, Pop!_OS), x86-64 or arm64, WSL 2 included. A fresh Ubuntu desktop has no git or curl, and Bun's installer needs unzip:

```bash
sudo apt install -y git curl unzip
git clone https://github.com/BrainInBox/brain-in-a-box.git
cd brain-in-a-box
./install.sh        # as yourself, not with sudo: everything goes in your home folder
```

It installs Bun, GBrain and Claude Code (Anthropic's official installer) in your home folder, and runs `sudo` only after you say yes in the terminal: to install a missing package (python3 3.9+, git, curl, unzip, procps, with apt-get), to turn on lingering, or to install Obsidian. Started without a terminal (a script, an app), it asks nothing: it prints the exact command and goes on, or stops when a prerequisite is missing. Then the onboarding, as on macOS.

- **Scheduled jobs**: systemd user timers (`gbrain-nightly`, `brain-reflection`, `gbrain-lint` in `~/.config/systemd/user`; see them with `systemctl --user list-timers`). A time missed while the computer was off runs at the next start. They run while you are logged in; say yes to *lingering* (`loginctl enable-linger $USER`) for them to run logged out too, on a server for instance. Where your user has no systemd (WSL without `systemd=true` in `/etc/wsl.conf`, a container), the installer uses cron instead and says so: lines between `# >>> brain-in-a-box` markers in your crontab, the rest of it untouched. Cron does not catch up a missed time (your first session then does the night), and its service must run (`sudo service cron start` on WSL).
- **Obsidian**, on Debian or Ubuntu x86-64: its official `.deb` (pinned version, SHA-256 checked), installed with `sudo apt-get` once you say yes, else the one line to paste. Not the AppImage: Ubuntu 24.04 lacks the libfuse2 it needs, and restricts the user namespaces of Electron's sandbox, so it would only run with `--no-sandbox`. On arm64 (no `.deb`) or another distribution: [obsidian.md](https://obsidian.md/download), or `flatpak install --user flathub md.obsidian.Obsidian`.
- **Other distributions** (Fedora, Arch…): `install.sh` runs there too, untested; it names a missing prerequisite instead of installing it.
- `gbq` and the nightly scripts are bash: no zsh needed.

## Optional: gstack (23 AI specialists)

Garry Tan's [gstack](https://github.com/garrytan/gstack) ships 23 Claude Code skills (a "virtual engineering team": CEO, eng manager, designer, reviewer, QA, CSO, release engineer…). brain-in-a-box installs it alongside on request — they compose: gstack's specialists work, brain-in-a-box captures and remembers.

```bash
./install.sh --with-gstack
```
You get slash commands like `/office-hours`, `/plan-ceo-review`, `/review`, `/qa`, `/retro`, `/investigate`, `/cso`, `/learn` (and 15 more). All read your vault for context, all can write decisions/learnings back into it.

## Team-first vault — humans & agents side by side

The vault treats **humans** (`Team/`) and **AI agents** (`Agents/`) as first-class entities with the same schema. New teammate, human or AI, gets a file. Any agent can query "who knows X" and get a unified answer.

Decisions live in `Decisions/` (one file per decision, with options + trade-offs + status) — answer "why did we choose X?" six months later in one query. Procedures live in `Skills/` in [gstack's SKILL.md format](https://github.com/garrytan/gstack) (YAML frontmatter + triggers + workflow): the team's library, searchable with `gbq`. Claude Code only *runs* skills from `~/.claude/skills/<name>/SKILL.md`, so copy one there when it should trigger on its own.

In team mode, all of these federate with the company vault (`BrainCo/`) — your personal entities stay personal, your shared ones are searched across the org.

## Team mode (company)

Beyond the personal brain, a team can share a **company brain** (decisions, projects, clients, processes, "who does what") — each member still keeps their personal brain. Architecture: the company brain is a **private Git repo**, added as a 2nd GBrain source (`company`) on each member's machine, **git-pulled nightly**. Nothing else to host: each member has a full copy, the shared one is on your git host.

**Admin (once)**:
```bash
cd brain-in-a-box && ./setup-company.sh          # scaffold + git init
cd ~/Documents/BrainCo
gh repo create <org>/brain-company --private --source=. --push
```

**Each member**:
```bash
git clone https://github.com/BrainInBox/brain-in-a-box.git && cd brain-in-a-box
./install.sh --company https://github.com/<org>/brain-company
```
They then have their personal brain **+** the `company` source (federated → found by `gbq query`, or targeted via `--source company`).

**Contributing (open contribution)**:
```bash
cd ~/Documents/BrainCo
# edit/add a .md (decision, project note, client sheet)
git add -A && git commit -m "decision X" && git push
```
Each member's nightly pulls the team's contributions + re-indexes.

## Daily usage

- **Live your life** in Claude Code: the corrections you give are captured in `lessons.md`, your sessions summarized in `Journal/`. Zero effort.
- **Recall**: `gbq query "what did we decide about X?"` → answer from your memory, with the source.
- **Skills**: ask Claude to write down a way of working you repeat, or one found in an article. Keep it in `~/Documents/Brain/Skills/` (searchable), and copy it to `~/.claude/skills/<name>/SKILL.md` when Claude Code should use it on its own. The `brain-boost` skill walks you through it.
- **Code search**: `gbq code-def <symbol>` / `code-refs <symbol>` (when you indexed a code repo as a source). Any other gbrain command works through `gbq` too; those that write with a model, such as `gbq brainstorm "<question>"`, need a key for it, which the installer does not ask for.
- **In the morning**: Claude's first line speaks of the night only when something needs you. `/controle` says what the night check did; `/controle annuler <ID>` undoes one fix (the IDs are in `Profile/controle.md`), `/controle annuler derniere-nuit` the whole night (masked secrets stay masked: each one comes back on its own, by its ID), `/controle pause` stops the fixes and keeps the report.

## Get the most out of it

Read [PHILOSOPHY.md](PHILOSOPHY.md): nine habits that turn Claude from an advisor into an operator. Not sure where to start? Ask Claude *"what can you do for me?"*: the `brain-boost` skill answers.

**The magic prompt.** Paste it in a new session, one topic at a time:
> Looking at all the work and tasks I've given you about **<topic>**, what can we automate? Posting, writing, research, scheduling, whatever makes sense. And what would the setup look like?

- **Show, don't describe**: paste a screenshot (Ctrl+V on macOS, Alt+V on Windows) or drag a file or a PDF into Claude Code.
- **Talk instead of typing**: your computer's dictation works in the prompt (Windows: Win+H, macOS: press Fn twice).
- **Teach it once**: "from now on…" or "never…", said in any language, is written to `lessons.md` at once, or in the evening if the agent let it by, and applies to every future session.
- **One automation a week**: automate one chore end to end, live with it, then take the next.

| You are… | Start with |
|---|---|
| Creator / marketer | the magic prompt, `html-artifact` for visual pages, screenshots for feedback |
| Student / researcher | `quick-research`, `convert-documents-to-markdown`, PDFs read directly |
| Ops / business | recurring reports, one file per decision in `Decisions/`, app connections (`brain-boost` explains) |
| Developer | everything, plus `./install.sh --with-gstack` on macOS |
| Personal life | "fix this for me", a screenshot of what's broken, dictation |

## Security / privacy
- **Your vault, your index and your key are files on your computer.** What leaves it:
  - to the company behind each of your agents, what that agent reads: where your brain is, your rules, your latest lessons and **the names of your latest notes** at the start of every conversation, then the notes it opens. To keep a note or a folder off that list, start its name with `_` or `.`;
  - to Claude, the day's conversations (the ones you have in Codex too, once it gets your brain), your git commits and excerpts of your notes, for the journal and the night check. The passwords and keys the kit recognises are masked first;
  - to Voyage AI, with a Voyage key, the text of your notes (the company's too, in team mode) and of your searches, to compute embeddings: in its dashboard, set Organization → Terms of Service to "Opted Out" so it is not used for training. Installs from before 0.3 keep ZeroEntropy;
  - to the git `origin` of your vault, if you give it one, your notes.

  Nothing goes to the authors of this project: the kit only asks GitHub which versions are out.
- **Claude Code reads and searches your notes without asking**, from any folder: the installer gives it that right in `~/.claude/settings.json`. Reading only: before it writes a note, it asks, and shows you the text. To take the right back, `/permissions` in Claude Code; it stays off until `./install.sh --agents claude`. Installed with the app, it comes with the next update.
- **Codex runs the kit's hook without asking**, and on macOS and Linux searches your notes (`gbq query`) without asking: the installer approves that one hook for you in `~/.codex/config.toml`, and says so. `/hooks` in Codex shows it and turns it off; off, it stays off, and the evening no longer reads what you say there. Details in [SECURITY.md](SECURITY.md).
- What you write to OpenCode, Gemini CLI and Antigravity is kept for seven days on this computer (`~/.brain-in-a-box/said`: outside the vault, readable by you only, passwords and keys masked). The reflection reads it in the evening, and so sends it to the AI that writes your journal, like your Claude Code conversations. It takes no rule from Gemini CLI, Antigravity and OpenCode 2, which do not tell what you typed from the text of a command, or from what a program sent. What you say in OpenCode to a model that runs at home is not kept, and the journal only notes that you talked, and in which folder. Such a model is known by its address: this computer, a private network or Tailscale.
- Never a secret in the vault. The global `CLAUDE.md` directives tell your agents so, and the night check masks the passwords and keys it recognises before your notes are committed; any other text file with one in it stays out of the backup (Word, Excel and PDF files are not read). One that was already committed stays in git history, and wherever the vault was pushed: the report tells you to change it. Keep secrets in your password manager or Keychain and write down where they live, never the value.
- The night check never pushes, never rewrites git history, never follows a link out of the vault, and never lets Claude write: Claude only points at quotes, the script checks them and writes fixed sentences.
- The reflection and the night check call Claude only through your claude.ai subscription, never an API key (it would be billed). On a machine without a browser (a server, a VM), run `claude setup-token` and save the token it prints, alone on its line, in `~/.brain-in-a-box/claude-oauth-token`, readable by you only (`chmod 600`). It counts as your subscription: they read it when they ask Claude and give it to Claude alone, never to the other steps of the night (gbrain included) nor to a log. Do not put it in the scheduled jobs' environment: `launchctl setenv` would hand it to every program of your session.
- **Found a security issue?** See [SECURITY.md](SECURITY.md) — please use GitHub Security Advisories, not public Issues.

## Contributing
PRs welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow (the `master` branch is protected — every change goes through a PR). MIT licensed (see [LICENSE](LICENSE)). Changelog tracked in [CHANGELOG.md](CHANGELOG.md).

## Updating & undo

When a new version is out, your agent says so in one sentence and offers to install it. Say yes, or run it yourself, on any system:
```bash
~/.local/bin/brain-update   # Windows: brain-update
```
It installs that version with the usual installer (a few minutes), asks your memory a real question and says how it went in one line. If it fails, it says so, and whether your memory still answers.

- **Never without your yes.** Once a day at most, the kit reads the version tags of this repository on GitHub; nothing is downloaded before you agree.
- **What you changed is kept.** macOS and Linux: a file you changed, a timer or cron line included, stays, and the new version waits in `~/.brain-in-a-box/pending`. Windows: it is copied to `~\.brain-in-a-box\backups\<date>\` before being replaced. Either way the installer lists them.
- **What you took out stays out**: a hook in `settings.json`, a skill, the block in `CLAUDE.md`, a job of the night. The installer names each one, with the command that puts it back. With none of the kit's hooks left, it takes itself for a first install, and puts everything back.

Installed before 0.3? Update once by hand, the next ones are offered: `cd brain-in-a-box && git pull && ./install.sh`; on Windows, the install line again.

Undo any part. Your vault (`Documents/Brain`) is never touched by these:

| What | macOS (Linux: the same, except where said) | Windows (PowerShell) |
|---|---|---|
| The other agents | Hermes: `hermes plugins disable brain-in-a-box`. OpenCode: `rm ~/.config/opencode/plugins/brain-in-a-box.js`. Gemini CLI and Antigravity: delete the `brain-in-a-box` entries in `~/.gemini/settings.json` and `~/.gemini/config/hooks.json`. Codex: turn the hook off with `/hooks`, or delete the `agent-bridge.py` entry in `~/.codex/hooks.json`, and delete `~/.codex/rules/brain-in-a-box.rules`. Then, so that they stop reading your notes, delete the block from `<!-- brain-in-a-box -->` to `<!-- /brain-in-a-box -->` in `~/.gemini/GEMINI.md` (Gemini CLI and Antigravity both read it), in `~/.codex/AGENTS.md` and in `~/.config/opencode/AGENTS.md` if you have one (without it, OpenCode reads `~/.claude/CLAUDE.md`, as Claude Code does). The installer does not put back what you removed | the same files, under your profile |
| Hooks | `rm -rf ~/.claude/hooks/brain`, then remove their entries in `~/.claude/settings.json` | `Remove-Item -Recurse ~\.claude\hooks\brain`, same for `settings.json` |
| One skill | `rm -rf ~/.claude/skills/<name>` | `Remove-Item -Recurse ~\.claude\skills\<name>` |
| Scheduled jobs | `launchctl bootout gui/$(id -u)/com.$USER.gbrain-nightly; rm ~/Library/LaunchAgents/com.$USER.gbrain-nightly.plist` (same for `brain-reflection`, `gbrain-lint`). Linux: `systemctl --user disable --now gbrain-nightly.timer brain-reflection.timer gbrain-lint.timer`, or `crontab -e` and a `#` before each line of the `brain-in-a-box` block (deleted, it is written again by the next install) | `Unregister-ScheduledTask BrainNightly, BrainReflection -Confirm:$false` |
| GBrain and its index | `rm -rf ~/DEV/gbrain ~/.gbrain ~/.brain-search` | `Remove-Item -Recurse ~\DEV\gbrain, ~\.gbrain, ~\.brain-search`; Bun: Settings → Apps → Bun |
| Global directives | in `~/.claude/CLAUDE.md`, delete the block from `<!-- brain-in-a-box -->` to `<!-- /brain-in-a-box -->` | same file |

## Not included (on purpose)
- No Telegram bot — separate add-on.
- No search by meaning without Voyage AI. Without a key, the search by words runs on your computer and sends nothing.
