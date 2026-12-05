import atexit
import shutil
import subprocess
import tempfile
from pathlib import Path


PINNED_KEYS = Path(__file__).resolve().parents[2] / "keys" / "publishers"


# Keys read from the publisher during this run; never written to the repository.
FETCHED_KEYS = Path(tempfile.mkdtemp(prefix="bonk-keys-"))
atexit.register(shutil.rmtree, FETCHED_KEYS, ignore_errors=True)


def key_owners(keys):
    """User id of each key in `keys`, by fingerprint."""
    owners = {}
    for key in sorted(keys.glob("*.asc")):
        listing = subprocess.run(["gpg", "--show-keys", "--with-colons", str(key)], capture_output=True)
        fingerprint = None
        for line in listing.stdout.decode("utf-8", "replace").splitlines():
            fields = line.split(":")
            if fields[0] == "fpr" and fingerprint is None:
                fingerprint = fields[9]
            elif fields[0] == "uid" and fingerprint:
                owners.setdefault(fingerprint, []).append(fields[9])
    return owners
