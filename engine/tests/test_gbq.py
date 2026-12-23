"""gbq (engine/search/gbq.py and its launcher, engine/bin/gbq) with a stand-in for gbrain: a question always
gets an answer, which says who gave it and, when the search by meaning is down, why; everything else goes
to gbrain. And brain-verify (engine/bin), which proves it through gbq. With the real gbrain: .github/workflows/test.yml.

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

# Runs brain-verify, which waits for nobody here, with a network or without.
VERIFY = """import runpy, socket, subprocess, sys, time
def lookup(*_):
    if network == "offline":
        raise OSError("no network")
def slow(command, timeout, **_):
    raise subprocess.TimeoutExpired(command, timeout)
time.sleep, socket.getaddrinfo = lambda s: print("waited", s) if s > 1 else None, lookup
network, sys.argv = sys.argv[1], sys.argv[2:]
if network == "slow":
    subprocess.run = slow
runpy.run_path(sys.argv[0], run_name="__main__")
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

    def installed(self):
        """gbq where brain-verify finds it, four notes and a fifth just created. Returns gbrain's rows for the
        three to ask for."""
        if WINDOWS:
            self.program(".local/bin/gbq.cmd", '@"%s" -I "%s" %%*\n' % (sys.executable, self.kit / "gbq.py"))
        else:
            self.program(".local/bin/gbq", (ENGINE / "bin" / "gbq").read_text(encoding="utf-8"))
        for i, name in enumerate(("Projects/before.md", "Projects/lens.md", "Team/keeper.md", "Decisions/2026-09-14-crane.md",
                                  "Untitled.md")):
            p = self.note(name, "# The title\n\nStatus: draft\n\nWhat this note says of the lighthouse and no other does: "
                                "number %d.\n" % i if i < 4 else "")
            os.utime(str(p), (1700000000 + i, 1700000000 + i))
        return [row(page, "What this note says", 0.6) for page in ("projects/lens", "team/keeper", "decisions/2026-09-14-crane")]

    def verify(self, *args, network="online"):
        """brain-verify's last line."""
        r = subprocess.run([sys.executable, "-I", "-c", VERIFY, network, str(ENGINE / "bin" / "brain-verify")] + list(args),
                           env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.out, self.code = (r.stdout + r.stderr).decode("utf-8"), r.returncode
        return self.out.splitlines()[-1].replace("brain-verify: ", "")

    def night(self, last=None, **how):
        """(what is down, how many nights in a row) after a night's proof, the one before having written `last`."""
        p = self.home / ".brain-in-a-box" / "search.json"
        if last:
            p.write_text(json.dumps(last), encoding="utf-8")
        self.verify("--night", str(self.vault), **how)
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        return d.get("down"), d.get("nights")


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

    def test_a_base_that_is_gone_is_left_to_the_night(self):
        self.note("Decisions/2026-09-14-lens.md", LENS)
        self.gbrain([row("decisions/2026-09-14-lens", LENS)])
        base = self.home / ".gbrain" / "brain.pglite"
        (self.home / ".gbrain" / "config.json").write_text(json.dumps({"engine": "pglite", "database_path": str(base)}))
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[words] Decisions/2026-09-14-lens.md"])
        self.assertIn(" by words alone (gbrain's base is gone, the next night makes another one) in ", self.first)
        self.gbq("query", "Who polishes the lens?", "--json")
        self.assertEqual((self.out, self.code, self.called()), ("", 1, None))
        self.note("PG_VERSION", "17\n", root=base)
        self.assertEqual(self.gbq("query", "Who polishes the lens?"), ["[0.50] Decisions/2026-09-14-lens.md"])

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


@unittest.skipIf(WINDOWS, "the stand-in for gbrain is a shell script")
class Proof(Home):
    def test_the_notes_changed_last_come_back_and_the_meaning_works(self):
        rows = self.installed()
        for found in (rows, rows[1:2]):   # gbrain has a rank for each note: one that it puts in its first five is enough
            self.gbrain(found)
            self.assertEqual(self.verify(), "search by meaning works")
            self.assertEqual((self.out.splitlines()[0], self.code), (
                "brain-verify: ok, asked for, the notes changed last came back: "
                "Decisions/2026-09-14-crane.md, Team/keeper.md, Projects/lens.md", 0))

    def test_what_is_down_and_what_to_do_about_it(self):
        self.installed()
        for gbrain, said in (
                (dict(rows=[], err="Error [embedding_auth_failed]: (HTTP 401)"), "its key was refused. Make a new key on "),
                (dict(rows=[], err="query embeds failed: timed out"), "its service does not answer, or has no credit left. "),
                (dict(rows="", code=1), "gbrain failed. Run the installer again; "),
                (dict(rows=[row("projects/before", "What this note says", 0.6)]),
                 "gbrain has not read the notes changed last. Run the installer again; ")):
            with self.subTest(said):
                self.gbrain(**gbrain)
                self.assertIn("search by meaning is down: " + said, self.verify())
                self.assertEqual(self.code, 0, self.out)

    def test_a_key_in_a_note_stays_out_of_the_question(self):
        self.gbrain(self.installed())
        key = "sk-canary-" + "A1b2C3d4" * 3 + "-0042/" + "abcdefghijklm" * 2
        p = self.note("Projects/lens 2026.md", "# The lens\n\nThe key the maker of the lens gave us, one for the two: %s\n" % key)
        os.utime(str(p), (1700000001.5, 1700000001.5))   # the third to be asked for: the stand-in keeps the last
        self.verify()
        self.assertEqual(self.called()[-1], "Projects lens 2026 The key the maker of gave us one for two sk canary")

    def test_names_that_hold_a_bracket_or_md_twice(self):
        self.installed()
        names = "[2026] Balance.md", "Projects/README.md copy.md", "Projects/lens.md.md"
        for i, name in enumerate(names):
            p = self.note(name, "# The title\n\nWhat the keeper of the lighthouse says of it, and no other does.\n")
            os.utime(str(p), (1700000010 - i, 1700000010 - i))
        self.verify()
        self.assertEqual((self.out.splitlines()[0], self.code), (
            "brain-verify: ok, asked for, the notes changed last came back: " + ", ".join(names), 0))

    def test_a_note_that_does_not_come_back(self):
        self.gbrain(self.installed())
        # As gbq answered before: the installer keeps one that was edited.
        self.program(".local/bin/gbq", "#!/bin/sh\necho '[0.86] [vault] projects/lens#line=2-4 -- a'\n"
                                       "echo '[0.71] Team/keeper.md#chunk0  see Decisions/2026-09-14-crane.md'\n")
        self.assertEqual(self.verify(), "asked for, Decisions/2026-09-14-crane.md did not come back. gbq said: "
                                        "[0.86] [vault] projects/lens#line=2-4 -- a")
        self.assertEqual(self.code, 1)
        self.program(".local/bin/gbq", "#!/bin/sh\necho '[gbrain] skipped projects/lens.md' >&2\nexit 3\n")
        self.assertIn("Projects/lens.md did not come back. gbq said: [gbrain] skipped projects/lens.md", self.verify())
        self.assertTrue(self.verify(network="slow").endswith(" did not come back. gbq said: gbq did not answer in 90 s"), self.out)
        (self.home / ".local" / "bin" / "gbq").unlink()
        self.assertTrue(self.verify().endswith(" did not come back. gbq said: FileNotFoundError (No such file or directory)"), self.out)
        self.assertNotIn("lighthouse", self.out)   # what the notes say stays out of the logs

    def test_the_search_by_words_down_is_no_proof_even_when_gbrain_answers(self):
        self.gbrain(self.installed())
        with open(str(self.kit / "brain_search.py"), "a", encoding="utf-8") as f:
            f.write("\ndef ask(*_):\n    raise OSError('no such module: fts5')\n")
        self.assertIn("did not come back. gbq said: Found by meaning alone in ", self.verify())
        self.assertEqual(self.code, 1)

    def test_the_bad_nights_in_a_row_are_counted_once_a_day(self):
        rows = self.installed()
        self.gbrain([], err="Error [embedding_auth_failed]: (HTTP 401)")
        self.assertEqual((self.night(), self.night()), (("key", 1), ("key", 1)))
        self.assertEqual(self.night({"date": "2026-12-01T04:10:00", "down": "service", "nights": 3}), ("key", 4))
        self.assertNotIn("waited", self.out)
        self.gbrain("", code=1)   # another program may just have had the base: asked again a minute later
        self.assertEqual(self.night(), ("gbrain", 4))
        self.assertIn("waited 61", self.out)
        self.gbrain(rows)
        self.assertEqual(self.night(), ("", 0))
        self.program(".local/bin/gbq", "#!/bin/sh\n")
        self.assertEqual(self.night(), ("notes", 1))

    def test_a_night_that_proves_nothing_is_not_kept(self):
        self.installed()
        self.gbrain([], err="query embeds failed: Unable to connect")
        self.assertEqual(self.night(network="offline"), (None, None))
        self.assertIn("waited 61", self.out)
        self.vault.rename(self.home / "elsewhere")
        self.assertEqual((self.night(), self.code), ((None, None), 1))
        self.assertIn("no note to ask for", self.out)
        self.note("Untitled.md", "")
        self.assertEqual((self.night(), self.code), ((None, None), 3), "a new vault: nothing is down")
        self.assertIn("no note to ask for", self.out)
        if os.geteuid():   # root opens everything
            self.note("Projects/closed.md", LENS).chmod(0)
            self.assertEqual((self.night(), self.code), ((None, None), 1))
            self.assertIn("Permission denied", self.out)
        shutil.rmtree(str(self.vault))
        self.verify(str(self.home / "elsewhere"))
        self.assertEqual(self.code, 0, self.out)
        (self.home / "elsewhere").rename(self.vault)
        self.assertEqual(self.night(), ("service", 1))


class Alone(Home):
    """No gbrain, on the three systems."""

    def test_without_a_key_nothing_is_missed(self):
        self.installed()
        (self.home / ".bun" / "bin" / "gbrain").unlink()
        for set_up in (True, False):
            self.key(False)
            if not set_up:
                (self.home / ".gbrain" / "config.json").unlink()
            self.assertEqual(self.night(), ("", 0))
            self.assertIn("search by words only: this brain has no Voyage key", self.out)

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
