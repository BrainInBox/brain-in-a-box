> Cette note est pour Claude. Pour toi : ouvre « Commence ici ».

# Brain — personal second brain

This folder is the person's second brain: their notes, which you read and write when started here.
The global `~/.claude/CLAUDE.md` also applies. This file adds Brain-specific context.

Language: the one `Profile/soul.md` names. Until the onboarding fills it, the language your session start names, else the one the person writes in.

---

## SessionStart — REQUIRED

On open, read in this order BEFORE responding to anything:
1. `Profile/soul.md` — personality, values, style
2. `Profile/memory.md` — key decisions + recent context
3. `Profile/lessons.md` — past corrections to never repeat
4. `Profile/about.md` — who they are. Not a developer (or not said yet)? Plain words, no jargon nor acronym, one step at a time; they never type a command or edit a file: you do it, after saying what in one sentence.

---

## Memory recall — GBrain (`gbq`)

Before answering about a past decision/context/person, **query instead of guessing**: the question in quotes, then ten or so words the note would use (synonyms, names, the other language).
```
~/.local/bin/gbq query "How long does Koffi take to pay?" échéance délai facture paiement payment terms net 45
```
Always `gbq`, never `gbrain` directly. Cite the note. The first line says which search answered: by words, which reads the notes as they are now; by meaning (GBrain, with a key), which learns the new ones every night. See `Profile/stack.md`.

---

## Vault structure

| Folder | Content |
|---|---|
| `Profile/` | Identity, rules, business, stack (permanent) |
| `Team/` | Humans on the team — one file per person (gstack-style entity) |
| `Agents/` | AI agents on the team — same schema as `Team/`, both first-class |
| `Decisions/` | One file per meaningful decision (`YYYY-MM-DD-<slug>.md`) |
| `Skills/` | Procedures in [gstack SKILL.md format](https://github.com/garrytan/gstack) (YAML triggers + workflow) |
| `Guides/` | Procedures Bibo's guide walked the person through in a software, saved by them (created with the first) |
| `Journal/` | Daily notes YYYY-MM-DD.md (auto) |
| `Projects/` | Active projects (roadmap, status) |
| `Clients/` | Actifs/, Prospects/ |
| `Resources/` | Templates/, reusable |
| `Commence ici.md` | The person's map of this folder, in plain French: keep it true when the structure changes |

## Wikilinks — how the graph gets built

Link pages with **bare-basename wikilinks**: `[[Page-Name]]` — no folder path, no
`.md`, case-insensitive. The nightly extract turns them into graph edges
(`gbq backlinks <slug>` to read them back). Path-qualified links
(`[[Projects/Page-Name]]`) break resolution on some write paths — avoid them.

When you write or update a page, end it with a short `## See also` section
(2-5 wikilinks to genuinely related pages, one short reason each). A page
nobody links to is invisible to graph traversal. Few good links > many weak.

Give it `aliases:` in its properties: four or five other ways to ask for it, in the
words this person would use. The search weighs them like the title.

---

## Routing — where to write
- Correction → `Profile/lessons.md`, under `## Rules` if it holds for good
- Meaningful decision worth answering "why X?" in 6 months → `Decisions/YYYY-MM-DD-<slug>.md`
- New teammate (human) → `Team/<name>.md` · new agent → `Agents/<name>.md`
- New procedure / skill → `Skills/<slug>.md` (gstack-compatible SKILL.md format). To make Claude Code run it on its own, also install it as `~/.claude/skills/<slug>/SKILL.md` (only place Claude Code loads skills from)
- Business/project info → `Profile/business.md` or `Projects/<name>.md`
- Tools/env → `Profile/stack.md`

---

## Forced Verification (Brain-adapted)
Before saying "done" on a Brain edit:
- [ ] Valid markdown
- [ ] No committed secret (.env, key, token)
- [ ] If editing lessons.md/memory.md → grep that the line is actually there

## Where depth lives
Don't summarize here. Point to the file/folder/command where the depth actually lives (a path, a `gbq` search, a file pattern) — never a conclusion that ages.
