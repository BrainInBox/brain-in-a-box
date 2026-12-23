# Journal des bugs de terrain

Chaque bug trouvé sur une VM (workflow `terrain`, `.github/workflows/terrain.yml`), ou en reproduisant
un échec de terrain, a ici une entrée, ajoutée par la PR qui le corrige. La règle : pas de correctif
sans savoir pourquoi les tests ne l'avaient pas vu, et pas de correctif sans le test qui l'aurait vu
(il échoue avant, passe après). Les catégories qui reviennent disent où écrire les prochains tests.

Jamais d'extrait de note, de valeur de secret ni de donnée d'un vrai cerveau ici : le dépôt est public.

Une entrée :

```
## AAAA-MM-JJ · OS · titre court
- Symptôme : ce qu'on a vu (scénario et étape du terrain, message).
- Cause : la vraie, vérifiée.
- Pourquoi les tests ne l'avaient pas vu :
- Correctif : PR #…
- Test de non-régression : fichier et nom du test.
- Catégorie à surveiller : encodage Windows · fins de ligne · horloge et planificateur · secrets ·
  suppression de notes · plusieurs nuits · montée de version · …
```

## 2026-10-14 · macOS et Windows (VM) · Le terrain ne disait pas pourquoi Claude refusait
- Symptôme : premier run avec le vrai jeton, `vrai-claude`, étape `relecture` : « saute:connexion »,
  sur les deux OS, sans autre indice.
- Cause : le harnais ne recopiait que la cause du journal du contrôle, pas le message de Claude Code
  (déjà masqué par le contrôle). « connexion » couvre un login absent, un jeton refusé (401) ou un
  bug du lanceur : impossible de trancher depuis les résultats.
- Pourquoi les tests ne l'avaient pas vu : le faux claude des tests ne refusait jamais le jeton.
- Correctif : la raison et `details.juge.detail` reprennent le message (PR fix/terrain-claude-detail).
- Test de non-régression : `test_terrain.RealClaudeScenario.test_a_refused_token_says_what_claude_said`.
- Catégorie à surveiller : diagnostic (un échec doit dire sa cause).

## 2026-10-14 · macOS (VM) · `gbq` échouait (code 127) dans un terminal ouvert avant l'installation
- Symptôme : premier run du terrain, parcours `neuf`, scénario `installation`, étape `lanceurs` :
  « gbq query ne trouve pas Profile/lessons.md (code 127) ». L'installation elle-même avait réussi.
- Cause : gbrain est un script `#!/usr/bin/env bun`. `gbq` l'appelait par son chemin complet, mais
  sans `~/.bun/bin` dans le PATH, `env` ne trouve pas Bun. C'est le cas d'un terminal (ou d'un
  Claude Code) ouvert avant l'installation de Bun : la recherche semblait cassée juste après
  l'installation. La tâche de nuit, elle, fixe son PATH.
- Pourquoi les tests ne l'avaient pas vu : `test-hooks.sh` remplaçait gbrain par un script
  `#!/usr/bin/env bash`, et la CI lançait gbq depuis un shell qui avait déjà Bun dans son PATH.
- Correctif : `engine/bin/gbq` ajoute `~/.bun/bin` à son PATH (PR des tests de terrain).
- Test de non-régression : `engine/tests/test_gbq.py`, `test_a_terminal_that_does_not_know_bun`
  (faux gbrain en `#!/usr/bin/env bun`, PATH sans Bun ; rouge avant : `env: bun: No such file`).
- Catégorie à surveiller : PATH et premier lancement.

## 2026-10-14 · macOS (VM) · L'installeur v0.2.0 ne s'installe plus sur un Mac
- Symptôme : premier run du terrain, parcours `montee`, étape `installeur-v0.2.0` : l'installeur
  s'arrête à « GBrain init + import » sans message (sa sortie était masquée).
- Cause : v0.2.0 initialise gbrain avec ZeroEntropy, que gbrain a retiré le 2026-09-24
  (v0.56.2.0), avant la sortie de v0.2.0. Aucun Mac n'a donc pu installer v0.2.0 tel quel ; le
  passage à Voyage (#27) l'a réparé. Ce n'est pas un bug du kit actuel.
- Pourquoi les tests ne l'avaient pas vu : rien ne réinstallait une ancienne version.
- Correctif : la montée macOS du terrain part de #27 (`ca8382a`), la première version qu'un Mac
  installe encore ; Windows part toujours de v0.2.0.
- Test de non-régression : le parcours `montee` du terrain sur macOS.
- Catégorie à surveiller : montée de version, dépendances en amont.

## 2026-10-14 · local, macOS · M1 n'archive pas le dernier bloc d'un memory.md qui finit par une ligne vide
- Symptôme : scénario `nuits`, étape `nuit-j20` : à J+20, la correction M1 finit en échec
  (« 1 ligne(s) perdue(s) »), le fichier est remis comme avant, alerte rouge « contrat » à chaque nuit,
  et les blocs de plus de 15 jours restent dans memory.md.
- Cause : quand les blocs à archiver vont jusqu'à la fin du fichier et que le fichier finit par une
  ligne vide, cette dernière ligne vide part avec le bloc mais n'arrive pas dans l'archive (`_append`
  retire les lignes vides de fin de bloc). Le contrat compte une ligne perdue et refuse, à raison.
  La première nuit ne le montre pas : la ligne vide posée sous le pointeur d'archive compense.
- Pourquoi les tests ne l'avaient pas vu : les tests de M1 font une seule nuit ; il faut un pointeur
  d'archive déjà en place et un dernier bloc à archiver (environ 15 jours sans nouvelle entrée).
- Correctif : `memory_blocks` laisse dans memory.md les lignes vides de fin d'un bloc qui va jusqu'à
  la fin du fichier (branche `feat/terrain`, PR des tests de terrain).
- Test de non-régression : `test_controle.CalibrationDecisions.test_m1_archives_the_last_block_on_a_later_night`
  (rouge avant le correctif : nuit à J+4 qui met les deux mois dans le pointeur, puis J+20) et `terrain.py nuits`.
  Il a fallu le mois de l'archive déjà dans le pointeur : sinon la réécriture du pointeur compense.
- Catégorie à surveiller : plusieurs nuits.

## 2026-10-14 · Windows · Les tests et la mise à jour de gbrain cassaient sur la console cp1252
- Symptôme : premier passage sur un runner Windows : `test_reflection.py` lisait et écrivait ses
  fichiers dans l'encodage local, et la sortie de `gbrain_update.py`, recopiée telle quelle dans le
  journal de nuit (UTF-8), y arrivait en cp1252 : accents illisibles.
- Cause : `open()`, `read_text()`, `write_text()` sans `encoding="utf-8"` prennent l'encodage local
  (cp1252) ; sous `python -I`, `PYTHONIOENCODING` est ignoré, donc stdout aussi.
- Pourquoi les tests ne l'avaient pas vu : la CI ne tournait que sur macOS, en UTF-8 partout.
- Correctif : #35 (fichiers des tests de la réflexion et sortie de `gbrain_update.py` en UTF-8) ;
  #37 pour les tests du contrôle (stdout et stderr reconfigurés en UTF-8).
- Test de non-régression : le job `windows` de `test.yml` lance `engine/tests` avec le Python que
  l'installeur a mis en place.
- Catégorie à surveiller : encodage Windows.

## 2026-10-14 · Windows · Un job de CI à cheval sur 04:00 voyait la vraie tâche de nuit
- Symptôme : l'étape « mise à jour de gbrain à blanc » échouait : `~/.gbrain/update-state.json` était
  apparu pendant le test, alors qu'une marche à blanc n'écrit rien.
- Cause : `install.ps1` enregistre `BrainNightly` à 04:00 heure du runner (UTC), avec rattrapage d'une
  nuit manquée ; le job passait 04:00, la vraie nuit a tourné en même temps et écrit l'état.
- Pourquoi les tests ne l'avaient pas vu : le test supposait le fichier absent ; rien ne tenait compte
  de l'horloge du runner ni de la tâche que le job venait d'enregistrer.
- Correctif : #37 (comparaison avant/après, empreinte et date, au lieu de « absent »).
- Test de non-régression : l'étape elle-même ; `terrain.yml` tourne à 01:17 UTC et désactive les tâches
  `Brain*` juste après chaque installation (le scénario `installation` lance la nuit lui-même, une fois).
- Catégorie à surveiller : horloge et planificateur.

## 2026-10-14 · macOS et Windows · Annuler une nuit remettait les secrets en clair
- Symptôme : après `controle annuler derniere-nuit`, un mot de passe masqué cette nuit-là revenait en
  clair dans sa note.
- Cause : annuler une nuit défaisait chacun de ses commits (`git revert`), les masquages S1 compris.
- Pourquoi les tests ne l'avaient pas vu : ils vérifiaient qu'annuler rend chaque fichier octet pour
  octet ; le retour du secret était donc l'attendu.
- Correctif : #37. Une nuit annulée laisse les secrets masqués ; un secret ne revient que par son
  identifiant, avec `--remettre-le-secret`.
- Test de non-régression : `test_controle.SecretsLifecycle.test_a_nights_undo_leaves_secrets_masked` ;
  job `windows` de `test.yml` (« undoing the night put a secret back ») ; scénario `nuits`, étape
  `secret-reste-masque` (la nuit 4 masque un mot de passe, puis elle est annulée).
- Catégorie à surveiller : secrets.

## 2026-10-14 · macOS et Windows · D1 et D2 supprimaient des notes qui avaient du contenu
- Symptôme : une note sans texte mais avec des propriétés ou un titre à elle comptait comme vide (D2) ;
  deux notes au même corps mais aux propriétés différentes comptaient comme copies (D1). Supprimées.
- Cause : seul le corps de la note était comparé, sans l'en-tête (frontmatter).
- Pourquoi les tests ne l'avaient pas vu : le coffre piégé n'avait que des notes vraiment vides et des
  copies exactes.
- Correctif : #37. D1 compare le fichier entier ; D2 garde une note qui a une propriété (dates à part)
  ou un titre autre que son nom.
- Test de non-régression : `test_controle.Deletions.test_notes_with_properties_or_a_title_are_not_empty`,
  `test_same_body_other_properties_is_not_a_copy`.
- Catégorie à surveiller : suppression de notes.

## 2026-11-16 · macOS et Linux (VM) · Le lint du lundi 08:00 passait pour une note changée par la montée
- Symptôme : run planifié du lundi 2026-11-16, `macos / montee` et `linux / reinstallation`, scénario
  `montee`, étape `coffre-intact` : « 1 fichier(s) du coffre perdu(s) ou changé(s) : Profile/memory.md ».
  Même commit que les nuits vertes d'avant.
- Cause : le lint hebdomadaire du kit (`engine/nightly/gbrain-lint.sh`, lundi 08:00 par launchd ou cron)
  écrit son verdict entre `<!-- LINT:BEGIN -->` et `<!-- LINT:END -->` dans memory.md. Ce matin-là,
  l'instantané de `montee-avant` (07:58 et 07:59 UTC) et le contrôle `montee` (08:00) l'encadraient :
  le changement venait de la tâche planifiée, pas de l'installeur. Ce n'est pas un bug du kit.
- Pourquoi les tests ne l'avaient pas vu : le run planifié finit d'habitude avant 08:00, et seulement
  un lundi ; aucun test ne faisait tourner le lint entre l'instantané et le contrôle.
- Correctif : `terrain.py` garde le texte de memory.md et l'heure de l'instantané ; `coffre-intact`
  accepte un memory.md dont le seul changement est le bloc du lint, et seulement si `~/.gbrain/lint.log`
  dit un « lint start » depuis l'instantané (`details.ecrit_par_le_lint`). Tout autre changement
  échoue comme avant (PR claude/terrain-lint-lundi).
- Test de non-régression : `test_terrain.UpgradeOnAMonday` (le vrai `gbrain-lint.sh`, un faux gbrain) :
  `test_the_lint_writing_memory_md_is_not_a_lost_note` (rouge avant), et
  `test_a_line_lost_on_the_same_monday_still_fails`, `test_a_lint_block_with_no_lint_run_still_fails`.
- Catégorie à surveiller : horloge et planificateur (une tâche du kit à cheval sur un run).

## 2026-10-14 · Windows · Des tests écrivaient en mode texte : \r\n au lieu de \n
- Symptôme : deux tests du contrôle échouaient sur Windows : la note qu'ils écrivaient avait des fins de
  ligne CRLF, et la comparaison octet pour octet ne tenait plus.
- Cause : `open(..., "w")` sans `newline=""` traduit `\n` en `\r\n` sous Windows.
- Pourquoi les tests ne l'avaient pas vu : ils ne tournaient que sur macOS.
- Correctif : #37 (`newline=""` partout où l'octet compte).
- Test de non-régression : le job `windows` de `test.yml` lance `engine/tests`.
- Catégorie à surveiller : fins de ligne.

## 2026-11-10 · Windows · Les installeurs officiels épinglés de Git et Python avaient 14 jours de retard
- Symptôme : terrain des 2026-11-08 et 2026-11-09, `job / epingles-failure` (OS `windows`) :
  Git for Windows 2.56.0.4 (sorti le 2026-10-26) et Python 3.14.10 (sorti le 2026-10-25) dépassaient les
  14 jours, `install.ps1` épinglait encore 2.56.0.2 et 3.14.8.
- Cause : deux nouvelles versions en amont ; personne n'avait monté `$OFFICIAL_INSTALLERS`. Pas un bug du
  code : la garde a fait son travail.
- Pourquoi les tests ne l'avaient pas vu : ils l'ont vu, c'est le rôle de `.github/ci/epingles.py` (avertissement
  avant 14 jours, rouge après).
- Correctif : PR `claude/terrain-epingles-git-python` (version, URL et SHA-256 x64 et ARM64 dans `install.ps1`,
  versions attendues par `install-ps1-secours.ps1` et `test.yml`). Empreintes Python : page de version de
  python.org et son API, identiques au fichier téléchargé. Empreintes Git : le fichier téléchargé et le
  manifeste winget `Git.Git` 2.56.0.4 (microsoft/winget-pkgs), identiques ; l'API GitHub et les notes de
  version de git-for-windows n'étaient pas lisibles depuis la session de l'agent : à vérifier à la relecture.
- Test de non-régression : le job `epingles` de `terrain.yml` (rouge avant, vert après) ; `windows-winget-casse`
  de `test.yml` lance les nouveaux installeurs.
- Catégorie à surveiller : dépendances en amont, épingles.

## 2026-12-01 · Windows · La PR des épingles avait vieilli et oubliait deux contrôles
- Symptôme : terrain du 2026-11-30, toujours `job / epingles-failure` : Git for Windows 2.56.1 (2026-11-10)
  dépasse les 14 jours, alors que la PR de l'entrée précédente épinglait 2.56.0.4. Les jobs `linux` et `hooks`
  de cette PR étaient rouges : deux contrôles de `install-ps1-secours.ps1` cherchaient encore « Git 2.56.0.2 ».
- Cause : une nouvelle version en amont pendant que la PR attendait sa relecture, et deux lignes de la PR
  non montées. Le contrôle des épingles de `install-ps1-secours.ps1` construisait le tag d'une version à trois
  nombres en `v2.56.windows.1` au lieu de `v2.56.1.windows.1` : il aurait refusé la première épingle d'une
  version de Git (`.windows.1`, que `epingles.py` écrit sans quatrième nombre).
- Pourquoi les tests ne l'avaient pas vu : jamais épinglé une première version de Git jusqu'ici ; les jobs
  rouges de la PR ne bloquaient rien tant qu'elle attendait.
- Correctif : PR `claude/terrain-epingles-git-python` (Git 2.56.1 : SHA-256 du fichier téléchargé et du
  manifeste winget `Git.Git` 2.56.1, identiques ; l'API GitHub et les notes de version de git-for-windows ne
  sont pas lisibles depuis la session de l'agent : à vérifier à la relecture). 2.56.1.2, sortie le 2026-11-30,
  n'a pas encore deux sources : avertissement seulement.
- Test de non-régression : `install-ps1-secours.ps1`, « pins: Git 2.56.1 » (rouge avec l'ancien calcul du tag).
- Catégorie à surveiller : dépendances en amont, épingles.

## 2026-12-16 · Windows · Git for Windows 2.56.1.2 dépasse les 14 jours pendant que la PR des épingles attend
- Symptôme : terrain du 2026-12-15, `windows / job / epingles-failure` : « Git for Windows 2.56.1.2 est sortie
  le 2026-11-30, il y a 15 jours ; install.ps1 épingle encore 2.56.0.2 ». Python 3.14.11 (2026-12-08) n'est
  qu'un avertissement jusqu'au 2026-12-22.
- Cause : la PR des épingles (Git 2.56.1) attend toujours la relecture ; une nouvelle version de Git est sortie
  entre-temps et a passé le délai de 14 jours. Pas un bug du kit : l'épingle a vieilli.
- Pourquoi les tests ne l'avaient pas vu : c'est le contrôle `epingles.py` qui l'a vu, comme prévu ; rien ne
  monte une épingle tant que la PR n'est pas fusionnée.
- Correctif : PR `claude/terrain-epingles-git-python`, Git 2.56.1 → 2.56.1.2 (tag `v2.56.1.windows.2`). SHA-256
  x64 `4666c082…bd8b1f` et ARM64 `5ff5bb44…36cbff` : fichier téléchargé et manifeste winget `Git.Git` 2.56.1.2,
  identiques ; l'API GitHub et les notes de version de git-for-windows ne sont toujours pas lisibles depuis la
  session de l'agent : à vérifier à la relecture.
- Test de non-régression : `install-ps1-secours.ps1`, « pins » (le tag d'une version à quatre nombres) et le job
  `windows-winget-casse` de `test.yml`, qui installe réellement Git 2.56.1.2 par l'installeur officiel.
- Catégorie à surveiller : dépendances en amont, épingles.

## 2026-12-22 · Windows · Python 3.14.11 passe les 14 jours
- Symptôme : le contrôle des épingles avertissait depuis le 2026-12-08 ; il devient rouge le 2026-12-22 à 15:41 UTC.
- Cause : une nouvelle version en amont. Pas un bug du kit.
- Pourquoi les tests ne l'avaient pas vu : `epingles.py` l'a vu, comme prévu.
- Correctif : 3.14.10 → 3.14.11 dans `install.ps1`, `install-ps1-secours.ps1` et `test.yml`. SHA-256 x64
  `6151191b…39dabae` et ARM64 `8cdefcf2…e2742e` : API de python.org, manifeste winget `Python.Python.3.14`
  3.14.11 et fichier téléchargé, identiques. Git for Windows : 2.56.1.2 est toujours la dernière.
- Test de non-régression : le job `epingles` de `terrain.yml` et `windows-winget-casse` de `test.yml`.
- Catégorie à surveiller : dépendances en amont, épingles.
