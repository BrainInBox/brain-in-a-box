"""Puts the brain in Obsidian's list of vaults: a new Obsidian opens on it, instead of offering to create
a vault. For both installers:

    python3 -I engine/obsidian.py <brain>

The list (obsidian.json) is Obsidian's own, and Obsidian writes it again as it closes: it is left alone
while Obsidian may be running, and when it is not what we expect. The other vaults stay, and the one that
opens is still the person's; a brain they took off the list stays off. Nothing is said: the installers end
on how to open the brain by hand, for when it is not there.
"""
import json
import os
import secrets
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
import _files  # noqa: E402


def settings(home):
    """The folder of Obsidian's settings; Flatpak and snap give it one of its own."""
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming"), "obsidian")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "obsidian")
    for d in (".var/app/md.obsidian.Obsidian/config", "snap/obsidian/current/.config"):
        if os.path.isdir(os.path.join(home, d)):
            return os.path.join(home, d, "obsidian")
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    return os.path.join(xdg if os.path.isabs(xdg) else os.path.join(home, ".config"), "obsidian")


def closed():
    """Obsidian is not running, for sure."""
    windows = os.name == "nt"
    if windows:
        cmd = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe"),
               "/FI", "IMAGENAME eq Obsidian.exe", "/NH"]
    else:
        cmd = ["pgrep", "-x", "Obsidian" if sys.platform == "darwin" else "obsidian"]
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    if windows:
        return r.returncode == 0 and b"obsidian.exe" not in r.stdout.lower()
    return r.returncode == 1


def add(brain, home):
    path = os.path.join(settings(home), "obsidian.json")
    d = json.loads(_files.read(path).decode("utf-8")) if os.path.exists(path) else {}
    vaults = d.setdefault("vaults", {}) if isinstance(d, dict) else None
    if not isinstance(vaults, dict):
        return
    known = [str(v.get("path")) for v in vaults.values() if isinstance(v, dict)]
    key = "%s#%s" % (path, brain)
    if not any(os.path.exists(p) and os.path.samefile(p, brain) for p in known):
        if key in _files.recorded(home) or not closed():
            return
        vaults[secrets.token_hex(8)] = {"path": brain, "ts": int(time.time() * 1000), **({} if vaults else {"open": True})}
        _files.write(path, json.dumps(d).encode("utf-8"), 0o644)
    _files.record(home, {key: _files.sha(brain.encode("utf-8", "surrogateescape"))})


if __name__ == "__main__":
    try:
        add(os.path.realpath(sys.argv[1]), os.path.expanduser("~"))
    except (OSError, ValueError):
        pass   # unreadable, not JSON, not ours to write
