"""Writing into files that are the person's (an agent's settings, a CLAUDE.md): one step to write, a copy
before a change, what the kit put there on record (~/.brain-in-a-box/installed.json, as the installers
keep it for their own files), and the kit's block of instructions.

The block stands between two markers. A new version replaces it while it is word for word as the kit
wrote it, there or in the file an agent copied it from; one the person changed is kept, one they took out
stays out, and all around it is kept to the byte. For engine/claude/wire.py and engine/harness/wire.py.
"""
import hashlib
import json
import os
import re
import tempfile
import time

START, END = "<!-- brain-in-a-box -->", "<!-- /brain-in-a-box -->"
# The first line of the kit's block in ~/.claude/CLAUDE.md, before there was an end marker: the interview
# put the person's name in it.
TITLE = re.compile(r"\r?\n# CLAUDE\.md — Global directives \([^\n]*\)\r?\n")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def keep(path, raw):
    """A copy next to it: <path>.bak-<date>, 0600."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak, n = "%s.bak-%s" % (path, stamp), 1
    while os.path.lexists(bak):
        bak, n = "%s.bak-%s-%d" % (path, stamp, n), n + 1
    with os.fdopen(os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(raw)
    return bak


def write(path, data, mode):
    """In one step, through a link to the file it names; a file that is there keeps its mode."""
    path = os.path.realpath(path)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + os.path.basename(path) + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, os.stat(path).st_mode & 0o7777 if os.path.exists(path) else mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def manifest(home):
    return os.path.join(home, ".brain-in-a-box", "installed.json")


def recorded(home):
    try:
        d = json.loads(read(manifest(home)).decode("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def record(home, entries):
    d = recorded(home)
    if any(d.get(k) != v for k, v in entries.items()):
        d.update(entries)
        write(manifest(home), (json.dumps(d, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644)


def _words(text):   # the same whatever the line ends
    return sha(text.replace("\r\n", "\n").encode("utf-8", "surrogateescape"))


def _past_end(text, at, past):
    """Where a block from before the end marker stops, when it is one the kit wrote; None otherwise."""
    title = TITLE.match(text, at + len(START))
    for length, known in past if title else ():
        end = title.end()
        for _ in range(length):
            end += 2 if text.startswith("\r\n", end) else 1
        if end <= len(text) and _words(text[title.end():end]) == known:
            return end
    return None


def put_block(home, path, body, placed, past=()):
    """Puts the kit's block in path. placed: an earlier install had put it there. past: the (length, sha256)
    of each text it had before the end marker, its title line aside. Returns what was done: "added",
    "updated", "unchanged", "kept" (the person changed it: the new one waits in pending/) or "removed"."""
    key = path + "#brain-in-a-box"
    raw = read(path) if os.path.exists(path) else b""
    text = raw.decode("utf-8", "surrogateescape")
    nl = "\r\n" if "\r\n" in text else "\n"
    block = nl.join([START] + body.replace("\r\n", "\n").strip("\n").split("\n") + [END])
    at = text.find(START)
    if at < 0:
        if placed:
            return "removed"
        lead = nl if text.endswith("\n") else nl * 2
        new, done = text + (lead if text else "") + block + nl, "added"
    else:
        end = text.find(END, at)
        if end >= 0:
            end += len(END)
            written = [v for k, v in recorded(home).items() if k.endswith("#brain-in-a-box")]
            ours = _words(text[at:end]) in written + [_words(block)]
        else:
            end = _past_end(text, at, past)
            ours = end is not None
        if not ours:
            write(os.path.join(home, ".brain-in-a-box", "pending", os.path.basename(path)), (block + nl).encode("utf-8"), 0o644)
            return "kept"
        new, done = text[:at] + block + text[end:], "updated"
    if new == text:
        done = "unchanged"
    else:
        if done == "updated":
            backup = os.path.join(home, ".brain-in-a-box", "backups", time.strftime("%Y%m%d-%H%M%S"), os.path.basename(path))
            write(backup, raw, 0o600)
        write(path, new.encode("utf-8", "surrogateescape"), 0o644)
    record(home, {key: _words(block)})
    return done
