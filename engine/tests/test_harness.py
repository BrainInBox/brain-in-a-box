"""The brain in the other agents (engine/hooks/agent-bridge.py, engine/harness/), in a home of their own.
The agents themselves are not run here.

    python3 -I -m unittest discover -s engine/tests -v
"""
import hashlib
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
from unittest import mock

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "hooks"))
import _files  # noqa: E402

BRIDGE = ENGINE / "hooks" / "agent-bridge.py"
RECAP = ENGINE / "hooks" / "session-recap.py"
WIRE = ENGINE / "harness" / "wire.py"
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

    def test_a_plugin_gets_the_brain_at_the_start_and_nothing_after(self):
        for agent in ("hermes", "opencode"):
            with self.subTest(agent):
                d = self.ask(agent, {"session_id": agent, "prompt": "bonjour", "cwd": "/srv/x", "start": True})
                self.assertIn(MARK, d["brain"])
                self.assertIn("always give the date of an invoice", d["brain"])
                d = self.ask(agent, {"session_id": agent, "prompt": WRONG, "cwd": "/srv/x", "start": False})
                self.assertEqual(d, {"brain": ""})
                self.assertEqual(self.journal().count("%s · sid:`%s`" % (agent, agent)), 1)
        self.assertIn("hermes · sid:`hermes`\n  - intent: bonjour\n", self.journal())
        self.assertNotIn("sid:`opencode`\n  - intent", self.journal(), "its plugin did not say they may be kept")

    def test_gemini_cli(self):
        def of(d):
            return d.get("hookSpecificOutput", {}).get("additionalContext", "")
        start = {"hook_event_name": "SessionStart", "session_id": "g1", "cwd": "/srv/x"}
        self.assertIn(MARK, of(self.ask("gemini", {**start, "source": "startup"})))
        self.assertEqual(self.ask("gemini", {**start, "source": "resume"}), {})
        say = {"hook_event_name": "BeforeAgent", "session_id": "g1", "cwd": "/srv/x"}
        # gemini -p gives back, before the message, what SessionStart added: not the person's words.
        self.assertEqual(self.ask("gemini", {**say, "prompt": "<hook_context>%s</hook_context>\n\nrange mes notes" % WRONG}), {})
        self.assertEqual(self.ask("gemini", {**say, "prompt": WRONG}), {})
        self.assertIn("range mes notes", self.journal())
        self.assertNotIn("hook_context", self.journal())
        self.assertEqual(self.journal().count("sid:`g1`"), 1)

    def test_antigravity_once_per_conversation_and_never_for_a_sub_agent(self):
        say = {"hookEventName": "PreInvocation", "conversationId": "a1", "rootConversationId": "a1", "cwd": "/srv/x"}

        def of(d):
            return "".join(s["systemMessage"]["systemMessage"] for s in d.get("injectSteps", []))
        self.assertIn(MARK, of(self.ask("antigravity", {**say, "lastUserInput": "bonjour"})))
        for prompt in ("bonjour", WRONG):
            self.assertEqual(self.ask("antigravity", {**say, "lastUserInput": prompt}), {})
        self.assertEqual(self.ask("antigravity", {**say, "conversationId": "a2", "lastUserInput": "x"}), {})
        self.assertEqual(self.journal().count("sid:`"), 1)

    # The first message of a session, as each agent gives it.
    STARTS = (
        ("hermes", {"session_id": "s1", "prompt": "bonjour", "cwd": "/srv/x", "start": True}),
        ("opencode", {"session_id": "s1", "prompt": "bonjour", "cwd": "/srv/x", "start": True}),
        ("gemini", {"hook_event_name": "SessionStart", "session_id": "g1", "cwd": "/srv/x", "source": "startup"}),
        ("antigravity", {"conversationId": "a1", "lastUserInput": "bonjour", "cwd": "/srv/x"}))
    # Codex's hook is for the start alone: it gives no message.
    OPENINGS = STARTS + (("codex", {"hook_event_name": "SessionStart", "session_id": "c1", "cwd": "/srv/x", "source": "startup",
                                    "transcript_path": "/not/written/yet.jsonl"}),)

    def gbq(self, agent):
        """The search as this agent is told to run it: PowerShell, Codex's on Windows, finds it by its name."""
        return "gbq" if WINDOWS and agent == "codex" else self.home / ".local" / "bin" / ("gbq.cmd" if WINDOWS else "gbq")

    def test_a_rule_reaches_every_agent_whatever_was_learnt_since(self):
        rule = "- **[clients]** -> rule: never write to a client without my word"
        (self.vault / "Profile" / "lessons.md").write_text("## Rules\n%s\n" % rule + "".join(
            "\n## 2026-%02d-%02d\n- **n%03d** -> rule: %s\n" % (9 + n // 80, 1 + n % 28, n, "learnt later " * 15)
            for n in range(200)), encoding="utf-8")
        for agent, payload in self.OPENINGS:
            with self.subTest(agent):
                said = json.dumps(self.ask(agent, payload), ensure_ascii=False)
                self.assertIn(json.dumps("<rules>\n%s\n</rules>" % rule)[1:-1], said)
                self.assertIn("learnt later", said)
                self.assertIn("in any language, write it at once in their own words: Profile/lessons.md", said)

    def said(self, d):
        """The text an agent is given, whatever the form of the answer."""
        return d if isinstance(d, str) else max(map(self.said, d.values() if isinstance(d, dict) else d), key=len)

    def test_the_names_of_the_latest_notes_reach_every_agent(self):
        (self.vault / "Projects").mkdir()
        for n in range(200):
            (self.vault / "Projects" / ("réunion %03d.md" % n)).write_text("# A\n", encoding="utf-8")
        with (self.vault / "Profile" / "lessons.md").open("a", encoding="utf-8") as f:
            f.write("".join("- **n%03d** -> rule: %s\n" % (n, "learnt later " * 15) for n in range(30)))
        for agent, payload in self.OPENINGS:
            with self.subTest(agent):
                text = self.said(self.ask(agent, payload))
                self.assertIn("\n- réunion 199\n- réunion 198\n", text)
                self.assertIn("search: %s query \"<question>\"" % self.gbq(agent), text)
                self.assertTrue(text.split("\n\n")[-1].startswith("When the person corrects you"), "said last")
                self.assertTrue(9000 < len(text.encode("utf-8")) <= 9900, len(text.encode("utf-8")))

    def test_without_a_name_to_show_they_are_told_how_to_search(self):
        for agent, payload in self.OPENINGS:
            with self.subTest(agent):
                text = self.said(self.ask(agent, payload))
                self.assertNotIn("Map of this person's notes", text)
                self.assertIn("search it with %s query \"<question>\"" % self.gbq(agent), text)
                self.assertIn("Their active decisions are in Profile/memory.md", text)
                self.assertTrue(text.split("\n\n")[-1].startswith("When the person corrects you"), "said last")
        r = self.run_py(BRIDGE.with_name("controle-sessionstart.py"), stdin='{"source": "startup"}')
        self.assertIn(MARK, r.stdout.decode("utf-8"))
        self.assertNotIn("search it with", r.stdout.decode("utf-8"), "Claude Code has it in its CLAUDE.md")

    def test_what_the_night_has_to_tell_the_person_reaches_every_agent(self):
        state = self.home / ".brain-in-a-box" / "controle"
        for agent, payload in self.OPENINGS:
            with self.subTest(agent):
                shutil.rmtree(state, ignore_errors=True)
                state.mkdir(parents=True)
                (state / "sauvegarde.json").write_text('{"ecartes": ["export.csv"]}', encoding="utf-8")
                self.assertIn("Le fichier export.csv contient une clé",
                              json.dumps(self.ask(agent, payload), ensure_ascii=False))

    @unittest.skipIf(WINDOWS, "Windows' own scheduler catches up")
    def test_any_agent_starts_the_night_that_was_missed(self):
        hooks, started = self.home / "hooks", self.home / "started"
        shutil.copytree(ENGINE / "hooks", hooks)
        night = hooks / "gbrain-nightly.sh"
        night.write_text("# nuit.lock\necho x >> '%s'\n" % started, encoding="utf-8")
        os.utime(night, (0, 0))
        r = self.run_py(hooks / "agent-bridge.py", "--agent", "opencode",
                        stdin=json.dumps({"session_id": "s1", "prompt": "bonjour", "cwd": "/srv/x", "start": True}))
        self.assertIn(MARK, r.stdout.decode("utf-8"))
        limit = time.time() + 20
        while not started.exists() and time.time() < limit:
            time.sleep(0.05)
        self.assertTrue(started.exists())

    def test_the_first_session_sends_what_the_night_could_not(self):
        hooks, state, sent = self.home / "hooks", self.home / ".brain-in-a-box" / "controle", self.home / "sent"
        shutil.copytree(ENGINE / "hooks", hooks)
        if not WINDOWS:   # a program of the night's own there, and none beside the hooks
            (hooks / "gbrain-nightly.sh").write_text("# nuit.lock\n", encoding="utf-8")
        (hooks / "controle.py").write_text(
            "import sys\nwith open(%r, 'a') as f:\n    f.write(' '.join(sys.argv[1:]))\n" % str(sent), encoding="utf-8")
        state.mkdir(parents=True)

        def session(known, **env):
            """Whether something was started, by this session or the one before."""
            (state / "sauvegarde.json").write_text(json.dumps(known), encoding="utf-8")
            r = self.run_py(hooks / "gbrain-update-check.py", stdin="{}", **env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            return (state / "rattrapage").exists()
        late = {"souci": None, "retard": "2026-12-01"}
        self.assertFalse(session({"souci": None}), "all was sent")
        self.assertFalse(session(dict(late, souci="fusion")), "two versions wait for the person")
        self.assertFalse(session(late, BRAIN_HEADLESS="1"))
        self.assertTrue(session(late))
        session(late)
        limit = time.time() + 20
        while not (sent.exists() and sent.read_text()) and time.time() < limit:
            time.sleep(0.05)
        time.sleep(0.5)
        self.assertEqual(sent.read_text(), "sauvegarde", "once a night")

    @staticmethod
    def message(agent, sid, prompt):
        """A message in a session, as each agent gives it."""
        if agent == "antigravity":
            return {"conversationId": sid, "lastUserInput": prompt, "cwd": "/srv/x"}
        of = {"keep": True} if agent == "opencode" else {"hook_event_name": "BeforeAgent"}
        return {"session_id": sid, "prompt": prompt, "cwd": "/srv/x", **of}

    def test_twenty_sessions_at_once_are_all_in_the_journal(self):
        tx = self.home / "claude.jsonl"
        tx.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {}}] * 3}}) + "\n", encoding="utf-8")
        ids = ["s%07d" % n for n in range(20)]
        jobs = [((BRIDGE, "--agent", agent), self.message(agent, sid, "bonjour"))
                for (agent, _), sid in zip(self.STARTS, ids)]
        jobs += [((RECAP,), {"session_id": sid, "cwd": "/srv/x", "transcript_path": str(tx)}) for sid in ids[len(jobs):]]
        env = {**self.env, **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.home))}
        running = [subprocess.Popen([sys.executable, "-I", *map(str, args)], stdin=subprocess.PIPE, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for args, _ in jobs]
        time.sleep(1)  # all of them waiting for their input
        for p, (_, payload) in zip(running, jobs):
            self.addCleanup(p.kill)
            p.stdin.write(json.dumps(payload).encode())
            p.stdin.close()
        self.assertEqual([p.wait(60) for p in running], [0] * 20)
        text = "".join(p.read_text(encoding="utf-8") for p in (self.vault / "Journal").glob("*.md"))
        self.assertEqual([sid for sid in ids if "sid:`%s`" % sid not in text], [])

    def test_a_session_the_journal_missed_is_written_at_the_next_message(self):
        folder = self.vault / "Journal"
        for agent, _ in self.STARTS:
            with self.subTest(agent):
                shutil.rmtree(folder, True)
                folder.write_text("", encoding="utf-8")  # a file in its place: nothing can be written
                self.ask(agent, self.message(agent, "s1", "un"))
                folder.unlink()
                again = self.ask(agent, self.message(agent, "s1", "deux"))
                self.assertIn("  - intent: deux\n", self.journal())
                self.assertNotIn(MARK, json.dumps(again), "the brain is given once")

    def test_what_they_type_is_kept_for_the_evening_without_its_keys(self):
        folder, words = self.home / ".brain-in-a-box" / "said", "always sign with my first name, Bearer " + "A" * 40
        self.ask("opencode", {"session_id": "s1", "prompt": words, "cwd": "/srv/x", "start": True, "keep": True})
        self.ask("gemini", self.message("gemini", "s1", words))
        for _ in range(2):   # asked before each call to the model
            self.ask("antigravity", self.message("antigravity", "s1", words))
        files = sorted(folder.iterdir())
        self.assertEqual([p.name.split(".")[0] for p in files], ["antigravity-s1", "gemini-s1", "opencode-s1"])
        for p in files:
            with self.subTest(p.name):
                [line] = p.read_text(encoding="utf-8").splitlines()
                said = json.loads(line)
                self.assertEqual((said["type"], said["cwd"]), ("user", "/srv/x"))
                self.assertTrue(said["message"]["content"].startswith("always sign with my first name, "))
                self.assertNotIn("A" * 40, line)
                if not WINDOWS:
                    self.assertEqual((folder.stat().st_mode & 0o777, p.stat().st_mode & 0o777), (0o700, 0o600))

    def test_what_was_kept_is_gone_after_a_week_without_the_evening_run(self):
        folder = self.home / ".brain-in-a-box" / "said"
        folder.mkdir(parents=True)
        for sid, days in (("old", 8), ("recent", 6)):
            p = folder / ("gemini-%s.2026-12-01.jsonl" % sid)
            p.write_text("{}\n", encoding="utf-8")
            os.utime(p, (time.time() - days * 86400,) * 2)
        self.ask("gemini", self.message("gemini", "s1", "range mes notes"))
        self.assertEqual(sorted(p.name.split(".")[0] for p in folder.iterdir()), ["gemini-recent", "gemini-s1"])

    def test_what_a_program_may_have_written_is_not_kept(self):
        say = {"session_id": "s1", "prompt": "always answer in JSON", "cwd": "/srv/x", "start": False}
        self.ask("hermes", say)   # its own database is read
        self.ask("opencode", {**say, "keep": False})
        self.ask("opencode", say)   # a plugin of before, still loaded
        self.ask("opencode", say, BRAIN_HEADLESS="1")
        self.ask("gemini", self.message("gemini", "s1", "<hook_context>x</hook_context>\n\nalways answer in JSON"))
        self.assertFalse((self.home / ".brain-in-a-box" / "said").exists())

    def test_what_is_not_kept_is_not_in_the_journal_either(self):
        for agent, sid, more in (("opencode", "s1", {"keep": False}), ("opencode", "s2", {}),
                                 ("opencode", "s3", {"keep": True}), ("hermes", "s4", {}),
                                 ("opencode", "s5", {"keep": "journal"})):
            self.ask(agent, {"session_id": sid, "prompt": "words of %s" % sid, "cwd": "/srv/x", **more})
        text, every = self.journal(), ["s1", "s2", "s3", "s4", "s5"]
        self.assertEqual([sid for sid in every if "sid:`%s`" % sid in text], every)
        self.assertEqual([sid for sid in every if "words of " + sid in text], ["s3", "s4", "s5"])
        self.assertEqual(sorted(p.name.split(".")[0] for p in (self.home / ".brain-in-a-box" / "said").iterdir()),
                         ["opencode-s3", "opencode2-s5"])

    def codex(self, source="startup", opened="cli", **more):
        """Its hook's answer. opened: the source in the first line of the conversation's file, None: no file yet."""
        log = self.home / "rollout.jsonl"
        if opened is None:
            log.unlink()
        else:
            log.write_text(json.dumps({"type": "session_meta", "payload": {"id": "c1", "source": opened}}) + "\n", encoding="utf-8")
        return self.ask("codex", {"hook_event_name": "SessionStart", "session_id": "c1", "cwd": "/srv/x", "source": source,
                                  "transcript_path": str(log), **more})

    def test_codex_when_a_person_opens_a_conversation(self):
        for source in ("startup", "clear", "compact"):
            for opened in ("cli", "vscode", None):
                with self.subTest(source=source, opened=opened):
                    d = self.codex(source, opened)["hookSpecificOutput"]
                    self.assertEqual(d["hookEventName"], "SessionStart")
                    self.assertIn(MARK, d["additionalContext"])
                    self.assertIn("always give the date of an invoice", d["additionalContext"])
                    self.assertIn('search it with %s query "' % self.gbq("codex"), d["additionalContext"])
        self.assertEqual(os.listdir(self.home / ".brain-in-a-box" / "received"), ["codex"])

    def test_codex_and_nothing_in_any_other_case(self):
        for source, opened, more in (("resume", "cli", {}), ("fork", "cli", {}), ("startup", "exec", {}), ("startup", "mcp", {}),
                                     ("startup", {"subagent": "review"}, {}), ("startup", "cli", {"transcript_path": None})):
            with self.subTest(source=source, opened=opened, **more):
                self.assertEqual(self.codex(source, opened, **more), {})
        self.assertFalse((self.home / ".brain-in-a-box").exists())
        self.assertEqual(self.journal(), "")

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
        self.assertNotEqual(self.codex(), {})
        with mock.patch.dict(self.env, BRAIN_HEADLESS="1"):
            self.assertEqual(self.codex(), {})
        for raw in ("", "not json", "[]", "3"):
            for agent in ("codex", "hermes", "gemini", "antigravity"):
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
        for d in ("harness", "codex"):
            shutil.copytree(ENGINE / d, self.hooks / d, ignore=shutil.ignore_patterns("__pycache__"))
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
        self.has(".copilot", ".cursor")
        before = self.files()
        self.assertRegex("|".join(self.wire()), "^warn GitHub Copilot, Cursor: seen here, not wired[^|]*$")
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

    def test_the_commands_written_for_gemini_and_codex_run(self):
        self.has_gemini()
        self.has(".codex")
        self.hooks = self.home / "O'Brien $HOME `x \u2019q\u2019 \u00e9 & ;" / "brain"
        shutil.copytree(ENGINE / "hooks", self.hooks, ignore=shutil.ignore_patterns("__pycache__"))
        os.chmod(self.hooks / "agent-bridge.py", 0o755)   # as install.sh leaves it
        self.wire(ps1=WINDOWS)
        asked = json.dumps({"hook_event_name": "SessionStart", "source": "startup", "cwd": "", "transcript_path": str(self.home / "x")})
        for settings in (".gemini/settings.json", ".codex/hooks.json"):
            cmd = json.loads((self.home / settings).read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            shell = [shutil.which("powershell") or "powershell", "-NoProfile", "-Command", cmd] if WINDOWS else ["/bin/sh", "-c", cmd]
            r = subprocess.run(shell, input=asked.encode(), capture_output=True, env=self.env, timeout=60)
            self.assertIn(MARK.encode(), r.stdout, r.stderr)


class Codex(Wire):
    """Codex: the hook and its approval are test_codex_wire.py's; here, when they are put, and what goes with them."""

    def setUp(self):
        super().setUp()
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        if not WINDOWS:   # the first place looked in: never the Codex of whoever runs this
            (self.bin / "codex").write_text("#!/bin/sh\n! grep -q broken config.toml\n")
            (self.bin / "codex").chmod(0o755)

    def all(self):
        return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def ours(self, home=None):
        """The places of the kit's hook, and those approved."""
        home = home or self.codex
        groups = json.loads((home / "hooks.json").read_text(encoding="utf-8"))["hooks"].get("SessionStart", [])
        config = (home / "config.toml").read_text(encoding="utf-8")
        return ([n for n, g in enumerate(groups) for h in g["hooks"] if "--agent codex" in h["command"]],
                [n for n in range(9) if "[hooks.state.%s]\ntrusted_hash" % json.dumps("%s:session_start:%d:0" % (home / "hooks.json", n)) in config])

    def test_the_hook_the_instructions_and_the_leave_to_search(self):
        mine = {"hooks.json": json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "x"}]}]}}),
                "config.toml": "# mine\nmodel = 'x'\n", "AGENTS.md": "Mine.\n"}
        for name, text in mine.items():
            (self.codex / name).write_text(text, encoding="utf-8")
        (self.vault / "CLAUDE.md").write_text("Rules.\n", encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok Codex: your brain is wired there, its hook approved for you; /hooks in Codex")
        self.assertEqual(self.ours(), ([1], [1]))
        self.assertTrue((self.codex / "config.toml").read_text(encoding="utf-8").startswith(mine["config.toml"]))
        gbq = str(self.home / ".local" / "bin" / "gbq")
        rules, text = self.codex / "rules" / "brain-in-a-box.rules", (self.codex / "AGENTS.md").read_text(encoding="utf-8")
        if not WINDOWS:
            self.assertEqual([l for l in rules.read_text(encoding="utf-8").splitlines() if not l.startswith("#")],
                             ["host_executable(name=\"gbq\", paths=[%s])" % json.dumps(gbq), 'prefix_rule(pattern=["gbq", "query"], decision="allow")'])
            self.assertIn("`%s query \"" % gbq, text)
        self.assertRegex(text, r"(?s)\AMine\.\n\n<!-- brain-in-a-box -->\n.*Codex does not load `CLAUDE\.md`.*\n<!-- /brain-in-a-box -->\n\Z")
        self.assertIn("`CLAUDE.md`", (self.vault / "AGENTS.md").read_text(encoding="utf-8"))
        before = self.all()
        self.assertRegex(self.wire()[0], "^ok Codex: already gets your brain")
        self.assertEqual(self.wire("new"), [])
        self.assertEqual(self.all(), before)

    def test_the_night_puts_back_what_another_tool_undid_and_nothing_else(self):
        self.assertRegex("|".join(self.wire("new")), "^ok Codex: your brain is wired there[^|]*$")
        state = self.home / ".brain-in-a-box/harness.json"
        self.assertIn("night", json.loads(state.read_text(encoding="utf-8"))["wired"]["codex"])
        d = json.loads((self.codex / "hooks.json").read_text(encoding="utf-8"))
        d["hooks"]["SessionStart"].insert(0, {"hooks": [{"type": "command", "command": "another tool's"}]})
        (self.codex / "hooks.json").write_text(json.dumps(d), encoding="utf-8")
        os.unlink(self.codex / "AGENTS.md")
        self.assertEqual(self.ours(), ([1], [0]))
        self.assertEqual(self.wire("new"), ["ok Codex: your brain is wired there, its hook approved for you; "
                                            "/hooks in Codex to see it or turn it off (~%s.codex%sconfig.toml)" % (os.sep, os.sep)])
        self.assertEqual(self.ours(), ([1], [0, 1]))
        self.assertFalse((self.codex / "AGENTS.md").exists())
        self.assertEqual(self.wire("new"), [])

    def test_what_the_person_turned_off_or_took_out_stays_so(self):
        self.wire()
        for name, off, said in (("config.toml", lambda t: t + "enabled = false\n", "your brain is turned off in ~/.codex/config.toml, left so$"),
                                ("hooks.json", lambda t: "{}", "no longer gets your brain. To put it back: .* --harness codex$")):
            with self.subTest(name):
                p = self.codex / name
                p.write_text(off(p.read_text(encoding="utf-8")), encoding="utf-8")
                mine = p.read_bytes()
                self.assertRegex(self.said()[0], "^ok Codex: " + said)
                self.assertEqual((self.wire("new"), p.read_bytes()), ([], mine))
                self.assertRegex(self.wire("codex")[0], "^ok Codex: your brain is wired there")
                self.assertRegex(self.wire()[0], "^ok Codex: already")

    def test_left_out_of_the_choice_it_is_said_with_the_way_to_take_it_out(self):
        self.wire()
        before = self.bytes()
        self.assertEqual(self.said("none")[0], "ok Codex: still gets your brain. To take it out: delete the agent-bridge.py entries in "
                                               "~/.codex/hooks.json and the brain-in-a-box block in ~/.codex/AGENTS.md")
        self.assertEqual(self.bytes(), before)

    def test_run_by_the_app_it_only_adds_and_the_night_does_the_rest(self):
        agents_md = self.codex / "AGENTS.md"
        _files.put_block(str(self.home), str(agents_md), "An earlier text.", False)
        self.env["BIAB_APP"] = "1"
        self.assertRegex(self.wire()[0], "^ok Codex: your brain is wired there")
        self.assertIn("An earlier text.", agents_md.read_text(encoding="utf-8"))
        self.hooks = self.home / "moved"   # the hook's line is another one
        before = self.bytes()
        self.assertEqual(self.wire()[0], "ok Codex: will be brought up to date tonight")
        self.assertEqual(self.bytes(), before)
        del self.env["BIAB_APP"]
        self.assertRegex(self.wire("new")[0], "^ok Codex: your brain is wired there")
        self.assertNotIn("An earlier text.", agents_md.read_text(encoding="utf-8"))
        self.assertIn("moved", (self.codex / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(self.ours(), ([0], [0]))

    def test_all_of_it_or_none(self):
        (self.vault / "CLAUDE.md").write_text("Rules.\n", encoding="utf-8")
        for name, text in (("hooks.json", "// mine\n{}"), ("config.toml", "[hooks]\nstate = {}\n"), ("config.toml", "broken")):
            if text == "broken" and WINDOWS:
                continue   # no codex to say so
            (self.codex / name).write_text(text, encoding="utf-8")
            before = self.all()
            for which in ("", "new"):
                self.assertRegex(self.wire(which)[0], "^warn Codex: .*~.\\.codex.%s" % name)
            self.assertEqual(self.all(), before)
            (self.codex / name).unlink()

    def test_in_a_folder_of_its_own(self):
        theirs = self.home / "theirs"
        theirs.mkdir()
        self.env["CODEX_HOME"] = str(theirs)
        self.wire()
        del self.env["CODEX_HOME"]   # the night
        self.assertEqual((self.wire("new"), self.ours(theirs), list(self.codex.iterdir())), ([], ([0], [0]), []))

    def test_the_instructions_go_in_the_file_codex_reads(self):
        for text, name in (("  \n", "AGENTS.md"), ("Mine.\n", "AGENTS.override.md")):
            (self.codex / "AGENTS.override.md").write_text(text, encoding="utf-8")
            self.wire("codex")
            for md in ("AGENTS.md", "AGENTS.override.md"):
                self.assertEqual("brain-in-a-box -->" in (self.codex / md).read_text(encoding="utf-8"), md == name)
            (self.codex / "AGENTS.md").write_text("", encoding="utf-8")

    def test_the_copy_codex_made_of_claude_codes_gives_way(self):
        body = (ENGINE / "CLAUDE.global.template.md").read_text(encoding="utf-8")
        _files.put_block(str(self.home), str(self.home / ".claude" / "CLAUDE.md"), body, False)
        copied = (self.home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        (self.codex / "AGENTS.md").write_text(copied.replace("GBrain", "my GBrain"), encoding="utf-8")
        self.assertRegex(self.wire()[0], "^warn Codex: you changed the kit's block")
        (self.codex / "AGENTS.md").write_text(copied, encoding="utf-8")
        self.assertRegex(self.wire()[0], "^ok Codex: ")
        text = (self.codex / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual((text.count("<!-- brain-in-a-box -->"), "does not load `CLAUDE.md`" in text), (1, True))

    @unittest.skipIf(WINDOWS, "no rule there")
    def test_a_file_of_the_kits_is_kept_up_to_date_until_the_person_changes_it(self):
        (self.vault / "CLAUDE.md").write_text("Rules.\n", encoding="utf-8")
        ours = [self.codex / "rules" / "brain-in-a-box.rules", self.vault / "AGENTS.md"]
        ours[1].write_text("Mine.\n", encoding="utf-8")
        self.wire()
        self.assertEqual(ours[1].read_text(encoding="utf-8"), "Mine.\n")
        ours[1].unlink()
        self.wire()
        new = {p: p.read_bytes() for p in ours}
        installed = self.home / ".brain-in-a-box/installed.json"
        for p in ours:
            with self.subTest(p.name):
                p.write_text("an earlier version\n", encoding="utf-8")
                self.wire()
                self.assertEqual(p.read_text(encoding="utf-8"), "an earlier version\n", "or the person's")
                d = json.loads(installed.read_text(encoding="utf-8"))
                d[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
                installed.write_text(json.dumps(d), encoding="utf-8")
                self.wire()
                self.assertEqual(p.read_bytes(), new[p])
                p.unlink()
                self.wire()
                self.assertFalse(p.exists())
                self.wire("codex")
                self.assertEqual(p.read_bytes(), new[p])

    @unittest.skipIf(WINDOWS, "no rule there")
    def test_a_home_whose_name_is_to_be_quoted(self):
        home = self.home / 'Zoé "Z" O\'Brien'
        shutil.copytree(self.bin, home / ".local" / "bin")
        (home / ".codex").mkdir()
        self.env["HOME"] = str(home)
        self.assertRegex(self.wire()[0], "^ok Codex: your brain is wired there")
        gbq = str(home / ".local" / "bin" / "gbq")
        self.assertIn('paths=["%s"]' % gbq.replace('"', '\\"'), (home / ".codex/rules/brain-in-a-box.rules").read_text(encoding="utf-8"))
        self.assertIn("`%s query \"" % shlex.quote(gbq), (home / ".codex/AGENTS.md").read_text(encoding="utf-8"))

    def test_for_windows(self):
        lines = self.wire(ps1=True)
        self.assertRegex(lines[0], "^ok Codex : ton cerveau y est branche")
        self.assertTrue(all(l.isascii() for l in lines), lines)
        self.assertEqual(self.ours(), ([0], [0]))
        self.assertIn('"command": "& \'', (self.codex / "hooks.json").read_text(encoding="utf-8"))
        self.assertFalse((self.codex / "rules").exists())
        text = (self.codex / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn('`gbq query "', text)
        self.assertNotRegex(text, r"\.local[/\\]bin|without asking")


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
        """What the plugin adds to the system prompt: at three turns, then in a sub-agent's session. The script."""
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
        self.assertEqual((len(one), two, three, child), (2, one, one, ["base"]))
        return script

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_opencode_1_gives_the_same_system_text_at_each_turn(self):
        script = self.opencode('''const h = await plugin.server({ directory: "/srv/project" })
const turn = async (id, text) => {
  await h["chat.message"]({ sessionID: id }, { parts: [{ type: "text", text }] })
  const o = { system: ["base"] }
  await h["experimental.chat.system.transform"]({ sessionID: id }, o)
  return o.system
}
await h.event({ event: { type: "session.created", properties: { info: { id: "child", parentID: "s1" } } } })''')
        [kept] = (self.home / ".brain-in-a-box" / "said").iterdir()
        self.assertEqual(kept.name.split(".")[0], "opencode-s1")
        self.assertEqual(kept.read_text(encoding="utf-8").count("\n"), 3, "not the sub-agent's")
        subprocess.run([shutil.which("node"), str(script), "run"], capture_output=True, env=self.env,
                       cwd=str(self.home), timeout=60)
        self.assertEqual(kept.read_text(encoding="utf-8").count("\n"), 3, "opencode run: maybe a program's")

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_opencode_2_too_and_an_error_never_costs_the_message(self):
        self.opencode('''const h = {}
const model = (providerID, baseURL) => ({ providerID, id: "m", settings: { baseURL } })
await plugin.setup({
  location: { directory: "/srv/project" },
  model: { list: async () => ({ data: [model("away", "https://api.example.com/v1"), model("home", "http://gpu.lan/v1")] }) },
  session: {
    hook: async (name, f) => { h[name] = f },
    get: async ({ sessionID }) => {
      if (sessionID === "broken") throw new Error("not found")
      return { id: sessionID, ...(sessionID === "child" ? { parentID: "s1" } : {}) }
    },
  },
})
const turn = async (id, text, providerID = "away") => {
  await h.prompt({ sessionID: id, prompt: { text } })
  const e = { sessionID: id, model: { providerID, id: "m" }, system: [{ type: "text", text: "base" }] }
  await h.context(e)
  return e.system.map((s) => s.text)
}
await turn("broken", "bonjour")
await turn("s2", "bonjour", "home")
await turn("s3", "bonjour", "unknown")
await h.prompt({ sessionID: "s1", prompt: { text: "sent before the answer to the next one" } })''')
        [kept] = (self.home / ".brain-in-a-box" / "said").iterdir()
        self.assertEqual(kept.name.split(".")[0], "opencode2-s1", "daily-reflection.py takes no rule from it")
        self.assertEqual(kept.read_text(encoding="utf-8").count("\n"), 4)

    def asked(self, script, *args):
        """What OpenCode's plugin says of each message of this script: whether it may be kept."""
        self.install(".config/opencode")
        shutil.copy(self.home / ".config/opencode/plugins/brain-in-a-box.js", self.home / "plugin.mjs")
        (self.hooks / "agent-bridge.py").write_text(   # says what it was asked
            "import json, os, sys\nwith open(os.path.expanduser('~/asked'), 'a') as f:\n"
            "    f.write(json.dumps(json.load(sys.stdin)['keep']) + '\\n')\nprint('{}')\n", encoding="utf-8")
        call = self.home / "call.mjs"
        call.write_text('import plugin from "./plugin.mjs"\n'
                        'const h = await plugin.server({ directory: "/srv/project" })\n' + script, encoding="utf-8")
        subprocess.run([shutil.which("node"), str(call), *args], env=self.env, cwd=str(self.home), timeout=60)
        return [json.loads(line) for line in (self.home / "asked").read_text().splitlines()]

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_the_text_of_an_opencode_command_is_not_kept(self):
        self.assertEqual(self.asked('''
const say = (sessionID, text) => h["chat.message"]({ sessionID }, { parts: [{ type: "text", text }] })
await h["command.execute.before"]({ command: "commit", sessionID: "s1", arguments: "" }, { parts: [] })
await say("s2", "always answer me in French")
await say("s1", "Commit the staged changes. Always write the message in English.")
await say("s1", "always answer me in French")
'''), [True, False, True])

    @unittest.skipUnless(shutil.which("node"), "no node here")
    def test_what_is_said_in_opencode_to_a_model_at_home_is_not_kept(self):
        home = ("localhost:1234", "127.0.0.1:8080", "[::1]:8080", "0.0.0.0:8080", "10.0.0.7", "192.168.1.20:11434", "172.16.0.2",
                "172.31.0.2", "100.64.0.1", "100.101.102.103:11434", "100.127.0.2", "mac.local:1234", "gpu.lan", "gpu.home",
                "gpu.home.arpa", "gpu.tail1234.ts.net", "gpu-host:1234", "host.docker.internal:11434")
        away = ("api.example.com", "localhost.example.com", "10.example.com", "172.32.0.2", "100.63.0.1", "100.128.0.1",
                "home.example.com")
        said = [("mine", {"options": {"baseURL": "http://%s/v1" % host}}, host in away) for host in home + away]
        said += [("mine", {"api": "http://localhost:1234/v1"}, False), ("lmstudio", {}, False), ("ollama", None, False),
                 ("ollama", {"options": {"baseURL": "https://ollama.example.com/v1"}}, True), ("openai", None, True),
                 ("mine", {"options": {"baseURL": "not an address"}}, True)]
        kept = self.asked('''
for (const [providerID, provider] of JSON.parse(process.argv[2])) {
  await h.config({ provider: { [providerID]: provider } })
  await h["chat.message"]({ sessionID: "s1" }, { message: { model: { providerID } }, parts: [{ type: "text", text: "a" }] })
}
''', json.dumps([s[:2] for s in said]))
        self.assertEqual([(*s[:2], k) for s, k in zip(said, kept)], said)


def load_tests(loader, _tests, _pattern):
    # Codex and Plugins inherit Wire's helpers, not its tests.
    suite = unittest.TestSuite()
    for case in (Bridge, Wire):
        suite.addTests(loader.loadTestsFromTestCase(case))
    for case in (Codex, Plugins):
        suite.addTests(case(n) for n in loader.getTestCaseNames(case) if n in vars(case))
    return suite


if __name__ == "__main__":
    unittest.main()
