#!/usr/bin/env python3
"""The kit's hooks for the agents that are neither Claude Code nor Codex: Hermes, OpenCode, Gemini CLI
and Antigravity. Each has its own way to call a hook; this turns it into the kit's and back.

    agent-bridge.py --agent hermes|opencode|gemini|antigravity      (its JSON on stdin)

What a session gets, from the same scripts as Claude Code's:
- when it starts, where the brain is, how to search it, the language to speak and the latest lessons
  (controle-sessionstart.py), and the night's work, when it was missed (gbrain-update-check.py);
- on a message that corrects the agent, the reminder to write the rule down (correction-detector.py).
What the brain gets: one block per session in the day's journal (its first message, its folder).

Hermes and OpenCode are called by the kit's own plugins (engine/harness/), with
{"session_id", "prompt", "cwd", "start"}, and get {"brain", "reminder"}. Gemini CLI and Antigravity
call it themselves (wired by engine/harness/wire.py) and get the answer their documentation asks for.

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
NAMES = {"hermes": "hermes", "opencode": "opencode", "gemini": "gemini", "antigravity": "antigravity"}
HOOK_CONTEXT = re.compile(r"\A\s*<hook_context>.*?</hook_context>\s*", re.S)
SID = re.compile(r"[A-Za-z0-9_-]{1,128}")
HOOK_TIMEOUT = 6
# Hermes writes a longer answer to a file and shows the agent its beginning only.
TOTAL_MAX = 9_900
SEEN_DAYS = 30


def load(name):
    """A hook of the kit's, as a module: their names have a dash."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def hook(name, payload, cwd):
    """What a hook of the kit's adds to the session ("" for nothing)."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, name + ".py")], input=json.dumps(payload).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=HOOK_TIMEOUT, env=env,
                           cwd=cwd if cwd and os.path.isdir(cwd) else None)
        text = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        return text if isinstance(text, str) else ""
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return ""


def brain(cwd, source="startup"):
    text = hook("controle-sessionstart", {"source": source}, cwd)
    if not text:
        return ""
    hook("gbrain-update-check", {}, cwd)
    from _vault_write import brain_or_default, profile_dir
    home = os.path.expanduser("~")
    gbq = os.path.join(home, ".local", "bin", "gbq.cmd" if os.name == "nt" else "gbq")
    profile = profile_dir(brain_or_default(home))
    return text + ("\nThis is their memory: before you guess, or ask them again, search it with "
                   "%s query \"<question>\". Their active decisions are in %s/memory.md, their tools and "
                   "access in %s/stack.md." % (gbq, profile, profile))


def reminder(prompt, cwd):
    return hook("correction-detector", {"prompt": prompt, "cwd": cwd}, cwd) if prompt else ""


def seen(agent, sid, mark=""):
    """(first time for this session, first time for this mark in it). One small file per session, no
    text in it: a hash of the mark."""
    d = os.path.join(os.path.expanduser("~"), ".brain-in-a-box", "sessions")
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, "%s-%s" % (agent, sid))
    new = hashlib.sha256(mark.encode("utf-8", "replace")).hexdigest()
    try:
        with open(p, encoding="ascii") as f:
            old = f.read()
    except FileNotFoundError:
        old = None
        limit = time.time() - SEEN_DAYS * 86400
        for e in os.scandir(d):
            if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(e.path)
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
    recap.upsert_session(Path(vault) / "Journal" / (time.strftime("%Y-%m-%d") + ".md"), sid, "\n".join(lines), agent)


def noted(agent, sid, prompt, cwd):
    """The session in the journal, once; a failure there never costs the session its context."""
    try:
        if prompt and SID.fullmatch(sid) and seen(agent, sid)[0]:
            journal(agent, sid, prompt, cwd)
    except Exception:
        pass


def text_of(d, *keys):
    for k in keys:
        if isinstance(d.get(k), str):
            return d[k]
    return ""


def joined(*parts):
    """The parts that fit, the first ones first."""
    out = ""
    for p in parts:
        if p and len(out) + len(p) + 2 <= TOTAL_MAX:
            out += ("\n\n" if out else "") + p
    return out


def plugin(agent, d):
    sid, prompt, cwd = text_of(d, "session_id"), text_of(d, "prompt"), text_of(d, "cwd")
    b = brain(cwd) if d.get("start") is True else ""
    r = reminder(prompt, cwd)
    noted(agent, sid, prompt, cwd)
    return {"brain": b, "reminder": r if len(b) + len(r) + 2 <= TOTAL_MAX else ""}


def gemini(agent, d):
    event, cwd = text_of(d, "hook_event_name"), text_of(d, "cwd")
    if event == "SessionStart":
        # A resumed session has it already.
        text = brain(cwd, d["source"]) if d.get("source") in ("startup", "clear") else ""
    elif event == "BeforeAgent":
        # Without a terminal (gemini -p), what SessionStart added comes back in front of the message.
        prompt = HOOK_CONTEXT.sub("", text_of(d, "prompt"))
        text = reminder(prompt, cwd)
        noted(agent, text_of(d, "session_id"), prompt, cwd)
    else:
        text = ""
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}} if text else {}


def antigravity(agent, d):
    """PreInvocation comes before every call to the model, several times for one message: the brain is
    given at the first one of a conversation, a reminder at the first one of a message."""
    sid, prompt, cwd = text_of(d, "conversationId"), text_of(d, "lastUserInput"), text_of(d, "cwd")
    if not SID.fullmatch(sid) or text_of(d, "rootConversationId") not in ("", sid):
        return {}
    start, message = seen(agent, sid, prompt)
    text = joined(brain(cwd) if start else "", reminder(prompt, cwd) if message else "")
    if start and prompt:
        try:
            journal(agent, sid, prompt, cwd)
        except Exception:
            pass
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {}


def main(argv):
    if len(argv) != 2 or argv[0] != "--agent" or argv[1] not in NAMES:
        return {}
    if os.environ.get("BRAIN_HEADLESS") == "1" or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return {}
    d = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    if not isinstance(d, dict):
        return {}
    return {"gemini": gemini, "antigravity": antigravity}.get(argv[1], plugin)(argv[1], d)


if __name__ == "__main__":
    try:
        answer = main(sys.argv[1:])
    except Exception:
        answer = {}
    sys.stdout.write(json.dumps(answer) + "\n")
    sys.exit(0)
