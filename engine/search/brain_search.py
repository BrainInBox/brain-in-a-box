#!/usr/bin/env python3
"""Search by words in the vault and the team's: no key, no network, nothing but Python's SQLite (FTS5).

Each vault has its index, a file that can be thrown away: the notes are the only truth. Every call first
reads the notes that changed since the last one, the newest first, so what was written a minute ago is
found, and several agents may ask at once. gbq.py asks it at every question; by hand:

    brain_search.py index [--brain DIR]                     bring the index up to date, and compact it
    brain_search.py query "my question" [--k 5] [--json]
    brain_search.py health

    BRAIN_DIR    the vault, named in full (default: ~/Documents/Brain, else ~/Brain)
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
import unicodedata
from collections import namedtuple
from contextlib import closing
from functools import lru_cache
from pathlib import Path

FORMAT = 1                       # of the index: another number, and it is built again
WAIT = 5                         # seconds for another agent to finish writing
TURN = 0.2                       # seconds one writes before it lets the others in
READ_FOR = 10                    # seconds a question spends reading: the next ones, or the night, read the rest
UNUSED = 30 * 86400              # seconds after which an index that nobody asks is thrown away
CHUNK, OVERLAP = 1500, 300       # characters: a long note is several rows, that share a little
NOTE_MAX = 2_000_000             # characters read of one note
EXCERPT = 320                    # characters shown of the passage that answers
TITLE_WEIGHT = 2                 # a word of the title, the path or the aliases, against one of the text
SKIP = {"node_modules", "__pycache__"}
# The kit's explanations, where it puts them: they would answer every question.
GUIDES = {"./claude.md", "./agents.md", "agents/readme.md", "decisions/readme.md", "skills/readme.md", "team/readme.md"}
TABLES = ("create table note(path text primary key, mtime, size, page, title, date, superseded, first, last)",
          "create virtual table chunk using fts5(path unindexed, title, facts, body, "
          "tokenize='unicode61 remove_diacritics %d')" % (2 if sqlite3.sqlite_version_info >= (3, 27) else 1))
# Chinese, Japanese, Korean, Thai, Lao, Khmer, Burmese: words that no space separates. One token per
# character, asked two neighbours at a time.
DENSE = ("[\u0e00-\u0eff\u1000-\u109f\u1100-\u11ff\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
         "\uf900-\ufaff\U00020000-\U0003ffff]")
SPLIT = "\u200b"                 # put between them in the index: a separator nobody sees
HEADER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*$", re.S | re.M)
PROPERTY = re.compile(r"([^\s:#-][^:]*):(?=\s|$)")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

# superseded: None for a note in force, else what replaces it as the note says it ("" when it does not).
Note = namedtuple("Note", "path page title date superseded")
# held: how many of the question's telling words the passage and the title hold.
Hit = namedtuple("Hit", "note text score held")


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def vault():
    """BRAIN_DIR, else the usual place: the one with a profile folder first, as the hooks and the night find it
    (_vault_write.brain_dir). Only a folder named in full: nothing here depends on the caller's."""
    named = os.path.expanduser(os.environ.get("BRAIN_DIR", "").strip())
    if Path(named).is_absolute():
        return os.path.normpath(named)
    if named:
        print("[brain_search] BRAIN_DIR ignoré, il faut un chemin entier : %s" % named, file=sys.stderr)
    places = [home("Documents", "Brain"), home("Brain")]
    with_profile = [d for d in places if any(os.path.isdir(os.path.join(d, p)) for p in ("Profile", "Profil"))]
    there = [d for d in places if os.path.isdir(d)]
    return (with_profile + there + places)[0]


def team():
    return home("Documents", "BrainCo")


def index_path(brain):
    """One per vault: an answer never holds a note of another one."""
    return home(".brain-search", "index-%s.db" % hashlib.sha256(os.fsencode(brain)).hexdigest()[:8])


def under(path, root):
    return path.startswith(os.path.join(root, ""))


def shown(path, brain):
    """A note's path as an answer gives it, on one line: from the vault, or whole for a note of the team's."""
    return " ".join((os.path.relpath(path, brain).replace(os.sep, "/") if under(path, brain) else path).splitlines())


# --- a note ---

def page_name(path):
    """The name gbrain gives a note's page: "Projects/Tournée app.md" is projects/tournee-app."""
    parts = []
    for part in re.sub(r"\.mdx?$", "", path, flags=re.I).split("/"):
        part = re.sub("[\u0300-\u036f\u0591-\u05c7\ufe00-\ufe0f]", "", unicodedata.normalize("NFD", part))
        part = unicodedata.normalize("NFC", part).lower()
        part = "".join(c for c in part if c in "._-" or c.isspace()
                       or unicodedata.category(c)[0] in "LNM" and not c.isupper())   # ℝ has no small letter
        parts.append(re.sub(r"[\s-]+", "-", part).strip("-"))
    return "/".join(p for p in parts if p)


def properties(header):
    """The note's properties, a list on one line like the rest; none when it is text between two rules."""
    found, name = {}, None
    for line in header.splitlines():
        m = PROPERTY.match(line)
        if m:
            name, line = m.group(1).strip().lower(), line[m.end():]
            found[name] = ""
        if name:
            line = re.sub(r"(^|\s)#\s.*$", "", line).strip().lstrip("-").strip(" \t\"'[],")
            found[name] = (found[name] + " " + line).strip()
        elif line.strip() and not line.startswith("#"):
            break
    return found


def read_note(path, name):
    """(Note, the words that weigh more, what its other properties say, the text). name: the path in
    its vault, with slashes."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        text = f.read(NOTE_MAX)
    m = HEADER.match(text)
    p = properties(m.group(1)) if m else {}
    body = text[m.end():] if p else text
    where = name.rpartition(".")[0]
    file = where.rpartition("/")[2]
    h = re.search(r"^#[ \t]+(\S.*)$", body.partition("\n```")[0], re.M)
    if h:
        body = body[:h.start()] + body[h.end():]
    title = " ".join((h.group(1) if h else p.get("title") or file).split())
    day = DAY.search(p.get("date", "")) or DAY.match(file)
    by = p.get("superseded_by", "").split("|")[0].strip()
    by = "" if by.lower() in ("null", "none", "~") else by
    gone = by or p.get("status", "").lower() in ("superseded", "reversed")
    note = Note(path, page_name(name), title, day.group() if day else "", by if gone else None)
    heavy = "%s %s %s" % (title, where, p.pop("aliases", ""))
    return note, heavy, "\n".join("%s: %s" % said for said in p.items() if said[1]), body.strip()


# --- the index ---

def notes_in(root):
    """{path: (mtime, size)} of the notes under root. A root that may not be read is an error, not an
    empty vault: macOS keeps Documents from a program that was not allowed in. A link is not followed:
    it may lead out of the vault."""
    os.listdir(root)
    found = {}
    for folder, folders, files in os.walk(root):
        folders[:] = [d for d in folders if not d.startswith(".") and d not in SKIP]
        at = os.path.relpath(folder, root).lower() + "/"
        for name in files:
            low = name.lower()
            if low.endswith(".md") and low[0] != "." and low != "_template.md" and at + low not in GUIDES:
                path = os.path.join(folder, name)
                try:
                    path.encode("utf-8")
                    s = os.lstat(path)
                except (OSError, UnicodeEncodeError):
                    continue
                if stat.S_ISREG(s.st_mode):
                    found[path] = (s.st_mtime, s.st_size)   # in nanoseconds, 1601 is more than SQLite holds
    return found


def prepare(db):
    """Makes the tables, or makes them again when the index is another version's."""
    def current():
        return db.execute("pragma user_version").fetchone()[0] == FORMAT

    if current():
        return
    db.execute("begin immediate")
    if not current():   # another agent may just have done it
        for statement in ("drop table if exists note", "drop table if exists chunk") + TABLES:
            db.execute(statement)
        db.execute("pragma user_version = %d" % FORMAT)
    db.execute("commit")
    try:
        os.unlink(home(".brain-search", "index.json"))   # what the kit's former search kept there
    except OSError:
        pass


def count(db):
    return db.execute("select count(*) from note").fetchone()[0]


def known(db):
    """{path: (mtime, size)} of its notes, as they were when it read them."""
    return {p: (mtime, size) for p, mtime, size in db.execute("select path, mtime, size from note")}


def refresh(db, files, roots, hidden, seconds):
    """Reads what changed, the newest first, and returns how many notes it had no time for or could not open.
    It writes them as it goes: the other agents get their turn, and a first pass cut short is not lost. What
    the index holds of a hidden root stays."""
    held, end, closed = known(db), time.monotonic() + seconds, 0
    todo = sorted((p for p in files if held.get(p) != files[p]), key=files.get)   # taken from the end
    gone = [p for p in held if p not in files and not any(under(p, r) for r in hidden)]
    if gone:   # unless it is there now: written since files was listed, and read by the agent who wrote it
        now = {p for r in roots if r not in hidden for p in notes_in(r)}
        todo += [p for p in gone if p not in now]
    while todo:
        db.execute("begin immediate")
        turn = time.monotonic() + TURN
        while todo:
            path = todo.pop()
            row = db.execute("select mtime, size, first, last from note where path = ?", (path,)).fetchone()
            if row and row[:2] == files.get(path):
                continue   # another agent read it meanwhile
            if row:
                db.execute("delete from chunk where rowid between ? and ?", row[2:])
                db.execute("delete from note where path = ?", (path,))
            if path in files and not add(db, path, files[path], next(r for r in roots if under(path, r))):
                closed += 1
            if time.monotonic() >= turn:
                break
        db.execute("commit")
        if not todo or time.monotonic() >= end and todo[-1] in files:   # what is gone goes first, all of it
            break
        time.sleep(0.02)   # the others look every 100 ms: without it they never get their turn
    return len(todo) + closed


def add(db, path, state, root):
    """Whether the note opened: not when it may not be read, nor when its text is still in the cloud."""
    try:
        note, heavy, facts, body = read_note(path, os.path.relpath(path, root).replace(os.sep, "/"))
    except OSError:
        return False
    first = 1 + (db.execute("select max(last) from note").fetchone()[0] or 0)
    texts = [body[i:i + CHUNK + OVERLAP] for i in range(0, max(len(body), 1), CHUNK)]
    db.executemany("insert into chunk(rowid, path, title, facts, body) values(?, ?, ?, ?, ?)",
                   [(first + i, path, spaced(heavy), spaced(facts), spaced(t)) for i, t in enumerate(texts)])
    db.execute("insert into note values(?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (path,) + state + note[1:] + (first, first + len(texts) - 1))
    return True


def on_index(work, brain=None):
    """(work(db), the notes there are, why some may be missing from the index or ""), with an index brought up
    to date. A damaged one is built again; one that another agent is writing, or that this program may only
    read, answers with what it holds; when there is none to be had, one is made in memory, for a question."""
    brain = brain or vault()
    target, files, hidden, behind = index_path(brain), {}, [], ""
    roots = [brain] + [t for t in [team()] if t != brain and os.path.isdir(t)]
    for root in roots:
        try:
            files.update(notes_in(root))
        except PermissionError as e:
            hidden.append(root)
            behind = str(e)
    for path in (target, target, ":memory:")[:2 if work is compact else 3]:
        try:
            if path == target:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                try:
                    os.utime(path)   # the day it was last asked, for drop_unused()
                except FileNotFoundError:
                    os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))   # its owner's alone
                except OSError:
                    pass   # it may only be read
            with closing(sqlite3.connect(path, timeout=WAIT, isolation_level=None)) as db:
                prepare(db)
                late = behind
                try:
                    left = refresh(db, files, roots, hidden, float("inf") if work is compact else READ_FOR)
                    if left and not late:
                        late = "%d notes read of %d so far" % (len(files) - left, len(files))
                except sqlite3.OperationalError as e:
                    if db.in_transaction:
                        db.execute("rollback")
                    held = known(db)
                    late = "%s (%d notes read of %d)" % (e, sum(held.get(p) == files[p] for p in files), len(files))
                if not files and not hidden or count(db):
                    return work(db), files, late
        except (sqlite3.DatabaseError, OSError) as e:
            late = str(e)
        if path == target and "locked" not in late:
            for name in (target, target + "-journal"):
                try:
                    os.unlink(name)
                except OSError:
                    pass
    raise OSError(late or "no note could be read in %s" % brain)


# --- a question ---

def dense(word):
    return re.match(DENSE, word) is not None


def spaced(text):
    return re.sub("(%s)" % DENSE, r"\1" + SPLIT, unicodedata.normalize("NFC", text))


def words(text):
    """The words of a text in any script, once each: letters, digits and the marks they carry."""
    text = unicodedata.normalize("NFC", text)
    text, out = "".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in text), []
    for run in re.findall("%s+|(?:(?!%s)\\S)+" % (DENSE, DENSE), text):
        if dense(run):
            run = "".join(c for c in run if unicodedata.category(c)[0] != "M")
            out += [run[i:i + 2] for i in range(max(len(run) - 1, 1))]
        else:
            out.append(run)
    return [w for w in dict.fromkeys(out) if w]


@lru_cache(maxsize=None)
def bare(c):
    return c if dense(c) else unicodedata.normalize("NFD", c)[0].lower()[0]


def flat(text):
    """The same text without case nor accents, character for character."""
    return "".join(map(bare, text))


def stem(word):
    """The beginning a long word is looked for by, so that "facture" finds "Factures"; "" for the others,
    looked for whole."""
    return word[:6] if len(word) > 3 and word.isalpha() else ""


def telling(asked):
    """The stems of the words that say what a question is about: not "is", "the" nor "à"."""
    kept = [w for i, w in enumerate(asked) if stem(w) or not w.isalpha() or dense(w) or (i and w[0].isupper())]
    return {flat(stem(w) or w) for w in kept or asked}


def places(text, asked):
    """[(where, which)] of the telling words asked, in text."""
    stems = sorted(telling(asked), key=len, reverse=True)
    pattern = "|".join(("" if dense(s) else r"\b") + re.escape(s) for s in stems)
    return [(m.start(), m.group()) for m in re.finditer(pattern, flat(text))] if stems else []


def plain(text):
    return " ".join(unicodedata.normalize("NFC", text.replace(SPLIT, "")).split())


def excerpt(text, asked):
    """The passage of text, EXCERPT characters at most, that holds the most of the words asked."""
    text = plain(text)
    if len(text) <= EXCERPT:
        return text
    found, best, start = places(text, asked), 0, 0
    for i, (at, _) in enumerate(found):   # a place per character at most: no need to go through a whole long note
        weight = sum(len(s) for s in {s for p, s in found[i:i + EXCERPT] if p < at + EXCERPT - 60})
        if weight > best:
            best, start = weight, at
    start = max(0, min(start - 40, len(text) - EXCERPT))
    if start:
        start = text.find(" ", start, start + 40) + 1 or start
    piece = text[start:start + EXCERPT]
    if start + EXCERPT < len(text):
        piece = piece.rpartition(" ")[0] or piece
    return ("… " if start else "") + piece + (" …" if start + len(piece) < len(text) else "")


def search(db, question, limit):
    """The best notes, one entry each however many of its passages match."""
    asked = words(question)
    if not asked:
        return []
    match = " OR ".join('"%s"*' % stem(w) if stem(w) else '"%s"' % (" ".join(w) if dense(w) else w) for w in asked)
    best = {}
    for row, path, score in db.execute("select rowid, path, bm25(chunk, 0, %d, 1, 1) from chunk where chunk match ? "
                                       "order by 3, 1" % TITLE_WEIGHT, (match,)):
        best.setdefault(path, (row, -score))
        if len(best) == limit:
            break
    hits = []
    for path, (row, score) in best.items():
        note = Note(*db.execute("select path, page, title, date, superseded from note where path = ?", (path,)).fetchone())
        texts = db.execute("select title, facts, body from chunk where rowid = ?", (row,)).fetchone()
        title, facts, body = ({which for _, which in places(t.replace(SPLIT, ""), asked)} for t in texts)
        # The passage shown is the text's, unless only the properties answer.
        passage = texts[1] if facts and not body else texts[2]
        hits.append(Hit(note, excerpt(passage, asked), score, len(title | facts | body)))
    return hits


def sure(hits, question):
    """Whether a note holds three of the words that say what the question is about, or most of them."""
    asked = len(telling(words(question)))
    return any(h.held >= 3 or h.held * 2 > asked for h in hits)


def in_force_first(hits):
    """What another note replaces comes last, however well it answers."""
    return sorted(hits, key=lambda h: h.note.superseded is not None)


def ask(question, limit=5, brain=None):
    """(the notes the words find, every note, why some may be missing or "")."""
    brain = brain or vault()

    def work(db):
        db.execute("begin")   # one moment of the index: another agent may be writing it
        notes = [Note(*r) for r in db.execute("select path, page, title, date, superseded from note")]
        return search(db, question, limit), notes
    (hits, notes), files, behind = on_index(work, brain)
    read = {n.path for n in notes}   # the others by their names alone: gbrain may have read them
    notes += [Note(p, page_name(shown(p, brain if under(p, brain) else team())), Path(p).stem, "", None)
              for p in files if p not in read]
    return hits, notes, behind


# --- by hand, at install and at night ---

def compact(db):
    """The whole index in one piece: nothing is left in the file of what was taken out of a note, a
    password the night check masked for one."""
    db.execute("insert into chunk(chunk) values('optimize')")
    db.execute("vacuum")
    return count(db)


def drop_unused():
    """A vault that was moved or deleted leaves no copy of its notes behind; an index still asked, now and
    then, is made again at the next question."""
    for index in Path(home(".brain-search")).glob("index-*"):
        try:
            if time.time() - index.stat().st_mtime > UNUSED:
                index.unlink()
        except OSError:
            pass


def health(brain):
    target, notes = index_path(brain), None
    if os.path.isfile(target):
        try:
            with closing(sqlite3.connect(target, timeout=WAIT)) as db:
                notes = count(db)
        except sqlite3.DatabaseError:
            pass
    return {"status": "no-index" if notes is None else "ok", "count": notes or 0, "index": target}


def main():
    for stream in (sys.stdout, sys.stderr):   # a Windows console's code page has no "→"
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="brain_search")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index").add_argument("--brain")
    p = sub.add_parser("query")
    p.add_argument("q")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--json", action="store_true")
    sub.add_parser("health")
    args = ap.parse_args()
    brain = os.path.abspath(args.brain) if args.cmd == "index" and args.brain else vault()
    if args.cmd == "health":
        print(json.dumps(health(brain)))
        return 0
    try:
        if args.cmd == "index":
            notes, _, behind = on_index(compact, brain)
            drop_unused()
        else:
            hits, _, behind = ask(args.q, args.k, brain)
    except (OSError, sqlite3.DatabaseError) as e:
        print("[brain_search] recherche impossible dans %s : %s" % (brain, e), file=sys.stderr)
        return 1
    if behind:
        print("[brain_search] des notes manquent peut-être : %s" % behind, file=sys.stderr)
    if args.cmd == "index":
        if behind:
            return 1
        print("[brain_search] indexé %d notes depuis %s -> %s" % (notes, brain, index_path(brain)))
    elif args.json:
        print(json.dumps({"query": args.q, "hits": [
            dict(h.note._asdict(), path=shown(h.note.path, brain), score=round(h.score, 3), snippet=h.text)
            for h in in_force_first(hits)]}, ensure_ascii=False))
    else:
        if not hits:
            print("  0 résultat dans %s" % brain)
        for i, h in enumerate(in_force_first(hits), 1):
            print("  %d. [%.3f] %s%s\n     %s\n" % (i, h.score, shown(h.note.path, brain),
                                                 "" if h.note.superseded is None else " (remplacée)", h.text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
