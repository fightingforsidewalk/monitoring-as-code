"""The Axiom backend: one module, everything the engine needs to know about Axiom.

Files, under the --config directory:
  sources.json            each source and the lines expected per window
  axiom/datasets.json     list of datasets (create-only)
  axiom/notifiers.json    list of notifiers
  axiom/views.json        list of views
  axiom/monitors.json     list of monitors
  axiom/dashboard.json    one dashboard document

The name is the identity of every object. Paths and fields follow Axiom's API
reference (https://axiom.co/docs/restapi/introduction), read 2026-12-22.
"""

import copy
import json
import os
import re
import urllib.parse

import checks
import schema
from engine import Kind, Refusal

NAME = "axiom"
DEFAULT_URL = "https://api.axiom.co"
URL_ENV = "AXIOM_API_URL"
# Secret name -> the environment variable the calling script sets for one command.
SECRETS = {"token": "AXIOM_TOKEN", "alert_address": "ALERT_ADDRESS"}
TOKEN_PREFIXES = ("xaat-", "xapt-")
# Axiom leaves false booleans out of what it returns.
OMITS_FALSE = True

# Written in notifiers.json where the alert address goes; the address itself is
# typed at the keyboard and never stored.
ADDRESS_PLACEHOLDER = "{{ALERT_ADDRESS}}"

# Fields Axiom sets or derives itself and echoes back. The comparison ignores
# these and only these. Labels are not managed by these files: Axiom keeps an
# object's labels when a request leaves them out.
ECHOED = {
    "notifier": ("id", "createdAt", "createdBy", "createdByAgent", "updatedAt",
                 "disabled", "lastError", "labelIds", "labelNames", "labels"),
    "view": ("datasets", "edgeDeployment", "edgeDeploymentUrl",
             "sharedByOrg", "sharedByOrgName"),
    "monitor": ("id", "createdAt", "createdBy", "createdByAgent", "updatedAt",
                "datasets", "lastError", "labelIds", "labelNames", "labels"),
    # Inside the dashboard document itself.
    "dashboard": ("uid", "createdAt", "updatedAt", "version"),
    # Inside a chart, and inside a chart's query, after an edit in the UI.
    "chart": ("modified",),
    "chart-query": ("startTime", "endTime"),
}

SCHEMA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "axiom-dashboard.schema.json")
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\Z")
SAFE_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*\Z")


def headers(secrets):
    return {"Authorization": "Bearer " + secrets["token"]}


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


# --- the silence monitor, generated from sources.json -----------------------

def sources_problems(data):
    """What is wrong with a parsed sources.json, as messages. Empty when sound."""
    if not isinstance(data, dict):
        return ["must be an object"]
    problems = []
    if not isinstance(data.get("dataset"), str) or not SAFE_NAME.match(data["dataset"]):
        problems.append("dataset must be a plain name (letters, digits, dot, dash, underscore)")
    if not isinstance(data.get("sourceField"), str) or not SAFE_FIELD.match(data["sourceField"]):
        problems.append("sourceField must be a plain field name")
    window = data.get("windowMinutes")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        problems.append("windowMinutes must be a whole number of minutes, 1 or more")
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


def silence_query(data):
    """The silence monitor's query: one row, one column, one number.

    Each source's line count over the window is divided by the lines expected
    of it; the result is the smallest of those ratios, so the monitor's
    threshold reads as a share of expected (0.5 is "under half") and the
    quietest source decides. With no lines at all every count is 0.
    """
    field = "['%s']" % data["sourceField"]
    ratios = []
    for index, source in enumerate(data["sources"]):
        ratios.append("ratio_%d = todouble(countif(%s == \"%s\")) / %s"
                      % (index, field, source["name"], json.dumps(source["expectedLines"])))
    names = ["ratio_%d" % index for index in range(len(ratios))]
    quietest = names[0] if len(names) == 1 else "min_of(%s)" % ", ".join(names)
    return "['%s'] | summarize %s | project quietest = %s" % (
        data["dataset"], ", ".join(ratios), quietest)


def _sources(config):
    data = _read(config, "sources.json")
    problems = sources_problems(data)
    if problems:
        raise Refusal("sources.json: %s" % problems[0])
    return data


# --- the kinds, in apply order ----------------------------------------------

class Datasets(Kind):
    name = "dataset"
    create_only = True

    def desired(self, ctx):
        return _read(ctx.config, "axiom/datasets.json")

    def live(self, api):
        return api.request("GET", "/v2/datasets") or []

    def create(self, api, body):
        return api.request("POST", "/v2/datasets", body)


class Notifiers(Kind):
    name = "notifier"

    def desired(self, ctx):
        return _read(ctx.config, "axiom/notifiers.json")

    def live(self, api):
        return api.request("GET", "/v2/notifiers") or []

    def body(self, item, ctx):
        def fill(value):
            if isinstance(value, dict):
                return {key: fill(sub) for key, sub in value.items()}
            if isinstance(value, list):
                return [fill(sub) for sub in value]
            if isinstance(value, str):
                return value.replace(ADDRESS_PLACEHOLDER, ctx.secrets["alert_address"])
            return value
        return fill(item)

    def comparable(self, obj):
        return _without(obj, ECHOED["notifier"])

    def create(self, api, body):
        return api.request("POST", "/v2/notifiers", body)

    def update(self, api, obj, body):
        return api.request("PUT", "/v2/notifiers/" + _quote(obj["id"]), body)


class Views(Kind):
    name = "view"
    # A token's dataset and view access is set when the token is made (README, A9).
    plan_note = ("new; the token needs query access to this view before anything that "
                 "reads it can be updated, and a token's access is set when the token is made")

    def desired(self, ctx):
        return _read(ctx.config, "axiom/views.json")

    def live(self, api):
        return api.request("GET", "/v2/views") or []

    def live_id(self, obj):
        return obj.get("name")  # a view's name is its id

    def comparable(self, obj):
        return _without(obj, ECHOED["view"])

    def create(self, api, body):
        return api.request("POST", "/v2/views", body)

    def update(self, api, obj, body):
        return api.request("PUT", "/v2/views/" + _quote(obj["name"]), body)


class Monitors(Kind):
    name = "monitor"

    def desired(self, ctx):
        return _read(ctx.config, "axiom/monitors.json")

    def live(self, api):
        return api.request("GET", "/v2/monitors") or []

    def body(self, item, ctx):
        body = _without(item, ("notifiers", "queryFrom"))
        body["notifierIds"] = [ctx.id_of("notifier", name) for name in item.get("notifiers", [])]
        if item.get("queryFrom") == "sources":
            sources = _sources(ctx.config)
            body["aplQuery"] = silence_query(sources)
            body["rangeMinutes"] = sources["windowMinutes"]
        return body

    def comparable(self, obj):
        return _without(obj, ECHOED["monitor"])

    def create(self, api, body):
        return api.request("POST", "/v2/monitors", body)

    def update(self, api, obj, body):
        return api.request("PUT", "/v2/monitors/" + _quote(obj["id"]), body)


class Dashboard(Kind):
    name = "dashboard"
    page = 1000  # the most the list endpoint returns at once

    def desired(self, ctx):
        return [_read(ctx.config, "axiom/dashboard.json")]

    def live(self, api):
        found, offset = [], 0
        while True:
            batch = api.request("GET", "/v2/dashboards?limit=%d&offset=%d" % (self.page, offset)) or []
            # Integration dashboards are generated by Axiom and read-only.
            found.extend(d for d in batch if d.get("type", "managed") == "managed")
            if len(batch) < self.page:
                return found
            offset += self.page

    def live_name(self, obj):
        return obj.get("dashboard", {}).get("name")

    def live_id(self, obj):
        return obj.get("uid")

    def comparable(self, obj):
        document = _without(obj.get("dashboard", {}), ECHOED["dashboard"])
        charts = []
        for chart in document.get("charts", []):
            chart = _without(chart, ECHOED["chart"])
            if isinstance(chart.get("query"), dict):
                chart["query"] = _without(chart["query"], ECHOED["chart-query"])
            charts.append(chart)
        if "charts" in document:
            document["charts"] = charts
        return document

    def body(self, item, ctx):
        return _without(item, ECHOED["dashboard"])

    def create(self, api, body):
        answer = api.request("POST", "/v2/dashboards", {"dashboard": body})
        return (answer or {}).get("dashboard", {})

    def update(self, api, obj, body):
        if obj.get("version") is None:
            raise Refusal("the live dashboard carries no version to update against")
        # The version read at the start of this run: if someone saved the
        # dashboard since, Axiom answers 412 and nothing is overwritten.
        answer = api.request("PUT", "/v2/dashboards/uid/" + _quote(obj["uid"]),
                             {"dashboard": body, "version": obj["version"]})
        return (answer or {}).get("dashboard", {})


KINDS = (Datasets(), Notifiers(), Views(), Monitors(), Dashboard())


# --- the time-bound rule ------------------------------------------------------
#
# A query that names an end of time and no start runs over all time: the range
# chosen in the editor or on the dashboard is ignored (README, A13). So a query
# that compares _time, or a column binned from it, with ago() or now() must give
# _time a start in its first where. The rule only refuses. It never rewrites a
# query, and where it cannot tell it refuses.

_BRACKET_NAME = re.compile(r"""\[\s*(['"])(\w+)\1\s*\]""")
_STRING = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
_COMMENT = re.compile(r"//[^\n]*")
_JOINER = re.compile(r"\b(?:and|or)\b")
_BINNED = re.compile(r"\b(\w+)\s*=\s*bin(?:_auto)?\s*\(\s*_time\b")
_COMPARISON = re.compile(r"(?<![<>=!])(==|!=|<=|>=|<|>)(?![=>])")
_CLOCK = re.compile(r"\b(?:ago|now)\s*\(")
_WHERE = re.compile(r"\s*where\b")
_UNSURE = re.compile(r"\b(?:or|not)\b")
_LAST_WORD = re.compile(r"(\w+)\s*\Z")
_OPENING, _CLOSING = "([{", ")]}"


def _plain_query(query):
    """The query with bracketed plain names bared, and strings and comments emptied."""
    query = _BRACKET_NAME.sub(lambda found: found.group(2), query)
    return _COMMENT.sub("", _STRING.sub('""', query))


def _stages(text):
    """(start, end) of each stage of the pipeline: the text between top-level pipes."""
    spans, depth, start = [], 0, 0
    for index, char in enumerate(text):
        if char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            depth -= 1
        elif char == "|" and depth == 0:
            spans.append((start, index))
            start = index + 1
    return spans + [(start, len(text))]


def _operand(text, index, step):
    """One side of a comparison, read from `index` leftwards (-1) or rightwards (1).

    It ends at a comma or a pipe outside brackets, or at the bracket that
    encloses the comparison. `text` has its and/or already turned into commas.
    """
    deeper, shallower = (_OPENING, _CLOSING) if step > 0 else (_CLOSING, _OPENING)
    depth, end = 0, index
    while 0 <= end < len(text):
        char = text[end]
        if char in deeper:
            depth += 1
        elif char in shallower:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and char in ",|":
            break
        end += step
    return text[index:end] if step > 0 else text[end + 1:index + 1]


def _level_text(stage, opened):
    """The text of one bracket group (or of the whole stage, opened=-1), nested groups emptied."""
    depth, kept = 0, []
    for char in stage[opened + 1:]:
        if char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0:
            kept.append(char)
    return "".join(kept)


def _holds_for_every_row(stage, offset):
    """True when the condition at `offset` in a where stage is one every row must meet.

    That is so when it is joined to the rest by `and` alone, at its own level
    and at each level around it, and every bracket around it only groups. A
    bracket that follows a name is a function call, and a comparison inside
    one is an argument, not a condition of the where.
    """
    open_at = []
    for index, char in enumerate(stage[:offset]):
        if char in _OPENING:
            open_at.append(index)
        elif char in _CLOSING and open_at:
            open_at.pop()
    for index in open_at:
        word = _LAST_WORD.search(stage[:index])
        if stage[index] != "(" or (word and word.group(1) not in ("where", "and")):
            return False
    return not any(_UNSURE.search(_level_text(stage, index)) for index in [-1] + open_at)


def time_bound_problem(query):
    """Why a query's reach back in time is unbounded, or None when it is not.

    None means either that the query never compares a time column with ago()
    or now(), or that its first where gives _time a start: `_time >` or
    `_time >=` something, the same turned round, or `_time between (...)`, as
    a condition joined to the rest by `and` alone. A start under an `or` or a
    `not`, or inside a function call, is not read as a start.
    """
    text = _plain_query(query)
    columns = "(?:%s)" % "|".join(
        sorted(set(["_time"] + [re.escape(name) for name in _BINNED.findall(text)])))
    time_column = re.compile(r"\b%s\b" % columns)
    between = re.compile(r"\b(%s)\s*(!?)between\s*\(" % columns)
    sides = _JOINER.sub(lambda found: "," * len(found.group()), text)

    first_where = next(((start, end) for start, end in _stages(text)
                        if _WHERE.match(text, start, end)), None)

    def conditions_the_first_where(offset):
        if first_where is None or not first_where[0] <= offset < first_where[1]:
            return False
        return _holds_for_every_row(text[first_where[0]:first_where[1]],
                                    offset - first_where[0])

    compared = started = False
    for found in _COMPARISON.finditer(text):
        left = _operand(sides, found.start() - 1, -1)
        right = _operand(sides, found.end(), 1)
        both = left + " " + right
        if time_column.search(both) and _CLOCK.search(both):
            compared = True
        left = _WHERE.sub("", left, count=1).strip(" \t\r\n(")
        gives_start = ((found.group(1) in (">", ">=") and left == "_time")
                       or (found.group(1) in ("<", "<=") and right.strip() == "_time"))
        if gives_start and conditions_the_first_where(found.start()):
            started = True
    for found in between.finditer(text):
        if _CLOCK.search(_operand(text, found.end(), 1)):
            compared = True
        if (found.group(1) == "_time" and not found.group(2)
                and conditions_the_first_where(found.start())):
            started = True
    if compared and not started:
        return ("compares _time, or a column binned from it, with ago() or now(), and its "
                "first where gives _time no start, so it would run over all time; begin the "
                "query with a start, such as: where _time >= ago(1h)")
    return None


# --- offline validation ------------------------------------------------------

def _schema_view(document):
    """The dashboard as the schema check sees it.

    Time-series legends sit in query.queryOptions.aggChartOpts, a JSON string
    the published schema does not list. That one field is taken out before the
    check, and nothing else is.
    """
    document = copy.deepcopy(document)
    for chart in document.get("charts", []) if isinstance(document, dict) else []:
        options = chart.get("query", {}).get("queryOptions") if isinstance(chart, dict) else None
        if isinstance(options, dict):
            options.pop("aggChartOpts", None)
    return document


def _check_time_bound(query, label, what, findings):
    problem = time_bound_problem(query) if isinstance(query, str) else None
    if problem:
        findings.add("time-bound", label, "%s %s" % (what, problem))


def validate(config, findings):
    """Every Axiom rule that can be checked without a connection."""
    lists = {}
    for kind in ("datasets", "notifiers", "views", "monitors"):
        label = "axiom/%s.json" % kind
        data = checks.load_json(_path(config, label), label, findings)
        if data is not None and checks.named_objects(data, label, findings):
            checks.unique_names([item["name"] for item in data], label, findings)
            lists[kind] = data

    sources = checks.load_json(_path(config, "sources.json"), "sources.json", findings)
    if sources is not None:
        for problem in sources_problems(sources):
            findings.add("sources", "sources.json", problem)
        if "datasets" in lists and isinstance(sources, dict) and sources.get("dataset") not in [
                item["name"] for item in lists["datasets"]]:
            findings.add("sources", "sources.json", "dataset is not one datasets.json declares")

    for kind, what in (("views", "view"), ("monitors", "monitor")):
        for item in lists.get(kind, []):
            _check_time_bound(item.get("aplQuery"), "axiom/%s.json" % kind,
                              "%s %s" % (what, item["name"]), findings)

    notifier_names = set(item["name"] for item in lists.get("notifiers", []))
    for monitor in lists.get("monitors", []):
        label = "axiom/monitors.json"
        named = monitor.get("notifiers")
        if not isinstance(named, list) or not named:
            findings.add("monitor-notifier", label,
                         "monitor %s names no notifier" % monitor["name"])
        elif "notifiers" in lists:
            for name in named:
                if name not in notifier_names:
                    findings.add("monitor-notifier", label,
                                 "monitor %s names a notifier that does not exist" % monitor["name"])
        generated = "queryFrom" in monitor
        if generated == ("aplQuery" in monitor) or (generated and monitor["queryFrom"] != "sources"):
            findings.add("monitor-query", label,
                         "monitor %s needs exactly one of aplQuery and queryFrom: \"sources\""
                         % monitor["name"])
        if generated and "rangeMinutes" in monitor:
            findings.add("monitor-query", label,
                         "monitor %s takes its window from sources.json; remove rangeMinutes"
                         % monitor["name"])

    label = "axiom/dashboard.json"
    dashboard = checks.load_json(_path(config, label), label, findings)
    if dashboard is None:
        return
    if not isinstance(dashboard, dict) or not isinstance(dashboard.get("name"), str):
        findings.add("shape", label, "must be one object with a name")
        return
    charts = dashboard.get("charts") if isinstance(dashboard.get("charts"), list) else []
    layout = dashboard.get("layout") if isinstance(dashboard.get("layout"), list) else []
    chart_ids = [c.get("id") for c in charts if isinstance(c, dict)]
    layout_ids = [entry.get("i") for entry in layout if isinstance(entry, dict)]
    checks.unique_names(chart_ids, label, findings, "chart id")
    checks.unique_names(layout_ids, label, findings, "layout entry")
    for chart_id in chart_ids:
        if chart_id not in layout_ids:
            findings.add("chart-layout", label, "chart %s has no layout entry" % chart_id)
    for layout_id in layout_ids:
        if layout_id not in chart_ids:
            findings.add("chart-layout", label, "layout entry %s has no chart" % layout_id)

    for chart in charts:
        query = chart.get("query") if isinstance(chart, dict) else None
        if isinstance(query, dict):
            _check_time_bound(query.get("apl"), label, "chart %s" % chart.get("id"), findings)

    with open(SCHEMA_FILE, encoding="utf-8") as handle:
        published = json.load(handle)
    for problem in schema.unsupported(published) or schema.errors(_schema_view(dashboard), published):
        findings.add("dashboard-schema", label, problem)
