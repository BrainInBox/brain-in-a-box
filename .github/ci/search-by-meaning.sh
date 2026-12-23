#!/usr/bin/env bash
# Search by meaning on a brain installed for real, against a stand-in for Voyage (fake_voyage.py): a key
# works; Voyage takes it back: the words answer, and the proof says why; the installer asks for another one,
# which works. CI only (macOS, Linux; Windows: test.yml): it installs the kit on the machine it runs on.
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "GitHub's machines only" >&2; exit 1; }
set -euo pipefail
cd "$(dirname "$0")/../.."
T=$(mktemp -d)
CONFIG="$HOME/.gbrain/config.json"
LIGHTHOUSE="$HOME/Documents/Brain/Journal/lighthouse.md"

printf '#!/bin/sh\n' > test-hooks.sh   # this job has run it: each install below would run it again
install() { VOYAGE_API_KEY="${1:-}" ./install.sh </dev/null 2>&1 | tee "$T/install.txt"; }
ask() { "$HOME/.local/bin/gbq" query "storm keeper lamp" | tee "$T/answer.txt"; }
want() { grep -qE "$2" "$T/$1" || { echo "::error::$1 lacks: $2"; exit 1; }; }

[ -f "$CONFIG" ] || install
printf '# The lighthouse\n\nThe keeper logs every storm and repairs the lamp lens before winter.\n' > "$LIGHTHOUSE"
echo well > "$T/mood"
python3 -I .github/ci/fake_voyage.py 8899 "$T/mood" > "$T/voyage.log" 2>&1 &
trap 'kill $!' EXIT
curl -s -o /dev/null --connect-timeout 1 --retry 30 --retry-delay 1 --retry-connrefused http://127.0.0.1:8899/ \
  || { echo "::error::the stand-in for Voyage does not answer"; exit 1; }
# What a proxy looks like: gbrain, and the installer's key check, go to the stand-in.
python3 -c 'import json, sys
d = json.load(open(sys.argv[1]))
d["provider_base_urls"] = {"voyage": "http://127.0.0.1:8899/v1"}
json.dump(d, open(sys.argv[1], "w"), indent=2)' "$CONFIG"

install ci-first-key
want install.txt 'the memory answers: .*search by meaning works'
ask
want answer.txt '^Found by meaning, then by words, in '
want answer.txt '^\[[0-9.]+\] Journal/lighthouse\.md '

echo "401 ci-first-key" > "$T/mood"
ask
want answer.txt '^Found by words alone \(search by meaning is down: its key was refused\) in '
want answer.txt '^\[words\] Journal/lighthouse\.md '
"$HOME/.local/bin/brain-verify" | tee "$T/proof.txt"
want proof.txt 'search by meaning is down: its key was refused'

install ci-second-key
want install.txt 'Voyage refuses the key this brain has'
want install.txt 'the memory answers: .*search by meaning works'
ask
want answer.txt '^Found by meaning, then by words, in '

if grep -l 'ci-[a-z]*-key' "$T/install.txt" "$HOME/.brain-in-a-box/install.log"; then echo "::error::a key leaked there"; exit 1; fi
