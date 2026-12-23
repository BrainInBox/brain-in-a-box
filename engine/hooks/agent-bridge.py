#!/usr/bin/env python3
"""The kit's hooks for the agents that are not Claude Code: Codex, Hermes, OpenCode, Gemini CLI and
Antigravity. Each has its own way to call a hook; this turns it into the kit's and back.

    agent-bridge.py --agent codex|hermes|opencode|gemini|antigravity      (its JSON on stdin)

What a session gets when it starts, from the same scripts as Claude Code's: where the brain is, the language to
speak, the rules, the latest lessons, the names of the latest notes, how to search them and what to write down
(controle-sessionstart.py), and the night's work, when it was missed (gbrain-update-check.py).
What the brain gets: one block per session in the day's journal (its first message, its folder), and, from
OpenCode, Gemini CLI and Antigravity, the person's messages, kept a week for the evening's reflection. Gemini
CLI and Antigravity send a command's text as if it had been typed, and OpenCode 2 a program's message: theirs
are for the journal only. Codex gives nothing here: one hook to approve, at the start, and none that could hold a
message back. The evening reads the conversations it keeps (daily-reflection.py).

Hermes and OpenCode are called by the kit's own plugins (engine/harness/), with
{"session_id", "prompt", "cwd", "start"}, and get {"brain"}. OpenCode's adds "keep": whether
this message may be kept (true), in the journal alone ("journal") or not at all. Codex, Gemini CLI and
Antigravity call it themselves (wired by engine/harness/wire.py) and get the answer their
documentation asks for.

Never blocks an agent: any error is silence, exit code 0. Nothing in a run without a person
(BRAIN_HEADLESS=1, claude -p) nor for a sub-agent.
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
NAMES = {"codex": "codex", "hermes": "hermes", "opencode": "opencode", "gemini": "gemini", "antigravity": "antigravity"}
HOOK_CONTEXT = re.compile(r"\A\s*<hook_context>.*?</hook_context>\s*", re.S)
SID = re.compile(r"[A-Za-z0-9_-]{1,128}")
HOOK_TIMEOUT = 6
SEEN_DAYS, KEPT_DAYS = 30, 7
KEPT_MAX = 4_000   # characters of a message: a longer one is a paste


def load(name):
    """A hook of the kit's, as a module: their names have a dash."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def hook(name, payload, cwd):
    """What a hook of the kit's adds to the session ("" for nothing)."""
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, name + ".py")], input=json.dumps(payload).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=HOOK_TIMEOUT,
                           cwd=cwd if cwd and os.path.isdir(cwd) else None)
        text = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        return text if isinstance(text, str) else ""
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return ""


def brain(agent, cwd, source="startup"):
    """What Claude Code is told, with the search by its full path: on Windows, their shell is not Git Bash. For
    Codex, as in all it reads (_kit.in_full)."""
    home = os.path.expanduser("~")
    gbq = os.path.join(home, ".local", "bin", "gbq.cmd" if os.name == "nt" else "gbq")
    if agent == "codex":
        import _kit
        gbq = _kit.in_full(_kit.typed("~/.local/bin/gbq"), home)
    text = hook("controle-sessionstart", {"source": source, "gbq": gbq, "brain_agent": agent}, cwd)
    if text:
        hook("gbrain-update-check", {}, cwd)
    return text


def session_file(name, sid):
    return os.path.join(os.path.expanduser("~"), ".brain-in-a-box", "sessions", "%s-%s" % (name, sid))


def forget(d, days):
    """Erases the files of this folder of ours that nothing touched for so many days."""
    limit = time.time() - days * 86400
    for e in os.scandir(d):
        try:
            if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(e.path)
        except OSError:
            pass   # another session erased it first


def seen(name, sid, mark=""):
    """(first time for this session, first time for this mark in it). One small file per session, no
    text in it: a hash of the mark."""
    p = session_file(name, sid)
    d = os.path.dirname(p)
    os.makedirs(d, mode=0o700, exist_ok=True)
    new = hashlib.sha256(mark.encode("utf-8", "replace")).hexdigest()
    try:
        with open(p, encoding="ascii") as f:
            old = f.read()
    except FileNotFoundError:
        old = None
        forget(d, SEEN_DAYS)
    if old != new:
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".")
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(new)
        os.replace(tmp, p)
    return old is None, old != new


def journal(agent, sid, prompt, cwd):
    """One block for this session in the day's journal, in the section and form session-recap.py uses."""
    temp = (tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir()), "/tmp", "/private/tmp")
    if cwd and any(cwd == t or cwd.startswith(t + os.sep) for t in temp):
        return
    recap = load("session-recap")
    vault = recap.brain_dir(os.path.expanduser("~"))
    if not vault:
        return
    from pathlib import Path
    where = recap.clean_item(recap.short_cwd(cwd), 200).lstrip("=$ ") if cwd else ""
    lines = ["- **%s** `%s` %s · sid:`%s`" % (time.strftime("%H:%M"), where or "?", NAMES[agent], sid)]
    said = recap.clean_item(prompt, 140)
    if said:
        lines.append("  - intent: " + said)
    with recap.one_writer():
        recap.upsert_session(Path(vault) / "Journal" / (time.strftime("%Y-%m-%d") + ".md"), sid, "\n".join(lines), agent)


def noted(agent, sid, prompt, cwd, said=True):
    """The session in the journal, once: marked when it is written, so the next message tries again after a
    failure, which never costs the session its context. said: with the first words of this message."""
    name = "journal-" + agent
    try:
        if prompt and SID.fullmatch(sid) and not os.path.exists(session_file(name, sid)):
            journal(agent, sid, prompt if said else "", cwd)
            seen(name, sid)
    except Exception:
        pass


def kept(agent, sid, prompt, cwd):
    """This message of the person's, for the evening's reflection (daily-reflection.py), which cannot read these
    agents' own files: outside the vault, keys masked, for the person's eyes only, in the form of Claude Code's
    transcripts. A week at most, with or without that reflection: a new file erases the old ones."""
    try:
        if not prompt.strip() or not SID.fullmatch(sid):
            return
        from _redact import redact
        d = os.path.join(os.path.expanduser("~"), ".brain-in-a-box", "said")
        os.makedirs(d, mode=0o700, exist_ok=True)
        line = json.dumps({"type": "user", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cwd": cwd,
                           "message": {"content": redact(prompt)[0][:KEPT_MAX]}})
        p = os.path.join(d, "%s-%s.%s.jsonl" % (agent, sid, time.strftime("%Y-%m-%d")))
        if not os.path.exists(p):
            forget(d, KEPT_DAYS)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(line.encode() + b"\n")
    except Exception:
        pass


def text_of(d, *keys):
    for k in keys:
        if isinstance(d.get(k), str):
            return d[k]
    return ""


def plugin(agent, d):
    sid, prompt, cwd = text_of(d, "session_id"), text_of(d, "prompt"), text_of(d, "cwd")
    b = brain(agent, cwd) if d.get("start") is True else ""
    keep = d.get("keep") if agent == "opencode" else None   # Hermes's own database is read
    noted(agent, sid, prompt, cwd, said=keep in (True, "journal") or agent == "hermes")
    if keep in (True, "journal"):   # daily-reflection.py takes a rule from "opencode", never from "opencode2"
        kept("opencode" if keep is True else "opencode2", sid, prompt, cwd)
    return {"brain": b}


def codex(agent, d):
    """The start of a conversation a person opens: the first line of its file says who did. "codex exec" is
    a program's, and may keep no file at all. A resumed conversation has the brain already, a compacted
    one has lost it."""
    import _agents
    path = text_of(d, "transcript_path")
    if d.get("source") not in ("startup", "clear", "compact") or not path:
        return {}
    opened = _agents._source(path)
    if opened is not _agents.PAS_ECRIT and opened not in _agents.SOURCES_TAPEES:
        return {}
    text = brain(agent, text_of(d, "cwd"), d["source"])
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}} if text else {}


def gemini(agent, d):
    event, cwd, text = text_of(d, "hook_event_name"), text_of(d, "cwd"), ""
    if event == "SessionStart":
        # A resumed session has it already.
        text = brain(agent, cwd, d["source"]) if d.get("source") in ("startup", "clear") else ""
    elif event == "BeforeAgent":
        # Without a terminal (gemini -p), what SessionStart added comes back in front of the message.
        sid, sent = text_of(d, "session_id"), text_of(d, "prompt")
        prompt = HOOK_CONTEXT.sub("", sent)
        noted(agent, sid, prompt, cwd)
        if prompt == sent:   # typed in a terminal
            kept(agent, sid, prompt, cwd)
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}} if text else {}


def antigravity(agent, d):
    """PreInvocation comes before every call to the model, several times for one message: the brain is
    given at the first one of a conversation."""
    sid, prompt, cwd = text_of(d, "conversationId"), text_of(d, "lastUserInput"), text_of(d, "cwd")
    if not SID.fullmatch(sid) or text_of(d, "rootConversationId") not in ("", sid):
        return {}
    start, message = seen(agent, sid, prompt)
    text = brain(agent, cwd) if start else ""
    noted(agent, sid, prompt, cwd)
    if message:
        kept(agent, sid, prompt, cwd)
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {}


def main(argv):
    if len(argv) != 2 or argv[0] != "--agent" or argv[1] not in NAMES:
        return {}
    if os.environ.get("BRAIN_HEADLESS") == "1" or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return {}
    d = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    if not isinstance(d, dict):
        return {}
    return {"codex": codex, "gemini": gemini, "antigravity": antigravity}.get(argv[1], plugin)(argv[1], d)


if __name__ == "__main__":
    try:
        answer = main(sys.argv[1:])
    except Exception:
        answer = {}
    sys.stdout.write(json.dumps(answer) + "\n")
    sys.exit(0)
