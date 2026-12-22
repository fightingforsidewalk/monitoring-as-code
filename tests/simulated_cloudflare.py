"""A simulated Cloudflare Logpush API for the tests: a small standard-library HTTP server.

It stands in for the real API on this machine only. It keeps jobs in memory,
records every request it is sent, and behaves as Cloudflare's Logpush
documentation describes where the scripts depend on it:

  * a request without the expected bearer token is answered 403;
  * every answer is wrapped: {"success", "errors", "messages", "result"};
  * jobs are listed per account, with their destination_conf in full, key included;
  * a created job gets a numeric id and the fields Cloudflare sets itself;
  * creating a job validates its destination, which uploads one test record
    there (counted in `validations`), and is refused past the jobs-per-dataset limit;
  * an update changes only the fields it is sent, and replaces output_options whole;
  * a job's dataset is fixed once it exists.

It has no delete: any other method or path is answered 405, and recorded.
"""

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

UPDATABLE = ("destination_conf", "enabled", "filter", "filter_attack_traffic", "name",
             "output_options", "max_upload_bytes", "max_upload_records",
             "max_upload_interval_seconds")


class SimulatedCloudflare:
    def __init__(self, token, account, limit=1000):
        self.token = token
        self.account = account
        self.limit = limit  # jobs allowed on one dataset
        self.requests = []  # every request, in order: {"method", "path", "body"}
        self.jobs = []
        self.validations = []  # the destination_conf of each validation upload
        self.fail = None  # (method, status, message): answer that once
        self._count = 100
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

    def bodies(self, method):
        return [r["body"] for r in self.requests if r["method"] == method]

    def seed(self, **fields):
        """A job that already exists, as if made by hand or by an earlier run."""
        job = self._new(fields)
        self.jobs.append(job)
        return job

    def job(self, name):
        found = [job for job in self.jobs if job["name"] == name]
        assert len(found) == 1, "%d jobs are named %s" % (len(found), name)
        return found[0]

    # --- the API ---

    def _new(self, fields):
        self._count += 1
        job = {"id": self._count, "dataset": None, "name": None, "enabled": False, "kind": "",
               "destination_conf": "", "output_options": None, "filter": None,
               "last_complete": None, "last_error": None, "error_message": None}
        job.update(copy.deepcopy(fields))
        return job

    @staticmethod
    def _ok(result):
        return 200, {"success": True, "errors": [], "messages": [], "result": result}

    @staticmethod
    def _error(status, code, message):
        return status, {"success": False, "errors": [{"code": code, "message": message}],
                        "messages": [], "result": None}

    def handle(self, method, target, body, authorization):
        path = urlsplit(target).path
        self.requests.append({"method": method, "path": path, "body": body})
        if authorization != "Bearer " + self.token:
            return self._error(403, 10000, "Authentication error")
        if self.fail and self.fail[0] == method:
            _, status, message = self.fail
            self.fail = None
            return self._error(status, 1002, message)
        parts = [unquote(part) for part in path.strip("/").split("/")]
        if parts[:1] != ["accounts"] or parts[2:4] != ["logpush", "jobs"] or len(parts) > 5:
            return self._error(405, 10405, "not supported")
        if parts[1] != self.account:
            return self._error(404, 7003, "no such account")
        if len(parts) == 4 and method == "GET":
            return self._ok(copy.deepcopy(self.jobs))
        if len(parts) == 4 and method == "POST":
            return self._create(body or {})
        if len(parts) == 5 and method == "PUT":
            return self._update(parts[4], body or {})
        return self._error(405, 10405, "not supported")

    def _create(self, body):
        if not body.get("dataset") or not body.get("destination_conf"):
            return self._error(400, 1002, "dataset and destination_conf are required")
        if sum(1 for job in self.jobs if job["dataset"] == body["dataset"]) >= self.limit:
            return self._error(
                400, 1004, "creating a new job is not allowed: exceeded max jobs allowed")
        self.validations.append(body["destination_conf"])
        job = self._new(body)
        self.jobs.append(job)
        return self._ok(copy.deepcopy(job))

    def _update(self, job_id, body):
        found = [job for job in self.jobs if str(job["id"]) == job_id]
        if not found:
            return self._error(404, 1003, "job not found")
        if any(key not in UPDATABLE for key in body):
            return self._error(400, 1002, "a field in the update cannot be changed")
        found[0].update(copy.deepcopy(body))
        return self._ok(copy.deepcopy(found[0]))
