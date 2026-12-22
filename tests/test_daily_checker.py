"""The second worked example: a job that runs once a day and reports one line per item.

It is run through both backends against the simulated APIs. Nothing here
leaves this machine.
"""

import json
import os
import unittest

import helpers
import helpers_datadog
from helpers import ROOT, TOKEN, object_lines
from helpers_datadog import API_KEY, APP_KEY
from simulated_axiom import SimulatedAxiom
from simulated_datadog import SimulatedDatadog

import backend_axiom
import backend_datadog

CHECKER = os.path.join(ROOT, "examples", "daily-checker")
DAY_AND_AN_HOUR = 25 * 60


def _read(name):
    with open(os.path.join(CHECKER, name), encoding="utf-8") as handle:
        return json.load(handle)


class Files(unittest.TestCase):
    def test_both_validators_accept_the_example(self):
        for module in (helpers, helpers_datadog):
            code, out = module.run_validator(CHECKER)
            self.assertEqual(code, 0, out)

    def test_one_source_is_declared_with_one_batch_expected_a_day(self):
        sources = _read("sources.json")
        self.assertEqual([source["name"] for source in sources["sources"]], ["domain-checker"])
        self.assertEqual(sources["windowMinutes"], DAY_AND_AN_HOUR)

    def test_the_missed_day_monitor_is_under_half_the_items_in_the_window(self):
        sources = _read("sources.json")
        self.assertEqual(
            backend_axiom.silence_query(sources),
            "['checker-results'] | summarize ratio_0 = todouble(countif(['source'] == "
            "\"domain-checker\")) / 3 | project quietest = ratio_0")
        made = backend_datadog.monitors_from(CHECKER)
        self.assertEqual([monitor["name"] for monitor in made],
                         ["missed-day: domain-checker", "failed-item"])
        self.assertEqual(made[0]["query"], 'logs("@source:domain-checker").index("*")'
                                           '.rollup("count").last("1500m") < 1.5')
        self.assertEqual(made[0]["options"]["on_missing_data"], "show_and_notify_no_data")

    def test_a_second_monitor_fires_on_any_item_that_is_not_ok(self):
        axiom = _read("axiom/monitors.json")[1]
        self.assertEqual((axiom["name"], axiom["type"]), ("failed-item", "MatchEvent"))
        self.assertIn('isnotempty(result) and result != "ok"', axiom["aplQuery"])
        datadog = _read("datadog/monitors.json")[1]
        self.assertIn("-@result:ok", datadog["query"])
        self.assertIn('.by("@item")', datadog["query"])

    def test_each_dashboard_shows_the_result_per_item(self):
        chart = _read("axiom/dashboard.json")["charts"][0]
        self.assertIn("by item", chart["query"]["apl"])
        widget = _read("datadog/dashboards.json")[0]["widgets"][0]["definition"]
        facets = [group["facet"] for group in widget["requests"][0]["queries"][0]["group_by"]]
        self.assertEqual(facets, ["@item", "@result"])


class AgainstSimulatedAxiom(unittest.TestCase):
    def test_apply_then_plan_is_all_unchanged(self):
        server = SimulatedAxiom(TOKEN)
        url = server.start()
        self.addCleanup(server.stop)
        code, out = helpers.run_engine(url, "apply", config=CHECKER)
        self.assertEqual(code, 0, out)
        self.assertIn("apply: 6 created, 0 updated, 0 unchanged", out)
        monitor = [m for m in server.monitors if m["name"] == "missed-day"][0]
        self.assertEqual(monitor["rangeMinutes"], DAY_AND_AN_HOUR)
        self.assertTrue(monitor["alertOnNoData"])
        code, out = helpers.run_engine(url, "plan", config=CHECKER)
        self.assertEqual(code, 0, out)
        lines = object_lines(out)
        self.assertEqual(len(lines), 6, out)
        self.assertEqual([line for line in lines if not line.startswith("unchanged ")], [])


class AgainstSimulatedDatadog(unittest.TestCase):
    def test_apply_then_plan_is_all_unchanged(self):
        server = SimulatedDatadog(API_KEY, APP_KEY)
        url = server.start()
        self.addCleanup(server.stop)
        code, out = helpers_datadog.run_engine(url, "apply", config=CHECKER)
        self.assertEqual(code, 0, out)
        self.assertIn("apply: 4 created, 0 updated, 0 unchanged", out)
        code, out = helpers_datadog.run_engine(url, "plan", config=CHECKER)
        self.assertEqual(code, 0, out)
        lines = object_lines(out)
        self.assertEqual(len(lines), 4, out)
        self.assertEqual([line for line in lines if not line.startswith("unchanged ")], [])


if __name__ == "__main__":
    unittest.main()
