"""Which AI agents the kit works with: Claude Code, Codex or both, and which one is
preferred for the tasks without tools (the reflection, the night check's review).

~/.brain-in-a-box/agents.json holds the choice and is its only source:

    {"version": 1, "agents": ["claude", "codex"], "prefere": "claude",
     "codex_home": "/Users/x/.codex", "pose_par": "install.sh", "date": "2026-10-15"}

Absent: Claude alone, exactly as before the file existed. Only the installers write it,
through `_agents.py choisir`, and only when someone chose: an install run without a
choice leaves no file behind. Everything else reads it with lire(), the app (Bibo) through
`_agents.py lire`. A file it cannot trust gives no agent at all, and says why: whoever chose
Codex alone excluded Claude, so nothing falls back to it; the tasks without tools wait for
the install to be run again.

Codex is closed on a system until its whole path is green there (docs/proposals/codex.md,
§1.1): every merged phase reaches users at once through master.zip, so asking for it is
refused there, and a file that lists it there is not trusted.

The hooks Codex runs (hooks.json, --agent codex) ask codex_hook() whether to act; Claude Code's
never load this module. install.sh notes when it wired them (pose_hooks()), and the night check
says when Codex has kept sessions since without running any of them (hooks_muets()). For the other
agents and Claude Code, it says when one is used without being given the brain any more (muets()).

Not a hook: installed next to them, never registered in settings.json.
"""
import argparse
import calendar
import glob
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
    msvcrt = None
except ImportError:  # Windows
    import msvcrt
    fcntl = None

AGENTS = ("claude", "codex")
# The other agents the kit gives the brain to (engine/harness/wire.py), apart from AGENTS: they have no
# part in agents.json, whose two names decide who writes the reflection. Codex is in both: it is given the
# brain chosen or not. (name, command, what each leaves in the home folder: one is enough). Gemini CLI and
# Antigravity share ~/.gemini.
HARNAIS = (
    ("hermes", "hermes", (".hermes",)),
    ("opencode", "opencode", (".config/opencode",)),
    ("gemini", "gemini", (".gemini/settings.json",)),
    ("antigravity", "agy", (".gemini/config", ".gemini/antigravity", ".gemini/antigravity-cli", ".gemini/antigravity-ide")),
    ("codex", "codex", (".codex",)),
    ("orca", "orca", (".orca",)),
)
# Seen here, but the kit cannot give them the brain yet: the installers say so.
PAS_ENCORE = (
    ("copilot", "copilot", (".copilot",)),
    ("cursor", "cursor-agent", (".cursor",)),
)
LABEL = {"claude": "Claude Code", "codex": "Codex", "hermes": "Hermes", "opencode": "OpenCode", "gemini": "Gemini CLI",
         "antigravity": "Antigravity", "orca": "Orca", "copilot": "GitHub Copilot", "cursor": "Cursor"}
# Where the kit's hook is in each agent: the files, each with the hook's name in it ("": the file is enough).
# The person turns it off in the last one.
TEMOINS = {
    "claude": ((".claude/settings.json", "controle-sessionstart.py"),),
    "hermes": ((".hermes/plugins/brain-in-a-box/__init__.py", ""), (".hermes/config.yaml", "brain-in-a-box")),
    "opencode": ((".config/opencode/plugins/brain-in-a-box.js", "agent-bridge.py"),),
    "gemini": ((".gemini/settings.json", "agent-bridge.py"),),
    "antigravity": ((".gemini/config/hooks.json", "agent-bridge.py"),),
    "codex": ((".codex/hooks.json", "agent-bridge.py"), (".codex/config.toml", "")),
}
# The variable that moves that folder, for the agents that have one.
AILLEURS = {"hermes": ("HERMES_HOME", ".hermes/"), "opencode": ("XDG_CONFIG_HOME", ".config/"),
            "codex": ("CODEX_HOME", ".codex/")}
# Turned off there: this hook alone (Hermes' YAML, Gemini CLI's JSON, Antigravity's group; Codex's:
# _eteint_codex()), or every hook (Gemini CLI, Claude Code, Codex).
ETEINT = re.compile(r'\bdisabled"?\s*:[^:}\]]*\bbrain-in-a-box\b'
                    r'|"brain-in-a-box"\s*:\s*\{(?:[^{}]|\{[^{}]*\})*"enabled"\s*:\s*false\b'
                    r'|"hooksConfig"\s*:\s*\{[^{}]*"enabled"\s*:\s*false\b'
                    r'|"disableAllHooks"\s*:\s*true\b'
                    r'|(?m:^\s*\[features\][^[]*^\s*hooks\s*=\s*false\b)')
# What the person is told of one of these agents ({x}: its LABEL), in the night's report and in the morning.
DIT = {
    "agent_muet": "{x} ne reçoit plus ton cerveau, alors que tu t'en sers : relance l'installation, puis {x}. "
                  "Si ça continue, mets-le à jour.",
    "agent_branche": "{x} a été branché à ton cerveau pendant la nuit : il reçoit maintenant tes règles, tes dernières "
                     "leçons et les noms de tes dernières notes, et l'entreprise qui fait tourner son modèle les lit "
                     "aussi. Si tu n'en veux pas, demande à Claude de le débrancher : il le restera.",
}
MUET_J, RECENT_J = 3, 7
# The systems Codex can be chosen on: macOS and Linux open in phase 6, Windows in phase 7.
CODEX_OUVERT = frozenset()
FICHIER_MAX = 64 * 1024
POSE_PAR = ("install.sh", "install.ps1")
# The sign that Codex runs the kit's hooks: per hook, when it last ran (codex_hook()).
VUS = "codex-hooks-vus.json"
# When the installer last wired them in Codex's hooks.json (pose_hooks()).
POSES = "codex-hooks-poses.json"
# How long a hook waits for the others of its event to write their line in VUS (a few ms each).
VERROU_ATTENTE = 2.0
UTC = "%Y-%m-%dT%H:%M:%SZ"
UTC_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
# The sessions the user types in: Codex's terminal (cli) and its editor's (vscode). "exec" is a script's
# run or the kit's own, "mcp" another program's; sub-agents and Codex's internal sessions say an
# object, not a word (codex-rs/protocol/src/protocol.rs, SessionSource, 0.162.1).
SOURCES_TAPEES = ("cli", "vscode")
LIGNE_MAX = 1024 * 1024   # a session file's first line: Codex's base instructions, about 23 kB in 0.162.1
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class Choix(namedtuple("Choix", "agents prefere codex_home")):
    """agents in AGENTS order; codex_home (absolute) only when Codex is one of them."""
    __slots__ = ()


DEFAUT = Choix(("claude",), "claude", None)
AUCUN = Choix((), None, None)   # what a file the kit cannot trust gives: no agent at all

# Never through a link, never waiting on a pipe. Windows has neither flag: see _ouvrir().
LECTURE = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class Refus(ValueError):
    """A choice or a file the kit does not take; `code` says why in a word."""

    def __init__(self, code):
        ValueError.__init__(self, code)
        self.code = code


def systeme():
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def ouvert(agent, os_=None, codex_ouvert=None):
    if agent != "codex":
        return True
    return (os_ or systeme()) in (CODEX_OUVERT if codex_ouvert is None else codex_ouvert)


def fichier(home=None):
    return os.path.join(home or os.path.expanduser("~"), ".brain-in-a-box", "agents.json")


def valider(d, os_=None, codex_ouvert=None):
    """The Choix a parsed agents.json holds, or Refus("invalide") / Refus("ferme")."""
    if not isinstance(d, dict) or type(d.get("version")) is not int or d["version"] != 1:
        raise Refus("invalide")
    agents, prefere, home = d.get("agents"), d.get("prefere"), d.get("codex_home")
    if not (isinstance(agents, list) and agents and all(isinstance(a, str) and a in AGENTS for a in agents)
            and len(set(agents)) == len(agents) and isinstance(prefere, str) and prefere in agents):
        raise Refus("invalide")
    if ("codex" in agents) != (home is not None):
        raise Refus("invalide")
    if home is not None and not (isinstance(home, str) and os.path.isabs(home)):
        raise Refus("invalide")
    if not all(ouvert(a, os_, codex_ouvert) for a in agents):
        raise Refus("ferme")
    return Choix(tuple(a for a in AGENTS if a in agents), prefere, home)


def a_soi(st, euid):
    """Only this account (or root) could have written it: theirs, and not writable by group
    or others. POSIX: Windows has no such mode bits."""
    return st.st_uid in (euid, 0) and not st.st_mode & 0o022


def _ouvrir(p):
    """(fd, stat) of p, a regular file reached without a link; OSError otherwise."""
    if os.path.islink(p):   # O_NOFOLLOW closes the race where there is one
        raise OSError("%s is a link" % p)
    fd = os.open(p, LECTURE)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("%s is not a regular file" % p)
    except BaseException:
        os.close(fd)
        raise
    return fd, st


def lire(home=None, os_=None, codex_ouvert=None):
    """(Choix, etat). etat: "absent" (Claude alone), "ok", or why the file is not trusted, and
    then no agent (AUCUN): "illisible" (a link, a pipe, too big, not JSON), "droits" (another
    account could have changed it), "invalide", "ferme" (it lists an agent not open here)."""
    p = fichier(home)
    if not os.path.lexists(p):
        return DEFAUT, "absent"
    try:
        fd, st = _ouvrir(p)
        with os.fdopen(fd, "rb") as f:
            raw = f.read(FICHIER_MAX + 1)
        if os.name == "posix" and not a_soi(st, os.geteuid()):
            return AUCUN, "droits"
        if len(raw) > FICHIER_MAX:
            return AUCUN, "illisible"
        d = json.loads(raw.decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return AUCUN, "illisible"
    try:
        return valider(d, os_, codex_ouvert), "ok"
    except Refus as e:
        return AUCUN, e.code


def noms(texte):
    """"claude", "Codex, claude" -> the names in the order given, once each; Refus("inconnu") otherwise."""
    out = []
    for n in texte.split(","):
        n = n.strip().lower()
        if n not in AGENTS:
            raise Refus("inconnu")
        if n not in out:
            out.append(n)
    return out


def codex_home(env=None, home=None):
    """$CODEX_HOME as Codex reads it, else ~/.codex: the scheduler does not see an exported one."""
    h = ((os.environ if env is None else env).get("CODEX_HOME") or "").strip()
    if not h:
        return os.path.join(home or os.path.expanduser("~"), ".codex")
    if not os.path.isabs(h):
        raise Refus("codex_home")
    return os.path.normpath(h)


def codex_ici(home, env=None):
    """The folder of the Codex the kit gives the brain to: $CODEX_HOME, else the one it was wired in (the
    scheduler does not see an exported one), else ~/.codex."""
    for d in ((os.environ if env is None else env).get("CODEX_HOME"), branches(home).get("codex", {}).get("home")):
        if isinstance(d, str) and os.path.isabs(d.strip()) and os.path.isdir(d.strip()):
            return os.path.normpath(d.strip())
    return os.path.join(home, ".codex")


def harnais(home=None, env=None, table=HARNAIS):
    """The other agents found on this machine, in the table's order: what they leave in the home folder
    or their command is enough, as for the agents."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    return tuple(nom for nom, commande, traces in table
                 if any(os.path.exists(os.path.join(home, *t.split("/"))) for t in traces)
                 or nom == "codex" and os.path.isdir(codex_ici(home, env))
                 or shutil.which(commande, path=env.get("PATH", "")))


def detecter(home=None, os_=None, codex_ouvert=None, env=None):
    """Which agents this machine already has: one counts when its own folder is there or its
    command is on PATH. Only agents the kit knows and that are open on this system are
    returned, Claude first. None found: Claude alone, the default since before the choice,
    so an install on a bare machine still writes one."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    trouves = []
    for agent in AGENTS:
        if not ouvert(agent, os_, codex_ouvert):
            continue
        dossier = os.path.join(home, ".codex" if agent == "codex" else ".claude")
        if os.path.isdir(dossier) or shutil.which(agent, path=env.get("PATH", "")):
            trouves.append(agent)
    if not trouves:
        return DEFAUT
    return Choix(tuple(a for a in AGENTS if a in trouves), trouves[0],
                 codex_home(env, home) if "codex" in trouves else None)


def choisir(agents, prefere, existant, os_=None, codex_ouvert=None, env=None, home=None):
    """Resolves the installer's choice. `agents` and `prefere` as typed ("" when not given),
    `existant` what lire() returned. (Choix, source), source "defaut" (nothing chosen, no
    file), "fichier" (the choice made before) or "choix"; Refus otherwise."""
    agents, prefere = agents.strip(), prefere.strip().lower()
    deja, etat = existant
    if not agents and not prefere:
        if etat == "absent":
            return DEFAUT, "defaut"
        if etat != "ok":
            raise Refus("fichier:" + etat)
        return deja, "fichier"
    if agents == "auto":
        choix = detecter(home=home, os_=os_, codex_ouvert=codex_ouvert, env=env)
        if prefere:
            if prefere not in choix.agents:
                raise Refus("prefere")
            choix = Choix(choix.agents, prefere, choix.codex_home)
        return choix, "choix"
    if agents:
        choisis = noms(agents)
    elif etat in ("ok", "absent"):
        choisis = list(deja.agents)
    else:
        raise Refus("fichier:" + etat)
    if prefere and prefere not in AGENTS:
        raise Refus("inconnu")
    if not all(ouvert(n, os_, codex_ouvert) for n in choisis):
        raise Refus("ferme")
    if not prefere:
        prefere = deja.prefere if etat == "ok" and deja.prefere in choisis else choisis[0]
    if prefere not in choisis:
        raise Refus("prefere")
    ch = codex_home(env, home) if "codex" in choisis else None
    return Choix(tuple(a for a in AGENTS if a in choisis), prefere, ch), "choix"


def _de_cote(p):
    """Keeps what is at p next to it, agents.json.bak-<date> (0600), without reading through a
    link: a regular file's bytes, a link's target as text. A pipe or the like holds nothing."""
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode):
        src = None
    elif stat.S_ISREG(st.st_mode):
        src = os.fdopen(_ouvrir(p)[0], "rb")   # unreadable: OSError, nothing replaced
    else:
        return
    try:
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
        bak = "%s.bak-%s" % (p, stamp)
        while os.path.lexists(bak):
            bak, n = "%s.bak-%s-%d" % (p, stamp, n), n + 1
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(bak, flags, 0o600), "wb") as f:
            if src is None:
                f.write(b"agents.json was a link to " + os.fsencode(os.readlink(p)) + b"\n")
            else:
                shutil.copyfileobj(src, f)
    finally:
        if src is not None:
            src.close()


def ecrire(choix, pose_par, existant, home=None):
    """Writes agents.json in one step, 0600; a link in its place is replaced, never followed.
    What it replaces that was not a choice the kit trusted is first kept next to it
    (_de_cote). False when the file already holds this choice: nothing is written then."""
    deja, etat = existant
    if etat == "ok" and deja == choix:
        return False
    p = fichier(home)
    d = {"version": 1, "agents": list(choix.agents), "prefere": choix.prefere}
    if choix.codex_home is not None:
        d["codex_home"] = choix.codex_home
    d.update(pose_par=pose_par, date=time.strftime("%Y-%m-%d"))
    dossier = os.path.dirname(p)
    os.makedirs(dossier, exist_ok=True)
    if etat not in ("ok", "absent") and os.path.lexists(p):
        _de_cote(p)
    fd, tmp = tempfile.mkstemp(dir=dossier, prefix=".agents.json.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


PAS_ECRIT = object()   # _source(): the session file is not there yet


def _source(chemin):
    """What the first line of a session file says of the session: its source ("cli", "exec"...),
    PAS_ECRIT when the file is not there, None when it cannot tell (a link, not a regular file, not a
    session_meta line, a source that is not a word). Never waits on a pipe."""
    try:
        fd, _ = _ouvrir(chemin)
    except FileNotFoundError:
        return PAS_ECRIT
    except (OSError, ValueError):   # ValueError: a NUL in the path
        return None
    with os.fdopen(fd, "rb") as f:
        ligne = f.readline(LIGNE_MAX + 1)
    if len(ligne) > LIGNE_MAX:
        return None
    try:
        d = json.loads(ligne.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    p = d.get("payload") if isinstance(d, dict) and d.get("type") == "session_meta" else None
    source = p.get("source") if isinstance(p, dict) else None
    return source if isinstance(source, str) else None


def codex_hook(nom, payload, env=None, home=None, codex_ouvert=None):
    """Whether the hook `nom`, run by Codex (hooks.json, --agent codex), acts on what Codex gave it
    (docs/proposals/codex.md, §3.4). Never in a run without tools (BRAIN_HEADLESS=1, the kit's own;
    claude -p), nor when agents.json does not list Codex or cannot be trusted: nothing read, nothing
    written then. Otherwise Codex does run the kit's hooks, and vu() notes it (§3.3). Then only for a
    session the user types in: one Codex keeps a file of (none: --ephemeral), under a plain id, a
    prompt the user typed (agent_id: another agent's), a file whose first line says "cli" or "vscode",
    or a file not written yet (Codex may run a session's first hooks before it writes it)."""
    env = os.environ if env is None else env
    if env.get("BRAIN_HEADLESS") == "1" or env.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return False
    if "codex" not in lire(home, codex_ouvert=codex_ouvert)[0].agents:
        return False
    try:
        vu(nom, home)
    except (OSError, ValueError):
        pass   # a sign for later checks: the hook still does its work
    if not isinstance(payload, dict) or payload.get("agent_id"):
        return False
    sid, chemin = payload.get("session_id"), payload.get("transcript_path")
    if not (isinstance(sid, str) and ID.fullmatch(sid) and isinstance(chemin, str) and chemin):
        return False
    source = _source(chemin)
    return source is PAS_ECRIT or source in SOURCES_TAPEES


def vus(home=None):
    """{hook: when Codex last ran it, UTC} from codex-hooks-vus.json; {} when there is none to trust."""
    try:
        fd, _ = _ouvrir(os.path.join(os.path.dirname(fichier(home)), VUS))
        with os.fdopen(fd, "rb") as f:
            d = json.loads(f.read(FICHIER_MAX).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    h = d.get("hooks") if isinstance(d, dict) else None
    return {k: v for k, v in h.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(h, dict) else {}


def _d_un_coup(p, d):
    """Writes the JSON d at p in one step (0600: mkstemp's mode); a link in its place is replaced,
    never followed."""
    dossier = os.path.dirname(p)
    os.makedirs(dossier, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dossier, prefix="." + os.path.basename(p)[:-len(".json")] + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, sort_keys=True)
            f.write("\n")
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextmanager
def _verrou(p, attente=VERROU_ATTENTE):
    """Holds the lock file p (created 0600, never through a link) for the block. OSError when another
    process still holds it after `attente` seconds."""
    if os.path.islink(p):   # O_NOFOLLOW closes the race where there is one
        raise OSError("%s is a link" % p)
    fd = os.open(p, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
    try:
        fin = time.monotonic() + attente
        while True:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= fin:
                    raise
                time.sleep(0.01)
        try:
            yield
        finally:
            if msvcrt:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def vu(nom, home=None):
    """Notes that Codex ran the hook `nom` now: codex-hooks-vus.json, beside agents.json, written in one
    step (0600); a link in its place is replaced, never followed. Codex runs one event's hooks at once:
    each reads the file and writes it back with its line under a lock (.codex-hooks-vus.json.lock), or
    the last one to write would drop the lines of those that wrote in between."""
    dossier = os.path.dirname(fichier(home))
    os.makedirs(dossier, exist_ok=True)
    with _verrou(os.path.join(dossier, "." + VUS + ".lock")):
        d = vus(home)
        d[nom] = time.strftime(UTC, time.gmtime())
        _d_un_coup(os.path.join(dossier, VUS), {"version": 1, "hooks": d})


def pose_hooks(home=None):
    """Notes that the installer wired the kit's hooks in Codex's hooks.json now: codex-hooks-poses.json,
    beside agents.json, written as vu() writes."""
    _d_un_coup(os.path.join(os.path.dirname(fichier(home)), POSES),
               {"version": 1, "date": time.strftime(UTC, time.gmtime())})


def _pose(home=None):
    """When the installer last wired the hooks (UTC, as vu() writes it), or None."""
    try:
        fd, _ = _ouvrir(os.path.join(os.path.dirname(fichier(home)), POSES))
        with os.fdopen(fd, "rb") as f:
            d = json.loads(f.read(FICHIER_MAX).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    t = d.get("date") if isinstance(d, dict) else None
    return t if isinstance(t, str) and UTC_RE.fullmatch(t) else None


def hooks_muets(codex_home, home=None):
    """True when Codex has kept a session since the installer last wired the kit's hooks, yet has run
    none of them since: Codex does not run them (not approved, turned off, or no longer trusted after
    an update). False without a record of that install, or once one of them has run since (§3.3)."""
    t = _pose(home)
    if t is None or any(UTC_RE.fullmatch(v) and v >= t for v in vus(home).values()):
        return False
    depuis = calendar.timegm(time.strptime(t, UTC)) + 1
    for motif in ("rollout-*.jsonl", "rollout-*.jsonl.zst"):
        for p in glob.glob(os.path.join(glob.escape(codex_home), "sessions", "*", "*", "*", motif)):
            try:
                st = os.stat(p)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_mtime > depuis:
                return True
    return False


def branches(home):
    """What engine/harness/wire.py remembers of each agent it gave the brain to."""
    import _kit
    w = _kit.read(os.path.join(home, ".brain-in-a-box", "harness.json")).get("wired")
    return {a: d for a, d in w.items() if isinstance(d, dict)} if isinstance(w, dict) else {}


def chemins(agent, home, env=None):
    """This agent's files of TEMOINS, where it keeps them (env: what may have moved them)."""
    variable, dossier = AILLEURS.get(agent, ("", ""))
    ailleurs = codex_ici(home, env or {}) if agent == "codex" else (env or {}).get(variable, "").strip()
    return [os.path.join(ailleurs or home, *(rel[len(dossier):] if ailleurs else rel).split("/"))
            for rel, _ in TEMOINS.get(agent, ())]


def _eteint_codex(hooks, reglages):
    """Whether the person turned the kit's hook off in Codex's /hooks: config.toml says so under the hook's
    place in hooks.json."""
    try:
        places = ["%d:%d" % (g, i) for g, groupe in enumerate(json.loads(hooks)["hooks"]["SessionStart"])
                  for i, h in enumerate(groupe.get("hooks", [])) if "agent-bridge.py" in str(h.get("command"))]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return any(re.search(r"""(?m)hooks\.json:session_start:%s["']\][^[]*^\s*enabled\s*=\s*false\b""" % p, reglages)
               for p in places)


def etat_hook(agent, home, env=None):
    """What the agent's own settings say of the kit's hook: "on", "off" (there, but the person turned it
    off) or "" (not there: never put, taken out, or gone with the agent's settings)."""
    etat, textes = "", []
    for (_, marque), chemin in zip(TEMOINS.get(agent, ()), chemins(agent, home, env)):
        try:
            with open(chemin, encoding="utf-8", errors="replace") as f:
                texte = re.sub(r"(?m)^[ \t]*(?://|#).*", "", f.read())   # a line commented out does not count
        except OSError:
            return ""
        if marque not in texte:
            return ""
        textes.append(texte)
        etat = "off" if ETEINT.search(texte) or agent == "codex" and _eteint_codex(textes[0], texte) else "on"
    return etat


def codex_lu(choix, home=None):
    """The folder of the Codex whose sessions the reflection reads, or None: agents.json's, else that of the
    Codex the kit gives the brain to, while its hook is on. A Codex that is not given it is not read."""
    if choix.codex_home or not choix.agents:
        return choix.codex_home
    home = home or os.path.expanduser("~")
    return codex_ici(home, {}) if "codex" in branches(home) and etat_hook("codex", home) == "on" else None


def _trouve(base, requete, depuis):
    """Whether the query finds a row in another agent's SQLite file, opened read-only. In WAL mode that
    fails once the agent has closed: the file no longer changes then, and is read as immutable."""
    import sqlite3
    for mode in ("ro", "ro&immutable=1"):
        try:
            con = sqlite3.connect(Path(base).as_uri() + "?mode=" + mode, uri=True, timeout=10)
            try:
                return con.execute(requete, (depuis,)).fetchone() is not None
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return False


def _debut_claude(p):
    """When a Claude Code transcript began, 0 for one no person opened: claude -p, a program's, or one that
    does not say what opened it."""
    with open(p, encoding="utf-8", errors="replace") as f:
        for ligne in f:
            d = json.loads(ligne)
            if d.get("type") == "user":
                if str(d.get("entrypoint") or "sdk").startswith("sdk"):
                    return 0
                return calendar.timegm(time.strptime(d["timestamp"][:19], "%Y-%m-%dT%H:%M:%S"))
    return 0


def _servi(agent, home, depuis):
    """Whether a person began a conversation with this agent after `depuis`, from what it keeps itself.
    Its start, not its last message: a long one was given the brain when it began. Never for Antigravity:
    the form of its conversations is not documented."""
    if agent == "claude":
        for p in glob.glob(os.path.join(glob.escape(home), ".claude", "projects", "*", "*.jsonl")):
            try:
                if os.path.getmtime(p) > depuis and _debut_claude(p) > depuis:
                    return True
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
    elif agent == "hermes":   # answered: Hermes notes a session as soon as it opens
        return _trouve(os.path.join(home, ".hermes", "state.db"),
                       "SELECT 1 FROM sessions s WHERE started_at > ? AND parent_session_id IS NULL"
                       " AND coalesce(source, '') <> 'cron' AND EXISTS"
                       " (SELECT 1 FROM messages m WHERE m.session_id = s.id AND m.role = 'assistant')", depuis)
    elif agent == "opencode":
        base = os.path.join(home, ".local", "share", "opencode", "opencode.db")
        return any(_trouve(base, "SELECT 1 FROM %s WHERE parent_id IS NULL AND time_created > ? * 1000" % table, depuis)
                   for table in ("session", "session_v2"))   # OpenCode 1, OpenCode 2
    elif agent == "gemini":   # session-2026-10-15T14-05-<id>.json, in UTC
        nom = time.strftime("session-%Y-%m-%dT%H-%M", time.gmtime(depuis))
        return any(os.path.basename(p) > nom for p in glob.glob(
            os.path.join(glob.escape(home), ".gemini", "tmp", "*", "chats", "session-*.json*")))
    elif agent == "codex":   # rollout-2026-10-15T14-05-09-<id>.jsonl, in local time
        nom = time.strftime("rollout-%Y-%m-%dT%H-%M-%S", time.localtime(depuis))
        return any(os.path.basename(p) > nom and _source(p) in SOURCES_TAPEES for p in glob.glob(
            os.path.join(glob.escape(codex_ici(home, {})), "sessions", "*", "*", "*", "rollout-*.jsonl")))
    return False


def muets(home=None):
    """The agents a person still talks to that are no longer given the brain, though the kit's hook is on:
    a conversation began MUET_J days or more after the last one that got it (received/<agent>, dated by
    controle-sessionstart.py). One never seen counts from the first night it is looked at."""
    home = home or os.path.expanduser("~")
    poses, out = branches(home), []
    for agent in TEMOINS:
        if agent != "claude" and (agent not in poses or poses[agent].get("off")):
            continue
        if etat_hook(agent, home) != "on":   # the person's choice
            continue
        recu = os.path.join(home, ".brain-in-a-box", "received", agent)
        try:
            if not os.path.exists(recu):
                os.makedirs(os.path.dirname(recu), mode=0o700, exist_ok=True)
                open(recu, "w").close()
            depuis = os.path.getmtime(recu) + MUET_J * 86400
        except OSError:
            continue
        if _servi(agent, home, max(depuis, time.time() - RECENT_J * 86400)):
            out.append(agent)
    return out


def main(argv):
    """_agents.py choisir --agents=<...> --prefere=<...> --pose-par=install.sh|install.ps1

    Prints one ASCII line for the installer, "agents=claude,codex prefere=claude
    source=choix ecrit=oui", or "erreur=<code>" with exit code 2: the installer says it
    in its own language.

    _agents.py ouvert: exit code 0 when Codex can be chosen on this system, 1 otherwise.
    _agents.py detecter: the agents this machine already has, "agents=claude prefere=claude"
    (used by --agents auto): a folder or a command is enough, the gate still applies.
    _agents.py harnais: the other agents seen on this machine, "harnais=hermes,orca"
    (engine/harness/wire.py gives them the brain).
    _agents.py codex-home: the CODEX_HOME agents.json records, when it lists Codex and is trusted
    (exit code 1 and nothing printed otherwise).
    _agents.py pose-hooks: notes that the installer has just wired Codex's hooks (pose_hooks()).
    _agents.py lire: what lire() says, for the app (Bibo reads the choice here, never on its own): one
    ASCII JSON line, {"etat": ..., "agents": [...], "prefere": ..., "codex_home": ...}, exit code 0.
    _agents.py hooks-muets: what hooks_muets() says of the Codex agents.json records, for the app's
    diagnosis: "oui" or "non" ("non" without a trusted file that lists Codex), exit code 0."""
    ap = argparse.ArgumentParser(prog="_agents.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("choisir")
    c.add_argument("--agents", default="")
    c.add_argument("--prefere", default="")
    c.add_argument("--pose-par", required=True, choices=POSE_PAR)
    for name in ("ouvert", "codex-home", "pose-hooks", "lire", "hooks-muets", "detecter", "harnais"):
        sub.add_parser(name)
    a = ap.parse_args(argv)
    if a.cmd == "detecter":
        choix = detecter()
        print("agents=%s prefere=%s" % (",".join(choix.agents), choix.prefere))
        return 0
    if a.cmd == "harnais":
        print("harnais=%s" % ",".join(harnais()))
        return 0
    if a.cmd == "ouvert":
        return 0 if ouvert("codex") else 1
    if a.cmd == "lire":
        choix, etat = lire()
        print(json.dumps({"etat": etat, "agents": list(choix.agents), "prefere": choix.prefere,
                          "codex_home": choix.codex_home}))
        return 0
    if a.cmd == "hooks-muets":
        choix = lire()[0]   # codex_home: only from a trusted file that lists Codex
        print("oui" if choix.codex_home is not None and hooks_muets(choix.codex_home) else "non")
        return 0
    if a.cmd == "codex-home":
        choix, etat = lire()
        if etat != "ok" or "codex" not in choix.agents:
            return 1
        sys.stdout.buffer.write(os.fsencode(choix.codex_home) + b"\n")   # whatever the locale
        return 0
    if a.cmd == "pose-hooks":
        try:
            pose_hooks()
        except OSError as e:
            print("erreur=ecriture:" + type(e).__name__)
            return 2
        return 0
    try:
        existant = lire()
        choix, source = choisir(a.agents, a.prefere, existant)
        ecrit = source == "choix" and ecrire(choix, a.pose_par, existant)
    except Refus as e:
        print("erreur=" + e.code)
        return 2
    except OSError as e:
        print("erreur=ecriture:" + type(e).__name__)
        return 2
    print("agents=%s prefere=%s source=%s ecrit=%s"
          % (",".join(choix.agents), choix.prefere, source, "oui" if ecrit else "non"))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main(sys.argv[1:]))
