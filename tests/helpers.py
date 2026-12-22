"""Shared by the tests: where things are, and how to run the scripts."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "scripts", "lib")
EXAMPLE = os.path.join(ROOT, "examples", "config")
APPLY = os.path.join(ROOT, "scripts", "axiom-apply.sh")
VALIDATE = os.path.join(ROOT, "scripts", "axiom-validate.sh")
ENGINE = os.path.join(LIB, "engine.py")
CONTROL = os.path.join(ROOT, "tests", "control_runner.py")

# Stand-ins typed "at the keyboard" in the tests. The address is put together
# here so that no file in this repository holds anything shaped like one.
TOKEN = "simulated-management-token-0001"
ADDRESS = "alerts" + "@" + "example.invalid"

TIMEOUT = 60  # every wait is bounded, so a broken run fails and does not hang

if LIB not in sys.path:
    sys.path.insert(0, LIB)


def _clean_env(url):
    env = dict(os.environ)
    for name in ("AXIOM_TOKEN", "ALERT_ADDRESS", "AXIOM_API_URL"):
        env.pop(name, None)
    if url:
        env["AXIOM_API_URL"] = url
    return env


def run_script(url, mode, config=EXAMPLE, typed=None):
    """Run axiom-apply.sh as a person would, typing the two secrets."""
    typed = "%s\n%s\n" % (TOKEN, ADDRESS) if typed is None else typed
    done = subprocess.run(["bash", APPLY, mode, "--config", config], input=typed,
                          capture_output=True, text=True, env=_clean_env(url), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_engine(url, mode, config=EXAMPLE, control=None, token=TOKEN, address=ADDRESS):
    """Run the engine directly; with `control`, with one safeguard switched off."""
    command = [sys.executable, "-I", ENGINE] if control is None else [sys.executable, CONTROL, control]
    env = _clean_env(url)
    env.update({"AXIOM_TOKEN": token, "ALERT_ADDRESS": address})
    done = subprocess.run(command + ["--backend", "axiom", mode, "--config", config],
                          capture_output=True, text=True, env=env, timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_validator(config):
    done = subprocess.run(["bash", VALIDATE, "--config", config], capture_output=True,
                          text=True, env=_clean_env(None), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def object_lines(output):
    """The per-object lines of a plan or apply, without the summary."""
    words = ("create", "created", "update", "updated", "unchanged", "unmanaged")
    return [line for line in output.splitlines() if line.split(" ")[0] in words]


class ConfigCopy:
    """A throwaway copy of the example config that a test may break."""

    def __enter__(self):
        self._folder = tempfile.mkdtemp(prefix="config-")
        self.path = os.path.join(self._folder, "config")
        shutil.copytree(EXAMPLE, self.path)
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self._folder, ignore_errors=True)

    def file(self, name):
        return os.path.join(self.path, name)

    def read(self, name):
        with open(self.file(name), encoding="utf-8") as handle:
            return json.load(handle)

    def write(self, name, data):
        with open(self.file(name), "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)

    def change(self, name, edit):
        """Load a file, let `edit` alter the data in place, write it back."""
        data = self.read(name)
        edit(data)
        self.write(name, data)
