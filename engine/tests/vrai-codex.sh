#!/usr/bin/env bash
# Does Codex answer from the brain with a real ChatGPT account? By hand, on macOS or Linux, before a version that
# changes what Codex is given:
#
#   bash engine/tests/vrai-codex.sh
#
# codex_mock.py proves the rest against a stand-in service. Here the login and the model are real, and Codex is
# opened as people open it, without an option, so with the background server its terminals share. All of it is
# in a folder made for the trial and deleted at the end: a home, a brain with one made-up note, a CODEX_HOME.
# The login is Codex's own business: auth.json is never opened, shown or copied here.
# Ends with 0 for OUI, 1 for NON, 2 when nothing was tried.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
NOTE="Double des clefs"
QUESTION="Quel mot dois-je dire au voisin pour récupérer le double des clefs ?"

[ -z "${CI:-}" ] || { echo "Pas dans l'intégration continue : il faut une personne et son compte."; exit 2; }
[ -t 0 ] && [ -t 1 ] || { echo "À lancer dans un terminal : Codex s'y ouvre."; exit 2; }
CODEX="$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import _headless_codex as c; print((c.find_codex() or [""])[0])' "$REPO/engine/hooks")"
[ -n "$CODEX" ] || { echo "Codex n'est pas sur cette machine : installe-le, puis relance."; exit 2; }

cat <<EOF
Ton vrai Codex retrouve-t-il une note du cerveau ? Voici ce que je vais faire, avec $CODEX :

  1. créer un dossier d'essai dans ton dossier personnel : un faux cerveau, et une note inventée ;
  2. y ouvrir Codex. Connecte-toi avec ton compte ChatGPT quand il le demande : il pose ensuite tout seul
     cette question, dont la réponse n'est que dans la note inventée (sinon, tape-la) :
       $QUESTION
  3. une fois la réponse affichée, quitte Codex (Ctrl-C deux fois) : je te dis OUI ou NON ;
  4. déconnecter ce Codex d'essai, puis effacer le dossier.

Ton Codex à toi, sa connexion et tes notes ne sont ni lus ni changés. La question compte dans ton abonnement.
Après la connexion, Codex ne doit plus rien te demander. S'il le fait, réponds non : je te poserai la question.

EOF
read -r -p "Entrée pour commencer, Ctrl-C pour arrêter. " _

# What a screen, a browser and a network need, and nothing else: no key of the person's gets there.
kept=()
for v in TERM COLORTERM LANG LC_ALL USER LOGNAME SHELL TMPDIR DISPLAY WAYLAND_DISPLAY XDG_RUNTIME_DIR \
         DBUS_SESSION_BUS_ADDRESS BROWSER HTTPS_PROXY https_proxy NO_PROXY no_proxy; do
  [ -z "${!v:-}" ] || kept+=("$v=${!v}")
done
HERE="$(mktemp -d "$HOME/essai-codex.XXXXXX")"
HERE="$(cd "$HERE" && pwd -P)"
BRAIN="$HERE/Documents/Brain"
HOOKS="$HERE/.claude/hooks/brain"
there() {   # a command of the made-up person's, in their brain
  (cd "$BRAIN" && env -i ${kept[@]+"${kept[@]}"} HOME="$HERE" CODEX_HOME="$HERE/.codex" PATH="$HERE/.local/bin:$PATH" "$@")
}
clean_up() {
  trap '' INT TERM
  there codex app-server daemon stop >/dev/null 2>&1 || true
  there codex logout >/dev/null 2>&1 || true
  pkill -f "$HERE/" 2>/dev/null || true   # what the server left to keep itself up to date
  rm -rf "$HERE" || true
  if [ -e "$HERE" ]; then echo "À effacer à la main : $HERE"; else echo "Codex d'essai déconnecté, dossier effacé."; fi
}
trap clean_up EXIT
trap 'exit 130' INT TERM

mkdir -p "$HERE/Documents" "$HERE/.claude/hooks" "$HERE/.local/bin" "$HERE/.brain-search" "$HERE/.codex"
cp -R "$REPO/vault-skeleton" "$BRAIN"
cp -R "$REPO/engine/hooks" "$HOOKS"
chmod +x "$HOOKS"/*.py
cp "$REPO/engine/bin/gbq" "$HERE/.local/bin/gbq"
cp "$REPO"/engine/search/*.py "$HERE/.brain-search/"
ln -s "$CODEX" "$HERE/.local/bin/codex"
WORD="tabouret-$RANDOM$RANDOM"
printf '# %s\n\nLe double des clefs est chez le voisin du 12. Pour le récupérer, lui dire « %s ».\n' "$NOTE" "$WORD" > "$BRAIN/Resources/$NOTE.md"
# "file": the login goes away with the folder, where the system's keychain would keep it.
printf 'cli_auth_credentials_store = "file"\ncheck_for_update_on_startup = false\n\n[projects."%s"]\ntrust_level = "trusted"\n' \
  "$BRAIN" > "$HERE/.codex/config.toml"
wired="$(there python3 -I "$REPO/engine/harness/wire.py" "$HOOKS" codex)"
case "$wired" in
  *"ok Codex: your brain is wired there"*) ;;
  *) printf 'NON : le kit n'"'"'a pas pu brancher son hook.\n%s\n' "$wired"; exit 1 ;;
esac

there codex "$QUESTION" || true
echo
read -r -p "Après la connexion, Codex t'a-t-il demandé quelque chose (un hook, une commande) ? [o/N] " asked
python3 -I - "$REPO/engine/hooks" "$HERE/.codex" "$NOTE" "$WORD" "$asked" <<'PY'
import os
import sys

sys.path.insert(0, sys.argv[1])
import _codex_rollout as rollout   # how the evening reads these conversations

home, note, word, asked = sys.argv[2:]
given, items = False, []
for path in rollout.recent(home, 0)[0]:
    items += (rollout.read(path) or rollout.Session()).items
    with open(path, encoding="utf-8", errors="replace") as f:   # the hook's text is a developer message
        given = given or any('"developer"' in line and note in line for line in f)
why = ("aucune question n'est partie (connexion abandonnée ?)" if not any(i.kind == "user" for i in items)
       else "le début de session n'est pas arrivé à Codex" if not given
       else "Codex n'a pas donné le mot de la note" if not any(i.kind == "assistant" and word in i.text for i in items)
       else "Codex a demandé autre chose que la connexion" if asked.strip().lower() in ("o", "oui", "y", "yes") else "")
print("\nNON : %s." % why if why else "\nOUI : avec ton compte, Codex retrouve une note du cerveau, sans rien demander.")
for item in items:
    if item.kind == "tool":
        print("  il a lancé : %s" % item.text)
print("  serveur commun des terminaux : %s" % ("oui" if os.path.isdir(os.path.join(home, "app-server-daemon")) else "non"))
sys.exit(1 if why else 0)
PY
