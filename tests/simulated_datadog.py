"""A simulated Datadog API for the tests: a small standard-library HTTP server.

It stands in for the real API on this machine only. It keeps objects in
memory, records every request it is sent, and behaves as Datadog's API
reference describes where the plan/apply engine depends on it:

  * a request without both expected key headers is answered 403;
  * created objects get ids, and the fields Datadog sets itself (creation and
    modification times, creator, state) are echoed back;
  * monitors and pipelines are listed in full; dashboards are listed as
    summaries, and one dashboard is read in full by its id;
  * a dashboard widget that shows a monitor must name a monitor id that exists.

It has no delete: any other method or path is answered 405, and recorded.
"""

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

STAMP = "2026-01-01T00:00:00.000000+00:00"
CREATOR = {"handle": "simulated-user", "name": "Simulated User"}


class SimulatedDatadog:
    def __init__(self, api_key, app_key):
        self.api_key = api_key
        self.app_key = app_key
        self.requests = []  # every request, in order: {"method", "path", "body"}
        self.pipelines = []
        self.monitors = []
        self.dashboards = []
        self.fail = None  # (method, path prefix, status, message): answer that once
        self._count = 1000
        self._lock = threading.Lock()
        self._server = None

    # --- lifecycle ---

    def start(self):
        simulated = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else None
                with simulated._lock:
                    status, answer = simulated.handle(
                        self.command, self.path, body,
                        self.headers.get("DD-API-KEY"), self.headers.get("DD-APPLICATION-KEY"))
                data = json.dumps(answer).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _serve

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d" % self._server.server_address[1]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    # --- what the tests read and arrange ---

    def sent(self, *methods):
        """The recorded requests with one of these methods, as "METHOD path"."""
        return ["%s %s" % (r["method"], r["path"]) for r in self.requests
                if r["method"] in methods]

    def bodies(self, method, path):
        return [r["body"] for r in self.requests if r["method"] == method and r["path"] == path]

    def time_passes(self):
        """Change what Datadog itself changes: state and modification times."""
        for monitor in self.monitors:
            monitor["overall_state"] = "Alert"
            monitor["overall_state_modified"] = "2026-02-02T00:00:00+00:00"
            monitor["modified"] = "2026-02-02T00:00:00.000000+00:00"
            monitor["state"] = {"groups": {}}
            monitor["matching_downtimes"] = [{"id": 1}]
        for dashboard in self.dashboards:
            dashboard["modified_at"] = "2026-02-02T00:00:00.000000+00:00"

    # --- the API ---

    def _id(self):
        self._count += 1
        return self._count

    def handle(self, method, target, body, api_key, app_key):
        parts = urlsplit(target)
        self.requests.append({"method": method, "path": parts.path, "body": body})
        if api_key != self.api_key or app_key != self.app_key:
            return 403, {"errors": ["Forbidden"]}
        if self.fail and self.fail[0] == method and parts.path.startswith(self.fail[1]):
            _, _, status, message = self.fail
            self.fail = None
            return status, {"errors": [message]}
        return self._route(method, [unquote(p) for p in parts.path.strip("/").split("/")],
                           body, parse_qs(parts.query))

    def _route(self, method, parts, body, query):
        if parts[:2] != ["api", "v1"]:
            return 405, {"errors": ["not supported"]}
        rest = parts[2:]

        if rest[:3] == ["logs", "config", "pipelines"]:
            tail = rest[3:]
            if not tail and method == "GET":
                return 200, self.pipelines
            if not tail and method == "POST":
                made = dict(copy.deepcopy(body), id="pipeline-%d" % self._id(),
                            is_read_only=False, type="pipeline")
                self.pipelines.append(made)
                return 200, made
            if len(tail) == 1 and method == "PUT":
                return self._replace(self.pipelines, tail[0], body, ("id", "is_read_only", "type"))

        if rest[:1] == ["monitor"]:
            tail = rest[1:]
            if not tail and method == "GET":
                return 200, self.monitors
            if not tail and method == "POST":
                made = dict(copy.deepcopy(body), id=self._id(), org_id=1, created=STAMP,
                            created_at=1767225600000, modified=STAMP, creator=CREATOR,
                            deleted=None, multi=False, overall_state="No Data",
                            overall_state_modified=None)
                self.monitors.append(made)
                return 200, made
            if len(tail) == 1 and method == "PUT":
                keep = ("id", "org_id", "created", "created_at", "creator", "deleted", "multi",
                        "overall_state", "overall_state_modified", "state", "matching_downtimes")
                status, answer = self._replace(self.monitors, tail[0], body, keep)
                if status == 200:
                    answer["modified"] = STAMP
                return status, answer

        if rest[:1] == ["dashboard"]:
            tail = rest[1:]
            if not tail and method == "GET":
                count = int(query.get("count", ["100"])[0])
                start = int(query.get("start", ["0"])[0])
                fields = ("id", "title", "description", "layout_type", "url", "author_handle",
                          "created_at", "modified_at")
                return 200, {"dashboards": [{k: d.get(k) for k in fields}
                                            for d in self.dashboards[start:start + count]]}
            if len(tail) == 1 and method == "GET":
                for dashboard in self.dashboards:
                    if dashboard["id"] == tail[0]:
                        return 200, dashboard
                return 404, {"errors": ["not found"]}
            if method in ("POST", "PUT") and body is not None:
                known = set(str(m["id"]) for m in self.monitors)
                for widget in body.get("widgets", []):
                    alert = widget.get("definition", {}).get("alert_id")
                    if alert is not None and alert not in known:
                        return 400, {"errors": ["unknown monitor id in a widget"]}
            if not tail and method == "POST":
                made = self._with_widget_ids(body)
                identifier = "sim-%d" % self._id()
                made.update(id=identifier, url="/dashboard/" + identifier,
                            author_handle="simulated-user", author_name="Simulated User",
                            created_at=STAMP, modified_at=STAMP)
                self.dashboards.append(made)
                return 200, made
            if len(tail) == 1 and method == "PUT":
                keep = ("id", "url", "author_handle", "author_name", "created_at", "modified_at")
                return self._replace(self.dashboards, tail[0], self._with_widget_ids(body), keep)

        return 405, {"errors": ["not supported"]}

    def _with_widget_ids(self, body):
        made = copy.deepcopy(body)
        for widget in made.get("widgets", []):
            widget["id"] = self._id()
        return made

    @staticmethod
    def _replace(store, identifier, body, keep):
        for index, obj in enumerate(store):
            if str(obj["id"]) == identifier:
                store[index] = dict(copy.deepcopy(body), **{k: obj[k] for k in keep if k in obj})
                return 200, store[index]
        return 404, {"errors": ["not found"]}
