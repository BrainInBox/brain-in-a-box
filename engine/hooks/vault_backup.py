#!/usr/bin/env python3
"""The night's backup of the vault: saves the day's notes in git, then sends
them to origin, when there is one.

    vault_backup.py <vault> [--git GIT] [--no-network]

Run by the nightly of every system after the night check, whatever became of
it. A file with a key or a password written in it is left out (_sans_secret.py),
and nothing goes to a repository anyone can read. Never rewrites history.

What the person should know is written in sauvegarde.json, next to the night
check's state (~/.brain-in-a-box/controle, or $BRAIN_CONTROLE_DIR), and said by
controle-sessionstart.py:
  depot     "aucun" without a repository, "plus-grand" when the vault is kept in
            one that holds more than it: nothing is saved then
  ecartes   the files left out this time
  partis    the files origin has with a key in them, in the order found; again
            when another key is added
  vu        the commit of origin's up to which that was looked at
  public    whether anyone can read origin; null as long as nobody can tell
  adresse   where that was asked
  retard    the first of the nights in a row that sent nothing (YYYY-MM-DD)
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _sans_secret as last_look  # noqa: E402
from _headless_claude import which  # noqa: E402
from _redact import redact  # noqa: E402
from _vault_write import write_atomic  # noqa: E402

EXE = ".exe" if os.name == "nt" else ""
STATE = "sauvegarde.json"
TRIES = 3
PUSH_MAX = 2 * 3600  # seconds: a first push can be long
ASK_MAX = 10         # seconds to know who can read origin, on top of what it takes the person to


def load(state):
    try:
        with open(os.path.join(state, STATE), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(state, known):
    os.makedirs(state, mode=0o700, exist_ok=True)
    write_atomic(Path(state) / STATE, [json.dumps(known, indent=1) + "\n"], None)


def keys(git, path, blob):
    text = last_look.text_of(git.run("cat-file", "blob", blob.decode())[1][:last_look.READ_MAX])
    return set(last_look.secret_values(os.fsdecode(path), text))


def already_there(git, state, seen, there):
    """The files that hold a key in `there`, a commit origin has: all of them the first time, then those changed
    since `seen`, by someone else than the night (the person, an agent, a plugin of Obsidian's)."""
    if seen and git.ok("cat-file", "-e", seen + "^{commit}"):
        entries = last_look.changed(git, "diff", seen, there)
    else:
        rc, out, _ = git.run("ls-tree", "-r", "-z", there, timeout=last_look.LONG)
        if rc:
            raise OSError("git ls-tree: exit %d" % rc)
        entries = []
        for line in out.split(b"\0")[:-1]:
            info, path = line.split(b"\t", 1)
            mode, _, id_ = info.split()
            entries.append((None, mode, id_, path))
    return [os.fsdecode(path) for before, _, id_, path in last_look.with_a_key(git, entries, state)
            if not before or keys(git, path, id_) - keys(git, path, before.split()[1])]  # the same key is said once


# --------------------------------------------------------------------------- who can read origin

def ssh_host(host):
    """The host an ssh shortcut of ~/.ssh/config stands for, as ssh itself reads it. Nothing is contacted."""
    ssh = which("ssh" + EXE)
    said = last_look.run([ssh, "-G", host], ASK_MAX)[1] if ssh else b""
    m = re.search(r"^hostname (\S+)", said.decode("utf-8", "replace"), re.M)
    return m.group(1) if m else host


def web_address(url):
    """Where a stranger would read the repository `url` sends to: the same address without its login, https for an
    ssh one. None for a folder, or a transport of another kind."""
    m = re.match(r"(https?|git)://(?:[^/]*@)?([^/].*)$", url, re.I)
    if m:
        return "%s://%s" % m.groups()
    m = re.match(r"ssh://(?:[^/@]*@)?([^-/:@][^/:@]*)(?::\d+)?/(.+)$", url, re.I) \
        or re.match(r"(?:[^/:@]+@)?([^-/:@][^/:@]+):([^:/].*)$", url)
    if not m:
        return None
    # ssh.github.com, altssh.gitlab.com: the same sites, for ssh through port 443.
    return "https://%s/%s" % (re.sub(r"^(?:alt)?ssh\.", "", ssh_host(m.group(1))), m.group(2))


def addresses(git):
    """[(where origin sends to, where a stranger would read it)]"""
    return [(url, web_address(url))
            for url in (git.text("remote", "get-url", "--push", "--all", "origin") or "").splitlines()]


# What git says when a site turns a stranger away. Anything else may be a cut.
KEPT_OUT = re.compile(rb"could not read Username|Authentication failed|error: 40[134]|not found", re.I)


def public(git, before):
    """Whether anyone can read origin without an account. Asked as a stranger would, from an empty home: none of
    the person's logins, keys nor settings, but the road to the network. Without a clear answer: True if it was
    known, else False when origin answers the person (a server for ssh alone), else None."""
    for url, address in addresses(git):
        if not address:
            continue
        start = time.monotonic()
        reached = git.ok("ls-remote", url, "HEAD")  # before the stranger: the network may come back in between
        patience = ASK_MAX + time.monotonic() - start
        road = "[http]\n"
        for key in ("proxy", "sslCAInfo", "sslVerify"):
            value = git.text("config", "--path", "--get-urlmatch", "http." + key, address)
            if value:
                road += "%s = %s\n" % (key, json.dumps(value.strip(), ensure_ascii=False))
        empty = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "SSH_"))}
        env.update(HOME=empty, XDG_CONFIG_HOME=empty, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        try:
            Path(empty, ".gitconfig").write_text(road, encoding="utf-8")  # a proxy's password is not for "ps" to show
            rc, _, said = last_look.run([git.binary, "-c", "credential.helper=", "-c", "http.extraHeader=", "ls-remote",
                                         address, "HEAD"], patience, cwd=empty, env=env)
        finally:
            shutil.rmtree(empty, ignore_errors=True)
        if rc == 0:
            return True
        if not KEPT_OUT.search(said) and (before or not reached):
            return before or None
    return False


# --------------------------------------------------------------------------- the night

def send(git, wait, known):
    """True once sent. As long as nobody knows who can read origin, it is asked again, and nothing leaves."""
    for attempt in range(1, TRIES + 1):
        if attempt == 1 or known["public"] is None:
            known["public"] = public(git, known.get("public"))
        if known["public"]:
            print("[git] vault push REFUSED — anyone can read origin: make that repository private")
            return False
        rc, out, err = (1, b"", b"origin does not answer") if known["public"] is None else \
            git.run("push", "origin", "HEAD", timeout=PUSH_MAX)
        print(redact((out + err).decode("utf-8", "replace"))[0].strip())
        if rc == 0:
            print("[git] vault pushed to origin (attempt %d)" % attempt)
            return True
        if rc == 124 or attempt == TRIES:  # 124: it had all the time there is
            break
        time.sleep(wait)
    print("[git] vault push FAILED after %d attempts — origin is now behind, see errors above" % attempt)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("vault")
    ap.add_argument("--git", default=which("git" + EXE) or "git", help="git executable (default: the one on PATH)")
    ap.add_argument("--no-network", action="store_true", help="save, send nothing")
    ap.add_argument("--wait", type=int, default=60, help="seconds between two tries to send (default 60)")
    args = ap.parse_args(argv)
    git, state, today = last_look.Git(args.git, args.vault), last_look.state_dir(), time.strftime("%Y-%m-%d")
    known, place = load(state), git.text("rev-parse", "--show-prefix")
    if place is None or place.strip():
        print("[git] no repository of its own in %s: nothing saved" % args.vault)
        if place or not os.path.exists(os.path.join(args.vault, ".git")):  # else it has one, that git cannot open
            known = {key: known[key] for key in ("partis", "vu") if key in known}
            remember(state, dict(known, depot="plus-grand" if place else "aucun"))
        return
    known.pop("depot", None)
    before = git.text("rev-parse", "HEAD")
    left_out = last_look.save(git, "nightly %s" % today, state)
    head = git.text("rev-parse", "HEAD")
    if head != before:
        print("[git] personal vault committed")
    if left_out is not None:
        known["ecartes"] = left_out
        for f in left_out:
            print("[secrets] left out of the backup, a key or a password is written in it: %s" % f)
    to, sent = [address for _, address in addresses(git)], False
    if known.get("adresse") != to:
        known.update(public=None, adresse=to)
    if to:
        known.setdefault("retard", today)  # before sending, which can be stopped half way
        remember(state, known)
        if args.no_network:
            print("[git] vault push SKIPPED — no network (commits stay local, origin falls behind)")
        else:
            sent = send(git, args.wait, known)
    if sent or not to or known.get("public"):
        known.pop("retard", None)
    branch = (git.text("symbolic-ref", "-q", "--short", "HEAD") or "").strip()
    there = head if sent else git.text("rev-parse", "-q", "--verify", "refs/remotes/origin/" + branch)
    if there:
        try:
            found = already_there(git, state, known.get("vu"), there.strip())
            known.update(partis=(known.get("partis") or []) + found, vu=there.strip())
        except Exception as e:  # looked at again tomorrow
            print("[secrets] could not look at what origin already has: %s %s" % (type(e).__name__, e))
    remember(state, known)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
