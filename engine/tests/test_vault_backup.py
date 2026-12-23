"""Tests of the vault's backup (engine/hooks/vault_backup.py, _sans_secret.py), on every system.

Each night runs on a vault, an origin and a HOME of its own, in a temporary folder. The only network is a
server of this machine.

    python3 -I -m unittest discover -s engine/tests -p 'test_vault_backup.py'
"""
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(os.path.dirname(HERE), "hooks")
sys.path.insert(0, HOOKS)
sys.path.insert(0, HERE)

import _sans_secret as last_look  # noqa: E402
import vault_backup  # noqa: E402
import vault_piege  # noqa: E402
from test_controle import CONTROLE, isolated_env, tree  # noqa: E402
from vault_piege import commit_all, git, init_repo, write  # noqa: E402

KEY = vault_piege.fake_secrets()["github"]
LINE = "GITHUB_TOKEN=%s\n" % KEY
OTHER_LINE = LINE.replace("a1B2", "c3D4")
# Asked for with an argument, it leaves the work to a program of its own, as git does for the network.
LASTING = """import subprocess, sys, time
if sys.argv[1:]:
    subprocess.Popen([sys.executable, sys.argv[0]]).wait()
for _ in range(300):
    with open(sys.argv[0] + ".lasts", "a") as f:
        f.write("x")
    time.sleep(.1)
"""


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="backup-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.vault, self.origin = os.path.join(self.tmp, "Mon cerveau é"), os.path.join(self.tmp, "origin.git")
        self.state = os.path.join(self.tmp, "state")
        self.env = dict(isolated_env(os.path.join(self.tmp, "home")), BRAIN_CONTROLE_DIR=self.state, NO_PROXY="127.0.0.1")
        init_repo(self.vault)
        git(self.tmp, "init", "-q", "--bare", self.origin)
        git(self.vault, "remote", "add", "origin", self.origin)

    def program(self, name, *args):
        p = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, name)] + list(args), env=self.env,
                           capture_output=True, timeout=300)
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        self.assertNotIn(KEY, out)
        return p.returncode, out

    def night(self, vault=None):
        """What the night prints, and what it leaves for the morning."""
        code, out = self.program("vault_backup.py", vault or self.vault, "--wait", "0")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.state, "sauvegarde.json"), encoding="utf-8") as f:
            return out, json.load(f)

    def known(self, **changes):
        """sauvegarde.json, once these changes are written in it."""
        path = os.path.join(self.state, "sauvegarde.json")
        with open(path, encoding="utf-8") as f:
            known = dict(json.load(f), **changes)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(known, f)
        return known

    def saved(self):
        out = git(self.origin, "ls-tree", "-r", "--name-only", "-z", "main").stdout.decode("utf-8")
        return sorted(out.split("\0")[:-1])


class Night(Bench):
    def test_a_file_with_a_key_stays_out_and_the_rest_is_sent(self):
        with_a_key = [".env", "Clippings/page.html", "config.json", "export.csv", "note à part.md", "tableau.canvas",
                      "windows.txt"]
        for rel in with_a_key:
            write(self.vault, rel, LINE)
        write(self.vault, "windows.txt", None, raw=LINE.encode("utf-16"))   # as "> windows.txt" writes it there
        write(self.vault, "photo.png", None, raw=b"\x89PNG\0" + bytes(range(256)))
        write(self.vault, "a.md", "# A\n")
        init_repo(os.path.join(self.vault, "clone"))
        git(os.path.join(self.vault, "clone"), "commit", "-q", "--allow-empty", "-m", "x")
        before = tree(self.vault)
        _, known = self.night()
        self.assertEqual(sorted(known["ecartes"]), with_a_key)
        self.assertEqual(self.saved(), ["a.md", "clone", "photo.png"])
        self.assertEqual(tree(self.vault), before, "no file is touched")

        write(self.vault, "a.md", "# A\n" + LINE)
        write(self.vault, "b.md", "# B\n")
        _, known = self.night()
        self.assertIn("a.md", known["ecartes"])
        self.assertEqual(git(self.origin, "show", "main:a.md").stdout, b"# A\n", "its last version without the key")
        self.assertIn("b.md", self.saved())
        everything = git(self.origin, "cat-file", "--batch-all-objects", "--batch").stdout
        self.assertNotIn(KEY.encode(), everything)

        write(self.vault, "a.md", "# A\n\nmore\n")
        _, known = self.night()
        self.assertNotIn("a.md", known["ecartes"])
        self.assertEqual(git(self.origin, "show", "main:a.md").stdout, b"# A\n\nmore\n")

    def test_a_table_of_passwords_stays_out(self):
        word = vault_piege.fake_secrets()["password"]
        for name, text in (
                ("Chrome.csv", "name,url,username,password,note\nx,https://x.example/,me,%s,\n"),
                ("Firefox.csv", '"url","username","password","timePasswordChanged"\n"https://x.example","me","%s","17"\n'),
                ("Safari.CSV", "Title,URL,Username,Password,Notes,OTPAuth\nx,https://x.example/,me,%s,,\n"),
                ("Bitwarden.csv", 'name,notes,login_password\nx,"two\nlines, and a comma",%s\n'),
                ("Excel.csv", "sep=;\r\nMes comptes;;\r\nSite;Code;Mot de passe\r\nx, y;;%s\r\n"),
                ("claves.tsv", "Sitio\tContraseña\nx\t%s\n"), ("Passwörter.csv", "Seite;Passwort\nx;%s\n"),
                ("senhas.csv", "Site;Senha\nx;%s\n"),
                ("note.md", "# Accounts\n\n| Site | **Mot de passe** |\n|---|:---:|\n| a \\| b | `%s` |\n"),
                ("callout.md", "> | Site | MDP |\r\n> |---|---|\r\n> | x | %s |\r\n")):
            self.assertEqual(last_look.passwords(name, text % word), [word], name)
        for name, text in (
                ("clients.csv", "name,city\nx,y\n"), ("empty.csv", "url,password\nhttps://x.example/,\n"),
                ("tasks.csv", "Task,State\nChange my password,some other day\n"),
                ("dates.csv", "url,timePasswordChanged\nhttps://x.example/,1700000000000\n"),
                ("apps.md", "| | 1Password | Bitwarden |\n|---|---|---|\n| Price | not free | nothing |\n"),
                ("masked.md", "| Site | Password |\n|---|---|\n| x | •••••••• |\n| y | no |\n| z | [REDACTED] |\n"),
                ("prose.md", "a | password\n\n---\n\nb | something else\n")):
            self.assertEqual(last_look.passwords(name, text), [], name)

        write(self.vault, "Chrome Passwords.csv", "name,url,username,password,note\nx,https://x.example/,me,%s,\n" % word)
        write(self.vault, "Comptes.md", "| Site | Mot de passe |\n|---|---|\n| x | %s |\n" % word)
        write(self.vault, "clients.csv", "name,city\nx,y\n")
        self.assertEqual(sorted(self.night()[1]["ecartes"]), ["Chrome Passwords.csv", "Comptes.md"])
        self.assertEqual(self.saved(), ["clients.csv"])

    def test_what_they_say_is_no_key_is_sent(self):
        write(self.vault, "doc.md", LINE)
        self.assertEqual(self.night()[1]["ecartes"], ["doc.md"])
        code, out = self.program("controle.py", "pas-une-cle", "doc.md", "--brain", self.vault)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.night()[1]["ecartes"], self.saved()), ([], ["doc.md"]))

        write(self.vault, "team.csv", "site,password\na.example,first-word\nb.example,second-word\n")
        code, out = self.program("controle.py", "pas-une-cle", "team.csv", "--brain", self.vault)
        self.assertEqual((code, "2 valeurs" in out, "lignes 2, 3" in out), (1, True, True), "one may be real: " + out)
        self.assertNotIn("first-word", out)
        self.assertEqual(self.night()[1]["ecartes"], ["team.csv"])
        code, out = self.program("controle.py", "pas-une-cle", "team.csv", "--toutes", "--brain", self.vault)
        self.assertEqual((code, "2 valeurs" in out), (0, True), out)
        self.assertEqual((self.night()[1]["ecartes"], self.saved()), ([], ["doc.md", "team.csv"]))

    def test_a_file_their_gitignore_names_is_no_longer_told_about(self):
        names = ["Comptes [moi].csv", "autres.csv"]
        write(self.vault, "a.md", "# A\n")   # a vault without a note is not looked at
        for text in ("site,password\n", "site,password\nx,%s\n" % vault_piege.fake_secrets()["password"]):
            for name in names:
                write(self.vault, name, text)
            known = self.night()[1]
        self.assertEqual(sorted(known["ecartes"]), names)
        write(self.vault, ".gitignore", "/Comptes \\[moi\\].csv\n")
        self.assertEqual(self.night()[1]["ecartes"], ["autres.csv"])
        for name in names:   # git had them already: it goes on reading them
            self.assertEqual(git(self.origin, "show", "main:" + name).stdout, b"site,password\n", name)

    def test_a_key_git_already_has_is_found_once_it_can_leave(self):
        git(self.vault, "remote", "remove", "origin")
        write(self.vault, "old.md", LINE)
        write(self.vault, "a.md", "# A\n")
        commit_all(self.vault)
        self.assertFalse(self.night()[1].get("partis"), "it never left this computer")
        git(self.vault, "remote", "add", "origin", self.origin)
        self.assertEqual(self.night()[1]["partis"], ["old.md"])
        write(self.vault, "new.md", LINE)
        commit_all(self.vault)   # by an agent, or a plugin of Obsidian's
        self.assertEqual(self.night()[1]["partis"], ["old.md", "new.md"])
        write(self.vault, "a.md", "# A\n\nmore\n")
        write(self.vault, "old.md", LINE + "more\n")
        commit_all(self.vault)
        self.assertEqual(self.night()[1]["partis"], ["old.md", "new.md"], "the same key")
        write(self.vault, "old.md", OTHER_LINE)
        commit_all(self.vault)
        self.assertEqual(self.night()[1]["partis"], ["old.md", "new.md", "old.md"], "another one")

    def test_a_key_is_said_to_have_left_once_origin_has_it(self):
        write(self.vault, "a.md", LINE)
        commit_all(self.vault)
        os.rename(self.origin, self.origin + "-away")
        self.assertFalse(self.night()[1].get("partis"))
        os.rename(self.origin + "-away", self.origin)
        self.assertEqual(self.night()[1]["partis"], ["a.md"])
        write(self.vault, "b.md", LINE)
        commit_all(self.vault)
        git(self.vault, "push", "-q", "origin", "HEAD")   # by the person, or a plugin of Obsidian's
        os.rename(self.origin, self.origin + "-away")
        self.assertEqual(self.night()[1]["partis"], ["a.md", "b.md"])

    def test_since_when_something_waits_to_be_sent(self):
        write(self.vault, "a.md", "# A\n")
        self.assertNotIn("retard", self.night()[1])
        os.rename(self.origin, self.origin + "-away")
        self.assertNotIn("retard", self.night()[1], "origin has it all")
        write(self.vault, "b.md", "# B\n")
        self.assertRegex(self.night()[1]["retard"], r"^\d{4}-\d\d-\d\d$")
        self.known(retard="2026-10-14")
        self.assertEqual(self.night()[1]["retard"], "2026-10-14")
        os.rename(self.origin + "-away", self.origin)
        self.assertNotIn("retard", self.night()[1])
        self.assertEqual(self.saved(), ["a.md", "b.md"])
        write(self.vault, "c.md", "# C\n")
        self.program("vault_backup.py", self.vault, "--no-network")
        self.assertIn("retard", self.known())
        git(self.vault, "remote", "remove", "origin")
        self.assertNotIn("retard", self.night()[1])

    def test_a_vault_without_a_repository_of_its_own(self):
        write(self.vault, "a.md", "# A\n")
        self.night()
        known = self.known(ailleurs=True)
        self.program("vault_backup.py", self.vault, "--git", os.path.join(self.tmp, "no git here"))
        self.assertEqual(self.known(), dict(known, souci="pas_enregistre"), "it has one, git is what is missing")
        os.rename(os.path.join(self.vault, ".git"), os.path.join(self.tmp, "git-away"))
        write(self.vault, "b.md", "# B\n")
        known = self.night()[1]
        self.assertEqual((known["depot"], known["ailleurs"], known.get("souci")), ("aucun", True, None))
        init_repo(self.tmp)
        self.assertEqual(self.night()[1]["depot"], "plus-grand")
        self.assertEqual(git(self.tmp, "ls-files").stdout + git(self.tmp, "for-each-ref").stdout, b"", "left as it was")
        os.rename(os.path.join(self.tmp, "git-away"), os.path.join(self.vault, ".git"))
        self.assertNotIn("depot", self.night()[1])
        self.assertEqual(self.saved(), ["a.md", "b.md"])

    def test_what_takes_too_long_is_stopped_with_all_it_started(self):
        program, start = write(self.tmp, "lasting.py", LASTING), time.monotonic()
        self.assertEqual(last_look.run([sys.executable, program, "go"], 5)[0], 124)
        self.assertLess(time.monotonic() - start, 25)
        size = os.path.getsize(program + ".lasts")
        time.sleep(1)
        self.assertEqual(os.path.getsize(program + ".lasts"), size)

    def test_nothing_is_saved_when_the_look_fails(self):
        write(self.vault, "a.md", "# A\n")
        commit_all(self.vault)
        head = git(self.vault, "rev-parse", "HEAD").stdout
        write(self.vault, "a.md", LINE)
        with mock.patch.object(last_look, "find_secrets", side_effect=RuntimeError("x")), \
                mock.patch("builtins.print"):
            self.assertIsNone(last_look.save(last_look.Git("git", self.vault), "night", self.state))
        self.assertEqual(git(self.vault, "rev-parse", "HEAD").stdout, head)
        self.assertEqual(git(self.vault, "diff", "--cached", "--name-only").stdout, b"")

    def test_the_installers_first_commit(self):
        write(self.vault, "a.md", "# A\n")
        write(self.vault, ".env", LINE)
        code, out = self.program("_sans_secret.py", self.vault, "brain init")
        self.assertEqual((code, out.split()[-1]), (0, ".env"))
        self.assertEqual(git(self.vault, "ls-files").stdout, b"a.md\n")
        self.assertEqual(self.program("_sans_secret.py", os.path.join(self.tmp, "home"), "x")[0], 1, "not a repository")


class Trouble(Bench):
    """What the night could not do is left for the morning, and done as soon as it can be."""

    def setUp(self):
        super().setUp()
        write(self.vault, "a.md", "# A\n")
        self.assertIsNone(self.night()[1]["souci"])

    def head(self):
        return git(self.vault, "rev-parse", "HEAD").stdout

    def test_two_versions_left_half_way(self):
        git(self.vault, "checkout", "-q", "-b", "phone")
        write(self.vault, "a.md", "# A, on the phone\n")
        commit_all(self.vault)
        git(self.vault, "checkout", "-q", "main")
        write(self.vault, "a.md", "# A, here\n")
        commit_all(self.vault)
        git(self.vault, "merge", "-q", "phone", check=False)
        write(self.vault, "b.md", "# B\n")
        head = self.head()
        self.assertEqual((self.night()[1]["souci"], self.head()), ("fusion", head))
        write(self.vault, "a.md", "# A, both\n")
        commit_all(self.vault)
        self.assertEqual((self.night()[1]["souci"], self.saved()), (None, ["a.md", "b.md"]))

    def test_a_commit_refused(self):
        refuses = write(self.vault, ".git/hooks/pre-commit", "#!/bin/sh\nexit 1\n")
        os.chmod(refuses, 0o755)
        write(self.vault, "b.md", "# B\n")
        head = self.head()
        self.assertEqual((self.night()[1]["souci"], self.head()), ("pas_enregistre", head))
        os.unlink(refuses)
        self.assertEqual((self.night()[1]["souci"], self.saved()), (None, ["a.md", "b.md"]))

    def test_a_person_who_signs_their_commits(self):
        git(self.vault, "config", "commit.gpgsign", "true")
        git(self.vault, "config", "gpg.program", os.path.join(self.tmp, "nobody to unlock the key"))
        write(self.vault, "b.md", "# B\n")
        self.assertEqual((self.night()[1]["souci"], self.saved()), (None, ["a.md", "b.md"]))

    def test_what_git_cannot_read_does_not_stop_the_rest(self):
        init_repo(os.path.join(self.vault, "clone"))   # without a commit, git refuses it
        write(self.vault, "b.md", "# B\n")
        self.assertEqual((self.night()[1]["souci"], self.saved()), ("pas_enregistre", ["a.md", "b.md"]))

    def test_a_vault_whose_notes_are_gone_is_not_saved_so(self):
        os.rename(os.path.join(self.vault, "a.md"), os.path.join(self.tmp, "a.md"))
        head = self.head()
        self.night()
        self.assertEqual((self.head(), self.saved()), (head, ["a.md"]))

    def test_notes_that_are_only_here(self):
        self.assertTrue(self.night()[1]["copie"])
        git(self.vault, "remote", "remove", "origin")
        self.assertFalse(self.night()[1]["copie"])
        code, out = self.program("controle.py", "sauvegarde", "--copie-ailleurs", "--brain", self.vault)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.night()[1]["copie"], "they say they have one")


class TwoMachines(Bench):
    MEMORY = "# Memory\n\n<!-- LINT:BEGIN -->\n> lint %s\n<!-- LINT:END -->\n\n## Recent context\n\n%s### 2026-10-14\n- x\n"

    def setUp(self):
        super().setUp()
        self.day(self.vault, "")
        self.night()
        self.other = os.path.join(self.tmp, "other machine")
        git(self.tmp, "clone", "-q", "-b", "main", "-c", "core.autocrlf=false", self.origin, self.other)

    def day(self, vault, name):
        """A day of work on one machine: a note of its own, and what the kit writes in the same files on each."""
        write(vault, "Profile/lessons.md", "# Lessons\n\n- **old** -> rule: x\n" + (
            name and "- **from %s** -> rule: y\n" % name))
        write(vault, "Profile/memory.md", self.MEMORY % (name, name and "### 2026-10-15\n- from %s\n\n" % name))
        write(vault, "Profile/controle.md", "# Report\n\nfrom %s\n" % name)
        if name:
            write(vault, "Projets/%s.md" % name, "# from %s\n" % name)
            write(vault, "Journal/2026-10-15.md", "# 2026-10-15 — Daily\n\n## Sessions\n\n- **09:00**\n  - from %s\n" % name)

    def read(self, vault, rel):
        with open(os.path.join(vault, *rel.split("/")), encoding="utf-8") as f:
            return f.read()

    def test_the_notes_of_both_end_up_on_both(self):
        self.day(self.vault, "here")
        self.day(self.other, "there")
        for vault in (self.vault, self.other, self.vault):
            self.assertIsNone(self.night(vault)[1]["souci"])
        self.assertEqual(tree(self.vault), tree(self.other))
        self.assertIn("Projets/here.md", tree(self.vault))
        self.assertIn("Projets/there.md", tree(self.vault))
        for rel in ("Profile/lessons.md", "Profile/memory.md", "Journal/2026-10-15.md"):
            text = self.read(self.vault, rel)
            self.assertIn("from here", text, rel)
            self.assertIn("from there", text, rel)
            self.assertNotIn("<<<<", text, rel)
        self.assertEqual(self.read(self.vault, "Profile/controle.md"), "# Report\n\nfrom there\n")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "home", ".brain-in-a-box", "vault.lock")),
                        "joined while the others may write")

    def test_a_note_changed_on_both_waits_for_the_person(self):
        for vault, text in ((self.vault, "# Plan, here\n"), (self.other, "# Plan, there\n")):
            write(vault, "Plan.md", text)
        write(self.other, "acces.env", LINE)
        self.assertIsNone(self.night()[1]["souci"])
        sent, before = git(self.origin, "rev-parse", "main").stdout, tree(self.other)
        for _ in range(2):
            self.assertEqual(self.night(self.other)[1]["souci"], "fusion")
            self.assertEqual(git(self.origin, "rev-parse", "main").stdout, sent)
            self.assertEqual(tree(self.other), before, "both versions as they were, the file with a key too")
        self.assertEqual(git(self.other, "show", "HEAD:Plan.md").stdout, b"# Plan, there\n", "still saved here")
        git(self.other, "merge", "-q", "origin/main", check=False)
        write(self.other, "Plan.md", "# Plan, both\n")
        git(self.other, "add", "Plan.md")
        git(self.other, "commit", "-q", "-m", "both")
        self.assertIsNone(self.night(self.other)[1]["souci"])
        self.assertEqual(git(self.origin, "show", "main:Plan.md").stdout, b"# Plan, both\n")

    def test_a_file_kept_out_of_git_here_is_not_replaced(self):
        theirs = [".env", "Comptes.md"]
        write(self.vault, ".gitignore", ".env\n.obsidian/\nComptes.md\n")
        for name in theirs + [".obsidian/app.json"]:
            write(self.vault, name, "here\n")
            write(self.other, name, "there\n")
        self.night(self.other)
        before = tree(self.vault)
        out, known = self.night()
        self.assertEqual((known["souci"], tree(self.vault)), ("fusion", before))
        self.assertIn("would replace it: .env, Comptes.md\n", out.replace("\r", ""))
        for name in theirs:
            os.rename(os.path.join(self.vault, name), os.path.join(self.tmp, name))
        self.assertIsNone(self.night()[1]["souci"], "what Obsidian writes again stops nothing")
        self.assertEqual([self.read(self.vault, name) for name in theirs], ["there\n"] * 2)

    def test_a_brain_begun_apart_waits_for_the_person(self):
        apart = os.path.join(self.tmp, "begun apart")
        init_repo(apart)
        git(apart, "remote", "add", "origin", self.origin)
        for name, text in ((".gitignore", "Comptes.md\n"), ("Comptes.md", "here\n"), ("a.md", "# A\n")):
            write(apart, name, text)
        write(self.vault, "Comptes.md", "there\n")
        self.night()
        before = tree(apart)
        out, known = self.night(apart)
        self.assertEqual((known["souci"], tree(apart)), ("fusion", before))
        self.assertIn("would replace it: Comptes.md\n", out.replace("\r", ""), "said before anyone joins them by hand")


class Site(http.server.SimpleHTTPRequestHandler):
    """The temporary folder, as a site that serves repositories: open to all, asking for a login, slow with those who
    do not say X-Me, or cut off for its next answers."""
    login, wait, cut, asked = False, 0, 0, ()

    def do_GET(self):
        site = type(self)
        site.asked += (self.path,)
        self.path = re.sub("^http://[^/]*", "", self.path)   # asked as a proxy
        time.sleep(0 if self.headers.get("X-Me") else self.wait)
        if self.cut:
            site.cut -= 1
            self.send_error(503)
        elif self.login:
            self.send_error(401)
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


class Public(Bench):
    def setUp(self):
        super().setUp()
        self.site = type("ThisSite", (Site,), {})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(self.site, directory=self.tmp))
        server.daemon_threads = True
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.address = "http://127.0.0.1:%d/origin.git" % server.server_port
        git(self.vault, "remote", "set-url", "origin", self.address)
        git(self.origin, "update-server-info")

    def test_nothing_goes_where_anyone_can_read(self):
        write(self.vault, "a.md", "# A\n")
        out, known = self.night()
        self.assertTrue(known["public"])
        self.assertIn("push REFUSED", out)
        self.assertNotIn("retard", known)
        self.assertEqual(git(self.vault, "rev-list", "--count", "HEAD").stdout.strip(), b"1", "still saved here")
        self.site.login = True
        out, known = self.night()
        self.assertFalse(known["public"])
        self.assertNotIn("REFUSED", out)
        self.assertIn("retard", known)

    def test_a_cut_does_not_say_who_can_read(self):
        write(self.vault, "a.md", "# A\n")
        self.site.cut = 2   # for the person and for a stranger, then the network is back
        out, known = self.night()
        self.assertTrue(known["public"])
        self.assertIn("push REFUSED", out)
        self.site.cut = 99
        self.assertTrue(self.night()[1]["public"], "as it was known")
        git(self.vault, "remote", "set-url", "origin", self.address.replace("origin", "another"))
        self.assertIsNone(self.night()[1]["public"], "nothing is known of another address")
        self.assertFalse([path for path in self.site.asked if "receive-pack" in path], "nothing was sent meanwhile")

    def test_a_key_anyone_can_read_is_said_at_once(self):
        write(self.vault, "a.md", LINE)
        commit_all(self.vault)
        git(self.vault, "remote", "set-url", "origin", self.origin)
        git(self.vault, "push", "-q", "origin", "HEAD")
        git(self.vault, "remote", "set-url", "origin", self.address)
        _, known = self.night()
        self.assertEqual((known["public"], known["partis"]), (True, ["a.md"]))

    def test_asked_through_the_persons_proxy(self):
        write(self.vault, "a.md", "# A\n")
        git(self.vault, "config", "http.proxy", self.address.replace("/origin.git", ""))
        git(self.vault, "remote", "set-url", "origin", "http://brain.invalid/origin.git")
        self.assertTrue(self.night()[1]["public"])

    def test_a_mute_site_does_not_hold_the_night(self):
        self.site.wait = 60
        start = time.monotonic()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(last_look.Git("git", self.vault).run("ls-remote", "origin", timeout=2)[0], 124)
        self.assertLess(time.monotonic() - start, 30)

    def test_a_slow_site_has_the_time_it_takes_with_the_person(self):
        self.site.wait = 1
        with mock.patch.dict(os.environ, self.env), mock.patch.object(vault_backup, "ASK_MAX", 1.5):
            self.assertTrue(vault_backup.public(last_look.Git("git", self.vault), None))

    def test_no_answer_in_time_changes_nothing(self):
        git(self.vault, "config", "http.extraHeader", "X-Me: 1")
        self.site.wait = 60
        with mock.patch.dict(os.environ, self.env), mock.patch.object(vault_backup, "ASK_MAX", 0.5):
            for before in (True, False):
                self.assertIs(vault_backup.public(last_look.Git("git", self.vault), before), before)

    def test_where_a_stranger_would_read_it(self):
        def ssh(cmd, timeout):
            host = {"github-perso": "github.com"}.get(cmd[-1], cmd[-1])
            return 0, ("user git\nhostname %s\nport 22\n" % host).encode(), b""
        with mock.patch.object(vault_backup, "which", return_value="ssh"), \
                mock.patch.object(last_look, "run", side_effect=ssh):
            for url, address in (
                    ("https://github.com/me/brain.git", "https://github.com/me/brain.git"),
                    ("https://me@github.com/me/brain.git", "https://github.com/me/brain.git"),
                    ("https://me@example.org:a@b@github.com/me/brain.git", "https://github.com/me/brain.git"),
                    ("git@github.com:me/brain.git", "https://github.com/me/brain.git"),
                    ("github-perso:me/brain.git", "https://github.com/me/brain.git"),
                    ("ssh://git@ssh.github.com:443/me/brain.git", "https://github.com/me/brain.git"),
                    ("ssh://git@git.example.org/me/brain.git", "https://git.example.org/me/brain.git"),
                    ("/Volumes/USB/brain.git", None), ("C:\\Users\\me\\brain.git", None), ("D:/brain.git", None),
                    ("file:///home/me/brain.git", None), ("../brain.git", None)):
                self.assertEqual(vault_backup.web_address(url), address, url)


if __name__ == "__main__":
    unittest.main()
