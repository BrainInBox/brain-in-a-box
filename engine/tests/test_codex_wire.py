"""The kit's hook in Codex's own files (engine/codex/wire.py): what goes in hooks.json and config.toml, what
never does. Codex is not run here: codex-mock is where the real one says what it makes of them.

    python3 -I -m unittest discover -s engine/tests -v
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ENGINE, "hooks"))
spec = importlib.util.spec_from_file_location("codex_wire", os.path.join(ENGINE, "codex", "wire.py"))
wire = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wire)

CMD = "/h/.claude/hooks/brain/agent-bridge.py --agent codex"
KIT = {"type": "command", "command": CMD, "timeout": 30}
MINE = {"type": "command", "command": "echo '[é] }'"}
OLD = ["session-logger.py", "session-indexer.py", "session-recap.py"]
HOOKS = {
    "indented": json.dumps({"hooks": {"Stop": [{"hooks": [MINE]}], "SessionStart": [{"matcher": "startup", "hooks": [MINE]}]}},
                           indent=2, ensure_ascii=False) + "\n",
    "another event, tabs, no end of line": json.dumps({"hooks": {"Stop": [{"hooks": [MINE]}]}, "note": "x"}, indent="\t"),
    "one line": json.dumps({"hooks": {"SessionStart": [{"hooks": [MINE]}], "Stop": []}}),
    "Windows' ends of line": '{\r\n  "hooks": {\r\n    "SessionStart": [\r\n    ]\r\n  }\r\n}\r\n',
    "empty hooks": '{\n  "hooks": {}\n}\n',
    "no hooks": "{}",
}
SETTINGS = {
    "comments, no end of line": "# mine\nmodel = \"x\"   # é\n\n[features]\nhooks = true",
    "Windows' ends of line": "model = 'x'\r\n[tui]\r\n",
    "a value over several lines": 'notify = [\n  ["a", "]"],\n  ["b"]\n]\ntext = """\n[hooks]\nstate = "\\""\n"""\n',
    "hooks of theirs, each its table": "[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = \"command\"\ncommand = \"x\"\n",
    "hooks of theirs, in one": "[hooks]\nStop = [{ hooks = [{ type = \"command\", command = \"x\" }] }]\n",
    "what Codex writes itself": '[hooks.state]\n\n[hooks.state."/x/hooks.json:stop:0:0"]\nenabled = false\ntrusted_hash = "sha256:0"\n',
}


class Bench(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="codex-wire-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.was = {}
        p = mock.patch.object(wire, "find_codex", lambda: None)
        p.start()
        self.addCleanup(p.stop)

    def path(self, name):
        return os.path.join(self.home, name)

    def have(self, hooks=None, settings=None):
        for name, text in (("hooks.json", hooks), ("config.toml", settings)):
            if text is not None:
                with open(self.path(name), "wb") as f:
                    f.write((text if isinstance(text, str) else json.dumps(text)).encode("utf-8"))

    def text(self, name):
        with open(self.path(name), "rb") as f:
            return f.read().decode("utf-8")

    def hooks(self):
        return json.loads(self.text("hooks.json"))["hooks"]

    def put(self, again=False, command=CMD, app=False):
        wrote, self.was = wire.put(self.home, command, self.was, again, app)
        return wrote

    def refused(self, why, **how):
        before = {n: self.text(n) for n in os.listdir(self.home)}
        with self.assertRaises(wire.Refused) as e:
            self.put(**how)
        self.assertEqual(e.exception.args[0], why)
        self.assertEqual({n: self.text(n) for n in os.listdir(self.home)}, before)

    def said(self, place):
        """What config.toml decides for the hook at this place of SessionStart: (approved, off); None: nothing."""
        rows, key = wire.lines(self.text("config.toml")), "%s:session_start:%s" % (self.path("hooks.json"), place)
        if wire.table(rows, key) is None:
            return None
        return wire.says(rows, [key], 'trusted_hash = "%s"' % wire.trust(CMD)), wire.says(rows, [key], "enabled = false")

    def turn_off(self, place):   # as /hooks does
        key = "%s:session_start:%s" % (self.path("hooks.json"), place)
        self.have(settings=wire.with_table(self.text("config.toml"), key, wire.trust(CMD), True))


class Added(Bench):
    def only_added(self, old, new):
        n = len(os.path.commonprefix([old, new]))
        self.assertEqual(new[len(new) - len(old) + n:], old[n:])

    def test_approved_and_the_rest_kept_to_the_byte(self):
        for h, hooks in HOOKS.items():
            for s, settings in SETTINGS.items():
                with self.subTest(hooks=h, settings=s):
                    self.was = {}
                    self.have(hooks, settings)
                    self.put()
                    self.only_added(hooks, self.text("hooks.json"))
                    self.only_added(settings, self.text("config.toml"))
                    want = json.loads(hooks)
                    start = want.setdefault("hooks", {}).setdefault("SessionStart", [])
                    start.append({"hooks": [KIT]})
                    self.assertEqual(json.loads(self.text("hooks.json")), want)
                    self.assertEqual(self.said("%d:0" % (len(start) - 1)), (True, False))
                    ends = self.text("config.toml").count("\r\n"), self.text("config.toml").count("\n")
                    self.assertEqual(ends[0], ends[1] if "\r\n" in settings else 0)
                    self.assertEqual(self.put(), [], "a second pass")

    def test_where_codex_has_nothing_yet(self):
        self.home = self.path("new")
        self.assertEqual([os.path.basename(p) for p in self.put()], ["config.toml", "hooks.json"])
        self.assertEqual((self.hooks(), self.said("0:0")), ({"SessionStart": [{"hooks": [KIT]}]}, (True, False)))
        self.assertEqual(self.put(), [])

    @unittest.skipIf(os.name == "nt", "no such modes there")
    def test_a_copy_of_before_and_the_rights_of_each_file(self):
        self.have(HOOKS["indented"])
        os.chmod(self.path("hooks.json"), 0o644)
        self.put()
        copies = [n for n in os.listdir(self.home) if ".bak-" in n]
        self.assertEqual([self.text(n) for n in copies], [HOOKS["indented"]])
        modes = {n: os.stat(self.path(n)).st_mode & 0o777 for n in os.listdir(self.home)}
        self.assertEqual(modes, {"hooks.json": 0o644, "config.toml": 0o600, copies[0]: 0o600})

    def test_the_hash_is_the_one_codex_gives(self):   # hooks/list of 0.162.1 and 0.179.0
        self.assertEqual(wire.trust("/Users/x/.claude/hooks/brain/agent-bridge.py --agent codex"), "sha256:c0bcf96dc465cf4447493f43e327bec40acf527fc74e6da0ff67a11b3e7247a3")

    @unittest.skipIf(os.name == "nt", "a link asks for rights there")
    def test_a_folder_behind_a_link_is_known_by_both_its_names(self):
        os.mkdir(self.path("real"))
        os.symlink(self.path("real"), self.path("link"))
        real, self.home = self.path("real"), self.path("link")
        self.put()
        self.assertEqual(self.said("0:0"), (True, False))
        self.home = real
        self.assertEqual(self.said("0:0"), (True, False))


class Later(Bench):
    """What has become of it since: its place, its approval, the person's say."""

    def setUp(self):
        super().setUp()
        self.have({"hooks": {"SessionStart": [{"hooks": [MINE]}]}}, SETTINGS["what Codex writes itself"])
        self.put()

    def move(self, group={"hooks": [MINE]}):
        d = json.loads(self.text("hooks.json"))
        d["hooks"]["SessionStart"].insert(0, group)
        self.have(d)

    def test_moved_by_another_tool_it_is_approved_where_it_is(self):
        self.move()
        before = self.text("hooks.json")
        self.assertEqual([os.path.basename(p) for p in self.put()], ["config.toml"])
        self.assertEqual((self.text("hooks.json"), self.said("2:0")), (before, (True, False)))
        self.assertEqual(self.put(), [])

    def test_an_approval_that_was_lost_comes_back(self):
        self.have(settings=SETTINGS["what Codex writes itself"])
        self.put()
        self.assertEqual(self.said("1:0"), (True, False))

    def test_turned_off_it_stays_off_wherever_it_goes(self):
        self.turn_off("1:0")
        self.assertEqual(self.put(), [])
        self.assertTrue(self.was["turned_off"])
        self.move()
        self.put()
        self.assertEqual(self.said("2:0"), (True, True), "off, and approved: without that, Codex asks")
        self.have(settings="")
        self.move()
        self.put()
        self.assertEqual(self.said("3:0"), (True, True))
        self.put(again=True)
        self.assertEqual((self.said("3:0"), self.was["turned_off"]), ((True, False), False))

    def test_turned_off_without_an_approval_codex_would_ask(self):
        self.turn_off("1:0")
        self.have(settings=self.text("config.toml").replace('trusted_hash = "%s"\n' % wire.trust(CMD), ""))
        self.assertEqual(self.said("1:0"), (False, True))
        self.put()
        self.assertEqual(self.said("1:0"), (True, True))

    def test_turned_off_and_moved_between_two_passes(self):
        self.turn_off("1:0")
        self.move()
        self.put()
        self.assertEqual(self.said("2:0"), (True, True))

    def test_turned_back_on_in_codex(self):
        self.turn_off("1:0")
        self.put()
        self.have(settings=self.text("config.toml").replace("enabled = false\n", ""))
        self.assertEqual((self.put(), self.was["turned_off"]), ([], False))

    def test_a_table_of_another_hook_says_nothing_of_the_kit_s(self):
        key = "%s:session_start:2:0" % self.path("hooks.json")
        self.have(settings=self.text("config.toml") + '\n[hooks.state.\'%s\']\nenabled = false\ntrusted_hash = "sha256:1"\n' % key)
        self.move()
        self.put()
        self.assertEqual(self.said("2:0"), (True, False))
        self.assertEqual(self.text("config.toml").count(key), 1)

    def test_what_a_newer_codex_wrote_there_is_left(self):
        self.have(settings=self.text("config.toml").replace(wire.trust(CMD), "sha256:of-another-form"))
        self.assertEqual(self.put(), [])

    def test_taken_out_it_stays_out_until_asked_for(self):
        self.have({"hooks": {"SessionStart": [{"hooks": [MINE]}]}})
        self.refused("removed")
        self.put(again=True)
        self.assertEqual((len(self.hooks()["SessionStart"]), self.said("1:0")), (2, (True, False)))

    def test_what_the_person_made_of_it_is_theirs_to_approve(self):
        for change in ({"timeout": 60}, {"command": "nice " + CMD}):
            d = json.loads(self.text("hooks.json"))
            d["hooks"]["SessionStart"][-1]["hooks"][0].update(change)
            self.have(d)
            self.move()
            self.assertEqual(self.put(), [], change)
        self.setUp()
        d = json.loads(self.text("hooks.json"))
        d["hooks"]["SessionStart"][-1]["matcher"] = "startup"
        self.have(d)
        self.move()
        self.assertEqual(self.put(), [])

    def test_the_kit_s_own_line_follows_its_folder_and_its_python(self):
        self.turn_off("1:0")
        new = CMD.replace("/h/", "/other/é/")
        self.put(command=new)
        self.assertEqual(self.hooks()["SessionStart"][1]["hooks"], [dict(KIT, command=new)])
        with mock.patch.dict(globals(), CMD=new):
            self.assertEqual(self.said("1:0"), (True, True))


class App(Bench):
    """Run by the app, which puts the files back as they were as soon as something in them is not an addition."""

    def test_what_is_only_added_is_there_at_once(self):
        for h, hooks in HOOKS.items():
            for s, settings in SETTINGS.items():
                with self.subTest(hooks=h, settings=s):
                    self.was = {}
                    self.have(hooks, settings)
                    self.assertEqual(len(self.put(app=True)), 2)
                    self.assertEqual(self.put(app=True), [])
        d = json.loads(self.text("hooks.json"))   # moved by another tool: one more table is all it takes
        d["hooks"]["SessionStart"].insert(0, {"hooks": [MINE]})
        self.have(d)
        self.assertEqual(len(self.put(app=True)), 1)

    def test_the_rest_is_the_night_s(self):
        other = '[hooks.state.%s]\nenabled = false\n' % json.dumps(self.path("hooks.json") + ":session_start:0:0")
        old = {"hooks": {"Stop": [{"hooks": [dict(KIT, command="/h/.claude/hooks/brain/session-recap.py --agent codex")]}]}}
        for hooks, settings in (("{}", other), (old, "")):
            self.was = {}
            self.have(hooks, settings)
            self.refused("later", app=True)
            self.assertTrue(self.put())
            self.assertEqual(self.put(app=True), [])
        self.refused("later", app=True, command=CMD.replace("/h/", "/other/"))
        self.turn_off("0:0")
        self.assertEqual(self.put(app=True), [], "off, as the person has it")
        d = json.loads(self.text("hooks.json"))
        d["hooks"]["SessionStart"].insert(0, {"hooks": [MINE]})
        self.have(d)
        self.refused("later", app=True)
        self.put()
        self.assertEqual(self.said("1:0"), (True, True))


class Refused(Bench):
    def test_where_no_table_can_be_added(self):
        key = self.path("hooks.json") + ":session_start:0:0"
        for settings in ("hooks = { state = {} }\n", "'hooks'.state.x = {}\n", '[hooks] # mine\nstate = { "x" = {} }\n', "[ \"hooks\" ]\nstate.x = 1\n",
                         "[hooks.state]\n%s = { enabled = true }\n" % json.dumps(key), "[ hooks.state.%s ]\nenabled = true\n" % json.dumps(key),
                         'text = """\nmine\n', "text = 'mine\n"):
            with self.subTest(settings):
                self.have("{}", settings)
                self.refused("trust")
        with open(self.path("config.toml"), "wb") as f:
            f.write(b"model = '\xff'\n")
        with self.assertRaises(wire.Refused):
            self.put()

    def test_the_eleventh_hook_is_not_the_second(self):
        self.have({"hooks": {"SessionStart": [{"hooks": [MINE]}]}}, '[hooks.state.%s]\n' % json.dumps(self.path("hooks.json") + ":session_start:1:01"))
        self.put()

    def test_a_hooks_file_that_is_not_plain_json(self):
        for hooks in ("{,}", '{\n  // mine\n  "hooks": {}\n}', "[]", '{"hooks": []}', '{"hooks": {"SessionStart": {}}}',
                      '{"hooks": {"Stop": [3]}}', '\ufeff{"hooks": {}}'):
            with self.subTest(hooks):
                self.have(hooks, "")
                self.refused("json")

    def test_nothing_is_left_where_codex_would_not_read_it(self):
        for hooks, settings in ((None, None), (HOOKS["indented"], SETTINGS["comments, no end of line"])):
            self.have(hooks, settings)
            for before, after in ((True, False), (True, None), (False, True)):
                with self.subTest(before=before, after=after), mock.patch.object(wire, "reads", side_effect=[before, after]):
                    self.refused("trust")

    def test_a_write_that_fails_undoes_the_other(self):
        self.have(HOOKS["indented"], SETTINGS["comments, no end of line"])
        before = {n: self.text(n) for n in os.listdir(self.home)}
        real = wire.write

        def write(path, data, mode):
            if path.endswith("hooks.json") and b"agent-bridge" in data:
                raise PermissionError
            real(path, data, mode)
        with mock.patch.object(wire, "write", write), self.assertRaises(OSError):
            self.put()
        self.assertEqual({n: self.text(n) for n in os.listdir(self.home)}, before)

    @unittest.skipIf(os.name == "nt", "a stand-in for codex is a shell script")
    def test_codex_is_asked_with_its_own_folder(self):
        codex = self.path("codex")
        with open(codex, "w") as f:
            f.write('#!/bin/sh\n[ "$*" = "features list" ] && [ "$CODEX_HOME" = "$PWD" ] && ! grep -q broken config.toml\n')
        os.chmod(codex, 0o755)
        with mock.patch.object(wire, "find_codex", lambda: [codex]):
            for settings, reads in (("", True), ("broken", False)):
                self.have(settings=settings)
                self.assertIs(wire.reads(self.home), reads)
        self.assertIsNone(wire.reads(self.home), "no codex to ask")
        with mock.patch.object(wire, "find_codex", lambda: [codex]):
            self.assertIsNone(wire.reads(self.path("not there yet")))


class Before(Bench):
    """The six hooks of before the bridge: copied from Claude Code by Codex itself, or put by an earlier kit."""

    def old(self, names, form="'%s/.codex/hooks/brain/%s'"):
        return [{"type": "command", "command": form % ("/h", n), "timeout": 30} for n in names]

    def test_they_give_way_to_the_one(self):
        for form in ("'%s/.codex/hooks/brain/%s'", "%s/.claude/hooks/brain/%s --agent codex",
                     "& 'C:\\Python\\python.exe' 'C:%s\\.claude\\hooks\\brain\\%s' --agent codex"):
            with self.subTest(form):
                self.was = {}
                self.have({"hooks": {"SessionStart": [{"matcher": "", "hooks": self.old(["gbrain-update-check.py", "controle-sessionstart.py"], form)}],
                                     "UserPromptSubmit": [{"hooks": self.old(["correction-detector.py"], form)}, {"hooks": [MINE]}],
                                     "Stop": [{"hooks": self.old(OLD, form)}]}}, "")
                self.put()
                self.assertEqual(self.hooks(), {"UserPromptSubmit": [{"hooks": []}, {"hooks": [MINE]}], "SessionStart": [{"hooks": [KIT]}]})
                self.assertEqual(self.said("0:0"), (True, False))
                self.assertEqual(self.put(), [])

    def test_the_one_that_gave_the_brain_was_off(self):
        self.have({"hooks": {"SessionStart": [{"hooks": self.old(["gbrain-update-check.py", "controle-sessionstart.py"])}]}},
                  "[hooks.state.%s]\nenabled = false\n" % json.dumps(self.path("hooks.json") + ":session_start:0:1"))
        self.put()
        self.assertEqual(self.said("0:0"), (True, True))

    def test_what_the_person_approved_stays_where_it_is(self):
        said = '[hooks.state.%s]\ntrusted_hash = "sha256:0"\n' % json.dumps(self.path("hooks.json") + ":stop:0:3")
        for theirs, settings in (([MINE] + self.old(OLD), said), (self.old(OLD) + [MINE], "")):
            self.was = {}
            self.have({"hooks": {"Stop": [{"hooks": theirs}]}}, settings)
            self.put()
            self.assertEqual(self.hooks()["Stop"], [{"hooks": [MINE]}])
        self.was = {}
        self.have({"hooks": {"Stop": [{"hooks": self.old(OLD) + [MINE]}]}}, said)
        self.refused("trust")


if __name__ == "__main__":
    unittest.main()
