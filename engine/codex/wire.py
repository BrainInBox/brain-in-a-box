"""The kit's one hook in Codex's own files, for engine/harness/wire.py: its entry in hooks.json, and in
config.toml the approval Codex otherwise asks for, in the way of the session, when it does not know a hook.

Codex knows one by its place (<hooks.json>:session_start:<group>:<entry>) and the sha256 of its entry.
So the kit's goes last, where it moves none of the person's; each pass looks where it is now, since
another tool may have put one before it; and only the kit's own line, word for word, is ever approved.

What the person has is added to, not rewritten: without the two additions their files are as they were, to
the byte. Both files are written, or neither is.
"""
import copy
import hashlib
import json
import os
import re
import subprocess

from _files import keep, read, write
from _headless_codex import find_codex

# The six hooks the kit had before the bridge, as it wrote them or as Codex copied them from Claude Code.
LABEL = {"SessionStart": "session_start", "UserPromptSubmit": "user_prompt_submit", "Stop": "stop"}
OLD = re.compile(r"[/\\]hooks[/\\]brain[/\\](?:correction-detector|session-(?:logger|indexer|recap)"
                 r"|gbrain-update-check|controle-sessionstart)\.py")
NOTE = "# brain-in-a-box: its hook, approved for you (/hooks in Codex shows it, and turns it off)"
# Of TOML, what it takes to know where a value ends: comments, strings, brackets.
TOKEN = re.compile(r"""#[^\n]*|\"{3}(?:\\.|[^\\])*?\"{3,}|'{3}.*?'{3,}|"(?:\\.|[^"\\\n])*"|'[^'\n]*'|[^][{}\n#"']+|.""", re.S)
BLANK = "\ufeff \t\r\n"


class Refused(Exception):
    """Nothing was written. args: a key of TEXT in engine/harness/wire.py, and what goes in it."""


def newline(text):
    return "\r\n" if "\r\n" in text else "\n"


def trust(command):
    """The sha256 Codex wants for the kit's entry (codex-rs/hooks/src/engine/discovery.rs, hook_hash: the
    same from 0.162.1 to 0.179.0)."""
    ident = {"event_name": "session_start",
             "hooks": [{"async": False, "command": command, "timeout": 30, "type": "command"}]}
    return "sha256:" + hashlib.sha256(json.dumps(ident, sort_keys=True, separators=(",", ":"),
                                                 ensure_ascii=False).encode("utf-8")).hexdigest()


# ── hooks.json ──
def drop_old(hooks):
    """Takes the six old ones out. Returns the place of the one that gave the brain, None without one, and
    the places of the person's that this moves."""
    place, moved = None, []
    for event, label in LABEL.items():
        groups = hooks.get(event, [])
        for g, group in enumerate(groups):
            left = []
            for i, h in enumerate(group.get("hooks", [])):
                at = "%s:%d:%d" % (label, g, i)
                if not OLD.search(str(h.get("command"))):
                    moved += [at] * (len(left) < i)
                    left.append(h)
                elif "controle-sessionstart" in h["command"]:
                    place = at
            if left != group.get("hooks", []):
                group["hooks"] = left   # even empty, it keeps the place of the next ones
        if groups and not any(group.get("hooks") for group in groups):
            del hooks[event]
    return place, moved


def with_group(text, group):
    """hooks.json with one more group for SessionStart, the last. It goes before a closing bracket: the first
    one that makes the file say just that."""
    d = json.loads(text) if text.strip() else {}
    want = copy.deepcopy(d)
    want.setdefault("hooks", {}).setdefault("SessionStart", []).append(group)
    if not text.strip():
        return json.dumps(want, indent=2, ensure_ascii=False) + "\n"
    name, value, close = "", group, "]"
    if "SessionStart" not in d.get("hooks", {}):
        name, value, close = ('"SessionStart": ', [group], "}") if "hooks" in d else ('"hooks": ', want["hooks"], "}")
    new = name + json.dumps(value, indent=2, ensure_ascii=False)
    for at in (m.start() for m in re.finditer(re.escape(close), text)):
        head = text[:at].rstrip()
        pad = newline(text) + re.match(r"[ \t]*", text[text.rfind("\n", 0, at) + 1:]).group()
        out = (head + ("" if head[-1:] in ("[", "{") else ",") + pad + "  " + new.replace("\n", pad + "  ")
               + (text[len(head):at] or pad) + text[at:])
        try:
            if json.loads(out) == want:
                return out
        except ValueError:
            pass
    raise ValueError


def placed(text, command, was, again):
    """hooks.json with the kit's hook in it, the hook's place, the one it had before (None: it is new), and
    drop_old's. No place for one the person changed: it is theirs, and theirs to approve."""
    entry = {"type": "command", "command": command, "timeout": 30}
    d = json.loads(text) if text.strip() else {}
    hooks = d.get("hooks", {})
    before = json.dumps(hooks)
    old, moved = drop_old(hooks)
    if json.dumps(hooks) != before:
        text = json.dumps(d, indent=2, ensure_ascii=False) + "\n"
    groups = hooks.get("SessionStart", [])
    for g, group in enumerate(groups):
        for i, h in enumerate(group.get("hooks", [])):
            if "agent-bridge.py" not in str(h.get("command")):
                continue
            if "matcher" in group or h not in (entry, dict(entry, command=was.get("command"))):
                return text, None, None, []
            if h != entry:   # the kit's own, of before its folder or its Python moved
                quoted = [json.dumps(c, ensure_ascii=False) for c in (h["command"], command)]
                h["command"], text = command, text.replace(*quoted)
                if json.loads(text) != d:
                    text = json.dumps(d, indent=2, ensure_ascii=False) + "\n"
            return text, "session_start:%d:%d" % (g, i), was.get("at") or old, moved
    if was and not again:
        raise Refused("removed")
    return with_group(text, {"hooks": [entry]}), "session_start:%d:0" % len(groups), old, moved


# ── config.toml ──
def lines(text):
    """Its lines, a value written over several of them in one piece."""
    out, depth = [""], 0
    for t in TOKEN.findall(text):
        if t in ('"', "'"):   # a string left open: what is added would be part of it
            raise ValueError
        out[-1] += t
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(t, 0)
        if t == "\n" and depth <= 0:
            out.append("")
            depth = 0
    return out


def headers(key):   # as the kit writes it, and as Codex may: a Windows path is best between single quotes
    return "[hooks.state.%s]" % json.dumps(key, ensure_ascii=False), "[hooks.state.'%s']" % key


def table(rows, key):
    """The numbers of the rows that say what is decided for the hook at that place; None when nothing is."""
    for n, row in enumerate(rows):
        if row.strip(BLANK) in headers(key):
            return range(n + 1, next((m for m in range(n + 1, len(rows)) if rows[m].lstrip().startswith("[")), len(rows)))
    return None


def says(rows, keys, what):
    return any(re.match(r"\s*%s\s*(?:#.*)?$" % what, rows[n]) for k in keys for n in table(rows, k) or ())


def check(rows, keys):
    """ValueError where hooks are set in a form no table can be added to: Codex would not read the file."""
    ours, where = re.compile("|".join("%s[\"']" % re.escape(k) for k in keys)), ""
    for line in (row.strip(BLANK) for row in rows):
        if line.startswith("["):
            where = line
        elif re.match(r"""["']?hooks["']?\s*[.=]""", line) if not where else (
                re.match(r"""\[\s*["']?hooks["']?\s*\]""", where) and re.match(r"""["']?state["']?\s*[.=]""", line)):
            raise ValueError
        if not line.startswith("#") and ours.search(line.replace("\\\\", "\\")) and not any(line in headers(k) for k in keys):
            raise ValueError


def with_table(text, key, digest, off):
    rows, nl = lines(text), newline(text)
    want = nl.join(['trusted_hash = "%s"' % digest] + ["enabled = false"] * off) + nl
    there = table(rows, key)
    if there is None:
        return text + (nl if text.endswith("\n") else nl * 2 if text else "") + nl.join([NOTE, headers(key)[0], want])
    for n in there:
        if re.match(r"\s*(?:trusted_hash|enabled)\s*=|\s*# command: ", rows[n]):
            rows[n] = ""
    rows[there.start - 1] = rows[there.start - 1].rstrip() + nl + want
    return "".join(rows)


def approved(text, home, at, last, moved, command, was, again):
    """config.toml with the hook approved where it is, and whether the person turned it off: it stays so."""
    def keys(place):   # Codex takes ~/.codex as it is, and CODEX_HOME without its links
        return ["%s:%s" % (os.path.join(b, "hooks.json"), place) for b in dict.fromkeys((home, os.path.realpath(home)))]
    rows, here, digest = lines(text), keys(at), trust(command)
    check(rows, here)
    if any(table(rows, k) is not None for place in moved for k in keys(place)):
        raise ValueError   # what the person approved, or turned off, would be so no more
    known, turned_off = 'trusted_hash\\s*=\\s*"%s"' % digest, "enabled\\s*=\\s*false"
    # Where nothing moved, what is there is the person's say in /hooks, and maybe a newer Codex's hash.
    same = at == last and command == was.get("command") and says(rows, here, "trusted_hash\\s*=.*")
    off = not again and (says(rows, here, turned_off) if same or says(rows, here, known)
                         else was.get("turned_off", False) or says(rows, keys(last), turned_off))
    for key in here:
        if not same or table(rows, key) is None or again and says(rows, [key], turned_off):
            if not says(rows, [key], known) or says(rows, [key], turned_off) != off:
                text = with_table(text, key, digest, off)
    return text, off


# ── both ──
def reads(home):
    """Whether Codex reads its settings; None when there is no asking it."""
    codex = find_codex()
    try:
        return subprocess.run(codex + ["features", "list"], env=dict(os.environ, CODEX_HOME=home), cwd=home,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30).returncode == 0 if codex else None
    except (OSError, subprocess.SubprocessError):
        return None


def only_adds(old, new):
    """Whether new is old with one more thing in it, and nothing else touched."""
    same = len(os.path.commonprefix([old, new]))
    return len(new) >= len(old) and new.endswith(old[same:])


def put(home, command, was, again, app=False):
    """The hook in place and approved. command: its line, for Codex's shell; was: what the last pass
    remembered ({}: never there); again: the person asks for it back; app: run by the app, which takes back
    all but an addition. Returns the files written and what to remember. A hook they took out is
    Refused("removed"), what the app would take back Refused("later"): the night does it."""
    config, hooks_json = os.path.join(home, "config.toml"), os.path.join(home, "hooks.json")
    raw = {p: read(p) if os.path.lexists(p) else None for p in (config, hooks_json)}
    path = hooks_json
    try:
        hooks, at, last, moved = placed((raw[hooks_json] or b"").decode("utf-8"), command, was, again)
        if at is None:
            return [], dict(was, home=home)
        path = config
        settings, off = approved((raw[config] or b"").decode("utf-8"), home, at, last, moved, command, was, again)
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise Refused("json" if path == hooks_json else "trust", path)
    # The approval first: a hook without one is a question, one without its hook is nothing.
    new = {config: settings.encode("utf-8"), hooks_json: hooks.encode("utf-8")}
    todo = [p for p in (config, hooks_json) if new[p] != (raw[p] or b"")]
    if app and todo and (off or not new[config].startswith(raw[config] or b"")
                         or not only_adds(raw[hooks_json] or b"", new[hooks_json])):
        raise Refused("later")
    if todo:
        good = reads(home)
        if good is False:   # already: what the kit adds could not be checked
            raise Refused("trust", config)
        copies = [keep(p, raw[p]) for p in todo if raw[p] is not None]
        try:
            for p in todo:
                write(p, new[p], 0o600)
            if good and not reads(home):
                raise Refused("trust", config)
        except (OSError, Refused):
            for p in todo:
                if raw[p] is not None:
                    write(p, raw[p], 0o600)
                elif os.path.exists(p):
                    os.unlink(p)
            for c in copies:
                os.unlink(c)
            raise
    return todo, {"home": home, "at": at, "command": command, "turned_off": off}
