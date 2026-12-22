# Adopting this in a repository of your own

This is for a project that wants its monitoring kept as code in JSON files, in a repository
it owns. You copy the generic part from a release of this repository, keep your own
configuration beside it, and take later releases by copying the generic part again.

The split that makes that safe:

| Part | Whose it is | On an update |
| --- | --- | --- |
| `scripts/`, `tests/`, `examples/` | this repository's; generic | replaced whole from the newer tag |
| `config/` | yours | **never overwritten** |
| `THIRD-PARTY.md` | this repository's; covers one file under `scripts/lib/` | replaced with `scripts/` |

Put it in an account-configuration repository of its own, not inside a service's repository:
configuration for several services belongs to none of them.

## First time

1. **Pick a release tag** of this repository and note it. Copy from a tag, never from the
   tip of the main branch, so you can say later exactly what you are running.
2. **Copy `scripts/`, `tests/` and `examples/`** from that tag into your repository, and
   `THIRD-PARTY.md` with them. The tests run against the two example directories, which is
   why `examples/` comes along. Write the tag into your own README.
3. **Start your `config/`** from `examples/config/`: copy it, then make it yours. Rename the
   dataset and the sources in `sources.json`, set what you expect from each source, and
   delete the directory of any service you do not use (`axiom/`, `datadog/`, `logpush/`).
   Keep every name neutral and every secret out: an alert address is written
   `{{ALERT_ADDRESS}}`, an ingest token is only ever the *name* of an environment variable.
   If you try an Axiom view by hand before writing it into `views.json`: a view is made
   under **Views**, **New view**, and its output must contain `_time`. The editor's **Save**
   makes a saved query, which nothing reads as a view (README, The approach).
4. **Run the validators** for the services you use. Each must print one `ok` line.

   ```sh
   scripts/axiom-validate.sh --config config
   scripts/datadog-validate.sh --config config
   scripts/logpush-validate.sh --config config
   ```

5. **Run the tests.** They need no account, no secret and no network.

   ```sh
   python3 -m unittest discover -s tests -v
   ```

6. **Plan, read the plan, then apply.** The scripts ask for each secret at the keyboard and
   say what they will do before they do it.

   ```sh
   scripts/axiom-apply.sh plan --config config
   scripts/axiom-apply.sh apply --config config
   ```

   A Logpush job is created paused. Read it on the next plan, then start it:
   `scripts/logpush-apply.sh resume <job> --config config`.
7. **Drill each alert once** before you trust it: stop a source for fifteen minutes and wait
   for the silence email; write one error line on purpose; push the promised number over its
   line. A monitor that has never fired in a test is unknown, not green. Write down the date
   and how long each took. Then do it again every quarter.
8. **Run the validators and the tests in your CI**, with no secrets. `plan` and `apply` stay
   at a person's keyboard.

## Taking a later release

1. Read `CHANGELOG.md` between your tag and the new one. A change to what a backend ignores
   in its comparison, or to how a secret is read, is worth reading in the diff itself.
2. Replace `scripts/`, `tests/`, `examples/` and `THIRD-PARTY.md` whole with the new tag's.
   Do not merge by hand, and do not carry local edits in those directories: if you need a
   change there, it belongs upstream.
3. **Leave `config/` alone.** No release overwrites it. If a release changes the shape of a
   file, the changelog says so and the validator tells you which file to edit.
4. Run the validators and the tests.
5. Run `plan`. A release that only changes the scripts should plan as all unchanged. If it
   does not, read why before any `apply`.
6. Update the tag in your README.

## Replacing a home-grown version

If you already have scripts or hand-made objects doing this job:

1. **Map what exists into `config/`**, one object at a time, under the name it already has
   in the service. The name is the identity: a matching name is compared, a different name
   is a new object beside the old one.
2. **Run `plan` until it shows every object unchanged.** Each "update" line names the fields
   that differ; change the file to match the live object, or decide the file is right and
   accept that the first apply will change it. Do not apply while a line surprises you.
3. Objects you did not map appear as "unmanaged". They are listed and left alone; nothing is
   ever deleted. Remove them by hand when you are sure.
4. For Datadog, an existing object is matched only if it carries the mark
   `managed-by:monitoring-as-code` (a tag on a pipeline or monitor, the last line of a
   dashboard's description). Add the mark by hand to each object you mean to take over, then
   plan again.
5. For Logpush, an existing job keeps whether it is sending: plan and apply never change
   that. A job is never repointed to Datadog and never moved to another dataset; such a job
   gets a new name and is created new.
6. **Only then run the first `apply`**, and retire the old scripts in the same change.

## A project just starting out

You do not need all of this on the first day. In this order:

1. **The timestamp field**, if your records carry their own time. Without it every line is
   stamped with its upload time and arrives in lumps (README, A11 and L2.1).
2. **One dashboard**: lines per minute by source, the latest state of each source, warnings
   and errors, and the number your service promises.
3. **Two monitors, silence and errors.** Drill the silence one by stopping a source for
   fifteen minutes.
4. **Then the files and the plan/apply script**, before a third thing is added by hand. Three
   hand-made objects are easy to write down; thirty are not.

## What you are trusting

- The scripts send GET, POST and PUT only. Nothing in them can delete.
- Every secret is typed at the keyboard or read from the environment for one command, and
  scrubbed from all output. None is written to a file.
- The tests run against simulated APIs. Nothing here has been run against a live Axiom,
  Datadog or Cloudflare account from this repository, so your first `plan` against a real
  account is the first real check. Read it with that in mind, and report what differs.
- Everything is CC0 except one file; see `THIRD-PARTY.md`.
