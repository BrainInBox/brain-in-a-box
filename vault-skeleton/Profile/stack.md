# Stack — tools, memory, env

> Cette note liste, pour Claude, tes outils et ce qui est installé sur ton ordinateur. Rien à remplir.
>
> Capability brief. Everything below is AVAILABLE. Partly filled in by the onboarding.

## Machine
- {{MACHINE}} · user `{{USER}}` · home `~`

## Memory — GBrain (installed by brain-in-a-box)
- **Search**: `~/.local/bin/gbq query "<question>"` asks both searches below; its first line says which answered
  - ⚠️ Always `gbq`, never `gbrain query` directly: busy or broken, gbrain alone answers nothing
- By words: `~/.brain-search/` (no key, up to date at every question)
- By meaning: GBrain, `~/.gbrain/brain.pglite` (Voyage AI embeddings when a key is set); its code is `~/DEV/gbrain` (clone of garrytan/gbrain)
- **Nightly** (04:00; launchd `com.{{USER}}.gbrain-nightly` on macOS, the `gbrain-nightly` systemd user timer or cron on Linux): self-update GBrain (smoke-tested, auto-rollback if broken) → night check → commit vault → sync → embed → `brain-verify`: the notes changed last must come back
- **Self-update catch-up** (SessionStart hook, once/day): if the machine missed the 04:00 run, the first Claude Code session of the day triggers it in the background — see `Profile/memory.md` for the last result
- Voyage AI key: in `~/.gbrain/config.json` (field `voyage_api_key`, file mode 600); older installs use `zeroentropy_api_key`

## Brain hooks (global, `~/.claude/hooks/brain/`)
- `correction-detector.py` (UserPromptSubmit) — Rule #1
- `session-logger.py` + `session-indexer.py` (Stop) — logs in `~/.claude/logs/`
- `session-recap.py` (Stop) — `Journal/YYYY-MM-DD.md`
- `daily-reflection.py` (cron) — semantic summary in `memory.md`
- `gbrain-update-check.py` (SessionStart) — daily gbrain self-update catch-up

## My tools / access
{{MY_TOOLS}}

## Secrets rules
- NEVER commit: `.env*`, `*.pem`, `*.key`, `credentials.json`, tokens
- Reference where things live, not the values
