"""Plan and apply against the simulated Datadog API. Nothing here leaves this machine."""

import copy
import re
import unittest

import helpers_datadog
from helpers import ADDRESS, ConfigCopy, object_lines
from helpers_datadog import (API_KEY, APP_KEY, MARK, run_api_url, run_engine, run_script)
from simulated_datadog import SimulatedDatadog

import backend_datadog
import engine

LEFT = "(not marked %s) (listed only; nothing is ever deleted)" % MARK


class WithSimulatedApi(unittest.TestCase):
    def setUp(self):
        self.server = SimulatedDatadog(API_KEY, APP_KEY)
        self.url = self.server.start()
        self.addCleanup(self.server.stop)

    def apply(self, **kwargs):
        code, out = run_engine(self.url, "apply", **kwargs)
        self.assertEqual(code, 0, out)
        return out

    def plan(self, **kwargs):
        code, out = run_engine(self.url, "plan", **kwargs)
        self.assertEqual(code, 0, out)
        return out

    def add_unmarked_twins(self):
        """Live objects that carry managed names but not the mark."""
        s = self.server
        s.pipelines.append({"id": "p-hand", "name": "service-logs", "is_enabled": False,
                            "is_read_only": False, "type": "pipeline", "processors": []})
        s.monitors.append({"id": 7, "name": "errors", "type": "log alert", "tags": ["team:other"],
                           "query": "made by hand", "message": "made by hand", "options": {}})
        s.dashboards.append({"id": "d-hand", "title": "Service overview", "widgets": [],
                             "description": "made by hand", "layout_type": "ordered"})
        return copy.deepcopy((s.pipelines[0], s.monitors[0], s.dashboards[0]))


# --- checks shared by a test and its negative control -----------------------

def check_idempotent(case, control=None):
    """After an apply, a second plan must call every object unchanged."""
    case.apply()
    code, out = run_engine(case.url, "plan", control=control)
    case.assertEqual(code, 0, out)
    lines = object_lines(out)
    case.assertEqual(len(lines), 5, out)
    moved = [line for line in lines if not line.startswith("unchanged ")]
    case.assertEqual(moved, [], "second plan is not all unchanged")


def check_no_secret_in_output(case, control=None):
    """Even when the API's own error repeats every secret, no output line holds one."""
    case.server.fail = ("POST", "/api/v1/monitor", 400,
                        "rejected, keys %s %s, handle @%s" % (API_KEY, APP_KEY, ADDRESS))
    code, out = run_engine(case.url, "apply", control=control)
    case.assertEqual(code, 1, out)
    case.assertIn("HTTP 400", out)
    for line in out.splitlines():
        case.assertNotIn(API_KEY, line, "the API key is in an output line")
        case.assertNotIn(APP_KEY, line, "the application key is in an output line")
        case.assertNotIn(ADDRESS, line, "the alert address is in an output line")
    case.assertIn(engine.SCRUBBED, out)


def check_unmarked_twins_left_alone(case, control=None):
    """An unmarked object with a managed name is never matched, so never changed."""
    before = case.add_unmarked_twins()
    code, out = run_engine(case.url, "apply", control=control)
    case.assertEqual(code, 0, out)
    s = case.server
    case.assertEqual((s.pipelines[0], s.monitors[0], s.dashboards[0]), before,
                     "an unmarked object was changed")
    case.assertEqual(s.sent("PUT"), [], "an unmarked object was sent an update")
    case.assertNotIn("GET /api/v1/dashboard/d-hand", s.sent("GET"))
    lines = object_lines(out)
    case.assertEqual([l for l in lines if l.startswith("created")][0::4], [
        "created   pipeline service-logs id=%s" % s.pipelines[1]["id"],
        "created   dashboard Service overview id=%s" % s.dashboards[1]["id"]])
    case.assertEqual([l for l in lines if l.startswith("unmanaged")], [
        "unmanaged pipeline service-logs " + LEFT,
        "unmanaged monitor errors " + LEFT,
        "unmanaged dashboard Service overview " + LEFT])


class PlanApply(WithSimulatedApi):
    def test_first_plan_lists_every_object_as_create_and_sends_nothing(self):
        out = self.plan()
        self.assertEqual(object_lines(out), [
            "create    pipeline service-logs",
            "create    monitor silence: source-a",
            "create    monitor silence: source-b",
            "create    monitor errors",
            "create    dashboard Service overview",
        ])
        self.assertIn("plan: 5 create, 0 update, 0 unchanged, 0 unmanaged", out)
        self.assertEqual(self.server.sent("POST", "PUT", "DELETE", "PATCH"), [])

    def test_apply_calls_in_order_pipelines_monitors_dashboards(self):
        self.apply()
        self.assertEqual(self.server.sent("POST", "PUT"), [
            "POST /api/v1/logs/config/pipelines",
            "POST /api/v1/monitor",
            "POST /api/v1/monitor",
            "POST /api/v1/monitor",
            "POST /api/v1/dashboard",
        ])

    def test_apply_prints_ids_and_names_only(self):
        lines = object_lines(self.apply())
        self.assertEqual(len(lines), 5)
        for line in lines:
            self.assertRegex(line, r"^created   (pipeline|monitor|dashboard) "
                                   r"[A-Za-z: -]+ id=[A-Za-z0-9-]+$")

    def test_monitor_ids_are_substituted_into_the_dashboard(self):
        self.apply()
        ids = {m["name"]: str(m["id"]) for m in self.server.monitors}
        widgets = self.server.bodies("POST", "/api/v1/dashboard")[0]["widgets"]
        self.assertEqual([w["definition"].get("alert_id") for w in widgets],
                         [None, ids["silence: source-a"], ids["silence: source-b"], None])
        self.assertNotIn("MONITOR_ID", repr(self.server.dashboards))

    def test_the_handle_is_substituted_into_every_monitor_message(self):
        self.apply()
        for body in self.server.bodies("POST", "/api/v1/monitor"):
            self.assertTrue(body["message"].endswith(" @" + ADDRESS), body["name"])
            self.assertNotIn("{{", body["message"])

    def test_the_mark_is_added_to_everything_created(self):
        self.apply()
        pipeline = self.server.bodies("POST", "/api/v1/logs/config/pipelines")[0]
        self.assertEqual(pipeline["tags"], [MARK])
        for body in self.server.bodies("POST", "/api/v1/monitor"):
            self.assertEqual(body["tags"], [MARK])
        dashboard = self.server.bodies("POST", "/api/v1/dashboard")[0]
        self.assertEqual(dashboard["description"].splitlines()[-1], MARK)
        self.assertNotIn("tags", dashboard)  # a dashboard's tags are team names only
        self.assertNotIn("name", dashboard)

    def test_file_tags_are_kept_beside_the_mark(self):
        with ConfigCopy() as config:
            config.change("datadog/monitors.json", lambda d: d[1].update(tags=["team:example"]))
            self.apply(config=config.path)
            lines = object_lines(self.plan(config=config.path))
        self.assertEqual(self.server.monitors[2]["tags"], [MARK, "team:example"])
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_silence_monitors_are_generated_one_per_source(self):
        self.apply()
        first, second, errors = self.server.bodies("POST", "/api/v1/monitor")
        self.assertEqual(first["name"], "silence: source-a")
        self.assertEqual(first["query"], 'logs("@source:source-a").index("*")'
                                         '.rollup("count").last("10m") < 30')
        self.assertEqual(second["query"], 'logs("@source:source-b").index("*")'
                                          '.rollup("count").last("10m") < 5')
        for body, threshold in ((first, 30), (second, 5)):
            self.assertEqual(body["type"], "log alert")
            self.assertEqual(body["options"], {
                "evaluation_delay": 300, "on_missing_data": "show_and_notify_no_data",
                "thresholds": {"critical": threshold}})
            for key in ("queryFrom", "sourceFacet", "index"):
                self.assertNotIn(key, body)
        self.assertEqual(errors["name"], "errors")

    def test_silence_monitors_follow_any_set_of_sources(self):
        with ConfigCopy() as config:
            config.change("sources.json", lambda d: d.update(
                windowMinutes=30, sources=[{"name": "only-one", "expectedLines": 2.5}]))
            config.change("datadog/monitors.json",
                          lambda d: d[0].update(sourceFacet="service", index="main"))
            config.change("datadog/dashboards.json", lambda d: d[0].update(widgets=[]))
            self.apply(config=config.path)
        bodies = self.server.bodies("POST", "/api/v1/monitor")
        self.assertEqual([b["name"] for b in bodies], ["silence: only-one", "errors"])
        self.assertEqual(bodies[0]["query"], 'logs("service:only-one").index("main")'
                                             '.rollup("count").last("30m") < 1.25')
        self.assertEqual(bodies[0]["options"]["thresholds"], {"critical": 1.25})

    def test_idempotence_second_plan_is_all_unchanged(self):
        check_idempotent(self)

    def test_second_apply_writes_nothing(self):
        self.apply()
        before = len(self.server.sent("POST", "PUT"))
        out = self.apply()
        self.assertEqual(len(self.server.sent("POST", "PUT")), before)
        self.assertIn("apply: 0 created, 0 updated, 5 unchanged, 0 unmanaged", out)

    def test_echoed_fields_are_ignored(self):
        self.apply()
        self.server.time_passes()  # state and modification times move by themselves
        lines = object_lines(self.plan())
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_only_the_echoed_fields_are_ignored(self):
        self.apply()
        s = self.server
        s.pipelines[0]["filter"]["query"] = "changed by hand"
        s.pipelines[0]["is_enabled"] = False  # false is a value here, not an absence
        s.monitors[0]["options"]["evaluation_delay"] = 600
        s.monitors[1]["priority"] = 2
        s.monitors[2]["message"] = "changed by hand"
        s.dashboards[0]["widgets"][0]["definition"]["title"] = "Renamed by hand"
        s.dashboards[0]["widgets"][3]["layout"] = {"x": 0, "y": 0, "width": 4, "height": 2}
        self.assertEqual(object_lines(self.plan()), [
            "update    pipeline service-logs: filter.query, is_enabled",
            "update    monitor silence: source-a: options.evaluation_delay",
            "update    monitor silence: source-b: priority",
            "update    monitor errors: message",
            "update    dashboard Service overview: widgets[0].definition.title, widgets[3].layout",
        ])

    def test_a_tag_added_by_hand_is_a_difference(self):
        self.apply()
        self.server.monitors[0]["tags"] = [MARK, "added-by-hand"]
        self.assertIn("update    monitor silence: source-a: tags", self.plan())

    def test_apply_updates_by_id_and_a_plan_is_then_unchanged(self):
        self.apply()
        s = self.server
        s.pipelines[0]["filter"]["query"] = "changed by hand"
        s.monitors[2]["message"] = "changed by hand"
        s.dashboards[0]["widgets"][0]["definition"]["title"] = "Renamed by hand"
        out = self.apply()
        self.assertIn("apply: 0 created, 3 updated, 2 unchanged, 0 unmanaged", out)
        self.assertEqual(s.sent("PUT"), [
            "PUT /api/v1/logs/config/pipelines/%s" % s.pipelines[0]["id"],
            "PUT /api/v1/monitor/%s" % s.monitors[2]["id"],
            "PUT /api/v1/dashboard/%s" % s.dashboards[0]["id"],
        ])
        lines = object_lines(self.plan())
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_unmanaged_objects_are_listed_and_never_changed(self):
        s = self.server
        s.pipelines.append({"id": "p-other", "name": "made by an integration",
                            "is_read_only": True, "type": "integration", "processors": []})
        s.monitors.append({"id": 3, "name": "old monitor", "type": "metric alert",
                           "query": "avg(last_5m):avg:system.load.1{*} > 4", "tags": []})
        s.dashboards.append({"id": "d-other", "title": "Old dashboard", "widgets": [],
                             "description": "mentions %s inside a sentence" % MARK,
                             "layout_type": "ordered"})
        before = copy.deepcopy((s.pipelines[0], s.monitors[0], s.dashboards[0]))
        expected = [
            "unmanaged pipeline made by an integration " + LEFT,
            "unmanaged monitor old monitor " + LEFT,
            "unmanaged dashboard Old dashboard " + LEFT,
        ]
        for out in (self.plan(), self.apply(), self.plan()):
            self.assertEqual([l for l in object_lines(out) if l.startswith("unmanaged")], expected)
        self.assertEqual((s.pipelines[0], s.monitors[0], s.dashboards[0]), before)
        self.assertEqual(s.sent("DELETE", "PATCH", "PUT"), [])
        self.assertEqual([len(s.pipelines), len(s.monitors), len(s.dashboards)], [2, 4, 2])
        # An unmarked dashboard is not even read in full.
        self.assertNotIn("GET /api/v1/dashboard/d-other", s.sent("GET"))

    def test_an_unmarked_object_with_a_managed_name_is_left_alone(self):
        check_unmarked_twins_left_alone(self)

    def test_a_plan_shows_the_unmarked_twin_beside_the_create(self):
        self.add_unmarked_twins()
        lines = object_lines(self.plan())
        self.assertIn("create    monitor errors", lines)
        self.assertIn("unmanaged monitor errors " + LEFT, lines)

    def test_two_marked_objects_with_one_name_are_refused(self):
        self.apply()
        self.server.monitors.append(dict(self.server.monitors[0], id=99))
        writes = len(self.server.sent("POST", "PUT"))
        code, out = run_engine(self.url, "apply")
        self.assertEqual(code, 2, out)
        self.assertIn("refused:", out)
        self.assertEqual(len(self.server.sent("POST", "PUT")), writes)

    def test_dashboards_are_listed_page_by_page(self):
        self.apply()
        for number in range(205):
            self.server.dashboards.append({"id": "d-%d" % number, "title": "Other %d" % number,
                                           "description": "", "layout_type": "ordered"})
        out = self.plan()
        self.assertIn("unchanged dashboard Service overview", out)
        self.assertIn("plan: 0 create, 0 update, 5 unchanged, 205 unmanaged", out)

    def test_wrong_keys_change_nothing(self):
        for keys in ({"api_key": "not-the-key"}, {"app_key": "not-the-key"}):
            code, out = run_engine(self.url, "apply", **keys)
            self.assertEqual(code, 1, out)
            self.assertIn("HTTP 403", out)
        self.assertEqual(self.server.pipelines, [])


class Secrets(WithSimulatedApi):
    def test_refuses_without_either_key_or_the_address(self):
        typed = {
            "no API key was entered": "\n%s\n%s\n" % (APP_KEY, ADDRESS),
            "no application key was entered": "%s\n\n%s\n" % (API_KEY, ADDRESS),
            "no alert address was entered": "%s\n%s\n\n" % (API_KEY, APP_KEY),
        }
        for reason, lines in typed.items():
            for mode in ("plan", "apply"):
                code, out = run_script(self.url, mode, typed=lines)
                self.assertEqual(code, 2, out)
                self.assertIn("refused: " + reason, out)
        code, out = run_script(self.url, "apply", typed="%s\n" % API_KEY)  # input ends early
        self.assertEqual(code, 2, out)
        self.assertEqual(self.server.requests, [])

    def test_the_engine_itself_refuses_an_empty_secret(self):
        for empty in ({"api_key": ""}, {"app_key": "  "}, {"address": ""}):
            code, out = run_engine(self.url, "apply", **empty)
            self.assertEqual(code, 2, out)
            self.assertIn("refused:", out)
        self.assertEqual(self.server.requests, [])

    def test_invalid_files_stop_the_script_before_anything_is_sent(self):
        with ConfigCopy() as config:
            config.change("datadog/monitors.json",
                          lambda d: d[1]["options"].update(evaluation_delay=60))
            code, out = run_script(self.url, "apply", config=config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL monitor-delay", out)
        self.assertEqual(self.server.requests, [])

    def test_the_script_reads_secrets_at_the_keyboard_without_echo(self):
        with open(helpers_datadog.APPLY, encoding="utf-8") as handle:
            script = handle.read()
        self.assertEqual(
            len(re.findall(r"^IFS= read -rs (api_key|app_key|address)", script, re.M)), 3)
        self.assertIsNone(re.search(r"^\s*(export|set -x)\b", script, re.M))

    def test_no_secret_in_any_output_line_of_the_script(self):
        outputs = [run_script(self.url, "plan")[1], run_script(self.url, "apply")[1],
                   run_script(self.url, "plan")[1]]
        self.server.monitors[0]["message"] = "changed by hand"
        self.server.fail = ("PUT", "/api/v1/monitor", 400,
                            "rejected, keys %s %s, handle @%s" % (API_KEY, APP_KEY, ADDRESS))
        code, failed = run_script(self.url, "apply")
        self.assertEqual(code, 1, failed)
        self.assertIn(engine.SCRUBBED, failed)
        for output in outputs + [failed]:
            self.assertTrue(output.strip())
            for line in output.splitlines():
                for secret in helpers_datadog.SECRETS:
                    self.assertNotIn(secret, line)

    def test_no_secret_in_output_when_the_api_repeats_them(self):
        check_no_secret_in_output(self)

    def test_the_keys_go_out_only_as_headers(self):
        self.apply()
        for request in self.server.requests:
            sent = "%s %r" % (request["path"], request["body"])
            self.assertNotIn(API_KEY, sent)
            self.assertNotIn(APP_KEY, sent)

    def test_the_address_reaches_only_monitor_messages(self):
        self.apply()
        for request in self.server.requests:
            body = dict(request["body"] or {})
            if request["path"] == "/api/v1/monitor":
                body.pop("message", None)
            self.assertNotIn(ADDRESS, "%s %r" % (request["path"], body))


class Site(WithSimulatedApi):
    def test_the_api_address_comes_from_the_site_file(self):
        for site in backend_datadog.SITES:
            with ConfigCopy() as config:
                config.write("datadog/site.json", {"site": site})
                self.assertEqual(run_api_url(config.path), (0, "https://api.%s\n" % site))

    def test_an_unknown_site_is_refused(self):
        for site in ("example.invalid", "datadoghq.com.example.invalid", "", None):
            with ConfigCopy() as config:
                config.write("datadog/site.json", {"site": site})
                code, out = run_api_url(config.path)
            self.assertEqual(code, 2, out)
            self.assertIn("refused:", out)

    def test_the_engine_has_no_default_address(self):
        code, out = run_engine(None, "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("the API address must be https", out)
        self.assertEqual(self.server.requests, [])

    def test_an_address_from_the_environment_is_shown(self):
        code, out = run_script(self.url, "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("note: API address taken from DATADOG_API_URL: %s" % self.url, out)


class NegativeControls(WithSimulatedApi):
    """Each safeguard switched off in turn: the check that guards it must fail."""

    def test_control_scrubbing_off_fails_the_secret_check(self):
        with self.assertRaises(AssertionError) as caught:
            check_no_secret_in_output(self, control="no-scrub")
        self.assertIn("the API key is in an output line", str(caught.exception))

    def test_control_comparing_an_echoed_field_fails_idempotence(self):
        with self.assertRaises(AssertionError) as caught:
            check_idempotent(self, control="compare-echo")
        message = str(caught.exception)
        self.assertIn("second plan is not all unchanged", message)
        self.assertIn("update    monitor silence: source-a: modified", message)

    def test_control_matching_by_name_alone_changes_an_unmarked_object(self):
        with self.assertRaises(AssertionError) as caught:
            check_unmarked_twins_left_alone(self, control="no-mark-required")
        self.assertIn("an unmarked object was changed", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
