"""The kit's own version: what is installed here, the daily look for a newer one, and the sentence
that says so (controle-sessionstart.py, in every agent). And its commands, as each system runs them.

The look is `brain-update.py --check`, started in the background at most once a day: it keeps the
newest version as three numbers. The sentence is written here, so no text from the network reaches an
agent, and nothing is downloaded nor run before the person says yes (brain-update.py).
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NUMBER = re.compile(r"(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})", re.A)
# Windows: the official line, of a branch or of a version's tag.
ONE_LINE = "irm https://raw.githubusercontent.com/BrainInBox/brain-in-a-box/%s/install.ps1 | iex"
DAY_S = 86400
AGAIN_S = 7 * DAY_S
NOTICE = ("A newer version of Brain in a Box, the kit behind this person's memory, is ready. Once you have answered "
          "their first request, tell them so in one sentence, in their language, and offer to install it. Only if "
          "they say yes, run `~/.local/bin/brain-update%s` with a 10-minute timeout (cut off, run it again: it waits "
          "for the same update), then tell them what its last line says. If they say no, leave it: they will be asked "
          "again in a week."
          % (".cmd" if os.name == "nt" else ""))   # .cmd: from PowerShell as from Git Bash


def folder(home):
    return os.path.join(home, ".brain-in-a-box")


def read(path):
    """The object in one of the kit's state files, {} when it is absent or damaged."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def numbers(text):
    """(1, 2, 3) for "1.2.3", None for anything else."""
    m = NUMBER.fullmatch(text) if isinstance(text, str) else None
    return tuple(int(n) for n in m.groups()) if m else None


def dotted(version):
    return "%d.%d.%d" % version


def installed(home):
    return numbers(read(os.path.join(folder(home), "kit.json")).get("version"))


def again(kit, windows, choice="", value=""):
    """What to type to install again, with a choice (agents, harness): the installer of this copy of the
    kit; on Windows the official line, which is how it is installed there."""
    if windows:
        return ("$env:BIAB_%s='%s'; " % (choice.upper(), value) if choice else "") + ONE_LINE % "master"
    return shlex.quote(os.path.join(kit, "install.sh")) + (" --%s %s" % (choice, value) if choice else "")


def typed(text, windows=os.name == "nt"):
    """A text of the kit's, its commands as this system's shells run them. On Windows a program goes by its name
    alone: given a path, PowerShell takes the file of that very name, Git Bash's, and runs nothing."""
    return text.replace("~/.local/bin/", "") if windows else text


def in_full(text, home):
    """A typed() text for Codex, gbq by its whole path: the one way Codex runs it without asking there
    (engine/codex/brain-in-a-box.rules). On Windows typed() has left none to change."""
    return text.replace("~/.local/bin/gbq", shlex.quote(os.path.join(home, ".local", "bin", "gbq")))


def recent(then, now, seconds):
    """Whether then is less than seconds ago. A date to come (the clock was changed) is not."""
    return isinstance(then, (int, float)) and 0 <= now - then < seconds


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
    except OSError:  # a job that forbids breaking away
        subprocess.Popen(cmd, creationflags=flags, **kw)


def notice(home):
    """NOTICE when a newer version is known and it is time to say so (once per version, then every
    seven days), else None. Starts the day's look too."""
    here = installed(home)
    if not here or os.environ.get("BRAIN_HEADLESS") == "1":
        return None
    path = os.path.join(folder(home), "kit-notice.json")
    seen, now = read(path), time.time()
    newest = numbers(read(os.path.join(folder(home), "kit-newest.json")).get("version"))
    tell = newest is not None and newest > here and not (
        seen.get("told") == dotted(newest) and recent(seen.get("told_at"), now, AGAIN_S))
    look = not recent(seen.get("looked_at"), now, DAY_S)
    if tell:
        seen.update(told=dotted(newest), told_at=now)
    if look:
        seen["looked_at"] = now
    if tell or look:
        write(path, seen)
    if look:
        detached([sys.executable, "-I", os.path.join(HERE, "brain-update.py"), "--check"], home)
    return NOTICE if tell else None


if __name__ == "__main__":   # install.ps1, on the folder of a new brain: the commands in its notes
    for root, _, names in os.walk(sys.argv[1]):
        for note in [os.path.join(root, n) for n in names if n.endswith(".md")]:
            with open(note, "r+", encoding="utf-8", newline="") as f:
                text = typed(f.read(), True)
                f.seek(0)
                f.write(text)
                f.truncate()
