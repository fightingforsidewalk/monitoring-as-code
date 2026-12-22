"""Shared by the Datadog tests: how to run the Datadog scripts."""

import os
import subprocess
import sys

from helpers import ADDRESS, EXAMPLE, LIB, ROOT, TIMEOUT

APPLY = os.path.join(ROOT, "scripts", "datadog-apply.sh")
VALIDATE = os.path.join(ROOT, "scripts", "datadog-validate.sh")
ENGINE = os.path.join(LIB, "engine.py")
BACKEND = os.path.join(LIB, "backend_datadog.py")
CONTROL = os.path.join(ROOT, "tests", "control_runner_datadog.py")

# Stand-ins typed "at the keyboard" in the tests; neither is shaped like a real key.
API_KEY = "simulated-api-key-0001"
APP_KEY = "simulated-application-key-0002"
SECRETS = (API_KEY, APP_KEY, ADDRESS)

MARK = "managed-by:monitoring-as-code"


def _clean_env(url):
    env = dict(os.environ)
    for name in ("DD_API_KEY", "DD_APP_KEY", "ALERT_ADDRESS", "DATADOG_API_URL"):
        env.pop(name, None)
    if url:
        env["DATADOG_API_URL"] = url
    return env


def run_script(url, mode, config=EXAMPLE, typed=None):
    """Run datadog-apply.sh as a person would, typing the three secrets."""
    typed = "%s\n%s\n%s\n" % SECRETS if typed is None else typed
    done = subprocess.run(["bash", APPLY, mode, "--config", config], input=typed,
                          capture_output=True, text=True, env=_clean_env(url), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_engine(url, mode, config=EXAMPLE, control=None, api_key=API_KEY, app_key=APP_KEY,
               address=ADDRESS):
    """Run the engine directly; with `control`, with one safeguard switched off."""
    command = [sys.executable, "-I", ENGINE] if control is None else [sys.executable, CONTROL, control]
    env = _clean_env(url)
    env.update({"DD_API_KEY": api_key, "DD_APP_KEY": app_key, "ALERT_ADDRESS": address})
    done = subprocess.run(command + ["--backend", "datadog", mode, "--config", config],
                          capture_output=True, text=True, env=env, timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_validator(config):
    done = subprocess.run(["bash", VALIDATE, "--config", config], capture_output=True,
                          text=True, env=_clean_env(None), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_api_url(config):
    done = subprocess.run([sys.executable, "-I", BACKEND, "api-url", "--config", config],
                          capture_output=True, text=True, env=_clean_env(None), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr
