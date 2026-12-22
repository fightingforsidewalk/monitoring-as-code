# monitoring-as-code

Monitoring kept as plain files, with one script that compares the files with the live
account and creates or updates whatever differs. It covers Axiom today.

Everything configured in the monitoring service (dataset, views, notifier, monitors,
dashboard) is a JSON file. Nothing is configured by hand in the service's UI; the UI is for
reading. The scripts are bash and the Python standard library, with nothing to install.

This README is a stub: what the repository is and where things are.

## Layout

| Path | What it is |
| --- | --- |
| `scripts/axiom-validate.sh` | Checks the files offline. Opens no connection, needs no secret. |
| `scripts/axiom-apply.sh` | `plan` shows what would change; `apply` makes the changes. |
| `scripts/lib/engine.py` | The plan/apply engine. It knows nothing about any one service. |
| `scripts/lib/backend_axiom.py` | Everything specific to Axiom: paths, fields, the files' rules. |
| `scripts/lib/checks.py` | The validator's generic rules and its runner. |
| `scripts/lib/schema.py` | A JSON Schema checker for the keywords the dashboard schema uses. |
| `scripts/lib/transport.py` | The HTTP client. It can read, create and update; it cannot delete. |
| `scripts/lib/axiom-dashboard.schema.json` | Axiom's published dashboard schema (see below). |
| `examples/config/` | An example config directory, neutral throughout. |
| `tests/` | The tests, run against a simulated Axiom API on this machine. |

## The config directory

Everything specific to a project lives in one directory, passed as `--config` (default
`./config`). The scripts and tests are generic. `examples/config/` shows the shape:

- `sources.json`: each source of lines, and how many lines to expect from it per window.
- `axiom/datasets.json`, `notifiers.json`, `views.json`, `monitors.json`: one list each, one
  object per named thing.
- `axiom/dashboard.json`: one dashboard document.

The name is the identity. A renamed object is a new one, and the old one becomes
"unmanaged": listed by every plan, never deleted.

A monitor with `"queryFrom": "sources"` has its query generated from `sources.json`: the line
count of each source over the window, divided by the lines expected of it, then the smallest
of those. The result is one number, so a threshold of `0.5` reads "the quietest source sent
under half of what was expected".

Monitors name their notifiers by name; the ids are filled in when the files are applied.

## Running it

```sh
scripts/axiom-validate.sh --config examples/config
scripts/axiom-apply.sh plan --config examples/config
scripts/axiom-apply.sh apply --config examples/config
```

`plan` lists each object as create, update (naming the fields that differ) or unchanged,
then the unmanaged ones. `apply` works in a fixed order (dataset, notifier, views, monitors,
dashboard) and prints ids and names only. It never deletes, and a dataset is only ever
created, never changed.

## Secrets

No secret is ever in a file. `axiom-apply.sh` asks for the management token and the alert
address at the keyboard without showing them, and hands them to the one command that needs
them. If either is empty it refuses and sends nothing. Everything the script prints is
scrubbed of both. In `notifiers.json` the address is written as `{{ALERT_ADDRESS}}`.

The validator fails any file that holds an email address, a token prefix or a long hex
string.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests start a simulated Axiom API on this machine (a small standard-library HTTP server
that records what it is sent) and run the scripts against it. They need no account, no
secret and no network.

## Licence

CC0 1.0; see `LICENSE`. The one exception is `scripts/lib/axiom-dashboard.schema.json`, which
is Axiom's own published schema, fetched unchanged from
<https://axiom.co/docs/schemas/dashboard.json> on 2026-12-22 so the validator can work
offline. It remains Axiom's.
