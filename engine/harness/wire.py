"""Wires the kit's hooks (engine/hooks/agent-bridge.py) into the other agents found on this machine:
Hermes, OpenCode, Gemini CLI, Antigravity. For both installers.

    python3 -I engine/harness/wire.py <hooks folder> [<which>]
    python -I engine\\harness\\wire.py --ps1 <python.exe> <hooks folder> [<which>]

<which>: "auto" (default, each one found), "none", or a list (hermes,opencode,gemini,antigravity).
Prints one line per agent, "ok <text>" or "warn <text>", in English, in ASCII French with --ps1;
nothing when no such agent is here. Exit code 0, unless <which> names an agent it does not know (2).

What the person has is merged into, never replaced: a settings file is backed up (0600) first and
written in one step, one that is not plain JSON is left alone, a plugin they changed is kept. What
they take out after an install stays out (~/.brain-in-a-box/harness.json remembers what was wired);
naming the agent in <which> puts it back.
"""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time

SRC = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(SRC), "hooks"))
import _agents  # noqa: E402
from _headless_claude import which as find  # noqa: E402  (never from the current folder)

H = os.path.expanduser("~")
STATE = os.path.join(H, ".brain-in-a-box", "harness.json")
NAME = "brain-in-a-box"
LABEL = {"hermes": "Hermes", "opencode": "OpenCode", "gemini": "Gemini CLI", "antigravity": "Antigravity", "orca": "Orca"}
TEXT = {
    "wired": ("%s: gets your brain from its next session on (%s)", "%s : recoit ton cerveau des sa prochaine session (%s)"),
    "there": ("%s: already gets your brain", "%s : recoit deja ton cerveau"),
    "removed": ("%s: you took the brain out, left so (to put it back: BIAB_HARNESS=%s)",
                "%s : tu as retire le cerveau, laisse ainsi (pour le remettre : BIAB_HARNESS=%s)"),
    "own": ("%s: your own \"brain\" plugin is there, the kit's was not added", "%s : ton propre plugin \"brain\" est la, celui du kit n'est pas ajoute"),
    "changed": ("%s: you changed %s, kept as is", "%s : tu as modifie %s, garde tel quel"),
    "json": ("%s: %s is not plain JSON, left untouched: the brain is not wired there",
             "%s : %s n'est pas du JSON simple, laisse tel quel : le cerveau n'y est pas branche"),
    "enable": ("%s: the plugin is there but not turned on. Run: hermes plugins enable %s",
               "%s : le plugin est pose mais pas active. Lance : hermes plugins enable %s"),
    "failed": ("%s: not wired (%s)", "%s : pas branche (%s)"),
    "orca": ("Orca: nothing to add, the agents it opens have their own hooks", "Orca : rien a ajouter, les agents qu'il ouvre ont leurs propres hooks"),
}


class Stop(Exception):
    """An agent left as it is; args: the key of TEXT and what goes in it."""


class Wire:
    def __init__(self, hooks, python=None, env=None):
        self.ps1 = python is not None
        # In full: Hermes' gateway has a PATH of its own.
        self.python = python or find("python3") or sys.executable
        self.bridge = os.path.join(hooks, "agent-bridge.py")
        self.env = os.environ if env is None else env
        try:
            with open(STATE, encoding="utf-8") as f:
                self.wired = json.load(f)["wired"]
            if not isinstance(self.wired, dict):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            self.wired = {}

    def t(self, key, *args):
        return TEXT[key][1 if self.ps1 else 0] % args

    def command(self, agent):
        """The command line of a hook, for the shell its agent runs it through: sh, and on Windows
        PowerShell for Gemini CLI, cmd.exe for Antigravity."""
        words = [self.python, self.bridge]
        if not self.ps1:
            return " ".join(shlex.quote(w) for w in words) + " --agent " + agent
        if agent == "gemini":
            return "& " + " ".join("'" + "".join(c * 2 if c in "'\u2018\u2019\u201a\u201b" else c for c in w) + "'"
                                   for w in words) + " --agent " + agent
        # "call": a cmd.exe line that starts with a quote loses its first and last ones.
        quoted = any(" " in w for w in words)
        return ("call " if quoted else "") + " ".join('"%s"' % w if quoted else w for w in words) + " --agent " + agent

    # ── the plugins: Hermes, OpenCode ──
    def files(self, agent, pairs, again):
        """Puts the kit's files in place. True when something was written."""
        before = self.wired.get(agent, {}).get("files", {})
        todo = []
        for src, dest in pairs:
            with open(os.path.join(SRC, src), encoding="utf-8") as f:
                text = f.read()
            for mark, value in (("@PYTHON@", self.python), ("@BRIDGE@", self.bridge)):
                text = text.replace('"%s"' % mark, json.dumps(value))   # a string for Python and JavaScript alike
            data = text.encode("utf-8")
            if os.path.lexists(dest):
                with open(dest, "rb") as f:
                    old = f.read()
                if old == data:
                    continue
                if sha(old) != before.get(dest):
                    raise Stop("changed", shown(dest))
            elif dest in before and not again:
                raise Stop("removed", agent)
            todo.append((dest, data))
        for dest, data in todo:
            write(dest, data, 0o644)
        self.wired[agent] = {"files": {dest: sha(read(dest)) for _, dest in pairs}}
        return bool(todo)

    def hermes(self, again):
        home = self.env.get("HERMES_HOME", "").strip() or os.path.join(H, ".hermes")
        plugins = os.path.join(home, "plugins")
        if os.path.isdir(os.path.join(plugins, "brain")):
            raise Stop("own")
        d = os.path.join(plugins, NAME)
        first = "hermes" not in self.wired or again
        new = self.files("hermes", [("hermes/plugin.yaml", os.path.join(d, "plugin.yaml")),
                                    ("hermes/__init__.py", os.path.join(d, "__init__.py"))], again)
        if first:   # later, "hermes plugins disable" is the person's answer
            exe = find("hermes.exe" if os.name == "nt" else "hermes") or os.path.join(H, ".local", "bin", "hermes")
            try:
                ok = subprocess.run([exe, "plugins", "enable", "--no-allow-tool-override", NAME], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            if not ok:
                del self.wired["hermes"]   # tried again at the next install
                raise Stop("enable", NAME)
        return shown(d) if new or first else None

    def opencode(self, again):
        base = self.env.get("XDG_CONFIG_HOME", "").strip() or os.path.join(H, ".config")
        dest = os.path.join(base, "opencode", "plugins", NAME + ".js")
        return shown(dest) if self.files("opencode", [("opencode/brain-in-a-box.js", dest)], again) else None

    # ── the settings files: Gemini CLI, Antigravity ──
    def merged(self, agent, path, change):
        raw = read(path) if os.path.lexists(path) else None
        try:
            d = json.loads(raw.decode("utf-8-sig")) if raw and raw.strip() else {}
            if not isinstance(d, dict):
                raise ValueError
            before = json.dumps(d)
            change(d)
        except (ValueError, TypeError, AttributeError, RecursionError):
            raise Stop("json", shown(path))
        self.wired[agent] = {"files": {}}
        if json.dumps(d) == before:
            return None
        if raw is not None:
            keep(path, raw)
        write(path, (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
        return shown(path)

    def gemini(self, again):
        before, cmd = "gemini" in self.wired, self.command("gemini")

        def change(d):
            hooks = d.setdefault("hooks", {})
            found = 0
            for event in ("SessionStart", "BeforeAgent"):
                ours = [h for g in hooks.get(event, []) for h in g.get("hooks", []) if self.ours(h)]
                for h in ours:
                    h["command"] = cmd
                found += len(ours)
            if not found and before and not again:
                raise Stop("removed", "gemini")
            for event in ("SessionStart", "BeforeAgent"):
                if not found:
                    hooks.setdefault(event, []).append({"hooks": [{"type": "command", "name": NAME, "command": cmd,
                                                                   "timeout": 15000}]})
        return self.merged("gemini", os.path.join(H, ".gemini", "settings.json"), change)

    def antigravity(self, again):
        before, cmd = "antigravity" in self.wired, self.command("antigravity")

        def change(d):
            if NAME not in d:
                if before and not again:
                    raise Stop("removed", "antigravity")
                d[NAME] = {"PreInvocation": [{"type": "command", "command": cmd, "timeout": 15}]}
            for h in d[NAME].get("PreInvocation", []):
                if self.ours(h):
                    h["command"] = cmd
        return self.merged("antigravity", os.path.join(H, ".gemini", "config", "hooks.json"), change)

    @staticmethod
    def ours(h):
        return "agent-bridge.py" in str(h.get("command", ""))

    def run(self, which):
        lines = []
        for agent in _agents.harnais(home=H, env=self.env) if which == "auto" else which:
            if agent == "orca":
                lines.append("ok " + self.t("orca"))
                continue
            kept = dict(self.wired)
            try:
                where = getattr(self, agent)(which != "auto")
                lines.append("ok " + (self.t("wired", LABEL[agent], where) if where else self.t("there", LABEL[agent])))
            except Stop as e:
                if e.args[0] != "enable":
                    self.wired = kept
                lines.append(("ok " if e.args[0] in ("removed", "own") else "warn ") + self.t(e.args[0], LABEL[agent], *e.args[1:]))
            except OSError as e:
                self.wired = kept
                lines.append("warn " + self.t("failed", LABEL[agent], type(e).__name__))
        if lines and self.wired:
            write(STATE, (json.dumps({"version": 1, "wired": self.wired}, indent=2) + "\n").encode("utf-8"), 0o600)
        return lines


def read(path):
    with open(path, "rb") as f:
        return f.read()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def shown(p):
    return "~" + p[len(H):] if p.startswith(H + os.sep) else p


def keep(path, raw):   # <path>.bak-<date>, 0600
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak, n = "%s.bak-%s" % (path, stamp), 1
    while os.path.lexists(bak):
        bak, n = "%s.bak-%s-%d" % (path, stamp, n), n + 1
    with os.fdopen(os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(raw)


def write(path, data, mode):   # in one step, through a link to the file it names; a file keeps its mode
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


def main(argv):
    python = None
    if argv[:1] == ["--ps1"]:
        python, argv = argv[1], argv[2:]
    which = (argv[1] if len(argv) > 1 else "").strip().lower() or "auto"
    if which == "none":
        return 0
    if which != "auto":
        which = [w.strip() for w in which.split(",") if w.strip()]
        if not all(w in LABEL for w in which):
            return 2
    for line in Wire(argv[0], python).run(which):
        sys.stdout.buffer.write((line + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
