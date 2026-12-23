#!/usr/bin/env python3
"""SessionStart catch-up for what runs at 04:00: the whole night, or its backup alone, and the 7-day gbrain update.

A computer that is off then, a cron, or macOS keeping what runs at night out of
Documents: the night is missed. The first session after it starts
gbrain-nightly.sh in the background, once, and returns at once (macOS and Linux;
Windows' Task Scheduler catches up by itself). Notes the night saved but could
not send (no network when the computer woke up, or a task that runs without the
person's access to their repository) are sent the same way, on every system: a
session has both. Never in a session without a person, nor for a nightly of your
own.

The nightly runs gbrain_update.py. When the last successful check
(derniere_verif_ok in ~/.gbrain/last-update.json, or $GBRAIN_HOME/.gbrain) is
more than 36 h old, this starts the gbrain_update.py next to it in the background,
detached from the session, and returns at once. A check that keeps failing
(offline) is retried at most once an hour. Nothing happens without a gbrain clone
in ~/DEV/gbrain, nor beside a gbrain-selfupdate.sh you changed and kept (the
installer leaves it in place): its own logic runs at night, and two updaters must
never work on the same clone. With --agent codex (Codex's hooks.json), only in a
session _agents.codex_hook() lets through.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

STALE = dt.timedelta(hours=36)
RETRY_S = 3600
# What the scheduler gives the night: nothing of the session's own reaches it.
NIGHT_ENV = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "SSH_AUTH_SOCK", "XDG_RUNTIME_DIR",
             "DBUS_SESSION_BUS_ADDRESS")


def last_check(data):
    try:
        with open(str(data / "last-update.json"), encoding="utf-8") as f:
            text = json.load(f).get("derniere_verif_ok")
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def own_updater(hooks):
    """Whether the gbrain-selfupdate.sh beside this hook is not the kit's relay."""
    try:
        with open(str(hooks / "gbrain-selfupdate.sh"), encoding="utf-8", errors="replace") as f:
            return "gbrain_update.py" not in f.read()
    except FileNotFoundError:  # Windows: the nightly calls gbrain_update.py itself
        return False
    except OSError:
        return True


def left_to_do(nightly):
    """What last night did not do: "all" when the vault was not backed up since 04:00, "send" when what it saved
    waits to be sent. None otherwise, and once it was started from here."""
    from _sans_secret import state_dir
    state, now = Path(state_dir()), dt.datetime.now()
    four = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if four > now:
        four -= dt.timedelta(days=1)

    def since(f):
        try:
            return four <= dt.datetime.fromtimestamp(f.stat().st_mtime) <= now + dt.timedelta(hours=1)
        except OSError:
            return False

    stamp, backup = state / "rattrapage", state / "sauvegarde.json"
    try:
        script = nightly.read_text(encoding="utf-8", errors="replace")
    except OSError:   # Windows: its scheduler starts a missed night by itself
        script = ""
    # The kit's nightly stops when another one runs: the scheduler may start it at the same time, on waking up.
    if since(stamp) or script and "nuit.lock" not in script:
        return None
    if script and not since(backup) and not since(nightly):   # nightly: installed since
        todo = "all"
    else:
        try:
            known = json.loads(backup.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if "retard" not in known or known.get("souci") == "fusion":   # two versions wait for the person
            return None
        todo = "send"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp.touch()
    return todo


def detached(cmd, home, env=None):
    """Starts cmd in the background, apart from the session that asked for it, its output nowhere."""
    kw = {"cwd": str(home), "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
          "stderr": subprocess.DEVNULL}
    if os.name != "nt":
        subprocess.Popen(cmd, start_new_session=True, **kw)
        return
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:  # out of the session's job object: closing Claude Code must not kill it halfway
        subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:  # a job that forbids breaking away; gbrain_update.py rolls back a cut run
        subprocess.Popen(cmd, creationflags=flags, **kw)


def main():
    try:
        raw = sys.stdin.read()
    except Exception:
        raw = ""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if sys.argv[1:] == ["--agent", "codex"]:
        import _agents
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        if not _agents.codex_hook("gbrain-update-check", payload):
            return
    home = Path.home()
    nightly = Path(__file__).resolve().parent / "gbrain-nightly.sh"
    headless = os.environ.get("BRAIN_HEADLESS") == "1" or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli"
    todo = None if headless else left_to_do(nightly)
    if todo == "all":   # it updates gbrain too
        detached(["/bin/zsh" if sys.platform == "darwin" else "/bin/bash", str(nightly)], home,
                 {k: v for k, v in os.environ.items() if k in NIGHT_ENV})
        return
    if todo == "send":
        detached([sys.executable, "-I", str(nightly.with_name("controle.py")), "sauvegarde"], home)
    data = Path(os.environ.get("GBRAIN_HOME", "").strip() or str(home)) / ".gbrain"
    script = Path(__file__).resolve().parent / "gbrain_update.py"
    if not (home / "DEV" / "gbrain" / ".git").exists() or not script.is_file() or not sys.executable:
        return
    if own_updater(script.parent):
        return
    now = dt.datetime.now(dt.timezone.utc)
    seen = last_check(data)
    # A date in the future (clock changed) would silence the catch-up forever.
    if seen is not None and seen <= now + dt.timedelta(hours=1) and now - seen < STALE:
        return
    stamp = data / "last-selfupdate-check"
    try:
        if time.time() - stamp.stat().st_mtime < RETRY_S:
            return
    except OSError:
        pass
    data.mkdir(parents=True, exist_ok=True)
    stamp.write_text(now.strftime("%Y-%m-%dT%H:%M:%SZ") + "\n", encoding="utf-8")
    detached([sys.executable, "-I", str(script)], home)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
