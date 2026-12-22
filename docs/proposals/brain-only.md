# Le tronc de Brain in a Box, c'est le Brain

Décision du 2026-12-21. `master` installe et prouve **le Brain** : le coffre lisible dans Obsidian, les
hooks des agents présents, la recherche, la nuit qui l'entretient. L'application (Tauri) et le site
vivent sur la branche `app`.

## 1. Ce que fait l'installateur

1. Il pose le coffre, Obsidian, GBrain, les travaux de nuit et les hooks de Claude Code, comme avant.
2. Il cherche les autres agents (leur dossier ou leur commande) et câble ceux qu'il trouve.
   `--harness` (`BIAB_HARNESS`, `-Harness` sous Windows) : `auto` par défaut, `none`, ou une liste.
3. Il pose une vraie question à la mémoire (`engine/bin/brain-verify`) et la page attendue doit revenir.
   Sinon ses dernières lignes le disent, avec la cause et la commande à relancer. L'installation reste en
   place : un coffre sans recherche sert encore, et une installation relancée répare.

## 2. Un contrat par agent

Tous passent par `engine/hooks/agent-bridge.py --agent <nom>`, qui lance les hooks du kit et rend leur
réponse dans la forme que l'agent attend. `engine/harness/wire.py` pose le câblage, garde ce qui est là,
copie un fichier avant de le changer, et ne remet pas ce que la personne a retiré.

| Agent | Trouvé par | Câblage | Vérifié avec le vrai programme |
|---|---|---|---|
| Claude Code | défaut | `~/.claude/settings.json`, bloc de `~/.claude/CLAUDE.md` | oui, en CI et chaque nuit |
| Codex | choisi (`--agents`) | `~/.codex/hooks.json` et son approbation | oui, en CI ; fermé (`CODEX_OUVERT`) jusqu'au go du mainteneur |
| Hermes | `~/.hermes` ou `hermes` | module `~/.hermes/plugins/brain-in-a-box`, activé par `hermes plugins enable` | oui, à la main |
| OpenCode | `~/.config/opencode` ou `opencode` | module `~/.config/opencode/plugins/brain-in-a-box.js` | oui, à la main |
| Gemini CLI | `~/.gemini/settings.json` ou `gemini` | `SessionStart` et `BeforeAgent` de `~/.gemini/settings.json` | oui, à la main |
| Antigravity | `~/.gemini/config`, `~/.gemini/antigravity*` ou `agy` | `PreInvocation` de `~/.gemini/config/hooks.json` | non : d'après sa documentation et des tests |
| Orca | `~/.orca` ou `orca` | rien : il lance les agents ci-dessus | sans objet |

Limite connue : une session Gemini CLI reprise par `--resume` ne reçoit pas de nouveau le début de session.

## 3. Ce qui sort du tronc

`app/`, `site/`, `release.yml`, les tests et les travaux de CI qui ne servent qu'à l'application. Les
versions déjà distribuées téléchargent `install.sh` et `install.ps1` depuis `master` : ces deux noms et
leurs options d'avant ne changent pas.

## 4. Ce qui prouve le tronc

- `test.yml` : hooks et tests sur macOS, installation complète sur Linux (avec deux autres agents à câbler)
  et sur Windows, Windows sans Git dont `winget` est en panne, le vrai Codex contre un faux serveur.
- `terrain.yml`, chaque nuit : installation neuve et mise à jour sur macOS, Windows et Linux, sept nuits
  d'entretien, `brain-verify`, le vrai Claude Code. Le parcours de l'application est parti avec elle.
- La recherche par le sens demande une clé Voyage : la CI la teste contre un faux serveur, et sur une
  vraie machine `brain-verify` dit combien de passages sont prêts.
