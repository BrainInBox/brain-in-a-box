"""The last look before the vault goes into git: a file with a key written in it
stays out of the backup.

The night check masks the keys it finds in the notes. This reads every text
file about to be committed, whatever became of the night check (paused, crashed,
over its cap): one that holds a key, or a table with a column of passwords (what
a browser exports), is taken out of the commit. It stays on the disk as it is,
the rest of the vault is saved. Word, Excel and PDF files are not read.

    python3 -I _sans_secret.py <vault> <message> [git]
        saves every change of the vault in git, prints the files left out
        exit 0 saved, or nothing to save; 1 not saved

Every commit of the vault by the kit goes through here: the nightly's
(vault_backup.py), controle.py's, the installers' and the onboarding's.

Not a hook: installed next to them, never registered in settings.json.
"""
import csv
import hashlib
import hmac
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _redact import _is_example, find_secrets  # noqa: E402

# Not signed: at night nobody is there to unlock the person's key.
IDENT = ["-c", "user.email=brain@local", "-c", "user.name=brain", "-c", "commit.gpgsign=false"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
READ_MAX = 20_000_000  # bytes; of a bigger file, its beginning
LONG = 1800            # seconds: the first "git add" of a vault reads every file
# The last word in the name of a column of passwords. Not "1Password", nor Firefox's "timePasswordChanged".
PASSWORDS = re.compile(r"(?:^|[\W_])(?:passwords?|passwd|pwd|mots?[\s_-]?de[\s_-]?passe|mdp|contrase.{1,2}as?|passwort|"
                       r"kennwort|senhas?)[\W\d_]*$", re.I)
csv.field_size_limit(READ_MAX)


def run(cmd, timeout, data=None, cwd=None, env=None):
    """(exit code, output, errors) of a command: 124 when it took too long, 127 when it could not start. Through
    files, and stopped with all it started: git leaves the network to a program of its own, which outlives it and
    would hold its pipes."""
    try:
        with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            given.write(data or b"")
            given.seek(0)
            p = subprocess.Popen(cmd, stdin=given, stdout=out, stderr=err, cwd=cwd, env=env, start_new_session=True,
                                 creationflags=NO_WINDOW)
            try:
                p.wait(timeout)
            finally:
                if p.returncode is None:
                    from _headless_claude import _kill_tree  # here: every session's start reads this file
                    _kill_tree(p)
                    p.wait(10)
            out.seek(0)
            err.seek(0)
            return p.returncode, out.read(), err.read()
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"
    except OSError as e:
        return 127, b"", str(e).encode()


class Git:
    """git in one folder, never asking for anything."""

    def __init__(self, binary, cwd):
        self.binary, self.cwd = binary, str(cwd)
        self.missed = False   # whether the last stage() met files git cannot read

    def run(self, *args, data=None, timeout=60):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LITERAL_PATHSPECS="1",
                   GIT_EDITOR="true")
        return run([self.binary, "-C", self.cwd] + list(args), timeout, data, env=env)

    def ok(self, *args, **kw):
        return self.run(*args, **kw)[0] == 0

    def text(self, *args, **kw):
        rc, out, _ = self.run(*args, **kw)
        return out.decode("utf-8", "replace") if rc == 0 else None

    def commit(self, message, paths=None):
        args = IDENT + ["commit", "-q", "-F", "-"]
        if paths:
            args += ["--"] + list(paths)
        return self.ok(*args, data=message.encode("utf-8"))


def unfinished(git):
    """The "fusion" or the "rebase" git waits for someone to finish, else None. Nothing is saved meanwhile: a note
    that holds two versions and git's marks between them would pass for a finished one."""
    folder = (git.text("rev-parse", "--absolute-git-dir") or "").strip()
    for cause, marks in (("fusion", ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")),
                         ("rebase", ("rebase-merge", "rebase-apply"))):
        if folder and any(os.path.exists(os.path.join(folder, mark)) for mark in marks):
            return cause
    return None


def state_dir():
    """The night check's folder, where this machine keeps what the vault must not hold."""
    return os.environ.get("BRAIN_CONTROLE_DIR") or os.path.join(os.path.expanduser("~"), ".brain-in-a-box", "controle")


def fingerprint(key, *parts):
    return hmac.new(key, "\0".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


def said_fine(state, kind):
    """Tells what the person said is fine, by its fingerprint (controle.py's blanche.json): a "valeur" that is no
    secret, a "lecon" that is theirs."""
    try:
        with open(os.path.join(str(state), "cle"), "rb") as f:
            key = f.read()
        with open(os.path.join(str(state), "blanche.json"), encoding="utf-8") as f:
            white = json.load(f)
    except (OSError, ValueError):
        return lambda value: False
    return lambda value: fingerprint(key, kind, value) in white


def text_of(data):
    """The text of a file's bytes, "" for a binary one."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # what "> file" writes in Windows PowerShell
        return data.decode("utf-16", "replace")
    return "" if b"\0" in data[:8000] else data.decode("utf-8", "replace")


def changed(git, command, *what):
    """[(before, mode, id, path)] of the files added or modified: in a "diff", or in each commit of a "log". before
    is "mode id", as update-index takes it back. Raises when git fails."""
    rc, out, _ = git.run(command, "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AMT", "-z", *what, timeout=LONG)
    if rc:
        raise OSError("git %s: exit %d" % (command, rc))
    items = out.split(b"\0")
    entries = []
    for info, path in zip(items[::2], items[1::2]):
        mode_before, mode, id_before, id_ = info[1:].split()[:4]
        entries.append((mode_before + b" " + id_before, mode, id_, path))
    return entries


def texts(git, ids):
    """The text of each of these files of git's, in the same order."""
    with subprocess.Popen([git.binary, "-C", git.cwd, "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW) as p:
        for id_ in ids:
            p.stdin.write(id_ + b"\n")
            p.stdin.flush()
            size = int(p.stdout.readline().split()[2])
            data = p.stdout.read(min(size, READ_MAX))
            left = size + 1 - len(data)  # the rest, and the line break git adds
            while left:
                piece = p.stdout.read(min(left, 1 << 20))
                if not piece:
                    raise EOFError("git cat-file stopped")
                left -= len(piece)
            yield text_of(data)


def under(names, rows):
    """What fills the columns of passwords of a table, its masked cells aside, and the "no" or "n/a"."""
    at = [i for i, name in enumerate(names) if PASSWORDS.search(name)]
    cells = [row[i].strip(" \t\r\n`") for row in (rows if at else ()) for i in at if i < len(row)]
    return [cell for cell in cells if len(cell) > 3 and not _is_example(cell)]


def passwords(path, text):
    """The passwords of the tables of a file: a browser's export (.csv, .tsv), or a note with a table."""
    found = []
    if path.lower().endswith((".csv", ".tsv")):
        for sep in ",;\t|":
            rows = csv.reader(text.replace("\0", "").splitlines(True), delimiter=sep)
            # A title, or Excel's "sep=;", may come before the names.
            names = next((row for row in itertools.islice(rows, 5) if len(row) - row.count("") > 1), ())
            found += under(names, rows)
    elif "|" in text:
        for table, lines in itertools.groupby(text.splitlines(), lambda line: "|" in line):
            rows = [re.split(r"(?<!\\)\|", re.sub(r"^[ \t>]*\|?", "", line)) for line in (lines if table else ())]
            for i, row in enumerate(rows):
                if i and set("".join(row)) - set(" \t:") == {"-"}:  # the |---|---| under the names
                    found += under(rows[i - 1], rows[i + 1:])
                    break
    return found


def secret_values(path, text):
    """What keeps a file out of git: the keys written in it, and the passwords of its tables."""
    return [text[start:end] for start, end, _ in find_secrets(text)] + passwords(path, text)


def with_a_key(git, entries, state):
    """The entries whose file holds a key. A link, or a repository inside the vault, has no text to read."""
    fine, files = said_fine(state, "valeur"), [e for e in entries if e[1].startswith(b"100")]
    return [entry for text, entry in zip(texts(git, [e[2] for e in files]), files)
            if not all(map(fine, secret_values(os.fsdecode(entry[3]), text)))]


def stage(git, state, *paths):
    """Stages every change (of these files, else of the whole vault) but the files that hold a key, left in the
    index as they were. Returns those files, or None when it could not look: nothing is staged then."""
    rc, _, err = git.run("-c", "core.safecrlf=false", "add", "--ignore-errors",
                         *(("--",) + paths if paths else ("-A",)), timeout=LONG)
    git.missed, said = rc == 1, err.decode("utf-8", "replace").strip()[-300:]
    try:
        if git.missed:
            print("[git] some files are not saved, git cannot read them: %s" % said)
        elif rc:
            raise OSError(said)
        found = with_a_key(git, changed(git, "diff", "--cached", "--", *paths), state)
        if found and not git.ok("update-index", "-z", "--index-info",
                                data=b"".join(b"%s\t%s\0" % (before, path) for before, _, _, path in found)):
            raise OSError("git update-index failed")
    except Exception as e:  # saved without a look, a key would leave with the next push: better a day late
        git.run("reset", "-q", "--", *(paths or (".",)))
        print("[secrets] nothing saved, the last look for keys failed: %s %s" % (type(e).__name__, e))
        return None
    return [os.fsdecode(path) for _, _, _, path in found]


def ignored(git, names, *how):
    """Those of these files that .gitignore keeps out of git, as bytes. check-ignore refuses GIT_LITERAL_PATHSPECS."""
    out = git.run("--no-literal-pathspecs", "check-ignore", "-z", "--stdin", *how, data=b"\0".join(names))[1]
    return set(out.split(b"\0")[:-1])


def to_tell(git, left_out):
    """Of the files left out, those to tell the person about: the ones their .gitignore names stay out for good.
    Git goes on reading those of them it already has."""
    for_good = ignored(git, map(os.fsencode, left_out), "--no-index")
    return [f for f in left_out if os.fsencode(f) not in for_good]


def save(git, message, state=None):
    """Commits every change of the vault but the files that hold a key. Returns those files, or None when the
    vault is not saved."""
    if unfinished(git):
        print("[git] a merge or a rebase waits to be finished: nothing saved")
        return None
    left_out = stage(git, state or state_dir())
    if left_out is None or git.ok("diff", "--cached", "--quiet") and git.ok("rev-parse", "-q", "--verify", "HEAD"):
        return left_out
    # The first commit may be empty: gbrain needs one to read the vault.
    rc, _, err = git.run(*IDENT, "commit", "-q", "--allow-empty", "-m", message, timeout=LONG)
    if rc:
        print("[git] commit refused: %s" % err.decode("utf-8", "replace").strip()[-300:])
        return None
    return left_out


def main(argv):
    left_out = save(Git(argv[2] if len(argv) > 2 else "git", argv[0]), argv[1])
    for f in left_out or ():
        print("[secrets] left out of the backup, a key or a password is written in it: %s" % f)
    return 1 if left_out is None else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
