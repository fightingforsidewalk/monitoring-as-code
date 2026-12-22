#!/usr/bin/env bash
# Compare the Datadog files with the live organisation, and create or update
# whatever differs. Nothing is ever deleted, and an object that does not carry
# the managed mark is never changed.
#
#   scripts/datadog-apply.sh plan  [--config DIR]   show what apply would do
#   scripts/datadog-apply.sh apply [--config DIR]   do it        (DIR defaults to ./config)
#
# The API key, the application key and the alert address are typed at the
# prompt. They are not echoed, not stored, and are handed only to the one
# command below that needs them. Any one empty: the script refuses and sends
# nothing. The Datadog site is not a secret; it is read from datadog/site.json.
set -euo pipefail

usage() { echo "usage: datadog-apply.sh (plan | apply) [--config DIR]" >&2; exit 2; }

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
"$here/datadog-validate.sh" --config "$config"

# Where the keys will be sent. An address already in the environment wins, and
# is shown, so it cannot redirect the keys unseen.
url="${DATADOG_API_URL:-}"
if [ -n "$url" ]; then
  echo "note: API address taken from DATADOG_API_URL: $url" >&2
else
  url="$(python3 -I "$here/lib/backend_datadog.py" api-url --config "$config")"
fi

api_key=""
app_key=""
address=""
printf 'Datadog API key (not shown): ' >&2
IFS= read -rs api_key || true
printf '\n' >&2
if [ -z "$api_key" ]; then
  echo "refused: no API key was entered; nothing was sent" >&2
  exit 2
fi
printf 'Datadog application key (not shown): ' >&2
IFS= read -rs app_key || true
printf '\n' >&2
if [ -z "$app_key" ]; then
  echo "refused: no application key was entered; nothing was sent" >&2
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
DATADOG_API_URL="$url" DD_API_KEY="$api_key" DD_APP_KEY="$app_key" ALERT_ADDRESS="$address" \
  exec python3 -I "$here/lib/engine.py" --backend datadog "$mode" --config "$config"
