"""Run the engine with one safeguard switched off, for the negative controls.

A test that cannot fail proves nothing. Each control here removes exactly one
safeguard and runs the unchanged engine; the matching test in
test_plan_apply.py must then fail. The switches live in this test file on
purpose: the scripts themselves have no way to turn a safeguard off.

Usage: control_runner.py CONTROL <engine arguments...>
  no-scrub          output is written without scrubbing
  compare-echo      the comparison stops ignoring one echoed field (a monitor's updatedAt)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lib"))

import backend_axiom  # noqa: E402
import engine  # noqa: E402

control = sys.argv[1]
if control == "no-scrub":
    engine.Scrubber.clean = lambda self, text: text
elif control == "compare-echo":
    backend_axiom.ECHOED["monitor"] = tuple(
        field for field in backend_axiom.ECHOED["monitor"] if field != "updatedAt")
else:
    sys.exit("unknown control: %s" % control)

sys.exit(engine.main(sys.argv[2:]))
