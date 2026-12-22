"""Plan and apply against the simulated Axiom API. Nothing here leaves this machine."""

import re
import unittest

import helpers
from helpers import ADDRESS, TOKEN, ConfigCopy, object_lines, run_engine, run_script
from simulated_axiom import SimulatedAxiom

import engine
import transport


class WithSimulatedApi(unittest.TestCase):
    def setUp(self):
        self.server = SimulatedAxiom(TOKEN)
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


# --- checks shared by a test and its negative control -----------------------

def check_idempotent(case, control=None):
    """After an apply, a second plan must call every object unchanged."""
    case.apply()
    code, out = run_engine(case.url, "plan", control=control)
    case.assertEqual(code, 0, out)
    lines = object_lines(out)
    case.assertEqual(len(lines), 7, out)
    moved = [line for line in lines if not line.startswith("unchanged ")]
    case.assertEqual(moved, [], "second plan is not all unchanged")


def check_no_secret_in_output(case, control=None):
    """Even when the API's own error repeats both secrets, no output line holds either."""
    case.server.fail = ("POST", "/v2/monitors", 400,
                        "rejected, token %s, address %s" % (TOKEN, ADDRESS))
    code, out = run_engine(case.url, "apply", control=control)
    case.assertEqual(code, 1, out)
    case.assertIn("HTTP 400", out)
    for line in out.splitlines():
        case.assertNotIn(TOKEN, line, "the token is in an output line")
        case.assertNotIn(ADDRESS, line, "the alert address is in an output line")
    case.assertIn(engine.SCRUBBED, out)


class PlanApply(WithSimulatedApi):
    def test_first_plan_lists_every_object_as_create_and_sends_nothing(self):
        out = self.plan()
        self.assertEqual(object_lines(out), [
            "create    dataset service-logs",
            "create    notifier team-email",
            "create    view service-problems",
            "create    monitor silence",
            "create    monitor errors",
            "create    monitor promise",
            "create    dashboard Service overview",
        ])
        self.assertIn("plan: 7 create, 0 update, 0 unchanged, 0 unmanaged", out)
        self.assertEqual(self.server.sent("POST", "PUT", "DELETE", "PATCH"), [])

    def test_a_plan_that_would_create_a_view_says_the_token_needs_access_to_it(self):
        lines = self.plan().splitlines()
        notes = [line for line in lines if line.startswith("note ")]
        self.assertEqual(len(notes), 1, lines)
        self.assertTrue(notes[0].startswith(
            "note      view service-problems: new; the token needs query access to this view"),
            notes[0])
        self.assertEqual(lines.index(notes[0]), lines.index("create    view service-problems") + 1)

    def test_the_note_is_absent_when_no_view_would_be_created(self):
        applied = self.apply()
        self.assertNotIn("note ", applied)  # an apply prints what it did, not the note
        self.assertNotIn("note ", self.plan())
        with ConfigCopy() as config:  # a view that only changes is no new view
            config.change("axiom/views.json", lambda d: d[0].update(description="Changed."))
            out = self.plan(config=config.path)
        self.assertIn("update    view service-problems: description", out)
        self.assertNotIn("note ", out)

    def test_apply_calls_in_order_dataset_notifier_views_monitors_dashboard(self):
        self.apply()
        self.assertEqual(self.server.sent("POST", "PUT"), [
            "POST /v2/datasets",
            "POST /v2/notifiers",
            "POST /v2/views",
            "POST /v2/monitors",
            "POST /v2/monitors",
            "POST /v2/monitors",
            "POST /v2/dashboards",
        ])

    def test_apply_prints_ids_and_names_only(self):
        out = self.apply()
        lines = object_lines(out)
        self.assertEqual(len(lines), 7, out)
        for line in lines:
            self.assertRegex(line, r"^created   (dataset|notifier|view|monitor|dashboard) "
                                   r"[A-Za-z -]+ id=[A-Za-z0-9-]+$")

    def test_ids_and_the_address_are_substituted(self):
        self.apply()
        notifier_id = self.server.notifiers[0]["id"]
        monitors = self.server.bodies("POST", "/v2/monitors")
        self.assertEqual(len(monitors), 3)
        for body in monitors:
            self.assertEqual(body["notifierIds"], [notifier_id])
            self.assertNotIn("notifiers", body)  # the names stay in the file
            self.assertNotIn("queryFrom", body)
        notifier = self.server.bodies("POST", "/v2/notifiers")[0]
        self.assertEqual(notifier["properties"]["email"]["emails"], [ADDRESS])

    def test_silence_monitor_is_generated_from_the_sources_file(self):
        self.apply()
        silence = self.server.bodies("POST", "/v2/monitors")[0]
        self.assertEqual(silence["name"], "silence")
        self.assertEqual(silence["rangeMinutes"], 10)
        self.assertTrue(silence["alertOnNoData"])
        self.assertEqual(
            silence["aplQuery"],
            "['service-logs'] | summarize "
            "ratio_0 = todouble(countif(['source'] == \"source-a\")) / 60, "
            "ratio_1 = todouble(countif(['source'] == \"source-b\")) / 10 "
            "| project quietest = min_of(ratio_0, ratio_1)")

    def test_silence_query_follows_any_set_of_sources(self):
        with ConfigCopy() as config:
            config.change("sources.json", lambda d: d.update(
                windowMinutes=30,
                sources=[{"name": "only-one", "expectedLines": 2.5}]))
            self.apply(config=config.path)
        silence = self.server.bodies("POST", "/v2/monitors")[0]
        self.assertEqual(silence["rangeMinutes"], 30)
        self.assertEqual(
            silence["aplQuery"],
            "['service-logs'] | summarize "
            "ratio_0 = todouble(countif(['source'] == \"only-one\")) / 2.5 "
            "| project quietest = ratio_0")

    def test_idempotence_second_plan_is_all_unchanged(self):
        check_idempotent(self)

    def test_second_apply_writes_nothing(self):
        self.apply()
        before = len(self.server.sent("POST", "PUT"))
        out = self.apply()
        self.assertEqual(len(self.server.sent("POST", "PUT")), before)
        self.assertIn("apply: 0 created, 0 updated, 7 unchanged, 0 unmanaged", out)

    def test_echoed_fields_are_ignored(self):
        self.apply()
        self.server.edit_in_ui()  # adds "modified" and fixed times to every chart
        lines = object_lines(self.plan())
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_only_the_echoed_fields_are_ignored(self):
        self.apply()
        s = self.server
        s.notifiers[0]["properties"]["email"]["emails"] = ["someone-else"]
        s.views[0]["aplQuery"] = "['service-logs'] | where true"
        s.monitors[0]["threshold"] = 0.9
        s.monitors[1]["unlistedField"] = "set by hand"
        s.monitors[2]["resolvable"] = True  # true against absent is a difference
        s.dashboards[0]["dashboard"]["charts"][0]["name"] = "Renamed by hand"
        s.dashboards[0]["dashboard"]["charts"][1]["query"]["unlistedField"] = 1
        self.assertEqual(object_lines(self.plan()), [
            "unchanged dataset service-logs (create-only)",
            "update    notifier team-email: properties.email.emails[0]",
            "update    view service-problems: aplQuery",
            "update    monitor silence: threshold",
            "update    monitor errors: unlistedField",
            "update    monitor promise: resolvable",
            "update    dashboard Service overview: charts[0].name, charts[1].query.unlistedField",
        ])

    def test_apply_updates_by_id_and_a_plan_is_then_unchanged(self):
        self.apply()
        s = self.server
        s.notifiers[0]["properties"]["email"]["emails"] = ["someone-else"]
        s.views[0]["aplQuery"] = "['service-logs'] | where true"
        s.monitors[0]["threshold"] = 0.9
        s.dashboards[0]["dashboard"]["charts"][0]["name"] = "Renamed by hand"
        out = self.apply()
        self.assertIn("apply: 0 created, 4 updated, 3 unchanged, 0 unmanaged", out)
        self.assertEqual(s.sent("PUT"), [
            "PUT /v2/notifiers/%s" % s.notifiers[0]["id"],
            "PUT /v2/views/service-problems",
            "PUT /v2/monitors/%s" % s.monitors[0]["id"],
            "PUT /v2/dashboards/uid/%s" % s.dashboards[0]["uid"],
        ])
        dashboard_put = [r["body"] for r in s.requests if r["method"] == "PUT"][-1]
        self.assertEqual(dashboard_put["version"], 1)  # the version read, not "overwrite"
        self.assertNotIn("overwrite", dashboard_put)
        lines = object_lines(self.plan())
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_a_false_boolean_in_a_file_equals_its_absence_in_the_answer(self):
        with ConfigCopy() as config:
            config.change("axiom/monitors.json", lambda d: d[0].update(disabled=False))
            self.apply(config=config.path)
            lines = object_lines(self.plan(config=config.path))
        self.assertTrue(all(line.startswith("unchanged ") for line in lines), lines)

    def test_the_dataset_is_create_only(self):
        self.apply()
        self.server.datasets[0]["description"] = "changed by hand"
        out = self.apply()
        self.assertIn("unchanged dataset service-logs (create-only)", out)
        self.assertEqual(self.server.sent("PUT"), [])
        self.assertEqual(self.server.datasets[0]["description"], "changed by hand")

    def test_unmanaged_objects_are_listed_and_never_deleted(self):
        s = self.server
        s.datasets.append({"id": "other-dataset", "name": "other-dataset"})
        s.notifiers.append({"id": "n-old", "name": "old-notifier", "properties": {}})
        s.views.append({"name": "old-view", "aplQuery": "['other-dataset']"})
        s.monitors.append({"id": "m-old", "name": "old-monitor", "type": "Threshold"})
        s.dashboards.append({"uid": "u-old", "id": "d-old", "type": "managed", "version": 3,
                             "dashboard": {"name": "Old dashboard", "charts": [], "layout": []}})
        s.dashboards.append({"uid": "generated", "id": "generated", "type": "integration",
                             "dashboard": {"name": "Generated by Axiom", "charts": []}})
        expected = [
            "unmanaged dataset other-dataset (listed only; nothing is ever deleted)",
            "unmanaged notifier old-notifier (listed only; nothing is ever deleted)",
            "unmanaged view old-view (listed only; nothing is ever deleted)",
            "unmanaged monitor old-monitor (listed only; nothing is ever deleted)",
            "unmanaged dashboard Old dashboard (listed only; nothing is ever deleted)",
        ]
        for out in (self.plan(), self.apply(), self.plan()):
            self.assertEqual([l for l in object_lines(out) if l.startswith("unmanaged")], expected)
        self.assertEqual(s.sent("DELETE", "PATCH"), [])
        self.assertEqual(s.sent("PUT"), [])
        self.assertEqual([len(s.datasets), len(s.notifiers), len(s.views), len(s.monitors),
                          len(s.dashboards)], [2, 2, 2, 4, 3])
        self.assertEqual(s.monitors[0], {"id": "m-old", "name": "old-monitor", "type": "Threshold"})
        self.assertEqual(s.dashboards[0]["version"], 3)

    def test_a_live_name_cannot_forge_an_output_line(self):
        self.server.monitors.append({"id": "m-odd", "type": "Threshold",
                                     "name": "odd\nunchanged monitor forged\x1b[2K"})
        lines = self.plan().splitlines()
        self.assertIn("unmanaged monitor odd?unchanged monitor forged?[2K "
                      "(listed only; nothing is ever deleted)", lines)
        self.assertEqual([line for line in lines if line.startswith("unchanged")], [])

    def test_two_live_objects_with_one_name_are_refused(self):
        self.apply()
        self.server.monitors.append(dict(self.server.monitors[0], id="m-twin"))
        writes = len(self.server.sent("POST", "PUT"))
        code, out = run_engine(self.url, "apply")
        self.assertEqual(code, 2, out)
        self.assertIn("refused:", out)
        self.assertEqual(len(self.server.sent("POST", "PUT")), writes)

    def test_a_wrong_token_changes_nothing(self):
        code, out = run_engine(self.url, "apply", token="not-the-token")
        self.assertEqual(code, 1, out)
        self.assertIn("HTTP 401", out)
        self.assertEqual(self.server.datasets, [])


class Secrets(WithSimulatedApi):
    def test_refuses_without_a_token(self):
        code, out = run_script(self.url, "apply", typed="\n%s\n" % ADDRESS)
        self.assertEqual(code, 2, out)
        self.assertIn("refused: no token was entered", out)
        self.assertEqual(self.server.requests, [])

    def test_refuses_without_an_alert_address(self):
        for typed in ("%s\n\n" % TOKEN, "%s\n" % TOKEN):
            code, out = run_script(self.url, "plan", typed=typed)
            self.assertEqual(code, 2, out)
            self.assertIn("refused: no alert address was entered", out)
        self.assertEqual(self.server.requests, [])

    def test_the_engine_itself_refuses_an_empty_secret(self):
        for token, address in (("", ADDRESS), (TOKEN, ""), ("   ", ADDRESS)):
            code, out = run_engine(self.url, "apply", token=token, address=address)
            self.assertEqual(code, 2, out)
            self.assertIn("refused:", out)
        self.assertEqual(self.server.requests, [])

    def test_invalid_files_stop_the_script_before_anything_is_sent(self):
        with ConfigCopy() as config:
            config.change("axiom/monitors.json", lambda d: d[0].update(notifiers=["nobody"]))
            code, out = run_script(self.url, "apply", config=config.path)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL monitor-notifier", out)
        self.assertEqual(self.server.requests, [])

    def test_the_script_reads_secrets_at_the_keyboard_without_echo(self):
        with open(helpers.APPLY, encoding="utf-8") as handle:
            script = handle.read()
        self.assertEqual(len(re.findall(r"^IFS= read -rs (token|address)", script, re.M)), 2)
        self.assertIsNone(re.search(r"^\s*(export|set -x)\b", script, re.M))

    def test_no_secret_in_any_output_line_of_the_script(self):
        outputs = [run_script(self.url, "plan")[1], run_script(self.url, "apply")[1],
                   run_script(self.url, "plan")[1]]
        self.server.notifiers[0]["properties"]["email"]["emails"] = ["someone-else"]
        self.server.fail = ("PUT", "/v2/notifiers", 400,
                            "rejected, token %s, address %s" % (TOKEN, ADDRESS))
        code, failed = run_script(self.url, "apply")
        self.assertEqual(code, 1, failed)
        self.assertIn(engine.SCRUBBED, failed)
        for output in outputs + [failed]:
            self.assertTrue(output.strip())
            for line in output.splitlines():
                self.assertNotIn(TOKEN, line)
                self.assertNotIn(ADDRESS, line)

    def test_no_secret_in_output_when_the_api_repeats_them(self):
        check_no_secret_in_output(self)

    def test_the_token_goes_out_only_as_the_bearer_header(self):
        self.apply()
        for request in self.server.requests:
            self.assertNotIn(TOKEN, "%s %r" % (request["path"], request["body"]))


class NegativeControls(WithSimulatedApi):
    """Each safeguard switched off in turn: the check that guards it must fail."""

    def test_control_scrubbing_off_fails_the_secret_check(self):
        with self.assertRaises(AssertionError) as caught:
            check_no_secret_in_output(self, control="no-scrub")
        self.assertIn("the token is in an output line", str(caught.exception))

    def test_control_comparing_an_echoed_field_fails_idempotence(self):
        with self.assertRaises(AssertionError) as caught:
            check_idempotent(self, control="compare-echo")
        message = str(caught.exception)
        self.assertIn("second plan is not all unchanged", message)
        self.assertIn("update    monitor silence: updatedAt", message)


class Transport(WithSimulatedApi):
    def test_the_client_cannot_delete(self):
        api = transport.Api(self.url, {"Authorization": "Bearer " + TOKEN})
        for method in ("DELETE", "PATCH", "delete"):
            with self.assertRaises(transport.ApiError):
                api.request(method, "/v2/monitors/any")
        self.assertEqual(self.server.requests, [])

    def test_plain_http_is_refused_except_to_this_machine(self):
        with self.assertRaises(transport.ApiError):
            transport.Api("http://api.example.invalid", {})
        transport.Api("https://api.example.invalid", {})


class Differences(unittest.TestCase):
    def test_paths_are_named_and_values_are_not(self):
        want = {"a": 1, "b": {"c": [1, {"d": "x"}]}, "e": "same"}
        have = {"a": 2, "b": {"c": [1, {"d": "y"}]}, "e": "same"}
        self.assertEqual(engine.differences(want, have), ["a", "b.c[1].d"])

    def test_false_equals_absent_only_when_the_backend_says_so(self):
        self.assertEqual(engine.differences({"x": False}, {}, omits_false=True), [])
        self.assertEqual(engine.differences({}, {"x": False}, omits_false=True), [])
        self.assertEqual(engine.differences({"x": False}, {}), ["x"])

    def test_nothing_else_equals_absent(self):
        for value in (True, 0, "", None, [], {}):
            self.assertEqual(engine.differences({"x": value}, {}, omits_false=True), ["x"])
            self.assertEqual(engine.differences({}, {"x": value}, omits_false=True), ["x"])

    def test_true_is_not_one_and_lists_compare_by_length(self):
        self.assertEqual(engine.differences({"x": True}, {"x": 1}), ["x"])
        self.assertEqual(engine.differences({"x": [1, 2]}, {"x": [1]}), ["x"])


if __name__ == "__main__":
    unittest.main()
