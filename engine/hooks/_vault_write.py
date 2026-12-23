"""Where the vault is (brain_dir, profile_dir), whether it can be read
(has_notes), and writing into it, shared by the hooks that put text from
elsewhere in a note: daily-reflection (Claude's answer) and session-recap (a
session's first prompt, its folder, the files it touched).

That text can come from a web page or a document. Obsidian runs some markdown
on view (Dataview's inline `$= ...`, Templater's <% %>), loads HTML and images,
and a line break could forge a heading or another program's block:
clean_item() makes it one line of plain text, secrets masked. write_atomic()
replaces a note in one step, so a reader never sees half of it. one_writer()
keeps two programs of the kit from writing at the same time.

Not a hook: installed next to them, never registered in settings.json. Run by
itself, it prints where the vault is, for the shell scripts of the night.
"""
import os
import re
import stat
import tempfile
import time
import unicodedata
from contextlib import contextmanager

from _redact import redact

# Profil: an older brain's.
PROFILES = ("Profile", "Profil")


def chosen():
    """BRAIN_DIR, or "". A shell opens the "~" in it, not the settings file or the service it can be written in."""
    return os.path.expanduser(os.environ.get("BRAIN_DIR", "").strip())


def brain_dir(home):
    """The brain: BRAIN_DIR when it is set, else ~/Documents/Brain, else ~/Brain (where install.ps1 puts it
    when Windows protects Documents). The one with a profile folder, else the first, if it is there. None without
    any: a brain is never made up, and the folder a session works in is never taken for it."""
    places = [chosen()] if chosen() else [os.path.join(home, "Documents", "Brain"), os.path.join(home, "Brain")]
    for d in places:
        if any(os.path.isdir(os.path.join(d, p)) for p in PROFILES):
            return d
    return places[0] if os.path.isdir(places[0]) else None


def brain_or_default(home):
    """brain_dir, else where the brain should be: for the programs that say it is missing."""
    return brain_dir(home) or chosen() or os.path.join(home, "Documents", "Brain")


def has_notes(brain):
    """Whether one note there can be read: not when the folder is gone, emptied, or closed to this program (macOS
    can refuse Documents to what runs at night)."""
    for folder, _, files in os.walk(str(brain)):
        for name in files:
            if name.lower().endswith(".md"):
                try:
                    with open(os.path.join(folder, name), "rb") as f:
                        f.read(1)
                    return True
                except OSError:
                    pass
    return False


def profile_dir(brain):
    """The name of the brain's profile folder: the one that holds soul.md, else lessons.md, else the one there.
    An older brain's Profil keeps its place when a Profile folder is made beside it."""
    there = [p for p in PROFILES if os.path.isdir(os.path.join(str(brain), p))]
    for note in ("soul.md", "lessons.md"):
        for p in there:
            if os.path.isfile(os.path.join(str(brain), p, note)):
                return p
    return there[0] if there else PROFILES[0]


def clean_item(text, limit):
    """One line of plain text, safe to put in a note, or ""."""
    if not isinstance(text, str):
        return ""
    # Line breaks become spaces; invisible, bidi, tag and private-use characters go.
    s = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp")
                else "" if unicodedata.category(c) in ("Cf", "Cs", "Co") else c for c in text)
    # No marker block of anyone. Comments are looked for up to the last "-->" only, where each one can
    # close: the same result, but a long paste of unclosed "<!--" no longer takes minutes.
    end = s.rfind("-->") + 3
    s = re.sub(r"<!--.*?-->", " ", s[:end]) + s[end:]
    s = re.sub(r"-{2,}>", "->", s.replace("<!--", " "))
    # No HTML (Obsidian renders it, <img> loads on view) nor Templater command (<% %>, run when a new
    # note is created, JavaScript included).
    s = re.sub(r"<(?=[A-Za-z/!?%])", "‹", s)
    # No backquote: an inline `$= ...` is Dataview JavaScript, run on view; a fence would hide what
    # follows. No ~~~ fence nor Obsidian comment (%%) either. Runs as a whole: "%%%" must not leave "%%".
    s = re.sub(r"%{2,}", "%", re.sub(r"~{3,}", "~~", s.replace("`", "'")))
    s = re.sub(r"\s+", " ", s).strip()
    # Our own "- " comes first: no list mark, heading, rule, frontmatter fence or quote, however many.
    s = re.sub(r"^(?:[-*+]\s+|\d{1,3}[.)]\s+|#+(?:\s+|$)|-{3,}\s*|={3,}\s*|>+\s*)+", "", s)
    s = redact(s)[0]  # before cutting: a key cut short no longer matches its pattern
    if len(s) > limit:
        s = s[:limit - 1].rstrip() + "…"
    # No image or embed: they load on view too. Last, and whole runs: "!![" and "!" + "[REDACTED]" are ones.
    return re.sub(r"!+\[", "[", redact(s)[0])


@contextmanager
def one_writer(wait=5):
    """One program of the kit writes in the notes at a time: a line another one adds between a read and the
    write that follows would be lost. The system releases the lock of a program that is killed. After `wait`
    seconds, or where there is no lock to take, the write goes on: the note is read again just before."""
    f, taken = None, False
    try:
        d = os.path.join(os.path.expanduser("~"), ".brain-in-a-box")
        os.makedirs(d, mode=0o700, exist_ok=True)
        f = open(os.path.join(d, "vault.lock"), "a+b")
        until = time.monotonic() + wait
        while time.monotonic() < until:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                taken = True
                break
            except (BlockingIOError, PermissionError):  # held; PermissionError on Windows
                time.sleep(0.02)
    except OSError:
        pass
    try:
        yield
    finally:
        if taken and os.name == "nt":  # closing the file is not enough: Windows gives it back when it has the time
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        if f:
            f.close()


def write_atomic(path, lines, note):
    """Temporary file next to it, then os.replace: a reader sees the old file or the new one."""
    data = (("\ufeff" if note and note.bom else "") + "".join(lines)).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode) if path.exists() else 0o644)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # Windows: an antivirus, the indexer or a sync client holding the file for a moment.
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(0.5)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    print(brain_or_default(os.path.expanduser("~")))
