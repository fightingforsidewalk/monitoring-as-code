"""Offline validator: the generic rules, and the runner for a backend's own.

Nothing here opens a connection. Each finding is (rule, file, message); a rule
is a short fixed name, so a test can say which rule a broken file must trip.

Usage: checks.py --backend NAME [--config DIR]
Exit 0 when the files are clean, 1 with one line per finding otherwise.
"""

import argparse
import importlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
LONG_HEX = re.compile(r"[0-9a-fA-F]{32,}")


class Findings:
    def __init__(self):
        self.items = []

    def add(self, rule, file, message):
        self.items.append((rule, file, message))


def load_json(path, label, findings):
    """The parsed file, or None with a "parse" finding."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        findings.add("parse", label, "file is missing")
    except (ValueError, UnicodeDecodeError) as error:
        findings.add("parse", label, "not valid JSON (%s)" % type(error).__name__)
    return None


def named_objects(data, label, findings):
    """True when `data` is a list of objects that each carry a non-empty name."""
    if not isinstance(data, list):
        findings.add("shape", label, "must be a list of objects")
        return False
    good = True
    for index, item in enumerate(data):
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip():
            findings.add("shape", label, "entry %d must be an object with a name" % index)
            good = False
    return good


def unique_names(names, label, findings, what="name"):
    seen = set()
    for name in names:
        if name in seen:
            findings.add("unique-names", label, "%s %s appears more than once" % (what, name))
        seen.add(name)


def scan_for_secrets(config, token_prefixes, findings):
    """Flag email addresses, token prefixes and long hex strings in any file.

    A finding names the file and the line. It never repeats what was found.
    """
    token = re.compile("|".join(re.escape(prefix) for prefix in token_prefixes))
    patterns = (("no-email", EMAIL, "an email address"),
                ("no-token", token, "a token prefix"),
                ("no-long-hex", LONG_HEX, "a long hex string"))
    for folder, _folders, files in sorted(os.walk(config)):
        for name in sorted(files):
            path = os.path.join(folder, name)
            label = os.path.relpath(path, config)
            with open(path, encoding="utf-8", errors="replace") as handle:
                for number, line in enumerate(handle, 1):
                    for rule, pattern, what in patterns:
                        if pattern.search(line):
                            findings.add(rule, label, "line %d holds %s" % (number, what))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate monitoring files, offline.")
    parser.add_argument("--backend", required=True)
    parser.add_argument("--config", default="./config")
    args = parser.parse_args(argv)
    if not re.match(r"^[a-z]+$", args.backend):
        sys.stderr.write("backend names are lowercase letters only\n")
        return 2
    backend = importlib.import_module("backend_" + args.backend)

    findings = Findings()
    if not os.path.isdir(args.config):
        findings.add("parse", args.config, "config directory is missing")
    else:
        backend.validate(args.config, findings)
        scan_for_secrets(args.config, backend.TOKEN_PREFIXES, findings)
    for rule, file, message in findings.items:
        print("FAIL %s: %s: %s" % (rule, file, message))
    if findings.items:
        print("%d finding(s); nothing was sent anywhere" % len(findings.items))
        return 1
    print("ok: %s files in %s are valid" % (args.backend, args.config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
