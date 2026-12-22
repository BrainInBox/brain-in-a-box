"""brain-in-a-box for Hermes: before each turn, agent-bridge.py says what to add to the message.

The brain goes in once per conversation: Hermes sends it again with the message it came with. It goes
in again when it is no longer there (a compacted conversation). Nothing for a scheduled job nor for a
sub-agent. Any error adds nothing: the turn goes on as without the plugin.
"""
import json
import os
import subprocess

PYTHON = "@PYTHON@"
BRIDGE = "@BRIDGE@"
MARK = "Brain: this person's notes are in "
TIMEOUT = 15
_ctx = None


def _cwd():
    """The session's folder: the plugin may run in Hermes' gateway, whose own folder says nothing."""
    try:
        return _ctx.session_cwd() or ""
    except Exception:
        pass
    try:
        return os.getcwd()
    except OSError:
        return ""


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def _has_brain(history):
    return any(MARK in _text(m.get("api_content")) or MARK in _text(m.get("content"))
               for m in history if isinstance(m, dict))


def pre_llm_call(session_id="", user_message="", conversation_history=None, is_first_turn=False, platform="",
                 parent_session_id="", **_):
    if platform == "cron" or (parent_session_id and is_first_turn):
        return None
    try:
        r = subprocess.run([PYTHON, BRIDGE, "--agent", "hermes"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=TIMEOUT, input=json.dumps({
                               "session_id": session_id, "prompt": _text(user_message), "cwd": _cwd(),
                               "start": not _has_brain(conversation_history or [])}).encode())
        d = json.loads(r.stdout.decode("utf-8"))
        text = "\n\n".join(t for t in (d.get("brain"), d.get("reminder")) if t)
    except Exception:
        return None
    return {"context": text} if text else None


def register(ctx):
    global _ctx
    _ctx = ctx
    ctx.register_hook("pre_llm_call", pre_llm_call)
