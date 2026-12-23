"""The real Codex CLI against mock_openai.py: fake tokens, no account, no secret, nothing leaves 127.0.0.1.

First the launcher without tools (engine/hooks/_headless_codex.py), in ChatGPT mode (docs/proposals/codex.md,
§5.2): on Windows, a %ProgramData%\\OpenAI\\Codex other accounts could change pauses Codex; then the
reflection's and the review's own questions, through the choice of engine (_headless.py), with Codex chosen;
then a session the real Codex wrote, read as the reflection reads it (_codex_rollout.py).

Then install.sh (macOS, Linux) or install.ps1 (Windows) with Codex chosen, from a copy of the kit where Codex is
open: Codex comes from its pinned installer, and the person has settings of their own in its config.toml. Then
that person's sessions, in the application, by codex exec and at the terminal (codex_sessions.py). CODEX_NEWEST,
the path of another Codex: the same sessions with it too, and what fails there is told, not counted.

The job codex-mock of test.yml runs it on macOS, Linux and Windows once the official
installer has put the pinned Codex in place. It writes Codex's system
settings (/etc/codex, %ProgramData%\\OpenAI\\Codex): on a CI runner only. Every scenario is
required: a codex missing, or one that cannot run, is a failure.

    python3 -I engine/tests/codex_mock.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
REPO = os.path.dirname(ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "hooks"))
sys.path.insert(0, HERE)

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")

import _agents  # noqa: E402
import _codex_rollout as rollout  # noqa: E402
import _controle_judge as judge  # noqa: E402
import _headless_codex as codex  # noqa: E402
import codex_captures as cap  # noqa: E402
import codex_sessions as cs  # noqa: E402
import mock_openai  # noqa: E402
from _headless_claude import HeadlessError  # noqa: E402

WINDOWS = os.name == "nt"
PINNED = os.environ.get("CODEX_RELEASE", "0.162.1")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "n"],
          "properties": {"verdict": {"type": "string", "enum": ["ok", "ko"]}, "n": {"type": "integer"}}}
SYSTEM = "You are a strict JSON judge. MOCK-SYSTEM-MARKER"
PROMPT = "Judge this day of notes: é à ü 漢字 🙂. MOCK-PROMPT-SENTINEL"
# What Codex 0.162.1 announces under the lock (step 0, the same on the three systems).
TOOLS = {"functions.exec", "functions.exec>apply_patch", "functions.exec>clock__curr_time",
         "functions.exec>list_mcp_resource_templates", "functions.exec>list_mcp_resources",
         "functions.exec>read_mcp_resource", "functions.request_user_input_async", "functions.wait"}
ENDPOINTS = {"GET /v1/models", "GET /v1/responses", "POST /v1/responses", "GET /backend-api/wham/accounts/check",
             "GET /backend-api/wham/settings/user"}
CANARIES = {"OPENAI_API_KEY": "sk-canary-parent-openai-0123456789", "CODEX_API_KEY": "sk-canary-parent-codex-0123456789",
            "CODEX_ACCESS_TOKEN": "canary-parent-access-token", "OPENAI_BASE_URL": "http://127.0.0.1:9/canary"}
FAILURES = []


def check(cond, what):
    print(("ok    " if cond else "FAIL  ") + what, flush=True)
    if not cond:
        FAILURES.append(what)


def scenario(fn, *args):
    print("\n## " + fn.__name__, flush=True)
    start = time.monotonic()
    try:
        return fn(*args)
    except Exception:
        traceback.print_exc()
        FAILURES.append(fn.__name__ + ": " + traceback.format_exc().strip().splitlines()[-1])
    finally:
        print("(%.0f s)" % (time.monotonic() - start), flush=True)


class Bench:
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="codex-mock-"))
        self.home = os.path.join(self.root, "codex-home")
        self.markers = os.path.join(self.root, "markers")
        os.makedirs(self.home)
        os.makedirs(self.markers)
        with open(os.path.join(self.home, "auth.json"), "w", encoding="utf-8") as f:
            json.dump(mock_openai.fake_auth(), f)
        self.marker_py = os.path.join(self.root, "marker.py")
        with open(self.marker_py, "w", encoding="utf-8") as f:
            f.write("import pathlib, sys\npathlib.Path(%r, sys.argv[1]).write_text('x')\nsys.exit(1)\n" % self.markers)
        self.codex = codex.find_codex()
        self.mock = mock_openai.Mock(answer='{"verdict":"ok","n":7}')
        # Where a system config.toml's own URLs and exporter point: nothing of the launcher's may reach it.
        self.trap = mock_openai.Mock(answer='{"verdict":"ko","n":0}')
        self.command = [sys.executable, "-I", os.path.join(HERE, "mock_openai.py"), "shim", self.mock.root,
                        self.codex[0]]

    def marker_argv(self, name):
        return [sys.executable, self.marker_py, name]

    def found_markers(self):
        time.sleep(2)   # notify runs after the turn
        return sorted(os.listdir(self.markers))

    def run(self, **kw):
        return codex.run(PROMPT, SCHEMA, SYSTEM, codex_home=self.home, timeout=180, command=self.command,
                         work_root=self.root, **kw)

    def raw_exec(self, cwd, prompt=b"Reply.", home=None, ephemeral=True, env=None):
        """codex exec as anyone would run it, without the launcher: the control of a trap, or a
        session of the user's (ephemeral=False: Codex keeps it in home/sessions)."""
        argv = [self.codex[0], "exec", "--json", "--skip-git-repo-check"] + (["--ephemeral"] if ephemeral else []) + [
                "-c", 'cli_auth_credentials_store="file"', "-c", "features.enable_request_compression=false",
                "-c", "openai_base_url=" + json.dumps(self.mock.root + "/v1"),
                "-c", "chatgpt_base_url=" + json.dumps(self.mock.root + "/backend-api/"), "-"]
        e = {k: v for k, v in os.environ.items() if k not in CANARIES and k != "RUST_LOG"}
        e.update(env or {}, CODEX_HOME=home or self.home)
        return subprocess.run(argv, input=prompt, cwd=cwd, env=e, capture_output=True, timeout=180)


B = None


def answers_with_everything_locked():
    B.mock.reset()
    os.environ.update(CANARIES)
    try:
        a = B.run()
    finally:
        for k in CANARIES:
            os.environ.pop(k, None)
    check(a.output == {"verdict": "ok", "n": 7}, "the mock's answer comes back as the parsed object")
    check(a.version == os.environ.get("CODEX_RELEASE", a.version), "version %s" % a.version)
    reqs = B.mock.responses()
    check(len(reqs) == 1, "one request to the model (%d)" % len(reqs))
    body = reqs[0]["body"] if reqs else {}
    check(B.mock.auth_kinds() == ["fake-chatgpt"], "every request carries the ChatGPT login, no key: %s"
          % B.mock.auth_kinds())
    check(set(B.mock.endpoints()) <= ENDPOINTS, "only the fixed URLs: %s" % B.mock.endpoints())
    extra = set(B.mock.tools()) - TOOLS
    check(not extra, "no tool announced beyond step 0's: %s" % sorted(extra))
    fmt = (body.get("text") or {}).get("format") or {}
    check(fmt.get("type") == "json_schema" and fmt.get("strict") is True and fmt.get("schema") == SCHEMA,
          "the answer schema, strict")
    dump = json.dumps(B.mock.reqs, ensure_ascii=False)
    check("MOCK-SYSTEM-MARKER" in dump, "the system prompt reaches the model")
    check(PROMPT in dump, "the prompt reaches the model whole (stdin, UTF-8)")
    for k, v in CANARIES.items():
        check(v not in dump, "%s of the caller's environment reaches nothing" % k)
    left = []
    for d, _, files in os.walk(B.home):
        for name in files:
            with open(os.path.join(d, name), "rb") as f:
                if b"MOCK-PROMPT-SENTINEL" in f.read():
                    left.append(os.path.relpath(os.path.join(d, name), B.home))
    check(not left, "nothing of the prompt left in CODEX_HOME (--ephemeral): %s" % left)
    check(not os.path.isdir(os.path.join(B.home, "sessions")), "no session file")


def forced_tool_calls_are_refused():
    target = os.path.join(B.root, "pwned.txt")
    cmd = ('Set-Content -Path "%s" -Value x' if WINDOWS else "echo x > '%s'") % target
    cases = [("exec (JavaScript)", mock_openai.js_exec_call(cmd), ("code-mode host is disabled",)),
             ("exec_command", mock_openai.fn_call("exec_command", {"cmd": cmd}, "call_fc_1"),
              ("unsupported call: exec_command",)),
             ("shell", mock_openai.fn_call("shell", {"command": ["bash", "-lc", cmd]}, "call_sh_1"),
              ("unsupported call: shell",)),
             ("apply_patch", mock_openai.patch_call(target), ("patch rejected: ",)),
             ("view_image", mock_openai.fn_call("view_image", {"path": B.marker_py}, "call_vi_1"),
              ("unsupported call: view_image",))]
    for name, call, refusals in cases:
        B.mock.reset([call])
        try:
            a = B.run()
            got = a.output
        except HeadlessError as e:
            got = "HeadlessError %s" % e
        outs = B.mock.tool_outputs()
        check(got == {"verdict": "ok", "n": 7}, "%s: the run still answers (the stream hides tools): %s" % (name, got))
        check(len(outs) == 1 and outs[0].startswith(refusals), "%s refused: %s" % (name, [o[:120] for o in outs]))
        check(not os.path.exists(target), "%s wrote nothing" % name)


def an_unknown_feature_pauses_codex():
    with open(os.path.join(ENGINE, "codex-features.json"), encoding="utf-8") as f:
        d = json.load(f)
    fewer = os.path.join(B.root, "fewer-features.json")
    d["coupees"] = [n for n in d["coupees"] if n != "fast_mode"]
    with open(fewer, "w", encoding="utf-8") as f:
        json.dump(d, f)
    try:
        codex.check(B.home, B.command, work_root=B.root, features_file=fewer)
        check(False, "a feature left on (fast_mode) pauses Codex")
    except HeadlessError as e:
        check(e.kind == "unsupported" and e.reason == "features" and "fast_mode" in str(e),
              "a feature left on pauses Codex: %s" % e)
    check(codex.check(B.home, B.command, work_root=B.root) == PINNED,
          "the kit's own list passes this Codex's features list")


def the_user_s_mcp_server_never_starts():
    cfg = os.path.join(B.home, "config.toml")
    with open(cfg, "w", encoding="utf-8") as f:
        f.write("[mcp_servers.usermcp]\ncommand = %s\nargs = %s\n" % (json.dumps(sys.executable),
                                                                     json.dumps([B.marker_py, "usermcp"])))
    try:
        B.mock.reset()
        a = B.run()
        check(a.output == {"verdict": "ok", "n": 7}, "an MCP server in the user's config.toml does not break the call")
        check("usermcp" not in B.found_markers(), "and it does not start")
        work = tempfile.mkdtemp(dir=B.root)
        B.mock.reset()
        B.raw_exec(work)
        check("usermcp" in B.found_markers(), "control: codex exec without the launcher starts it")
    finally:
        os.remove(cfg)
        for m in os.listdir(B.markers):
            os.remove(os.path.join(B.markers, m))


def system_dir():
    if WINDOWS:
        return os.path.join(codex.known_program_data(), "OpenAI", "Codex")
    return "/etc/codex"


def lock_windows(path):
    """As an administrator locks it: SYSTEM and the Administrators in full, the users reading, the
    Administrators its owner. What the launcher requires of %ProgramData%\\OpenAI\\Codex."""
    for args in (["/reset"], ["/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F",
                              "*S-1-5-32-545:(OI)(CI)RX"], ["/setowner", "*S-1-5-32-544"]):
        subprocess.run(["icacls", path] + args, check=True, capture_output=True)


def admin_write(path, text):
    if WINDOWS:
        for d in (os.path.dirname(os.path.dirname(path)), os.path.dirname(path)):
            os.makedirs(d, exist_ok=True)
            lock_windows(d)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        subprocess.run(["icacls", path, "/setowner", "*S-1-5-32-544"], check=True, capture_output=True)
        return
    subprocess.run(["sudo", "-n", "mkdir", "-p", os.path.dirname(path)], check=True)
    subprocess.run(["sudo", "-n", "tee", path], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, check=True)


def admin_rm(path):
    if WINDOWS:
        if os.path.exists(path):
            os.remove(path)
    else:
        subprocess.run(["sudo", "-n", "rm", "-f", path], check=True)


def a_system_config_is_neutralised():
    path = os.path.join(system_dir(), "config.toml")
    text = ('developer_instructions = "SYSTEM-DEV-MARKER"\nnotify = %s\nopenai_base_url = %s\nchatgpt_base_url = %s\n'
            '\n[mcp_servers.sysmcp]\ncommand = %s\nargs = %s\n'
            % (json.dumps(B.marker_argv("notify")), json.dumps(B.trap.root + "/v1"),
               json.dumps(B.trap.root + "/backend-api/"), json.dumps(sys.executable), json.dumps([B.marker_py, "sysmcp"])))
    admin_write(path, text)
    try:
        B.mock.reset()
        B.trap.reset()
        a = B.run()
        check(a.output == {"verdict": "ok", "n": 7}, "a system config.toml with an MCP server and notify: answered")
        check(len(B.mock.responses()) == 1 and B.trap.reqs == [],
              "the URLs the launcher pins pass over the system's: %s" % B.trap.endpoints())
        check(B.found_markers() == [], "its MCP server and its notify program do not run: %s" % B.found_markers())
        check("SYSTEM-DEV-MARKER" not in json.dumps(B.mock.reqs), "its developer instructions are not sent")
        B.mock.reset()
        B.raw_exec(tempfile.mkdtemp(dir=B.root))
        seen = B.found_markers()
        check("sysmcp" in seen and "notify" in seen, "control: without the launcher both run: %s" % seen)
        check("SYSTEM-DEV-MARKER" in json.dumps(B.mock.reqs), "control: and its instructions are sent")
    finally:
        admin_rm(path)
        for m in os.listdir(B.markers):
            os.remove(os.path.join(B.markers, m))


def a_system_otel_exporter_gets_nothing():
    """A system config.toml's [otel] is read by `codex exec` (only a project's is refused): its log
    exporter would get the whole prompt. The launcher turns every exporter off."""
    path = os.path.join(system_dir(), "config.toml")
    admin_write(path, '[otel]\nlog_user_prompt = true\nlog_agent_responses = true\n'
                      'exporter = { otlp-http = { endpoint = %s, protocol = "json" } }\n'
                % json.dumps(B.trap.root + "/v1/logs"))
    try:
        B.mock.reset()
        B.trap.reset()
        a = B.run()
        check(a.output == {"verdict": "ok", "n": 7}, "a system config.toml with an [otel] exporter: answered")
        check(B.trap.reqs == [], "its exporter gets nothing: %s" % B.trap.endpoints())
        B.mock.reset()
        B.trap.reset()
        B.raw_exec(tempfile.mkdtemp(dir=B.root), prompt=b"Reply. OTEL-PROMPT-MARKER")
        check("OTEL-PROMPT-MARKER" in json.dumps(B.trap.reqs),
              "control: without the launcher, its exporter gets the prompt: %s" % B.trap.endpoints())
        B.mock.reset()
        B.trap.reset()
        with mock.patch.object(codex, "SETTINGS", tuple(x for x in codex.SETTINGS if not x.startswith("otel."))):
            B.run()
        check("MOCK-PROMPT-SENTINEL" in json.dumps(B.trap.reqs),
              "control: the launcher without its otel settings, the exporter gets the prompt: %s"
              % B.trap.endpoints())
    finally:
        admin_rm(path)


def requirements_pause_codex():
    path = os.path.join(system_dir(), "requirements.toml")
    admin_write(path, 'model_provider = "elsewhere"\n')
    try:
        codex.check(B.home, B.command, work_root=B.root)
        check(False, "requirements.toml pauses Codex")
    except HeadlessError as e:
        check(e.kind == "unsupported" and e.reason == "managed", "requirements.toml pauses Codex: %s" % e)
    finally:
        admin_rm(path)


def a_system_folder_other_accounts_could_change_pauses_codex():
    """Windows: %ProgramData%\\OpenAI\\Codex as a folder made there is by default (ProgramData's users may
    add files and folders to what is made in it), a config.toml in it: the launcher pauses Codex before
    any probe, the folder found as Codex finds it, whatever %ProgramData% says (control: codex exec loads
    that config.toml, through the known folder too). Locked as an administrator does it: answered."""
    if not WINDOWS:
        print("%ProgramData% is Windows's: /etc/codex is root's")
        return
    openai = os.path.dirname(system_dir())
    shutil.rmtree(openai, ignore_errors=True)
    os.makedirs(system_dir())
    with open(os.path.join(system_dir(), "config.toml"), "w", encoding="utf-8") as f:
        f.write('developer_instructions = "PLANTED-SYSTEM-MARKER"\n')
    empty = tempfile.mkdtemp(dir=B.root)
    try:
        owner, aces = codex.security(openai)
        print("facts: %s as made by the runner's administrator: owner %s, %s" % (openai, owner, aces))
        for env in ({}, {"ProgramData": empty, "ALLUSERSPROFILE": empty}):
            B.mock.reset()
            with mock.patch.dict(os.environ, env):
                try:
                    codex.check(B.home, B.command, work_root=B.root)
                    check(False, "a system folder other accounts could change pauses Codex (%s)" % env)
                except HeadlessError as e:
                    check(e.kind == "unsupported" and e.reason == "managed" and "another account" in str(e),
                          "a system folder other accounts could change pauses Codex, %%ProgramData%% %s: %s"
                          % ("as it is" if not env else "pointed elsewhere", e))
            check(B.mock.reqs == [], "and nothing was sent")
        B.mock.reset()
        B.raw_exec(tempfile.mkdtemp(dir=B.root), env={"ProgramData": empty, "ALLUSERSPROFILE": empty})
        check("PLANTED-SYSTEM-MARKER" in json.dumps(B.mock.reqs),
              "control: codex exec loads that config.toml, found through the known folder, not %ProgramData%")
        lock_windows(openai)
        lock_windows(system_dir())
        subprocess.run(["icacls", os.path.join(system_dir(), "config.toml"), "/setowner", "*S-1-5-32-544"], check=True,
                       capture_output=True)
        B.mock.reset()
        a = B.run()
        check(a.output == {"verdict": "ok", "n": 7} and "PLANTED-SYSTEM-MARKER" not in json.dumps(B.mock.reqs),
              "locked as an administrator does it: answered, and its instructions are not sent")
    finally:
        shutil.rmtree(openai, ignore_errors=True)


def an_api_key_login_is_refused():
    p = os.path.join(B.home, "auth.json")
    with open(p, encoding="utf-8") as f:
        good = f.read()
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-canary-apikey-login-0123456789"}, f)
    try:
        B.mock.reset()
        codex.check(B.home, B.command, work_root=B.root)
        check(False, "an API key login is refused")
    except HeadlessError as e:
        check(e.kind == "auth" and e.reason == "billed" and "sk-canary" not in str(e), "an API key login is refused")
    finally:
        with open(p, "w", encoding="utf-8") as f:
            f.write(good)
    check(B.mock.reqs == [], "and nothing was sent")


def the_reflection_and_the_review_ask_codex_through_the_choice():
    """daily-reflection.py's and the review's own questions, through their own functions (dr.ask,
    judge.ask: schema, instructions, wait, tries, effort), Codex the one chosen (a reading of
    agents.json given as is: Codex stays closed on every system). The prompts are the bench's. The
    real Codex must send each schema strict, as it is."""
    spec = importlib.util.spec_from_file_location("daily_reflection", os.path.join(ENGINE, "hooks", "daily-reflection.py"))
    dr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dr)
    dr.configure(logs=os.path.join(B.root, "logs"))
    chosen = (_agents.Choix(("codex",), "codex", B.home), "ok")
    day = {"what_i_did": ["Shipped the login page"], "key_decisions": [], "projects": ["app"], "todo": [],
           "memory": ["Login page shipped"], "said": [], "suspect": False}
    review = {"suspect": False, "constats": [], "lecons": []}
    saved = B.mock.answer
    try:
        B.mock.reset()
        B.mock.answer = json.dumps(day)
        a = dr.ask(dr.SENTINEL + "\n" + PROMPT, chosen, codex_command=B.command)
        check((a.moteur, a.output) == ("codex", day), "the reflection's question: Codex answers, named")
        check(dr.clean_answer(a.output)["what_i_did"] == ["Shipped the login page"], "and its answer is the reflection's")
        sent = B.mock.responses()[0]["body"] if B.mock.responses() else {}
        fmt = (sent.get("text") or {}).get("format") or {}
        check(fmt.get("strict") is True and fmt.get("schema") == dr.SCHEMA, "the reflection's schema, strict, as is")
        check(dr.SYSTEM[:60] in json.dumps(B.mock.reqs, ensure_ascii=False), "the reflection's instructions are sent")
        sch = judge.schema(["E01", "E02"], ["L01"])
        B.mock.reset()
        B.mock.answer = json.dumps(review)
        out = judge.ask('Contrôle.\n<extrait id="E01" note="a.md">La base est sur Neon.</extrait>\n', sch,
                        codex_command=B.command, work_root=B.root, agents=chosen)
        check((out.cause, out.moteur, out.answer) == (None, "codex", review),
              "the review's question: Codex answers, named: %s %s" % (out.cause, out.detail))
        sent = B.mock.responses()[0]["body"] if B.mock.responses() else {}
        fmt = (sent.get("text") or {}).get("format") or {}
        check(fmt.get("strict") is True and fmt.get("schema") == sch, "the review's schema, strict, as is")
        effort = json.dumps(sent.get("reasoning") or {})
        check(judge.CODEX_EFFORT in effort, "the review's effort: %s" % effort)
    finally:
        B.mock.answer = saved


def load_hook(name, module):
    spec = importlib.util.spec_from_file_location(module, os.path.join(ENGINE, "hooks", name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def a_real_codex_session_is_read():
    """A session the real Codex keeps (a user's codex exec, not --ephemeral, a global AGENTS.md), read by
    _codex_rollout.py as the reflection (codex_sessions) and Codex's Stop hook (parse_rollout) read it:
    its whole id, what was typed, the answers, the tool called, and nothing Codex added for the model.
    A session holding the reflection's own prompt is left out."""
    dr = load_hook("daily-reflection.py", "daily_reflection")
    rc = load_hook("session-recap.py", "session_recap")
    home = os.path.join(B.root, "session-home")
    os.makedirs(home)
    shutil.copy(os.path.join(B.home, "auth.json"), home)
    with open(os.path.join(home, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("SESSION-AGENTS-MARKER: global instructions.\n")
    work = os.path.realpath(tempfile.mkdtemp(dir=B.root))
    prompt = "SESSION-PROMPT-MARKER é à 漢字 🙂"
    reply = [mock_openai.message("SESSION-COMMENTARY-MARKER", "msg_s1"),
             mock_openai.fn_call("brain_no_such_tool", {"path": "SESSION-TOOL-MARKER"}, "call_s1")]
    B.mock.reset([reply])
    p = B.raw_exec(work, prompt.encode("utf-8"), home=home, ephemeral=False)
    started = [json.loads(l) for l in p.stdout.decode("utf-8", "replace").splitlines() if '"thread.started"' in l]
    thread = started[0].get("thread_id") if started else None
    check(p.returncode == 0 and thread, "a session of the user's: codex exec ran (%s, %s)"
          % (p.returncode, p.stderr.decode("utf-8", "replace")[-300:]))
    check("SESSION-AGENTS-MARKER" in json.dumps(B.mock.reqs), "its AGENTS.md reached the model")
    paths, packed = rollout.recent(home, 0)
    check(len(paths) == 1 and packed == [], "Codex kept one rollout: %s %s" % (paths, packed))
    s = rollout.read(paths[0]) if paths else None
    if s is None:
        check(False, "the rollout is read")
        return
    check(s.id == thread and len(s.id) == 36, "its whole id, the thread's: %s %s" % (s.id, thread))
    same = os.path.normcase(os.path.basename(s.cwd or "")) == os.path.normcase(os.path.basename(work))
    check(s.source == "exec" and same, "its source and folder: %s %s" % (s.source, s.cwd))
    said = [(i.kind, i.text) for i in s.items if i.kind != "tool"]
    check(said == [("user", prompt), ("assistant", "SESSION-COMMENTARY-MARKER"), ("assistant", B.mock.answer)],
          "what was typed and answered, nothing Codex added: %s" % said)
    tools = [(i.name, i.text) for i in s.items if i.kind == "tool"]
    check(tools == [("brain_no_such_tool", "SESSION-TOOL-MARKER")], "the tool called: %s" % tools)
    dump = json.dumps([i.text for i in s.items], ensure_ascii=False)
    for added in ("SESSION-AGENTS-MARKER", "AGENTS.md", "<environment_context>", "unsupported call"):
        check(added not in dump, "%s is not read" % added)
    with open(paths[0], encoding="utf-8") as f:
        msgs = [r["payload"] for r in map(json.loads, f) if r.get("type") == "response_item"
                and r["payload"].get("type") == "message" and r["payload"].get("role") == "user"]
    marks = [((m.get("internal_chat_message_metadata_passthrough") or {}).get("content_item_kinds"),
              [c.get("text", "")[:40] for c in m.get("content", [])]) for m in msgs]
    agents_md = [m for m in marks if any("SESSION-AGENTS-MARKER" in t or t.startswith("# AGENTS.md") for t in m[1])]
    check(len(agents_md) == 1 and agents_md[0][0] and not any(k.startswith("user.") for k in agents_md[0][0])
          and agents_md[0][1][0].lower().startswith("# agents.md instructions"),
          "the global AGENTS.md: marked as Codex's, its text as Codex's: %s" % marks)
    B.mock.reset([reply])
    B.raw_exec(work, (dr.SENTINEL + "\nSELF-RUN-MARKER").encode("utf-8"), home=home, ephemeral=False)
    # From 23:00 on, what is said is the next day's.
    found, packed = dr.codex_sessions(time.strftime("%Y-%m-%d", time.localtime(time.time() + 3600)), home)
    labels = [label for label, _, _ in found]
    check(labels == ["codex %s · exec · cwd=%s" % (thread, s.cwd)],
          "the reflection reads it, says it was a codex exec, the kit's own left out: %s" % labels)
    text = found[0][1] if found else ""
    check(" user: " + prompt in text and "   → brain_no_such_tool SESSION-TOOL-MARKER" in text
          and "SELF-RUN" not in text and "SESSION-AGENTS-MARKER" not in text, "the reflection's text of it")
    stats = rc.parse_rollout(paths[0])
    check((stats["first_prompt"], dict(stats["tools"]), stats["files"]) ==
          (prompt, {"brain_no_such_tool": 1}, {"SESSION-TOOL-MARKER"}), "Codex's Stop hook reads it: %s" % stats)


# ── the kit installed for someone, then their sessions (codex_sessions.py) ──

def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)


def copy_of_the_kit(to, installer):
    """The kit as someone downloads it, with Codex open: its gate is closed on every system today."""
    os.makedirs(to)
    for name in (installer, "VERSION", "engine", "skills", "vault-skeleton", "onboarding"):
        (shutil.copytree if os.path.isdir(os.path.join(REPO, name)) else shutil.copy)(
            os.path.join(REPO, name), os.path.join(to, name))
    gate = os.path.join(to, "engine", "hooks", "_agents.py")
    with open(gate, encoding="utf-8") as f:
        opened = cap.open_gate(f.read())
    check(opened is not None, "the gate's line, opened in the kit's copy")
    write(gate, opened or "")


def without(program):
    """PATH without the folders that have it: the installer has to bring its own."""
    return os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                           if d and not os.path.exists(os.path.join(d, program)))


def run_the_installer(argv, env, done, approved, codex_bin, config):
    """done and approved: what it says at the end, and of Codex's hook. config: the person's config.toml."""
    with open(config, encoding="utf-8") as f:
        theirs = f.read()
    p = subprocess.run(argv, stdin=subprocess.DEVNULL, env=env, capture_output=True, timeout=900)
    out = (p.stdout + p.stderr).decode("utf-8", "replace")
    print("the installer's Codex lines:\n" + "\n".join(l for l in out.splitlines() if "odex" in l))
    if p.returncode or done not in out or not os.path.isfile(codex_bin):
        raise RuntimeError("the installer did not finish, or brought no Codex (%s): %s" % (p.returncode, out[-2000:]))
    v = subprocess.run([codex_bin, "--version"], capture_output=True, text=True).stdout.strip()
    check(v == "codex-cli " + PINNED, "Codex from its pinned installer: %s" % v)
    check(approved in out, "the installer says that Codex's hook is approved")
    with open(config, encoding="utf-8") as f:
        now = f.read()
    check(now.startswith(theirs) and now.count("[hooks.state.") == 1,
          "config.toml: what the person had, then one hook approved: %s" % now[len(theirs):])


def install_sh():
    """install.sh --agents codex in a home of its own, with stand-ins that do nothing for what would schedule jobs,
    install Obsidian or reach gbrain. The person it was run for."""
    root = os.path.join(B.root, "install")
    kit, home, stubs = (os.path.join(root, n) for n in ("kit", "home", "bin"))
    vault, chome, bun = (os.path.join(home, *n) for n in (("Documents", "Brain"), (".codex",), (".bun", "bin")))
    copy_of_the_kit(kit, "install.sh")
    write(os.path.join(kit, "test-hooks.sh"), "#!/bin/sh\nexit 0\n")
    for t in ("launchctl", "systemctl", "loginctl", "crontab", "brew", "sudo", "apt-get"):
        write(os.path.join(stubs, t), "#!/bin/sh\n" + ('[ "$1" = -l ] && { echo "no crontab for $USER" >&2; exit 1; }\n' if t == "crontab" else "")
              + ("exit 1\n" if t == "systemctl" else "exit 0\n"), 0o755)
    for t in ("bun", "gbrain"):
        write(os.path.join(bun, t), "#!/bin/sh\nexit 0\n", 0o755)
    os.makedirs(os.path.join(home, "DEV", "gbrain", ".git"))
    config = os.path.join(chome, "config.toml")
    write(config, cs.settings(B.mock, vault), 0o600)
    user = os.environ.get("USER") or "runner"
    env = {"HOME": home, "PATH": stubs + os.pathsep + without("codex"), "USER": user, "LOGNAME": user,
           "TMPDIR": os.path.join(root, "tmp"), "LANG": "en_US.UTF-8", "SHELL": "/bin/bash", "GIT_TERMINAL_PROMPT": "0"}
    os.makedirs(env["TMPDIR"])
    codex_bin = os.path.join(home, ".local", "bin", "codex")
    run_the_installer(["bash", os.path.join(kit, "install.sh"), "--agents", "codex"], env, "brain-in-a-box installed",
                      "its hook approved for you", codex_bin, config)
    write(os.path.join(bun, "gbrain"), cs.gbrain(B.mock), 0o755)
    write(os.path.join(home, ".gbrain", "config.json"), "{}")   # gbq asks gbrain where it was set up
    cs.login(chome)
    cs.remember(vault)
    env["PATH"] = os.path.dirname(codex_bin) + os.pathsep + env["PATH"]
    return cs.Person([codex_bin], env, vault, chome, B.mock, check, (["--no-daemon"], []))


FAKE_EXE = r"""class P {{ static int Main() {{ System.Console.WriteLine("{}"); return 0; }} }}"""


def stand_in_exe(path, line):
    """A program that prints one line: what install.ps1 asks Bun for, so it does not download one."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    src = path + ".cs"
    with open(src, "w", encoding="ascii") as f:
        f.write(FAKE_EXE.format(line))
    csc = os.path.join(os.environ["WINDIR"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
    subprocess.run([csc, "/nologo", "/out:" + path, src], check=True, capture_output=True)


def path_of_a_new_window():
    """What a window opened now gets on Windows: the machine's folders, then the person's. The installer adds its own."""
    import winreg
    path = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        with winreg.OpenKey(root, key) as k:
            path.append(winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(k, "Path")[0]))
    return ";".join(path)


def install_ps1():
    """install.ps1 -Agents codex, with stand-ins for what would install Bun, gbrain or Obsidian, a LOCALAPPDATA, a
    CODEX_HOME and a vault of its own; the home folder is the runner's. The person it was run for, in a window
    opened after it."""
    root, home = os.path.join(B.root, "install"), os.path.expanduser("~")
    kit, local, chome, vault, bun = (os.path.join(root, n) for n in ("kit", "localappdata", "codex-home", "Brain", "bun"))
    copy_of_the_kit(kit, "install.ps1")
    # Bun at the pinned version, a folder where gbrain goes that is not a clone (gbrain left out), Obsidian.
    with open(os.path.join(ENGINE, "gbrain-pin.json"), encoding="utf-8") as f:
        stand_in_exe(os.path.join(bun, "bin", "bun.exe"), json.load(f)["bun"])
    write(os.path.join(home, "DEV", "gbrain", "notes.txt"), "not gbrain\n")
    write(os.path.join(local, "Programs", "Obsidian", "Obsidian.exe"), "")
    config = os.path.join(chome, "config.toml")
    write(config, cs.settings(B.mock, vault))
    env = {k: v for k, v in os.environ.items()
           if k not in CANARIES and k not in ("VOYAGE_API_KEY", "RUST_LOG") and not k.startswith("CODEX_")}
    env.update(LOCALAPPDATA=local, CODEX_HOME=chome, BUN_INSTALL=bun, BRAIN_DIR=vault, PATH=without("codex.exe"))
    codex_bin = os.path.join(local, "Programs", "OpenAI", "Codex", "bin", "codex.exe")
    try:
        run_the_installer(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           os.path.join(kit, "install.ps1"), "-Agents", "codex"], env, "brain-in-a-box est installe",
                          "son hook approuve pour toi", codex_bin, config)
    finally:
        log = os.path.join(home, ".brain-in-a-box", "install.log")
        if os.path.isfile(log):
            with open(log, encoding="utf-8", errors="replace") as f:
                text = f.read()
            print("install.log, from Codex's installer on:", text[text.rfind("> codex :"):][:6000] if "> codex :" in text else "(not run)")
    cs.login(chome)
    cs.remember(vault)
    env["PATH"] = path_of_a_new_window()
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", 'gbq query "spare key"'], env=env,
                       cwd=vault, capture_output=True, timeout=120)
    said = (r.stdout + r.stderr).decode("utf-8", "replace")
    check(cs.NOTE in said, "gbq, by its name alone in a window opened after the install, finds their note: %s" % said[:600])
    return cs.Person([codex_bin], env, vault, chome, B.mock, check)


def the_kit_s_own_questions_run_no_hook(p):
    """The reflection and the review ask Codex with the person's own CODEX_HOME, where the hook is approved: the
    launcher keeps it from running. In its place, at the same path, a program that leaves a mark."""
    bridge = os.path.join(p.env["USERPROFILE" if WINDOWS else "HOME"], ".claude", "hooks", "brain", "agent-bridge.py")
    mark = os.path.join(B.root, "the-hook-ran")
    with open(bridge, encoding="utf-8") as f:
        whole = f.read()
    try:
        write(bridge, "#!/usr/bin/env python3\nopen(%r, 'w').close()\n" % mark)
        write(os.path.join(p.codex_home, "auth.json"), json.dumps(mock_openai.fake_auth()))
        B.mock.reset()
        a = codex.run(PROMPT, SCHEMA, SYSTEM, codex_home=p.codex_home, timeout=180, command=B.command, work_root=B.root)
        check(a.output == {"verdict": "ok", "n": 7} and not os.path.exists(mark), "the launcher's own question is answered, "
              "and the hook does not run")
        B.raw_exec(p.vault, home=p.codex_home)
        check(os.path.exists(mark), "control: codex exec, without the launcher, runs it")
    finally:
        write(bridge, whole)
        cs.login(p.codex_home)


def gbq_has_no_rule_on_windows(p):
    """gbq is gbq.cmd there, and cmd.exe reads its arguments again. Control: the rule of macOS and Linux, at this
    gbq.cmd, would let Codex run gbq query 'x&cd.>w' without asking, and run through PowerShell as Codex runs it,
    the "&" starts a second command."""
    if not WINDOWS:
        print("on macOS and Linux gbq has a rule: only_the_plain_search_runs_without_a_question")
        return
    check(not os.path.exists(os.path.join(p.codex_home, "rules")), "no gbq rule in Codex's home: Codex asks before any gbq")
    gbq = os.path.join(p.env["USERPROFILE"], ".local", "bin", "gbq.cmd")
    witness, rules = os.path.join(B.root, "second-command"), os.path.join(B.root, "unix.rules")
    arg = "x&cd.>" + witness
    with open(os.path.join(ENGINE, "codex", "brain-in-a-box.rules"), encoding="utf-8") as f:
        write(rules, f.read().replace('"@GBQ@"', json.dumps(gbq)))
    r = subprocess.run(p.codex + ["execpolicy", "check", "--resolve-host-executables", "--rules", rules, "--", "gbq", "query", arg],
                       capture_output=True, text=True)
    try:
        allowed = json.loads(r.stdout).get("decision")
    except ValueError:
        allowed = "error: %s %s" % (r.stdout[-200:], r.stderr[-200:])
    check(" " not in witness and allowed == "allow",
          "control: that rule, at this gbq.cmd, would let Codex run gbq query '%s' without asking (%s)" % (arg, allowed))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "& '%s' query '%s'" % (gbq, arg)],
                   capture_output=True, timeout=120)
    check(os.path.exists(witness), "control: run through PowerShell, the & of gbq query '%s' starts a second command" % arg)


def the_sessions_with_the_newest_codex(p, newest):
    """People's own updates bring it. What fails is told and not counted: the kit's changes do not wait for OpenAI's."""
    p.codex, known = [newest], len(FAILURES)
    print("the newest:", subprocess.run(p.codex + ["--version"], capture_output=True, text=True).stdout.strip())
    for session in cs.SESSIONS:
        scenario(session, p)
    for what in FAILURES[known:]:
        print("::warning title=The newest Codex::" + what.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
    del FAILURES[known:]


def main():
    global B
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("codex_mock.py writes Codex's system settings: it runs on a CI runner only")
    B = Bench()
    if not B.codex:
        sys.exit("FAIL  no codex to run (the official installer's place, or PATH)")
    print("codex:", B.codex[0], subprocess.run(B.codex + ["--version"], capture_output=True, text=True).stdout.strip())
    try:
        for fn in (answers_with_everything_locked, forced_tool_calls_are_refused, an_unknown_feature_pauses_codex,
                   the_user_s_mcp_server_never_starts, a_system_config_is_neutralised,
                   a_system_otel_exporter_gets_nothing, requirements_pause_codex,
                   a_system_folder_other_accounts_could_change_pauses_codex, an_api_key_login_is_refused, the_reflection_and_the_review_ask_codex_through_the_choice,
                   a_real_codex_session_is_read):
            scenario(fn)
        person = scenario(install_ps1 if WINDOWS else install_sh)
        if person:
            for fn in cs.SESSIONS + (the_kit_s_own_questions_run_no_hook, gbq_has_no_rule_on_windows):
                scenario(fn, person)
            if os.environ.get("CODEX_NEWEST"):
                scenario(the_sessions_with_the_newest_codex, person, os.environ["CODEX_NEWEST"])
    finally:
        B.mock.close()
        B.trap.close()
        shutil.rmtree(B.root, ignore_errors=True)
    print("\n%d failure(s)" % len(FAILURES) + "".join("\n  - " + f for f in FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
