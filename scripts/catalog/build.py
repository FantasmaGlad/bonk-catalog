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
from catalog.kept import changed_file, lower_version, unresolved
from catalog.limits import ComputeBudget, Deferred, HostSlots
from catalog.network import Memo, SourceError, fetch_bytes, fetch_text
from catalog.sources import resolve


SCHEMA_VERSION = 2


LIFETIME_SECONDS = 14 * 24 * 3600


RUN_HOURS = 6


WORKERS = 8


PER_HOST = 2


COMPUTE_LIMIT = 8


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
            except (SourceError, ValueError) as error:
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


def settled(source, result, old, now, facts):
    image, error = result
    if isinstance(error, Deferred):
        print(f"DEFERRED {source['id']}: {error}", file=sys.stderr)
    changed = changed_file(image, old) if image and "url" in image else None
    if changed:
        image, error = None, changed
    lower = lower_version(source, image, old) if image else None
    if image and not lower:
        return online(image, now, facts), None
    entry, failure = unresolved(source["id"], lower or error, old, now)
    return entry or (online(image, now, facts) if image else None), failure


def online(image, now, facts):
    proofs, coverage = facts
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    return dict(image, status="online", checked=today, **boot_of(proofs, image["id"]), **vault_of(coverage, image["id"]))


def build(sources, families, icon_hashes, previous, now, compute=hash_url, proofs=None, coverage=None):
    facts = proofs or {}, coverage or {}
    kept = {image["id"]: image for image in previous.get("images", [])}
    reads, slots, budget = (Memo(fetch_text), Memo(fetch_bytes)), HostSlots(PER_HOST), ComputeBudget(compute, COMPUTE_LIMIT)

    def attempt(source):
        with slots(source):
            old = kept.get(source["id"])
            return settled(source, resolve_with_retry(source, old, reads, budget), old, now, facts)

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(attempt, sources))
    catalog = {
        "schema_version": SCHEMA_VERSION,
        "sequence": now,
        "expires_unix": now + LIFETIME_SECONDS,
        "families": [family_entry(family, icon_hashes) for family in families],
        "images": [entry for entry, _ in results if entry],
    }
    return catalog, [failure for _, failure in results if failure]


def boot_of(proofs, image_id):
    return {"boot": proofs[image_id]} if image_id in proofs else {}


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
