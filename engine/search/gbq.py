#!/usr/bin/env python3
"""gbq: the Brain's search, the same on macOS, Linux and Windows. Its launchers are engine/bin/gbq and,
on Windows, the gbq.cmd and gbq that install.ps1 writes.

    gbq query "<question>" [more words]    search and ask do the same
    gbq query ... --json                   with an option of gbrain's, its own output as it is (--brut: no option)
    gbq <anything else>                    gbrain, in the caller's folder

A question goes to two searches at once. gbrain finds by meaning, when it has the key of an embedding
service; brain_search finds by words, needs nothing and waits for nobody. gbrain's notes come first, then
the two best that only the words found. Whatever happens to gbrain, the words answer and the first line
says why: an agent that is told nothing tells its user that their Brain holds nothing.
The more words are for the search by words alone: they blur a search by meaning.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))   # last: nothing in this folder stands in for one of Python's own modules
import brain_search as bs  # noqa: E402

WINDOWS = os.name == "nt"
GIVEN = os.environ.get("GBQ_READ_TIMEOUT", "").strip()
PATIENCE = min(int(GIVEN) if GIVEN.isdecimal() else 0, 600) or 25   # seconds given to gbrain: an agent waits too
QUESTIONS = ("query", "search", "ask")
REINDEX = ("sync", "embed")
BY_GBRAIN, BY_WORDS, CLOSEST = 5, 2, 2                       # notes shown of each; when nothing is sure
WHY = {
    "absent": "gbrain is not installed",
    "start": "gbrain does not start",
    "slow": "gbrain, busy or stuck, gave no answer in %d s" % PATIENCE,
    "busy": "gbrain's base is held by another program",
    "shut": "gbrain cannot write its files: in a sandbox, call %s by this full path, with no pipe or redirection"
            % Path.home().joinpath(".local", "bin", "gbq"),
    "failed": "gbrain failed",
    "key": "search by meaning is down: its key was refused",
    "service": "search by meaning is down: its service does not answer, or has no credit left",
    "words": "search by meaning is down: gbrain searched without it",
    "empty": "gbrain knows none of the notes",
    "gone": "gbrain's base is gone, the next night makes another one",
}

Found = namedtuple("Found", "mark name page title date superseded text")
CONTROLS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")   # what ends a line, or acts on a terminal


# --- gbrain ---

def bun_bin():
    """Where the installers put gbrain: install.ps1 alone follows BUN_INSTALL."""
    return Path(WINDOWS and os.environ.get("BUN_INSTALL") or Path.home() / ".bun") / "bin"


def gbrain_exe():
    p = bun_bin() / ("gbrain.exe" if WINDOWS else "gbrain")
    return str(p) if p.is_file() else None


def set_aside():
    """Whether install.ps1 could not set gbrain up: it says so in the file `engine`."""
    try:
        return (HERE / "engine").read_text(encoding="utf-8").strip() == "brain_search"
    except OSError:
        return False


def spared():
    """Why gbrain is not asked, or None. "" when it has no embedding service, or was never set up: it could
    only search by words too. "gone": it would first make itself a new base, and one that is cut short, here
    after PATIENCE, never opens again."""
    folder = os.environ.get("GBRAIN_HOME", "").strip() or str(Path.home())
    try:
        with open(os.path.join(folder, ".gbrain", "config.json"), encoding="utf-8-sig") as f:
            config = json.load(f)
        if config.get("embedding_disabled") is True:
            return ""
        if config.get("engine") == "pglite" and not os.path.exists(os.path.join(config["database_path"], "PG_VERSION")):
            return "gone"
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        pass
    return None


def child_env():
    # gbrain is a `#!/usr/bin/env bun` script: a terminal opened before Bun was installed lacks its folder.
    return dict(os.environ, PATH=str(bun_bin()) + os.pathsep + os.environ.get("PATH", ""))


def kill_tree(p):
    # gbrain.exe is a shim that starts bun.exe: killing the shim alone leaves bun running.
    taskkill = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
    subprocess.run([taskkill, "/F", "/T", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def read(exe, args):
    """(what gbrain answers, what it says besides, its exit code or None when it had to be stopped).
    It starts where no session writes: Bun reads there a bunfig.toml, whose preload runs before gbrain, a
    .env and a tsconfig.json, and Codex asks without its sandbox (engine/codex/brain-in-a-box.rules)."""
    p = subprocess.Popen([exe] + args, cwd=str(HERE) if WINDOWS else "/", env=child_env(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stops = (kill_tree,) if WINDOWS else (subprocess.Popen.terminate, subprocess.Popen.kill)
    for stop in (None,) + stops:
        if stop:
            stop(p)
        try:
            out, err = p.communicate(timeout=5 if stop else PATIENCE)
            return out, err.decode("utf-8", "replace"), None if stop else p.returncode
        except subprocess.TimeoutExpired:
            pass
    return b"", "", None


def cause(said, code):
    """Why gbrain gave no answer: a name in WHY."""
    return ("shut" if "writer lock file" in said else "busy" if "pglite_busy" in said else
            "slow" if code is None else "failed")


def by_meaning(exe, question):
    """(the notes gbrain finds, "") when it answers by meaning; else (None, why): a name in WHY, or ""
    when it has no key, which is no breakdown."""
    why = spared()
    if why is not None:
        return None, why
    if not exe:
        return None, "absent"
    try:
        out, said, code = read(exe, ["query", "--json", "--limit", "10", question])
    except OSError:
        return None, "start"
    try:
        rows = [r for r in json.loads(out.decode("utf-8", "replace")) if r["slug"] and r["chunk_text"]]
    except (ValueError, TypeError, KeyError):
        return None, cause(said, code)
    if any(r.get("cosine") is not None for r in rows):
        return rows, ""
    if "embedding_auth_failed" in said:
        return None, "key"
    if "embeds failed" in said or "embed deadline" in said:
        return None, "service"
    return None, "words" if rows else "empty"


# --- an answer ---

def from_gbrain(rows, notes, asked, brain, sure):
    """gbrain's rows as notes: the file, its date, and the passage as the note holds it now. gbrain read
    them last night: one whose file is gone is left out, when the list of the notes is sure."""
    pages = {(bs.under(n.path, bs.team()), n.page): n for n in notes}
    found = {}
    for r in rows:
        page, source = r["slug"], r.get("source_id")
        note = pages.get((source == "company", page))
        if not note and sure and source in ("vault", "company"):
            continue
        cosine, day = r.get("cosine"), str(r.get("effective_date") or "")[:10]
        mark = "words" if cosine is None else "%.2f" % cosine
        passage = bs.plain(re.sub(r"\A(\s*#+ .*\n)+", "", r["chunk_text"]))
        if note:
            try:
                fresh, _, _, body = bs.read_note(note.path, note.path.replace(os.sep, "/"))
                note, now = fresh._replace(page=note.page), bs.plain(body)
            except OSError:
                now = passage
            entry = Found(mark, bs.shown(note.path, brain), *note[1:],
                          bs.excerpt(passage if passage in now else now, asked))
        else:
            gone = r.get("superseded_by") or ("" if r.get("status") in ("superseded", "reversed") else None)
            entry = Found(mark, "gbq get " + page, page, r.get("title") or page,
                          day if r.get("effective_date_source") != "fallback" else "", gone, bs.excerpt(passage, asked))
        found.setdefault(entry.name, entry)
    return list(found.values())


def tell(found):
    """The notes as an agent reads them, a line and a passage each, what another one replaces last."""
    for f in sorted(found, key=lambda f: f.superseded is not None):
        facts = [f.date] if f.date else []
        if f.page.startswith(("clippings/", "imports/")):
            facts.append("from outside")
        line = "[%s] %s — %s" % (f.mark, f.name, f.title)
        if facts:
            line += " (%s)" % ", ".join(facts)
        if f.superseded is not None:
            line += " SUPERSEDED by %s" % f.superseded if f.superseded else " SUPERSEDED"
        print("\n%s\n  %s" % (CONTROLS.sub(" ", line), CONTROLS.sub(" ", f.text)))


def answer(args, ask_gbrain):
    """Prints it. ask_gbrain: by_meaning, for one question."""
    if args and " " in args[0].strip():
        question, more = args[0].strip(), " ".join(args[1:])
    else:
        question, more = " ".join(args).strip(), ""
    if not question:
        print('usage: gbq query "<question>" [10 to 15 words the note would use]')
        return 2
    everything, brain = question + " " + more, bs.vault()
    hits, notes, late, broken = [], [], "", ""
    with ThreadPoolExecutor(1) as other:
        meaning = other.submit(ask_gbrain, question)
        try:
            hits, notes, late = bs.ask(everything, BY_GBRAIN, brain)
        except (OSError, sqlite3.DatabaseError) as e:
            broken = str(e)
        rows, why = meaning.result()
    try:
        # A list that is late still tells which notes are gone; an empty one, late or broken, tells nothing.
        found = from_gbrain(rows or [], notes, bs.words(everything), brain, notes or not (late or broken))[:BY_GBRAIN]
    except (AttributeError, TypeError, ValueError):   # gbrain updates itself: rows of another shape
        rows, found, why = [], [], "failed"
    if rows and not found:
        why = "empty"
    alone = "by words alone%s in %s" % (" (%s)" % WHY[why] if why else "", brain)
    named = {f.name for f in found}
    worded = [Found("words", bs.shown(h.note.path, brain), *h.note[1:], h.text) for h in hits]
    worded = [w for w in worded if w.name not in named][:BY_WORDS if found else None]
    if broken and not found:
        print("The search failed. By words in %s: %s. By meaning: %s." % (brain, broken, WHY.get(why, "gbrain has no key")))
        return 1
    if found:
        print("Found by meaning, then by words, in %s:" % brain if not broken else
              "Found by meaning alone in %s (the search by words failed: %s):" % (brain, broken))
    elif not notes:
        print("There is no note in %s." % brain)
    elif not hits:
        print("Nothing found %s." % alone)
    elif bs.sure(hits, everything):
        print("Found %s:" % alone)
    else:
        print("Nothing sure %s. The closest:" % alone)
        worded = worded[:CLOSEST]
    tell(found + worded)
    if late:
        print("\nSome notes may be missing: %s." % late)
    if not more:
        print("\nNot it? Ask again and add, after the question, 10 to 15 words the note would use: synonyms, "
              "names, the other language.")
    return 0


# --- the rest is gbrain's ---

def as_it_is(exe, args):
    """A question with options of gbrain's: prints what it answers. Returns its exit code (124 when it was
    stopped) and why it failed, a name in WHY."""
    if spared() == "gone":
        print("gbq: %s" % WHY["gone"], file=sys.stderr)
        return 1, "gone"
    try:
        out, said, code = read(exe, [a for a in args if a != "--brut"])
    except OSError as e:
        print("gbq: gbrain does not start (%s)" % e, file=sys.stderr)
        return 126, "start"
    why = "" if code == 0 else cause(said, code)
    if why == "busy":
        said = ""   # gbrain says to stop the program that holds its base: another agent's
    if why not in ("", "failed"):
        said += "gbq: %s\n" % WHY[why]
    elif not (out.strip() or said.strip()):
        said = "gbq: gbrain said nothing (exit code %d)\n" % code
    if why and out and not out.endswith(b"\n"):
        out += b"\n"   # cut short: the words' answer starts its own line
    sys.stdout.flush()
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    sys.stderr.write(said)
    return 124 if code is None else code, why


def pass_on(exe, argv):
    if argv[:1] == ["sync"]:
        # Git Bash hands over C:/Users/...; gbrain knows the vault's source by its path.
        argv = [os.path.normpath(os.path.abspath(a)) if before == "--repo" else a for before, a in zip([""] + argv, argv)]
    try:
        if WINDOWS:
            return subprocess.run([exe] + argv, env=child_env()).returncode
        os.execve(exe, [exe] + argv, child_env())
    except OSError as e:
        print("gbq: gbrain does not start (%s)" % e, file=sys.stderr)
        return 126


def main(argv):
    for stream in (sys.stdout, sys.stderr):   # a Windows console's code page has no "—"
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    cmd, args = (argv[0] if argv else ""), argv[1:]
    exe = None if set_aside() else gbrain_exe()
    options = [i for i, a in enumerate(args) if a.startswith("-") and " " not in a]
    asked = args
    if options:   # the question is before them, else in quotes, else in the words left
        asked = args[:options[0]] or [a for a in args if " " in a.strip()] or [a for a in args if a[:1] != "-"]
    if exe and (cmd == "graph-query" or cmd in QUESTIONS and options):
        code, why = as_it_is(exe, argv)
        if code == 0 or cmd == "graph-query" or "--json" in args:
            return code
        return answer(asked, lambda _: (None, why))
    if cmd in QUESTIONS:
        return answer(asked, lambda question: by_meaning(exe, question))
    if exe:
        return pass_on(exe, argv)
    if cmd in REINDEX:
        return subprocess.run([sys.executable, "-I", str(HERE / "brain_search.py"), "index"]).returncode
    print("gbq: %s: only gbq query works. The installer, run again, puts gbrain back." % WHY["absent"], file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
