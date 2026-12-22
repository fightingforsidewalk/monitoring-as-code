"""Generic plan/apply engine for monitoring kept as code in JSON files.

The engine knows nothing about any one monitoring service. A backend module
(backend_<name>.py, next to this file) declares its kinds of object in apply
order and how to list, create and update each. The engine then does the same
thing for every backend:

  * reads the files through the backend,
  * compares each object with the live one of the same name, ignoring the
    fields the backend says the service echoes back,
  * lists live objects the files do not name as "unmanaged",
  * never deletes anything,
  * applies in the backend's fixed order,
  * scrubs every secret from everything it prints.

Usage: engine.py --backend NAME (plan | apply) [--config DIR]
Secrets arrive in the environment variables the backend names, set for this
one command by the calling script. They are removed from the environment as
soon as they are read.
"""

import argparse
import importlib
import json
import os
import re
import sys
import traceback
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import transport  # noqa: E402  (after the path line above, on purpose)

SCRUBBED = "[scrubbed]"
_MISSING = object()


class Refusal(Exception):
    """The engine will not go on; nothing more is sent."""


class Kind:
    """One kind of object a backend manages. Backends subclass this."""

    name = ""  # singular, as printed: "monitor"
    create_only = False  # True: an existing object is never compared or updated
    plan_note = ""  # printed by a plan under each object of this kind it would create

    def desired(self, ctx):
        """The objects the files declare, each a dict with a "name"."""
        raise NotImplementedError

    def live(self, api):
        """The objects that exist in the service."""
        raise NotImplementedError

    def live_name(self, obj):
        return obj.get("name")

    def live_id(self, obj):
        return obj.get("id")

    def body(self, item, ctx):
        """What is sent for this item, and what the live object is compared with."""
        return item

    def comparable(self, obj):
        """The live object with the service's echoed fields removed."""
        return obj

    def create(self, api, body):
        """Create the object; return the live object."""
        raise NotImplementedError

    def update(self, api, obj, body):
        """Update the live object `obj`; return the live object."""
        raise NotImplementedError


class Context:
    """What a backend may read while it renders an object."""

    def __init__(self, config, secrets, mode):
        self.config = config  # the --config directory
        self.secrets = secrets  # {"token": ..., ...} as the backend named them
        self.mode = mode  # "plan" or "apply"
        self.ids = {}  # kind name -> {object name -> live id}

    def id_of(self, kind, name):
        """The live id of a named object, or None in a plan made before it exists."""
        found = self.ids.get(kind, {}).get(name)
        if found is None and self.mode == "apply":
            raise Refusal("no %s named %s exists to refer to" % (kind, name))
        return found


def plain(text):
    """A name or id as it is safe to print: one line, no control characters.

    Names of unmanaged objects come from the service, not from the files, so
    they are not trusted to leave the shape of the output alone.
    """
    return "".join(ch if ch.isprintable() else "?" for ch in str(text))


def differences(want, have, omits_false=False, path=""):
    """Paths of the fields where `want` and `have` differ. Paths only, never values.

    With omits_false, a boolean false on one side equals an absent field on the
    other: some services leave false booleans out of what they return.
    """
    if isinstance(want, dict) and isinstance(have, dict):
        found = []
        for key in sorted(set(want) | set(have)):
            w = want.get(key, _MISSING)
            h = have.get(key, _MISSING)
            sub = "%s.%s" % (path, key) if path else key
            if w is _MISSING or h is _MISSING:
                present = h if w is _MISSING else w
                if not (omits_false and present is False):
                    found.append(sub)
            else:
                found.extend(differences(w, h, omits_false, sub))
        return found
    if isinstance(want, list) and isinstance(have, list):
        if len(want) != len(have):
            return [path or "(whole object)"]
        found = []
        for index, (w, h) in enumerate(zip(want, have)):
            found.extend(differences(w, h, omits_false, "%s[%d]" % (path, index)))
        return found
    if isinstance(want, bool) != isinstance(have, bool) or want != have:
        return [path or "(whole object)"]
    return []


def run(backend, mode, api, ctx, out):
    """Plan or apply every kind in the backend's order. Returns the counts."""
    counts = {"create": 0, "update": 0, "unchanged": 0, "unmanaged": 0}
    omits_false = getattr(backend, "OMITS_FALSE", False)
    for kind in backend.KINDS:
        wanted = kind.desired(ctx)
        by_name = {}
        for obj in kind.live(api):
            by_name.setdefault(kind.live_name(obj), []).append(obj)
        ids = ctx.ids.setdefault(kind.name, {})
        for name, objs in by_name.items():
            if len(objs) == 1:
                ids[name] = kind.live_id(objs[0])
        for item in wanted:
            found = by_name.get(item["name"], [])
            name = plain(item["name"])
            if len(found) > 1:
                raise Refusal(
                    "%d live %s objects are named %s; the name is the identity, "
                    "so settle that by hand first" % (len(found), kind.name, name)
                )
            if not found:
                counts["create"] += 1
                if mode == "plan":
                    out("create    %s %s" % (kind.name, name))
                    if kind.plan_note:
                        out("note      %s %s: %s" % (kind.name, name, kind.plan_note))
                else:
                    made = kind.create(api, kind.body(item, ctx))
                    ids[item["name"]] = kind.live_id(made)
                    out("created   %s %s id=%s" % (kind.name, name, plain(ids[item["name"]])))
                continue
            if kind.create_only:
                counts["unchanged"] += 1
                out("unchanged %s %s (create-only)" % (kind.name, name))
                continue
            body = kind.body(item, ctx)
            fields = differences(body, kind.comparable(found[0]), omits_false)
            if not fields:
                counts["unchanged"] += 1
                out("unchanged %s %s" % (kind.name, name))
            elif mode == "plan":
                counts["update"] += 1
                out("update    %s %s: %s" % (kind.name, name, ", ".join(fields)))
            else:
                counts["update"] += 1
                kind.update(api, found[0], body)
                out("updated   %s %s id=%s" % (kind.name, name, plain(ids[item["name"]])))
        declared = set(item["name"] for item in wanted)
        for name in sorted(plain(n) for n in by_name if n not in declared):
            counts["unmanaged"] += 1
            out("unmanaged %s %s (listed only; nothing is ever deleted)" % (kind.name, name))
    return counts


class Scrubber:
    """A text stream that replaces every secret before a line leaves the process."""

    def __init__(self, stream, secrets):
        self._stream = stream
        self._pending = ""
        forms = set()
        for secret in secrets:
            for form in (secret, json.dumps(secret)[1:-1], urllib.parse.quote(secret, safe="")):
                if form:
                    forms.add(form)
        self._forms = sorted(forms, key=len, reverse=True)

    def clean(self, text):
        for form in self._forms:
            text = text.replace(form, SCRUBBED)
        return text

    def write(self, text):
        # Hold back the unfinished line, so a secret split across two writes is still caught.
        self._pending += text
        done, newline, rest = self._pending.rpartition("\n")
        if newline:
            self._stream.write(self.clean(done) + "\n")
            self._pending = rest
        return len(text)

    def flush(self):
        if self._pending:
            self._stream.write(self.clean(self._pending))
            self._pending = ""
        self._stream.flush()


def load_backend(name):
    if not re.match(r"^[a-z]+$", name):
        raise Refusal("backend names are lowercase letters only")
    return importlib.import_module("backend_" + name)


def read_secrets(backend, environ):
    """Take the backend's secrets out of the environment; refuse if any is empty."""
    secrets = {}
    for key, variable in backend.SECRETS.items():
        value = environ.pop(variable, "").strip()
        if not value:
            raise Refusal("%s is empty; nothing was sent" % variable)
        secrets[key] = value
    return secrets


def main(argv=None, environ=None):
    environ = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description="Plan or apply monitoring kept as files.")
    parser.add_argument("--backend", required=True)
    parser.add_argument("mode", choices=("plan", "apply"))
    parser.add_argument("--config", default="./config")
    args = parser.parse_args(argv)

    stdout, stderr = sys.stdout, sys.stderr
    try:
        backend = load_backend(args.backend)
        secrets = read_secrets(backend, environ)
    except Refusal as refusal:
        stderr.write("refused: %s\n" % refusal)
        return 2

    sys.stdout = Scrubber(stdout, secrets.values())
    sys.stderr = Scrubber(stderr, secrets.values())
    try:
        api = transport.Api(
            environ.get(backend.URL_ENV) or backend.DEFAULT_URL, backend.headers(secrets)
        )
        ctx = Context(args.config, secrets, args.mode)
        counts = run(backend, args.mode, api, ctx, lambda line: print(line))
        made, changed = ("create", "update") if args.mode == "plan" else ("created", "updated")
        print(
            "%s: %d %s, %d %s, %d unchanged, %d unmanaged"
            % (args.mode, counts["create"], made, counts["update"], changed,
               counts["unchanged"], counts["unmanaged"])
        )
        return 0
    except Refusal as refusal:
        sys.stderr.write("refused: %s\n" % refusal)
        return 2
    except transport.ApiError as error:
        sys.stderr.write("error: %s\n" % error)
        return 1
    except Exception:  # anything unexpected still leaves through the scrubber
        sys.stderr.write(traceback.format_exc())
        return 1
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        sys.stdout, sys.stderr = stdout, stderr


if __name__ == "__main__":
    # Run through the importable module, so a backend that imports "engine"
    # shares these classes and its Refusal is the one caught above.
    import engine

    sys.exit(engine.main())
