# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import atexit
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


PINNED_KEYS = Path(__file__).resolve().parents[2] / "keys" / "publishers"


FETCHED_KEYS = Path(tempfile.mkdtemp(prefix="bonk-keys-"))
atexit.register(shutil.rmtree, FETCHED_KEYS, ignore_errors=True)


EXPIRY_NOTICE = 60 * 24 * 3600


def key_records(keys):
    for key in sorted(keys.glob("*.asc")):
        listing = subprocess.run(["gpg", "--show-keys", "--with-colons", str(key)], capture_output=True)
        yield [line.split(":") for line in listing.stdout.decode("utf-8", "replace").splitlines()]


def key_owners(keys):
    """User id of each key in `keys`, by fingerprint."""
    owners = {}
    for records in key_records(keys):
        fingerprint = None
        for fields in records:
            if fields[0] == "fpr" and fingerprint is None:
                fingerprint = fields[9]
            elif fields[0] == "uid" and fingerprint:
                owners.setdefault(fingerprint, []).append(fields[9])
    return owners


def expiring_keys(keys=PINNED_KEYS, now=None):
    now = time.time() if now is None else now
    due = []
    for records in key_records(keys):
        ends = [int(fields[6]) for fields in records if fields[0] == "pub" and fields[6]]
        ends += [int(fields[6]) for fields in records
                 if fields[0] == "sub" and "s" in fields[11] and fields[6] and int(fields[6]) > now]
        if ends and min(ends) < now + EXPIRY_NOTICE:
            named = {fields[0]: fields[9] for fields in reversed(records) if fields[0] in ("fpr", "uid")}
            day = time.strftime("%Y-%m-%d", time.gmtime(min(ends)))
            due.append({"id": named["fpr"], "error": f"pinned key of {named['uid']} expires on {day}"})
    return due
