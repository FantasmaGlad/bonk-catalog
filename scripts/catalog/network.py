import contextlib
import http.client
import os
import threading
import urllib.request
from email.utils import parsedate_to_datetime


TIMEOUT_SECONDS = 60


USER_AGENT = "bonk-catalog"


TEXT_LIMIT = 4 << 20


class SourceError(Exception):
    pass


@contextlib.contextmanager
def request(url, method="GET"):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as response:
            yield response
    except http.client.HTTPException as error:
        raise ConnectionError(f"{url}: malformed HTTP response ({type(error).__name__})") from error


def require_https(url, response):
    if not response.geturl().startswith("https://"):
        raise SourceError(f"{url}: redirected out of https")


def fetch_bytes(url, limit=TEXT_LIMIT):
    with request(url) as response:
        require_https(url, response)
        if limit is None:
            return response.read()
        data = response.read(limit + 1)
    if len(data) > limit:
        raise SourceError(f"{url}: larger than {limit} bytes")
    return data


def fetch_text(url):
    return fetch_bytes(url).decode("utf-8", "replace")


class Memo:
    """One request per address in a publication, even side by side; a failure is not kept, so a retry asks again."""

    def __init__(self, read):
        self.read = read
        self.lock = threading.Lock()
        self.locks = {}
        self.values = {}

    def __call__(self, url):
        with self.lock:
            address_lock = self.locks.setdefault(url, threading.Lock())
        with address_lock:
            if url not in self.values:
                self.values[url] = self.read(url)
            return self.values[url]


def reachable(url):
    with request(url) as response:
        require_https(url, response)


def head(url):
    """Size and date of a file; the final address must still be https after redirects."""
    with request(url, "HEAD") as response:
        require_https(url, response)
        size = int(response.headers.get("Content-Length") or 0)
        modified = response.headers.get("Last-Modified")
    if size <= 0:
        raise SourceError(f"{url}: no size")
    if not modified:
        raise SourceError(f"{url}: no date")
    return size, parsedate_to_datetime(modified).date().isoformat()
