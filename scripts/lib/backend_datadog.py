"""The Datadog backend: one module, everything the engine needs to know about Datadog.

Files, under the --config directory:
  sources.json              each source and the lines expected per window
  datadog/site.json         which Datadog site the organisation is on
  datadog/notify.json       the notification handle, with a placeholder for the address
  datadog/pipelines.json    list of log pipelines
  datadog/monitors.json     list of monitors
  datadog/dashboards.json   list of dashboards

Identity. A Datadog name is not unique, so the name alone identifies nothing.
Every object these files create carries a mark the scripts add, and identity
is the name among the objects carrying that mark. An object without the mark
is never matched, so never changed; it is listed as unmanaged.

Paths, fields and headers follow Datadog's API reference
(https://docs.datadoghq.com/api/latest/), read 2026-12-22. Nothing here has
been run against a live Datadog organisation.
"""

import copy
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checks  # noqa: E402
from engine import Kind, Refusal  # noqa: E402

NAME = "datadog"
# There is no default address: the site is configuration. The calling script
# reads datadog/site.json and sets this variable; without it the engine stops.
DEFAULT_URL = ""
URL_ENV = "DATADOG_API_URL"
# Secret name -> the environment variable the calling script sets for one command.
SECRETS = {"api_key": "DD_API_KEY", "app_key": "DD_APP_KEY", "alert_address": "ALERT_ADDRESS"}
# Datadog's keys are plain hex, which the long-hex rule catches. These catch
# the lines a key is usually pasted in with.
TOKEN_PREFIXES = ("DD-API-KEY", "DD-APPLICATION-KEY", "DD_API_KEY=", "DD_APP_KEY=")
OMITS_FALSE = False

# The site parameters Datadog documents; the API host is "api." + the site.
SITES = ("datadoghq.com", "us3.datadoghq.com", "us5.datadoghq.com", "datadoghq.eu",
         "ap1.datadoghq.com", "ap2.datadoghq.com", "uk1.datadoghq.com",
         "ddog-gov.com", "us2.ddog-gov.com")

# The mark. Pipelines and monitors carry it as a tag. A dashboard's tags may
# only be team names, so a dashboard carries it as the last line of its
# description, where the dashboard list also shows it.
MANAGED_TAG = "managed-by:monitoring-as-code"

# In a monitor's message, where the notification handle goes; notify.json says
# what the handle is, and there the address typed at the keyboard goes.
NOTIFY_PLACEHOLDER = "{{NOTIFY}}"
ADDRESS_PLACEHOLDER = "{{ALERT_ADDRESS}}"
# In a dashboard, replaced by the id of the managed monitor of that name.
MONITOR_ID = re.compile(r"\{\{MONITOR_ID:([^{}]+)\}\}")
NOT_YET = "(known after apply)"

# Fields Datadog sets itself and echoes back: identifiers, creation and
# modification times, creator, state. The comparison ignores these and only
# these. Each is marked read-only in the reference, except matching_downtimes
# (state) and the last three of "monitor", which the reference's table does
# not list but which are of the same kinds.
ECHOED = {
    "pipeline": ("id", "is_read_only", "type"),
    "monitor": ("id", "created", "creator", "deleted", "modified", "multi",
                "overall_state", "state", "matching_downtimes",
                "org_id", "created_at", "overall_state_modified"),
    "dashboard": ("id", "url", "author_handle", "author_name", "created_at",
                  "modified_at", "archived_at", "experience_type"),
    "widget": ("id",),
}

MIN_EVALUATION_DELAY = 300  # seconds
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\Z")
SAFE_FACET = re.compile(r"^@?[A-Za-z_][A-Za-z0-9_.]*\Z")
SAFE_INDEX = re.compile(r"^(\*|[A-Za-z0-9][A-Za-z0-9_-]*)\Z")


def headers(secrets):
    return {"DD-API-KEY": secrets["api_key"], "DD-APPLICATION-KEY": secrets["app_key"]}


class Untagged:
    """The name of a live object that does not carry the mark.

    It equals nothing, so no file can ever match the object and change it; it
    prints as the name with the reason it is left alone.
    """

    def __init__(self, name):
        self._name = name

    def __str__(self):
        return "%s (not marked %s)" % (self._name, MANAGED_TAG)


def _path(config, name):
    return os.path.join(config, name)


def _read(config, name):
    try:
        with open(_path(config, name), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise Refusal("%s cannot be read (%s); run the validator" % (name, type(error).__name__))


def _without(obj, fields):
    return {key: value for key, value in obj.items() if key not in fields}


def _quote(identifier):
    return urllib.parse.quote(str(identifier), safe="")


def _tagged(tags):
    """The tags with the mark among them, in one fixed order."""
    return sorted(set(list(tags or []) + [MANAGED_TAG]))


def _has_tag(obj):
    return MANAGED_TAG in (obj.get("tags") or [])


def _replace(value, edit):
    """`value` with `edit` applied to every string inside it."""
    if isinstance(value, dict):
        return {key: _replace(sub, edit) for key, sub in value.items()}
    if isinstance(value, list):
        return [_replace(sub, edit) for sub in value]
    if isinstance(value, str):
        return edit(value)
    return value


def api_url(config):
    """The API address for the site the config names."""
    data = _read(config, "datadog/site.json")
    site = data.get("site") if isinstance(data, dict) else None
    if site not in SITES:
        raise Refusal("datadog/site.json does not name a Datadog site")
    return "https://api." + site


# --- the silence monitors, generated from sources.json ----------------------

def sources_problems(data):
    """What is wrong with a parsed sources.json, for Datadog's use of it."""
    if not isinstance(data, dict):
        return ["must be an object"]
    problems = []
    if not isinstance(data.get("sourceField"), str) or not SAFE_FACET.match(data["sourceField"]):
        problems.append("sourceField must be a plain field name")
    window = data.get("windowMinutes")
    if isinstance(window, bool) or not isinstance(window, int) or not 1 <= window <= 2880:
        problems.append("windowMinutes must be a whole number of minutes, 1 to 2880")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        return problems + ["sources must be a list with at least one source"]
    seen = set()
    for index, source in enumerate(sources):
        name = source.get("name") if isinstance(source, dict) else None
        if not isinstance(name, str) or not SAFE_NAME.match(name):
            problems.append("source %d needs a plain name" % index)
            continue
        if name in seen:
            problems.append("source %s appears more than once" % name)
        seen.add(name)
        expected = source.get("expectedLines")
        if isinstance(expected, bool) or not isinstance(expected, (int, float)) or expected <= 0:
            problems.append("source %s needs expectedLines above 0" % name)
    return problems


def generated_problems(item):
    """What is wrong with a monitor entry that is generated from the sources."""
    problems = []
    if item.get("queryFrom") != "sources":
        problems.append("queryFrom must be \"sources\"")
    if item.get("type") != "log alert":
        problems.append("a generated monitor must be of type \"log alert\"")
    if "sourceFacet" in item and not (isinstance(item["sourceFacet"], str)
                                      and SAFE_FACET.match(item["sourceFacet"])):
        problems.append("sourceFacet must be a plain facet name")
    if "index" in item and not (isinstance(item["index"], str) and SAFE_INDEX.match(item["index"])):
        problems.append("index must be a plain index name or *")
    options = item.get("options")
    if isinstance(options, dict) and "thresholds" in options:
        problems.append("thresholds come from sources.json; remove options.thresholds")
    return problems


def _number(value):
    return int(value) if float(value).is_integer() else value


def silence_monitors(item, sources):
    """One log monitor per declared source: one alert decision per source.

    Datadog's log monitor page says a monitor split by a facet with a "below"
    condition triggers for a group only while that group still has lines, or
    when every group has none; a source that stops alone would not alert. The
    form it gives for "no lines from this one" is an ungrouped monitor whose
    search names the one source. So each source gets its own monitor, counting
    its lines over the window against half of what is expected of it.
    """
    facet = item.get("sourceFacet", "@" + sources["sourceField"])
    made = []
    for source in sources["sources"]:
        threshold = _number(source["expectedLines"] / 2)
        monitor = copy.deepcopy(_without(item, ("queryFrom", "sourceFacet", "index")))
        monitor["name"] = "%s: %s" % (item["name"], source["name"])
        monitor["query"] = 'logs("%s:%s").index("%s").rollup("count").last("%dm") < %s' % (
            facet, source["name"], item.get("index", "*"), sources["windowMinutes"],
            json.dumps(threshold))
        monitor.setdefault("options", {})["thresholds"] = {"critical": threshold}
        made.append(monitor)
    return made


def monitors_from(config):
    """The monitors the files declare, generated ones written out."""
    monitors = []
    for item in _read(config, "datadog/monitors.json"):
        if "queryFrom" not in item:
            monitors.append(item)
            continue
        sources = _read(config, "sources.json")
        problems = sources_problems(sources) or generated_problems(item)
        if problems:
            raise Refusal("monitor %s cannot be generated: %s" % (item.get("name"), problems[0]))
        monitors.extend(silence_monitors(item, sources))
    return monitors


# --- the kinds, in apply order ----------------------------------------------

class Pipelines(Kind):
    name = "pipeline"
    path = "/api/v1/logs/config/pipelines"

    def desired(self, ctx):
        return _read(ctx.config, "datadog/pipelines.json")

    def live(self, api):
        return api.request("GET", self.path) or []

    def live_name(self, obj):
        return obj.get("name") if _has_tag(obj) else Untagged(obj.get("name"))

    def body(self, item, ctx):
        return dict(item, tags=_tagged(item.get("tags")))

    def comparable(self, obj):
        return dict(_without(obj, ECHOED["pipeline"]), tags=sorted(obj.get("tags") or []))

    def create(self, api, body):
        return api.request("POST", self.path, body)

    def update(self, api, obj, body):
        return api.request("PUT", "%s/%s" % (self.path, _quote(obj["id"])), body)


class Monitors(Kind):
    name = "monitor"
    path = "/api/v1/monitor"

    def desired(self, ctx):
        return monitors_from(ctx.config)

    def live(self, api):
        return api.request("GET", self.path) or []

    def live_name(self, obj):
        return obj.get("name") if _has_tag(obj) else Untagged(obj.get("name"))

    def body(self, item, ctx):
        notify = _read(ctx.config, "datadog/notify.json")
        handle = str(notify.get("handle", "")).replace(
            ADDRESS_PLACEHOLDER, ctx.secrets["alert_address"])
        body = dict(item, tags=_tagged(item.get("tags")))
        body["message"] = str(item.get("message", "")).replace(NOTIFY_PLACEHOLDER, handle)
        return body

    def comparable(self, obj):
        return dict(_without(obj, ECHOED["monitor"]), tags=sorted(obj.get("tags") or []))

    def create(self, api, body):
        return api.request("POST", self.path, body)

    def update(self, api, obj, body):
        return api.request("PUT", "%s/%s" % (self.path, _quote(obj["id"])), body)


class Dashboards(Kind):
    name = "dashboard"
    path = "/api/v1/dashboard"
    page = 100

    def desired(self, ctx):
        # A dashboard is named by its title.
        return [dict(item, name=item.get("title")) for item in
                _read(ctx.config, "datadog/dashboards.json")]

    def live(self, api):
        found, start = [], 0
        while True:
            answer = api.request("GET", "%s?count=%d&start=%d" % (self.path, self.page, start))
            batch = (answer or {}).get("dashboards") or []
            for summary in batch:
                # The list gives summaries. Only a marked dashboard is read in
                # full; an unmarked one is never compared, so never fetched.
                if self._marked(summary):
                    found.append(api.request("GET", "%s/%s" % (self.path, _quote(summary["id"]))))
                else:
                    found.append(summary)
            if len(batch) < self.page:
                return found
            start += self.page

    @staticmethod
    def _marked(obj):
        return MANAGED_TAG in (obj.get("description") or "").splitlines()

    def live_name(self, obj):
        return obj.get("title") if self._marked(obj) else Untagged(obj.get("title"))

    def body(self, item, ctx):
        def monitor_id(match):
            found = ctx.id_of("monitor", match.group(1))
            return NOT_YET if found is None else str(found)

        body = _replace(_without(item, ("name",)), lambda text: MONITOR_ID.sub(monitor_id, text))
        described = (item.get("description") or "").rstrip("\n")
        body["description"] = (described + "\n" if described else "") + MANAGED_TAG
        return body

    def comparable(self, obj):
        def strip(widgets):
            cleaned = []
            for widget in widgets:
                widget = _without(widget, ECHOED["widget"])
                inner = widget.get("definition")
                if isinstance(inner, dict) and isinstance(inner.get("widgets"), list):
                    widget["definition"] = dict(inner, widgets=strip(inner["widgets"]))
                cleaned.append(widget)
            return cleaned

        document = _without(obj, ECHOED["dashboard"])
        if isinstance(document.get("widgets"), list):
            document["widgets"] = strip(document["widgets"])
        return document

    def create(self, api, body):
        return api.request("POST", self.path, body)

    def update(self, api, obj, body):
        return api.request("PUT", "%s/%s" % (self.path, _quote(obj["id"])), body)


KINDS = (Pipelines(), Monitors(), Dashboards())


# --- offline validation ------------------------------------------------------

def _strings(value):
    if isinstance(value, dict):
        for sub in value.values():
            for text in _strings(sub):
                yield text
    elif isinstance(value, list):
        for sub in value:
            for text in _strings(sub):
                yield text
    elif isinstance(value, str):
        yield value


def validate(config, findings):
    """Every Datadog rule that can be checked without a connection."""
    label = "datadog/site.json"
    site = checks.load_json(_path(config, label), label, findings)
    if site is not None and not (isinstance(site, dict) and site.get("site") in SITES):
        findings.add("site", label, "site must be one of Datadog's documented site parameters")

    label = "datadog/notify.json"
    notify = checks.load_json(_path(config, label), label, findings)
    if notify is not None:
        handle = notify.get("handle") if isinstance(notify, dict) else None
        if not isinstance(handle, str) or handle.count("@" + ADDRESS_PLACEHOLDER) != 1:
            findings.add("notify", label, "handle must hold @%s once" % ADDRESS_PLACEHOLDER)
        elif "@" in handle.replace("@" + ADDRESS_PLACEHOLDER, ""):
            findings.add("notify", label, "handle may name no address but the placeholder")

    sources = checks.load_json(_path(config, "sources.json"), "sources.json", findings)
    sources_sound = False
    if sources is not None:
        problems = sources_problems(sources)
        for problem in problems:
            findings.add("sources", "sources.json", problem)
        sources_sound = not problems

    label = "datadog/pipelines.json"
    pipelines = checks.load_json(_path(config, label), label, findings)
    if pipelines is not None and checks.named_objects(pipelines, label, findings):
        checks.unique_names([item["name"] for item in pipelines], label, findings)
        for item in pipelines:
            processors = item.get("processors")
            first = processors[0] if isinstance(processors, list) and processors else None
            if not (isinstance(first, dict) and first.get("type") == "date-remapper"
                    and first.get("is_enabled") is True and first.get("sources")):
                findings.add("pipeline-date-first", label,
                             "pipeline %s must start with an enabled date remapper that names "
                             "the record's own timestamp" % item["name"])

    label = "datadog/monitors.json"
    monitors = checks.load_json(_path(config, label), label, findings)
    monitor_names = None
    if monitors is not None and checks.named_objects(monitors, label, findings):
        monitor_names = []
        for item in monitors:
            name = item["name"]
            if "queryFrom" in item:
                problems = generated_problems(item)
                if "query" in item:
                    problems.append("needs exactly one of query and queryFrom")
                for problem in problems:
                    findings.add("monitor-query", label, "monitor %s: %s" % (name, problem))
                if sources_sound and not problems:
                    monitor_names.extend(m["name"] for m in silence_monitors(item, sources))
            else:
                monitor_names.append(name)
                if not isinstance(item.get("query"), str) or not item["query"].strip():
                    findings.add("monitor-query", label,
                                 "monitor %s needs exactly one of query and queryFrom" % name)
            message = item.get("message")
            if not isinstance(message, str) or message.count(NOTIFY_PLACEHOLDER) != 1:
                findings.add("monitor-notify", label,
                             "monitor %s must hold %s once in its message"
                             % (name, NOTIFY_PLACEHOLDER))
            elif re.search(r"(^|\s)@\w", message):
                findings.add("monitor-notify", label,
                             "monitor %s names a handle in its message; use %s"
                             % (name, NOTIFY_PLACEHOLDER))
            options = item.get("options") if isinstance(item.get("options"), dict) else {}
            delay = options.get("evaluation_delay")
            if isinstance(delay, bool) or not isinstance(delay, int) or delay < MIN_EVALUATION_DELAY:
                findings.add("monitor-delay", label,
                             "monitor %s needs options.evaluation_delay of %d seconds or more"
                             % (name, MIN_EVALUATION_DELAY))
        checks.unique_names(monitor_names, label, findings)

    label = "datadog/dashboards.json"
    dashboards = checks.load_json(_path(config, label), label, findings)
    if dashboards is None:
        return
    if not isinstance(dashboards, list) or not all(
            isinstance(d, dict) and isinstance(d.get("title"), str) and d["title"].strip()
            for d in dashboards):
        findings.add("shape", label, "must be a list of objects that each have a title")
        return
    checks.unique_names([d["title"] for d in dashboards], label, findings, "title")
    for dashboard in dashboards:
        if "name" in dashboard:
            findings.add("shape", label, "a dashboard is named by its title; remove name")
        if dashboard.get("tags"):
            findings.add("shape", label,
                         "dashboard %s: Datadog keeps dashboard tags for team names; the mark "
                         "goes in the description by itself" % dashboard["title"])
        for text in _strings(dashboard):
            for name in MONITOR_ID.findall(text):
                if monitor_names is not None and name not in monitor_names:
                    findings.add("dashboard-monitor", label,
                                 "dashboard %s refers to a monitor the files do not declare"
                                 % dashboard["title"])


def main(argv):
    """`api-url --config DIR` prints the API address for the configured site."""
    if len(argv) != 3 or argv[0] != "api-url" or argv[1] != "--config":
        sys.stderr.write("usage: backend_datadog.py api-url --config DIR\n")
        return 2
    try:
        print(api_url(argv[2]))
    except Refusal as refusal:
        sys.stderr.write("refused: %s\n" % refusal)
        return 2
    return 0


if __name__ == "__main__":
    import backend_datadog

    sys.exit(backend_datadog.main(sys.argv[1:]))
