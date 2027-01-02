# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import concurrent.futures
import json
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from catalog.checks import FAMILY_OPTIONAL
from catalog.coverage import vault_of
from catalog.deadlines import spent
from catalog.hashes import hash_url
from catalog.kept import Outcome, changed_file, held, lower_version, still_withdrawn, unresolved
from catalog.limits import ComputeBudget, Deferred, HostSlots, HostTime, source_host
from catalog.network import Memo, SourceError, fetch_bytes, fetch_text
from catalog.sources import resolve


SCHEMA_VERSION = 2


LIFETIME_SECONDS = 14 * 24 * 3600


RUN_HOURS = 6


WORKERS = 8


PER_HOST = 2


READ_SECONDS = 20 * 60


COMPUTE_LIMIT = 8


COMPUTE_PER_HOST = 4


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


class BadSignature(ValueError):
    pass


def signed_catalog(url, keys):
    manifest = fetch_bytes(url)
    if not signed(manifest, fetch_bytes(url + ".sig"), keys):
        raise BadSignature("bad signature")
    return json.loads(manifest)


def previous_catalog(urls, keys):
    """The first that answers with a valid signature, its hashes carried into the new catalog; None if none does."""
    for url in urls or ():
        for retry in (True, False):
            try:
                return signed_catalog(url, keys)
            except (OSError, BadSignature) as error:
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
            if not retry or spent():
                return None, error
            time.sleep(RETRY_PAUSE)
        except (SourceError, ValueError) as error:
            return None, error
    raise AssertionError("unreachable")


def settled(source, result, known, now, facts, compute):
    old, gone = known
    image, error = result
    if isinstance(error, Deferred):
        print(f"DEFERRED {source['id']}: {error}", file=sys.stderr)
    if image and "url" in image:
        error = changed_file(image, old)
        if not error:
            error, gone = still_withdrawn(image, gone, compute)
        image = None if error else image
    lower = lower_version(source, image, old) if image else None
    if image and not lower:
        return Outcome(online(image, now, facts))
    outcome = unresolved(source["id"], lower or error, (old, gone), now)
    if image and not outcome.entry:
        return Outcome(online(image, now, facts), outcome.failure)
    return outcome


def published(source, known, now, facts, reads, compute):
    try:
        return settled(source, resolve_with_retry(source, known[0], reads, compute), known, now, facts, compute)
    except Exception as error:
        traceback.print_exception(error)
        return held(source["id"], SourceError(f"unexpected {type(error).__name__}: {error}"), known, now)


def online(image, now, facts):
    proofs, coverage = facts
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    return dict(image, status="online", checked=today, **boot_of(proofs, image["id"]), **vault_of(coverage, image["id"]))


def build(sources, families, icon_hashes, previous, now, compute=hash_url, proofs=None, coverage=None):
    facts = proofs or {}, coverage or {}
    images, withdrawn = ({entry["id"]: entry for entry in previous.get(key, [])} for key in ("images", "withdrawn"))
    reads, budget = (Memo(fetch_text), Memo(fetch_bytes)), ComputeBudget(compute, COMPUTE_LIMIT, COMPUTE_PER_HOST)
    slots, reading = HostSlots(PER_HOST), HostTime(READ_SECONDS)

    def attempt(source):
        known = images.get(source["id"]), withdrawn.get(source["id"])
        with slots(source), reading(source_host(source)):
            return published(source, known, now, facts, reads, budget)

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        outcome_of = {}
        for served in (False, True):
            group = [source for source in sources if (source["id"] in images) == served]
            outcome_of.update(zip((source["id"] for source in group), pool.map(attempt, group)))
    outcomes = [outcome_of[source["id"]] for source in sources]
    catalog = {
        "schema_version": SCHEMA_VERSION,
        "sequence": now,
        "expires_unix": now + LIFETIME_SECONDS,
        "families": [family_entry(family, icon_hashes) for family in families],
        "images": [outcome.entry for outcome in outcomes if outcome.entry],
    }
    if gone := [outcome.withdrawn for outcome in outcomes if outcome.withdrawn]:
        catalog["withdrawn"] = gone
    return catalog, [outcome.failure for outcome in outcomes if outcome.failure]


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
