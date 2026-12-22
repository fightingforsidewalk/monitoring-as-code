"""A simulated Axiom API for the tests: a small standard-library HTTP server.

It stands in for the real API on this machine only. It keeps objects in
memory, records every request it is sent, and behaves as Axiom's API
reference describes where the plan/apply engine depends on it:

  * a request without the expected bearer token is answered 401;
  * created objects get ids, and the fields Axiom sets itself are echoed back;
  * false booleans are left out of every answer;
  * a view's id is its name;
  * a monitor must name notifier ids that exist;
  * a dashboard lives in a resource with a uid and a version, and an update
    must carry the current version (412 otherwise).

It has no delete: any other method or path is answered 405, and recorded.
"""

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

STAMP = "2026-01-01T00:00:00Z"


def _omit_false(value):
    if isinstance(value, dict):
        return {k: _omit_false(v) for k, v in value.items() if v is not False}
    if isinstance(value, list):
        return [_omit_false(v) for v in value]
    return value


class SimulatedAxiom:
    def __init__(self, token):
        self.token = token
        self.requests = []  # every request, in order: {"method", "path", "body"}
        self.datasets = []
        self.notifiers = []
        self.views = []
        self.monitors = []
        self.dashboards = []  # resources: {"uid", "version", "dashboard", ...}
        self.fail = None  # (method, path prefix, status, message): answer that once
        self._count = 0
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
                        self.command, self.path, body, self.headers.get("Authorization"))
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

    def edit_in_ui(self):
        """Mark every chart the way an edit in the UI does."""
        for resource in self.dashboards:
            for chart in resource["dashboard"]["charts"]:
                chart["modified"] = 1767225600000
                chart["query"]["startTime"] = "2026-01-01T00:00:00Z"
                chart["query"]["endTime"] = "2026-01-01T01:00:00Z"

    # --- the API ---

    def _id(self, prefix):
        self._count += 1
        return "%s-%d" % (prefix, self._count)

    def _stamped(self, obj, prefix):
        obj = copy.deepcopy(obj)
        obj.update({"id": self._id(prefix), "createdAt": STAMP, "updatedAt": STAMP,
                    "createdBy": "simulated-user", "labelIds": [], "labelNames": []})
        return obj

    def _resource(self, resource):
        """A dashboard resource as it is returned, echoes included."""
        out = copy.deepcopy(resource)
        if out.get("type") == "managed":  # integration dashboards carry no version
            out["dashboard"].update({"uid": out["uid"], "version": out["version"],
                                     "createdAt": STAMP, "updatedAt": STAMP})
        return out

    def handle(self, method, target, body, authorization):
        path = urlsplit(target).path
        self.requests.append({"method": method, "path": path, "body": body})
        if authorization != "Bearer " + self.token:
            return 401, {"code": 401, "message": "unauthorized"}
        if self.fail and self.fail[0] == method and path.startswith(self.fail[1]):
            _, _, status, message = self.fail
            self.fail = None
            return status, {"code": status, "message": message}
        status, answer = self._route(method, path, body)
        return status, _omit_false(answer)

    def _route(self, method, path, body):
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if parts[0] != "v2" or len(parts) < 2:
            return 405, {"message": "not supported"}
        kind, rest = parts[1], parts[2:]

        if kind == "datasets" and not rest:
            if method == "GET":
                return 200, self.datasets
            if method == "POST":
                made = dict(body, id=body["name"], created=STAMP, who="simulated-user")
                self.datasets.append(made)
                return 200, made

        if kind in ("notifiers", "monitors"):
            store = getattr(self, kind)
            if method in ("POST", "PUT") and kind == "monitors":
                known = set(n["id"] for n in self.notifiers)
                if any(i not in known for i in body.get("notifierIds", [])):
                    return 400, {"code": "bad_request", "message": "unknown notifier id"}
            if not rest and method == "GET":
                return 200, store
            if not rest and method == "POST":
                made = self._stamped(body, kind[:-1])
                if kind == "monitors":
                    made["datasets"] = ["derived-by-the-simulated-api"]
                store.append(made)
                return 200, made
            if len(rest) == 1 and method == "PUT":
                for index, obj in enumerate(store):
                    if obj["id"] == rest[0]:
                        kept = {k: obj[k] for k in ("id", "createdAt", "createdBy",
                                                    "labelIds", "labelNames", "datasets")
                                if k in obj}
                        store[index] = dict(copy.deepcopy(body), updatedAt=STAMP, **kept)
                        return 200, store[index]
                return 404, {"code": "not_found", "message": "not found"}

        if kind == "views":
            if not rest and method == "GET":
                return 200, self.views
            if not rest and method == "POST":
                made = dict(copy.deepcopy(body), datasets=["derived-by-the-simulated-api"])
                self.views.append(made)
                return 200, made
            if len(rest) == 1 and method == "PUT":
                for obj in self.views:
                    if obj["name"] == rest[0]:
                        # The name and datasets in the body are ignored.
                        obj["aplQuery"] = body["aplQuery"]
                        obj["description"] = body.get("description", "")
                        return 200, obj
                return 404, {"message": "not found"}

        if kind == "dashboards":
            if not rest and method == "GET":
                return 200, [self._resource(r) for r in self.dashboards]
            if not rest and method == "POST":
                made = {"uid": self._id("dash"), "id": self._id("dashboard"),
                        "type": "managed", "version": 1, "labelIds": [],
                        "createdAt": STAMP, "updatedAt": STAMP,
                        "dashboard": copy.deepcopy(body["dashboard"])}
                self.dashboards.append(made)
                return 201, {"status": "created", "dashboard": self._resource(made)}
            if len(rest) == 2 and rest[0] == "uid" and method == "PUT":
                for resource in self.dashboards:
                    if resource["uid"] == rest[1]:
                        if body.get("version") != resource["version"]:
                            return 412, {"code": "precondition_failed",
                                         "message": "stale version",
                                         "currentVersion": resource["version"]}
                        resource["dashboard"] = copy.deepcopy(body["dashboard"])
                        resource["version"] += 1
                        return 200, {"status": "updated", "dashboard": self._resource(resource)}
                return 404, {"code": "not_found", "message": "not found"}

        return 405, {"message": "not supported"}
