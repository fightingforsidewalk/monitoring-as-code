"""Every Datadog validator rule, each with a fixture that breaks it and must fail.

The fixtures are made at run time by breaking a copy of the example config,
so nothing shaped like an email address, a key or a long hex string is ever
stored in this repository.
"""

import os
import unittest

from helpers import ADDRESS, EXAMPLE, ConfigCopy
from helpers_datadog import run_validator

D = "datadog/"


def _remove(config, name):
    os.remove(config.file(name))


def _text(config, name, text):
    with open(config.file(name), "w", encoding="utf-8") as handle:
        handle.write(text)


def _monitor(index, **fields):
    return lambda c: c.change(D + "monitors.json", lambda d: d[index].update(**fields))


def _options(index, **fields):
    return lambda c: c.change(D + "monitors.json", lambda d: d[index]["options"].update(**fields))


def _pipeline(edit):
    return lambda c: c.change(D + "pipelines.json", lambda d: edit(d[0]))


def _widget(index, **fields):
    return lambda c: c.change(D + "dashboards.json",
                              lambda d: d[0]["widgets"][index]["definition"].update(**fields))


# (what is broken, the rule that must trip, how to break the copy)
BROKEN = [
    ("a file is missing", "parse", lambda c: _remove(c, D + "pipelines.json")),
    ("a file is not JSON", "parse", lambda c: _text(c, D + "monitors.json", "[{ not json")),
    ("the site file is missing", "parse", lambda c: _remove(c, D + "site.json")),
    ("the sources file is missing", "parse", lambda c: _remove(c, "sources.json")),
    ("a list file holds an object", "shape",
     lambda c: c.write(D + "pipelines.json", {"name": "service-logs"})),
    ("a monitor has no name", "shape",
     lambda c: c.change(D + "monitors.json", lambda d: d[1].pop("name"))),
    ("a dashboard has no title", "shape",
     lambda c: c.change(D + "dashboards.json", lambda d: d[0].pop("title"))),
    ("a dashboard carries tags", "shape",
     lambda c: c.change(D + "dashboards.json", lambda d: d[0].update(tags=["team:example"]))),
    ("two pipelines share a name", "unique-names",
     lambda c: c.change(D + "pipelines.json", lambda d: d.append(dict(d[0])))),
    ("a monitor takes a generated monitor's name", "unique-names",
     _monitor(1, name="silence: source-a")),
    ("two dashboards share a title", "unique-names",
     lambda c: c.change(D + "dashboards.json", lambda d: d.append(dict(d[0])))),
    ("the site is not one Datadog documents", "site",
     lambda c: c.write(D + "site.json", {"site": "example.invalid"})),
    ("the site is a whole address", "site",
     lambda c: c.write(D + "site.json", {"site": "https://api.datadoghq.com"})),
    ("the handle has no placeholder", "notify",
     lambda c: c.write(D + "notify.json", {"handle": "@someone"})),
    ("the handle names a second target", "notify",
     lambda c: c.write(D + "notify.json", {"handle": "@{{ALERT_ADDRESS}} @someone"})),
    ("a monitor's message has no handle placeholder", "monitor-notify",
     _monitor(1, message="Errors arrived.")),
    ("a monitor's message names a handle itself", "monitor-notify",
     _monitor(1, message="Errors arrived. {{NOTIFY}} @someone")),
    ("a monitor has a query and is generated too", "monitor-query",
     _monitor(0, query="logs(\"*\").index(\"*\").rollup(\"count\").last(\"5m\") < 1")),
    ("a monitor has no query at all", "monitor-query",
     lambda c: c.change(D + "monitors.json", lambda d: d[1].pop("query"))),
    ("a generated monitor's index ends in a line break", "monitor-query",
     lambda c: c.change(D + "monitors.json", lambda d: d[0].update(index="main\n"))),
    ("a source name ends in a line break", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][0].update(name="source-a\n"))),
    ("the source field ends in a line break", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(sourceField="source\n"))),
    ("a monitor is generated from something unknown", "monitor-query",
     _monitor(0, queryFrom="elsewhere")),
    ("a generated monitor is not a log monitor", "monitor-query",
     _monitor(0, type="metric alert")),
    ("a generated monitor sets its own threshold", "monitor-query",
     _options(0, thresholds={"critical": 1})),
    ("a generated monitor's facet could break out of the query", "monitor-query",
     _monitor(0, sourceFacet='x") OR ("')),
    ("a monitor's evaluation delay is under five minutes", "monitor-delay",
     _options(1, evaluation_delay=299)),
    ("a generated monitor's evaluation delay is under five minutes", "monitor-delay",
     _options(0, evaluation_delay=60)),
    ("a monitor has no evaluation delay", "monitor-delay",
     lambda c: c.change(D + "monitors.json", lambda d: d[1]["options"].pop("evaluation_delay"))),
    ("a pipeline's first processor is not a date remapper", "pipeline-date-first",
     _pipeline(lambda p: p["processors"].reverse())),
    ("a pipeline has no processors", "pipeline-date-first",
     _pipeline(lambda p: p.update(processors=[]))),
    ("a pipeline's date remapper is switched off", "pipeline-date-first",
     _pipeline(lambda p: p["processors"][0].update(is_enabled=False))),
    ("a pipeline's date remapper names no attribute", "pipeline-date-first",
     _pipeline(lambda p: p["processors"][0].update(sources=[]))),
    ("a dashboard refers to a monitor the files do not declare", "dashboard-monitor",
     _widget(1, alert_id="{{MONITOR_ID:silence: source-z}}")),
    ("no sources are declared", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(sources=[]))),
    ("a source name could break out of the query", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][0].update(name='a") OR ("'))),
    ("the window is longer than a log monitor allows", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(windowMinutes=2881))),
    ("a source expects no lines", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][1].update(expectedLines=0))),
    ("an email address in a file", "no-email",
     lambda c: c.write(D + "notify.json", {"handle": "@{{ALERT_ADDRESS}}", "note": ADDRESS})),
    ("a key header in a file", "no-token",
     _monitor(1, message="{{NOTIFY}} " + "DD-" + "API-KEY: example")),
    ("a key assignment in a file that is not JSON", "no-token",
     lambda c: _text(c, D + "notes.txt", "DD_" + "APP_KEY=example\n")),
    ("a long hex string in a file", "no-long-hex",
     _pipeline(lambda p: p.update(description="ab12cd34" * 4))),
]

RULES = ("parse", "shape", "unique-names", "site", "notify", "monitor-notify", "monitor-query",
         "monitor-delay", "pipeline-date-first", "dashboard-monitor", "sources",
         "no-email", "no-token", "no-long-hex")


class Validator(unittest.TestCase):
    def test_the_example_config_is_valid(self):
        code, out = run_validator(EXAMPLE)
        self.assertEqual((code, out.strip()), (0, "ok: datadog files in %s are valid" % EXAMPLE))

    def test_an_unbroken_copy_is_valid(self):
        # So each failure below is down to the one thing that was broken.
        with ConfigCopy() as config:
            code, out = run_validator(config.path)
        self.assertEqual(code, 0, out)

    def test_every_rule_has_a_fixture_that_breaks_it(self):
        self.assertEqual(sorted(set(rule for _, rule, _ in BROKEN)), sorted(RULES))

    def test_each_broken_fixture_fails_on_its_rule(self):
        for what, rule, breaker in BROKEN:
            with self.subTest(what), ConfigCopy() as config:
                breaker(config)
                code, out = run_validator(config.path)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL %s: " % rule, out)

    def test_a_delay_of_exactly_five_minutes_passes(self):
        with ConfigCopy() as config:
            config.change(D + "monitors.json",
                          lambda d: d[1]["options"].update(evaluation_delay=300))
            code, out = run_validator(config.path)
        self.assertEqual(code, 0, out)

    def test_a_finding_never_repeats_what_it_found(self):
        hex_string = "ab12cd34" * 4
        with ConfigCopy() as config:
            config.change(D + "pipelines.json",
                          lambda d: d[0].update(description="%s %s" % (ADDRESS, hex_string)))
            code, out = run_validator(config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL no-email: datadog/pipelines.json: line ", out)
        self.assertNotIn(ADDRESS, out)
        self.assertNotIn(hex_string, out)


if __name__ == "__main__":
    unittest.main()
