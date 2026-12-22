# Changelog

What changed, newest first. A project that has copied `scripts/` and `tests/` reads this
between its tag and the new one (see `ADOPT.md`). Entries that touch what a comparison
ignores, or how a secret is read, are marked **read the diff**.

## 0.2.0, 2026-12-22

- Added `scripts/logpush-apply.sh rekey JOB`: it sends one managed job's destination again,
  with the ingest key now in that job's environment variable, and no other field. **Read the
  diff:** this command exists to carry a key. The Cloudflare API token is typed at the
  keyboard as in the other modes; the job's key comes from its variable only.
  `rekey` refuses, before anything is sent, a job the file does not name, more than one name
  and an empty variable, and refuses a job whose live destination differs from the file in
  anything but the key. It prints `rekeyed job JOB` and nothing else.
- **Read the diff:** in every Logpush mode, the keys live jobs hold are now scrubbed from
  everything printed once the jobs have been listed. Before, an error from Cloudflare that
  repeated a key held by a live job, and in no environment variable, was printed with it.
  The keys are read from the listing for that purpose only. An error from the listing
  request itself is still scrubbed only of the secrets in the environment.
- The README says how to rotate a key: set the new key, run `rekey`, wait 15 minutes, then
  revoke the old key. Its statement that no command sends a rotated key is gone.
- A changed destination, from `apply` or from `rekey`, is sent with no ownership challenge.
  That Cloudflare accepts this for HTTP and Datadog destinations is not confirmed in its
  documentation as of 2026-12-22 (lesson C12, new). The path `apply` takes is as it was in
  0.1.0; only the note is new.
- The line a plan prints about unmanaged jobs now names `rekey` beside the other modes.

## 0.1.0, 2026-12-22

The first release. Every backend (Axiom, Datadog and Cloudflare Logpush) is tested against
simulated APIs only: no live account has run this code.

### 2026-12-22: Cloudflare Logpush, the lessons, adoption

- Added `scripts/logpush-apply.sh` (`plan`, `apply`, `pause JOB`, `resume JOB`),
  `scripts/logpush-validate.sh` and `scripts/lib/backend_logpush.py`, with
  `examples/config/logpush/jobs.json`. **Read the diff:** the Cloudflare API token is typed at
  the keyboard; the account id and each job's ingest token are read from the environment;
  the destination's key is sent and never read back, compared or printed.
- A Logpush job is created paused. Plan and apply never change whether a job sends; `pause`
  and `resume` do, on one managed job.
- Logpush refusals: a job the file does not name; a job that would be repointed to Datadog;
  a changed dataset; a job past the account's jobs-per-dataset limit; a file the validator
  fails. Fields that can carry visitors' details are refused unless the job accepts them.
- Added a second worked example, `examples/daily-checker/`: a job that runs once a day, with
  a missed-day monitor, a failed-item monitor and a result-per-item dashboard, for Axiom and
  Datadog.
- The README now leads with the lessons, each checked against the vendor's documentation on
  2026-12-22 and marked confirmed, changed or not confirmed.
- Added `ADOPT.md`, this file and `THIRD-PARTY.md`. The stored Axiom dashboard schema is
  under the MIT licence of Axiom's documentation repository, not CC0.
- CI now runs the Datadog and Logpush validators beside the Axiom one.
- Fixed: a name in `sources.json`, or a generated Datadog monitor's index, that ended in a
  line break passed the validator. The name patterns of all three backends now end at the
  true end of the text.

### 2026-12-22: Datadog

- Added the Datadog backend on the same engine: `scripts/datadog-apply.sh`,
  `scripts/datadog-validate.sh`, `scripts/lib/backend_datadog.py`, and the `datadog/` files
  of the example config.
- Every object the scripts create carries the mark `managed-by:monitoring-as-code`; an
  object without it is never matched or changed.
- One generated silence monitor per source.

### 2026-12-22: Axiom

- First version: the plan/apply engine, the HTTP client that cannot delete, the Axiom
  backend, the offline validator with Axiom's published dashboard schema, the example
  config, and tests against a simulated API with negative controls.
