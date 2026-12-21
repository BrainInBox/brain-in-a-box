# Plan : le tronc de Brain in a Box, c'est le Brain

Statut : proposition, 2026-12-21. Base : master 0760865. But : que `master` installe et
prouve **le Brain** (vault + Obsidian, hooks des agents présents, recherche sémantique),
et rien d'autre. L'app (Tauri), le site et l'onboarding restent sur les branches `feat/app-*`.

Premier pas fait sur cette branche : `--agents auto` (`_agents.py detecter` : dossier ou
commande trouvée, porte Codex respectée) et `engine/bin/brain-verify` (requête réelle sur le
vault, la page attendue doit revenir ; posé dans `~/.local/bin` et lancé en fin d'install).

## 0. En bref

- Le tronc garde : `vault-skeleton/`, `engine/` (hooks, recherche, nightly, skills de base),
  `install.sh` / `install.ps1` réduits au Brain.
- Le tronc sort : `app/`, `site/`, `onboarding/`, tout ce qui ne sert qu'à l'app.
- L'installateur **détecte** les agents présents au lieu de demander « Claude ou Codex ? » :
  Claude Code, Codex, Hermes, OpenCode, Gemini, Orca. Chaque agent trouvé reçoit ses hooks,
  son bloc d'instructions et son accès à la recherche.
- L'install finit par une **preuve** : une requête sémantique réelle sur le vault qui doit
  répondre. Sans réponse, l'install échoue bruyamment.
- CI du tronc : un seul parcours (installer sur macOS et Linux, détecter, poser les hooks,
  interroger). Les tests de l'app ne tournent plus que sur les branches `feat/app-*`.

## 1. Ce qui marche chez Chad (référence mesurée le 2026-12-21)

C'est le système à copier, pas à réinventer.

| Pièce | Chez Chad | Rôle |
|---|---|---|
| Vault | `~/Brain` (git `undistracted2cha/chad-brain`, nightly 04:00) | la mémoire, lue aussi dans Obsidian |
| Second vault | `~/rain-docs` (git `undistracted2cha/rain-docs`) | 2e source gbrain |
| gbrain | `~/DEV/gbrain`, PGLite, `~/.gbrain/config.json` (clé Voyage) | index + embeddings + recherche |
| gbq | `~/.local/bin/gbq` | wrapper qui tue les lectures PGLite bloquées après sortie |
| Hooks Claude Code | `~/.claude/hooks/brain/` : `brain-context.py` (SessionStart), `correction-detector.py` (UserPromptSubmit), `session-indexer.py` + `session-recap.py` (Stop) | injection du contexte, captures |
| Bloc brain-first | `~/.claude/CLAUDE.md` (marqueurs `gbrain:brain-first`) | dire à Claude Code d'interroger le brain d'abord |
| Hooks Codex | `~/.codex/hooks.json` + approbation dans `~/.codex/config.toml` | mêmes hooks, `--agent codex` |
| Hooks Hermes | `~/.hermes/plugins/brain` (pre_llm_call / post_llm_call) | injecte le brain à chaque tour |
| Autres harnais | `~/.gemini/config/hooks.json`, `~/.config/opencode/`, `~/.orca/agent-hooks/*` | selon l'agent |
| Nightly | launchd `com.chad.gbrain-nightly`, `com.chad.brain.gbrain-lint`, `com.chad.brain.daily-reflection-{midday,evening}` | sync, lint, réflexions |
| Obsidian | `~/Brain/.obsidian` (plugins mermaid, diagram-zoom) | lecture humaine |

Le nightly commit `~/Brain` chaque nuit ; les poussées passent par `gbrain sources push`
(le garde-fou shell refuse `git push` sur `main`).

## 2. Ce que l'installateur doit faire (tronc)

1. **Détecter** chaque agent : binaire dans le PATH ou son dossier (`~/.claude`, `~/.codex`,
   `~/.hermes`, `~/.config/opencode`, `~/.gemini/config`, `~/.orca/agent-hooks`).
   Une table unique, pas de question « Claude ou Codex ? » : ce qui est là est câblé, ce qui
   n'est pas là est ignoré.
2. **Câbler** par agent :
   - Claude Code : hooks `brain/*` dans `~/.claude/settings.json` + bloc brain-first dans
     `~/.claude/CLAUDE.md` (déjà le cas pour claude et codex dans le dépôt).
   - Codex : `~/.codex/hooks.json` + approbation `config.toml`.
   - Hermes : plugin `brain` (`~/.hermes/plugins/brain/plugin.yaml` + `__init__.py`).
   - OpenCode / Gemini / Orca : hooks ou MCP selon ce que l'agent accepte (à documenter
     agent par agent, comme `docs/proposals/codex.md` l'a fait pour Codex).
3. **Vérifier la recherche** : après installation, une requête sémantique réelle
   (`gbq query "<phrase du vault>"`) doit citer le bon fichier. Sinon : message clair, code
   de sortie non nul. C'est l'acceptance du produit.
4. **Nightly** : sync + lint + réflexion, via launchd (macOS) ou systemd/cron (Linux).

## 3. Ce qui sort du tronc

- `app/` (Tauri), `site/`, `onboarding/` : restent sur `feat/app-release`,
  `feat/app-windows`, etc. `master` ne les construit plus, la CI ne les teste plus.
- `install.sh` / `install.ps1` : on retire les sections app (lancement, diagnostic app,
  capture d'écran, Tauri, téléchargement d'installateur) ; on garde les sections Brain.

## 4. CI du tronc

- Job unique `brain` : machine propre, `install.sh --agents auto`, vérifier que les agents
  détectés ont leur câblage, lancer la requête de preuve. macOS + Linux.
- Les workflows `terrain` (parcours de l'app, capture d'écran, `install.ps1` des
  installateurs épinglés) ne tournent que sur les branches `feat/app-*`.
- Effet de bord attendu : le rouge quotidien du `terrain` (écran de permission Hermes non
  reconnu, versions épinglées) disparaît du tronc sans être corrigé.

## 5. Décisions ouvertes

- Nom de la branche d'intégration : `feat/brain-only` (proposé).
- Garder `site/` sur le tronc pour la page d'installation, ou tout sortir ?
- Hermes hors de ton poste : le plugin `brain` est local (`~/.hermes/plugins/brain`) ;
  l'installer doit-il le copier depuis `engine/` ou seulement le déclarer ?

## 6. Câbler les autres harnais (à faire, un contrat par harnais)

Le dépôt ne connaît que `claude` et `codex`. Chaque harnais à ajouter demande son contrat
écrit et testé, comme `docs/proposals/codex.md` l'a fait pour Codex :

| Harnais | Signal de présence | Câblage observé chez Chad (21/12) | Format |
|---|---|---|---|
| Hermes | `~/.hermes/` | plugin `~/.hermes/plugins/brain` : `plugin.yaml` (hooks `pre_llm_call`, `post_llm_call`) + `__init__.py` (456 lignes : injecte identité/rappel/leçons, capture les corrections dans `lessons.md`, liste la session dans le Journal) | plugin Python, à généraliser (chemins du vault et de gbrain) avant d'être livré |
| Gemini | `~/.gemini/config/` | `~/.gemini/config/hooks.json` | hooks.json même famille que Codex |
| OpenCode | `~/.config/opencode/` | dossier de config de l'agent | à documenter |
| Orca | `~/.orca/agent-hooks/` | 12 scripts de hooks (claude-hook.sh, etc.) | à documenter |

Règle : un harnais n'entre dans `_agents.py` qu'avec son contrat, ses tests, et sa porte
s'il en a une (comme `CODEX_OUVERT`).
