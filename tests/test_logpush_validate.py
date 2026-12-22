"""Every Logpush validator rule, each with a fixture that breaks it and must fail.

The fixtures are made at run time by breaking a copy of the example config,
so nothing shaped like an email address, a key or a long hex string is ever
stored in this repository.
"""

import os
import unittest

from helpers import ADDRESS, EXAMPLE, ConfigCopy
from helpers_logpush import ACCOUNT, run_validator

FILE = "logpush/jobs.json"


def _text(config, text):
    with open(config.file(FILE), "w", encoding="utf-8") as handle:
        handle.write(text)


def _top(edit):
    return lambda c: c.change(FILE, edit)


def _job(edit, index=0):
    return lambda c: c.change(FILE, lambda d: edit(d["jobs"][index]))


def _destination(**fields):
    return _job(lambda job: job["destination"].update(**fields))


def _output(**fields):
    return _job(lambda job: job["output_options"].update(**fields))


def _fields(*names):
    return _job(lambda job: job["output_options"]["field_names"].extend(names))


def _third_job(config):
    def edit(data):
        extra = dict(data["jobs"][0], name="a-third-job")
        data["jobs"].extend([extra, dict(extra, name="a-fourth-job"), dict(extra, name="a-fifth")])
    config.change(FILE, edit)


# (what is broken, the rule that must catch it, how to break it)
BROKEN = [
    ("the file is missing", "parse", lambda c: os.remove(c.file(FILE))),
    ("the file is not JSON", "parse", lambda c: _text(c, "{ not json")),
    ("the file is a list", "shape", lambda c: c.write(FILE, [])),
    ("an unknown key at the top", "shape", _top(lambda d: d.update(account="mine"))),
    ("no limit is stated", "shape", _top(lambda d: d.pop("jobsPerDataset"))),
    ("a limit of zero", "shape", _top(lambda d: d.update(jobsPerDataset=0))),
    ("a job without a name", "shape", _job(lambda job: job.pop("name"))),
    ("an unknown key on a job", "shape", _job(lambda job: job.update(enabled=True))),
    ("a batch setting that is not a number", "shape",
     _job(lambda job: job.update(max_upload_records="many"))),
    ("two jobs with one name", "unique-names",
     _top(lambda d: d["jobs"][1].update(name=d["jobs"][0]["name"]))),
    ("a job name Cloudflare would not take", "job-name", _job(lambda job: job.update(name="a job"))),
    ("no dataset", "job-dataset", _job(lambda job: job.pop("dataset"))),
    ("a dataset written as a title", "job-dataset",
     _job(lambda job: job.update(dataset="Workers Trace Events"))),
    ("no destination", "job-destination", _job(lambda job: job.pop("destination"))),
    ("a destination kind these scripts do not write", "job-destination", _destination(kind="s3")),
    ("a host with a scheme", "job-destination", _destination(host="https://logs.example.invalid")),
    ("a host that ends in a line break", "job-destination",
     _destination(host="logs.example.invalid\n")),
    ("a job name that ends in a line break", "job-name",
     _job(lambda job: job.update(name="a-job\n"))),
    ("a host with a user and password", "job-destination",
     _destination(host="user:word" + "@" + "logs.example.invalid")),
    ("a path with a query string", "job-destination", _destination(path="/in?key=value")),
    ("a path that does not start at the root", "job-destination", _destination(path="in")),
    ("no token variable", "job-destination", _job(lambda job: job["destination"].pop("tokenEnv"))),
    ("a token variable this tool uses itself", "job-destination",
     _destination(tokenEnv="CLOUDFLARE_API_TOKEN")),
    ("a token variable in lower case", "job-destination", _destination(tokenEnv="ingest_token")),
    ("a header smuggled in as a parameter", "job-destination",
     _destination(params={"header_X-Key": "value"})),
    ("the key's own header set in the file", "job-destination",
     _destination(headers={"authorization": "value"})),
    ("an extra key on the destination", "job-destination", _destination(token="value")),
    ("a parameter that is not text", "job-destination", _destination(params={"sample": 1})),
    ("no field list", "job-output", _job(lambda job: job["output_options"].pop("field_names"))),
    ("an empty field list", "job-output", _output(field_names=[])),
    ("a field listed twice", "job-output", _fields("Outcome")),
    ("no timestamp format", "job-output",
     _job(lambda job: job["output_options"].pop("timestamp_format"))),
    ("a timestamp format Cloudflare does not have", "job-output", _output(timestamp_format="iso")),
    ("the triggering event exported", "job-visitor-details", _fields("Event")),
    ("uncaught exceptions exported", "job-visitor-details", _fields("Exceptions")),
    ("every visitor's request exported", "job-visitor-details",
     _job(lambda job: job.update(dataset="http_requests"))),
    ("visitor details accepted with another word", "job-visitor-details",
     _job(lambda job: job.update(visitorDetails="yes"))),
    ("a filter written as text", "job-filter", _job(lambda job: job.update(filter="{}"))),
    ("a filter without where", "job-filter", _job(lambda job: job.update(filter={"key": "x"}))),
    ("more jobs on a dataset than the account may have", "job-limit", _third_job),
    ("an email address", "no-email",
     _job(lambda job: job["destination"]["params"].update(contact=ADDRESS))),
    ("a bearer value", "no-token",
     _job(lambda job: job["destination"]["params"].update(note="Bearer " + "something"))),
    ("an account id", "no-long-hex",
     _job(lambda job: job["destination"]["params"].update(account=ACCOUNT))),
]


class Validator(unittest.TestCase):
    def test_the_example_is_valid(self):
        code, out = run_validator(EXAMPLE)
        self.assertEqual((code, out.strip()), (0, "ok: logpush files in %s are valid" % EXAMPLE))

    def test_every_broken_file_fails_on_its_own_rule(self):
        for what, rule, break_it in BROKEN:
            with self.subTest(what=what), ConfigCopy() as config:
                break_it(config)
                code, out = run_validator(config.path)
                self.assertEqual(code, 1, "%s was accepted:\n%s" % (what, out))
                self.assertIn("FAIL %s: " % rule, out, "%s tripped another rule:\n%s" % (what, out))

    def test_a_finding_never_repeats_what_was_found(self):
        with ConfigCopy() as config:
            _job(lambda job: job["destination"]["params"].update(account=ACCOUNT, contact=ADDRESS))(config)
            code, out = run_validator(config.path)
        self.assertEqual(code, 1, out)
        self.assertNotIn(ACCOUNT, out)
        self.assertNotIn(ADDRESS, out)

    def test_visitor_details_can_be_accepted_in_the_file(self):
        with ConfigCopy() as config:
            _fields("Event", "Exceptions")(config)
            _job(lambda job: job.update(visitorDetails="accepted"))(config)
            code, out = run_validator(config.path)
        self.assertEqual(code, 0, out)

    def test_an_accepted_job_does_not_cover_another(self):
        with ConfigCopy() as config:
            _job(lambda job: job.update(visitorDetails="accepted"))(config)
            _job(lambda job: job["output_options"]["field_names"].append("Event"), index=1)(config)
            code, out = run_validator(config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL job-visitor-details", out)

    def test_every_rule_has_a_fixture(self):
        rules = set(rule for _what, rule, _break in BROKEN)
        self.assertEqual(rules, {"parse", "shape", "unique-names", "job-name", "job-dataset",
                                 "job-destination", "job-output", "job-visitor-details",
                                 "job-filter", "job-limit", "no-email", "no-token", "no-long-hex"})


if __name__ == "__main__":
    unittest.main()
