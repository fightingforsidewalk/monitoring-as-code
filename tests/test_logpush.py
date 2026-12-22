"""Plan, apply, pause, resume and rekey against the simulated Cloudflare API.

Nothing here leaves this machine.
"""

import copy
import json
import re
import unittest

from helpers import ConfigCopy, object_lines
from helpers_logpush import (ACCOUNT, API_TOKEN, APPLY, AXIOM_JOB, AXIOM_KEY, DATADOG_JOB,
                             DATADOG_KEY, NEW_KEY, OTHER_KEY, SECRETS, run_backend, run_script)
from simulated_cloudflare import SimulatedCloudflare

import backend_logpush
import engine

FILE = "logpush/jobs.json"
JOBS_PATH = "/accounts/%s/logpush/jobs" % ACCOUNT
TRACE = "workers_trace_events"
LEFT = "(listed only; nothing is ever deleted)"
# The environment at a rotation: the rotated job's variable holds its new key.
INGEST_NEW = {"AXIOM_INGEST_TOKEN": NEW_KEY, "DATADOG_INGEST_KEY": DATADOG_KEY}


class WithSimulatedApi(unittest.TestCase):
    def setUp(self):
        self.server = SimulatedCloudflare(API_TOKEN, ACCOUNT)
        self.url = self.server.start()
        self.addCleanup(self.server.stop)

    def run_ok(self, *words, **kwargs):
        code, out = run_backend(self.url, *words, **kwargs)
        self.assertEqual(code, 0, out)
        return out

    def by_hand(self, name="made-by-hand", **fields):
        """A live job these files do not name."""
        job = {"name": name, "dataset": TRACE, "enabled": True,
               "destination_conf": "https://logs.example.invalid/in?header_Authorization=Bearer%20"
                                   + OTHER_KEY,
               "output_options": {"field_names": ["Outcome"], "timestamp_format": "unixnano"}}
        job.update(fields)
        return self.server.seed(**job)

    def writes(self):
        return self.server.sent("POST", "PUT")


# --- checks shared by a test and its negative control -----------------------

def check_no_secret_in_output(case, control=None):
    """Even when the API's own error repeats every secret, no output line holds one."""
    case.server.fail = ("POST", 400, "rejected %s for account %s: keys %s %s"
                        % (API_TOKEN, ACCOUNT, AXIOM_KEY, DATADOG_KEY))
    code, out = run_backend(case.url, "apply", control=control)
    case.assertEqual(code, 1, out)
    case.assertIn("HTTP 400", out)
    for line in out.splitlines():
        for secret in SECRETS:
            case.assertNotIn(secret, line, "a secret is in an output line")
    case.assertIn(engine.SCRUBBED, out)


def check_key_is_write_only(case, control=None):
    """A live job holding a different key is unchanged: the key is never compared."""
    case.run_ok("apply")
    for job in case.server.jobs:
        job["destination_conf"] = job["destination_conf"].replace(
            AXIOM_KEY, OTHER_KEY).replace(DATADOG_KEY, OTHER_KEY)
    code, out = run_backend(case.url, "plan", control=control)
    case.assertEqual(code, 0, out)
    moved = [line for line in object_lines(out) if not line.startswith("unchanged ")]
    case.assertEqual(moved, [], "a different key was read as a difference")
    case.assertNotIn(OTHER_KEY, out)


def check_idempotent(case, control=None):
    """After an apply and a resume, a second plan calls every job unchanged."""
    case.run_ok("apply")
    case.run_ok("resume", AXIOM_JOB)
    code, out = run_backend(case.url, "plan", control=control)
    case.assertEqual(code, 0, out)
    lines = object_lines(out)
    case.assertEqual(len(lines), 2, out)
    moved = [line for line in lines if not line.startswith("unchanged ")]
    case.assertEqual(moved, [], "second plan is not all unchanged")


def check_limit_stops_before_a_job_is_added(case, control=None):
    """Three jobs live, a limit of four, two to add: refused, and nothing is written."""
    for index in range(3):
        case.by_hand("made-by-hand-%d" % index)
    code, out = run_backend(case.url, "apply", control=control)
    case.assertEqual(case.writes(), [], "a job was added past the limit")
    case.assertEqual(code, 2, out)
    case.assertIn("over the limit of 4", out)


def check_never_repointed_to_datadog(case, control=None):
    """A job of the Datadog job's name that points elsewhere is not repointed."""
    case.by_hand(DATADOG_JOB)
    before = copy.deepcopy(case.server.job(DATADOG_JOB))
    code, out = run_backend(case.url, "apply", control=control)
    case.assertEqual(case.server.job(DATADOG_JOB), before, "the job was repointed")
    case.assertEqual(code, 2, out)
    case.assertIn("never repointed", out)
    case.assertEqual(case.writes(), [])


def check_created_paused(case, control=None):
    code, out = run_backend(case.url, "apply", control=control)
    case.assertEqual(code, 0, out)
    case.assertEqual([job["enabled"] for job in case.server.jobs], [False, False],
                     "a new job was created sending")
    case.assertIn("2 job(s) were created paused", out)


def check_pause_refuses_an_unmanaged_job(case, control=None):
    """pause names a live job the file does not: refused, and the job is as it was."""
    case.by_hand()
    before = copy.deepcopy(case.server.jobs)
    code, out = run_backend(case.url, "pause", "made-by-hand", control=control)
    case.assertEqual(case.server.jobs, before, "an unmanaged job was changed")
    case.assertEqual(code, 2, out)
    case.assertIn("is not a job in " + FILE, out)
    case.assertEqual(case.server.requests, [], "a request was sent for an unmanaged job")


def check_invalid_file_is_refused(case, control=None):
    """A file the validator fails is refused by the command itself, before any request."""
    with ConfigCopy() as config:
        config.change(FILE, lambda d: d["jobs"][0]["output_options"]["field_names"].append("Event"))
        code, out = run_backend(case.url, "apply", config=config.path, control=control)
    case.assertEqual(case.server.requests, [], "an invalid file reached the API")
    case.assertEqual(code, 2, out)
    case.assertIn("is not valid", out)


def check_account_id_shape(case, control=None):
    """An account id that is not shaped like one never goes into a path."""
    code, out = run_backend(case.url, "plan", account="x/../../zones/y", control=control)
    case.assertEqual(case.server.requests, [], "a request was sent")
    case.assertEqual(code, 2, out)
    case.assertIn("not shaped like an account id", out)


def check_empty_ingest_token_is_refused(case, control=None):
    """An apply with one job's ingest token missing sends nothing at all."""
    code, out = run_backend(case.url, "apply", control=control,
                            ingest={"AXIOM_INGEST_TOKEN": AXIOM_KEY})
    case.assertEqual(case.server.requests, [], "a request was sent without the token")
    case.assertEqual(code, 2, out)
    case.assertIn("DATADOG_INGEST_KEY is empty; nothing was sent", out)


def check_rekey_sends_only_the_destination(case, control=None):
    """One request, to the named job, holding its destination with the new key and no more."""
    case.run_ok("apply")
    case.run_ok("resume", AXIOM_JOB)
    before = copy.deepcopy(case.server.jobs)
    start = len(case.server.requests)
    code, out = run_backend(case.url, "rekey", AXIOM_JOB, control=control,
                            ingest={"AXIOM_INGEST_TOKEN": NEW_KEY})
    case.assertEqual(code, 0, out)
    sent = case.server.requests[start:]
    job_path = "%s/%d" % (JOBS_PATH, case.server.job(AXIOM_JOB)["id"])
    case.assertEqual([(r["method"], r["path"]) for r in sent],
                     [("GET", JOBS_PATH), ("PUT", job_path)])
    case.assertEqual(sorted(sent[1]["body"]), ["destination_conf"],
                     "a rekey sent more than the destination")
    case.assertEqual(
        sent[1]["body"]["destination_conf"],
        "https://api.axiom.co/v1/datasets/service-logs/ingest"
        "?header_Content-Type=application%2Fx-ndjson&timestamp-field=EventTimestampMs"
        "&header_Authorization=Bearer%20" + NEW_KEY)
    # Afterwards the job differs in its key and in nothing else; the other job not at all.
    wanted = copy.deepcopy(before)
    wanted[0]["destination_conf"] = wanted[0]["destination_conf"].replace(AXIOM_KEY, NEW_KEY)
    case.assertEqual(case.server.jobs, wanted)
    case.assertEqual(out, "rekeyed job %s\n" % AXIOM_JOB)


def check_rekey_refuses_an_empty_key(case, control=None):
    """A rekey with nothing in the job's variable sends no request at all."""
    case.run_ok("apply")
    before = copy.deepcopy(case.server.jobs)
    start = len(case.server.requests)
    code, out = run_backend(case.url, "rekey", AXIOM_JOB, control=control,
                            ingest={"DATADOG_INGEST_KEY": DATADOG_KEY})
    case.assertEqual(case.server.requests[start:], [], "a request was sent without the key")
    case.assertEqual(code, 2, out)
    case.assertIn("AXIOM_INGEST_TOKEN is empty; nothing was sent", out)
    case.assertEqual(case.server.jobs, before)


def check_rekey_refuses_an_unmanaged_job(case, control=None):
    """rekey names a live job the file does not: refused before any request."""
    case.by_hand()
    before = copy.deepcopy(case.server.jobs)
    code, out = run_backend(case.url, "rekey", "made-by-hand", control=control,
                            ingest=dict(INGEST_NEW))
    case.assertEqual(case.server.requests, [], "a request was sent for an unmanaged job")
    case.assertEqual(case.server.jobs, before, "an unmanaged job was changed")
    case.assertEqual(code, 2, out)
    case.assertIn("is not a job in %s; rekey changes only a job that file names" % FILE, out)


def check_no_secret_in_rekey_output(case, control=None):
    """Cloudflare refuses the rekey and repeats every secret: none is printed, nothing changes."""
    case.run_ok("apply")
    before = copy.deepcopy(case.server.jobs)
    case.server.fail = ("PUT", 400, "rejected %s for account %s: keys %s %s %s"
                        % (API_TOKEN, ACCOUNT, AXIOM_KEY, DATADOG_KEY, NEW_KEY))
    code, out = run_backend(case.url, "rekey", AXIOM_JOB, control=control,
                            ingest=dict(INGEST_NEW))
    case.assertEqual(code, 1, out)
    case.assertIn("HTTP 400", out)
    for line in out.splitlines():
        for secret in SECRETS + (NEW_KEY,):
            case.assertNotIn(secret, line, "a secret is in an output line")
    case.assertIn(engine.SCRUBBED, out)
    case.assertNotIn("rekeyed", out)
    case.assertEqual(case.server.jobs, before, "a refused rekey changed a job")


def check_live_key_is_scrubbed(case, mode, control=None):
    """A key a live job holds, in no variable, is not printed: not when the API's
    error repeats it, and not when it turns up in a name a plan lists."""
    if mode == "plan":
        # A plan sends nothing after the listing, so the key comes back in a name.
        case.by_hand(name=OTHER_KEY)
        code, out = run_backend(case.url, "plan", control=control)
        case.assertEqual(code, 0, out)
        case.assertIn("unmanaged job %s %s" % (engine.SCRUBBED, LEFT), out)
    else:
        words, method = {"apply": (("apply",), "POST"),
                         "resume": (("resume", AXIOM_JOB), "PUT"),
                         "pause": (("pause", AXIOM_JOB), "PUT")}[mode]
        if mode != "apply":
            case.run_ok("apply")
        if mode == "pause":
            case.run_ok("resume", AXIOM_JOB)
        held = case.by_hand()["destination_conf"]
        case.server.fail = (method, 400, "rejected; another job holds %s in %s"
                            % (OTHER_KEY, held))
        code, out = run_backend(case.url, *words, control=control)
        case.assertEqual(code, 1, out)
        case.assertIn("HTTP 400", out)
        case.assertIn(engine.SCRUBBED, out)
    case.assertNotIn(OTHER_KEY, out, "a key a live job holds was printed")


# --- plan and apply ---------------------------------------------------------

class PlanAndApply(WithSimulatedApi):
    def test_first_plan_lists_every_job_as_create_and_sends_nothing(self):
        out = self.run_ok("plan")
        self.assertEqual(object_lines(out), ["create    job " + AXIOM_JOB,
                                             "create    job " + DATADOG_JOB])
        self.assertIn("plan: 2 create, 0 update, 0 unchanged, 0 unmanaged", out)
        self.assertEqual(self.server.sent("GET"), ["GET " + JOBS_PATH])
        self.assertEqual(self.writes(), [])

    def test_a_plan_needs_no_ingest_token(self):
        self.run_ok("plan", ingest={})

    def test_apply_creates_each_job_and_prints_ids_and_names_only(self):
        out = self.run_ok("apply")
        self.assertEqual(self.writes(), ["POST " + JOBS_PATH] * 2)
        ids = [job["id"] for job in self.server.jobs]
        self.assertEqual(object_lines(out), ["created   job %s id=%d" % (AXIOM_JOB, ids[0]),
                                             "created   job %s id=%d" % (DATADOG_JOB, ids[1])])
        self.assertIn("apply: 2 created, 0 updated, 0 unchanged, 0 unmanaged", out)

    def test_a_new_job_is_created_paused(self):
        check_created_paused(self)

    def test_the_destination_is_composed_with_the_key_from_the_environment(self):
        self.run_ok("apply")
        axiom, datadog = self.server.bodies("POST")
        self.assertEqual(
            axiom["destination_conf"],
            "https://api.axiom.co/v1/datasets/service-logs/ingest"
            "?header_Content-Type=application%2Fx-ndjson&timestamp-field=EventTimestampMs"
            "&header_Authorization=Bearer%20" + AXIOM_KEY)
        self.assertEqual(
            datadog["destination_conf"],
            "datadog://http-intake.logs.datadoghq.com/api/v2/logs"
            "?ddsource=cloudflare&ddtags=env%3Aexample&host=workers&service=service-a"
            "&header_DD-API-KEY=" + DATADOG_KEY)
        self.assertEqual(axiom["dataset"], TRACE)
        self.assertEqual(json.loads(axiom["filter"]),
                         {"where": {"key": "ScriptName", "operator": "eq", "value": "service-a"}})
        self.assertEqual(axiom["output_options"]["timestamp_format"], "rfc3339")

    def test_a_key_with_url_syntax_in_it_stays_inside_its_parameter(self):
        made = backend_logpush.destination_conf(
            {"kind": "https", "host": "logs.example.invalid", "path": "/in",
             "params": {"tag": "a&b=c"}}, "key&x=1 #?/%")
        self.assertEqual(made, "https://logs.example.invalid/in?tag=a%26b%3Dc"
                               "&header_Authorization=Bearer%20key%26x%3D1%20%23%3F%2F%25")

    def test_each_key_goes_only_to_its_own_job(self):
        self.run_ok("apply")
        axiom, datadog = self.server.bodies("POST")
        self.assertNotIn(DATADOG_KEY, json.dumps(axiom))
        self.assertNotIn(AXIOM_KEY, json.dumps(datadog))
        for body in (axiom, datadog):
            self.assertNotIn(API_TOKEN, json.dumps(body))

    def test_creating_a_job_validates_its_destination_once(self):
        self.run_ok("apply")
        self.run_ok("apply")
        self.assertEqual(len(self.server.validations), 2)

    def test_idempotence_second_plan_is_all_unchanged(self):
        check_idempotent(self)

    def test_second_apply_writes_nothing(self):
        self.run_ok("apply")
        before = len(self.writes())
        out = self.run_ok("apply")
        self.assertEqual(len(self.writes()), before)
        self.assertIn("apply: 0 created, 0 updated, 2 unchanged, 0 unmanaged", out)

    def test_a_changed_field_list_is_planned_by_name_and_sent_alone(self):
        self.run_ok("apply")
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][0]["output_options"]["field_names"].remove(
                "ScriptVersion"))
            out = self.run_ok("plan", config=config.path)
            self.assertIn("update    job %s: output_options.field_names" % AXIOM_JOB, out)
            self.run_ok("apply", config=config.path)
            sent = self.server.bodies("PUT")
            self.assertEqual(len(sent), 1)
            self.assertEqual(sorted(sent[0]), ["output_options"])
            self.assertEqual(sent[0]["output_options"]["timestamp_format"], "rfc3339")
            self.assertEqual(self.server.sent("PUT"),
                             ["PUT %s/%d" % (JOBS_PATH, self.server.job(AXIOM_JOB)["id"])])
            out = self.run_ok("plan", config=config.path)
            self.assertIn("unchanged job " + AXIOM_JOB, out)

    def test_a_changed_destination_is_sent_with_the_key(self):
        self.run_ok("apply")
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][1]["destination"]["params"].update(
                service="service-b"))
            out = self.run_ok("plan", config=config.path)
            self.assertIn("update    job %s: destination.params.service" % DATADOG_JOB, out)
            self.assertNotIn("service-b", out)
            self.run_ok("apply", config=config.path)
        sent = self.server.bodies("PUT")
        self.assertEqual([sorted(body) for body in sent], [["destination_conf"]])
        self.assertIn("service=service-b", sent[0]["destination_conf"])
        self.assertTrue(sent[0]["destination_conf"].endswith("header_DD-API-KEY=" + DATADOG_KEY))

    def test_a_filter_removed_from_the_file_is_cleared(self):
        self.run_ok("apply")
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][0].pop("filter"))
            out = self.run_ok("plan", config=config.path)
            self.assertIn("update    job %s: filter" % AXIOM_JOB, out)
            self.run_ok("apply", config=config.path)
            self.assertEqual(self.server.bodies("PUT"), [{"filter": None}])
            self.assertIn("unchanged job " + AXIOM_JOB, self.run_ok("plan", config=config.path))

    def test_a_filter_is_compared_as_data_not_as_text(self):
        self.run_ok("apply")
        job = self.server.job(AXIOM_JOB)
        job["filter"] = json.dumps(json.loads(job["filter"]), indent=3, sort_keys=True)
        self.assertIn("unchanged job " + AXIOM_JOB, self.run_ok("plan"))

    def test_documented_output_defaults_are_not_differences(self):
        self.run_ok("apply")
        self.server.job(AXIOM_JOB)["output_options"].update(
            {"output_type": "ndjson", "sample_rate": 1, "CVE-2021-44228": False,
             "record_prefix": "{", "record_suffix": "}\n", "field_delimiter": ",",
             "batch_prefix": "", "record_template": None})
        self.assertIn("unchanged job " + AXIOM_JOB, self.run_ok("plan"))

    def test_an_output_option_off_its_default_is_a_difference(self):
        self.run_ok("apply")
        self.server.job(AXIOM_JOB)["output_options"]["sample_rate"] = 0.5
        self.assertIn("update    job %s: output_options.sample_rate" % AXIOM_JOB,
                      self.run_ok("plan"))

    def test_batch_settings_are_compared_only_when_the_file_states_them(self):
        self.run_ok("apply")
        self.server.job(AXIOM_JOB)["max_upload_records"] = 1000
        self.assertIn("unchanged job " + AXIOM_JOB, self.run_ok("plan"))
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][0].update(max_upload_records=5000))
            self.assertIn("update    job %s: max_upload_records" % AXIOM_JOB,
                          self.run_ok("plan", config=config.path))

    def test_cloudflares_own_fields_are_ignored(self):
        self.run_ok("apply")
        for job in self.server.jobs:
            job.update(last_complete="2026-02-02T00:00:00Z", last_error="2026-02-01T00:00:00Z",
                       error_message="upload failed once", destination_name="a label",
                       frequency="high", logpull_options=None)
        moved = [line for line in object_lines(self.run_ok("plan"))
                 if not line.startswith("unchanged ")]
        self.assertEqual(moved, [])

    def test_only_those_fields_are_ignored(self):
        self.run_ok("apply")
        self.server.job(AXIOM_JOB)["something_new"] = "set by hand"
        out = self.run_ok("plan")
        self.assertIn("update    job %s: something_new" % AXIOM_JOB, out)
        self.assertNotIn("set by hand", out)
        code, out = run_backend(self.url, "apply")
        self.assertEqual(code, 2, out)
        self.assertIn("differs only in a field these files do not hold", out)
        self.assertEqual(self.server.sent("PUT"), [])

    def test_a_failed_answer_inside_a_200_is_an_error(self):
        self.server._ok = lambda result: (200, {"success": False, "errors": [
            {"code": 1004, "message": "not allowed"}], "messages": [], "result": None})
        code, out = run_backend(self.url, "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("Cloudflare answered without success: 1004 not allowed", out)


# --- what is never touched --------------------------------------------------

class LeftAlone(WithSimulatedApi):
    def test_unmanaged_jobs_are_listed_and_the_plan_says_they_are_not_touched(self):
        self.by_hand()
        self.by_hand(name=None)
        out = self.run_ok("plan")
        self.assertIn("unmanaged job made-by-hand " + LEFT, out)
        self.assertIn("unmanaged job (no name, id %d) %s" % (self.server.jobs[1]["id"], LEFT), out)
        self.assertIn("2 unmanaged job(s) are not in %s: plan, apply, pause, resume and rekey "
                      "will not touch them." % FILE, out)

    def test_an_apply_leaves_unmanaged_jobs_exactly_as_they_were(self):
        self.by_hand()
        before = copy.deepcopy(self.server.jobs[0])
        self.run_ok("apply")
        self.run_ok("resume", AXIOM_JOB)
        self.run_ok("pause", AXIOM_JOB)
        self.assertEqual(self.server.jobs[0], before)
        self.assertEqual(self.server.sent("PUT"),
                         ["PUT %s/%d" % (JOBS_PATH, self.server.job(AXIOM_JOB)["id"])] * 2)

    def test_the_key_of_an_unmanaged_job_is_never_printed(self):
        self.by_hand()
        for words in (("plan",), ("apply",)):
            self.assertNotIn(OTHER_KEY, self.run_ok(*words))

    def test_nothing_is_ever_deleted(self):
        self.by_hand()
        self.run_ok("apply")
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"].pop())  # the file stops naming a job
            out = self.run_ok("apply", config=config.path)
            self.assertIn("unmanaged job %s %s" % (DATADOG_JOB, LEFT), out)
            self.run_ok("resume", AXIOM_JOB, config=config.path)
            self.run_ok("pause", AXIOM_JOB, config=config.path)
        self.assertEqual(len(self.server.jobs), 3)
        self.assertEqual(self.server.sent("DELETE", "PATCH"), [])
        self.assertEqual(set(r["method"] for r in self.server.requests), {"GET", "POST", "PUT"})

    def test_the_simulated_api_has_no_delete(self):
        status, answer = self.server.handle("DELETE", JOBS_PATH + "/101", None,
                                            "Bearer " + API_TOKEN)
        self.assertEqual((status, answer["success"]), (405, False))

    def test_the_key_is_write_only(self):
        check_key_is_write_only(self)

    def test_a_changed_host_is_named_and_no_value_is_printed(self):
        self.run_ok("apply")
        job = self.server.job(AXIOM_JOB)
        job["destination_conf"] = job["destination_conf"].replace(
            "api.axiom.co", "elsewhere.example.invalid").replace(AXIOM_KEY, OTHER_KEY)
        out = self.run_ok("plan")
        self.assertIn("update    job %s: destination.host" % AXIOM_JOB, out)
        self.assertNotIn("elsewhere", out)
        self.assertNotIn(OTHER_KEY, out)

    def test_a_datadog_job_is_never_repointed(self):
        check_never_repointed_to_datadog(self)

    def test_a_jobs_dataset_is_never_changed(self):
        self.by_hand(AXIOM_JOB, dataset="http_requests")
        code, out = run_backend(self.url, "apply")
        self.assertEqual(code, 2, out)
        self.assertIn("a job's dataset cannot be changed", out)
        self.assertEqual(self.writes(), [])

    def test_two_live_jobs_with_one_managed_name_are_refused(self):
        self.by_hand(AXIOM_JOB)
        self.by_hand(AXIOM_JOB)
        code, out = run_backend(self.url, "plan")
        self.assertEqual(code, 2, out)
        self.assertIn("2 live job objects are named " + AXIOM_JOB, out)

    def test_the_limit_is_checked_before_a_job_is_added(self):
        check_limit_stops_before_a_job_is_added(self)

    def test_the_limit_counts_every_job_on_the_dataset_and_no_other(self):
        self.by_hand("one")
        self.by_hand("two")
        for index in range(5):
            self.by_hand("other-%d" % index, dataset="http_requests")
        self.run_ok("apply")  # two live and two added, at the limit of four
        self.assertEqual(len(self.server.jobs), 9)

    def test_a_plan_is_refused_over_the_limit_too(self):
        for index in range(3):
            self.by_hand("made-by-hand-%d" % index)
        code, out = run_backend(self.url, "plan")
        self.assertEqual(code, 2, out)
        self.assertIn("Record a job's settings before freeing its slot", out)


# --- pause and resume -------------------------------------------------------

class PauseAndResume(WithSimulatedApi):
    def test_resume_then_pause_change_the_one_flag_and_nothing_else(self):
        self.run_ok("apply")
        before = copy.deepcopy(self.server.job(AXIOM_JOB))
        path = "PUT %s/%d" % (JOBS_PATH, before["id"])

        out = self.run_ok("resume", AXIOM_JOB)
        self.assertIn("updated   job %s id=%d" % (AXIOM_JOB, before["id"]), out)
        self.assertIn("resumed: the job sends from now on.", out)
        self.assertEqual(self.server.job(AXIOM_JOB), dict(before, enabled=True))

        out = self.run_ok("pause", AXIOM_JOB)
        self.assertIn("paused: nothing is sent while a job is paused", out)
        self.assertIn("still exist", out)
        self.assertEqual(self.server.job(AXIOM_JOB), before)

        self.assertEqual(self.server.sent("PUT"), [path, path])
        self.assertEqual(self.server.bodies("PUT"), [{"enabled": True}, {"enabled": False}])
        self.assertFalse(self.server.job(DATADOG_JOB)["enabled"])

    def test_pause_and_resume_read_no_ingest_token(self):
        self.run_ok("apply")
        self.run_ok("resume", DATADOG_JOB, ingest={})
        self.run_ok("pause", DATADOG_JOB, ingest={})

    def test_pausing_a_paused_job_sends_nothing(self):
        self.run_ok("apply")
        out = self.run_ok("pause", AXIOM_JOB)
        self.assertIn("unchanged job " + AXIOM_JOB, out)
        self.assertEqual(self.server.sent("PUT"), [])

    def test_plan_and_apply_never_change_whether_a_job_sends(self):
        self.run_ok("apply")
        self.run_ok("resume", AXIOM_JOB)
        with ConfigCopy() as config:
            config.change(FILE, lambda d: [job["output_options"]["field_names"].remove("Entrypoint")
                                           for job in d["jobs"]])
            self.run_ok("apply", config=config.path)
        self.assertTrue(self.server.job(AXIOM_JOB)["enabled"])
        self.assertFalse(self.server.job(DATADOG_JOB)["enabled"])
        for body in self.server.bodies("PUT")[1:]:
            self.assertNotIn("enabled", body)

    def test_a_plan_names_the_managed_jobs_that_are_paused(self):
        self.run_ok("apply")
        self.run_ok("resume", AXIOM_JOB)
        out = self.run_ok("plan")
        self.assertIn("paused    job %s (plan and apply leave it paused; resume starts it)"
                      % DATADOG_JOB, out)
        self.assertNotIn("paused    job " + AXIOM_JOB, out)

    def test_pause_refuses_a_job_the_file_does_not_name(self):
        check_pause_refuses_an_unmanaged_job(self)

    def test_pause_refuses_a_managed_job_that_does_not_exist_yet(self):
        code, out = run_backend(self.url, "pause", AXIOM_JOB)
        self.assertEqual(code, 2, out)
        self.assertIn("no live job is named %s; apply creates it, paused" % AXIOM_JOB, out)
        self.assertEqual(self.writes(), [])

    def test_pause_and_resume_need_exactly_one_job(self):
        for words in (("pause",), ("resume",), ("plan", AXIOM_JOB), ("apply", AXIOM_JOB)):
            code, out = run_backend(self.url, *words)
            self.assertEqual(code, 2, out)
        self.assertEqual(self.server.requests, [])


# --- rekey ------------------------------------------------------------------

class Rekey(WithSimulatedApi):
    def rekey_refused(self, *words, **kwargs):
        """The words are refused with exit 2 and not one request; the output is returned."""
        before = copy.deepcopy(self.server.jobs)
        start = len(self.server.requests)
        code, out = run_backend(self.url, *words, **kwargs)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.server.requests[start:], [], "a request was sent")
        self.assertEqual(self.server.jobs, before)
        return out

    def test_rekey_sends_one_request_holding_only_the_destination_with_the_new_key(self):
        check_rekey_sends_only_the_destination(self)

    def test_a_plan_after_a_rekey_is_all_unchanged(self):
        self.run_ok("apply")
        self.run_ok("rekey", AXIOM_JOB, ingest=dict(INGEST_NEW))
        out = self.run_ok("plan", ingest=dict(INGEST_NEW))
        self.assertEqual(object_lines(out), ["unchanged job " + AXIOM_JOB,
                                             "unchanged job " + DATADOG_JOB])
        self.assertNotIn(NEW_KEY, out)

    def test_rekey_leaves_whether_the_job_sends_as_it_was(self):
        self.run_ok("apply")
        self.run_ok("rekey", DATADOG_JOB)
        self.assertFalse(self.server.job(DATADOG_JOB)["enabled"])
        self.run_ok("resume", DATADOG_JOB)
        self.run_ok("rekey", DATADOG_JOB)
        self.assertTrue(self.server.job(DATADOG_JOB)["enabled"])

    def test_rekey_puts_each_kind_of_key_in_its_own_parameter(self):
        self.run_ok("apply")
        self.run_ok("rekey", DATADOG_JOB,
                    ingest={"AXIOM_INGEST_TOKEN": AXIOM_KEY, "DATADOG_INGEST_KEY": NEW_KEY})
        sent = self.server.bodies("PUT")
        self.assertEqual([sorted(body) for body in sent], [["destination_conf"]])
        self.assertTrue(sent[0]["destination_conf"].endswith("&header_DD-API-KEY=" + NEW_KEY))
        self.assertNotIn(AXIOM_KEY, json.dumps(sent))
        self.assertNotIn(API_TOKEN, json.dumps(sent))

    def test_rekey_reads_only_its_own_jobs_key(self):
        self.run_ok("apply")
        self.assertEqual(self.run_ok("rekey", AXIOM_JOB, ingest={"AXIOM_INGEST_TOKEN": NEW_KEY}),
                         "rekeyed job %s\n" % AXIOM_JOB)

    def test_rekey_refuses_an_empty_key(self):
        check_rekey_refuses_an_empty_key(self)

    def test_rekey_refuses_a_key_of_only_spaces(self):
        self.run_ok("apply")
        out = self.rekey_refused("rekey", AXIOM_JOB, ingest={"AXIOM_INGEST_TOKEN": "  "})
        self.assertIn("AXIOM_INGEST_TOKEN is empty; nothing was sent", out)

    def test_rekey_refuses_a_job_the_file_does_not_name(self):
        check_rekey_refuses_an_unmanaged_job(self)

    def test_rekey_refuses_an_unknown_name(self):
        self.run_ok("apply")
        out = self.rekey_refused("rekey", "no-such-job")
        self.assertIn("no-such-job is not a job in " + FILE, out)

    def test_rekey_needs_exactly_one_job(self):
        self.run_ok("apply")
        self.rekey_refused("rekey")
        self.rekey_refused("rekey", AXIOM_JOB, DATADOG_JOB)

    def test_the_script_refuses_rekey_with_no_name_or_two(self):
        for words in (("rekey",), ("rekey", AXIOM_JOB, DATADOG_JOB), ("rekey", "--config")):
            code, out = run_script(self.url, *words)
            self.assertEqual(code, 2, out)
            self.assertIn("usage: logpush-apply.sh", out)
            self.assertNotIn("API token", out, "the token was asked for before the refusal")
        self.assertEqual(self.server.requests, [])

    def test_rekey_refuses_a_managed_job_that_does_not_exist_yet(self):
        code, out = run_backend(self.url, "rekey", AXIOM_JOB)
        self.assertEqual(code, 2, out)
        self.assertIn("no live job is named %s; apply creates it, paused" % AXIOM_JOB, out)
        self.assertEqual(self.writes(), [])

    def test_rekey_refuses_two_live_jobs_of_the_name(self):
        self.by_hand(AXIOM_JOB)
        self.by_hand(AXIOM_JOB)
        code, out = run_backend(self.url, "rekey", AXIOM_JOB)
        self.assertEqual(code, 2, out)
        self.assertIn("2 live job objects are named " + AXIOM_JOB, out)
        self.assertEqual(self.writes(), [])

    def test_rekey_refuses_a_live_destination_that_differs_in_more_than_its_key(self):
        self.run_ok("apply")
        job = self.server.job(AXIOM_JOB)
        job["destination_conf"] = job["destination_conf"].replace(
            "api.axiom.co", "elsewhere.example.invalid")
        before = copy.deepcopy(self.server.jobs)
        code, out = run_backend(self.url, "rekey", AXIOM_JOB, ingest=dict(INGEST_NEW))
        self.assertEqual(code, 2, out)
        self.assertIn("differs from %s in more than its key" % FILE, out)
        self.assertNotIn("elsewhere", out)
        self.assertEqual(self.server.sent("PUT"), [])
        self.assertEqual(self.server.jobs, before)

    def test_rekey_refuses_without_the_api_token_or_the_account_id(self):
        self.run_ok("apply")
        for kwargs, variable in (({"token": ""}, "CLOUDFLARE_API_TOKEN"),
                                 ({"account": ""}, "CLOUDFLARE_ACCOUNT_ID")):
            out = self.rekey_refused("rekey", AXIOM_JOB, **kwargs)
            self.assertIn("%s is empty; nothing was sent" % variable, out)

    def test_a_rekey_cloudflare_refuses_is_reported_scrubbed_and_changes_nothing(self):
        check_no_secret_in_rekey_output(self)

    def test_the_script_runs_rekey_with_the_token_typed_and_prints_no_secret(self):
        run_script(self.url, "apply")
        code, out = run_script(self.url, "rekey", AXIOM_JOB, ingest=dict(INGEST_NEW))
        self.assertEqual(code, 0, out)
        self.assertIn("rekeyed job " + AXIOM_JOB, out)
        self.assertTrue(self.server.job(AXIOM_JOB)["destination_conf"].endswith(
            "Bearer%20" + NEW_KEY))
        for secret in SECRETS + (NEW_KEY,):
            self.assertNotIn(secret, out)

    def test_the_script_refuses_rekey_when_the_key_is_empty(self):
        run_script(self.url, "apply")
        start = len(self.server.requests)
        code, out = run_script(self.url, "rekey", AXIOM_JOB,
                               ingest={"DATADOG_INGEST_KEY": DATADOG_KEY})
        self.assertEqual(code, 2, out)
        self.assertIn("AXIOM_INGEST_TOKEN is empty; nothing was sent", out)
        self.assertEqual(self.server.requests[start:], [])


# --- secrets ----------------------------------------------------------------

class Secrets(WithSimulatedApi):
    def test_a_plan_scrubs_a_live_key_that_is_in_no_variable(self):
        check_live_key_is_scrubbed(self, "plan")

    def test_an_apply_scrubs_a_live_key_the_api_repeats(self):
        check_live_key_is_scrubbed(self, "apply")

    def test_a_pause_scrubs_a_live_key_the_api_repeats(self):
        check_live_key_is_scrubbed(self, "pause")

    def test_a_resume_scrubs_a_live_key_the_api_repeats(self):
        check_live_key_is_scrubbed(self, "resume")

    def test_refuses_when_an_ingest_token_is_empty(self):
        check_empty_ingest_token_is_refused(self)

    def test_refuses_when_an_ingest_token_is_only_spaces(self):
        code, out = run_backend(self.url, "apply",
                                ingest={"AXIOM_INGEST_TOKEN": "  ", "DATADOG_INGEST_KEY": DATADOG_KEY})
        self.assertEqual(code, 2, out)
        self.assertIn("AXIOM_INGEST_TOKEN is empty; nothing was sent", out)
        self.assertEqual(self.server.requests, [])

    def test_refuses_without_the_api_token_or_the_account_id(self):
        for kwargs, variable in (({"token": ""}, "CLOUDFLARE_API_TOKEN"),
                                 ({"account": ""}, "CLOUDFLARE_ACCOUNT_ID")):
            for words in (("plan",), ("apply",), ("pause", AXIOM_JOB), ("resume", AXIOM_JOB)):
                code, out = run_backend(self.url, *words, **kwargs)
                self.assertEqual(code, 2, out)
                self.assertIn("%s is empty; nothing was sent" % variable, out)
        self.assertEqual(self.server.requests, [])

    def test_the_script_refuses_when_nothing_is_typed_or_the_account_is_unset(self):
        code, out = run_script(self.url, "apply", typed="\n")
        self.assertEqual(code, 2, out)
        self.assertIn("no API token was entered; nothing was sent", out)
        code, out = run_script(self.url, "apply", account="")
        self.assertEqual(code, 2, out)
        self.assertIn("CLOUDFLARE_ACCOUNT_ID is empty; nothing was sent", out)
        self.assertNotIn("API token", out, "the token was asked for before the refusal")
        self.assertEqual(self.server.requests, [])

    def test_the_script_refuses_when_an_ingest_token_is_empty(self):
        code, out = run_script(self.url, "apply", ingest={"DATADOG_INGEST_KEY": DATADOG_KEY})
        self.assertEqual(code, 2, out)
        self.assertIn("AXIOM_INGEST_TOKEN is empty; nothing was sent", out)
        self.assertEqual(self.server.requests, [])

    def test_an_account_id_of_the_wrong_shape_is_refused(self):
        check_account_id_shape(self)

    def test_a_wrong_api_token_changes_nothing(self):
        code, out = run_backend(self.url, "apply", token="simulated-wrong-token")
        self.assertEqual(code, 1, out)
        self.assertIn("HTTP 403", out)
        self.assertEqual(self.server.jobs, [])

    def test_invalid_files_stop_the_script_before_anything_is_asked_or_sent(self):
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][0]["destination"].update(kind="s3"))
            code, out = run_script(self.url, "apply", config=config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL job-destination", out)
        self.assertNotIn("API token", out)
        self.assertEqual(self.server.requests, [])

    def test_the_command_itself_refuses_an_invalid_file(self):
        check_invalid_file_is_refused(self)

    def test_the_script_runs_every_mode_with_the_token_typed(self):
        self.assertIn("apply: 2 created", run_script(self.url, "apply")[1])
        self.assertIn("plan: 0 create, 0 update, 2 unchanged", run_script(self.url, "plan")[1])
        code, out = run_script(self.url, "resume", AXIOM_JOB)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.server.job(AXIOM_JOB)["enabled"])
        code, out = run_script(self.url, "pause", AXIOM_JOB)
        self.assertEqual(code, 0, out)
        self.assertFalse(self.server.job(AXIOM_JOB)["enabled"])

    def test_the_script_takes_no_other_words(self):
        for words in (("delete", AXIOM_JOB), ("pause",), ("pause", "--config"), ("plan", "extra"),
                      ()):
            code, out = run_script(self.url, *words)
            self.assertEqual(code, 2, out)
            self.assertIn("usage: logpush-apply.sh", out)
        self.assertEqual(self.server.requests, [])

    def test_the_script_reads_the_token_without_echo_and_never_exports(self):
        with open(APPLY, encoding="utf-8") as handle:
            script = handle.read()
        self.assertIn("read -rs token", script)
        self.assertIsNone(re.search(r"^\s*(export|set -x)\b", script, re.M))
        self.assertNotIn("echo \"$token", script)

    def test_no_secret_in_any_output_line_of_the_script(self):
        self.by_hand()
        outputs = [run_script(self.url, *words)[1] for words in
                   (("plan",), ("apply",), ("plan",), ("resume", AXIOM_JOB), ("pause", AXIOM_JOB))]
        with ConfigCopy() as config:
            config.change(FILE, lambda d: d["jobs"][0]["destination"].update(host="in.example.invalid"))
            outputs.append(run_script(self.url, "apply", config=config.path)[1])
        self.assertEqual(len(self.server.bodies("PUT")), 3)
        for out in outputs:
            for secret in SECRETS + (OTHER_KEY,):
                self.assertNotIn(secret, out)

    def test_no_secret_in_output_when_the_api_repeats_them(self):
        check_no_secret_in_output(self)

    def test_a_plan_scrubs_an_ingest_token_it_did_not_need(self):
        self.server.fail = ("GET", 500, "failed while holding %s and %s" % (AXIOM_KEY, DATADOG_KEY))
        code, out = run_backend(self.url, "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("HTTP 500", out)
        self.assertNotIn(AXIOM_KEY, out)
        self.assertNotIn(DATADOG_KEY, out)

    def test_the_api_token_goes_out_only_as_a_header(self):
        self.run_ok("apply")
        self.assertNotIn(API_TOKEN, json.dumps(self.server.requests))

    def test_an_address_from_the_environment_is_shown(self):
        code, out = run_script(self.url, "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("note: API address taken from CLOUDFLARE_API_URL: " + self.url, out)

    def test_the_default_address_is_cloudflares_over_https(self):
        self.assertEqual(backend_logpush.DEFAULT_URL, "https://api.cloudflare.com/client/v4")


# --- negative controls: each safeguard switched off must fail its check ------

class NegativeControls(WithSimulatedApi):
    def fails(self, check, control):
        with self.assertRaises(AssertionError):
            check(self, control=control)

    def test_control_scrubbing_off_fails_the_secret_check(self):
        self.fails(check_no_secret_in_output, "no-scrub")

    def test_control_comparing_the_key_fails_the_write_only_check(self):
        self.fails(check_key_is_write_only, "compare-key")

    def test_control_comparing_enabled_fails_idempotence(self):
        self.fails(check_idempotent, "compare-echo")

    def test_control_without_the_limit_a_job_is_added(self):
        self.fails(check_limit_stops_before_a_job_is_added, "no-limit")

    def test_control_without_the_refusal_a_job_is_repointed(self):
        self.fails(check_never_repointed_to_datadog, "repoint")

    def test_control_created_sending_fails_the_paused_check(self):
        self.fails(check_created_paused, "created-enabled")

    def test_control_pause_of_any_job_changes_an_unmanaged_one(self):
        self.fails(check_pause_refuses_an_unmanaged_job, "pause-any")

    def test_control_rekey_of_the_whole_job_fails_the_destination_only_check(self):
        self.fails(check_rekey_sends_only_the_destination, "rekey-whole-job")

    def test_control_without_the_empty_refusal_a_rekey_sends_a_request(self):
        self.fails(check_rekey_refuses_an_empty_key, "no-empty-refusal")

    def test_control_rekey_of_any_job_reaches_the_api_for_an_unmanaged_one(self):
        self.fails(check_rekey_refuses_an_unmanaged_job, "pause-any")

    def test_control_scrubbing_off_fails_the_rekey_secret_check(self):
        self.fails(check_no_secret_in_rekey_output, "no-scrub")

    def test_control_live_keys_unscrubbed_fails_the_plan_check(self):
        self.fails(lambda case, control: check_live_key_is_scrubbed(case, "plan", control),
                   "live-keys")

    def test_control_live_keys_unscrubbed_fails_the_apply_check(self):
        self.fails(lambda case, control: check_live_key_is_scrubbed(case, "apply", control),
                   "live-keys")

    def test_control_live_keys_unscrubbed_fails_the_pause_check(self):
        self.fails(lambda case, control: check_live_key_is_scrubbed(case, "pause", control),
                   "live-keys")

    def test_control_live_keys_unscrubbed_fails_the_resume_check(self):
        self.fails(lambda case, control: check_live_key_is_scrubbed(case, "resume", control),
                   "live-keys")

    def test_control_live_keys_unscrubbed_fails_the_rekey_check(self):
        self.fails(check_no_secret_in_rekey_output, "live-keys")

    def test_control_without_validation_an_invalid_file_is_sent(self):
        self.fails(check_invalid_file_is_refused, "no-validation")

    def test_control_without_the_shape_check_the_account_id_reaches_a_path(self):
        self.fails(check_account_id_shape, "any-account-id")

    def test_control_without_the_empty_refusal_a_request_is_sent(self):
        self.fails(check_empty_ingest_token_is_refused, "no-empty-refusal")


if __name__ == "__main__":
    unittest.main()
