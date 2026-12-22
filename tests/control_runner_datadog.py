"""Run the engine on the Datadog backend with one safeguard switched off.

A test that cannot fail proves nothing. Each control here removes exactly one
safeguard and runs the unchanged engine; the matching test in test_datadog.py
must then fail. The switches live in this test file on purpose: the scripts
themselves have no way to turn a safeguard off.

Usage: control_runner_datadog.py CONTROL <engine arguments...>
  no-scrub          output is written without scrubbing
  compare-echo      the comparison stops ignoring one echoed field (a monitor's "modified")
  no-mark-required  a live object is matched by name alone, marked or not
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import backend_datadog  # noqa: E402
import engine  # noqa: E402

control = sys.argv[1]
if control == "no-scrub":
    engine.Scrubber.clean = lambda self, text: text
elif control == "compare-echo":
    backend_datadog.ECHOED["monitor"] = tuple(
        field for field in backend_datadog.ECHOED["monitor"] if field != "modified")
elif control == "no-mark-required":
    backend_datadog.Untagged = lambda name: name
else:
    sys.exit("unknown control: %s" % control)

sys.exit(engine.main(sys.argv[2:]))
