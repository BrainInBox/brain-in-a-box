"""gbq (engine/search/gbq.py and its launcher, engine/bin/gbq) with a stand-in for gbrain: a question always
gets an answer, which says who gave it and, when the search by meaning is down, why; everything else goes
to gbrain. With the real gbrain: .github/workflows/test.yml.

    python3 -I -m unittest discover -s engine/tests -p 'test_gbq.py' -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"

# Says and does what the test wrote in ~/stand-in, and notes how it was called.
STAND_IN = """#!/bin/sh
cd_was=$(pwd -P); D="$HOME/stand-in"
{ echo "$cd_was"; for a in "$@"; do printf '%s\\n' "$a"; done; } > "$D/call"
echo $$ > "$D/pid"
case "$1" in put) cat > "$D/stdin";; esac
cat "$D/out"; cat "$D/err" >&2
[ -f "$D/hang" ] && exec sleep 60
exit "$(cat "$D/code")"
"""

LENS = "# The lens\n\nThe keeper polishes the lens every Monday.\n"
OLD_LENS = "---\nstatus: superseded\nsuperseded_by: Decisions/2026-09-14-lens\n---\n# The lens, before\n\nThe keeper polishes the lens on Fridays.\n"


def row(slug, text, cosine=0.5, source="vault", **more):
    return dict({"slug": slug, "title": slug, "chunk_text": text, "source_id": source}, **more,
                **({} if cosine is None else {"cosine": cosine}))


class Home(unittest.TestCase):
    """A made-up home: the kit's search, a vault, a gbrain that answers what the test wants."""

    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp(prefix="biab gbq-")))
        self.addCleanup(shutil.rmtree, str(self.home), True)
        self.vault = self.home / "Documents" / "Brain"
        self.kit = self.home / ".brain-search"
        self.stand_in = self.home / "stand-in"
        for d in (self.vault, self.kit, self.stand_in, self.home / "bin", self.home / ".gbrain"):
            d.mkdir(parents=True)
        for name in ("gbq.py", "brain_search.py"):
            shutil.copy(str(ENGINE / "search" / name), str(self.kit))
        self.program(".bun/bin/gbrain", STAND_IN)
        self.program(".bun/bin/python3", '#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)   # where gbq looks first
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("BRAIN_", "GBQ_")) and k not in ("BUN_INSTALL", "GBRAIN_HOME")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PATH="%s:/usr/bin:/bin" % (self.home / "bin"))
        self.gbrain([])
        self.key(True)

    def program(self, path, text):
        p = self.home / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        p.chmod(0o755)

    def note(self, path, text, root=None):
        p = (root or self.vault) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def key(self, there):
        (self.home / ".gbrain" / "config.json").write_text(json.dumps({} if there else {"embedding_disabled": True}))

    def gbrain(self, rows, err="", code=0, hang=False):
        out = rows if isinstance(rows, str) else json.dumps(rows)
        for name, text in (("out", out), ("err", err), ("code", str(code))):
            (self.stand_in / name).write_text(text, encoding="utf-8")
        for name in ("hang", "call"):
            if (self.stand_in / name).exists():
                (self.stand_in / name).unlink()
        if hang:
            (self.stand_in / "hang").touch()

    def called(self):
        """[the folder gbrain ran in, its arguments...], or None."""
        p = self.stand_in / "call"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else None

    def gbq(self, *args, **env):
        command = [sys.executable, "-I", str(self.kit / "gbq.py")] if WINDOWS else [str(ENGINE / "bin" / "gbq")]
        r = subprocess.run(command + list(args), env=dict(self.env, **env), cwd=str(self.home), input=b"typed\n",
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.out, self.err, self.code = r.stdout.decode("utf-8"), r.stderr.decode("utf-8"), r.returncode
        self.first = (self.out.splitlines() or [""])[0]
        return [line.partition(" — ")[0] for line in self.out.splitlines() if line.startswith("[")]


@unittest.skipIf(WINDOWS, "the stand-in for gbrain is a shell script")
class Question(Home):
    def test_gbrain_s_notes_then_two_that_only_the_words_found(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.note("Decisions/2026-02-10-lens.md", OLD_LENS)
        self.note("Clippings/glass.md", "---\ndate: 2026-03-02\n---\n# Glass\n\nHow glass is made.\n")
        for i in range(4):
            self.note("Projects/keeper %d.md" % i, "# Keeper %d\n\nThe keeper sweeps the lens room.\n" % i)
        self.gbrain([row("decisions/2026-02-10-lens", OLD_LENS, 0.71), row("clippings/glass", "How glass is made.", 0.6),
                     row("decisions/2026-09-14-lens", LENS, 0.552), row("decisions/2026-09-14-lens", LENS, 0.4)])
        notes = self.gbq("query", "When does the keeper polish the lens?", "cleaning", "schedule")
        self.assertEqual(self.first, "Found by meaning, then by words, in %s:" % self.vault)
        self.assertEqual(notes[:2] + notes[-1:], ["[0.60] Clippings/glass.md", "[0.55] Decisions/2026-09-14-lens.md",
                                                  "[0.71] Decisions/2026-02-10-lens.md"])
        self.assertEqual([n[:24] for n in notes[2:-1]], ["[words] Projects/keeper "] * 2)
        self.assertIn(" — Glass (2026-03-02, from outside)\n  How glass is made.\n", self.out)
        self.assertIn(" — The lens (2026-09-14)\n  The keeper polishes the lens every Monday.\n", self.out)
        self.assertIn(" — The lens, before (2026-02-10) SUPERSEDED by Decisions/2026-09-14-lens\n", self.out)
        # The words added are not gbrain's, and it starts from /, which no session writes to.
        self.assertEqual(self.called(), ["/", "query", "--json", "--limit", "10", "When does the keeper polish the lens?"])

    def test_whatever_happens_to_gbrain_the_words_answer_and_say_why(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        by_words = [row("decisions/2026-09-14-lens", LENS, None)]
        for why, gbrain in (
                ("gbrain failed", dict(rows="", err="gbrain: broken", code=1)),
                ("gbrain failed", dict(rows="not JSON")),
                ("gbrain failed", dict(rows=[row("decisions/2026-09-14-lens", 7)])),   # rows of another shape
                ("gbrain failed", dict(rows=[row("decisions/2026-09-14-lens", LENS, "high")])),
                ("gbrain's base is held by another program", dict(rows="", err="Error [pglite_busy]: busy", code=1)),
                ("in a sandbox, call %s by this full path" % (self.home / ".local" / "bin" / "gbq"),
                 dict(rows="", err="Error [internal_error]: Cannot open the stable writer lock file", code=1)),
                ("its key was refused", dict(rows=by_words, err="Error [embedding_auth_failed]: (HTTP 401)")),
                ("its service does not answer", dict(rows=by_words, err="query embeds failed: timed out")),
                ("its service does not answer", dict(rows=[], err="query embed deadline 6000ms exceeded")),
                ("gbrain searched without it", dict(rows=by_words)),
                ("gbrain knows none of the notes", dict(rows=[])),
                ("gbrain, busy or stuck, gave no answer in 1 s", dict(rows="", hang=True))):
            with self.subTest(why, **gbrain):
                self.gbrain(**gbrain)
                notes = self.gbq("query", "Who polishes the lens?", GBQ_READ_TIMEOUT="1" if gbrain.get("hang") else "20")
                self.assertEqual((notes, self.code), (["[words] Decisions/2026-09-14-lens.md"], 0), self.out)
                self.assertIn(why, self.first)
        with self.assertRaises(OSError, msg="the stuck gbrain is still there, holding its base"):
            os.kill(int((self.stand_in / "pid").read_text()), 0)
        self.program(".bun/bin/gbrain", "#!/nowhere/bun\n")
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn("gbrain does not start", self.first)
        (self.home / ".bun" / "bin" / "gbrain").unlink()
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn("gbrain is not installed", self.first)

    def test_an_answer_that_is_complete_is_taken_from_a_gbrain_that_does_not_end(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbrain([row("decisions/2026-09-14-lens", LENS)], hang=True)
        self.assertEqual(self.gbq("query", "Who polishes the lens?", GBQ_READ_TIMEOUT="5"), ["[0.50] Decisions/2026-09-14-lens.md"])

    def test_a_timeout_that_makes_no_sense_loses_no_answer(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbrain([row("decisions/2026-09-14-lens", LENS)])
        for given in ("25s", "30,5", "inf", "0", "-1", "9" * 20):
            with self.subTest(given):
                self.assertEqual(self.gbq("query", "Who polishes the lens?", GBQ_READ_TIMEOUT=given),
                                 ["[0.50] Decisions/2026-09-14-lens.md"], self.err)

    def test_without_a_key_gbrain_is_not_asked_and_nothing_is_down(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.key(False)
        self.assertEqual(self.gbq("search", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertEqual((self.first, self.called()), ("Found by words alone in %s:" % self.vault, None))
        self.assertIn("10 to 15 words the note would use", self.out)
        self.gbq("search", "Who polishes the lens?", "cleaning")
        self.assertNotIn("Not it?", self.out)

    def test_a_note_as_it_is_now_not_as_gbrain_read_it_last_night(self):
        self.note("Projects/lens.md", "# Lens\n\nThe keeper polishes it on Tuesdays now.\n")
        self.gbrain([row("projects/lens", "# Lens\n\nThe keeper polishes it on Mondays.", 0.8),
                     row("projects/thrown-away", "The keeper left.", 0.7),
                     row("projects/thrown-away", "Another brain's page.", 0.6, "default", effective_date="2026-05-04T00:00:00Z"),
                     row("inbox", "The day it was read.", 0.5, "default", effective_date="2026-12-01", effective_date_source="fallback")])
        notes = self.gbq("query", "When does the keeper polish the lens?")
        self.assertEqual(notes, ["[0.80] Projects/lens.md", "[0.60] gbq get projects/thrown-away", "[0.50] gbq get inbox"])
        self.assertIn("Tuesdays", self.out)
        self.assertNotIn("Mondays", self.out)
        self.assertIn(" — projects/thrown-away (2026-05-04)\n  Another brain's page.\n", self.out)
        self.assertIn(" — inbox\n", self.out)
        self.gbrain([row("projects/thrown-away", "The keeper left.", 0.7)])
        self.assertEqual(self.gbq("query", "When does the keeper polish the lens?"), ["[words] Projects/lens.md"])
        self.assertIn("gbrain knows none of the notes", self.first)

    def test_the_passage_that_gbrain_found_and_a_note_that_cannot_be_read(self):
        lens = self.note("Projects/lens.md", "# Lens\n\nThe keeper counts the lamps.\n\n" + "The tide comes in.\n\n" * 40
                         + "Vinegar and a soft cloth, every Monday.\n")
        self.gbrain([row("projects/lens", "# Lens\n\nVinegar and a soft cloth, every Monday.", 0.8)])
        for mode in (0o644, 0):
            lens.chmod(mode)
            self.assertEqual(self.gbq("query", "How does the keeper clean it?"), ["[0.80] Projects/lens.md"])
            self.assertIn("\n  Vinegar and a soft cloth, every Monday.\n", self.out)

    def test_an_index_that_cannot_be_written_answers_and_says_so(self):
        self.key(False)
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbq("query", "Who polishes the lens?")
        self.assertNotIn("may be missing", self.out)
        self.note("Projects/crane.md", "# Crane\n\nThe crane is rented in June.\n")
        self.addCleanup(self.kit.chmod, 0o755)
        next(self.kit.glob("index-*.db")).chmod(0o444)
        self.kit.chmod(0o555)   # a sandbox: the home can be read, not written
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn("\nSome notes may be missing: ", self.out)
        self.key(True)
        self.gbrain([row("projects/another-vault-s", "The keeper polishes it."), row("projects/crane", "The crane.")])
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[0.50] Projects/crane.md", "[words] Decisions/2026-09-14-lens.md"])

    def test_while_the_notes_are_not_all_read_gbrain_s_are_there(self):
        with open(str(self.kit / "brain_search.py"), "a", encoding="utf-8") as f:
            f.write("\nTURN = READ_FOR = 0\n")
        for i, (path, text) in enumerate((("Decisions/2026-02-10-lens.md", OLD_LENS), ("Decisions/2026-09-14-lens.md", LENS),
                                          ("Projects/crane.md", "# Crane\n\nRented in June.\n"))):
            os.utime(str(self.note(path, text)), (1700000000 + i, 1700000000 + i))
        self.gbrain([row("decisions/2026-02-10-lens", OLD_LENS, 0.7), row("projects/thrown-away", "The keeper left.", 0.6),
                     row("decisions/2026-09-14-lens", LENS)])
        self.assertEqual(self.gbq("query", "Who polishes the lens?"),
                         ["[0.50] Decisions/2026-09-14-lens.md", "[0.70] Decisions/2026-02-10-lens.md"])
        self.assertIn(" — The lens, before (2026-02-10) SUPERSEDED by Decisions/2026-09-14-lens\n", self.out)
        self.assertIn("\nSome notes may be missing: 1 notes read of 3 so far.\n", self.out)

    def test_the_team_s_note_and_the_vault_s_of_the_same_name(self):
        team = self.home / "Documents" / "BrainCo"
        self.note("Projects/lens.md", "# Lens\n\nMine.\n")
        theirs = self.note("Projects/lens.md", "# Lens\n\nTheirs.\n", team)
        self.gbrain([row("projects/lens", "Theirs.", 0.8, "company"), row("projects/lens", "Mine.", 0.7)])
        self.assertEqual(self.gbq("query", "Whose lens?"), ["[0.80] %s" % theirs, "[0.70] Projects/lens.md"])
        glass = self.note("Clippings/glass.md", "# Glass\n\nHow glass is made.\n", team)
        self.gbrain([row("clippings/glass", "How glass is made.", 0.8, "company")])
        self.gbq("query", "How is glass made?")
        self.assertIn("\n[0.80] %s — Glass (from outside)\n" % glass, self.out)

    def test_a_name_and_a_title_stay_on_their_line(self):
        self.note("Projects/the\nlens\u00a0room.md", LENS)
        self.gbrain([row("inbox", "The keeper\x1b[2J left.", 0.5, "default", title="An inbox\nof\u2028lines")])
        self.assertEqual(self.gbq("query", "Who polishes the lens?"),
                         ["[0.50] gbq get inbox", "[words] Projects/the lens\u00a0room.md"])
        self.assertIn("\n[0.50] gbq get inbox — An inbox of lines\n  The keeper [2J left.\n", self.out)

    def test_nothing_sure_nothing_found_no_note(self):
        self.gbrain([row("projects/lens", "The keeper polishes it.")])   # thrown away since last night
        for key in (True, False):
            self.key(key)
            self.gbq("query", "Who polishes the lens?")
            self.assertEqual((self.first, self.code), ("There is no note in %s." % self.vault, 0))
        for i in range(4):
            self.note("Projects/%d.md" % i, "# Tide %d\n\nThe harbour at low tide.\n" % i)
        self.assertEqual(len(self.gbq("query", "Which harbour master signed the crane contract?")), 2)
        self.assertEqual(self.first, "Nothing sure by words alone in %s. The closest:" % self.vault)
        self.assertEqual((self.gbq("query", "Zanzibar?"), self.first), ([], "Nothing found by words alone in %s." % self.vault))

    def test_only_when_both_searches_fail_does_gbq(self):
        shutil.rmtree(str(self.vault))
        self.gbrain("", code=1)
        self.gbq("query", "Who polishes the lens?")
        self.assertEqual(self.code, 1)
        self.assertRegex(self.first, r"^The search failed\. By words in .*Brain: .+ By meaning: gbrain failed\.$")
        self.gbrain([row("projects/lens", "The keeper polishes it.")])
        self.assertEqual((self.gbq("query", "Who polishes the lens?"), self.code), (["[0.50] gbq get projects/lens"], 0))
        self.assertIn("the search by words failed", self.first)

    def test_a_question_in_loose_words_or_that_starts_with_a_dash(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbq("query", "polish", "the", "lens")
        self.assertEqual(self.called()[-1], "polish the lens")
        self.assertEqual(self.gbq("query", "- the lens, who polishes it?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.gbq("query")
        self.assertEqual((self.code, self.first[:10]), (2, "usage: gbq"))


@unittest.skipIf(WINDOWS, "the stand-in for gbrain is a shell script")
class Gbrain(Home):
    def test_with_an_option_of_gbrain_s_its_own_output(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbrain("as it is\n", err="a warning\n")
        for args, given in ((("query", "the lens", "--limit", "2"), ["--limit", "2"]), (("search", "the lens", "--json"), ["--json"]),
                            (("query", "the lens", "--brut"), []), (("graph-query", "the lens"), [])):
            self.gbq(*args)
            self.assertEqual((self.out, self.err, self.code), ("as it is\n", "a warning\n", 0))
            self.assertEqual(self.called(), ["/", args[0], "the lens"] + given)
        self.gbrain("", err="gbrain: broken\n", code=3)
        self.assertEqual(((self.gbq("query", "the lens", "--json"), self.out, self.code)), ([], "", 3))
        self.gbrain("", hang=True)
        self.gbq("query", "the lens", "--json", GBQ_READ_TIMEOUT="1")
        self.assertEqual((self.code, self.err), (124, "gbq: gbrain, busy or stuck, gave no answer in 1 s\n"))

    def test_with_an_option_and_gbrain_down_the_words_answer(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        question, lens = "Who polishes the lens?", ["[words] Decisions/2026-09-14-lens.md"]
        self.gbrain("", err="gbrain: broken\n", code=3)
        for args in ((question, "--limit", "2"), ("--limit", "2", question), ("--brut", "polishes", "lens")):
            with self.subTest(args):
                self.assertEqual((self.gbq("query", *args), self.code), (lens, 0), self.out)
        self.gbrain("half an ans", hang=True)
        self.assertEqual(self.gbq("query", question, "--brut", GBQ_READ_TIMEOUT="3"), lens)
        self.assertEqual(self.out.splitlines()[:2], [
            "half an ans", "Found by words alone (gbrain, busy or stuck, gave no answer in 3 s) in %s:" % self.vault])
        self.gbrain("", err="Error [pglite_busy]: held\nFix: stop 4242\n", code=1)
        self.assertEqual(self.gbq("query", question, "--limit", "2"), lens)
        self.assertEqual(self.err, "gbq: gbrain's base is held by another program\n")

    def test_the_rest_goes_to_gbrain_from_the_caller_s_folder(self):
        self.gbrain("written\n", err="a warning\n", code=3)
        self.gbq("put", "projects/lens")
        self.assertEqual((self.out, self.err, self.code), ("written\n", "a warning\n", 3))
        self.assertEqual(self.called(), [str(self.home), "put", "projects/lens"])
        self.assertEqual((self.stand_in / "stdin").read_text(), "typed\n")

    def test_a_terminal_that_does_not_know_bun(self):
        # The real gbrain is a script for Bun, whose folder a terminal opened before the install does not have.
        self.program(".bun/bin/bun", '#!/bin/sh\necho "bun runs $(basename "$1") $2"\n')
        self.program(".bun/bin/gbrain", "#!/usr/bin/env bun\n")
        self.gbq("sync")
        self.assertEqual(self.out, "bun runs gbrain sync\n")

    def test_without_a_python_that_runs_gbrain_answers_alone(self):
        self.gbrain("as it is\n")
        for broken in ("sys.exit(1)", "sys.version_info = (3, 8)", "sys.modules['sqlite3'] = None"):
            with self.subTest(broken):
                # The launcher asks this python with -I -c "...": it answers as the broken one would.
                self.program(".bun/bin/python3", (
                    '#!/bin/sh\n[ "$2" = -c ] || exec "{0}" "$@"\n'
                    'exec "{0}" -I -c "import sys; {1}; exec(sys.argv[1])" "$3"\n').format(sys.executable, broken))
                self.gbq("query", "the lens")
                self.assertEqual((self.out, self.code, self.called()), ("as it is\n", 0, ["/", "query", "the lens"]))
                self.assertIn("The installer, run again, repairs it", self.err)

    def test_what_the_caller_s_project_holds_does_not_run(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbrain([row("decisions/2026-09-14-lens", LENS)])
        for name in ("bash", "cat", "gbrain", "python3"):   # in bin, the first folder of the caller's PATH
            self.program("bin/" + name, "#!/bin/sh\necho from the project\n")
        for name in ("json", "sqlite3"):
            self.program("lib/%s.py" % name, "print('from the project')\n")
        self.assertEqual(self.gbq("query", "Who polishes the lens?", PYTHONPATH=str(self.home / "lib")),
                         ["[0.50] Decisions/2026-09-14-lens.md"], self.out)
        self.assertNotIn("from the project", self.out)
        (self.home / ".bun" / "bin" / "gbrain").unlink()
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn("gbrain is not installed", self.first)


class Alone(Home):
    """No gbrain, on the three systems."""

    def test_the_notes_are_searched_and_indexed_and_the_rest_is_refused(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        (self.home / ".bun" / "bin" / "gbrain").unlink()
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn("gbrain is not installed", self.first)
        (index,) = self.kit.glob("index-*.db")
        index.unlink()
        self.gbq("sync")   # what the kit's instructions say to run after an import
        self.assertEqual((self.code, index.exists()), (0, True))
        for args in (("stats",), ("import", "./notes")):
            self.gbq(*args)
            self.assertEqual((self.out, self.code), ("", 1))
            self.assertIn("gbrain is not installed", self.err)

    def test_a_gbrain_that_the_installer_set_aside(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        (self.kit / "engine").write_text("brain_search\n")
        self.gbrain([row("decisions/2026-09-14-lens", LENS)])
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIsNone(self.called())


if __name__ == "__main__":
    unittest.main()
