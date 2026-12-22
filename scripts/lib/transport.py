"""A small JSON-over-HTTP client on the standard library.

It can read, create and update. It cannot delete: any other method is refused
before a connection is opened. It refuses plain http except to this machine,
and it never follows a redirect, so the credential header goes to the one host
it was given and nowhere else.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

ALLOWED_METHODS = ("GET", "POST", "PUT")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class ApiError(Exception):
    """The service answered with an error, or could not be reached."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the 3xx then surfaces as an error


class Api:
    def __init__(self, base_url, headers, timeout=30):
        parts = urllib.parse.urlsplit(base_url)
        if parts.scheme != "https" and not (
            parts.scheme == "http" and parts.hostname in LOCAL_HOSTS
        ):
            raise ApiError("the API address must be https (http only to this machine)")
        self._base = base_url.rstrip("/")
        self._headers = dict(headers)
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(self, method, path, body=None):
        """Send one request; return the decoded JSON answer, or None if it was empty."""
        if method not in ALLOWED_METHODS:
            raise ApiError("%s is not a method this client sends" % method)
        headers = dict(self._headers)
        headers["Accept"] = "application/json"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self._base + path, data=data, headers=headers, method=method
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace").strip()[:300]
            detail = "".join(ch if ch.isprintable() else "?" for ch in detail)
            raise ApiError("%s %s: HTTP %d %s" % (method, path, error.code, detail))
        except (urllib.error.URLError, OSError) as error:
            raise ApiError("%s %s: %s" % (method, path, getattr(error, "reason", error)))
        if not raw.strip():
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ApiError("%s %s: the answer was not JSON" % (method, path))
