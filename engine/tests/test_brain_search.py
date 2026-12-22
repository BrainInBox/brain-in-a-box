"""The search by words (engine/search/brain_search.py): what was written a moment ago is found, in any
script, whatever state the index is in and however many agents ask at once; and an exam with a floor.

    python3 -I -m unittest discover -s engine/tests -p 'test_brain_search.py' -v
"""
import importlib.util
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SEARCH = HERE.parent / "search" / "brain_search.py"
WINDOWS = os.name == "nt"
ROOT = not WINDOWS and os.geteuid() == 0


def load():
    spec = importlib.util.spec_from_file_location("brain_search_under_test", str(SEARCH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Vault(unittest.TestCase):
    """A made-up home with a vault in it, and brain_search.py run the way gbq and the installer run it."""

    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp(prefix="biab-words-")))
        self.addCleanup(shutil.rmtree, str(self.home), True)
        self.vault = self.home / "Documents" / "Brain"
        self.vault.mkdir(parents=True)
        self.index = self.home / ".brain-search" / "index.db"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home))

    def note(self, path, text, root=None):
        p = (root or self.vault) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def run_search(self, *args, **env):
        return subprocess.run([sys.executable, "-I", str(SEARCH), *args], env=dict(self.env, **env), cwd=str(self.home),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    def hits(self, question, **env):
        r = self.run_search("query", question, "--json", **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.decode("utf-8"))["hits"]

    def paths(self, question, **env):
        return [h["path"] for h in self.hits(question, **env)]


class Index(Vault):
    def test_a_note_is_found_as_it_is_now(self):
        self.note("Projects/atlas.md", "# Atlas\n\nThe harbour crane.\n")
        self.run_search("index")
        note = self.note("Projects/lighthouse.md", "# Lighthouse\n\nThe keeper repairs the lens.\n")
        self.assertEqual(self.paths("keeper"), ["Projects/lighthouse.md"])
        note.write_text("# Lighthouse\n\nNobody repairs the foghorn any more.\n", encoding="utf-8")
        self.assertEqual((self.paths("keeper"), self.paths("foghorn")), ([], ["Projects/lighthouse.md"]))
        note.rename(self.vault / "beacon.md")
        self.assertEqual(self.paths("foghorn"), ["beacon.md"])
        (self.vault / "beacon.md").unlink()
        self.assertEqual(self.paths("foghorn"), [])

    def test_a_damaged_index_is_built_again(self):
        for i in range(60):
            self.note("Resources/n%d.md" % i, "# N%d\n\nWord%d and more of the same.\n" % (i, i))
        self.assertEqual(self.paths("word7"), ["Resources/n7.md"])
        whole = self.index.read_bytes()
        torn = whole[:len(whole) // 2] + b"\0" * (len(whole) // 2)
        for content in (b"", b"not an index", whole[:len(whole) // 3], torn, None):
            with self.subTest(content if content is None else content[:12]):
                self.index.unlink()
                if content is not None:
                    self.index.write_bytes(content)
                self.assertEqual(self.paths("word7"), ["Resources/n7.md"])
                self.assertEqual(json.loads(self.run_search("health").stdout)["count"], 60)

    def test_an_index_of_another_version_is_built_again(self):
        self.note("a.md", "The keeper.\n")
        self.paths("keeper")
        with closing(sqlite3.connect(str(self.index))) as db:
            db.execute("update note set title = 'old'")
            db.execute("pragma user_version = 999")
            db.commit()
        self.assertEqual(self.hits("keeper")[0]["title"], "a")

    @unittest.skipIf(WINDOWS or ROOT, "a folder's mode stops neither of them")
    def test_a_folder_that_may_not_be_written(self):
        self.note("a.md", "The keeper.\n")
        self.index.parent.mkdir(mode=0o500)
        self.addCleanup(self.index.parent.chmod, 0o700)
        self.assertEqual(self.paths("keeper"), ["a.md"])
        self.assertEqual(os.listdir(str(self.index.parent)), [])
        r = self.run_search("index")
        self.assertEqual((r.returncode, b"index.db" in r.stderr), (1, True), r)

    @unittest.skipIf(WINDOWS or ROOT, "a file's mode stops neither of them")
    def test_an_index_that_may_only_be_read_answers_with_what_it_holds(self):
        self.note("a.md", "The keeper.\n")
        self.paths("keeper")
        self.index.chmod(0o400)
        self.index.parent.chmod(0o500)
        self.addCleanup(self.index.parent.chmod, 0o700)
        self.note("b.md", "The keeper too.\n")
        r = self.run_search("query", "keeper", "--json")
        self.assertEqual([h["path"] for h in json.loads(r.stdout)["hits"]], ["a.md"])
        self.assertIn(b"readonly", r.stderr)

    def test_fifteen_agents_at_once_on_a_first_day(self):
        for i in range(450):
            self.note("Resources/n%d.md" % i, "# N%d\n\n%s\n" % (i, "The harbour crane lifts what the keeper left. " * 30))
        self.note("Projects/lighthouse.md", "The foghorn.\n")
        runs = [subprocess.Popen([sys.executable, "-I", str(SEARCH), "query", "foghorn", "--json"], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(15)]
        for r in runs:
            out, err = r.communicate(timeout=120)
            self.assertEqual((r.returncode, [h["path"] for h in json.loads(out)["hits"]]), (0, ["Projects/lighthouse.md"]), err)
        self.assertEqual(json.loads(self.run_search("health").stdout)["count"], 451)
        self.assertEqual(self.paths("foghorn"), ["Projects/lighthouse.md"])

    def test_while_another_agent_writes_the_index_answers_with_what_it_holds(self):
        self.note("a.md", "The keeper.\n")
        self.paths("keeper")
        self.note("b.md", "The keeper too.\n")
        bs = load()
        with closing(sqlite3.connect(str(self.index), isolation_level=None)) as other, \
                mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(bs, "WAIT", 0.1):
            other.execute("begin immediate")
            hits, _, behind = bs.ask("keeper")
            self.assertEqual(([h.note.page for h in hits], behind), (["a"], "database is locked"))
            other.execute("rollback")
            hits, _, behind = bs.ask("keeper")
            self.assertEqual((sorted(h.note.page for h in hits), behind), (["a", "b"], ""))

    def test_one_answer_reads_one_moment_of_the_index(self):
        note = self.note("a.md", "The keeper.\n")
        bs = load()
        search = bs.search

        def meanwhile(*args):
            note.write_text("Rewritten.\n", encoding="utf-8")
            with closing(sqlite3.connect(str(self.index), timeout=0, isolation_level=None)) as other:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    other.execute("delete from note")
            return search(*args)

        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(bs, "search", meanwhile):
            self.assertEqual([h.note.page for h in bs.ask("keeper")[0]], ["a"])

    @unittest.skipIf(WINDOWS, "Windows keeps no such mode")
    def test_the_index_is_its_owners_alone_and_the_former_one_goes(self):
        self.note("a.md", "The keeper.\n")
        self.index.parent.mkdir()
        (self.index.parent / "index.json").write_text("{}", encoding="utf-8")
        old = os.umask(0)
        try:
            self.paths("keeper")
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(self.index.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(str(self.index.parent)), ["index.db"])

    def test_index_leaves_nothing_of_what_a_note_no_longer_says(self):
        note = self.note("a.md", "The door: correcthorsebattery.\n" + "The keeper. " * 200)
        self.run_search("index")
        self.assertIn(b"correcthorsebattery", self.index.read_bytes())
        note.write_text("The door: ****.\n" + "The keeper. " * 200, encoding="utf-8")
        r = self.run_search("index")
        self.assertEqual((r.returncode, b"correcthorsebattery" in self.index.read_bytes()), (0, False), r.stderr)
        self.assertIn("indexé 1 notes depuis %s" % self.vault, r.stdout.decode("utf-8"))

    def test_no_vault_is_said(self):
        r = self.run_search("query", "keeper", BRAIN_DIR=str(self.home / "nowhere"))
        self.assertEqual((r.returncode, b"nowhere" in r.stderr, r.stdout), (1, True, b""))

    @unittest.skipIf(WINDOWS or ROOT, "a folder's mode stops neither of them")
    def test_a_vault_that_may_not_be_read_is_not_an_empty_one(self):
        self.note("a.md", "The keeper.\n")
        self.paths("keeper")
        self.vault.chmod(0)
        self.addCleanup(self.vault.chmod, 0o700)
        r = self.run_search("query", "keeper", "--json")
        self.assertEqual([h["path"] for h in json.loads(r.stdout)["hits"]], ["a.md"])
        self.assertIn(b"Permission denied", r.stderr)


class Notes(Vault):
    def test_what_is_a_note(self):
        for path in ("Skills/invoice.md", "Projects/atlas/README.md", "2026-01-02.MD"):
            self.note(path, "The keeper.\n")
        for path in (".obsidian/x.md", "node_modules/p/x.md", "Decisions/_template.md", ".hidden.md", "note.txt",
                     "README.md", "CLAUDE.md", "Decisions/README.md"):
            self.note(path, "The keeper.\n")
        self.assertEqual(sorted(self.paths("keeper")), ["2026-01-02.MD", "Projects/atlas/README.md", "Skills/invoice.md"])

    @unittest.skipIf(WINDOWS, "links need a right there")
    def test_a_link_is_not_followed_out_of_the_vault(self):
        outside = self.note("secret.md", "The keeper's own.\n", self.home)
        os.symlink(str(outside), str(self.vault / "innocent.md"))
        os.symlink(str(self.home), str(self.vault / "folder"))
        self.assertEqual(self.paths("keeper"), [])

    @unittest.skipIf(WINDOWS or sys.platform == "darwin", "no such name there")
    def test_a_name_that_is_not_text(self):
        with open(os.path.join(os.fsencode(str(self.vault)), b"caf\xe9.md"), "w") as f:
            f.write("The keeper.\n")
        self.note("a.md", "The keeper.\n")
        self.assertEqual(self.paths("keeper"), ["a.md"])

    def test_every_script_and_every_accent(self):
        for path, text, question in (
                ("fr.md", "Le chêne séché à l'étuve.\n", "chene seche ETUVE"),
                ("ru.md", "Маяк ремонтирует смотритель.\n", "СМОТРИТЕЛЬ"),
                ("ar.md", "يصلح الحارس المنارة قبل الشتاء.\n", "المنارة"),
                ("hi.md", "रखवाला लालटेन ठीक करता है।\n", "लालटेन"),
                ("zh.md", "守塔人在冬天之前修理灯塔的透镜。\n", "谁修理灯塔?"),
                ("ja.md", "灯台守は嵐の前にレンズを直す。\n", "レンズは誰が直しますか"),
                ("ko.md", "등대지기는 폭풍 전에 렌즈를 고친다.\n", "렌즈"),
                ("th.md", "ผู้ดูแลประภาคารซ่อมเลนส์ก่อนพายุ\n", "ใครซ่อมเลนส์")):
            with self.subTest(path):
                note = self.note(path, "# N\n\n" + text)
                self.assertEqual(self.paths(question)[:1], [path])
                self.assertEqual(self.hits(question)[0]["snippet"], text.strip())
                note.unlink()

    def test_whatever_is_typed_is_a_question(self):
        self.note("a.md", "The keeper's OR gate, \"near\" the door.\n")
        for question in ('keeper NOT (door', '"keeper', "keeper*", "NEAR(keeper, 5) AND", "keeper's title:x", "x" * 9000 + " keeper"):
            with self.subTest(question[:20]):
                self.assertEqual(self.paths(question), ["a.md"])
        self.assertEqual(self.paths(" ".join("w%d" % i for i in range(3000)) + " keeper"), ["a.md"])
        for question in ("", "???", "\u0301", " \n"):
            with self.subTest(question):
                self.assertEqual(self.paths(question), [])

    def test_the_title_and_the_other_ways_to_ask_weigh_more(self):
        self.note("Projects/one.md", "# Lighthouse\n\nNothing else.\n")
        self.note("Projects/two.md", "# Harbour\n\nThe lighthouse is near.\n")
        self.assertEqual(self.paths("lighthouse")[0], "Projects/one.md")
        self.note("Projects/three.md", "---\naliases:\n  - how long do they take to pay\n  - \"payment terms\"\n---\n# Koffi\n\nNet 45.\n")
        self.note("Projects/four.md", "# Payroll\n\nThe terms of a payment, and who has to pay.\n")
        self.assertEqual(self.paths("payment terms")[0], "Projects/three.md")

    def test_a_note_that_was_replaced_is_last_and_says_so(self):
        old = "---\nstatus: %s\n%s---\n# Oak supplier\n\nOak supplier, oak supplier: the Morin sawmill.\n"
        self.note("Decisions/2026-02-10-oak.md", old % ("active", 'superseded_by: "[[2026-09-14-oak|new]]"\n'))
        self.note("Decisions/2026-03-01-oak.md", old % ("reversed  # too dear", ""))
        self.note("Decisions/2026-09-14-oak.md", "---\nstatus: active   # active | superseded | reversed\nsuperseded_by:\n"
                                                 "date: 2026-09-14\n---\n# Wood\n\nOak now comes from Les Aulnes.\n")
        hits = self.hits("oak supplier")
        self.assertEqual(hits[0]["path"], "Decisions/2026-09-14-oak.md")
        self.assertEqual({h["path"]: h["superseded"] for h in hits}, {
            "Decisions/2026-09-14-oak.md": None, "Decisions/2026-02-10-oak.md": "2026-09-14-oak", "Decisions/2026-03-01-oak.md": ""})
        self.assertEqual([h["date"] for h in hits][0], "2026-09-14")

    def test_a_title(self):
        for path, text, title in (("a.md", "Hello\n\n# The keeper  \n", "The keeper"),
                                  ("b.md", "The keeper's script:\n\n```sh\n# not a title\n```\n", "b"),
                                  ("c.md", "---\ntitle: The third keeper\n---\nHello\n", "The third keeper")):
            with self.subTest(path):
                self.note(path, text)
                self.assertEqual({h["path"]: h["title"] for h in self.hits("keeper")}[path], title)

    def test_a_long_note_is_one_answer_with_the_passage_that_answers(self):
        filler = "The harbour crane lifts crates of oranges at dawn. " * 200
        self.note("Resources/long.md", "# Port\n\n%s\n\nThe foghorn sounds every ninety seconds.\n\n%s" % (filler, filler))
        (hit,) = self.hits("How often does the foghorn sound?")
        self.assertIn("every ninety seconds", hit["snippet"])
        self.assertLessEqual(len(hit["snippet"]), 330)
        self.assertEqual(len(self.hits("crane")), 1)

    def test_the_teams_vault_too(self):
        team = self.home / "Documents" / "BrainCo"
        shared = self.note("Decisions/pricing.md", "The foghorn price.\n", team)
        self.note("Projects/mine.md", "The foghorn sound.\n")
        self.assertEqual(sorted(self.paths("foghorn")), sorted([str(shared), "Projects/mine.md"]))

    def test_only_a_folder_named_in_full_is_the_vault(self):
        self.note("a.md", "The keeper.\n")
        self.note("Planted/b.md", "The keeper.\n", self.home)
        self.assertEqual(self.paths("keeper", BRAIN_DIR="Planted", BRAIN_SEARCH_INDEX="planted.db"), ["a.md"])
        self.assertFalse((self.home / "planted.db").exists())

    def test_the_names_gbrain_gives_its_pages(self):
        # Read in gbrain's own code (slugifySegment, src/core/sync.ts).
        bs = load()
        for path, page in (("Projects/Atlas.md", "projects/atlas"), ("Clients/École de voile.md", "clients/ecole-de-voile"),
                           ("Notes/A & B -- (v2).md", "notes/a-b-v2"), ("x/été_2026.v1.md", "x/ete_2026.v1"),
                           ("日本/灯台.md", "日本/灯台"), ("a/-b-.md", "a/b"), ("Маяк.md", "маяк"), ("a/!!.md", "a"),
                           ("Espaces ℝ.md", "espaces")):
            with self.subTest(path):
                self.assertEqual(bs.page_name(path), page)


class Exam(unittest.TestCase):
    """Forty notes, fifty questions, with a floor a little under what the search does today."""

    @classmethod
    def setUpClass(cls):
        cls.bs = load()
        cls.home = os.path.realpath(tempfile.mkdtemp(prefix="biab-exam-"))
        exam = json.loads((HERE / "fixtures" / "exam.json").read_text(encoding="utf-8"))
        cls.vault = os.path.join(cls.home, "Documents", "Brain")
        for path, text in exam["notes"].items():
            path = os.path.join(cls.vault, *path.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        cls.questions = exam["questions"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.home, True)

    def marks(self, with_words):
        """The right note first, among five, among five and called sure, the answer to be read in an excerpt;
        not sure when no note answers."""
        bs, first, five, sure, told, refused = self.bs, 0, 0, 0, 0, 0
        env = {k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}
        with mock.patch.dict(os.environ, dict(env, HOME=self.home, USERPROFILE=self.home), clear=True):
            for q in self.questions:
                asked = q["ask"] + (" " + q["words"] if with_words else "")
                hits = bs.ask(asked)[0]
                right = [bs.shown(h.note.path, self.vault) in q["notes"] for h in bs.in_force_first(hits)]
                first += right[:1] == [True]
                five += any(right)
                sure += any(right) and bs.sure(hits, asked)
                told += any(k.lower() in h.text.lower() for h in hits for k in q.get("holds", ()))
                refused += not q["notes"] and not bs.sure(hits, asked)
        return first, five, sure, told, refused

    def test_with_the_words_an_agent_adds(self):
        first, five, sure, told, refused = marks = self.marks(True)
        self.assertTrue(first >= 28 and five >= 38 and sure >= 31 and told >= 36 and refused >= 8, marks)

    def test_the_question_alone(self):
        first, five, sure, told, refused = marks = self.marks(False)
        self.assertTrue(first >= 11 and five >= 20 and sure >= 16 and told >= 18 and refused >= 8, marks)


if __name__ == "__main__":
    unittest.main()
