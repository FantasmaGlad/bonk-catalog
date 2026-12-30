import calendar
import time
import urllib.error

from catalog.hashes import version_key
from catalog.limits import Deferred
from catalog.network import SourceError, is_web_page, request


STALE_DAYS = 30


RETRY_PAUSE = 20


REMOVED = (404, 410)


ASK_LATER = (408, 425, 429)


def unreachable(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code >= 500 or error.code in ASK_LATER
    return isinstance(error, OSError)


def answered(address, image):
    try:
        with request(address, "HEAD") as response:
            page = is_web_page(response)
            length = response.headers.get("Content-Length") or ""
    except urllib.error.HTTPError as error:
        error.close()
        return f"HTTP {error.code}" if error.code in REMOVED else None
    except OSError:
        return None
    except SourceError as error:
        return str(error)
    if "url" not in image:
        return None
    if page:
        return "a web page instead of the image"
    if length.isdigit() and int(length) != image.get("size_bytes"):
        return f"{length} bytes instead of {image.get('size_bytes')}"
    return None


def withdrawal(image):
    address = image.get("url") or image.get("official_page")
    if not address or not answered(address, image):
        return None
    time.sleep(RETRY_PAUSE)
    reason = answered(address, image)
    return f"{address}: {reason}" if reason else None


def stale_days(image, now):
    """Days since the last good read; an entry without that date counts from today."""
    try:
        checked = calendar.timegm(time.strptime(image["checked"], "%Y-%m-%d"))
    except (KeyError, ValueError):
        return 0
    return int((now - checked) // 86400)


def release_numbers(version):
    numbers = version_key(str(version))
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return numbers


def lower_version(source, image, old):
    new, published = image.get("version"), (old or {}).get("version")
    if published in source.get("skipped", {}):
        return None
    after, before = release_numbers(new), release_numbers(published)
    if after and before and after < before:
        return SourceError(f"version {new} is lower than the published {published}")
    return None


def changed_file(image, old):
    same = old and all(image.get(key) == old.get(key) for key in ("url", "sha256"))
    if not same or image.get("size_bytes") == old.get("size_bytes"):
        return None
    return SourceError(f"{image['url']}: {image['size_bytes']} bytes under the hash published with {old.get('size_bytes')}")


def failure_of(source_id, error, old, now):
    failure = {"id": source_id, "error": str(error)}
    if old and unreachable(error):
        failure["unreachable_days"] = stale_days(old, now)
    return failure


def unresolved(source_id, error, old, now):
    """What stays of a source not read this time: its last entry, and the failure to report."""
    removed = withdrawal(old) if old else None
    age = stale_days(old, now) if old else 0
    if isinstance(error, Deferred):
        return (dict(old, status="stale") if old and not removed else None), None
    if removed:
        return None, {"id": source_id, "error": f"{error}; removed: {removed}"}
    if old and age > STALE_DAYS:
        return None, {"id": source_id, "error": f"{error}; removed after {age} days without a good read"}
    return (dict(old, status="stale") if old else None), failure_of(source_id, error, old, now)
