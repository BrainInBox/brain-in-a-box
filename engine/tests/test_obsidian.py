"""Obsidian opens on the brain (engine/obsidian.py, the skeleton's workspace), in a home of its own. Obsidian
itself is not run here.

    python3 -I -m unittest discover -s engine/tests -p test_obsidian.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parent.parent
SKELETON = ENGINE.parent / "vault-skeleton"
spec = importlib.util.spec_from_file_location("obsidian", ENGINE / "obsidian.py")
obsidian = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obsidian)


class List(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve() / "Zoé B"
        self.brain = self.home / "Documents" / "Brain"
        self.brain.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"APPDATA": str(self.home / "AppData" / "Roaming"), "XDG_CONFIG_HOME": ""})
        env.start()
        self.addCleanup(env.stop)
        self.path = Path(obsidian.settings(str(self.home))) / "obsidian.json"

    def add(self, closed=True):
        with mock.patch.object(obsidian, "closed", lambda: closed):
            obsidian.add(str(self.brain), str(self.home))
        return list(json.loads(self.path.read_text(encoding="utf-8"))["vaults"].values()) if self.path.exists() else None

    def write(self, d):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(d if isinstance(d, str) else json.dumps(d), encoding="utf-8")
        return self.path.read_bytes()

    def test_a_new_obsidian_opens_on_the_brain(self):
        (vault,) = self.add()
        self.assertEqual((vault["path"], vault["open"]), (str(self.brain), True))
        before = self.path.read_bytes()
        self.add()
        self.assertEqual(self.path.read_bytes(), before, "a second install adds nothing")

    def test_the_vaults_of_the_person_stay_and_open_first(self):
        mine = {"path": str(self.home / "Notes"), "ts": 1, "open": True}
        self.write({"vaults": {"0123456789abcdef": mine}, "frame": "hidden"})
        self.assertEqual([v.get("open") for v in self.add()], [True, None])
        d = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((d["vaults"]["0123456789abcdef"], d["frame"]), (mine, "hidden"))

    def test_left_alone_while_obsidian_runs_or_when_it_is_not_what_we_expect(self):
        self.assertIsNone(self.add(closed=False))
        for d in ([], {"vaults": []}):
            before = self.write(d)
            obsidian.add(str(self.brain), str(self.home))
            self.assertEqual(self.path.read_bytes(), before)
        before = self.write("{")
        r = subprocess.run([sys.executable, "-I", str(ENGINE / "obsidian.py"), str(self.brain)], capture_output=True,
                           env={**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)}, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr, self.path.read_bytes()), (0, b"", b"", before))

    def test_a_brain_taken_off_the_list_stays_off(self):
        self.write({"vaults": {"0123456789abcdef": {"path": str(self.brain), "ts": 1}}})
        self.assertEqual(len(self.add()), 1, "there already, by the person's own hand")
        self.write({"vaults": {}})
        self.assertEqual(self.add(), [])

    @unittest.skipIf(os.name == "nt", "links and pgrep: macOS and Linux")
    def test_the_brain_by_another_path_is_the_same_one(self):
        (self.home / "Brain").symlink_to(self.brain)
        self.write({"vaults": {"0123456789abcdef": {"path": str(self.home / "Brain"), "ts": 1}}})
        self.assertEqual(len(self.add()), 1)

    @unittest.skipIf(os.name == "nt", "links and pgrep: macOS and Linux")
    def test_only_a_clear_no_means_closed(self):
        pgrep = self.home / "pgrep"
        for code, closed in ((0, False), (1, True), (3, False)):
            pgrep.write_text("#!/bin/sh\nexit %d\n" % code)
            pgrep.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": str(self.home)}):
                self.assertEqual(obsidian.closed(), closed, code)
        with mock.patch.dict(os.environ, {"PATH": str(self.brain)}):
            self.assertFalse(obsidian.closed(), "no pgrep")

    @unittest.skipUnless(os.name == "nt" and os.environ.get("GITHUB_ACTIONS"), "a Windows where Obsidian is not running")
    def test_closed_on_windows(self):
        self.assertTrue(obsidian.closed())

    @unittest.skipIf(os.name == "nt", "Linux's folders")
    def test_flatpak_and_snap_have_their_own_list(self):
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(obsidian.settings(str(self.home)), str(self.home / ".config/obsidian"))
            (self.home / ".var/app/md.obsidian.Obsidian/config").mkdir(parents=True)
            self.assertEqual(obsidian.settings(str(self.home)), str(self.home / ".var/app/md.obsidian.Obsidian/config/obsidian"))

    def test_a_new_vault_opens_on_the_first_page(self):
        d = json.loads((SKELETON / ".obsidian" / "workspace.json").read_text(encoding="utf-8"))
        leaf = d["main"]["children"][0]["children"][0]
        self.assertEqual(d["active"], leaf["id"])
        self.assertTrue((SKELETON / leaf["state"]["state"]["file"]).is_file())


if __name__ == "__main__":
    unittest.main()
