"""Every validator rule, each with a fixture that breaks it and must fail.

The fixtures are made at run time by breaking a copy of the example config,
so nothing shaped like an email address, a token or a long hex string is ever
stored in this repository.
"""

import os
import unittest

from helpers import ADDRESS, EXAMPLE, ConfigCopy, run_validator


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
         "sources", "no-email", "no-token", "no-long-hex", "dashboard-schema")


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
