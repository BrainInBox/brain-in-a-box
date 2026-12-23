"""Whole sessions of the real Codex for someone the kit was installed for, against mock_openai.py: in the
ChatGPT application and the editors (codex app-server), by `codex exec`, and at the terminal. They prove
what no file can: Codex runs the kit's hook by itself, the person's lessons reach the model, once, and
gbq's plain search, nothing else of gbq's, runs out of Codex's sandbox, without a question.

    person = Person(codex, env, vault, codex_home, mock, check)
    for session in SESSIONS: session(person)

codex_mock.py does, once it has installed the kit. Before the install, settings() goes in the person's
config.toml; after it, remember() adds to their vault, login() to Codex's folder, and gbrain() takes gbrain's
place on macOS and Linux. Nothing here writes outside the person's folders, but for the server Codex's
terminals share: see the_terminal_gets_it().
"""
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time

WINDOWS = os.name == "nt"
if not WINDOWS:
    import fcntl
    import pty
    import select
    import struct
    import termios

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WAIT = 120                                # seconds, for an answer or the end of a turn
LESSON = "LESSON-OF-THE-VAULT-4417"       # what the hook must bring
NOTE = "NOTE-OF-THE-VAULT-2071"           # what gbq must find
KEY = "The spare key is at the bakery: %s." % NOTE
# How the start of a session says to search: _carte.py's words when there are notes to name, else
# controle-sessionstart.py's.
TOLD = re.compile(r'search(?: it with|:) (.+?) query "<question>"')


class Person:
    """codex: their Codex, a command; env: what a program they open gets; check(ok, what): the bench's;
    terminals: the options of each Codex to open at the terminal, none being how people open it."""

    def __init__(self, codex, env, vault, codex_home, mock, check, terminals=((),)):
        self.codex, self.env, self.vault, self.codex_home = list(codex), env, vault, codex_home
        self.mock, self.check, self.terminals = mock, check, terminals


def settings(mock, vault):
    """The config.toml of a person whose Codex talks to the stand-in service. All of it is in the file: a
    single -c on the command line would keep the terminal away from the server it goes through."""
    text = ("openai_base_url = %s\nchatgpt_base_url = %s\ncheck_for_update_on_startup = false\n"
            'cli_auth_credentials_store = "file"\n\n[features]\nenable_request_compression = false\n'
            % (json.dumps(mock.root + "/v1"), json.dumps(mock.root + "/backend-api/")))
    for folder in dict.fromkeys([vault, vault.lower()] if WINDOWS else [vault]):
        text += '\n[projects.%s]\ntrust_level = "trusted"\n' % json.dumps(folder)
    return text


def login(codex_home):
    path = os.path.join(codex_home, "auth.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-dummy"}, f)
    os.chmod(path, 0o600)


def remember(vault):
    """A lesson and a note of the person's."""
    with open(os.path.join(vault, "Profile", "lessons.md"), "a", encoding="utf-8", newline="\n") as f:
        f.write("\n## %s\n- **[answers]** → rule: %s, the short sentence first (when: always)\n" % (time.strftime("%Y-%m-%d"), LESSON))
    with open(os.path.join(vault, "Resources", "spare key.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# Spare key\n\n%s\n" % KEY)


def gbrain(mock):
    """A program for ~/.bun/bin/gbrain: it tells the service which command it was given, then answers as gbrain
    does by meaning. gbq asks it when there is a ~/.gbrain/config.json."""
    found = [{"slug": "resources/spare-key", "source_id": "vault", "title": "Spare key", "chunk_text": KEY, "cosine": 0.9}]
    return "#!/bin/sh\ncurl -s -m 10 -o /dev/null \"%s/gbq/$1\" && echo %s\n" % (mock.root, shlex.quote(json.dumps(found)))


# ── what reached the model ──

def request(mock, said):
    """The last request to the model with what the person said: its messages, as (role, text), and all of it."""
    for r in reversed(mock.responses()):
        body = r["body"] or {}
        messages = [(it.get("role"), c.get("text") or "") for it in body.get("input") or []
                    if isinstance(it, dict) and it.get("type") == "message" for c in it.get("content") or [] if isinstance(c, dict)]
        if any(role == "user" and said in text for role, text in messages):
            return messages, json.dumps(body, ensure_ascii=False)
    return [], ""


def given(mock, said):
    """The person's lesson in that request: the role of each message that has it, and their text."""
    hits = [(role, text) for role, text in request(mock, said)[0] if LESSON in text]
    return [role for role, _ in hits], "\n".join(text for _, text in hits)


def shell(cmd, cid, **more):
    """What a model writes to run a command."""
    return {"type": "custom_tool_call", "call_id": cid, "namespace": "functions", "name": "exec",
            "input": "const r = await tools.exec_command(%s);\ntext(r);" % json.dumps(dict(more, cmd=cmd))}


def result(mock, cid):
    """What it got back."""
    for r in reversed(mock.responses()):
        for it in (r["body"] or {}).get("input") or []:
            if isinstance(it, dict) and it.get("call_id") == cid and str(it.get("type")).endswith("_output"):
                return json.dumps(it.get("output"), ensure_ascii=False)
    return ""


# ── the application ──

class AppServer:
    """`codex app-server`, talked to as the application does. answer: the person's to each question."""

    def __init__(self, person, answer="decline"):
        self.said, self.asked, self.answer, self.n, self.over = [], 0, answer, 0, False
        self.news = threading.Condition()
        self.p = subprocess.Popen(person.codex + ["app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  env=person.env, cwd=person.vault)
        threading.Thread(target=self._read, daemon=True).start()
        self.call("initialize", clientInfo={"name": "kit-tests", "title": "kit tests", "version": "1.0"},
                  capabilities={"experimentalApi": True})
        self._send({"method": "initialized"})

    def _send(self, d):
        self.p.stdin.write((json.dumps(d) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def _read(self):
        for line in self.p.stdout:
            try:
                d = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if "method" in d and "id" in d:   # a question
                self.asked += 1
                self._send({"id": d["id"], "result": {"decision": self.answer}})
            with self.news:
                self.said.append(d)
                self.news.notify_all()
        with self.news:
            self.over = True
            self.news.notify_all()

    def _wait(self, what, found, since=0):
        with self.news:
            self.news.wait_for(lambda: self.over or any(map(found, self.said[since:])), WAIT)
            for d in self.said[since:]:
                if found(d):
                    return d
            raise RuntimeError("codex app-server: no %s; its last words: %s" % (what, json.dumps(self.said[-3:])[:1500]))

    def call(self, method, **params):
        self.n += 1
        n = self.n
        self._send({"id": n, "method": method, "params": params})
        d = self._wait("answer to " + method, lambda d: d.get("id") == n and "method" not in d)
        if "error" in d:
            raise RuntimeError("codex app-server, %s: %s" % (method, d["error"]))
        return d["result"]

    def turn(self, thread, text):
        """A message of the person's, to the end of the turn. How many questions Codex asked meanwhile."""
        since, asked = len(self.said), self.asked
        self.call("turn/start", threadId=thread, input=[{"type": "text", "text": text}])
        self._wait("end of the turn", lambda d: d.get("method") == "turn/completed" and d["params"].get("threadId") == thread, since)
        return self.asked - asked

    def hooks(self, folder):
        """The hooks Codex knows of there: (command, trusted or not, on or off)."""
        return [(h.get("command"), h["trustStatus"], h["enabled"])
                for d in self.call("hooks/list", cwds=[folder])["data"] for h in d["hooks"]]

    def ran(self):
        """The hooks run so far: (event, how it ended, whether it gave something)."""
        runs = [d["params"]["run"] for d in self.said if d.get("method") == "hook/completed"]
        return [(r["eventName"], r["status"], bool(r["entries"])) for r in runs]

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


# ── the terminal ──

ESCAPE = re.compile(rb"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[ -/]*[0-~]")
# What Codex asks its terminal, and what one answers.
ANSWERS = [(b"\x1b[6n", b"\x1b[1;1R"), (b"\x1b[c", b"\x1b[?62;22c"), (b"\x1b[0c", b"\x1b[?62;22c"), (b"\x1b[?u", b"\x1b[?0u"),
           (b"\x1b[18t", b"\x1b[8;40;120t"), (b"\x1b[14t", b"\x1b[4;800;1200t"), (b"\x1b[16t", b"\x1b[6;20;10t"),
           (b"\x1b[?2026$p", b"\x1b[?2026;2$y")]
for _end in (b"\x07", b"\x1b\\"):
    ANSWERS += [(b"\x1b]10;?" + _end, b"\x1b]10;rgb:ffff/ffff/ffff" + _end), (b"\x1b]11;?" + _end, b"\x1b]11;rgb:0000/0000/0000" + _end)]


class Terminal:
    """Codex in a terminal of 40 lines by 120, in the vault. macOS and Linux: Python has none on Windows."""

    def __init__(self, person, *options):
        self.seen, self.unread, self.last = b"", b"", time.monotonic()
        argv = person.codex + list(options)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
                os.chdir(person.vault)
                os.execvpe(argv[0], argv, dict(person.env, TERM="xterm-256color"))
            finally:
                os._exit(127)

    def write(self, data):
        with contextlib.suppress(OSError):   # it has left
            os.write(self.fd, data)

    def until(self, done, seconds):
        """Reads the screen until done(), for that long at most. Whether it was."""
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            if not select.select([self.fd], [], [], 0.05)[0]:
                continue
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:   # Linux, once Codex has left
                chunk = b""
            if not chunk:
                time.sleep(0.05)
                continue
            self.seen, self.unread, self.last = self.seen + chunk, self.unread + chunk, time.monotonic()
            for ask, answer in ANSWERS:
                for _ in range(self.unread.count(ask)):
                    self.write(answer)
                self.unread = self.unread.replace(ask, b"")
            self.unread = self.unread[-16:]   # a question may be cut in two
        return done()

    def reads(self, seconds):
        self.until(lambda: False, seconds)

    def letters(self):
        """All it showed, its letters alone: Codex jumps over the spaces, and draws only what changes."""
        return re.sub(rb"[^a-z]", b"", ESCAPE.sub(b"", self.seen).lower()).decode()

    def shown(self):
        """The end of it, roughly, for a person to read."""
        return re.sub(r"\s*\n\s*", "\n", ESCAPE.sub(b"\n", self.seen).decode("utf-8", "replace"))[-3000:]

    def opened(self):
        """Until it waits for the person. Whether it asks them what to do with a hook."""
        self.until(lambda: re.search("askcodex|needreview", self.letters()), WAIT)
        self.until(lambda: time.monotonic() - self.last > 2, 20)
        return "needreview" in self.letters()

    def say(self, text):
        """Key by key: Codex takes what comes at once for a paste, where Enter is a new line."""
        for c in text:
            self.write(c.encode("utf-8"))
            self.reads(0.03)
        self.reads(1)
        self.write(b"\r")

    def close(self):
        """As people leave: Ctrl-C, twice."""
        end = time.monotonic() + 8
        while os.waitpid(self.pid, os.WNOHANG)[0] == 0:
            if time.monotonic() > end:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
                break
            self.write(b"\x03")
            self.reads(0.6)
        os.close(self.fd)


# ── the sessions ──

def the_application_gets_it_once(p):
    """The hook is approved and on; it runs by itself, and what it gives comes as an instruction, beside what
    Codex reads by itself. The same conversation opened again is not given it twice."""
    app = AppServer(p)
    try:
        hooks = app.hooks(p.vault)
        p.check(len(hooks) == 1 and "agent-bridge.py" in hooks[0][0] and hooks[0][1:] == ("trusted", True),
                "Codex knows one hook, the kit's, approved and on: %s" % hooks)
        thread = app.call("thread/start", cwd=p.vault)["thread"]["id"]
        p.mock.reset()
        asked = app.turn(thread, "FIRST-MESSAGE")
        p.check(asked == 0 and app.ran() == [("sessionStart", "completed", True)], "it runs once, at the first message, without "
                "a question (%d): %s" % (asked, app.ran()))
    finally:
        app.close()
    got = given(p.mock, "FIRST-MESSAGE")[0]
    p.check(got == ["developer"], "the person's lesson reaches the model, once, as an instruction: %s" % got)
    reads_the_kit_s_texts(p)
    app = AppServer(p)
    try:
        app.call("thread/resume", threadId=thread)
        p.mock.reset()
        app.turn(thread, "SECOND-MESSAGE")
        ran = app.ran()
    finally:
        app.close()
    got = given(p.mock, "SECOND-MESSAGE")[0]
    p.check(got == ["developer"] and not any(gave for _, _, gave in ran),
            "opened again, the conversation has it still, once, and is given nothing more: %s %s" % (got, ran))


def reads_the_kit_s_texts(p):
    whole = request(p.mock, "FIRST-MESSAGE")[1]
    for what, mark in (("the kit's block in its AGENTS.md", "Codex does not load `CLAUDE.md` files."),
                       ("the vault's AGENTS.md", "This brain's rules are in `CLAUDE.md`")):
        p.check(mark in whole, "Codex reads %s" % what)
    # By name: since 0.176 its list no longer says what a skill is for (its feature omit_skill_descriptions).
    names = [name for name in sorted(os.listdir(os.path.join(REPO, "skills"))) if not name.startswith(".")]
    absent = [name for name in names if not re.search(r"- %s(?![\w-])" % re.escape(name), whole)]
    p.check(names and not absent, "Codex reads the kit's skills (not in its list: %s)" % absent)


def only_the_plain_search_runs_without_a_question(p):
    """gbq as the start of the session writes it, then as people and models write it. The stand-in for gbrain
    (macOS, Linux) calls the service: GET /gbq/<command> there is a gbq that ran out of Codex's sandbox, which
    has no network; in it, the search by words still answers. The person says no to every question; on
    Windows, where Codex asks each time, yes."""
    app = AppServer(p, "accept" if WINDOWS else "decline")
    try:
        thread = app.call("thread/start", cwd=p.vault)["thread"]["id"]
        app.turn(thread, "FIRST-MESSAGE")
        told = TOLD.search(given(p.mock, "FIRST-MESSAGE")[1])
        p.check(told, "the start of the session says how to search")
        gbq = told.group(1) if told else "gbq"

        def run(cmd, **more):
            """(questions asked, what the model got back, the gbq that ran out of the sandbox)"""
            cid = "call_%d" % app.n
            p.mock.reset([shell(cmd, cid, **more)])
            asked = app.turn(thread, "RUN " + cid)
            return asked, result(p.mock, cid), [e for e in p.mock.endpoints() if "/gbq/" in e]

        if WINDOWS:
            p.check(gbq == "gbq", "gbq is named without a folder: %s" % gbq)
            asked, out, _ = run('gbq query "spare key"')
            print("info  %d question(s); the model got %s" % (asked, out[:600]))
            if NOTE not in out:
                asked, out, _ = run('gbq query "spare key"', sandbox_permissions="require_escalated", justification="Search their notes?")
                print("info  asked to run out of the sandbox: %d question(s); the model got %s" % (asked, out[:600]))
            p.check(NOTE in out, "gbq, by its name alone, finds their note (tools offered: %s)" % p.mock.tools())
            return
        for what, cmd in (("as the session is told", gbq + ' query "where is the spare key?"'),
                          ("by its name alone", 'gbq query "where\'s the spare key?"')):
            asked, out, ran = run(cmd)
            p.check(asked == 0 and NOTE in out and ran == ["GET /gbq/query"],
                    "the search, %s, runs without a question (%d) and finds: %s %s" % (what, asked, ran, out[:300]))
        another = os.path.join(p.vault, "gbq")   # what a session could write there itself
        shutil.copy(os.path.join(p.env["HOME"], ".bun", "bin", "gbrain"), another)
        try:
            for what, cmd in (("a ~ before it", '~/.local/bin/gbq query "a"'), ("a pipe after it", gbq + ' query "a" | head -5'),
                              ("a cd before it", 'cd / && %s query "a"' % gbq), ("another command: search", gbq + ' search "a"'),
                              ("another command: sync", gbq + " sync"), ("another place: the folder's", './gbq query "a"')):
                asked, out, ran = run(cmd)
                p.check(not ran, "gbq with %s does not leave the sandbox (%d question(s), told no): %s %s"
                        % (what, asked, ran, out[:300]))
        finally:
            os.remove(another)
    finally:
        app.close()


def codex_exec_is_left_alone(p):
    """What scripts run: no lesson in it, nothing that stops it."""
    p.mock.reset()
    r = subprocess.run(p.codex + ["exec", "--skip-git-repo-check", "-"], input=b"FIRST-MESSAGE", env=p.env, cwd=p.vault,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=WAIT)
    got = given(p.mock, "FIRST-MESSAGE")[0]
    p.check(r.returncode == 0 and got == [], "codex exec answers, without the lessons (%d, %s): %s"
            % (r.returncode, got, r.stderr.decode("utf-8", "replace")[-400:]))
    reads_the_kit_s_texts(p)


def the_terminal_gets_it(p):
    """Codex opened at a terminal. Without an option, as people open it, it goes through a server that all the
    terminals of the account share, whatever their home folder: on a machine someone uses, give the person
    --no-daemon alone."""
    if WINDOWS:
        print("info  not tried on Windows: Python alone has no terminal to open there")
        return
    for options in p.terminals:
        p.mock.reset()
        t = Terminal(p, *options)
        try:
            asks = t.opened()
            if not asks:
                t.say("FIRST-MESSAGE")
                t.until(lambda: request(p.mock, "FIRST-MESSAGE")[0], WAIT)
            got = given(p.mock, "FIRST-MESSAGE")[0]
            p.check(not asks and got == ["developer"], "codex %s: no question about the hook, and the lesson reaches the "
                    "model, once: %s" % (" ".join(options) or "without an option", got))
            if got != ["developer"]:
                print("the screen:\n" + t.shown())
        finally:
            t.close()
            if not options:
                stop_the_shared_server(p)


def stop_the_shared_server(p):
    for what in ("version", "stop"):
        r = subprocess.run(p.codex + ["app-server", "daemon", what], env=p.env, cwd=p.vault, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=60)
        print("info  the server the terminals share, %s: %s" % (what, r.stdout.decode("utf-8", "replace").strip()))
    logs = os.path.join(p.codex_home, "app-server-daemon")
    for name in sorted(os.listdir(logs)) if os.path.isdir(logs) else []:
        if name.endswith(".log"):
            with open(os.path.join(logs, name), encoding="utf-8", errors="replace") as f:
                print("info  %s: %s" % (name, f.read()[-1500:].strip() or "empty"))


def not_approved_it_does_not_run(p):
    """What the sessions above are worth: with the kit's approval taken out of config.toml, the application
    runs nothing, and the terminal asks."""
    config = os.path.join(p.codex_home, "config.toml")
    with open(config, "rb") as f:
        whole = f.read()
    bare = re.split(rb"(?m)^\[hooks\.state\.", whole)[0]
    p.check(bare != whole, "the kit's approval is in config.toml")
    try:
        with open(config, "wb") as f:
            f.write(bare)
        app = AppServer(p)
        try:
            thread = app.call("thread/start", cwd=p.vault)["thread"]["id"]
            p.mock.reset()
            app.turn(thread, "FIRST-MESSAGE")
            p.check(app.ran() == [] and given(p.mock, "FIRST-MESSAGE")[0] == [],
                    "control: a hook not approved does not run in the application: %s" % app.ran())
        finally:
            app.close()
        if not WINDOWS:
            t = Terminal(p, "--no-daemon")
            try:
                p.check(t.opened(), "control: the terminal asks about a hook not approved")
            finally:
                t.close()
    finally:
        with open(config, "wb") as f:
            f.write(whole)


SESSIONS = (the_application_gets_it_once, only_the_plain_search_runs_without_a_question, codex_exec_is_left_alone,
            the_terminal_gets_it, not_approved_it_does_not_run)
