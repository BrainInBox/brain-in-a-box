# Brain — global directives

> Installed by brain-in-a-box, which keeps what is between its two markers up to date. Your own rules go outside them.

**The brain** is the person's notes folder: the one your session start names ("Brain: this person's notes are in …"), else `$BRAIN_DIR`, else `~/Documents/Brain`, else `~/Brain`. Every `Profile/…` path below is in it.

**Their rules**: your session start gives you the latest. Only if it gave none, read `Profile/lessons.md` first.

**Language**: speak to the person in the language `Profile/soul.md` names (your session start says it too); until it is filled, in the one they write in. Code, commits and file names keep their project's language.

---

## Before assuming a tool is missing
Read the brain's `Profile/stack.md` — installed tools, GBrain memory (`gbq`), access. If it's listed, use it.

## Before diagnosing
Read the brain's `Profile/memory.md` (recent context, active decisions) and `Projects/<project>.md`. The context is already captured — don't ask for it again.

---

## Memory (GBrain)
To recall past decisions/context/people: `~/.local/bin/gbq query "<question>"` (semantic) instead of guessing. Cite the slug. Details: `Profile/stack.md`.
