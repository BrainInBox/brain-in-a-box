# CLAUDE.md — Global directives ({{NAME}})

> Installed by brain-in-a-box. If you already had a `~/.claude/CLAUDE.md`, this block was APPENDED (never overwritten). Keep what serves you.

The governing loop for all work: **gather context → take action → verify work → repeat.**

**The brain** is the person's notes folder: the one your session start names ("Brain: this person's notes are in …"), else `$BRAIN_DIR`, else `~/Documents/Brain`, else `~/Brain`. Every `Profile/…` path below is in it.

**Language**: speak to the person in the language `Profile/soul.md` names (your session start says it too); until it is filled, in the one they write in. Code, commits and file names keep their project's language.

---

## 0b. Before assuming a tool is missing
Read the brain's `Profile/stack.md` — installed tools, GBrain memory (`gbq`), access. If it's listed, use it.

## 0c. Before diagnosing
Read the brain's `Profile/memory.md` (recent context, active decisions) and `Projects/<project>.md`. The context is already captured — don't ask for it again.

---

## Engineering directives

- **Delete before build**: before refactoring a file >300 LOC, remove dead code. Separate commit.
- **Phased execution**: never a multi-file refactor in one response. Max ~5 files/phase, verify between each.
- **Plan and build are separate**: "make a plan" = plan only, no code before "go".
- **Forced verification**: before "done", run type-checker + linter + tests. If nothing is configured, say so. Never "Done!" with open errors.
- **Edit safety**: re-read a file before editing it (context may be stale). Re-read after >10 messages.
- **Security first**: injection, authz, exposed secrets, weak crypto, race conditions. Flag any vuln, even out of scope. Never commit/log a secret (.env, *.pem, *.key, tokens).
- **Don't over-engineer**: simple and correct beats elaborate and speculative.
- **Destructive action safety**: never delete a file without checking references. Never push to a shared repo without an explicit request.

---

## Memory (GBrain)
To recall past decisions/context/people: `~/.local/bin/gbq query "<question>"` (semantic) instead of guessing. Cite the slug. Details: `Profile/stack.md`.
