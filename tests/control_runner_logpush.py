"""Run the Logpush command with one safeguard switched off.

A test that cannot fail proves nothing. Each control here removes exactly one
safeguard and runs the unchanged code; the matching test in test_logpush.py
must then fail. The switches live in this test file on purpose: the scripts
themselves have no way to turn a safeguard off.

Usage: control_runner_logpush.py CONTROL <command arguments...>
  no-scrub          output is written without scrubbing
  compare-key       the destination's key is compared like any other parameter
  compare-echo      the comparison stops ignoring one field it does not own ("enabled")
  no-limit          the jobs-per-dataset limit is not checked
  repoint           a job that points elsewhere may be repointed to Datadog
  created-enabled   a new job is created sending
  pause-any         pause, resume and rekey accept a job the file does not name
  live-keys         the keys live jobs hold are not added to what is scrubbed
  rekey-whole-job   a rekey sends the job's other fields beside its destination
  no-validation     the file is not validated before it is used
  any-account-id    the account id is not checked before it goes into a path
  no-empty-refusal  an empty secret is not refused
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import backend_logpush  # noqa: E402
import engine  # noqa: E402

control = sys.argv[1]
if control == "no-scrub":
    engine.Scrubber.clean = lambda self, text: text
elif control == "compare-key":
    backend_logpush._without_key = lambda kind, params: params
elif control == "compare-echo":
    backend_logpush.ECHOED = tuple(f for f in backend_logpush.ECHOED if f != "enabled")
elif control == "no-limit":
    backend_logpush.over_limit = lambda existing, adding, limit: False
elif control == "repoint":
    backend_logpush.NEVER_REPOINTED_TO = ()
elif control == "created-enabled":
    backend_logpush.CREATED_ENABLED = True
elif control == "pause-any":
    backend_logpush.ONLY_MANAGED = False
elif control == "live-keys":
    backend_logpush.SCRUB_LIVE_KEYS = False
elif control == "rekey-whole-job":
    backend_logpush.REKEY_FIELDS = ("name", "destination", "filter", "output_options")
elif control == "no-validation":
    backend_logpush.validate = lambda config, findings: None
elif control == "any-account-id":
    backend_logpush.ACCOUNT_ID = re.compile("")
elif control == "no-empty-refusal":
    engine.read_secrets = lambda backend, environ: {
        key: environ.pop(variable, "").strip() for key, variable in backend.SECRETS.items()}
else:
    sys.exit("unknown control: %s" % control)

sys.exit(backend_logpush.main(sys.argv[2:]))
