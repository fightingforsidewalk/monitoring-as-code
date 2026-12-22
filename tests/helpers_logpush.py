"""Shared by the Logpush tests: how to run the Logpush scripts."""

import os
import subprocess
import sys

from helpers import EXAMPLE, LIB, ROOT, TIMEOUT

APPLY = os.path.join(ROOT, "scripts", "logpush-apply.sh")
VALIDATE = os.path.join(ROOT, "scripts", "logpush-validate.sh")
BACKEND = os.path.join(LIB, "backend_logpush.py")
CONTROL = os.path.join(ROOT, "tests", "control_runner_logpush.py")

# Stand-ins for the secrets. None is shaped like a real one, and the account
# id is put together here so that no file holds a long hex string.
API_TOKEN = "simulated-cloudflare-token-0001"
ACCOUNT = "0123456789abcdef" * 2
AXIOM_KEY = "simulated-ingest-token-0002"
DATADOG_KEY = "simulated-ingest-key-0003"
# A key some other hand put on a live job; these scripts are never given it.
OTHER_KEY = "simulated-older-key-0004"
# The key a job is rotated to: what a rekey finds in the job's variable.
NEW_KEY = "simulated-newer-key-0005"
SECRETS = (API_TOKEN, ACCOUNT, AXIOM_KEY, DATADOG_KEY)

AXIOM_JOB = "service-logs-to-axiom"
DATADOG_JOB = "service-logs-to-datadog"
INGEST = {"AXIOM_INGEST_TOKEN": AXIOM_KEY, "DATADOG_INGEST_KEY": DATADOG_KEY}


def _env(url, account=ACCOUNT, ingest=None):
    env = dict(os.environ)
    for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_URL") + tuple(INGEST):
        env.pop(name, None)
    if url:
        env["CLOUDFLARE_API_URL"] = url
    if account:
        env["CLOUDFLARE_ACCOUNT_ID"] = account
    env.update(INGEST if ingest is None else ingest)
    return env


def run_script(url, *words, config=EXAMPLE, typed=None, account=ACCOUNT, ingest=None):
    """Run logpush-apply.sh as a person would, typing the API token."""
    typed = API_TOKEN + "\n" if typed is None else typed
    done = subprocess.run(["bash", APPLY] + list(words) + ["--config", config], input=typed,
                          capture_output=True, text=True, env=_env(url, account, ingest),
                          timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_backend(url, *words, config=EXAMPLE, control=None, token=API_TOKEN, account=ACCOUNT,
                ingest=None):
    """Run the backend's command directly; with `control`, with one safeguard switched off."""
    command = [sys.executable, "-I", BACKEND] if control is None else [sys.executable, CONTROL, control]
    env = _env(url, account, ingest)
    env["CLOUDFLARE_API_TOKEN"] = token
    done = subprocess.run(command + list(words) + ["--config", config],
                          capture_output=True, text=True, env=env, timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr


def run_validator(config):
    done = subprocess.run(["bash", VALIDATE, "--config", config], capture_output=True,
                          text=True, env=_env(None), timeout=TIMEOUT)
    return done.returncode, done.stdout + done.stderr
