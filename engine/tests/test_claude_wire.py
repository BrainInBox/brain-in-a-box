"""Claude Code's hooks and the kit's block in ~/.claude/CLAUDE.md (engine/claude/wire.py, engine/hooks/_files.py):
put in place, brought up to date, and what the person took out or changed left as they want it.

    python3 -I -m unittest discover -s engine/tests -v
"""
import hashlib
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
WIRE = ENGINE / "claude" / "wire.py"
PAST = Path(__file__).resolve().parent / "fixtures" / "claude-md"   # the block's text in the kits of May and October 2026
START, END = "<!-- brain-in-a-box -->", "<!-- /brain-in-a-box -->"
NAMES = ["correction-detector.py", "session-recap.py", "gbrain-update-check.py", "controle-sessionstart.py"]
RETIRED = ["session-logger.py", "session-indexer.py"]   # what earlier kits wired too
WINDOWS = os.name == "nt"
# What the person is told to type: this copy's installer, or with --ps1 the official line.
AGAIN = (shlex.quote(str(ENGINE.parent / "install.sh")),
         "irm https://raw.githubusercontent.com/BrainInBox/brain-in-a-box/master/install.ps1 | iex")
PUT_BACK = (AGAIN[0] + " --agents claude)", "$env:BIAB_AGENTS='claude'; " + AGAIN[1] + ")")


class Home(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve() / "a home"
        self.hooks = self.home / ".claude" / "hooks" / "brain"
        self.hooks.mkdir(parents=True)
        for n in NAMES:
            (self.hooks / n).write_text("", encoding="utf-8")
        self.settings = self.home / ".claude" / "settings.json"
        self.md = self.home / ".claude" / "CLAUDE.md"
        self.manifest = self.home / ".brain-in-a-box" / "installed.json"
        self.pending = self.home / ".brain-in-a-box" / "pending" / "CLAUDE.md"
        self.env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "TEMP", "TMP", "TMPDIR")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home))

    def wire(self, *args, code=0):
        r = subprocess.run([sys.executable, "-I", str(WIRE), *args], capture_output=True, env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (code, b""), r.stdout)
        return r.stdout.decode("utf-8").replace("\r\n", "\n").strip()

    def install(self, named=False, ps1=False):
        """What an installer does. named: --agents names Claude, so nothing is left out."""
        head = ["--ps1", sys.executable] if ps1 else []
        had = self.wire(*head, "before")
        had = "" if named else had
        return self.wire(*head, "settings", had).splitlines() + self.wire(*head, "block", had).splitlines()

    def wired(self):
        """The kit's hooks in settings.json, in order, by event."""
        d = json.loads(self.settings.read_text(encoding="utf-8"))
        return [(e, os.path.basename((h.get("args") or shlex.split(h["command"]))[0].replace("\\", "/")))
                for e, groups in d["hooks"].items() for g in groups for h in g["hooks"] if "brain" in json.dumps(h)]

    def change(self, function):
        d = json.loads(self.settings.read_text(encoding="utf-8"))
        function(d)
        self.settings.write_text(json.dumps(d), encoding="utf-8")

    def without(self, *names):
        def out(d):
            for groups in d["hooks"].values():
                for g in groups:
                    g["hooks"] = [h for h in g["hooks"] if not any(n in json.dumps(h) for n in names)]
        self.change(out)

    def everything(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}


class Hooks(Home):
    def test_all_wired_then_a_second_run_changes_nothing(self):
        for ps1 in (False, True):
            with self.subTest(ps1=ps1):
                self.install(ps1=ps1)
                self.assertEqual(sorted(n for _, n in self.wired()), sorted(NAMES))
                before = self.everything()
                said = self.install(ps1=ps1)
                self.assertEqual(self.everything(), before)
                self.assertFalse([l for l in said if not l.startswith("ok ")], said)
                self.settings.unlink()

    def test_what_is_there_already_stays_in_place(self):
        mine = {"model": "opus", "hooks": {"Stop": [{"matcher": "x", "hooks": [{"type": "command", "command": "mine"}]}],
                                           "PreToolUse": [{"hooks": [{"type": "command", "command": "guard"}]}]}}
        self.settings.write_text("\ufeff" + json.dumps(mine), encoding="utf-8")
        if not WINDOWS:
            self.settings.chmod(0o640)
        self.install()
        d = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual((d["model"], d["hooks"]["PreToolUse"], d["hooks"]["Stop"][0]),
                         ("opus", mine["hooks"]["PreToolUse"], mine["hooks"]["Stop"][0]))
        self.assertEqual(len(list(self.settings.parent.glob("settings.json.bak-*"))), 1)
        if not WINDOWS:
            self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o640)

    def test_a_hook_taken_out_stays_out_and_a_new_install_says_so(self):
        for ps1 in (False, True):
            with self.subTest(ps1=ps1):
                self.install(named=True, ps1=ps1)
                self.without("session-recap.py")
                said = self.install(ps1=ps1)
                self.assertNotIn("session-recap.py", [n for _, n in self.wired()])
                self.assertEqual([l.endswith(PUT_BACK[ps1]) for l in said if "session-recap.py" in l], [True], said)
                self.install(named=True, ps1=ps1)
                self.assertIn("session-recap.py", [n for _, n in self.wired()])

    def test_a_kit_from_before_the_records_is_read_the_same_way(self):
        self.install()
        self.manifest.unlink()
        self.without("session-recap.py", "gbrain-update-check.py")
        (self.hooks / "controle-sessionstart.py").unlink()   # that kit did not have it yet
        self.without("controle-sessionstart.py")
        self.wire("before")   # an install cut short once it had copied the files
        (self.hooks / "controle-sessionstart.py").write_text("", encoding="utf-8")
        said = self.install()
        names = [n for _, n in self.wired()]
        self.assertIn("controle-sessionstart.py", names)
        self.assertNotIn("session-recap.py", names)
        # Windows's kit of then left this one out itself: nobody took it out.
        self.assertIn("gbrain-update-check.py", names)
        self.assertIn("session-recap.py", " ".join(said))

    def test_none_of_them_left_is_a_first_install(self):
        self.install()
        self.without(*NAMES)
        self.install()
        self.assertEqual(sorted(n for _, n in self.wired()), sorted(NAMES))

    def test_hooks_of_another_home_are_not_ours(self):
        self.settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": "/another/home/.claude/hooks/brain/session-recap.py"}]}]}}), encoding="utf-8")
        self.assertEqual(self.wire("before"), "")
        self.install()
        self.assertEqual([n for _, n in self.wired()].count("session-recap.py"), 2)

    def test_a_command_the_person_adapted_is_kept_and_not_doubled(self):
        self.install()
        own = [{"type": "command", "command": "python3.12 '%s'" % (self.hooks / n)} for n in ["session-recap.py"] + RETIRED]
        self.change(lambda d: d["hooks"]["Stop"][0].update(hooks=own))
        self.install()
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["hooks"]["Stop"], [{"matcher": "", "hooks": own}])

    @unittest.skipIf(WINDOWS, "the command line of macOS and Linux")
    def test_the_commands_run_from_a_home_with_a_space_or_an_apostrophe(self):
        for name in ("a home", "d'arc"):
            with self.subTest(name):
                home = self.home.parent / name
                self.env.update(HOME=str(home))
                self.settings = home / ".claude" / "settings.json"
                hook = home / ".claude" / "hooks" / "brain" / "session-recap.py"
                hook.parent.mkdir(parents=True, exist_ok=True)
                hook.write_text("#!/bin/sh\necho ran\n", encoding="utf-8")
                hook.chmod(0o755)
                self.install()
                self.change(lambda d: [h.update(command=str(hook)) for g in d["hooks"]["Stop"] for h in g["hooks"]
                                       if "session-recap" in h["command"]])   # as an older kit wrote it
                self.install()
                before = self.settings.read_bytes()
                self.install()
                self.assertEqual(self.settings.read_bytes(), before)
                said = [subprocess.run(["sh", "-c", h["command"]], capture_output=True, text=True).stdout
                        for g in json.loads(before)["hooks"]["Stop"] for h in g["hooks"] if "session-recap" in h["command"]]
                self.assertEqual(said, ["ran\n"])

    def test_the_kit_s_groups_have_the_matcher_cursor_looks_for(self):
        self.install()
        self.change(lambda d: [g.pop("matcher") for groups in d["hooks"].values() for g in groups])   # an older kit
        self.install()
        groups = [g for groups in json.loads(self.settings.read_text(encoding="utf-8"))["hooks"].values() for g in groups]
        self.assertEqual([g.get("matcher") for g in groups], ["", "", ""])
        self.assertEqual(sorted(n for _, n in self.wired()), sorted(NAMES))

    def test_an_older_kit_run_since_leaves_one_hook_each_and_two_matchers_stay_two(self):
        for ps1 in (False, True):
            with self.subTest(ps1=ps1):
                self.install(ps1=ps1)
                self.change(lambda d: d["hooks"]["SessionStart"][0].update(matcher="startup"))
                self.change(lambda d: d["hooks"]["SessionStart"].append(dict(d["hooks"]["SessionStart"][0], matcher="clear")))
                before = json.loads(self.settings.read_text(encoding="utf-8"))
                self.change(lambda d: d["hooks"]["Stop"].append({"hooks": d["hooks"]["Stop"][0]["hooks"]}))   # as it adds them
                self.install(ps1=ps1)
                self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), before)
                self.settings.unlink()

    def test_the_hooks_nothing_reads_leave_but_the_person_s_own(self):
        for ps1 in (False, True):
            with self.subTest(ps1=ps1):
                def entry(name):
                    path = str(self.hooks / name)
                    return {"type": "command", "command": sys.executable, "args": [path]} if ps1 else \
                        {"type": "command", "command": shlex.quote(path)}
                mine = {"type": "command", "command": "mine"}
                older = {"hooks": {"Stop": [{"matcher": "", "hooks": [mine] + [entry(n) for n in RETIRED + ["session-recap.py"]]},
                                            {"matcher": "x", "hooks": [entry(RETIRED[0])]}]}}
                left = [{"matcher": "", "hooks": [mine, entry("session-recap.py")]}]
                kits, own = b"the kit's\n", b"the person's\n"
                put = hashlib.sha256(kits).hexdigest()
                # The file there, what the installer noted of it: gone, as the kit put it, changed since, kept
                # by the installer because the kit never wrote it.
                for there, noted, after in ((None, put, left), (kits, put, left),
                                            (own, put, older["hooks"]["Stop"]), (own, None, older["hooks"]["Stop"])):
                    with self.subTest(there=there, noted=noted):
                        for n in RETIRED if there else ():
                            (self.hooks / n).write_bytes(there)
                        self.manifest.parent.mkdir(exist_ok=True)
                        self.manifest.write_text(json.dumps({str(self.hooks / n): noted for n in RETIRED if noted}), encoding="utf-8")
                        self.settings.write_text(json.dumps(older), encoding="utf-8")
                        for _ in range(2):
                            self.install(ps1=ps1)
                            self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["hooks"]["Stop"], after)
                for n in RETIRED:
                    (self.hooks / n).unlink()

    def test_another_claude_folder_is_said_and_orca_s_is_not(self):
        said = lambda: [l for l in self.install() if "CLAUDE_CONFIG_DIR" in l]
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / "elsewhere")
        self.assertEqual([l[:5] for l in said()], ["warn "])
        self.env["ORCA_CLAUDE_CONFIG_DIR"] = self.env["CLAUDE_CONFIG_DIR"]
        self.assertEqual(said(), [])
        self.env.update(CLAUDE_CONFIG_DIR=str(self.home / ".claude"), ORCA_CLAUDE_CONFIG_DIR="")
        self.assertEqual(said(), [])

    def test_windows_gets_one_entry_each_with_the_python_of_the_day(self):
        old = str(self.hooks / "session-recap.py")
        self.settings.write_text(json.dumps({"hooks": {"Stop": [
            {"matcher": "", "hooks": [{"type": "command", "command": '"C:/old/python.exe" "%s"' % old, "shell": "bash"}]},
            {"matcher": "", "hooks": [{"type": "command", "command": "C:/older/python.exe", "args": [old]}]}]}}), encoding="utf-8")
        self.install(named=True, ps1=True)
        d = json.loads(self.settings.read_text(encoding="utf-8"))
        mine = [h for g in d["hooks"]["Stop"] for h in g["hooks"] if "session-recap" in json.dumps(h)]
        self.assertEqual(mine, [{"type": "command", "command": sys.executable, "args": [old]}])

    def test_a_settings_file_that_does_not_parse_stops_there_untouched(self):
        for text, where in (('{"a": 1,}', "line 1, column"), ("[]", "not a settings object"), ('{"hooks": []}', "not a settings object"),
                            ('{"hooks": {"Stop": {}}}', '"Stop"'), ('{"permissions": []}', '"permissions"'),
                            ('{"permissions": {"allow": "Read"}}', '"permissions"'), ('{"permissions": {"deny": [1]}}', '"permissions"')):
            with self.subTest(text):
                self.settings.write_text(text, encoding="utf-8")
                for args in (("before",), ("settings", "")):
                    said = self.wire(*args, code=1)
                    self.assertTrue(where in said and said.endswith(" run " + AGAIN[0]), said)
                said = self.wire("--ps1", sys.executable, "settings", code=1)
                self.assertTrue("NON cables" in said and said.endswith(" lance " + AGAIN[1]), said)
                self.assertEqual(self.settings.read_text(encoding="utf-8"), text)
        self.assertFalse(self.manifest.exists())


class Reading(Home):
    """What Claude Code may do with the notes without asking."""
    SEARCH = ["Bash(gbq query:*)", "Bash(~/.local/bin/gbq query:*)"]

    def setUp(self):
        super().setUp()
        self.brain = self.home / "Documents" / "Brain"
        (self.brain / "Profile").mkdir(parents=True)

    def allowed(self):
        return json.loads(self.settings.read_text(encoding="utf-8")).get("permissions", {}).get("allow", [])

    @staticmethod
    def whole(folder):
        path = folder.as_posix()
        return "Read(/%s/**)" % ("/" + path[0].lower() + path[2:] if WINDOWS else path)

    def test_reading_and_searching_once_and_nothing_that_writes(self):
        for ps1 in (False, True):
            with self.subTest(ps1=ps1):
                self.settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"], "defaultMode": "plan"}}), encoding="utf-8")
                for _ in range(3):
                    said = self.install(ps1=ps1)
                    self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["permissions"],
                                     {"allow": ["Bash(ls:*)", self.whole(self.brain)] + self.SEARCH, "defaultMode": "plan"})
                    self.assertEqual(len([l for l in said if "/permissions" in l]), 1, said)

    def test_what_the_person_took_out_stays_out(self):
        self.install()
        self.change(lambda d: d["permissions"]["allow"].remove(self.SEARCH[0]))
        for _ in range(2):
            said = self.install()
            self.assertEqual(self.allowed(), [self.whole(self.brain), self.SEARCH[1]])
            self.assertEqual([l.endswith(PUT_BACK[0]) for l in said if self.SEARCH[0] in l], [True], said)
        self.install(named=True)
        self.assertIn(self.SEARCH[0], self.allowed())

    def test_an_install_from_before_gets_it_too(self):
        self.install()
        self.change(lambda d: d.pop("permissions"))
        known = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.manifest.write_text(json.dumps({k: v for k, v in known.items() if "(" not in k.split("#")[-1]}), encoding="utf-8")
        self.install()
        self.assertEqual(self.allowed(), [self.whole(self.brain)] + self.SEARCH)

    def test_the_app_s_install_leaves_it_to_the_next_update(self):
        self.env["BIAB_APP"] = "1"
        self.install()
        self.assertEqual(list(json.loads(self.settings.read_text(encoding="utf-8"))), ["hooks"])
        del self.env["BIAB_APP"]
        self.install()
        self.assertEqual(self.allowed(), [self.whole(self.brain)] + self.SEARCH)

    def test_the_person_s_own_rules_about_the_brain_are_enough(self):
        for own in ({"deny": ["Read(~/Documents/Brain/Private/**)"]}, {"ask": ["Bash(gbq:*)"]}):
            with self.subTest(own):
                self.settings.write_text(json.dumps({"permissions": own}), encoding="utf-8")
                said = self.install()
                self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["permissions"], own)
                self.assertFalse([l for l in said if "/permissions" in l], said)

    def test_each_folder_a_session_may_name_never_the_home_itself(self):
        away = self.home.parent / "away"
        (away / "Profile").mkdir(parents=True)
        (self.home / "Profile").mkdir()
        here = self.whole(self.brain)
        for chosen, reads in ((str(away), [self.whole(away), here]), ("~/Documents/Brain", [here]), ("~", [here]),
                              (str(self.brain).lower() if WINDOWS else str(self.brain), [here])):
            with self.subTest(chosen):
                self.env["BRAIN_DIR"] = chosen
                self.install(named=True)
                self.assertEqual(self.allowed(), reads + self.SEARCH)
                self.settings.unlink()
        del self.env["BRAIN_DIR"]
        (self.brain / "Profile").rmdir()
        said = self.install(named=True)
        self.assertEqual((self.allowed(), [l for l in said if "/permissions" in l]), ([], []))
        if not WINDOWS:   # a link needs a right there
            self.brain.rmdir()
            self.brain.symlink_to(away)
            self.install(named=True)
            self.assertEqual(self.allowed(), [here, self.whole(away)] + self.SEARCH)


class Block(Home):
    def setUp(self):
        super().setUp()
        template = (ENGINE / "CLAUDE.global.template.md").read_text(encoding="utf-8")
        self.now = "%s\n%s\n%s" % (START, template.strip("\n"), END)

    def put(self, text, crlf=False):
        self.md.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    def get(self):
        return self.md.read_bytes().decode("utf-8")

    def block(self, had="CLAUDE.md"):
        return self.wire("block", had)

    def test_added_between_two_markers_after_what_is_there(self):
        self.block("")
        self.assertEqual(self.get(), self.now + "\n")
        for own in ("# Mine\n", "# Mine, no line end"):
            self.put(own)
            self.assertTrue(self.block("").startswith("ok "))
            self.assertEqual(self.get().rstrip("\n"), own + ("\n" if own.endswith("\n") else "\n\n") + self.now)

    def test_a_block_as_any_kit_wrote_it_is_replaced_and_nothing_around_it(self):
        for name in ("2026-05.txt", "2026-10.txt"):
            old = (PAST / name).read_text(encoding="utf-8")
            for text, crlf in ((old, False), (old, True), (old.replace("{{NAME}}", "Zoé (she/her)"), False)):
                with self.subTest(name, crlf=crlf, title=text[:60]):
                    before, after = "# Mine\nkeep  \n", "\n## Added below, mine too\nlast line"
                    self.put("%s\n%s\n%s%s" % (before, START, text, after), crlf)
                    self.assertTrue(self.block().startswith("ok "))
                    want = "%s\n%s%s%s" % (before, self.now, text[len(text.rstrip("\n")):], after)
                    self.assertEqual(self.get(), want.replace("\n", "\r\n") if crlf else want)
                    saved = [p.read_bytes() for p in (self.home / ".brain-in-a-box" / "backups").glob("*/CLAUDE.md")]
                    self.assertTrue(saved)
                    again = self.md.read_bytes()
                    self.block()
                    self.assertEqual(self.md.read_bytes(), again)

    def test_a_block_the_person_changed_is_kept_and_the_new_one_waits(self):
        old = (PAST / "2026-10.txt").read_text(encoding="utf-8")
        mine = "%s\n%s" % (START, old.replace("Security first", "Speed first"))
        self.put(mine)
        self.assertTrue(self.block().startswith("warn "))
        self.assertEqual((self.get(), self.pending.read_text(encoding="utf-8")), (mine, self.now + "\n"))
        changed = self.now.replace(START + "\n", START + "\na line of mine\n") + "\n"
        self.put(changed)
        self.assertTrue(self.block().startswith("warn "))
        self.assertEqual(self.get(), changed)

    def test_the_last_version_s_block_gives_way_to_the_next(self):
        body = "one\ntwo"
        sys.path.insert(0, str(ENGINE / "hooks"))
        import _files
        home = str(self.home)
        self.assertEqual(_files.put_block(home, str(self.md), body, False), "added")
        self.assertEqual(_files.put_block(home, str(self.md), body, True), "unchanged")
        self.put(self.get() + "mine\n")
        self.assertEqual(_files.put_block(home, str(self.md), "three", True), "updated")
        self.assertEqual(self.get(), "%s\nthree\n%s\nmine\n" % (START, END))

    def test_on_windows_gbq_goes_by_its_name_and_an_earlier_block_follows_unless_the_person_changed_it(self):
        there = self.now.replace("~/.local/bin/", "")
        self.assertIn('`gbq query "<question>"`', there)
        self.block("")   # as an earlier kit left it there
        self.assertIn("`~/.local/bin/gbq query", self.get())
        changed = self.get().replace(START + "\n", START + "\na line of mine\n")
        for says in ("ok bloc du kit mis a jour", "ok deja present"):
            self.assertRegex(self.wire("--ps1", sys.executable, "block", "CLAUDE.md"), "^" + says)
            self.assertEqual(self.get(), there + "\n")
        self.put(changed)
        self.assertRegex(self.wire("--ps1", sys.executable, "block", "CLAUDE.md"), "^warn ")
        self.assertEqual((self.get(), self.pending.read_text(encoding="utf-8")), (changed, there + "\n"))

    def test_a_block_taken_out_stays_out_until_claude_is_named(self):
        for older in (False, True):   # True: from a kit that kept no record
            with self.subTest(older=older):
                self.install(named=True)
                self.assertIn(START, self.get())
                self.put("# Mine\n")
                if older:
                    self.manifest.unlink()
                for _ in range(2):
                    said = self.install()
                    self.assertEqual(self.get(), "# Mine\n")
                    self.assertEqual([l.endswith(PUT_BACK[0]) for l in said if "block" in l], [True], said)
        self.install(named=True)
        self.assertIn(START, self.get())

    def test_the_app_finds_the_block_and_the_hooks_it_knew_as_they_were(self):
        self.env["BIAB_APP"] = "1"
        self.put("# Mine\n")
        self.install()
        self.assertEqual(self.get(), "# Mine\n\n%s\n" % self.now)
        older = "# Mine\n\n%s\n%s" % (START, (PAST / "2026-10.txt").read_text(encoding="utf-8"))
        self.put(older)
        self.without("correction-detector.py")   # the app takes the brain for missing without this one
        self.change(lambda d: d["hooks"]["Stop"][0]["hooks"].append({"type": "command", "command": shlex.quote(str(self.hooks / RETIRED[0]))}))
        self.install()
        self.assertEqual(self.get(), older)
        self.assertEqual(sorted(n for _, n in self.wired()), sorted(NAMES + RETIRED[:1]))

    def test_a_file_that_is_not_utf8_keeps_its_bytes(self):
        self.md.write_bytes(b"caf\xe9\n")
        self.block("")
        self.assertTrue(self.md.read_bytes().startswith(b"caf\xe9\n\n" + START.encode()))

    def test_what_windows_shows_is_ascii(self):
        for had in ("", "CLAUDE.md"):
            self.assertTrue(self.wire("--ps1", sys.executable, "block", had).isascii())
        self.assertTrue(self.wire("--ps1", sys.executable, "settings").isascii())


if __name__ == "__main__":
    unittest.main()
