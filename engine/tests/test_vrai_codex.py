"""vrai-codex.sh, all but the account and the model: what it says, the home it makes for the trial, its verdict,
and nothing left behind. The Codex it finds is a stand-in that does with the kit's files what the real one does: it
runs the hook that was approved, searches with the gbq it was told of, and keeps the conversation in a rollout."""
import glob
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vrai-codex.sh")
CODEX = r'''#!%s
import json, os, re, shlex, subprocess, sys
LOG, KNOWS = %r, %r
home = os.environ["CODEX_HOME"]
with open(LOG, "a") as f:
    f.write(json.dumps([sys.argv[1:], home, sorted(os.environ)]) + "\n")
if len(sys.argv) != 2 or sys.argv[1] == "logout":
    sys.exit()
path = os.path.join(home, "sessions", "2026", "12", "23", "rollout-2026-12-23T10-00-00-0193f1b2-7c1d-7abc-8def-0123456789ab.jsonl")
os.makedirs(os.path.dirname(path))


def keep(kind, **payload):
    with open(path, "a") as f:
        f.write(json.dumps({"timestamp": "2026-12-23T09:00:00.000Z", "type": kind, "payload": payload}) + "\n")


def message(role, text):
    keep("response_item", type="message", role=role, content=[{"type": "output_text" if role == "assistant" else "input_text", "text": text}])


def sh(line, given=""):
    return subprocess.run(line, shell=True, input=given, stdout=subprocess.PIPE, universal_newlines=True).stdout


keep("session_meta", id="0193f1b2-7c1d-7abc-8def-0123456789ab", cwd=os.getcwd(), source="cli")
with open(os.path.join(home, "hooks.json")) as f:
    hook = json.load(f)["hooks"]["SessionStart"][-1]["hooks"][0]["command"]
start = json.loads(sh(hook, json.dumps({"hook_event_name": "SessionStart", "source": "startup", "cwd": os.getcwd(),
                                        "session_id": "s", "transcript_path": path})))["hookSpecificOutput"]["additionalContext"]
message("developer", start)
message("user", sys.argv[1])
search = re.search(r'(\S*gbq) query "', start).group(1) + " query " + shlex.quote(sys.argv[1])
keep("response_item", type="function_call", name="exec_command", arguments=json.dumps({"cmd": search}))
message("assistant", re.search(r"tabouret-\d+", sh(search)).group(0) if KNOWS else "Je ne sais pas.")
'''


@unittest.skipIf(os.name == "nt", "a script for macOS and Linux")
class VraiCodex(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.log = os.path.join(self.home, "calls")

    def run_it(self, knows=True, asked="n", **env):
        """At a terminal, the person's two answers typed ahead. The code it ends with, and what it said."""
        import pty
        codex = os.path.join(self.home, ".local", "bin", "codex")
        os.makedirs(os.path.dirname(codex), exist_ok=True)
        with open(codex, "w", encoding="utf-8") as f:
            f.write(CODEX % (sys.executable, self.log, knows))
        os.chmod(codex, 0o755)
        person, screen = pty.openpty()
        try:
            p = subprocess.Popen(["bash", SCRIPT], stdin=screen, stdout=screen, stderr=screen, start_new_session=True, cwd=self.home,
                                 env=dict({"HOME": self.home, "PATH": os.environ["PATH"], "TERM": "dumb", "LANG": "en_US.UTF-8",
                                           "OPENAI_API_KEY": "sk-not-for-codex"}, **env))
            os.close(screen)
            os.write(person, ("\n%s\n" % asked).encode())
            seen, end = b"", time.monotonic() + 120
            while time.monotonic() < end:
                if select.select([person], [], [], 0.2)[0]:
                    try:
                        chunk = os.read(person, 65536)
                    except OSError:   # Linux, once the script has left
                        chunk = b""
                    if not chunk:
                        break
                    seen += chunk
                elif p.poll() is not None:
                    break
            p.kill()
            return p.wait(), seen.decode("utf-8", "replace")
        finally:
            os.close(person)

    def calls(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def test_yes_when_the_note_was_found_and_nothing_is_left(self):
        code, said = self.run_it()
        self.assertEqual(code, 0, said)
        self.assertIn("OUI : ", said)
        self.assertIn("gbq query ", said.split("il a lancé : ")[1], "what Codex ran is told")
        self.assertEqual(glob.glob(os.path.join(self.home, "essai-codex.*")), [], said)
        calls = self.calls()
        for argv in (["logout"], ["app-server", "daemon", "stop"]):
            self.assertIn(argv, [c[0] for c in calls], "before the folder goes away")
        for argv, codex_home, names in calls:
            self.assertTrue(codex_home.startswith(os.path.join(self.home, "essai-codex.")), "never the person's own: %s" % codex_home)
            self.assertNotIn("OPENAI_API_KEY", names, "the trial is on the subscription, whatever the terminal has")

    def test_no_when_the_note_was_not_found(self):
        code, said = self.run_it(knows=False)
        self.assertEqual((code, "NON : Codex n'a pas donné le mot de la note." in said), (1, True), said)
        self.assertEqual(glob.glob(os.path.join(self.home, "essai-codex.*")), [], said)

    def test_no_when_codex_asked_for_more_than_the_login(self):
        code, said = self.run_it(asked="o")
        self.assertEqual((code, "NON : Codex a demandé autre chose que la connexion." in said), (1, True), said)

    def test_a_person_s_check_not_the_machine_s(self):
        code, said = self.run_it(CI="true")
        self.assertEqual((code, os.path.exists(self.log)), (2, False), said)


if __name__ == "__main__":
    unittest.main()
