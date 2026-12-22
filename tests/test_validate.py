"""Every validator rule, each with a fixture that breaks it and must fail.

The fixtures are made at run time by breaking a copy of the example config,
so nothing shaped like an email address, a token or a long hex string is ever
stored in this repository.
"""

import os
import unittest

from helpers import ADDRESS, EXAMPLE, ROOT, ConfigCopy, run_validator

import backend_axiom

EXAMPLES = (EXAMPLE, os.path.join(ROOT, "examples", "daily-checker"))

# Queries that compare a time column with ago() or now() and give _time no
# start that every row must meet. The rule must refuse each.
UNBOUNDED = [
    ("an end and no start", "['d'] | where _time < ago(5m)"),
    ("an end from now(), then a bin",
     "['d'] | where _time <= now() - 5m | summarize count() by bin(_time, 1m)"),
    ("the binned column, unnamed",
     "['d'] | summarize c = count() by bin(_time, 1m) | where _time < ago(5m)"),
    ("the binned column, renamed",
     "['d'] | summarize c = count() by t = bin(_time, 1m) | where t < ago(5m)"),
    ("the binned column, renamed in brackets, from bin_auto",
     "['d'] | summarize c = count() by ['t'] = bin_auto(_time) | where ['t'] < ago(5m)"),
    ("_time written in brackets", "['d'] | where ['_time'] < ago(5m)"),
    ("the end turned round", "['d'] | where ago(5m) > _time"),
    ("a start under an or", "['d'] | where _time > ago(1h) or level == \"error\""),
    ("a start under a bracketed or",
     "['d'] | where (_time > ago(1h) or level == \"error\") and _time < now()"),
    ("a start under a not", "['d'] | where not(_time > ago(1h)) and _time < now()"),
    ("an age, which is an end", "['d'] | where now() - _time > 1h"),
    ("an equality", "['d'] | where _time == now()"),
    ("a negated between", "['d'] | where _time !between (ago(1h) .. now())"),
    ("a start in the second where, not the first",
     "['d'] | where level == \"error\" | where _time > ago(1h)"),
    ("a start inside a function call",
     "['d'] | where iff(_time > ago(1h), true, true) and _time < now()"),
    ("a comparison in an extend, with no where", "['d'] | extend late = _time < ago(5m)"),
    ("a comparison in a countif", "['d'] | summarize countif(_time < ago(5m))"),
    ("an end inside a union's branch", "union (['a'] | where _time < ago(5m)), ['b']"),
    ("now() inside another function's arguments",
     "['d'] | where _time < datetime_add('minute', -5, now())"),
    ("a start that is only in a comment",
     "['d']\n| where _time < ago(5m) // where _time >= ago(1h)"),
    ("a start that is only in a string",
     "['d'] | where message == \"_time >= ago(1h)\" and _time < ago(5m)"),
]

# Queries the rule must accept: no such comparison at all, or a start first.
BOUNDED = [
    ("no time comparison", "['d'] | where level == \"error\""),
    ("a bin and no comparison", "['d'] | summarize count() by bin(_time, 1m), source"),
    ("arg_max over _time", "['d'] | summarize arg_max(_time, level) by source"),
    ("a start and an end", "['d'] | where _time >= ago(1h) and _time < ago(5m)"),
    ("a start alone", "['d'] | where _time > ago(1h)"),
    ("the start turned round", "['d'] | where ago(1h) <= _time and _time < now()"),
    ("each side in brackets", "['d'] | where (_time >= ago(1h)) and (_time < ago(5m))"),
    ("a between", "['d'] | where _time between (ago(1h) .. ago(5m))"),
    ("a start, then an end on the renamed bin",
     "['d'] | where ['_time'] >= ago(1d) | summarize c = count() by t = bin(_time, 1m) "
     "| where t < ago(5m)"),
    ("a fixed start", "['d'] | where _time >= datetime(2026-01-01) and _time < now()"),
    ("a start in the first where, after an extend",
     "['d'] | extend x = 1 | where _time >= ago(1h) and level == \"error\" "
     "| where _time < ago(5m)"),
    ("a start beside a bracketed or",
     "['d'] | where _time >= ago(1h) and (level == \"error\" or level == \"warn\") "
     "| where _time < ago(5m)"),
    ("an end that is only in a string", "['d'] | where message == \"_time < ago(5m)\""),
]

NO_START = "['service-logs'] | where _time < ago(5m) | project _time, source, level, message"


def _remove(config, name):
    os.remove(config.file(name))


def _text(config, name, text):
    with open(config.file(name), "w", encoding="utf-8") as handle:
        handle.write(text)


def _chart(index):
    return lambda d: d["charts"][index]


# (what is broken, the rule that must trip, how to break the copy)
BROKEN = [
    ("a file is missing", "parse",
     lambda c: _remove(c, "axiom/views.json")),
    ("a file is not JSON", "parse",
     lambda c: _text(c, "axiom/monitors.json", "[{ not json")),
    ("the sources file is missing", "parse",
     lambda c: _remove(c, "sources.json")),
    ("a list file holds an object", "shape",
     lambda c: c.write("axiom/datasets.json", {"name": "service-logs"})),
    ("an entry has no name", "shape",
     lambda c: c.change("axiom/notifiers.json", lambda d: d[0].pop("name"))),
    ("the dashboard is not one object", "shape",
     lambda c: c.write("axiom/dashboard.json", [])),
    ("two views share a name", "unique-names",
     lambda c: c.change("axiom/views.json", lambda d: d.append(dict(d[0])))),
    ("two monitors share a name", "unique-names",
     lambda c: c.change("axiom/monitors.json", lambda d: d[1].update(name="silence"))),
    ("two charts share an id", "unique-names",
     lambda c: c.change("axiom/dashboard.json",
                        lambda d: d["charts"][1].update(id="lines-per-minute"))),
    ("a chart has no layout entry", "chart-layout",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["layout"].pop(0))),
    ("a layout entry has no chart", "chart-layout",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["charts"].pop(0))),
    ("a monitor names a notifier that does not exist", "monitor-notifier",
     lambda c: c.change("axiom/monitors.json", lambda d: d[1].update(notifiers=["nobody"]))),
    ("a monitor names no notifier", "monitor-notifier",
     lambda c: c.change("axiom/monitors.json", lambda d: d[2].pop("notifiers"))),
    ("a monitor has a query and is generated too", "monitor-query",
     lambda c: c.change("axiom/monitors.json", lambda d: d[0].update(aplQuery="['x']"))),
    ("a monitor has no query at all", "monitor-query",
     lambda c: c.change("axiom/monitors.json", lambda d: d[1].pop("aplQuery"))),
    ("a generated monitor sets its own window", "monitor-query",
     lambda c: c.change("axiom/monitors.json", lambda d: d[0].update(rangeMinutes=5))),
    ("a monitor is generated from something unknown", "monitor-query",
     lambda c: c.change("axiom/monitors.json", lambda d: d[0].update(queryFrom="elsewhere"))),
    ("no sources are declared", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(sources=[]))),
    ("two sources share a name", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"].append(dict(d["sources"][0])))),
    ("a source expects no lines", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][0].update(expectedLines=0))),
    ("a source name could break out of the query", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][0].update(name='a" or true'))),
    ("a source name ends in a line break", "sources",
     lambda c: c.change("sources.json", lambda d: d["sources"][0].update(name="source-a\n"))),
    ("the source field ends in a line break", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(sourceField="source\n"))),
    ("the window is not a whole number of minutes", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(windowMinutes=0))),
    ("the sources name a dataset that is not declared", "sources",
     lambda c: c.change("sources.json", lambda d: d.update(dataset="another-dataset"))),
    ("a view's query names an end of time and no start", "time-bound",
     lambda c: c.change("axiom/views.json", lambda d: d[0].update(aplQuery=NO_START))),
    ("a monitor's query names an end of time and no start", "time-bound",
     lambda c: c.change("axiom/monitors.json", lambda d: d[1].update(aplQuery=NO_START))),
    ("a chart's query names an end on a renamed bin and no start", "time-bound",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["charts"][0]["query"].update(
         apl="['service-logs'] | summarize count() by minute = bin(_time, 1m) "
             "| where minute < ago(5m)"))),
    ("an email address in a file", "no-email",
     lambda c: c.change("axiom/notifiers.json",
                        lambda d: d[0]["properties"]["email"].update(emails=[ADDRESS]))),
    ("a token prefix in a file", "no-token",
     lambda c: c.change("axiom/monitors.json",
                        lambda d: d[0].update(description="xa" + "at-" + "example"))),
    ("the other token prefix, in a file that is not JSON", "no-token",
     lambda c: _text(c, "notes.txt", "kept here: " + "xa" + "pt-" + "example\n")),
    ("a long hex string in a file", "no-long-hex",
     lambda c: c.change("axiom/datasets.json",
                        lambda d: d[0].update(description="ab12cd34" * 4))),
    ("a dashboard field the schema does not list", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d.update(colour="blue"))),
    ("a dashboard value the schema does not allow", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d.update(refreshTime=30))),
    ("a chart without its query", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["charts"][0].pop("query"))),
    ("a chart of an unknown type", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["charts"][0].update(type="Radar"))),
    ("a query option the schema does not list, other than the one stripped", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["charts"][0]["query"].update(
         queryOptions={"somethingElse": "{}"}))),
    ("a layout entry wider than the grid", "dashboard-schema",
     lambda c: c.change("axiom/dashboard.json", lambda d: d["layout"][0].update(w=13))),
]

RULES = ("parse", "shape", "unique-names", "chart-layout", "monitor-notifier", "monitor-query",
         "sources", "time-bound", "no-email", "no-token", "no-long-hex", "dashboard-schema")


class Validator(unittest.TestCase):
    def test_the_example_config_is_valid(self):
        code, out = run_validator(EXAMPLE)
        self.assertEqual((code, out.strip()), (0, "ok: axiom files in %s are valid" % EXAMPLE))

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

    def test_a_missing_config_directory_fails(self):
        code, out = run_validator(os.path.join(EXAMPLE, "not-there"))
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL parse: ", out)

    def test_the_legend_field_is_stripped_before_the_schema_check(self):
        with ConfigCopy() as config:
            config.change("axiom/dashboard.json", lambda d: d["charts"][0]["query"].update(
                queryOptions={"aggChartOpts": "{\"legend\": true}", "timeSeriesVariant": "line"}))
            code, out = run_validator(config.path)
        self.assertEqual(code, 0, out)

    def test_the_time_bound_rule_refuses_each_unbounded_form(self):
        for what, query in UNBOUNDED:
            with self.subTest(what):
                self.assertIsNotNone(backend_axiom.time_bound_problem(query))

    def test_the_time_bound_rule_accepts_each_bounded_form(self):
        for what, query in BOUNDED:
            with self.subTest(what):
                self.assertIsNone(backend_axiom.time_bound_problem(query))

    def test_a_bounded_query_passes_the_validator_in_a_view_a_monitor_and_a_chart(self):
        bounded = NO_START.replace("where ", "where _time >= ago(1h) and ")
        with ConfigCopy() as config:
            config.change("axiom/views.json", lambda d: d[0].update(aplQuery=bounded))
            config.change("axiom/monitors.json", lambda d: d[1].update(aplQuery=bounded))
            config.change("axiom/dashboard.json", lambda d: d["charts"][0]["query"].update(
                apl="['service-logs'] | where _time >= ago(1d) "
                    "| summarize count() by minute = bin(_time, 1m) | where minute < ago(5m)"))
            code, out = run_validator(config.path)
        self.assertEqual(code, 0, out)

    def test_the_time_bound_finding_names_the_object_and_changes_no_file(self):
        with ConfigCopy() as config:
            config.change("axiom/views.json", lambda d: d[0].update(aplQuery=NO_START))
            before = config.read("axiom/views.json")
            code, out = run_validator(config.path)
            after = config.read("axiom/views.json")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL time-bound: axiom/views.json: view service-problems compares", out)
        self.assertEqual(before, after)

    def test_every_shipped_example_passes_the_axiom_validator(self):
        for config in EXAMPLES:
            with self.subTest(os.path.basename(config)):
                code, out = run_validator(config)
                self.assertEqual(code, 0, out)

    def test_a_finding_never_repeats_what_it_found(self):
        hex_string = "ab12cd34" * 4
        with ConfigCopy() as config:
            config.change("axiom/notifiers.json",
                          lambda d: d[0].update(description="%s %s" % (ADDRESS, hex_string)))
            code, out = run_validator(config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL no-email: axiom/notifiers.json: line ", out)
        self.assertIn("FAIL no-long-hex: axiom/notifiers.json: line ", out)
        self.assertNotIn(ADDRESS, out)
        self.assertNotIn(hex_string, out)


if __name__ == "__main__":
    unittest.main()
