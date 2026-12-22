#!/usr/bin/env bash
# Validate the Datadog files offline. Opens no connection and needs no secret.
#
#   scripts/datadog-validate.sh [--config DIR]      (DIR defaults to ./config)
#
# Exit 0 when the files are valid, 1 with one line per finding otherwise.
set -euo pipefail

config="./config"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --config)
      [ "$#" -ge 2 ] || { echo "usage: datadog-validate.sh [--config DIR]" >&2; exit 2; }
      config="$2"; shift 2 ;;
    *)
      echo "usage: datadog-validate.sh [--config DIR]" >&2; exit 2 ;;
  esac
done

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -I "$here/lib/checks.py" --backend datadog --config "$config"
