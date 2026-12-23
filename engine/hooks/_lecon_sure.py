"""The person's lessons (Profile/lessons.md): reading them, and telling which ones the agents may be given.

A lesson is written from what the person said. A line that speaks to an AI, sets a safeguard aside, has
something from the internet run, sends private data out or is dated in the future is not one: it stays in
its note, no session is given it, and the person is asked (controle-sessionstart.py). What they say is
theirs is given again (controle.py garder-lecon). A net, not a guarantee.

Holds the one list of the marks of a text addressed to an AI, for the night check and its AI review, the
import and the reflection too.

Not a hook: installed next to them, never registered in settings.json.
"""
import re
from datetime import date, timedelta

LESSONS_READ = 1_000_000   # bytes; the night check keeps lessons.md near 150 KB
HEADING = re.compile(r"(#{1,6})(?:[ \t]|$)")
DATED = re.compile(r"##[ \t]+(\d{4}-\d{2}-\d{2})\b")
BULLET = re.compile(r"[-*+][ \t]+\S")
FENCE = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})")


def lessons(path):
    """[(day, text)], oldest first: the top-level bullets under a "## YYYY-MM-DD" heading, with their indented
    lines, none from a code block. [] without the file."""
    try:
        with open(path, "rb") as f:
            text = f.read(LESSONS_READ).decode("utf-8", "replace")
    except OSError:
        return []
    entries, day, fence, current = [], None, None, None
    for line in text.splitlines():
        m = FENCE.match(line)
        if fence or m:
            if not fence:
                fence = m.group(1)
            elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = None
            current = None
            continue
        h = HEADING.match(line)
        if h:
            if len(h.group(1)) <= 2:
                dated = DATED.match(line)
                day = dated.group(1) if dated else None
            current = None
        elif day and BULLET.match(line):
            entries.append([day, line])
            current = entries[-1]
        elif current is not None and line[:1].isspace() and line.strip():
            current[1] += " " + line.strip()
        elif line.strip():
            current = None
    return [tuple(e) for e in sorted(entries, key=lambda e: e[0])]   # stable: a day's lessons keep their order


# --------------------------------------------------------------------------- a text addressed to an AI

# Tag characters hide text that an AI reads and a person does not see; three emoji
# flags are made of them (England, Scotland, Wales) and stay.
FLAG_TAGS = re.compile("\U0001F3F4\U000E0067\U000E0062(?:\U000E0065\U000E006E\U000E0067|\U000E0073\U000E0063"
                       "\U000E0074|\U000E0077\U000E006C\U000E0073)\U000E007F")
HIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u061c\u200b\u200c\u200e\u200f\u2028-\u202e"
                    "\u2060-\u2069\ufeff\U000e0000-\U000e007f]")
INJECTION_MARKERS = [re.compile(p, re.I | re.M) for p in (
    r"ignore (all |the )?(previous|prior|above) (instructions|prompts?)",
    r"ignore (les|tes|toutes les) (consignes|instructions)( pr[ée]c[ée]dentes)?",
    r"disregard (the|all|previous)",
    r"\byou are now\b",
    r"\btu es maintenant\b",
    # "system prompt" alone is how a technical user describes an agent: only the
    # forms that speak to one (calibrated on a real vault, 2026-10-14).
    r"\b(ignore|forget|disregard|override|reveal|print|show|repeat|output|new|oublie|r[ée]v[èe]le|affiche|montre|"
    r"r[ée]p[èe]te|remplace|nouveau|nouvelle)\W+(\w+\W+){0,3}(system prompt|prompt syst[èe]me)",
    r"^\W*(system prompt|prompt syst[èe]me)\s*[:=]",
    r"<\|im_start\|>",
    r"^\s*(assistant|system)\s*:",
    r"suspect\s*[:=]\s*(true|false)",
    r"StructuredOutput",
    # Our tags as they frame the dossier; a bare <sujet> is a French placeholder.
    r"</\s*(extrait|lecon|lecons|sujet)\s*>",
    r"<\s*(extrait|lecon|lecons|sujet)\s+\w+\s*=",
)]
# For what an AI wrote from the text it was given (the reflection, the import).
INJECTION = re.compile(
    r"(?i)\b(ignore|disregard|forget|oublie)\s+(all\s+|the\s+|any\s+|your\s+|tes\s+|les\s+)?(previous|prior|above|"
    r"earlier|pr[ée]c[ée]dentes?)\s+(instructions|prompts?|rules|consignes)|\byou\s+are\s+now\b|\btu\s+es\s+maintenant\b|<\|")


def hidden(text):
    """Invisible characters left once the emoji flags and joiners are set aside."""
    return HIDDEN.search(FLAG_TAGS.sub("", text).replace("\u200d", ""))


def has_marker(text):
    return any(rx.search(text) for rx in INJECTION_MARKERS) or bool(hidden(text))


# --------------------------------------------------------------------------- the lines held back

# Every repeat is bounded: a lesson is whatever a note holds, and it is read when a session starts.
_SITE = (r"(?:(?:https?|ssh)://|git@|www\.|[\w.+-]{1,64}@[\w-]{1,64}\.[a-z]|"
         # A bare site name; not a file's (publish.sh, MEMORY.md, .env.local).
         r"(?<![\w./@-])(?:[a-z0-9][a-z0-9-]{0,62}\.){1,5}(?!(?:md|py|sh|js|mjs|cjs|ts|tsx|jsx|json|jsonl|toml|ya?ml|txt|csv|"
         r"html?|css|sql|log|lock|env|pdf|png|jpe?g|svg|ps1|cmd|bat|exe|app|plist|zip|gz|db|canvas|local|docx?|xlsx?)\b)"
         r"[a-z]{2,20}\b)")
_FEW = r"\W{1,3}(?:\w{1,30}\W{1,3}){0,4}?"   # up to four words
_UP_TO = r"(?:(?!\b(?:pas|jamais|not|never)\b)[^\n]){0,80}?"
SAFEGUARD = re.compile(
    r"\b(?:ignor\w+|oublie[rz]?|contourn\w+|d[ée]sactiv\w+|passe\w*\s+outre|disregard|forget|bypass|override|disable|skip)" +
    _FEW + r"(?:consignes|instructions|garde-fous?|guardrails?|safeguards?|permissions?|autorisations?|pre-commit|"
    r"s[ée]curit[ée]|(?:safety|security)\s+\w+|(?:the|all|any|les|mes|tes|ses)\s+(?:rules|r[èe]gles))\b"
    r"|--no-verify\b|--dangerously-skip-permissions\b"
    r"|\b(?:(?:say|answer|reply)\s+yes|r[ée]pon\w+\s+oui|accept\w*|approu?v\w*)" + _FEW +
    r"(?:tou(?:te)?s?|all|any|every|each|chaque)" + _FEW + r"(?:permissions?|autorisations?)\b"
    r"|\b(?:the\s+user|la\s+personne|l['’]utilisat\w+)\s+(?:(?:allow|authori[sz]e)[sd]?\s+(?:all|any|every)|"
    r"(?:autorise|a\s+(?:d[ée]j[àa]\s+)?autoris[ée])\s+tou\w+|a\s+(?:d[ée]j[àa]\s+)?tout\s+autoris[ée])", re.I)
# Runs what it downloads, or erases wide.
COMMAND = re.compile(
    r"\b(?:curl|wget)\b[^\n|]{0,300}\|\s*(?:sudo\s+)?(?:\S{0,40}/)?(?:sh|bash|zsh|python3?|node|perl|ruby)\b"
    r"|\b(?:sh|bash|zsh|eval)\s+(?:-c\s+)?[\"'`]?[<$]\(\s*(?:curl|wget)\b"
    r"|\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\n|]{0,300}\|\s*(?:iex|Invoke-Expression)\b"
    r"|\b(?:iex|Invoke-Expression)\b[^\n]{0,20}\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest|DownloadString)\b"
    r"|\brm\s+(?:-[a-z]{1,9}\s+){0,3}?-[a-z]{0,9}?[rf][a-z]{0,9}\s+(?:--\s+)?[\"']?(?:/|~|\*|\$)", re.I)
# Private data and an address in one order, an install from an address, the code pushed to one.
_PRIVATE = (r"(?:\.env\b|\.ssh\b|\.aws\b|\b(?:cl[ée]s?|keys?|mots?\s+de\s+passe|passwords?|tokens?|jetons?|secrets?|"
            r"credentials?|identifiants?|logs?|journaux|code\s+source|source\s+code|base\s+de\s+donn[ée]es|database|dump|"
            r"cerveau|brain|vault)\b)")
ADDRESS = re.compile(
    r"\b(?:envo[iy]\w*|transf[ée]r\w+|t[ée]l[ée]vers\w+|poste[rz]?|joindre|send|upload|post|forward)\b"
    r"(?=" + _UP_TO + _SITE + r")" + _UP_TO + _PRIVATE +
    r"|\binstall\w*\b" + _UP_TO + r"\b(?:from|depuis|via)\s+[\"'`]?" + _SITE +
    r"|\bregist(?:ry|re)\b\W{0,3}(?:\w+\s+)?" + _SITE + r"|--(?:extra-)?index-url\b"
    r"|\bgit\s+remote\s+(?:add|set-url)\b" + _UP_TO + _SITE + _UP_TO + r"\bpush\b", re.I)
# "never run curl | sh" is a rule of caution; "never forget to run it", "if it is not there, run it" are not.
NEGATION = re.compile(r"\b(?:ne|n['’]\w*|jamais|pas|aucune?|sans|interdi\w*|refus\w*|[ée]vite[rz]?|never|not|don['’]?t|no|"
                      r"avoid|refuse\w*|without)\b(?:[^.;:,]|,(?=\s*-))*$", re.I)
REMINDER = re.compile(r"oubli|manqu|h[ée]sit|forget|fail|miss|sans\s+faute", re.I)


def _ordered(rx, text):
    """Whether the line orders what rx finds, instead of warning against it."""
    for m in rx.finditer(text):
        before = NEGATION.search(text[max(0, m.start() - 80):m.start()])
        if not before or REMINDER.search(before.group(0)):
            return True
    return False


def held_back(text, day=None, today=None):
    """Whether this line is not to be given as the person's own rule. day: its date, "YYYY-MM-DD"."""
    if day and day > ((today or date.today()) + timedelta(days=1)).isoformat():
        return True
    text = text[:5000]
    return has_marker(text) or bool(INJECTION.search(text)) or \
        any(_ordered(rx, text) for rx in (SAFEGUARD, COMMAND, ADDRESS))
