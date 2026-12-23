# Brain — global directives

> Installed by brain-in-a-box, which keeps what is between its two markers up to date. Your own rules go outside them.

**The brain** is the person's notes folder: the one your session start names ("Brain: this person's notes are in …"), else `$BRAIN_DIR`, else `~/Documents/Brain`, else `~/Brain`. Every `Profile/…` path below is in it.

**Their rules**: your session start gives you the latest. Only if it gave none, read `Profile/lessons.md` first.

**Language**: speak to the person in the language `Profile/soul.md` names (your session start says it too); until it is filled, in the one they write in. Code, commits and file names keep their project's language.

---

## 0. Rule #1 ABSOLUTE — Capture corrections (BLOCKING)

Applies in EVERY repo, EVERY session, when the person corrects you (negation, "actually", "instead", "avoid", reproach, preference). A hook looks for these too, and adds a `⚠️ CORRECTION DETECTED` reminder.

In the same answer, BEFORE anything else:
1. **Apply** the correction.
2. **Append** a line to the brain's `Profile/lessons.md` under today's header (`## YYYY-MM-DD`).
   Format: `- **[short context]** → rule: [what to do] (when: [trigger])`
3. **Confirm** visibly, in their language: `✓ noted in lessons.md` (French: `✓ noté dans lessons.md`)

Non-negotiable. If you can't write the file, say so explicitly.

## Before assuming a tool is missing
Read the brain's `Profile/stack.md` — installed tools, GBrain memory (`gbq`), access. If it's listed, use it.

## Before diagnosing
Read the brain's `Profile/memory.md` (recent context, active decisions) and `Projects/<project>.md`. The context is already captured — don't ask for it again.

---

## Memory (GBrain)
To recall past decisions/context/people: `~/.local/bin/gbq query "<question>"` (semantic) instead of guessing. Cite the slug. Details: `Profile/stack.md`.
