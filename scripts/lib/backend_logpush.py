"""The Logpush backend: one module, everything the engine needs to know about
Cloudflare Logpush jobs.

File, under the --config directory:
  logpush/jobs.json   the jobs-per-dataset limit of the account, and the jobs

A job's destination is written as its kind, host and path, the parameters and
request headers that are not secret, and the NAME of the environment variable
that holds its ingest token. The token itself is never in a file: it is read
from that variable when a job is created or its destination changes.

Rules this module keeps:
  * a job the file does not name is listed as unmanaged and never touched;
  * the destination's key is write-only: it is sent, never compared and never
    printed; every other part of the destination is compared. The keys live
    jobs hold are read from the listing for one purpose: to scrub them from
    everything printed after it, in every mode;
  * a job is created paused, so its fields and filter can be read on the plan
    before anything is exported; `resume` starts it;
  * `pause` and `resume` change one managed job's "enabled" flag and nothing
    else; plan and apply never change that flag;
  * `rekey` sends one managed job's destination again, with the key now in
    that job's environment variable, and no other field. It refuses a job
    whose live destination differs from the file in anything but the key;
  * a job that points somewhere else is never repointed to Datadog, and a
    job's dataset is never changed: both are refused, to be created new;
  * the account's jobs-per-dataset limit is checked before a job is added;
  * fields that can carry visitors' details are refused unless the job says,
    in the file, that it accepts them.

Only account-scoped jobs are read or written. Paths and fields follow
Cloudflare's Logpush documentation and API reference
(https://developers.cloudflare.com/logs/logpush/), read 2026-12-22. Nothing
here has been run against a live Cloudflare account.

A changed destination, from apply or from rekey, is sent as destination_conf
alone, with no ownership challenge. Cloudflare lists none for HTTP and Datadog
destinations when a job is created; that an update to one needs none either
is not confirmed in the documentation as of 2026-12-22.

Usage: backend_logpush.py (plan | apply | pause JOB | resume JOB | rekey JOB) [--config DIR]
"""

import argparse
import json
import os
import re
import sys
import traceback
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checks  # noqa: E402
import engine  # noqa: E402
import transport  # noqa: E402
from engine import Kind, Refusal  # noqa: E402
from transport import ApiError  # noqa: E402

NAME = "logpush"
DEFAULT_URL = "https://api.cloudflare.com/client/v4"
URL_ENV = "CLOUDFLARE_API_URL"
# Secret name -> the environment variable it is read from. The account id is
# not a credential, but it identifies an account, so it is handled like one:
# never in a file, scrubbed from everything printed. main() adds the ingest
# tokens: every job's for an apply, the one job's for a rekey.
BASE_SECRETS = {"api_token": "CLOUDFLARE_API_TOKEN", "account_id": "CLOUDFLARE_ACCOUNT_ID"}
SECRETS = dict(BASE_SECRETS)
RESERVED_ENV = tuple(BASE_SECRETS.values()) + (URL_ENV,)
# What a key is usually pasted in with, for the validator's no-token rule.
TOKEN_PREFIXES = ("header_", "Bearer ", "DD-API-KEY", "xaat-", "xapt-")
OMITS_FALSE = False

FILE = "logpush/jobs.json"

# Per destination kind (the scheme of destination_conf): the one parameter
# that carries the key, and what comes before the key in its value. That
# parameter is WRITE-ONLY: composed from the environment when a job is sent,
# removed from a live job before it is compared, and never printed.
KEY_PARAM = {
    "https": ("header_Authorization", "Bearer "),
    "datadog": ("header_DD-API-KEY", ""),
}

# Fields Cloudflare sets itself or that these files do not own. The comparison
# ignores these and only these:
#   id, last_complete, last_error, error_message, destination_name  set by Cloudflare
#   enabled            owned by pause and resume, never by plan or apply
#   kind               fixed when a job is created; these files make ordinary jobs only
#   frequency, logpull_options   deprecated; replaced by max_upload_* and output_options
ECHOED = ("id", "last_complete", "last_error", "error_message", "destination_name",
          "enabled", "kind", "frequency", "logpull_options")

# An output option at the value Cloudflare documents as its default (for the
# ndjson output type) is the same as that option left out, on either side.
OUTPUT_DEFAULTS = {
    "output_type": "ndjson", "sample_rate": 1, "CVE-2021-44228": False,
    "merge_subrequests": False, "batch_prefix": "", "batch_suffix": "",
    "record_delimiter": "", "record_prefix": "{", "record_suffix": "}\n",
    "field_delimiter": ",", "record_template": "",
}
# Batch settings are compared only when the file declares them: Cloudflare
# fills in its own per-destination defaults otherwise.
BATCH_FIELDS = ("max_upload_bytes", "max_upload_records", "max_upload_interval_seconds")
TIMESTAMP_FORMATS = ("unixnano", "unix", "rfc3339", "rfc3339ms", "rfc3339ns")

# What can carry visitors' details. In Workers trace events, the triggering
# event (for a request: its URL and headers) and uncaught exceptions; and the
# HTTP requests dataset, which is every visitor's request.
VISITOR_FIELDS = {"workers_trace_events": ("Event", "Exceptions")}
VISITOR_DATASETS = ("http_requests",)
VISITOR_ACCEPTED = "accepted"

# A job pointing anywhere else is never repointed to one of these kinds.
NEVER_REPOINTED_TO = ("datadog",)
# A new job does not send until a person has read it and run `resume`.
CREATED_ENABLED = False
# pause, resume and rekey act only on a job the file names.
ONLY_MANAGED = True
# What a rekey sends for its one job: the destination, and no other field.
REKEY_FIELDS = ("destination",)
# The keys live jobs hold are scrubbed from the output as soon as they are read.
SCRUB_LIVE_KEYS = True

JOB_KEYS = ("name", "dataset", "destination", "filter", "output_options",
            "filter_attack_traffic", "visitorDetails") + BATCH_FIELDS
DESTINATION_KEYS = ("kind", "host", "path", "params", "headers", "tokenEnv")

JOB_NAME = re.compile(r"^[A-Za-z0-9._-]{1,512}\Z")  # Cloudflare's own pattern for a job name
DATASET = re.compile(r"^[a-z][a-z0-9_]*\Z")
HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?\Z")
PATH = re.compile(r"^/[A-Za-z0-9._~/-]*\Z")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*\Z")
PARAM_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*\Z")
HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]*\Z")
ACCOUNT_ID = re.compile(r"^[0-9a-f]{32}\Z")


def headers(secrets):
    return {"Authorization": "Bearer " + secrets["api_token"]}


# --- reading the file -------------------------------------------------------

def _path(config):
    return os.path.join(config, *FILE.split("/"))


def _load(config):
    """The parsed, valid jobs file. Anything else is refused before a request."""
    findings = checks.Findings()
    validate(config, findings)
    if findings.items:
        raise Refusal("%s is not valid (%d finding(s)); run the validator; nothing was sent"
                      % (FILE, len(findings.items)))
    with open(_path(config), encoding="utf-8") as handle:
        return json.load(handle)


def _secret_name(variable):
    return "ingest token " + variable


# --- a destination, in the file's form and Cloudflare's ---------------------

def _public_params(destination):
    """Every parameter of the destination except the key, as Cloudflare holds them."""
    params = dict(destination.get("params") or {})
    for name, value in (destination.get("headers") or {}).items():
        params["header_" + name] = value
    return params


def destination_conf(destination, token):
    """The destination as Cloudflare takes it: one string, the key in it."""
    quote = lambda text: urllib.parse.quote(text, safe="")  # noqa: E731
    parts = ["%s=%s" % (quote(name), quote(value))
             for name, value in sorted(_public_params(destination).items())]
    key_param, before = KEY_PARAM[destination["kind"]]
    parts.append("%s=%s%s" % (key_param, quote(before), quote(token)))
    return "%s://%s%s?%s" % (destination["kind"], destination["host"], destination["path"],
                             "&".join(parts))


def _split_conf(conf):
    """A live destination_conf, taken apart, WITHOUT its write-only key."""
    parts = urllib.parse.urlsplit(conf if isinstance(conf, str) else "")
    kind = parts.scheme
    params = _without_key(kind, dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True)))
    return {"kind": kind, "host": parts.netloc, "path": parts.path, "params": params}


def _without_key(kind, params):
    """The parameters with the write-only one removed."""
    if kind in KEY_PARAM:
        params.pop(KEY_PARAM[kind][0], None)
    return params


def _live_keys(jobs):
    """The keys live jobs hold now, each whole and without what comes before it.

    Read for one purpose: so they can be scrubbed. A key on a live job may be
    in no variable (a job made by hand, or the old key at a rotation), and it
    works until it is revoked.
    """
    keys = []
    for job in jobs:
        conf = job.get("destination_conf")
        parts = urllib.parse.urlsplit(conf if isinstance(conf, str) else "")
        if parts.scheme in KEY_PARAM:
            key_param, before = KEY_PARAM[parts.scheme]
            for name, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
                if name == key_param and value.strip():
                    keys.append(value)
                    if before and value.startswith(before) and value[len(before):].strip():
                        keys.append(value[len(before):])
    return keys


def _scrub_also(keys):
    """From here on, everything printed is scrubbed of these as well.

    The engine's scrubber stays in place underneath; whoever put it there
    flushes and removes both when the command ends.
    """
    if keys and SCRUB_LIVE_KEYS:
        sys.stdout = engine.Scrubber(sys.stdout, keys)
        sys.stderr = engine.Scrubber(sys.stderr, keys)


def over_limit(existing, adding, limit):
    """True when adding these jobs would pass the account's jobs-per-dataset limit."""
    return existing + adding > limit


def _is_default(key, value):
    if key not in OUTPUT_DEFAULTS:
        return False
    default = OUTPUT_DEFAULTS[key]
    return isinstance(value, bool) == isinstance(default, bool) and value == default


def _output(options):
    """Output options with defaults and empty values left out."""
    if not isinstance(options, dict):
        return {}
    return {key: value for key, value in options.items()
            if value is not None and not _is_default(key, value)}


def _filter(value):
    """A filter as an object, whether it came as one or as Cloudflare's JSON text."""
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            return json.loads(value)
        except ValueError:
            return {"unreadable": True}
    return value or None


def _result(answer):
    """The result inside Cloudflare's envelope; an answer without success is an error."""
    if not isinstance(answer, dict) or answer.get("success") is not True:
        errors = answer.get("errors") if isinstance(answer, dict) else None
        detail = "; ".join(
            "%s %s" % (error.get("code", ""), engine.plain(error.get("message", ""))[:200])
            for error in errors or [] if isinstance(error, dict))
        raise ApiError("Cloudflare answered without success%s" % (": " + detail if detail else ""))
    return answer.get("result")


# --- the one kind -----------------------------------------------------------

class Jobs(Kind):
    name = "job"

    def __init__(self):
        self.action = None  # ("pause" | "resume" | "rekey", job name), set by main()
        self.unmanaged = 0
        self.paused = []
        self.created = 0
        self._ctx = None
        self._wanted = []
        self._limit = 0

    # what the files declare

    def desired(self, ctx):
        self._ctx = ctx
        data = _load(ctx.config)
        self._limit = data["jobsPerDataset"]
        self._wanted = data["jobs"]
        if self.action:
            self._wanted = [job for job in data["jobs"] if job["name"] == self.action[1]]
            if not self._wanted and not ONLY_MANAGED:
                self._wanted = [{"name": self.action[1]}]
            if not self._wanted:
                raise Refusal("%s is not a job in %s; %s changes only a job that file names"
                              % (engine.plain(self.action[1]), FILE, self.action[0]))
        return self._wanted

    # what exists

    def _jobs_path(self):
        account = self._ctx.secrets["account_id"]
        if not ACCOUNT_ID.match(account):
            raise Refusal("%s is not shaped like an account id; nothing was sent"
                          % BASE_SECRETS["account_id"])
        return "/accounts/%s/logpush/jobs" % account

    def live(self, api):
        found = _result(api.request("GET", self._jobs_path())) or []
        found = [job for job in found if isinstance(job, dict)]
        # Before anything more is printed or sent, in every mode.
        _scrub_also(_live_keys(found))
        if self.action:
            mine = [job for job in found if job.get("name") == self.action[1]]
            if not mine:
                raise Refusal("no live job is named %s; apply creates it, paused"
                              % engine.plain(self.action[1]))
            return mine
        by_name = {}
        for job in found:
            by_name.setdefault(job.get("name"), []).append(job)
        adding = {}
        for item in self._wanted:
            name = item["name"]
            same = by_name.get(name, [])
            if not same:
                adding[item["dataset"]] = adding.get(item["dataset"], 0) + 1
            if len(same) != 1:
                continue  # none: it will be created; several: the engine refuses
            if same[0].get("dataset") != item["dataset"]:
                raise Refusal(
                    "job %s exists on another dataset, and a job's dataset cannot be changed; "
                    "give the job in the file a new name so it is created new" % name)
            live_kind = _split_conf(same[0].get("destination_conf"))["kind"]
            wanted_kind = item["destination"]["kind"]
            if wanted_kind in NEVER_REPOINTED_TO and live_kind != wanted_kind:
                raise Refusal(
                    "job %s exists and points somewhere other than %s; such a job is created "
                    "new, never repointed: give it a new name in the file" % (name, wanted_kind))
        for dataset in sorted(adding):
            existing = sum(1 for job in found if job.get("dataset") == dataset)
            if over_limit(existing, adding[dataset], self._limit):
                raise Refusal(
                    "dataset %s already has %d job(s) and the file adds %d, over the limit of %d "
                    "that %s states for this account; nothing was sent. Record a job's settings "
                    "before freeing its slot, so it can be restored"
                    % (dataset, existing, adding[dataset], self._limit, FILE))
        declared = set(item["name"] for item in self._wanted)
        self.unmanaged = sum(1 for job in found if job.get("name") not in declared)
        self.paused = sorted(name for name in declared
                             if len(by_name.get(name, [])) == 1
                             and by_name[name][0].get("enabled") is not True)
        return found

    def live_name(self, obj):
        return obj.get("name") or "(no name, id %s)" % obj.get("id")

    # the comparison

    def body(self, item, ctx):
        if self.action:
            return {"enabled": self.action[0] == "resume"}
        destination = item["destination"]
        body = {
            "name": item["name"],
            "dataset": item["dataset"],
            "destination": {"kind": destination["kind"], "host": destination["host"],
                            "path": destination["path"], "params": _public_params(destination)},
            "output_options": _output(item["output_options"]),
        }
        if _filter(item.get("filter")) is not None:
            body["filter"] = _filter(item["filter"])
        if item.get("filter_attack_traffic") is True:
            body["filter_attack_traffic"] = True
        for field in BATCH_FIELDS:
            if field in item:
                body[field] = item[field]
        return body

    def comparable(self, obj):
        if self.action:
            return {"enabled": obj.get("enabled") is True}
        declared = next((item for item in self._wanted if item["name"] == obj.get("name")), {})
        have = {key: value for key, value in obj.items()
                if key not in ECHOED and key != "destination_conf"}
        have["destination"] = _split_conf(obj.get("destination_conf"))
        have["output_options"] = _output(have.get("output_options"))
        if _filter(have.get("filter")) is None:
            have.pop("filter", None)
        else:
            have["filter"] = _filter(have["filter"])
        if have.get("filter_attack_traffic") is not True:
            have.pop("filter_attack_traffic", None)
        for field in BATCH_FIELDS:
            if field not in declared:
                have.pop(field, None)
        return have

    # the writes

    def _item(self, name):
        return next(item for item in self._wanted if item["name"] == name)

    def _conf(self, item):
        variable = item["destination"]["tokenEnv"]
        token = self._ctx.secrets.get(_secret_name(variable))
        if not token:
            raise Refusal("%s was not read; run this through scripts/logpush-apply.sh" % variable)
        return destination_conf(item["destination"], token)

    def _sent(self, item, key):
        """One field of a job as Cloudflare takes it."""
        if key == "destination":
            return "destination_conf", self._conf(item)
        if key == "filter":
            value = _filter(item.get("filter"))
            return "filter", None if value is None else json.dumps(value, separators=(",", ":"))
        if key == "filter_attack_traffic":
            return key, item.get("filter_attack_traffic") is True
        return key, item.get(key)

    def create(self, api, body):
        item = self._item(body["name"])
        # Created paused: nothing is exported until a person runs `resume`.
        sent = {"name": item["name"], "dataset": item["dataset"],
                "enabled": CREATED_ENABLED}
        for key in body:
            if key not in ("name", "dataset"):
                field, value = self._sent(item, key)
                sent[field] = value
        made = _result(api.request("POST", self._jobs_path(), sent))
        self.created += 1
        return made

    def _job_path(self, obj):
        return "%s/%s" % (self._jobs_path(), urllib.parse.quote(str(obj.get("id")), safe=""))

    def rekey(self, api, obj, item):
        """Send this job's destination, composed with the key now in the environment."""
        wanted = {"kind": item["destination"]["kind"], "host": item["destination"]["host"],
                  "path": item["destination"]["path"],
                  "params": _public_params(item["destination"])}
        if engine.differences(wanted, _split_conf(obj.get("destination_conf"))):
            raise Refusal("job %s's live destination differs from %s in more than its key; "
                          "rekey changes the key only. Run plan, then apply; nothing was sent"
                          % (item["name"], FILE))
        sent = dict(self._sent(item, key) for key in REKEY_FIELDS)
        return _result(api.request("PUT", self._job_path(obj), sent))

    def update(self, api, obj, body):
        path = self._job_path(obj)
        if self.action:
            return _result(api.request("PUT", path, {"enabled": body["enabled"]}))
        item = self._item(body["name"])
        have = self.comparable(obj)
        sent = {}
        # Only what differs is sent, so the key travels only when the
        # destination itself changes. Neither "enabled" nor the name is sent.
        for key in sorted(set(body) | set(have)):
            if key in ("name", "dataset"):
                continue
            if engine.differences(body.get(key), have.get(key)) and key in JOB_KEYS:
                field, value = self._sent(item, key)
                sent[field] = value
        if not sent:
            raise Refusal("job %s differs only in a field these files do not hold; nothing "
                          "was sent for it" % item["name"])
        return _result(api.request("PUT", path, sent))


JOBS = Jobs()
KINDS = (JOBS,)


# --- the offline validator --------------------------------------------------

def _strings(mapping, pattern):
    return isinstance(mapping, dict) and all(
        isinstance(key, str) and pattern.match(key) and isinstance(value, str)
        for key, value in mapping.items())


def destination_problems(destination):
    """What is wrong with a job's destination, as messages. Empty when sound."""
    if not isinstance(destination, dict):
        return ["destination must be an object"]
    problems = []
    extra = sorted(set(destination) - set(DESTINATION_KEYS))
    if extra:
        problems.append("destination holds %s; it may hold only %s"
                        % (", ".join(engine.plain(key) for key in extra),
                           ", ".join(DESTINATION_KEYS)))
    if destination.get("kind") not in KEY_PARAM:
        problems.append("destination.kind must be one of %s" % ", ".join(sorted(KEY_PARAM)))
    if not isinstance(destination.get("host"), str) or not HOST.match(destination["host"]):
        problems.append("destination.host must be a host name alone: no scheme, no path, "
                        "no user or password")
    if not isinstance(destination.get("path"), str) or not PATH.match(destination["path"]):
        problems.append("destination.path must start with / and hold no query string")
    variable = destination.get("tokenEnv")
    if not isinstance(variable, str) or not ENV_NAME.match(variable) or variable in RESERVED_ENV:
        problems.append("destination.tokenEnv must name the environment variable that holds "
                        "the ingest token (capitals, digits, underscore; not one this tool uses)")
    params = destination.get("params", {})
    if not _strings(params, PARAM_NAME) or any(name.lower().startswith("header_") for name in params):
        problems.append("destination.params must map plain names to text, and none may start "
                        "with header_: a request header goes in destination.headers, and the "
                        "key comes from the environment only")
    request_headers = destination.get("headers", {})
    key_headers = tuple(param[len("header_"):].lower() for param, _before in KEY_PARAM.values())
    if not _strings(request_headers, HEADER_NAME) or any(
            name.lower() in key_headers for name in request_headers):
        problems.append("destination.headers must map header names to text, and may not set "
                        "the header that carries the key")
    return problems


def output_problems(options):
    if not isinstance(options, dict):
        return ["output_options must be an object"]
    problems = []
    fields = options.get("field_names")
    if (not isinstance(fields, list) or not fields
            or not all(isinstance(field, str) and field for field in fields)
            or len(set(fields)) != len(fields)):
        problems.append("output_options.field_names must list each field to send, once; "
                        "Cloudflare has no way to ask for all of them")
    if options.get("timestamp_format") not in TIMESTAMP_FORMATS:
        problems.append("output_options.timestamp_format must be stated, one of %s: the API "
                        "and the dashboard default to different formats"
                        % ", ".join(TIMESTAMP_FORMATS))
    return problems


def visitor_problems(job):
    """Fields or datasets that can carry visitors' details, unless the job accepts them."""
    if job.get("visitorDetails") == VISITOR_ACCEPTED:
        return []
    problems = []
    dataset = job.get("dataset")
    if dataset in VISITOR_DATASETS:
        problems.append("dataset %s is every visitor's request" % dataset)
    options = job.get("output_options") if isinstance(job.get("output_options"), dict) else {}
    fields = options.get("field_names") if isinstance(options.get("field_names"), list) else []
    for field in VISITOR_FIELDS.get(dataset, ()):
        if field in fields:
            problems.append("field %s can carry visitors' details" % field)
    return problems


def validate(config, findings):
    data = checks.load_json(_path(config), FILE, findings)
    if data is None:
        return
    if not isinstance(data, dict) or sorted(data) != ["jobs", "jobsPerDataset"]:
        findings.add("shape", FILE, "must be an object with jobsPerDataset and jobs, nothing else")
        return
    limit = data["jobsPerDataset"]
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        findings.add("shape", FILE, "jobsPerDataset must be the whole number of jobs this "
                                    "account may have on one dataset")
        return
    if not checks.named_objects(data["jobs"], FILE, findings):
        return
    checks.unique_names([job["name"] for job in data["jobs"]], FILE, findings)
    per_dataset = {}
    for job in data["jobs"]:
        name = job["name"]
        if not JOB_NAME.match(name):
            findings.add("job-name", FILE, "a job name holds letters, digits, dot, dash and "
                                           "underscore only (entry %d)" % data["jobs"].index(job))
            continue
        extra = sorted(set(job) - set(JOB_KEYS))
        if extra:
            findings.add("shape", FILE, "job %s holds %s; a job may hold only %s"
                         % (name, ", ".join(engine.plain(key) for key in extra), ", ".join(JOB_KEYS)))
        if not isinstance(job.get("dataset"), str) or not DATASET.match(job["dataset"]):
            findings.add("job-dataset", FILE, "job %s needs a dataset, written as Cloudflare "
                                              "writes it (for example workers_trace_events)" % name)
        else:
            per_dataset[job["dataset"]] = per_dataset.get(job["dataset"], 0) + 1
        for problem in destination_problems(job.get("destination")):
            findings.add("job-destination", FILE, "job %s: %s" % (name, problem))
        for problem in output_problems(job.get("output_options")):
            findings.add("job-output", FILE, "job %s: %s" % (name, problem))
        for problem in visitor_problems(job):
            findings.add("job-visitor-details", FILE,
                         "job %s: %s; leave it out, or state \"visitorDetails\": \"%s\" on the job"
                         % (name, problem, VISITOR_ACCEPTED))
        if "visitorDetails" in job and job["visitorDetails"] != VISITOR_ACCEPTED:
            findings.add("job-visitor-details", FILE,
                         "job %s: visitorDetails is either \"%s\" or absent" % (name, VISITOR_ACCEPTED))
        flt = job.get("filter")
        if "filter" in job and not (isinstance(flt, dict) and isinstance(flt.get("where"), dict)):
            findings.add("job-filter", FILE, "job %s: filter must be an object with a where key"
                         % name)
        if "filter_attack_traffic" in job and not isinstance(job["filter_attack_traffic"], bool):
            findings.add("shape", FILE, "job %s: filter_attack_traffic is true or false" % name)
        for field in BATCH_FIELDS:
            value = job.get(field, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                findings.add("shape", FILE, "job %s: %s must be a whole number" % (name, field))
    for dataset in sorted(per_dataset):
        if per_dataset[dataset] > limit:
            findings.add("job-limit", FILE, "%d jobs are declared on dataset %s; jobsPerDataset "
                                            "says this account may have %d"
                         % (per_dataset[dataset], dataset, limit))


# --- the command ------------------------------------------------------------

def _rekey(config, environ):
    """Send one managed job's destination with its current key. Prints one line.

    The secrets are read and the output scrubbed by the engine's own code, in
    the engine's order: nothing is written before the scrubber is in place.
    """
    stdout, stderr = sys.stdout, sys.stderr
    try:
        secrets = engine.read_secrets(sys.modules[__name__], environ)
    except Refusal as refusal:
        stderr.write("refused: %s\n" % refusal)
        return 2
    sys.stdout = engine.Scrubber(stdout, secrets.values())
    sys.stderr = engine.Scrubber(stderr, secrets.values())
    try:
        # The file is read, and a job it does not name refused, before any request.
        item = JOBS.desired(engine.Context(config, secrets, "apply"))[0]
        api = transport.Api(environ.get(URL_ENV) or DEFAULT_URL, headers(secrets))
        found = JOBS.live(api)  # from here the live jobs' keys are scrubbed too
        if len(found) != 1:
            raise Refusal("%d live job objects are named %s; the name is the identity, so "
                          "settle that by hand first" % (len(found), engine.plain(item["name"])))
        JOBS.rekey(api, found[0], item)
        # Fixed text and a name from the file only.
        print("rekeyed job %s" % item["name"])
        return 0
    except Refusal as refusal:
        sys.stderr.write("refused: %s\n" % refusal)
        return 2
    except ApiError as error:
        sys.stderr.write("error: %s\n" % error)
        return 1
    except Exception:  # anything unexpected still leaves through the scrubber
        sys.stderr.write(traceback.format_exc())
        return 1
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        sys.stdout, sys.stderr = stdout, stderr


def main(argv=None, environ=None):
    """plan and apply run the engine; pause and resume run it on one job's flag;
    rekey sends one job's destination itself."""
    global SECRETS
    environ = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description="Plan, apply, pause, resume or rekey Logpush jobs.")
    parser.add_argument("mode", choices=("plan", "apply", "pause", "resume", "rekey"))
    parser.add_argument("job", nargs="?")
    parser.add_argument("--config", default="./config")
    args = parser.parse_args(argv)
    one_job = args.mode in ("pause", "resume", "rekey")
    if one_job != (args.job is not None):
        sys.stderr.write("usage: (plan | apply | pause JOB | resume JOB | rekey JOB) "
                         "[--config DIR]\n")
        return 2

    SECRETS = dict(BASE_SECRETS)
    JOBS.action = (args.mode, args.job) if one_job else None
    # A create or a changed destination sends the key, so an apply wants every
    # job's ingest token and refuses if one is empty; a rekey wants its one
    # job's. The other modes send no key and ask for none; a token that is in
    # the environment anyway is still taken out of it and scrubbed from the output.
    try:
        for job in _load(args.config)["jobs"]:
            variable = job["destination"]["tokenEnv"]
            needed = args.mode == "apply" or (args.mode == "rekey" and job["name"] == args.job)
            if needed or environ.get(variable, "").strip():
                SECRETS[_secret_name(variable)] = variable
    except Refusal as refusal:
        sys.stderr.write("refused: %s\n" % refusal)
        return 2

    if args.mode == "rekey":
        return _rekey(args.config, environ)
    code = engine.main(["--backend", NAME, "plan" if args.mode == "plan" else "apply",
                        "--config", args.config], environ)
    if code != 0:
        return code
    # Counts, fixed text and names from the file only: nothing secret can be here.
    if one_job:
        if args.mode == "pause":
            print("paused: nothing is sent while a job is paused, and what was not sent is "
                  "not sent later. The job, its destination and the key it holds still exist.")
        else:
            print("resumed: the job sends from now on.")
        return 0
    if JOBS.unmanaged:
        print("%d unmanaged job(s) are not in %s: plan, apply, pause, resume and rekey will "
              "not touch them." % (JOBS.unmanaged, FILE))
    for name in JOBS.paused:
        print("paused    job %s (plan and apply leave it paused; resume starts it)" % name)
    if JOBS.created:
        print("%d job(s) were created paused: read them, then start each with resume JOB"
              % JOBS.created)
    return 0


if __name__ == "__main__":
    # Run through the importable module, so the engine, which imports
    # "backend_logpush" by name, sees the state main() sets here.
    import backend_logpush

    sys.exit(backend_logpush.main(sys.argv[1:]))
