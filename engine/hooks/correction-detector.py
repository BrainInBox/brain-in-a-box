#!/usr/bin/env python3
"""UserPromptSubmit hook that does nothing any more: every conversation starts with what to write down, and the
evening catches up on the rest."""
# Kept and wired for the Bibo app, which looks for this name in settings.json; delete it once no app in use does.
import sys

try:
    sys.stdin.buffer.read()   # to the end: an agent may take a hook gone too early for a failed one
except Exception:
    pass
