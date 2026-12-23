"""Wires the kit's hooks (engine/hooks/agent-bridge.py) into the other agents found on this machine:
Hermes, OpenCode, Gemini CLI, Antigravity, Codex. For both installers, and for the night, which runs the
copy kept beside the hooks: an agent that came after the install gets the brain too.

    python3 -I engine/harness/wire.py <hooks folder> [<which>]
    python -I engine\\harness\\wire.py --ps1 <python.exe> <hooks folder> [<which>]

<which>: "auto" (each one found), "none" (no more of them), or a list (hermes,opencode,gemini,antigravity,codex).
That choice is remembered: without <which>, it holds, and "auto" does until there is one. "new" is the
night's: only the agents not wired yet, as the choice allows, and Codex's hook where another tool moved it.
Prints one line per agent, "ok <text>" or "warn <text>", in English, in ASCII French with --ps1, those it
does not wire included; nothing when no other agent is here. What it says of an agent comes from that
agent's own settings (_agents.etat_hook()), not from what was wired once. Exit code 0, unless <which>
names an agent it does not know (2).

What the person has is merged into, never replaced: a settings file is backed up (0600) first and
written in one step, one that is not plain JSON is left alone, a plugin they changed is kept. What
they take out after an install stays out (~/.brain-in-a-box/harness.json remembers what was wired);
naming the agent in <which> puts it back, and the choice holds for the others. Nothing is unplugged: an
agent outside the choice that gets the brain already is named, with the way to take it out.
"""
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import time

SRC = os.path.dirname(os.path.abspath(__file__))
UP = os.path.dirname(SRC)   # engine/, or for the night's copy the hooks folder itself
sys.path.insert(0, os.path.join(UP, "hooks") if os.path.isdir(os.path.join(UP, "hooks")) else UP)
import _agents  # noqa: E402
import _kit  # noqa: E402
from _agents import LABEL  # noqa: E402
from _files import START, keep, put_block, read, record, recorded, sha, write  # noqa: E402
from _headless_claude import which as find  # noqa: E402  (never from the current folder)

H = os.path.expanduser("~")
STATE = os.path.join(H, ".brain-in-a-box", "harness.json")
GEMINI_MD = os.path.join(H, ".gemini", "GEMINI.md")   # Gemini CLI and Antigravity both read it
NAME = "brain-in-a-box"
NAMES = [name for name, _, _ in _agents.HARNAIS]
# What Codex is told on top of the kit's instructions: gbq where a note writes it another way (on Windows Codex asks
# each time, whatever the way), and what it does not load by itself.
GBQ_MD = ("Where a note or a skill writes `~/.local/bin/gbq`, use that full path too, alone on its line (no `~`, no pipe): "
          "Codex runs it without asking.",
          "Where a note or a skill writes `gbq` with a folder before it, leave the folder out.")
CODEX_MD = """
%s

Codex does not load `CLAUDE.md` files. In a folder that has a `CLAUDE.md` and no `AGENTS.md` (the team brain \
`~/Documents/BrainCo`, a project set up for Claude Code), read its `CLAUDE.md` before anything else and follow it.
"""
TEXT = {
    "wired": ("%s: gets your brain from its next session on (%s)", "%s : recoit ton cerveau des sa prochaine session (%s)"),
    "codex": ("%s: your brain is wired there, its hook approved for you; /hooks in Codex to see it or turn it off (%s)",
              "%s : ton cerveau y est branche, son hook approuve pour toi ; /hooks dans Codex pour le voir ou l'eteindre (%s)"),
    "there": ("%s: already gets your brain", "%s : recoit deja ton cerveau"),
    "later": ("%s: will be brought up to date tonight", "%s : sera mis a jour cette nuit"),
    "still": ("%s: still gets your brain. To take it out: %s", "%s : recoit toujours ton cerveau. Pour le retirer : %s"),
    "file": ("delete %s", "supprime %s"),
    "entries": ("delete the %s entries in %s", "supprime les entrees %s dans %s"),
    "and_block": (" and the brain-in-a-box block in %s", " et le bloc brain-in-a-box dans %s"),
    "shared": (" (%s reads it too)", " (%s le lit aussi)"),
    "removed": ("%s: no longer gets your brain. To put it back: %s", "%s : ne recoit plus ton cerveau. Pour le remettre : %s"),
    "off": ("%s: your brain is turned off in %s, left so", "%s : ton cerveau est desactive dans %s, laisse ainsi"),
    "block_left": ("%s: still told to read your notes. To stop that, delete the brain-in-a-box block in %s",
                   "%s : a toujours pour consigne de lire tes notes. Pour l'arreter, supprime le bloc brain-in-a-box dans %s"),
    "own": ("%s: your own \"brain\" plugin is there, the kit's was not added", "%s : ton propre plugin \"brain\" est la, celui du kit n'est pas ajoute"),
    "changed": ("%s: you changed %s, kept as is", "%s : tu as modifie %s, garde tel quel"),
    "block": ("%s: you changed the kit's block in %s, kept as is; the new version is in ~/.brain-in-a-box/pending",
              "%s : tu as modifie le bloc du kit dans %s, garde tel quel ; la nouvelle version est dans .brain-in-a-box\\pending"),
    "json": ("%s: %s is not plain JSON, left untouched: the brain is not wired there",
             "%s : %s n'est pas du JSON simple, laisse tel quel : le cerveau n'y est pas branche"),
    "trust": ("%s: not wired: the kit cannot add its approval to %s as it is. Nothing was changed",
              "%s : pas branche : le kit ne peut pas ajouter son approbation a %s tel qu'il est. Rien n'a ete change"),
    "enable": ("%s: the plugin is there but not turned on. Run: hermes plugins enable %s",
               "%s : le plugin est pose mais pas active. Lance : hermes plugins enable %s"),
    "failed": ("%s: not wired (%s)", "%s : pas branche (%s)"),
    "orca": ("Orca: nothing to add, the agents it opens have their own hooks", "Orca : rien a ajouter, les agents qu'il ouvre ont leurs propres hooks"),
    "left": ("%s: not wired, as you chose. To wire: %s", "%s : pas branche, comme tu l'as choisi. Pour brancher : %s"),
    "blind": ("%s: seen here, not wired: the kit cannot do it yet", "%s : vu ici, pas branche : le kit ne sait pas encore le faire"),
    "sent": ("Each agent that gets your brain is sent your rules, your latest lessons and the names of your latest notes: the company that runs "
             "its model reads them too. A note whose name starts with _ is left out",
             "Chaque agent qui recoit ton cerveau recoit tes regles, tes dernieres lecons et les noms de tes dernieres notes : l'entreprise qui "
             "fait tourner son modele les lit donc aussi. Une note dont le nom commence par _ n'y est pas"),
}
FINE = ("wired", "there", "later", "removed", "off", "own")   # printed "ok", how the others went "warn"


class Stop(Exception):
    """An agent left as it is; args: the key of TEXT and what goes in it."""


def posh(words):
    """A program and its arguments for PowerShell: between single quotes, of which it knows five."""
    return "& " + " ".join("'%s'" % "".join(c * 2 if c in "'\u2018\u2019\u201a\u201b" else c for c in w) for w in words)


class Wire:
    def __init__(self, hooks, python=None, env=None):
        self.ps1 = python is not None
        # In full: Hermes' gateway has a PATH of its own.
        self.python = python or find("python3") or sys.executable
        self.bridge = os.path.join(hooks, "agent-bridge.py")
        self.env = os.environ if env is None else env
        state = _kit.read(STATE)
        wired = state.get("wired")
        self.wired = {a: w for a, w in wired.items() if isinstance(w, dict)} if isinstance(wired, dict) else {}
        self.only = state["only"] if isinstance(state.get("only"), list) else None   # None: each one found
        # Where the kit's block goes: what each agent reads at every session besides its hooks.
        opencode = os.path.dirname(os.path.dirname(self.paths("opencode")[0]))
        self.md = {"gemini": GEMINI_MD, "antigravity": GEMINI_MD, "opencode": os.path.join(opencode, "AGENTS.md"),
                   "codex": self.codex_md()}

    def t(self, key, *args):
        return TEXT[key][1 if self.ps1 else 0] % args

    def install(self, which):
        """What to type to install again with this choice."""
        return _kit.again(os.path.dirname(UP), self.ps1, "harness", which)

    def paths(self, agent):
        """The files its hook is in; the person turns it off in the last one."""
        return _agents.chemins(agent, H, self.env)

    def state(self, agent):
        return _agents.etat_hook(agent, H, self.env)

    def command(self, agent):
        """The command line of a hook, for the shell its agent runs it through: sh, and on Windows
        PowerShell for Gemini CLI and Codex, cmd.exe for Antigravity."""
        words = [self.python, self.bridge]
        if not self.ps1:
            if agent == "codex":   # approved to the letter, and the night's python3 may not be the day's
                words = words[1:]
            return " ".join(shlex.quote(w) for w in words) + " --agent " + agent
        if agent in ("gemini", "codex"):
            return posh(words) + " --agent " + agent
        # "call": a cmd.exe line that starts with a quote loses its first and last ones.
        quoted = any(" " in w for w in words)
        return ("call " if quoted else "") + " ".join('"%s"' % w if quoted else w for w in words) + " --agent " + agent

    # Each agent's method returns the files it wrote, as they are shown.

    def block(self, path, again, change=str):
        """The kit's instructions in the file the agent reads at every session, for when no hook runs."""
        body = change(_kit.typed(read(os.path.join(UP, "CLAUDE.global.template.md")).decode("utf-8"), self.ps1))
        done = put_block(H, path, body, path + "#brain-in-a-box" in recorded(H) and not again)
        if done == "kept":
            raise Stop("block", shown(path))
        return [shown(path)] if done in ("added", "updated") else []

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
                raise Stop("removed")
            todo.append((dest, data))
        for dest, data in todo:
            write(dest, data, 0o644)
        self.wired[agent] = {"files": {dest: sha(read(dest)) for _, dest in pairs}}
        return bool(todo)

    def hermes(self, again):
        d = os.path.dirname(self.paths("hermes")[0])
        if os.path.isdir(os.path.join(os.path.dirname(d), "brain")):
            raise Stop("own")
        first = self.missing("hermes") or again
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
                self.wired["hermes"]["off"] = True   # tried again the next time
                raise Stop("enable", NAME)
        return [shown(d)] if new or first else []

    def opencode(self, again):
        dest, own = self.paths("opencode")[0], self.md["opencode"]
        done = [shown(dest)] if self.files("opencode", [("opencode/brain-in-a-box.js", dest)], again) else []
        # Without an AGENTS.md of its own, OpenCode reads ~/.claude/CLAUDE.md, which has the block.
        return done + (self.block(own, again) if os.path.exists(own) else [])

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
            return []
        if raw is not None:
            keep(path, raw)
        write(path, (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), 0o600)
        return [shown(path)]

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
                raise Stop("removed")
            for event in ("SessionStart", "BeforeAgent"):
                if not found:
                    hooks.setdefault(event, []).append({"hooks": [{"type": "command", "name": NAME, "command": cmd,
                                                                   "timeout": 15000}]})
        return self.merged("gemini", os.path.join(H, ".gemini", "settings.json"), change) + self.block(GEMINI_MD, again)

    def antigravity(self, again):
        before, cmd = "antigravity" in self.wired, self.command("antigravity")

        def change(d):
            ours = [h for h in d.get(NAME, {}).get("PreInvocation", []) if self.ours(h)]
            if not ours:
                if before and not again:
                    raise Stop("removed")
                d.setdefault(NAME, {}).setdefault("PreInvocation", []).append(
                    {"type": "command", "command": cmd, "timeout": 15})
            for h in ours:
                h["command"] = cmd
        return self.merged("antigravity", os.path.join(H, ".gemini", "config", "hooks.json"), change) + self.block(GEMINI_MD, again)

    # ── Codex ──
    def codex_md(self):
        """The instructions it reads at every session: AGENTS.override.md instead of the other one, when it has text."""
        home = os.path.dirname(self.paths("codex")[0])
        try:
            if read(os.path.join(home, "AGENTS.override.md")).strip():
                return os.path.join(home, "AGENTS.override.md")
        except OSError:
            pass
        return os.path.join(home, "AGENTS.md")

    def codex(self, again):
        """Its hook, approved (engine/codex/wire.py); the leave to search with gbq; in the vault, a word that sends
        Codex to its CLAUDE.md; the kit's instructions. The app (BIAB_APP) takes back all but an addition."""
        spec = importlib.util.spec_from_file_location("codex_wire", os.path.join(UP, "codex", "wire.py"))
        wire = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wire)
        home, was, app = os.path.dirname(self.paths("codex")[0]), self.wired.get("codex", {}), self.env.get("BIAB_APP")
        try:
            done, self.wired["codex"] = wire.put(home, self.command("codex"), was if was.get("home") == home else {}, again, app)
        except wire.Refused as e:
            raise Stop(e.args[0], *map(shown, e.args[1:]))
        done = [shown(p) for p in done]
        if not self.ps1:   # on Windows gbq is a .cmd, and cmd.exe reads its arguments again: Codex asks each time
            path = json.dumps(os.path.join(H, ".local", "bin", "gbq"), ensure_ascii=False)
            rule = self.kit("brain-in-a-box.rules").replace('"@GBQ@"', path)
            done += self.own(os.path.join(home, "rules", "brain-in-a-box.rules"), rule, again)
        chosen = self.env.get("BRAIN_DIR", "").strip()
        for vault in [chosen] if chosen else [os.path.join(H, "Documents", "Brain"), os.path.join(H, "Brain")]:
            if os.path.isfile(os.path.join(vault, "CLAUDE.md")):
                done += self.own(os.path.join(vault, "AGENTS.md"), self.kit("AGENTS.vault.md"), again)
                break
        if app and self.block_in("codex"):
            return done
        more = CODEX_MD % GBQ_MD[1 if self.ps1 else 0]
        return done + self.block(self.md["codex"], again, lambda body: _kit.in_full(body, H) + more)

    def kit(self, name):
        return _kit.typed(read(os.path.join(UP, "codex", name)).decode("utf-8"), self.ps1)

    @staticmethod
    def own(path, text, again):
        """A file of the kit's alone, kept up to date while it is as the kit left it: the person's otherwise."""
        data, known = text.encode("utf-8"), recorded(H).get(path)
        if os.path.exists(path):
            old = read(path)
            if sha(old) not in (known, sha(data)):
                return []
        elif known and not again:   # they took it out
            return []
        else:
            old = None
        if old != data:
            write(path, data, 0o644)
        record(H, {path: sha(data)})
        return [shown(path)] if old != data else []

    @staticmethod
    def ours(h):
        return "agent-bridge.py" in str(h.get("command", ""))

    def missing(self, agent):
        return agent not in self.wired or self.wired[agent].get("off", False)

    def chosen(self, agent):
        return self.only is None or agent in self.only

    # ── what is said of an agent ──
    def block_in(self, agent):
        """The file whose kit's block tells this agent to read the notes, hook or not; "" without one."""
        path = self.md.get(agent, "")
        try:
            if START.encode() not in read(path):
                return ""
        except OSError:
            return ""
        other = {"gemini": "antigravity", "antigravity": "gemini"}.get(agent)
        return shown(path) + (self.t("shared", LABEL[other]) if self.state(other) == "on" else "")

    def way_out(self, agent):
        """What the person does to take the brain out of it."""
        if agent == "hermes":
            how = "hermes plugins disable " + NAME
        elif agent == "opencode":
            how = self.t("file", shown(self.paths(agent)[0]))
        else:
            how = self.t("entries", "agent-bridge.py" if agent == "codex" else NAME, shown(self.paths(agent)[0]))
        block = self.block_in(agent)
        return how + (self.t("and_block", block) if block else "")

    def one(self, agent, again):
        """Wires an agent, or brings it up to date. How it went: a key of TEXT, and what goes in it."""
        first, kept = again or self.missing(agent), dict(self.wired)
        try:
            where = getattr(self, agent)(again)
            key, args = ("wired", (", ".join(where),)) if where else ("there", ())
        except Stop as e:
            key, args = e.args[0], e.args[1:]
            if key not in ("enable", "block"):
                self.wired = kept
        except OSError as e:
            key, args = "failed", (type(e).__name__,)
            self.wired = kept
        state = self.state(agent)
        if state == "off" and key in ("wired", "there", "json"):
            return "off", (shown(self.paths(agent)[-1]),)
        if state == "on" and key == "json":
            return "there", ()
        if not state and not first and key in ("wired", "there"):
            key = "removed"
        return key, (self.install(agent),) if key == "removed" else args

    def run(self, which):
        found, named = _agents.harnais(home=H, env=self.env), isinstance(which, list)
        before = json.dumps([self.only, self.wired])
        if which in ("auto", "none"):
            self.only = None if which == "auto" else []
        elif named and all(self.missing(a) or self.state(a) == "on" for a in which):
            self.only = which
        elif named and self.only is not None:   # putting back one they had taken out only adds to the choice
            self.only += [a for a in which if a not in self.only]
        asked = which if named else [a for a in found if self.chosen(a)]
        if which == "new":   # Codex too: where another tool moved its hook, its next session would open on a question
            todo = [a for a in found if (a in asked and a != "orca" if self.missing(a) else
                                         a == "codex" and self.state(a) == "on")]
        else:   # outside the choice too, one that gets the brain is kept up to date
            todo = asked + [a for a in found if a not in asked and (not self.missing(a) or self.state(a) == "on")]
        lines, sent = [], False
        for agent in todo:
            if agent == "orca":
                lines.append("ok " + self.t("orca"))
                continue
            again, first = named and agent in asked, self.missing(agent)
            night = self.wired.get(agent, {}).get("night")
            key, args = self.one(agent, again)
            if which == "new" and first and key != "there":
                night = time.strftime("%Y-%m-%d")   # the morning tells the person, once
            if night and not again and not self.missing(agent):
                self.wired[agent]["night"] = night
            if which == "new" and key == "there":   # Codex, looked at every night
                continue
            on = self.state(agent) == "on"
            if agent in asked or not on or key not in ("wired", "there"):
                said = "codex" if (agent, key) == ("codex", "wired") else key
                lines.append(("ok " if key in FINE else "warn ") + self.t(said, LABEL[agent], *args))
            if on and agent not in asked:
                lines.append("ok " + self.t("still", LABEL[agent], self.way_out(agent)))
            sent = sent or on or key == "wired"
        if which != "new":
            left = [LABEL[a] for a in found if a not in todo and a != "orca" and not self.chosen(a)]
            told = [(LABEL[a], self.block_in(a)) for a in found if self.state(a) != "on"]
            blind = [LABEL[a] for a in _agents.harnais(H, self.env, _agents.PAS_ENCORE)]
            lines += ["ok " + self.t("left", ", ".join(left), self.install("auto"))] if left else []
            lines += ["ok " + self.t("block_left", name, block) for name, block in told if block]
            lines += ["ok " + self.t("sent")] if sent else []
            lines += ["warn " + self.t("blind", ", ".join(blind))] if blind else []
        if json.dumps([self.only, self.wired]) != before:
            state = {"version": 1, "wired": self.wired}
            if self.only is not None:
                state["only"] = self.only
            write(STATE, (json.dumps(state, indent=2) + "\n").encode("utf-8"), 0o600)
        return lines


def shown(p):
    return "~" + p[len(H):] if p.startswith(H + os.sep) else p


def main(argv):
    python = None
    if argv[:1] == ["--ps1"]:
        python, argv = argv[1], argv[2:]
    which = (argv[1] if len(argv) > 1 else "").strip().lower()
    if which not in ("", "auto", "none", "new"):
        which = [w.strip() for w in which.split(",") if w.strip()]
        if not all(w in NAMES for w in which):
            return 2
    for line in Wire(argv[0], python).run(which):
        sys.stdout.buffer.write((line + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
