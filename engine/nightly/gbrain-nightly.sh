#!/usr/bin/env bash
# brain-in-a-box nightly maintenance (generic, no Hermes).
# Invoked at 04:00 by launchd on macOS (com.<user>.gbrain-nightly, with /bin/zsh), by
# systemd --user (gbrain-nightly.timer) or cron on Linux (with /bin/bash): written for
# both shells. Absolute paths on purpose: the scheduler starts without the user shell PATH.
# Missed (computer off): the next session starts it (gbrain-update-check.py).
#
# Steps: stale-lock recovery → self-update GBrain → night check of the vault
# (controle.py), after the brain given to an agent that came since (harness/wire.py)
# → commit + push personal vault (vault_backup.py) → sync personal
# (gbrain-sync-vault.py) → [if company vault present: git pull + sync 'company'
# source] → embed → links between the notes → proof that the search answers (brain-verify).

export PATH="$HOME/.bun/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/local/bin"
# gbrain is third-party code, updated every week: never the Claude setup-token. The night check
# and the reflection read it from ~/.brain-in-a-box/claude-oauth-token when they ask Claude.
unset CLAUDE_CODE_OAUTH_TOKEN
GBRAIN="$HOME/.bun/bin/gbrain"
HERE="$(cd "$(dirname "$0")" >/dev/null && pwd -P)"   # absolute: the steps below cd
VAULT="$(python3 "$HERE/_vault_write.py" 2>/dev/null)"   # where the hooks find it
[ -n "$VAULT" ] || VAULT="$HOME/Documents/Brain"
VAULT_CO="$HOME/Documents/BrainCo"
LOG="$HOME/.gbrain/nightly.log"
SYNC_VAULT="$HERE/gbrain-sync-vault.py"
CONTROLE="$HERE/controle.py"

# Sweep an orphan .git/index.lock that silently breaks `git commit` (a crashed
# git leaves it behind → the vault never commits → gbrain sync stalls on "No
# commits in repo" → the index freezes, unnoticed). Only remove it when no git
# runs in the repo AND the lock is >5 min old (a fresh one may be a legit
# concurrent commit). Root-caused 2026-06-28: a 14-day-old lock froze the index.
sweep_git_lock() {
    local repo="$1" lock="$1/.git/index.lock"
    [ -f "$lock" ] || return 0
    if ! pgrep -f "[g]it .*$repo" >/dev/null 2>&1 && [ -z "$(find "$lock" -mmin -5 2>/dev/null)" ]; then
        rm -f "$lock" && echo "[lock] removed stale .git/index.lock in $repo" >> "$LOG"
    fi
}

# At 04:00 a laptop is often just waking up: launchd fires before the Wi-Fi is
# back, so every remote step dies on "Could not resolve host" — and since the
# cycle is best-effort, nothing says so. Field case: the vault's origin sat 3
# days behind with no error anywhere. Wait (up to 5 min) for DNS first.
wait_for_net() {
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
        if python3 -c 'import socket; socket.getaddrinfo("github.com", 443)' 2>/dev/null; then
            [ "$i" -gt 1 ] && echo "[net] github.com resolved after $i attempt(s)" >> "$LOG"
            return 0
        fi
        sleep 30
    done
    echo "[net] github.com still unresolvable after 5 min — remote steps will fail" >> "$LOG"
    return 1
}

# One night at a time: a session may start the one that was missed as the scheduler does, on waking up. A lock
# older than 4 h is that of a night that was cut.
LOCK="$HOME/.brain-in-a-box/nuit.lock"
[ -z "$(find "$LOCK" -maxdepth 0 -mmin +240 2>/dev/null)" ] || rmdir "$LOCK"
if ! mkdir "$LOCK" 2>/dev/null && [ -d "$LOCK" ]; then
    echo "[night] $(date '+%Y-%m-%d %H:%M:%S') one is already running: this one stops" >> "$LOG"
    exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

echo "===== $(date '+%Y-%m-%d %H:%M:%S') nightly start =====" >> "$LOG"
wait_for_net; NET_OK=$?

# -1. Stale-lock recovery (a gbrain killed with SIGKILL leaves a .gbrain-lock that blocks everything).
if ! pgrep -f "bun.*gbrain" >/dev/null 2>&1; then
    L="$HOME/.gbrain/brain.pglite/.gbrain-lock"
    [ -d "$L" ] && mv "$L" "${L}.stale-$(date +%s)" 2>/dev/null && echo "[lock] rotated stale lock" >> "$LOG"
fi
sweep_git_lock "$VAULT"
[ -d "$VAULT_CO/.git" ] && sweep_git_lock "$VAULT_CO"

# 0. Update GBrain, once a week at most, to the newest release it has declared
# stable, with a full rollback on a broken one: gbrain-selfupdate.sh relays to gbrain_update.py
# (also started by the SessionStart catch-up hook when no check succeeded for
# 36 h). Resilient: a failure must never block the rest of the cycle.
"$HERE/gbrain-selfupdate.sh" "$LOG"

# 0bis. Self-update gstack (if installed via --with-gstack). Same rule: the version this machine has known for
# 7 days (git's own record of its fetches, not the commits' dates), unless its authors took it back since.
# Re-setup if HEAD moved.
GSTACK="$HOME/.claude/skills/gstack"
if [ -d "$GSTACK/.git" ] && cd "$GSTACK" 2>/dev/null; then
    g_before=$(git rev-parse --short HEAD 2>/dev/null)
    if git fetch -q >> "$LOG" 2>&1 \
       && g_known=$(git rev-parse -q --verify '@{upstream}@{7 days ago}' 2>/dev/null) \
       && git merge-base --is-ancestor "$g_known" '@{upstream}' 2>/dev/null \
       && git merge -q --ff-only "$g_known" >> "$LOG" 2>&1; then
        g_after=$(git rev-parse --short HEAD 2>/dev/null)
        if [ "$g_before" != "$g_after" ]; then
            echo "[update] gstack $g_before -> $g_after" >> "$LOG"
            ./setup >> "$LOG" 2>&1 || echo "[update] gstack setup non-fatal" >> "$LOG"
        fi
    fi
fi

# 0ter. Link-graph resolution: idempotent, upgrades installs that predate the
# flag (see install.sh — without it every skeleton dir is outside gbrain's
# entity-dir whitelist and wikilinks are silently dropped: empty graph).
"$GBRAIN" config set link_resolution.global_basename true >> "$LOG" 2>&1

# An agent installed after the kit gets the brain too, unless the person left it out. Before the
# night check, which says so in the morning.
if [ -f "$HERE/harness/wire.py" ]; then
    python3 -I "$HERE/harness/wire.py" "$HERE" new >> "$LOG" 2>&1
fi

# 0quater. Night check of the vault: commits the day's notes, fixes what is safe
# (one commit per fix, each one undoable) and writes Profile/controle.md; the
# SessionStart hook says it the next morning. It never pushes: step 1 does, and
# runs whatever happened here, a crash included.
if [ -f "$CONTROLE" ]; then
    python3 -I "$CONTROLE" nuit --brain "$VAULT" >> "$LOG" 2>&1
    echo "[controle] exit $?" >> "$LOG"
fi

# 1. Commit the personal vault first (sync is git-diff based → without a commit, edits are invisible), then
# back it up off-machine: the vault is the only copy otherwise (local commits aren't worth much if the disk
# dies). A file with a key written in it stays out of both. Best-effort: never blocks the cycle.
no_net=""; [ "$NET_OK" -eq 0 ] || no_net="--no-network"
cd "$VAULT" 2>/dev/null && python3 -I "$HERE/vault_backup.py" "$VAULT" $no_net >> "$LOG" 2>&1
# Import and embed are split on purpose (2026-07-16). `sync` with its built-in
# embed fails on most files with "[embed(zeroentropyai:zembed-1)] Invalid JSON
# response", reported as "N file(s) failed to parse" — a lie: the parse is fine.
# Only sync's inline embed path fails; the same texts embed cleanly on their
# own. Left unsplit, the RAG silently stops ingesting the vault for weeks.
# Fixed since (seen at 0.60.210), and still split: embed alone has a spending
# cap, and makes up for the vectors a past night could not get.
# Which source holds the vault depends on the brain's age: gbrain-sync-vault.py
# reads `gbrain sources list`, syncs the right one, and repairs a brain whose
# vault was imported into gbrain's own folder (there `sync --repo` fails).
if [ -f "$SYNC_VAULT" ]; then
    python3 "$SYNC_VAULT" "$VAULT" >> "$LOG" 2>&1
else
    "$GBRAIN" sync --repo "$VAULT" --no-pull --no-embed >> "$LOG" 2>&1
fi

# 2. COMPANY vault (team mode): pull teammates' contributions + sync the 'company' source, which
# an ordinary question reads too (federated).
if [ -d "$VAULT_CO/.git" ]; then
    git -C "$VAULT_CO" pull --ff-only >> "$LOG" 2>&1 && echo "[git] company vault pull OK" >> "$LOG" || echo "[git] company vault pull skip (conflict?)" >> "$LOG"
    "$GBRAIN" sources federate company >> "$LOG" 2>&1
    "$GBRAIN" sync --source company --no-embed >> "$LOG" 2>&1 && echo "[sync] company source OK" >> "$LOG"
fi

# 2bis. The vectors of what is new in both. Since gbrain 0.60.106 a paid run needs
# approval: without one, embed exits 3 ("confirmation_required") and nothing is
# embedded. Nothing is either when the run would cost more than the cap: it is the
# install's, about 16M tokens at list price, for the day hundreds of notes come in at once.
"$GBRAIN" embed --stale --max-usd 1 >> "$LOG" 2>&1

# 3. The links between the notes (gbq graph-query), and the pages of notes thrown away three days
# ago, dropped: gbrain's base only. The rest of its dream cycle rewrites, merges and deletes notes,
# and asks a paid model.
"$GBRAIN" dream --phase extract --phase purge >> "$LOG" 2>&1

# 4. The search by words, compacted: its file keeps nothing of a password the night check masked.
python3 -I "$HOME/.brain-search/brain_search.py" index --brain "$VAULT" >> "$LOG" 2>&1

# 5. The proof: the notes changed last come back. Claude's first line of the morning says it after two
# nights when they do not.
"$HOME/.local/bin/brain-verify" --night "$VAULT" >> "$LOG" 2>&1

echo "===== $(date '+%Y-%m-%d %H:%M:%S') nightly done =====" >> "$LOG"
