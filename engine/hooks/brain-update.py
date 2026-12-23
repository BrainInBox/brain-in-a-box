#!/usr/bin/env python3
"""brain-update: installs the kit's newest version, once the person has said yes.

    brain-update                 looks for a newer version, installs it, says how it went on its last line
    brain-update --check         the daily look (_kit.notice starts it): keeps the newest version's numbers
    brain-update --record <dir>  what the installers say at the end: the version now in place, and from where

A version is a tag v<n>.<n>.<n> of the official repository, and that commit is what gets installed, from
the kit's own copy in ~/.brain-in-a-box/kit: a clone of the person's is never touched. The usual
installer then runs without a question (Windows: the official line, at that version), and brain-verify
asks the memory a real question. Until the installer starts, nothing in place has changed.

The work is done apart from the command that asks for it: an agent's tool that stops a command after two
minutes does not cut an installation in half. Asking again waits for the one under way.
"""
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _kit  # noqa: E402
import gbrain_update as gu  # noqa: E402  (its git, lock and time limits)

REPO_URL = "https://github.com/BrainInBox/brain-in-a-box.git"
RAW_URL = "https://raw.githubusercontent.com/BrainInBox/brain-in-a-box/v%s/install.ps1"
ZIP_URL = "https://github.com/BrainInBox/brain-in-a-box/archive/refs/tags/v%s.zip"
TAG = re.compile(r"[0-9a-f]{40,64}\trefs/tags/v(%s)" % _kit.NUMBER.pattern, re.A)
CHECK_S, GIT_S, INSTALL_S, VERIFY_S = 10, 300, 45 * 60, 400
START_S = 15   # how long the work apart may take to begin
VERIFY = "~/.local/bin/brain-verify" + (".cmd" if gu.WINDOWS else "")

SAY = {
    "start": "Je cherche la dernière version de ta mémoire et je l'installe : cela peut prendre quelques minutes.",
    "joined": "Une mise à jour est déjà en cours : j'attends qu'elle finisse.",
    "none": "Ta mémoire est déjà à jour (version %s), et elle répond.",
    "git": "Il me faut Git, que je ne trouve pas sur cet ordinateur. Rien n'a changé : installe-le (https://git-scm.com), "
           "puis relance brain-update.",
    "offline": "Je n'ai pas pu lire la dernière version sur internet. Rien n'a changé : réessaie plus tard.",
    "fetch": "La version %s n'a pas pu être téléchargée. Rien n'a changé : réessaie plus tard.",
    "done": "C'est fait : ta mémoire est à la version %s, et elle répond.",
    "mute": "La version %s est installée, mais ta mémoire ne retrouve pas encore tes notes : lance " + VERIFY
            + ", qui dit ce qui manque.",
    "failed": "La version %s n'a pas pu s'installer. Ta mémoire d'avant marche toujours.",
    "broken": "La version %s n'a pas pu s'installer, et ta mémoire ne répond plus : relance brain-update.",
    "cut": "La mise à jour s'est arrêtée avant la fin : relance brain-update.",
    "kept": " Des fichiers que tu avais modifiés sont gardés tels quels.",
    "replaced": " Des fichiers que tu avais modifiés sont remplacés : tes versions sont dans %s.",
    "yours": " Elle vient du dépôt officiel : ta copie du kit dans %s n'a pas bougé, et ce que tu y avais changé ne tourne plus.",
    "log": " Détail : %s",
}


def newest(home, env, seconds):
    """The highest version published, as numbers. None without git, network or such a tag."""
    git = gu.which("git" + gu.EXE)
    if not git:
        return None
    rc, out, _ = gu.run([git, "-c", "credential.helper=", "ls-remote", "--tags", "--refs", REPO_URL], seconds, home, env)
    found = [m.group(1) for m in map(TAG.fullmatch, out.splitlines()) if m]
    return max(map(_kit.numbers, found)) if rc == 0 and found else None


def check(home):
    version = newest(home, gu.child_env(""), CHECK_S)
    if version:
        _kit.write(os.path.join(_kit.folder(home), "kit-newest.json"), {"version": _kit.dotted(version)})


def record(home, src):
    """~/.brain-in-a-box/kit.json: the version now in place, and the folder it came from. Prints the one that
    was there when it was a later one."""
    src = Path(src).resolve()
    version = _kit.numbers((src / "VERSION").read_text(encoding="utf-8").strip())
    if not version:
        raise ValueError("%s: not a version" % (src / "VERSION"))
    was, new = _kit.installed(home), {"version": _kit.dotted(version), "source": str(src)}
    path = os.path.join(_kit.folder(home), "kit.json")
    if _kit.read(path) != new:   # a second install changes nothing
        os.makedirs(_kit.folder(home), exist_ok=True)
        _kit.write(path, new)
    if was and was > version:
        print(_kit.dotted(was))


def fetch(home, env, version):
    """~/.brain-in-a-box/kit, now that version's commit and nothing else. None when it could not be had."""
    own, new = Path(_kit.folder(home), "kit"), Path(_kit.folder(home), ".kit-new")

    def git(folder, *args):   # none of the person's git hooks run
        rc, out, _ = gu.run([gu.which("git" + gu.EXE), "-C", folder, "-c", "core.hooksPath=" + os.devnull,
                             "-c", "credential.helper="] + list(args), GIT_S, home, env)
        return out.strip() if rc == 0 else None

    def whole(folder):   # as it was fetched, nothing changed nor added
        head = git(folder, "rev-parse", "HEAD") if (folder / ".git").is_dir() else None
        return head and head == git(folder, "rev-parse", "FETCH_HEAD^{commit}") and git(folder, "status", "--porcelain", "-unormal") == ""

    shutil.rmtree(str(new), ignore_errors=True)   # from a run that was cut
    new.mkdir(parents=True)
    steps = (("init", "-q"), ("remote", "add", "origin", REPO_URL),
             ("fetch", "-q", "--depth", "1", "--no-tags", "origin", "refs/tags/v" + version), ("checkout", "-q", "--detach", "FETCH_HEAD"))
    try:
        good = all(git(new, *step) is not None for step in steps) and whole(new) and (new / "install.sh").is_file() \
            and (new / "VERSION").read_text(encoding="utf-8").strip() == version
    except (OSError, ValueError):   # a tag from before VERSION
        good = False
    if not good:
        shutil.rmtree(str(new), ignore_errors=True)
        return None
    if whole(own):
        shutil.rmtree(str(own))
    elif os.path.lexists(str(own)):   # the person put something of theirs there: never lost
        aside = own.parent / "backups" / time.strftime("%Y%m%d-%H%M%S")
        aside.mkdir(parents=True, exist_ok=True)
        os.replace(str(own), str(aside / own.name))
    os.replace(str(new), str(own))
    return own


def answers(home, env):
    """Whether the memory brings a page back for a question about it."""
    proof = Path(home, ".brain-search" if gu.WINDOWS else ".local/bin", "brain-verify")
    return gu.run([sys.executable, "-I", proof], VERIFY_S, home, env)[0] == 0


def update(home):
    """(whether it went well, what to say)."""
    env = dict(gu.child_env(""), BIAB_UPDATE="1")   # the kit, no app nor question
    if not gu.which("git" + gu.EXE):
        return False, SAY["git"]
    here, version = _kit.installed(home), newest(home, env, 3 * CHECK_S)
    if not version:
        return False, SAY["offline"]
    if here and version <= here:
        good = answers(home, env)
        return good, SAY["none" if good else "mute"] % _kit.dotted(here)
    version, more = _kit.dotted(version), ""
    last = _kit.read(os.path.join(_kit.folder(home), "kit.json")).get("source")
    if isinstance(last, str) and os.path.exists(os.path.join(last, ".git")) \
            and Path(last) != Path(_kit.folder(home), "kit").resolve():
        more = SAY["yours"] % last
    if gu.WINDOWS:
        env = {k: v for k, v in env.items() if k.upper() != "PSMODULEPATH"}   # PowerShell 7's: 5.1 cannot load its modules
        env["BIAB_ARCHIVE"] = ZIP_URL % version
        cmd = [gu.system_tool(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-Command", "irm %s | iex" % (RAW_URL % version)]
    else:
        copy = fetch(home, env, version)
        if not copy:
            return False, SAY["fetch"] % version
        cmd = [gu.which("bash") or "/bin/bash", copy / "install.sh"]
    rc, out, err = gu.run(cmd, INSTALL_S, home, env)
    log = os.path.join(_kit.folder(home), "update.log")
    with open(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(out + err)
    good = answers(home, env)
    if rc != 0 or _kit.installed(home) != _kit.numbers(version):   # Windows: an archive that is not the version it names
        return False, SAY["failed" if good else "broken"] % version + SAY["log"] % log
    # Said by the installers: for each file they kept, and once for those they replaced.
    kept, replaced = re.search(r"[/\\]pending[/\\]", out), re.search("your versions are in|ancienne version de chacun est dans", out)
    more += SAY["kept"] if kept else ""
    more += SAY["replaced"] % os.path.join(_kit.folder(home), "backups") if replaced else ""
    more += SAY["log"] % log if kept or replaced or not good else ""
    return good, SAY["done" if good else "mute"] % version + more


def work(home):
    """The update, apart from the command that asked for it: its last word goes to kit-result.json."""
    lock = gu.Lock(os.path.join(_kit.folder(home), "kit-update.lock"))
    if not lock.acquire():
        return
    try:
        good, text = update(home)
    except Exception:
        good, text = False, SAY["cut"]
    _kit.write(os.path.join(_kit.folder(home), "kit-result.json"), {"ok": good, "text": text})
    lock.release()


def follow(home):
    """Starts the work, or joins the one under way, and says its last word."""
    os.makedirs(_kit.folder(home), exist_ok=True)
    result = os.path.join(_kit.folder(home), "kit-result.json")
    lock = gu.Lock(os.path.join(_kit.folder(home), "kit-update.lock"))
    free = lock.acquire()
    print(SAY["start" if free else "joined"], flush=True)
    if free:
        if os.path.exists(result):
            os.unlink(result)
        lock.release()
        cmd = [sys.executable, "-I", os.path.abspath(__file__), "--run"]
        if not gu.WINDOWS:   # through a shell that ends at once: nobody's child, so not stopped with this command
            cmd = ["/bin/sh", "-c", '"$@" &', "sh"] + cmd
        _kit.detached(cmd, home)
    began = time.monotonic()
    while True:
        said = _kit.read(result)
        if isinstance(said.get("text"), str):
            print(said["text"])
            return 0 if said.get("ok") is True else 1
        if time.monotonic() - began > START_S and lock.acquire():   # nobody holds it: it ended without a word
            lock.release()
            said = _kit.read(result)
            print(said.get("text") or SAY["cut"])
            return 0 if said.get("ok") is True else 1
        time.sleep(0.5)


def main(argv):
    home = os.path.expanduser("~")
    if argv == ["--check"]:
        check(home)
    elif argv == ["--run"]:
        work(home)
    elif len(argv) == 2 and argv[0] == "--record":
        record(home, argv[1])
    elif argv:
        print(__doc__.strip())
        return 0 if argv[0] in ("-h", "--help") else 2
    else:
        return follow(home)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
