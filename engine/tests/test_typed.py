"""The kit's commands as Windows' shells run them (engine/hooks/_kit.py, typed): in the skills install_skills.py
puts in place and in the notes of a new brain. The block of CLAUDE.md, GEMINI.md and AGENTS.md is in
test_claude_wire.py, test_harness.py and test_codex_wire.py. From any system.

    python3 -I -m unittest discover -s engine/tests -v
"""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parent.parent
KIT = ENGINE.parent
sys.path[:0] = [str(ENGINE), str(ENGINE / "hooks")]
import _kit  # noqa: E402
import install_skills  # noqa: E402

SKILL = b"---\nname: mine\nallowed-tools: Bash(~/.local/bin/x statut)\n---\nRun `~/.local/bin/x statut`.\r\nAnother encoding: \xe9\n"
# What runs without asking, as each skill's own header has it.
RIGHTS = {"controle": ("statut", "essai", "maintenant", "gbrain", "recherche", "lecons"),
          "importer-memoire": ("conseil", "phrase", "statut")}


class Typed(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.kit, self.there = self.tmp / "kit", self.tmp / "skills"

    def test_a_program_goes_by_its_name_on_windows_only(self):
        text = '`~/.local/bin/gbq query "x"`, then ~/.local/bin/controle; ~/.local/share'
        self.assertEqual(_kit.typed(text, False), text)
        self.assertEqual(_kit.typed(text, True), '`gbq query "x"`, then controle; ~/.local/share')

    def test_nothing_the_installer_puts_there_names_a_program_by_its_folder(self):
        texts = [ENGINE / "CLAUDE.global.template.md", ENGINE / "codex" / "AGENTS.vault.md"]
        for folder in ("skills", "vault-skeleton"):
            texts += (KIT / folder).rglob("*.md")
        for path in texts:
            with self.subTest(str(path.relative_to(KIT))):
                self.assertNotRegex(_kit.typed(path.read_text(encoding="utf-8"), True), r"\.local[/\\]bin[/\\]\w")

    def test_the_notes_of_a_new_brain(self):
        brain = self.tmp / "my notes" / "Brain"
        shutil.copytree(KIT / "vault-skeleton", brain)
        before = {p: p.read_bytes() for p in brain.rglob("*") if p.is_file()}
        r = subprocess.run([sys.executable, "-I", str(ENGINE / "hooks" / "_kit.py"), str(brain)], capture_output=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        changed = {p.relative_to(brain).as_posix() for p, was in before.items() if p.read_bytes() != was}
        self.assertEqual(changed, {"CLAUDE.md", "Profile/stack.md"})
        for p, was in before.items():
            self.assertEqual(p.read_bytes(), was.replace(b"~/.local/bin/", b""), p)

    def skills(self, windows=True):
        """What install_skills.py says of each skill, by name."""
        argv = ["install_skills.py", "--src", str(self.kit), "--dest", str(self.there), "--manifest", str(self.tmp / "skills.json")]
        typed, said = _kit.typed, io.StringIO()
        with mock.patch.object(_kit, "typed", lambda text: typed(text, windows)), mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(said):
            self.assertEqual(install_skills.main(), 0)
        return {line[13:].split()[0]: line[2:12].strip() for line in said.getvalue().splitlines()}

    def test_a_skill_and_the_update_of_one_an_earlier_kit_put_there(self):
        script = b"~/.local/bin/x statut\n"
        (self.kit / "mine" / "scripts").mkdir(parents=True)
        (self.kit / "mine" / "SKILL.md").write_bytes(SKILL)
        (self.kit / "mine" / "scripts" / "run.sh").write_bytes(script)
        there, typed = self.there / "mine", SKILL.replace(b"~/.local/bin/", b"")
        for windows, says, text in ((False, "installed", SKILL), (False, "up to date", SKILL),   # macOS, Linux, and an earlier kit on Windows
                                    (True, "updated", typed), (True, "up to date", typed)):
            self.assertEqual((self.skills(windows), (there / "SKILL.md").read_bytes()), ({"mine": says}, text))
            self.assertEqual(json.loads((self.tmp / "skills.json").read_text(encoding="utf-8")), {"mine": install_skills.tree_hash(there)})
        self.assertEqual((there / "scripts" / "run.sh").read_bytes(), script)
        for windows, text in ((False, SKILL), (True, typed)):   # changed by the person: kept, whichever kit had put it there
            shutil.rmtree(there)
            self.assertEqual(self.skills(windows), {"mine": "installed"})
            (there / "SKILL.md").write_bytes(text + b"mine\n")
            self.assertEqual((self.skills(), (there / "SKILL.md").read_bytes()), ({"mine": "kept"}, text + b"mine\n"))

    def test_what_a_skill_runs_without_asking_is_what_its_text_says_and_no_more(self):
        for name in RIGHTS:
            shutil.copytree(KIT / "skills" / name, self.kit / name)
        for windows, folder in ((False, "~/.local/bin/"), (True, "")):
            self.skills(windows)
            for name, commands in RIGHTS.items():
                with self.subTest(name, windows=windows):
                    lines = (self.there / name / "SKILL.md").read_text(encoding="utf-8").splitlines()
                    self.assertEqual([line for line in lines if line.startswith("allowed-tools:")],
                                     ["allowed-tools: " + ", ".join("Bash(%s%s %s)" % (folder, name, c) for c in commands)])


if __name__ == "__main__":
    unittest.main()
