# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import calendar
import time
import urllib.error
from typing import NamedTuple

from catalog.hashes import WrongFile, version_key
from catalog.limits import Deferred
from catalog.network import SourceError, announced_size, is_document, request


STALE_DAYS = 30


SMALLEST_IMAGE = 1 << 20


RETRY_PAUSE = 20


REMOVED = (404, 410)


ASK_LATER = (408, 425, 429)


def unreachable(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code >= 500 or error.code in ASK_LATER
    return isinstance(error, OSError)


class Removal(NamedTuple):
    reason: str
    replaced: bool


class Outcome(NamedTuple):
    entry: dict | None = None
    failure: dict | None = None
    withdrawn: dict | None = None


def too_small(size, published):
    return size != published and size < max(SMALLEST_IMAGE, (published or 0) // 100)


def answered(address, image):
    try:
        with request(address, "HEAD") as response:
            document, size = is_document(response), announced_size(response)
    except urllib.error.HTTPError as error:
        error.close()
        return Removal(f"HTTP {error.code}", False) if error.code in REMOVED else None
    except (OSError, SourceError):
        return None
    if "url" not in image or document or size == image.get("size_bytes") or too_small(size, image.get("size_bytes")):
        return None
    return Removal(f"{size} bytes instead of {image.get('size_bytes')}", True)


def withdrawal(image):
    address = image.get("url") or image.get("official_page")
    if not address or not answered(address, image):
        return None
    time.sleep(RETRY_PAUSE)
    removal = answered(address, image)
    return removal and removal._replace(reason=f"{address}: {removal.reason}")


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
    if not image.get("sha256"):
        return None
    size, published = image["size_bytes"], (old or {}).get("size_bytes")
    if too_small(size, published):
        before = f" published with {published}" if published else ""
        return SourceError(f"{image['url']}: {size} bytes, too small for an image{before}")
    if not old or image["sha256"] != old.get("sha256") or size == published:
        return None
    return SourceError(f"{image['url']}: {size} bytes under the hash published with {published}")


def withdrawn_entry(old, replaced):
    if "sha256" not in old:
        return None
    return {key: old[key] for key in ("id", "url", "sha256", *(() if replaced else ("size_bytes",))) if key in old}


def still_withdrawn(image, gone, compute):
    if not gone or image.get("sha256") != gone["sha256"] or image["size_bytes"] == gone.get("size_bytes"):
        return None, gone
    served = f"{image['size_bytes']} bytes of {image['released']}"
    if gone.get("refused") == served:
        return WrongFile(f"{image['url']}: does not match the publisher's sha256, {served}"), gone
    try:
        compute(image["url"], "sha256", image["sha256"])
    except WrongFile as error:
        return error, dict(gone, refused=served)
    except (OSError, SourceError) as error:
        return error, gone
    return None, gone


def failure_of(source_id, error, old, now):
    failure = {"id": source_id, "error": str(error)}
    if old and unreachable(error):
        failure["unreachable_days"] = stale_days(old, now)
    return failure


def held(source_id, error, known, now, removal=None):
    old, gone = known
    age = stale_days(old, now) if old else 0
    if removal or age > STALE_DAYS:
        why = f"removed: {removal.reason}" if removal else f"removed after {age} days without a good read"
        failure = {"id": source_id, "error": f"{error}; {why}"}
        return Outcome(None, failure, withdrawn_entry(old, bool(removal and removal.replaced)))
    if gone:
        return Outcome(None, {"id": source_id, "error": f"{error}; the image stays withdrawn"}, gone)
    failure = None if isinstance(error, Deferred) else failure_of(source_id, error, old, now)
    return Outcome(dict(old, status="stale") if old else None, failure)


def unresolved(source_id, error, known, now):
    return held(source_id, error, known, now, withdrawal(known[0]) if known[0] else None)
