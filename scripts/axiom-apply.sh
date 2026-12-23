#!/usr/bin/env bash
# Compare the Axiom files with the live organization, and create or update
# whatever differs. Nothing is ever deleted; a dataset is only ever created.
#
#   scripts/axiom-apply.sh plan  [--config DIR]   show what apply would do
#   scripts/axiom-apply.sh apply [--config DIR]   do it        (DIR defaults to ./config)
#
# The management token and the alert address are typed at the prompt. They are
# not echoed, not stored, and are handed only to the one command below that
# needs them. Either one empty: the script refuses and sends nothing.
set -euo pipefail

usage() { echo "usage: axiom-apply.sh (plan | apply) [--config DIR]" >&2; exit 2; }

mode="${1:-}"
case "$mode" in plan|apply) shift ;; *) usage ;; esac
config="./config"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --config) [ "$#" -ge 2 ] || usage; config="$2"; shift 2 ;;
    *) usage ;;
  esac
done

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The files are checked before any secret is asked for.
"$here/axiom-validate.sh" --config "$config"

token=""
address=""
printf 'Axiom management token (not shown): ' >&2
IFS= read -rs token || true
printf '\n' >&2
if [ -z "$token" ]; then
  echo "refused: no token was entered; nothing was sent" >&2
  exit 2
fi
printf 'Alert address (not shown): ' >&2
IFS= read -rs address || true
printf '\n' >&2
if [ -z "$address" ]; then
  echo "refused: no alert address was entered; nothing was sent" >&2
  exit 2
fi

# Set for this one command only; never exported, never on a command line.
AXIOM_TOKEN="$token" ALERT_ADDRESS="$address" \
  exec python3 -I "$here/lib/engine.py" --backend axiom "$mode" --config "$config"
