# monitoring-as-code

Monitoring kept as plain files, with one script that compares the files with the live
account and creates or updates whatever differs. It covers Axiom and Datadog today.

Everything configured in the monitoring service (for Axiom: dataset, views, notifier,
monitors, dashboard; for Datadog: log pipelines, monitors, dashboards) is a JSON file. Nothing is configured by hand in the service's UI; the UI is for
reading. The scripts are bash and the Python standard library, with nothing to install.

This README is a stub: what the repository is and where things are.

## Layout

| Path | What it is |
| --- | --- |
| `scripts/axiom-validate.sh` | Checks the files offline. Opens no connection, needs no secret. |
| `scripts/axiom-apply.sh` | `plan` shows what would change; `apply` makes the changes. |
| `scripts/datadog-validate.sh` | The same check for the Datadog files. |
| `scripts/datadog-apply.sh` | `plan` and `apply` for Datadog. |
| `scripts/lib/engine.py` | The plan/apply engine. It knows nothing about any one service. |
| `scripts/lib/backend_axiom.py` | Everything specific to Axiom: paths, fields, the files' rules. |
| `scripts/lib/backend_datadog.py` | Everything specific to Datadog. |
| `scripts/lib/checks.py` | The validator's generic rules and its runner. |
| `scripts/lib/schema.py` | A JSON Schema checker for the keywords the dashboard schema uses. |
| `scripts/lib/transport.py` | The HTTP client. It can read, create and update; it cannot delete. |
| `scripts/lib/axiom-dashboard.schema.json` | Axiom's published dashboard schema (see below). |
| `examples/config/` | An example config directory, neutral throughout. |
| `tests/` | The tests, run against simulated Axiom and Datadog APIs on this machine. |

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

## Datadog

The Datadog files sit beside the Axiom ones, under `datadog/` in the same config directory,
and use the same `sources.json`:

- `datadog/site.json`: which Datadog site the organisation is on (`datadoghq.com`,
  `datadoghq.eu` and so on). The site is configuration, not a secret.
- `datadog/notify.json`: the notification handle, written `@{{ALERT_ADDRESS}}`.
- `datadog/pipelines.json`, `monitors.json`, `dashboards.json`: one list each, in the shape
  Datadog's API takes.

**Identity.** A Datadog name is not unique, so every object the scripts create carries a
mark, `managed-by:monitoring-as-code`, and identity is the name among the objects that carry
it. Pipelines and monitors carry it as a tag. A dashboard's tags are kept by Datadog for team
names, so a dashboard carries it as the last line of its description. An object without the
mark is never changed, whatever its name; it is listed as unmanaged.

**Silence.** A monitor with `"queryFrom": "sources"` becomes one log monitor per declared
source, named `<name>: <source>`. Each counts that source's lines over the window and alerts
under half of what is expected of it, so there is **one alert decision per source**, not one
overall. Datadog's log monitor documentation is the reason: a single monitor split by source
with a "below" condition triggers for a source only while that source still sends some
lines, or when every source sends none, so one source stopping alone would pass unseen. The
example also turns on notification when there is no data.

**Notification.** A monitor's message holds `{{NOTIFY}}`; apply replaces it with the handle
from `notify.json`, with the address typed at the keyboard in it.

**Rules the validator adds for Datadog.** Every pipeline starts with an enabled date
remapper on the record's own timestamp, and every monitor has an evaluation delay of at
least five minutes.

A dashboard can show a managed monitor by name: `{{MONITOR_ID:<monitor name>}}` is replaced
by that monitor's id when the files are applied.

Nothing in the Datadog backend has been run against a live Datadog organisation. It is
written from Datadog's API reference, read on 2026-12-22.

## Running it

```sh
scripts/axiom-validate.sh --config examples/config
scripts/axiom-apply.sh plan --config examples/config
scripts/axiom-apply.sh apply --config examples/config

scripts/datadog-validate.sh --config examples/config
scripts/datadog-apply.sh plan --config examples/config
scripts/datadog-apply.sh apply --config examples/config
```

`plan` lists each object as create, update (naming the fields that differ) or unchanged,
then the unmanaged ones. `apply` works in a fixed order (for Axiom: dataset, notifier, views,
monitors, dashboard; for Datadog: pipelines, monitors, dashboards) and prints ids and names
only. It never deletes, and an Axiom dataset is only ever created, never changed.

## Secrets

No secret is ever in a file. `axiom-apply.sh` asks for the management token and the alert
address at the keyboard without showing them, and hands them to the one command that needs
them. If either is empty it refuses and sends nothing. Everything the script prints is
scrubbed of both. In `notifiers.json` the address is written as `{{ALERT_ADDRESS}}`.

`datadog-apply.sh` does the same with three: the API key, the application key and the alert
address.

The validators fail any file that holds an email address, a token prefix or a long hex
string.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests start a simulated Axiom API and a simulated Datadog API on this machine (small
standard-library HTTP servers that record what they are sent) and run the scripts against
them. They need no account, no
secret and no network.

## Licence

CC0 1.0; see `LICENSE`. The one exception is `scripts/lib/axiom-dashboard.schema.json`, which
is Axiom's own published schema, fetched unchanged from
<https://axiom.co/docs/schemas/dashboard.json> on 2026-12-22 so the validator can work
offline. It remains Axiom's.
