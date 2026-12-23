"""The brain in the other agents (engine/hooks/agent-bridge.py, engine/harness/) and the proof that it
answers (engine/bin/brain-verify), in a home of their own. The agents themselves are not run here.

    python3 -I -m unittest discover -s engine/tests -v
"""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
BRIDGE = ENGINE / "hooks" / "agent-bridge.py"
WIRE = ENGINE / "harness" / "wire.py"
VERIFY = ENGINE / "bin" / "brain-verify"
MARK = "Brain: this person's notes are in"
WRONG = "non, c'est pas ça, tu as oublié la date"
WINDOWS = os.name == "nt"


class Home(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve()
        self.vault = self.home / "Documents" / "Brain"
        (self.vault / "Profile").mkdir(parents=True)
        (self.vault / "Profile" / "lessons.md").write_text(
            "# Lessons\n\n## 2026-12-01\n- **[x]** -> rule: always give the date of an invoice\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "COMSPEC", "PATHEXT")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PATH="" if WINDOWS else "/usr/bin:/bin")

    def run_py(self, *args, stdin="", **env):
        return subprocess.run([sys.executable, "-I", *map(str, args)], input=stdin.encode(), capture_output=True,
                              env={**self.env, **env}, cwd=str(self.home), timeout=60)

    def journal(self):
        p = self.vault / "Journal" / (time.strftime("%Y-%m-%d") + ".md")
        return p.read_text(encoding="utf-8") if p.exists() else ""


class Bridge(Home):
    def ask(self, agent, payload, **env):
        r = self.run_py(BRIDGE, "--agent", agent, stdin=payload if isinstance(payload, str) else json.dumps(payload), **env)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        return json.loads(r.stdout.decode("utf-8"))

    def test_a_plugin_gets_the_brain_at_the_start_and_a_reminder_after_a_correction(self):
        for agent in ("hermes", "opencode"):
            with self.subTest(agent):
                d = self.ask(agent, {"session_id": "s1", "prompt": "bonjour", "cwd": "/srv/x", "start": True})
                self.assertIn(MARK, d["brain"])
                self.assertIn("always give the date of an invoice", d["brain"])
                self.assertIn("gbq", d["brain"])
                self.assertLess(len(d["brain"]), 9900)
                self.assertEqual(d["reminder"], "")
                d = self.ask(agent, {"session_id": "s1", "prompt": WRONG, "cwd": "/srv/x", "start": False})
                self.assertEqual(d["brain"], "")
                self.assertIn("lessons.md", d["reminder"])
                self.assertEqual(self.journal().count("%s · sid:`s1`" % agent), 1)
        self.assertIn("intent: ", self.journal())

    def test_gemini_cli(self):
        def of(d):
            return d.get("hookSpecificOutput", {}).get("additionalContext", "")
        start = {"hook_event_name": "SessionStart", "session_id": "g1", "cwd": "/srv/x"}
        self.assertIn(MARK, of(self.ask("gemini", {**start, "source": "startup"})))
        self.assertEqual(self.ask("gemini", {**start, "source": "resume"}), {})
        say = {"hook_event_name": "BeforeAgent", "session_id": "g1", "cwd": "/srv/x"}
        # gemini -p gives back, before the message, what SessionStart added: not the person's words.
        self.assertEqual(self.ask("gemini", {**say, "prompt": "<hook_context>%s</hook_context>\n\nrange mes notes" % WRONG}), {})
        self.assertIn("lessons.md", of(self.ask("gemini", {**say, "prompt": WRONG})))
        self.assertIn("range mes notes", self.journal())
        self.assertNotIn("hook_context", self.journal())
        self.assertEqual(self.journal().count("sid:`g1`"), 1)

    def test_antigravity_once_per_message_and_never_for_a_sub_agent(self):
        say = {"hookEventName": "PreInvocation", "conversationId": "a1", "rootConversationId": "a1", "cwd": "/srv/x"}

        def of(d):
            return "".join(s["systemMessage"]["systemMessage"] for s in d.get("injectSteps", []))
        self.assertIn(MARK, of(self.ask("antigravity", {**say, "lastUserInput": "bonjour"})))
        self.assertEqual(self.ask("antigravity", {**say, "lastUserInput": "bonjour"}), {})
        again = of(self.ask("antigravity", {**say, "lastUserInput": WRONG}))
        self.assertIn("lessons.md", again)
        self.assertNotIn(MARK, again)
        self.assertEqual(self.ask("antigravity", {**say, "lastUserInput": WRONG}), {})
        self.assertEqual(self.ask("antigravity", {**say, "conversationId": "a2", "lastUserInput": "x"}), {})
        self.assertEqual(self.journal().count("sid:`"), 1)

    def test_when_each_agent_was_last_given_the_brain_is_dated_for_the_night_check(self):
        got = self.home / ".brain-in-a-box" / "received"
        self.ask("hermes", {"session_id": "s1", "prompt": "a", "cwd": "/srv/x", "start": False})
        self.assertFalse(got.exists())
        self.ask("hermes", {"session_id": "s1", "prompt": "a", "cwd": "/srv/x", "start": True})
        self.assertEqual(os.listdir(got), ["hermes"])
        os.utime(got / "hermes", (1, 1))
        self.run_py(ENGINE / "hooks" / "controle-sessionstart.py", stdin='{"source": "startup"}')   # Claude Code's own
        self.assertEqual(sorted(os.listdir(got)), ["claude", "hermes"])
        self.assertEqual((got / "hermes").stat().st_mtime, 1)
        self.ask("hermes", {"session_id": "s2", "prompt": "a", "cwd": "/srv/x", "start": True})
        self.assertGreater((got / "hermes").stat().st_mtime, 1)

    def test_silent_without_a_person_and_on_anything_unexpected(self):
        whole = {"session_id": "s1", "prompt": WRONG, "cwd": "/srv/x", "start": True}
        self.assertEqual(self.ask("hermes", whole, BRAIN_HEADLESS="1"), {})
        for raw in ("", "not json", "[]", "3"):
            for agent in ("hermes", "gemini", "antigravity"):
                self.assertFalse([v for v in self.ask(agent, raw).values() if v], (agent, raw))
        self.assertEqual(self.ask("someone", whole), {})
        self.assertEqual(self.journal(), "")

    def test_a_session_id_is_never_a_path_and_a_message_never_a_line_of_the_journal(self):
        self.ask("hermes", {"session_id": "../../x", "prompt": "a", "cwd": "/srv/x"})
        self.assertEqual(self.journal(), "")
        self.ask("hermes", {"session_id": "s1", "prompt": "a\n## Fake\n- **00:00** sid:`s2`", "cwd": "/srv/x"})
        self.assertNotIn("\n## Fake", self.journal())
        self.assertEqual(self.journal().count("\n- **"), 1)


class Wire(Home):
    def setUp(self):
        super().setUp()
        self.hooks = self.home / ".claude" / "hooks" / "brain"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)

    def wire(self, which="", ps1=False, code=0):
        r = self.run_py(WIRE, *(["--ps1", sys.executable] if ps1 else []), self.hooks, *([which] if which else []))
        self.assertEqual((r.returncode, r.stderr), (code, b""))
        return r.stdout.decode("utf-8").splitlines()

    def has(self, *dirs):
        for d in dirs:
            (self.home / d).mkdir(parents=True, exist_ok=True)

    def has_gemini(self):
        self.has(".gemini")
        (self.home / ".gemini/settings.json").write_text("{}", encoding="utf-8")

    def has_hermes(self):
        """A stand-in that notes the plugin on or off in Hermes' settings, as Hermes does."""
        self.has(".hermes")
        exe = self.bin / "hermes"
        exe.write_text('#!/bin/sh\necho "$*" >> "$HOME/calls"\n[ "$2" = enable ] && is=enabled || is=disabled\n'
                       'printf "plugins:\\n  $is:\\n  - brain-in-a-box\\n" > "$HOME/.hermes/config.yaml"\n')
        exe.chmod(0o755)

    def files(self):
        return sorted(str(p.relative_to(self.home)).replace("\\", "/") for p in self.home.rglob("*") if p.is_file())

    def bytes(self):
        """What each file holds, but what the kit remembers."""
        return {f: (self.home / f).read_bytes() for f in self.files() if f != ".brain-in-a-box/harness.json"}

    def state(self):
        return json.loads((self.home / ".brain-in-a-box/harness.json").read_text(encoding="utf-8"))

    def said(self, which=""):
        """Its lines, with the paths as on macOS and Linux."""
        return [line.replace("\\", "/") for line in self.wire(which)]

    def test_nothing_here_nothing_said_nothing_written(self):
        before = self.files()
        for which in ("", "auto", "new"):
            self.assertEqual(self.wire(which), [])
        self.has(".hermes", ".config/opencode")
        self.assertEqual(self.wire("hermes,nobody", code=2), [])
        self.assertEqual(self.files(), before)

    def test_the_agents_left_out_stay_out_until_asked_for(self):
        self.has_gemini()
        self.has(".config/opencode")
        before = self.files()
        kit = shlex.quote(str(ENGINE.parent / "install.sh"))
        self.assertEqual(self.wire("none"), ["ok OpenCode, Gemini CLI: not wired, as you chose. To wire: %s --harness auto" % kit])
        for which in ("", "new"):   # an update, then the night
            self.wire(which)
            self.assertEqual(set(self.files()) - set(before), {".brain-in-a-box/harness.json"})
        self.wire("opencode")
        for which in ("", "new"):
            self.wire(which)
            self.assertEqual((self.home / ".gemini/settings.json").read_text(encoding="utf-8"), "{}")
        self.assertRegex("|".join(self.wire()), "^ok OpenCode: already.*Gemini CLI: not wired, as you chose")
        self.assertRegex("|".join(self.wire("auto")), "ok Gemini CLI: gets your brain")

    def test_an_agent_left_out_of_the_list_still_gets_the_brain_until_the_person_takes_it_out(self):
        self.has_gemini()
        self.has(".gemini/config", ".config/opencode")
        agents_md, js = self.home / ".config/opencode/AGENTS.md", self.home / ".config/opencode/plugins/brain-in-a-box.js"
        agents_md.write_text("Mine.\n", encoding="utf-8")
        self.wire()
        before = self.bytes()
        opencode = ("ok OpenCode: still gets your brain. To take it out: delete ~/.config/opencode/plugins/brain-in-a-box.js"
                    " and the brain-in-a-box block in ~/.config/opencode/AGENTS.md")
        still = "ok %s: still gets your brain. To take it out: delete the brain-in-a-box entries in ~/.gemini/%s" \
                " and the brain-in-a-box block in ~/.gemini/GEMINI.md (%s reads it too)"
        antigravity = still % ("Antigravity", "config/hooks.json", "Gemini CLI")
        for which in ("gemini", ""):   # the list, then an update
            self.assertEqual(self.said(which)[:-1], ["ok Gemini CLI: already gets your brain", opencode, antigravity])
        self.assertEqual(self.state()["only"], ["gemini"])
        self.assertEqual(self.said("none")[:-1], [opencode, still % ("Gemini CLI", "settings.json", "Antigravity"), antigravity])
        self.assertEqual(self.bytes(), before, "nothing is unplugged")
        js.unlink()
        agents_md.write_text("Mine.\n", encoding="utf-8")
        for f in (".gemini/settings.json", ".gemini/config/hooks.json"):
            (self.home / f).write_text("{}", encoding="utf-8")
        (self.home / ".gemini/GEMINI.md").unlink()
        self.assertNotRegex("|".join(self.wire()), "still|sent")

    @unittest.skipIf(WINDOWS, "a stand-in for hermes is a shell script")
    def test_hermes_left_out_of_the_list_is_given_the_command_that_takes_it_out(self):
        self.has_hermes()
        self.has_gemini()
        self.wire()
        line = self.wire("gemini")[1]
        self.assertRegex(line, "^ok Hermes: still gets your brain. To take it out: hermes plugins disable brain-in-a-box$")
        subprocess.run([str(self.bin / "hermes"), *line.rpartition(": hermes ")[2].split()], env=self.env, check=True)
        self.assertEqual(self.wire()[1], "ok Hermes: your brain is turned off in ~/.hermes/config.yaml, left so")

    def test_putting_back_an_agent_taken_out_leaves_the_choice_of_the_others_as_it_was(self):
        self.has_gemini()
        self.wire()
        self.has_gemini()   # the hooks taken out
        self.assertRegex(self.wire("gemini")[0], "^ok Gemini CLI: gets")
        self.assertNotIn("only", self.state())
        self.has(".config/opencode")
        self.assertRegex(self.wire("new")[0], "^ok OpenCode: gets")
        self.wire("opencode")
        self.has_gemini()
        self.wire("gemini")
        self.assertEqual(self.state()["only"], ["opencode", "gemini"])

    def test_one_turned_off_in_its_own_settings_is_not_said_to_get_the_brain(self):
        self.has_gemini()
        self.has(".gemini/config")
        self.wire()
        settings, group = self.home / ".gemini/settings.json", self.home / ".gemini/config/hooks.json"
        d = json.loads(settings.read_text(encoding="utf-8"))
        settings.write_text(json.dumps({**d, "hooksConfig": {"enabled": False}}), encoding="utf-8")
        d = json.loads(group.read_text(encoding="utf-8"))
        d["brain-in-a-box"]["enabled"] = False
        group.write_text(json.dumps(d), encoding="utf-8")
        off = ["ok Gemini CLI: your brain is turned off in ~/.gemini/settings.json, left so",
               "ok Antigravity: your brain is turned off in ~/.gemini/config/hooks.json, left so"]
        self.assertEqual(self.said(), off + [
            "ok %s: still told to read your notes. To stop that, delete the brain-in-a-box block in ~/.gemini/GEMINI.md" % a
            for a in ("Gemini CLI", "Antigravity")])
        (self.home / ".gemini/GEMINI.md").unlink()
        self.assertEqual(self.said(), off)

    def test_the_readme_and_the_skill_say_to_delete_the_block_too(self):
        for rel in ("README.md", "skills/controle/SKILL.md"):
            text = (ENGINE.parent / rel).read_text(encoding="utf-8")
            line = [line for line in text.splitlines() if "hermes plugins disable brain-in-a-box" in line][0]
            for said in ("<!-- brain-in-a-box -->", "<!-- /brain-in-a-box -->", "~/.gemini/GEMINI.md", "~/.config/opencode/AGENTS.md"):
                self.assertIn(said, line, rel)

    def test_the_night_dates_an_agent_even_beside_a_block_they_changed(self):
        self.has(".gemini/config")
        self.wire()
        md = self.home / ".gemini/GEMINI.md"
        md.write_text(md.read_text(encoding="utf-8").replace("## Memory", "## My memory"), encoding="utf-8")
        self.has_gemini()
        today = time.strftime("%Y-%m-%d")
        self.assertRegex(self.wire("new")[0], "^warn Gemini CLI: you changed the kit's block")
        self.assertEqual(self.state()["wired"]["gemini"].get("night"), today)
        self.wire()   # an update, before the person was told
        self.assertEqual(self.state()["wired"]["gemini"].get("night"), today)
        self.wire("gemini")   # asked for by name: nothing left to tell
        self.assertNotIn("night", self.state()["wired"]["gemini"])

    def test_an_agent_installed_again_without_the_brain_is_said_with_the_way_to_put_it_back(self):
        self.has_gemini()
        self.wire()
        shutil.rmtree(self.home / ".gemini")
        self.has_gemini()
        line, ps1 = self.wire()[0], self.wire(ps1=True)[0]
        self.assertEqual(line, "ok Gemini CLI: no longer gets your brain. To put it back: %s --harness gemini"
                         % shlex.quote(str(ENGINE.parent / "install.sh")))
        self.assertTrue(ps1.endswith(" : $env:BIAB_HARNESS='gemini'; irm https://raw.githubusercontent.com/BrainInBox/"
                                     "brain-in-a-box/master/install.ps1 | iex"), ps1)
        self.assertRegex(self.wire(line.rpartition(" ")[2])[0], "^ok Gemini CLI: gets")

    def test_the_night_wires_an_agent_that_came_later_and_never_one_taken_out(self):
        shutil.copytree(ENGINE / "hooks", self.hooks, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ENGINE / "harness", self.hooks / "harness", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ENGINE / "CLAUDE.global.template.md", self.hooks)
        self.has_gemini()
        self.wire()
        self.has_gemini()   # the hooks taken out
        self.has(".config/opencode")
        r = self.run_py(self.hooks / "harness" / "wire.py", self.hooks, "new")   # the copy the installers leave there
        self.assertRegex(r.stdout.decode("utf-8"), r"\Aok OpenCode: gets your brain[^\n]*\n\Z")
        self.assertEqual((self.home / ".gemini/settings.json").read_text(encoding="utf-8"), "{}")
        wired = json.loads((self.home / ".brain-in-a-box/harness.json").read_text(encoding="utf-8"))["wired"]
        self.assertEqual({a: w.get("night") for a, w in wired.items()},   # what the night check tells the person
                         {"gemini": None, "opencode": time.strftime("%Y-%m-%d")})
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        self.assertEqual(self.wire("new"), [])
        self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, before)

    def test_an_agent_the_kit_cannot_wire_is_named(self):
        self.has(".codex", ".copilot", ".cursor")
        before = self.files()
        self.assertRegex("|".join(self.wire()), "^warn Codex, GitHub Copilot, Cursor: seen here, not wired[^|]*$")
        self.assertEqual(self.files(), before)

    def test_the_instructions_go_where_the_agent_reads_them(self):
        self.has_gemini()
        self.has(".config/opencode")
        gemini, opencode = self.home / ".gemini/GEMINI.md", self.home / ".config/opencode/AGENTS.md"
        gemini.write_text("Mine.\n", encoding="utf-8")
        self.wire()
        text = gemini.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?s)\AMine\.\n\n<!-- brain-in-a-box -->\n.*lessons\.md.*gbq.*\n<!-- /brain-in-a-box -->\n\Z")
        self.assertFalse(opencode.exists(), "OpenCode would no longer read ~/.claude/CLAUDE.md")
        opencode.write_text("Mine.\n", encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok OpenCode: .*AGENTS.md")
        self.assertEqual(opencode.read_text(encoding="utf-8"), text)
        gemini.write_text(text.replace("## Memory", "## My memory"), encoding="utf-8")
        self.assertRegex(self.wire()[1], "^warn Gemini CLI: you changed the kit's block in ~.\\.gemini.GEMINI.md")
        gemini.write_text("Mine.\n", encoding="utf-8")
        self.assertRegex(self.wire()[1], "^ok Gemini CLI: already")
        self.assertEqual(gemini.read_text(encoding="utf-8"), "Mine.\n")
        self.wire("gemini")
        self.assertEqual(gemini.read_text(encoding="utf-8"), text)

    def test_on_windows_the_instructions_name_gbq_without_its_folder(self):
        self.has_gemini()
        self.wire(ps1=True)
        text = (self.home / ".gemini/GEMINI.md").read_text(encoding="utf-8")
        self.assertIn('`gbq query "<question>"`', text)
        self.assertNotIn("~/.local/bin/", text)

    def test_orca_needs_nothing(self):
        self.has(".orca")
        before = self.files()
        self.assertEqual(len(self.wire()), 1)
        self.assertEqual(self.files(), before)

    def test_opencode_wired_once_kept_when_changed_left_out_when_removed(self):
        self.has(".config/opencode")
        js = self.home / ".config/opencode/plugins/brain-in-a-box.js"
        self.assertRegex(self.wire()[0], "^ok OpenCode: gets your brain")
        text = js.read_text(encoding="utf-8")
        self.assertIn(json.dumps(str(self.hooks / "agent-bridge.py")), text)
        self.assertNotIn("@", text.split("import { spawn }")[1])
        self.assertRegex(self.wire()[0], "^ok .*already")
        js.write_text(text + "// mine\n", encoding="utf-8")
        self.assertRegex(self.wire()[0], "^warn .*you changed")
        self.assertTrue(js.read_text(encoding="utf-8").endswith("// mine\n"))
        js.unlink()
        self.assertRegex(self.wire()[0], "^ok .*no longer gets your brain")
        self.assertFalse(js.exists())
        self.assertRegex(self.wire("opencode")[0], "^ok OpenCode: gets your brain")
        self.assertTrue(js.exists())

    def test_gemini_cli_settings_are_merged_and_backed_up(self):
        self.has(".gemini")
        p = self.home / ".gemini/settings.json"
        mine = {"theme": "é", "hooks": {"BeforeAgent": [{"hooks": [{"type": "command", "command": "/x/mine.sh"}]}]}}
        p.write_text(json.dumps(mine), encoding="utf-8")
        os.chmod(p, 0o600)
        self.assertRegex(self.wire()[0], "^ok Gemini CLI: gets")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual((d["theme"], d["hooks"]["BeforeAgent"][0]), ("é", mine["hooks"]["BeforeAgent"][0]))
        for event in ("SessionStart", "BeforeAgent"):
            self.assertIn("--agent gemini", d["hooks"][event][-1]["hooks"][0]["command"])
        baks = list(p.parent.glob("settings.json.bak-*"))
        self.assertEqual([json.loads(b.read_text(encoding="utf-8")) for b in baks], [mine])
        if not WINDOWS:
            self.assertEqual([f.stat().st_mode & 0o777 for f in (p, *baks)], [0o600, 0o600])
        self.assertRegex(self.wire()[0], "^ok .*already")
        self.assertEqual(len(list(p.parent.glob("settings.json.bak-*"))), 1)
        p.write_text(json.dumps(mine), encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok .*no longer gets your brain")
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), mine)

    def test_a_settings_file_with_comments_or_of_another_form_is_left_alone(self):
        self.has(".gemini")
        p = self.home / ".gemini/settings.json"
        for raw in ('{\n  // mine\n  "theme": "x"\n}\n', "[]", '{"hooks": []}', '{"hooks": {"BeforeAgent": {}}}'):
            p.write_text(raw, encoding="utf-8")
            self.assertRegex(self.wire()[0], "^warn Gemini CLI: .*left untouched", raw)
            self.assertEqual(p.read_text(encoding="utf-8"), raw)
        self.assertEqual(list(p.parent.glob("*.bak-*")), [])

    def test_beside_comments_the_hooks_are_read_and_the_ones_commented_out_are_not(self):
        self.has_gemini()
        self.wire()
        p = self.home / ".gemini/settings.json"
        wired = p.read_text(encoding="utf-8")
        p.write_text("// mine\n" + wired, encoding="utf-8")
        self.assertEqual(self.wire()[0], "ok Gemini CLI: already gets your brain")
        p.write_text("// " + wired.replace("\n", "\n// ") + "\n{}\n", encoding="utf-8")
        self.assertRegex(self.wire()[0], "^warn Gemini CLI: .*left untouched")

    def test_antigravity_keeps_the_other_groups_and_a_group_turned_off(self):
        self.has(".gemini/config")
        p = self.home / ".gemini/config/hooks.json"
        p.write_text('{"mine": {"PreInvocation": []}}', encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok Antigravity: gets")
        d = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(d["mine"], {"PreInvocation": []})
        d["brain-in-a-box"]["enabled"] = False
        p.write_text(json.dumps(d), encoding="utf-8")
        self.wire()
        self.assertIs(json.loads(p.read_text(encoding="utf-8"))["brain-in-a-box"]["enabled"], False)

    def test_antigravity_whose_group_was_only_emptied_is_said_and_put_back_the_same_way(self):
        self.has(".gemini/config")
        self.wire()
        p = self.home / ".gemini/config/hooks.json"
        p.write_text('{"brain-in-a-box": {"PreInvocation": []}}', encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok Antigravity: no longer gets your brain.* --harness antigravity$")
        self.assertRegex(self.wire("antigravity")[0], "^ok Antigravity: gets")
        self.assertIn("--agent antigravity", p.read_text(encoding="utf-8"))

    @unittest.skipIf(WINDOWS, "a stand-in for hermes is a shell script")
    def test_hermes_enabled_once(self):
        self.has(".hermes")
        d = self.home / ".hermes/plugins/brain-in-a-box"
        self.assertRegex(self.wire()[0], "^warn .*hermes plugins enable brain-in-a-box")   # no hermes to run
        other = self.run_py(WIRE, "--ps1", "/another/python", self.hooks).stdout.decode()
        self.assertRegex(other, "^warn .*hermes plugins enable", "a newer plugin over the kit's own, not the person's")
        self.has_hermes()
        self.assertRegex(self.wire()[0], "^ok Hermes: gets")
        self.assertRegex(self.wire()[0], "^ok .*already")
        self.assertEqual((self.home / "calls").read_text(), "plugins enable --no-allow-tool-override brain-in-a-box\n")
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["__init__.py", "plugin.yaml"])

    @unittest.skipIf(WINDOWS, "a stand-in for hermes is a shell script")
    def test_hermes_whose_settings_no_longer_name_the_plugin_is_said_too(self):
        self.has_hermes()
        self.wire()
        (self.home / ".hermes/config.yaml").write_text("plugins:\n  enabled: []\n", encoding="utf-8")   # its files are still there
        self.assertRegex(self.wire()[0], "^ok Hermes: no longer gets your brain")
        self.assertRegex(self.wire("hermes")[0], "^ok Hermes: gets")

    def test_a_brain_plugin_of_the_persons_own_is_enough(self):
        self.has(".hermes/plugins/brain")
        self.assertRegex(self.wire()[0], '^ok Hermes: your own "brain" plugin')
        self.assertFalse((self.home / ".hermes/plugins/brain-in-a-box").exists())

    def test_for_install_ps1_in_ascii(self):
        self.has_gemini()
        self.has(".gemini/config", ".config/opencode", ".orca")
        lines = self.wire(ps1=True)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(l.isascii() and l.startswith("ok ") for l in lines), lines)
        d = json.loads((self.home / ".gemini/settings.json").read_text(encoding="utf-8"))
        self.assertTrue(d["hooks"]["SessionStart"][0]["hooks"][0]["command"].startswith("& '"))

    def test_the_command_written_for_gemini_runs(self):
        self.has_gemini()
        shutil.copytree(ENGINE / "hooks", self.hooks, ignore=shutil.ignore_patterns("__pycache__"))
        self.wire(ps1=WINDOWS)
        cmd = json.loads((self.home / ".gemini/settings.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        shell = [shutil.which("powershell") or "powershell", "-NoProfile", "-Command", cmd] if WINDOWS else ["/bin/sh", "-c", cmd]
        r = subprocess.run(shell, input=b'{"hook_event_name": "SessionStart", "source": "startup", "cwd": ""}',
                           capture_output=True, env=self.env, timeout=60)
        self.assertIn(MARK.encode(), r.stdout, r.stderr)


class Plugins(Wire):
    """The two plugins as installed, called as their agent calls them."""

    def install(self, folder):
        self.has(folder)
        shutil.copytree(ENGINE / "hooks", self.hooks, ignore=shutil.ignore_patterns("__pycache__"))
        self.wire(ps1=WINDOWS)

    def test_hermes_gives_the_brain_until_the_conversation_has_it(self):
        self.install(".hermes")
        script = self.home / "call.py"
        script.write_text('''import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("p", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
hooks = {}
class Ctx:
    def register_hook(self, name, f): hooks[name] = f
    def session_cwd(self): return "/srv/project"
m.register(Ctx())
f = hooks["pre_llm_call"]
one = f(session_id="s1", user_message="bonjour", conversation_history=[], is_first_turn=True, platform="cli", new_argument=1)
had = [{"role": "user", "content": "bonjour", "api_content": "bonjour\\n\\n" + one["context"]}, {"role": "assistant", "content": None}]
print(json.dumps([one, f(session_id="s1", user_message="merci", conversation_history=had),
                  f(session_id="s1", user_message="merci", conversation_history=[{"role": "user", "content": "a summary"}], parent_session_id="s0"),
                  f(session_id="s2", user_message="bonjour", is_first_turn=True, platform="cron"),
                  f(session_id="s3", user_message="bonjour", is_first_turn=True, parent_session_id="s1")]))
''', encoding="utf-8")
        r = self.run_py(script, self.home / ".hermes/plugins/brain-in-a-box/__init__.py")
        one, two, compacted, cron, child = json.loads(r.stdout or r.stderr)
        self.assertIn(MARK, one["context"])
        self.assertIsNone(two)
        self.assertIn(MARK, compacted["context"])
        self.assertEqual((cron, child), (None, None))
        self.assertIn("/srv/project", self.journal())

    def opencode(self, turn):
        """What the plugin adds to the system prompt: at three turns, then in a sub-agent's session."""
        self.install(".config/opencode")
        script = self.home / "call.mjs"
        shutil.copy(self.home / ".config/opencode/plugins/brain-in-a-box.js", self.home / "plugin.mjs")
        script.write_text('''import plugin from "./plugin.mjs"
%s
console.log(JSON.stringify([await turn("s1", "bonjour"), await turn("s1", %s), await turn("s1", "merci"), await turn("child", "bonjour")]))
''' % (turn, json.dumps(WRONG)), encoding="utf-8")
        r = subprocess.run([shutil.which("node"), str(script)], capture_output=True, env=self.env, cwd=str(self.home), timeout=60)
        one, two, three, child = json.loads(r.stdout or r.stderr)
        self.assertIn(MARK, one[1])
        self.assertEqual((len(one), two[:2], len(two), three, child), (2, one, 3, one, ["base"]))
        self.assertIn("lessons.md", two[2])

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_opencode_1_gives_the_same_system_text_at_each_turn(self):
        self.opencode('''const h = await plugin.server({ directory: "/srv/project" })
const turn = async (id, text) => {
  await h["chat.message"]({ sessionID: id }, { parts: [{ type: "text", text }] })
  const o = { system: ["base"] }
  await h["experimental.chat.system.transform"]({ sessionID: id }, o)
  return o.system
}
await h.event({ event: { type: "session.created", properties: { info: { id: "child", parentID: "s1" } } } })''')

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_opencode_2_too_and_an_error_never_costs_the_message(self):
        self.opencode('''const h = {}
await plugin.setup({ location: { directory: "/srv/project" }, session: {
  hook: async (name, f) => { h[name] = f },
  get: async ({ sessionID }) => {
    if (sessionID === "broken") throw new Error("not found")
    return { id: sessionID, ...(sessionID === "child" ? { parentID: "s1" } : {}) }
  },
} })
const turn = async (id, text) => {
  await h.prompt({ sessionID: id, prompt: { text } })
  const e = { sessionID: id, system: [{ type: "text", text: "base" }] }
  await h.context(e)
  return e.system.map((s) => s.text)
}
await turn("broken", "bonjour")''')


@unittest.skipIf(WINDOWS, "a stand-in for gbq is a shell script; the windows job asks the real one")
class Verify(Home):
    """brain-verify against stand-ins of gbq."""

    def setUp(self):
        super().setUp()
        (self.vault / "Projects").mkdir()
        (self.vault / "Projects" / "lighthouse.md").write_text(
            "---\ntype: note\n---\n# Lighthouse\n\nThe keeper repairs the lamp lens before every winter storm.\n", encoding="utf-8")
        (self.vault / "README.md").write_text("The very same words in every single install of the kit.\n", encoding="utf-8")

    def verify(self, body, vault=None):
        gbq = self.home / "gbq"
        gbq.write_text('#!/bin/sh\necho "$*" >> "$HOME/asked"\n[ "$1" = stats ] && { %s; exit; }\n%s\n' % body)
        gbq.chmod(0o755)
        r = self.run_py(VERIFY, vault or self.vault, GBQ=str(gbq))
        return r.returncode, (r.stdout + r.stderr).decode("utf-8")

    def test_the_page_comes_back(self):
        hit = "echo '[0.86] [default] profile/x#line=1 -- a'; echo '[0.71] [default] projects/lighthouse#line=2-4 -- b'"
        code, out = self.verify(("printf 'Chunks: 12\\nEmbedded: 12\\n'", hit))
        self.assertEqual(code, 0, out)
        self.assertIn("Projects/lighthouse.md came back, result 2 of 2", out)
        self.assertIn("search by meaning: 12 of 12 passages ready", out)
        self.assertIn("query The keeper repairs the lamp lens", (self.home / "asked").read_text())
        self.assertIn("keywords only", self.verify(("printf 'Chunks: 12\\nEmbedded: 0\\n'", hit))[1])
        self.assertEqual(self.verify(("exit 1", hit))[0], 0)

    def test_the_keyword_index_answers_with_file_names(self):
        self.assertEqual(self.verify((":", "echo '[0.86] Projects/lighthouse.md#chunk0  The keeper'"))[0], 0)

    def test_other_pages_are_not_proof(self):
        code, out = self.verify((":", "echo '[0.86] [default] profile/x#line=1 -- see projects/lighthouse'"))
        self.assertEqual(code, 1, out)

    def test_a_name_in_a_warning_or_the_question_repeated_is_not_proof(self):
        code, out = self.verify((":", 'echo "[gbrain] skipped projects/lighthouse.md" >&2; echo "No results for: $2 projects/lighthouse"'))
        self.assertEqual(code, 2, out)

    def test_no_answer_is_a_failure(self):
        code, out = self.verify((":", "echo broken >&2; exit 3"))
        self.assertEqual(code, 2)
        self.assertIn("gbq exited 3: broken", out)
        self.assertEqual(self.verify((":", ":"), vault=self.home / "nowhere")[0], 2)


def load_tests(loader, _tests, _pattern):
    # Plugins inherits Wire's helpers, not its tests.
    suite = unittest.TestSuite()
    for case in (Bridge, Wire, Verify):
        suite.addTests(loader.loadTestsFromTestCase(case))
    suite.addTests(Plugins(n) for n in loader.getTestCaseNames(Plugins) if n in vars(Plugins))
    return suite


if __name__ == "__main__":
    unittest.main()
