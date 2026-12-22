#!/usr/bin/env bash
# Compare logpush/jobs.json with the Cloudflare account's Logpush jobs, and
# create or update whatever differs. Nothing is ever deleted, and a job the
# file does not name is listed and never touched.
#
#   scripts/logpush-apply.sh plan        [--config DIR]   show what apply would do
#   scripts/logpush-apply.sh apply       [--config DIR]   do it; a new job is created paused
#   scripts/logpush-apply.sh pause JOB   [--config DIR]   stop one managed job sending
#   scripts/logpush-apply.sh resume JOB  [--config DIR]   start it again
#   scripts/logpush-apply.sh rekey JOB   [--config DIR]   send one managed job's destination
#                                                         again, with the key now in its variable
#                                                         (DIR defaults to ./config)
#
# Three kinds of secret, none of them ever in a file:
#   * the Cloudflare API token is typed at the prompt: not echoed, not stored,
#     and handed only to the one command below;
#   * the account id is read from CLOUDFLARE_ACCOUNT_ID in the environment;
#   * each job's ingest token is read from the environment variable that job
#     names in jobs.json (tokenEnv). An apply reads every job's; a rekey reads
#     that one job's; the other modes read none.
# Any one empty: the script refuses and sends nothing. Everything printed is
# scrubbed of all of them.
set -euo pipefail

usage() {
  echo "usage: logpush-apply.sh (plan | apply | pause JOB | resume JOB | rekey JOB) [--config DIR]" >&2
  exit 2
}

mode="${1:-}"
job=()
case "$mode" in
  plan|apply) shift ;;
  pause|resume|rekey)
    [ "$#" -ge 2 ] || usage
    case "$2" in -*) usage ;; esac
    job=("$2"); shift 2 ;;
  *) usage ;;
esac
config="./config"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --config) [ "$#" -ge 2 ] || usage; config="$2"; shift 2 ;;
    *) usage ;;
  esac
done

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The file is checked before any secret is asked for.
"$here/logpush-validate.sh" --config "$config"

if [ -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]; then
  echo "refused: CLOUDFLARE_ACCOUNT_ID is empty; nothing was sent" >&2
  exit 2
fi

# Where the token will be sent. An address already in the environment is
# shown, so it cannot redirect the token unseen.
if [ -n "${CLOUDFLARE_API_URL:-}" ]; then
  echo "note: API address taken from CLOUDFLARE_API_URL: $CLOUDFLARE_API_URL" >&2
fi

token=""
printf 'Cloudflare API token (not shown): ' >&2
IFS= read -rs token || true
printf '\n' >&2
if [ -z "$token" ]; then
  echo "refused: no API token was entered; nothing was sent" >&2
  exit 2
fi

# Set for this one command only; never exported, never on a command line. The
# account id and the ingest tokens reach it through the environment as they are.
CLOUDFLARE_API_TOKEN="$token" \
  exec python3 -I "$here/lib/backend_logpush.py" "$mode" ${job[@]+"${job[@]}"} --config "$config"
