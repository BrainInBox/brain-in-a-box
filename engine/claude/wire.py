"""Wires Claude Code to the kit: its hooks in ~/.claude/settings.json with the right to read the notes, and
the kit's block in ~/.claude/CLAUDE.md. For both installers.

    python3 -I engine/claude/wire.py [--ps1 <python.exe>] before
    python3 -I engine/claude/wire.py [--ps1 <python.exe>] settings [<before>]
    python3 -I engine/claude/wire.py [--ps1 <python.exe>] block [<before>]

"before" runs ahead of the install. It stops it (exit 1, the reason printed) on a settings.json the kit
cannot add to, left untouched. Else it prints what an earlier install had put in place, as names with
commas: what is on that list and no longer there was taken out by the person, and stays out. The list is
empty when none of the kit's hooks is wired: a first install, or settings lost, gets everything. For a kit
that kept no record it is worked out once, and put on record: the next run, or this one again when it was
cut short, must not take what it has just copied for something the person took out.
With BIAB_APP set, the app runs the install: hooks and a block are added, and nothing else changes in these
two files. The app puts back one where more did, and calls the install failed.
"settings" and "block" print lines "ok <text>" or "warn <text>": in English, in ASCII French with --ps1.
"""
import json
import os
import re
import shlex
import sys

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ENGINE, "hooks"))
import _agents  # noqa: E402
import _files  # noqa: E402
import _kit  # noqa: E402

H = os.path.expanduser("~")
SETTINGS = os.path.join(H, ".claude", "settings.json")
CLAUDE_MD = os.path.join(H, ".claude", "CLAUDE.md")
HOOKS_DIR = os.path.join(H, ".claude", "hooks", "brain")
APP = os.environ.get("BIAB_APP")
HOOKS = {"UserPromptSubmit": ["correction-detector.py"],
         "Stop": ["session-recap.py"],
         "SessionStart": ["gbrain-update-check.py", "controle-sessionstart.py"]}
RETIRED = ("session-logger.py", "session-indexer.py")   # earlier kits wired them, for logs nothing reads
# As the kit's instructions write it, and from the PATH. "query" alone: gbrain's other commands write. Not
# for PowerShell: gbq is gbq.cmd there, and cmd.exe reads its arguments again.
SEARCH = ["Bash(gbq query:*)", "Bash(~/.local/bin/gbq query:*)"]
# In a home that is this one: a settings.json brought from another computer names hooks that are not here.
OURS = re.compile(r"(?:~|\$HOME|\$\{HOME\}|%s)/\.claude/hooks/brain/([\w-]+\.py)\b" % re.escape(H.replace("\\", "/")),
                  re.I if os.name == "nt" else 0)
BLOCK = "CLAUDE.md"
# The block's text in the kits that wrote it without an end marker (_files.put_block).
PAST = ((2422, "948303c0c6ee3e03a6e508675ca016f8a40b8aa9fe268498d0d5d6258a584717"),
        (2892, "8f63e3e9d9602ad2759223dc6f837a0ef6fc859d1ea289a2316e4831b7d7f774"))
TEXT = {
    "there": ("settings.json: hooks already registered", "hooks UserPromptSubmit/Stop/SessionStart cables"),
    "wired": ("settings.json: hooks registered", "hooks UserPromptSubmit/Stop/SessionStart cables"),
    "backup": (" (previous version: %s)", " (version d'avant : %s)"),
    "out": ("settings.json: you took out %s, left so (to put back: %s)", "settings.json : tu as retire %s, laisse ainsi (pour remettre : %s)"),
    "reads": ("Claude Code reads and searches your notes without asking; to write there, it still asks (to undo: /permissions in Claude Code)",
              "Claude Code lit tes notes sans demander ; pour y ecrire, il demande encore (pour l'enlever : /permissions dans Claude Code)"),
    "elsewhere": ("CLAUDE_CONFIG_DIR is %s: the kit writes in ~/.claude, a Claude Code that uses that other folder does not get the brain",
                  "CLAUDE_CONFIG_DIR vaut %s : le kit ecrit dans .claude, un Claude Code qui utilise cet autre dossier n'a pas le cerveau"),
    "added": ("appended (your existing content preserved)", "ajoute (ton contenu existant preserve)"),
    "unchanged": ("already present (skip)", "deja present (skip)"),
    "updated": ("the kit's block brought up to date, the rest of the file as it was", "bloc du kit mis a jour, le reste du fichier intact"),
    "kept": ("the kit's block was changed on this machine, kept as is; the new version is in ~/.brain-in-a-box/pending/CLAUDE.md",
             "tu as modifie le bloc du kit, garde tel quel ; la nouvelle version est dans .brain-in-a-box\\pending\\CLAUDE.md"),
    "removed": ("you took the kit's block out, left so (to put it back: %s)", "tu as retire le bloc du kit, laisse ainsi (pour le remettre : %s)"),
    "stop": ("%s %s. It was left untouched: fix it, then run %s", "%s %s. Laisse tel quel, hooks NON cables : corrige-le, puis lance %s"),
    "utf8": ("is not UTF-8 text (line %d)", "n'est pas du texte UTF-8 (ligne %d)"),
    "json": ("is not valid JSON (line %d, column %d: %s)", "n'est pas du JSON valide (ligne %d, colonne %d : %s)"),
    "object": ('is JSON, but not a settings object with a "hooks" object', "n'est pas un objet de reglages avec un objet \"hooks\""),
    "groups": ('has a "hooks"."%s" that is not a list of hook groups', "a un \"hooks\".\"%s\" qui n'est pas une liste de groupes de hooks"),
    "permissions": ('has "permissions" that are not lists of rules', "a des \"permissions\" qui ne sont pas des listes de regles"),
}


class Stop(Exception):
    """A settings.json the kit cannot add to; args: the key of TEXT and what goes in it."""


def load():
    """(its bytes, None without one; the settings)."""
    raw = _files.read(SETTINGS) if os.path.exists(SETTINGS) else None
    try:
        text = (raw or b"").decode("utf-8-sig")   # -sig: Notepad and PowerShell 5.1 write a BOM
        d = json.loads(text) if text.strip() else {}
    except UnicodeDecodeError as e:
        raise Stop("utf8", raw[:e.start].count(b"\n") + 1)
    except json.JSONDecodeError as e:
        raise Stop("json", e.lineno, e.colno, e.msg)
    if not isinstance(d, dict) or not isinstance(d.get("hooks", {}), dict):
        raise Stop("object")
    for event in HOOKS:
        groups = d.get("hooks", {}).get(event, [])
        if not (isinstance(groups, list) and all(isinstance(g, dict) and isinstance(g.get("hooks", []), list)
                                                 and all(isinstance(h, dict) for h in g.get("hooks", [])) for g in groups)):
            raise Stop("groups", event)
    rules = d.get("permissions", {})
    if not isinstance(rules, dict) or not all(isinstance(rules.get(k, []), list) and all(isinstance(r, str) for r in rules.get(k, []))
                                              for k in ("allow", "deny", "ask")):
        raise Stop("permissions")
    return raw, d


def ours(hook):
    """The name of the kit's hook this one runs (a path in its command, or in its args), else None."""
    line = " ".join([str(hook.get("command", ""))] + [str(a) for a in hook.get("args") or []])
    m = OURS.search(line.replace("'\"'\"'", "'").replace("\\", "/"))   # an apostrophe as shlex.quote writes it
    return m.group(1) if m else None


def theirs(name):
    """Whether this hook's file is the person's: the kit did not put it there, or they changed it since."""
    path = os.path.join(HOOKS_DIR, name)
    return os.path.isfile(path) and _files.sha(_files.read(path)) != _files.recorded(H).get(path)


def before():
    _, d = load()
    if APP or not any(ours(h) for e in HOOKS for g in d.get("hooks", {}).get(e, []) for h in g.get("hooks", [])):
        return []
    known = _files.recorded(H)
    names = [n for e in HOOKS for n in HOOKS[e] if "%s#%s" % (SETTINGS, n) in known]
    if names:
        return names + ([BLOCK] if CLAUDE_MD + "#brain-in-a-box" in known else [])
    # A kit from before these records wired each hook it had put in the folder, and added its block. On
    # Windows it left gbrain-update-check.py out, until controle-sessionstart.py came.
    there = [n for e in HOOKS for n in HOOKS[e] if os.path.isfile(os.path.join(HOOKS_DIR, n))]
    if "controle-sessionstart.py" not in there:
        there = [n for n in there if n != "gbrain-update-check.py"]
    _files.record(H, dict.fromkeys(["%s#%s" % (SETTINGS, n) for n in there] + [CLAUDE_MD + "#brain-in-a-box"], ""))
    return there + [BLOCK]


def brains():
    """The person's notes: each folder a session may be told they are in (controle-sessionstart.py), and what a
    link there leads to: Claude Code looks at both. Never one that holds the whole home folder, keys and all."""
    home = os.path.join(os.path.realpath(H), "")
    named = [os.environ.get("BRAIN_DIR", "").strip(), "~/Documents/Brain", "~/Brain"]
    there = [d for d in (os.path.abspath(os.path.expanduser(n)) for n in named if n)
             if any(os.path.isdir(os.path.join(d, p)) for p in ("Profile", "Profil"))
             and not home.startswith(os.path.join(os.path.realpath(d), ""))]
    # One rule for two spellings on Windows: PowerShell does not read back a file whose keys differ by case alone.
    return list({os.path.normcase(f): f for d in there for f in (d, os.path.realpath(d))}.values())


def whole(folder):
    """Claude Code's pattern for all of a folder: from the root ("//"), where C:\\ is /c/."""
    path = os.path.join(folder, "").replace(os.sep, "/")
    return "Read(/%s**)" % re.sub(r"^([A-Za-z]):", lambda m: "/" + m.group(1).lower(), path)


def permit(d, had):
    """Lets Claude Code read the notes and search them from any folder: what permissions.allow lacks goes in.
    Nothing that writes: what enters the brain, every agent reads again, so the person sees it first.
    Returns those rules, none where the person has their own, and the ones they took out."""
    notes, mine = brains(), d.get("permissions", {})
    own = " ".join(mine.get("deny", []) + mine.get("ask", []))
    if APP or not notes or any(name in own for name in ["gbq"] + [os.path.basename(n) or n for n in notes]):
        return [], []
    rules = [whole(n) for n in notes] + SEARCH
    known = _files.recorded(H) if had else {}
    missing = [r for r in rules if r not in mine.get("allow", [])]
    out = [r for r in missing if "%s#%s" % (SETTINGS, r) in known]
    if len(out) < len(missing):
        d.setdefault("permissions", {}).setdefault("allow", []).extend(r for r in missing if r not in out)
    return rules, out


def settings(had, python):
    raw, d = load()
    old, out = json.dumps(d, sort_keys=True), []

    def entry(name):
        path = os.path.join(HOOKS_DIR, name)
        # Windows, exec form: Claude Code starts python.exe itself. The shell form needs Git Bash; without
        # it Claude falls back to PowerShell, which cannot run '"python.exe" "hook.py"'.
        if python:
            return {"type": "command", "command": python, "args": [path]}
        return {"type": "command", "command": shlex.quote(path)}   # sh runs it: a space in the home folder

    def adapted(h):
        """Whether the person changed the command that starts this hook of the kit's."""
        return not python and h.get("command") not in (os.path.join(HOOKS_DIR, ours(h)), entry(ours(h))["command"])

    leaving = () if APP else [n for n in RETIRED if not theirs(n)]
    for event in HOOKS:
        groups = d.get("hooks", {}).get(event, [])
        for g in list(groups):
            stay = [h for h in g.get("hooks", []) if ours(h) not in leaving or adapted(h)]
            if len(stay) < len(g.get("hooks", [])):
                g["hooks"] = stay
                if not stay:
                    groups.remove(g)
    for event, names in HOOKS.items():
        for name in names:
            groups = d.get("hooks", {}).get(event, [])
            mine = [(g, h) for g in groups for h in g.get("hooks", []) if ours(h) == name]
            seen = []
            for g, h in mine:
                if python:   # the shell form of an older install, another Python: today's Python
                    h.pop("shell", None)
                elif adapted(h):
                    continue
                h.update(entry(name))
                if g.get("matcher", "") in seen:   # an older kit, run since, adds its own beside
                    g["hooks"].remove(h)
                    if not g["hooks"]:
                        groups.remove(g)
                seen.append(g.get("matcher", ""))
            if not mine and name in had:
                out.append(name)
            elif not mine:
                groups = d.setdefault("hooks", {}).setdefault(event, [])
                group = next((g for g in groups if g.get("matcher", "") == ""), None)
                if group is None:
                    group = {"matcher": "", "hooks": []}
                    groups.append(group)
                group.setdefault("hooks", []).append(entry(name))
        for g in d.get("hooks", {}).get(event, []):
            if g.get("hooks") and all(ours(h) for h in g["hooks"]):
                g.setdefault("matcher", "")   # Cursor skips a settings.json where no group has one
    rules, refused = permit(d, had)
    said = [("ok", "there")]
    if json.dumps(d, sort_keys=True) != old:
        bak = _files.keep(SETTINGS, raw) if raw is not None else None
        _files.write(SETTINGS, (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
        said = [("ok", "wired")] + ([("", "backup", bak)] if bak else [])
    _files.record(H, {"%s#%s" % (SETTINGS, n): _files.sha(json.dumps(entry(n), sort_keys=True).encode("utf-8"))
                      for names in HOOKS.values() for n in names})
    _files.record(H, {"%s#%s" % (SETTINGS, r): _files.sha(r.encode("utf-8")) for r in rules})
    if rules and not refused:
        said.append(("ok", "reads"))
    own, orca = os.environ.get("CLAUDE_CONFIG_DIR", ""), os.environ.get("ORCA_CLAUDE_CONFIG_DIR", "")
    # Orca points it at a folder per account, and copies these hooks there itself.
    if own and own != orca and os.path.realpath(os.path.expanduser(own)) != os.path.realpath(os.path.dirname(SETTINGS)):
        said.append(("warn", "elsewhere", own))
    return said + ([("ok", "out", ", ".join(out + refused))] if out + refused else [])


def block(had, python):
    if APP and os.path.exists(CLAUDE_MD) and _files.START.encode() in _files.read(CLAUDE_MD):
        return [("ok", "unchanged")]
    body = _kit.typed(_files.read(os.path.join(ENGINE, "CLAUDE.global.template.md")).decode("utf-8"), python)
    done = _files.put_block(H, CLAUDE_MD, body, BLOCK in had, PAST)
    return [("warn" if done == "kept" else "ok", done)]


def main(argv):
    python = None
    if argv[:1] == ["--ps1"]:
        python, argv = argv[1], argv[2:]

    def t(key, *args):
        text = TEXT[key][1 if python else 0]
        return text % args if args else text

    def again(*choice):
        return _kit.again(os.path.dirname(ENGINE), python, *choice)

    try:
        if argv[0] == "before":
            print(",".join(before()))
            return 0
        had = [n for n in "".join(argv[1:]).split(",") if n]
        said = settings(had, python) if argv[0] == "settings" else block(had, python)
    except Stop as e:
        print(("warn " if python else "") + t("stop", SETTINGS, t(*e.args), again()))
        return 1
    lines = []
    for how, *what in said:
        if what[0] in ("out", "removed"):
            what.append(again("agents", ",".join(_agents.lire(H)[0].agents)))
        if how:
            lines.append("%s %s" % (how, t(*what)))
        else:
            lines[-1] += t(*what)
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
