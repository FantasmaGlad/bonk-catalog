import calendar
import concurrent.futures
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from catalog.checks import FAMILY_OPTIONAL
from catalog.coverage import vault_of
from catalog.hashes import hash_url
from catalog.limits import ComputeBudget, Deferred, HostSlots
from catalog.network import Memo, SourceError, fetch_bytes, fetch_text
from catalog.sources import resolve


SCHEMA_VERSION = 2


LIFETIME_SECONDS = 14 * 24 * 3600


# Past a month without one good read, the address has moved: the entry leaves rather than show a dead link.
STALE_DAYS = 30


WORKERS = 8


# A publisher sees at most this many of its sources read at once.
PER_HOST = 2


# Whole images downloaded to compute a hash in one publication; at most an hour each.
COMPUTE_LIMIT = 8


# Publisher servers drop requests now and then: a network error is tried once more after this pause.
RETRY_PAUSE = 20


def signed(manifest, signature, keys):
    with tempfile.TemporaryDirectory() as folder:
        data, sig = Path(folder, "manifest"), Path(folder, "signature")
        data.write_bytes(manifest)
        sig.write_bytes(signature)
        return any(
            subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", str(key),
                 "-in", str(data), "-sigfile", str(sig)],
                capture_output=True,
            ).returncode == 0
            for key in keys
        )


def signed_catalog(url, keys):
    manifest = fetch_bytes(url)
    if not signed(manifest, fetch_bytes(url + ".sig"), keys):
        raise ValueError("bad signature")
    return json.loads(manifest)


def previous_catalog(urls, keys):
    """The first that answers with a valid signature, its hashes carried into the new catalog; None if none does."""
    for url in urls or ():
        for retry in (True, False):
            try:
                return signed_catalog(url, keys)
            except OSError as error:
                print(f"no previous catalog at {url}: {error}", file=sys.stderr)
                if retry:
                    time.sleep(RETRY_PAUSE)
            except ValueError as error:
                print(f"previous catalog at {url} ignored: {error}", file=sys.stderr)
                break
    return None if urls else {}


def resolve_with_retry(source, previous, reads, compute):
    for retry in (True, False):
        try:
            return resolve(source, fetch=reads[0], fetch_raw=reads[1], previous=previous, compute=compute), None
        except OSError as error:
            if not retry:
                return None, error
            time.sleep(RETRY_PAUSE)
        except (SourceError, ValueError) as error:
            return None, error
    raise AssertionError("unreachable")


def unresolved(source_id, error, old, now):
    """What stays of a source not read this time: its last entry, and the failure to report."""
    if isinstance(error, Deferred):
        print(f"DEFERRED {source_id}: {error}", file=sys.stderr)
        return (dict(old, status="stale") if old else None), None
    age = stale_days(old, now) if old else 0
    if old and age > STALE_DAYS:
        return None, {"id": source_id, "error": f"{error}; removed after {age} days without a good read"}
    return (dict(old, status="stale") if old else None), {"id": source_id, "error": str(error)}


def build(sources, families, icon_hashes, previous, now, compute=hash_url, proofs=None, coverage=None):
    proofs, coverage = proofs or {}, coverage or {}
    kept = {image["id"]: image for image in previous.get("images", [])}
    images, failures = [], []
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    reads, slots, budget = (Memo(fetch_text), Memo(fetch_bytes)), HostSlots(PER_HOST), ComputeBudget(compute, COMPUTE_LIMIT)

    def attempt(source):
        with slots(source):
            return resolve_with_retry(source, kept.get(source["id"]), reads, budget)

    # Each source waits on its publisher's servers: read them side by side, in the sources' order.
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(attempt, sources))
    for source, (image, error) in zip(sources, results):
        if image is not None:
            images.append(
                dict(image, status="online", checked=today, **boot_of(proofs, source["id"]), **vault_of(coverage, source["id"]))
            )
            continue
        entry, failure = unresolved(source["id"], error, kept.get(source["id"]), now)
        images += [entry] if entry else []
        failures += [failure] if failure else []
    catalog = {
        "schema_version": SCHEMA_VERSION,
        # The clock only moves forward between runs: a mirror cannot pass off an older file.
        "sequence": now,
        "expires_unix": now + LIFETIME_SECONDS,
        "families": [family_entry(family, icon_hashes) for family in families],
        "images": images,
    }
    return catalog, failures


def boot_of(proofs, image_id):
    return {"boot": proofs[image_id]} if image_id in proofs else {}


def stale_days(image, now):
    """Days since the last good read; an entry without that date counts from today."""
    try:
        checked = calendar.timegm(time.strptime(image["checked"], "%Y-%m-%d"))
    except (KeyError, ValueError):
        return 0
    return int((now - checked) // 86400)


def family_entry(family, icon_hashes):
    entry = {
        "id": family["id"],
        "name": family["name"],
        "category": family["category"],
        "icon": "icons/" + family["icon"],
        "icon_sha256": icon_hashes[family["icon"]],
    }
    entry.update({key: family[key] for key in FAMILY_OPTIONAL if key in family})
    return entry
